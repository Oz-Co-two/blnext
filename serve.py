# ローカルサーバー: 画面（web/）の静的ファイルと、ローカル専用のAPI（POST /__api/*）。
# app.py が空きポートでスレッド起動して pywebview で表示する。開発中は `python serve.py` 単体で起動し、
# 表示される合言葉付きの URL を普通のブラウザ（Edge/Chrome）で開いて確認できる。
# 骨組みは NLM（Non-Linear Mapper Oz-Co2版）の serve.py を流用した。
import base64, binascii, hmac, http.server, json, logging, os, platform, posixpath, secrets, sys, threading, time, types
from urllib.parse import quote, unquote, urlencode, urlsplit

from core import app_update, langpack, launch, logs, practice, practice_collect, review, sources, views
from core import local_songs
from core.estimate.assemble import RUNNERS_UP, assemble, auto_star_ranges, read_other_plays
from core.estimate import order
from core.estimate.both import BothEngine
from core.estimate.engine import Engine, model_key
from core.estimate.recommend import beyond_drop
from core.output import bplist, bsfind, oneclick
from core.fetch import avatar as player_avatar, beatleader as bl, beatsaver, cover as song_cover, my_replay, replay, scoresaber as ssapi, site_icon, ss_refresh
from core.fetch.http import BLClient, NetError
from core.fetch.refresh import Refresher
from core.settings import (DIFFICULTY, DIFFICULTY_SET_DEFAULT, DIFFICULTY_SET_SIZE, INITIAL_SET_SIZE, MAX_ARCHIVED,
                           MAX_PRESETS, NAMES as MADE_NAMES, SPEC, Settings, SettingsError, describe as describe_settings, difficulty_of, initial_target,
                           names as made_names, set_name_lang)
from core.store.db import Store
from core.version import app_version

# BASE_DIR = アプリ本体の置き場（読み取り専用でよい）。exe 版（PyInstaller）ではバンドルの展開先を app.py が渡す。
# DATA_DIR = 書き込み先（config/ data/ logs/ exports/）。exe 版では exe の隣。環境変数が無ければ両方このファイルの隣
BASE_DIR = os.environ.get('BLN_BASE_DIR') or os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get('BLN_DATA_DIR') or BASE_DIR
WEB_DIR = os.path.join(BASE_DIR, 'web')
CONFIG_DIR = os.path.join(DATA_DIR, 'config')
APP_VERSION = app_version(BASE_DIR)
FROZEN = bool(getattr(sys, 'frozen', False))

logs.setup(DATA_DIR)
log = logging.getLogger('bln.serve')
# GIL の切り替えの間隔（初期値 5ms）を 0.5ms にする。裏で推定を計算している間（warm_engine。CPU を使い続ける）、画面の要求に答える
# スレッドはデータベースを読むたびに GIL を手放し、取り戻すのを毎回待たされる。Windows ではその待ちが 1ms より短いと 0（すぐ譲って
# もらう）、1ms 以上はタイマーの刻み（約15ms）になるので、5ms・1ms のままだとホームの答えが 0.06秒 → 2秒に遅れ、起動した時は最初の
# 画面が出るまで 1.6秒 → 6.9秒になった（2026-11-15。ランク譜面が約4000・セットが4つのデータで測った）。0.5ms ならホームは 0.17秒で、計算も遅くならない。
# CPU を使うスレッドが2つ同時に動く時だけ、切り替えが増えて 3〜7% 遅くなる
sys.setswitchinterval(0.0005)
SETTINGS = Settings(CONFIG_DIR)
# 表示言語と言語パック（2026-12-13。core/langpack.py・docs/開発メモ/画面の共通.md の「表示言語と言語パック」）。同梱の訳は web/lang/、
# 利用者のパックは書き込み先の config/lang/。言語は設定 lang（自動＝Windows の表示言語）から、画面・ダイアログ・アプリが作る名前で同じ決め方
LANGS = langpack.LangPacks(os.path.join(WEB_DIR, 'lang'), DATA_DIR, WEB_DIR)


def ui_lang():
    """今の表示言語の記号（環境変数 BLN_LANG → 設定 lang → OS。選んだパックが無ければ自動）"""
    return LANGS.resolve(SETTINGS.raw_value('lang'))


def name_lang():
    """アプリが作る名前（セット・プレイリスト名の初期値・プレイリストの説明文）・不具合の報告・ダイアログの字・更新の知らせの言語:
    日本語なら 'ja'・ほかの言語は 'en'（訳はコードの日本語と英語の 2 つだけ）"""
    return 'ja' if ui_lang() == langpack.JA else 'en'


set_name_lang(name_lang)
STORE = Store(os.path.join(DATA_DIR, 'data', 'blnext.db'))
USER_AGENT = 'blnext/%s' % (APP_VERSION.lstrip('v') or 'dev')   # アプリ名と版（仕様書の「アクセス量の約束」）
ENGINE = Engine(STORE, SETTINGS)
# ScoreSaber の DB（data/blnext-ss.db）と推定（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。
# 使う時に開く（_ss()。ScoreSaber を使わない人には DB を作らない）。セットの source で BeatLeader の STORE・ENGINE と選び分ける（_store・_engine）
SS_STORE = None
SS_ENGINE = None
_ss_lock = threading.Lock()


def _ss():
    """ScoreSaber の (DB, Engine)。初めて使う時に開く（テストは SS_STORE・SS_ENGINE を差し替える）"""
    global SS_STORE, SS_ENGINE
    with _ss_lock:
        if SS_STORE is None:
            SS_STORE = Store(os.path.join(DATA_DIR, 'data', sources.DB_FILES[sources.SS]), source=sources.SS)
        if SS_ENGINE is None or SS_ENGINE.store is not SS_STORE:
            SS_ENGINE = Engine(SS_STORE, SETTINGS)
        return SS_STORE, SS_ENGINE


def _ss_if_any():
    """ScoreSaber の DB（開いていなくても、ファイルがあれば開く。無ければ None）。「今後出さない」の印を両方から読む時"""
    if SS_STORE is None and not os.path.exists(os.path.join(DATA_DIR, 'data', sources.DB_FILES[sources.SS])):
        return None
    return _ss()[0]


# BL＋SS のセットの推定（core/estimate/both.py）。BeatLeader の ENGINE の結果を使うので、ENGINE が差し替えられたら作り直す（_both_engine）
BOTH_ENGINE = None


def _both_engine():
    global BOTH_ENGINE
    with _ss_lock:
        if BOTH_ENGINE is None or BOTH_ENGINE.engine is not ENGINE:
            BOTH_ENGINE = BothEngine(ENGINE, SETTINGS, lambda: _ss_usable())
        return BOTH_ENGINE


def _ss_usable():
    """BL＋SS のセットに使う ScoreSaber の DB（まだ無い・前の枠のデータのままなら None＝「データ無し」になる）"""
    st = _ss_if_any()
    return None if st is None or ss_refresh.old_realm(st) else st


def _source(view):
    """セット（Settings.view）のデータの取り先（'bl' / 'ss' / 'both'＝BL＋SS）"""
    return sources.of(view.values())


def _db(source):
    """セットの取り先 → そのセットの物を置く DB（sources.db_of。BL＋SS のセットは BeatLeader の DB）"""
    return _ss()[0] if sources.db_of(source) == sources.SS else STORE


def _store(view):
    """そのセットの物（保存したリスト・固定・出力の記録・振り返り）を置く DB。譜面の ID もこの DB の物"""
    return _db(_source(view))


def _engine(view):
    src = _source(view)
    return _both_engine() if src == sources.BOTH else _ss()[1] if src == sources.SS else ENGINE


def _stores():
    """開いている・ファイルのある DB の全部（BeatLeader が先）"""
    return [STORE] + [x for x in (_ss_if_any(),) if x is not None]


def _never_keys():
    """「今後出さない」にした曲の鍵（両方の DB の印。sources.never_keys）"""
    return sources.never_keys(_stores())


REFRESHER = Refresher(STORE, SETTINGS, lambda: BLClient(USER_AGENT), on_finish=lambda: warm_engine(),
                      ss_store=lambda: _ss()[0], ss_client_factory=lambda: ssapi.SSClient(USER_AGENT), practice=lambda: PRACTICE,
                      before_finish=lambda r: _after_ss_switch(r))
# 画面で押した曲の「自分のリプレイ」のページ（core/fetch/my_replay.py）。通信は取得（REFRESHER）とは別の、画面の答え用の口（quick）。
# 設定と DB は使う時に読む（テストが SETTINGS・STORE・SS_STORE を差し替える）
MY_REPLAYS = my_replay.MyReplays(lambda: SETTINGS, {sources.BL: lambda: STORE, sources.SS: lambda: _ss_if_any()},
                                 {sources.BL: lambda: BLClient(USER_AGENT, quick=True), sources.SS: lambda: ssapi.SSClient(USER_AGENT, quick=True)})
# 課題曲リスト（core/practice.py。下の practice/*）。今までのセットとは別の物で、持つ所は BeatLeader の DB。設定・DB・推定は使う時に読む
PRACTICE = practice.Practice(lambda: SETTINGS, {sources.BL: lambda: STORE, sources.SS: lambda: _ss_if_any()}, lambda: _practice_est())
# 課題曲リストの曲を集める（ゲームのプレイリストからの取り込み・探す）と、手元に無い曲を調べる BeatSaver の口
COLLECT = practice_collect.Collector(PRACTICE, beatsaver.BeatSaver(lambda: STORE, USER_AGENT))
# おすすめ画面での一時的な操作（外す・次点と入れ替える）。セットごと・アプリを閉じるまで。固定・今後出さないは DB（user_marks）に残す
SESSION = {}   # セットの id → {'removed': set, 'added': set}
_session_lock = threading.Lock()
SHELF = oneclick.Shelf()   # ワンクリックで一時的に配るプレイリスト（/oneclick/<合言葉>/<ファイル名>）
# 曲のカバー画像（/cover/<ハッシュ>.jpg。BeatSaver の CDN から取って data/song_covers/ にためる。core/fetch/cover.py）
SONG_COVERS = song_cover.Covers(os.path.join(DATA_DIR, 'data', 'song_covers'), USER_AGENT)
NO_COVER = os.path.join(WEB_DIR, 'icons', 'no-cover.svg')   # 取れなかった時の代わりの絵（画面も hash が無い時に使う）
# 手元（Beat Saber のフォルダ）にある曲と、その音（曲の画像の ▶。core/local_songs.py・下の songs/local・song/play・GET /song/<番号>）
LOCAL_SONGS = local_songs.LocalSongs(lambda: SETTINGS, os.path.join(DATA_DIR, 'data', 'local_songs.json'))
SONG_TICKETS = local_songs.Tickets()
# 自分のアバター画像（ホームのプロフィールのカード。DB の players.avatar の URL から取って data/avatars/ にためる。core/fetch/avatar.py）。
# 画面へは合言葉の要る API（home/avatar）が data: URL で返す（合言葉なしで返す口は増やさない）
AVATARS = player_avatar.Avatars(os.path.join(DATA_DIR, 'data', 'avatars'), USER_AGENT)
# BeatLeader・ScoreSaber の公式のアイコン（ホームの切り替えとプロフィールのカード。ScoreSaber を使う時だけ）。他社のロゴは配る物に入れず、
# 各サイトから取って data/site_icons/ にためる（core/fetch/site_icon.py）。画面へは合言葉の要る API（home/srcicons）が data: URL で返す
SRC_ICONS = site_icon.SiteIcons(os.path.join(DATA_DIR, 'data', 'site_icons'), USER_AGENT)
SERVER = {'port': None}    # 待ち受けのポート（make_server が入れる。ワンクリックの URL に使う）
UPDATER = app_update.Updater(BASE_DIR, DATA_DIR, FROZEN)   # アプリ内の更新（core/app_update.py。差し替える先は exe の隣＝DATA_DIR）

# ---- アクセス制御（NLM と同じ） ----
# 待ち受けは 127.0.0.1 のみだが、それだけでは「普段のブラウザで開いた悪意あるサイトが 127.0.0.1 へ要求を送る」攻撃（CSRF）と、
# DNS リバインディング（攻撃者のドメイン名を 127.0.0.1 へ向け直して読み書きする）を防げない。
#  ① Host ヘッダーがローカルの名前でなければ拒否（DNS リバインディング対策。追加は環境変数 BLN_ALLOWED_HOSTS にカンマ区切り）
#  ② POST は独自ヘッダー X-BLN-Request: 1 必須（他サイトから付けて送るには CORS の事前確認が要り、ここはそれを許可しない）
#  ③ Origin ヘッダーが付いていて他サイトのものなら拒否（念のための二重化）
#  ④ 起動ごとの合言葉を X-BLN-Token ヘッダーで求める（①〜③はブラウザ経由の攻撃だけを防ぎ、ブラウザ以外のプログラムからは通るため）。
#     画面へは URL の #k=… で渡し（access_url。# 以降はサーバーにも Referer にも送られない）、web/js/boot.js が同じオリジンへの
#     fetch/XHR に自動で付ける。Cookie では渡さない（127.0.0.1 の Cookie はポートを区別せず、別ポートのページへ漏れる）。
#     合言葉なしで返すのは PUBLIC_* の静的ファイル（<script src>・<link>・<img>・import() はヘッダーを付けられない）と、
#     ワンクリックのプレイリスト（/oneclick/。URL の中の推測できない合言葉で守る）と、曲のカバー画像（/cover/。中身は BeatSaver の
#     公開の画像だけ）と、手元の曲の音（/song/。合言葉の要る API が渡した推測できない番号で守る）だけ。
#     守る場所を列挙すると取りこぼすので、返してよい物だけを列挙する。画面がヘッダー無しで読み込む物を新しいフォルダに置いたら足す
ALLOWED_HOSTS = {'127.0.0.1', 'localhost', '::1'} | {
    h.strip().lower() for h in (os.environ.get('BLN_ALLOWED_HOSTS') or '').split(',') if h.strip()}
SESSION_TOKEN = secrets.token_urlsafe(32)
PUBLIC_FILES = {'index.html'}
PUBLIC_DIRS = {'js', 'css', 'icons', 'fonts', 'guide'}   # guide＝使い方・統計の案内の画像（web/guide）


def access_url(port, host='127.0.0.1'):
    """合言葉付きの、画面を開く URL"""
    return 'http://%s:%d/index.html#k=%s' % (host, port, SESSION_TOKEN)


def _url_parts(path):
    """URL のパスを要素に分ける（? # を落とし、%xx を戻して .. を畳む）"""
    rel = posixpath.normpath(unquote(path.split('?', 1)[0].split('#', 1)[0]))
    return [p for p in rel.split('/') if p and p != '.']


def _is_public(path):
    """合言葉なしで返してよい静的ファイルか。名前の完全一致だけで判定する（大文字小文字のみ同一視）"""
    parts = [p.lower() for p in _url_parts(path)]
    if not parts:
        return False
    if len(parts) == 1:
        return parts[0] in PUBLIC_FILES
    return parts[0] in PUBLIC_DIRS


def _hostname(hostport):
    """'127.0.0.1:8139' / '[::1]:8139' / 'localhost' → ホスト名部分（小文字）"""
    hp = (hostport or '').strip().lower()
    if hp.startswith('['):
        return hp[1:hp.find(']')] if ']' in hp else hp[1:]
    return hp.rsplit(':', 1)[0] if hp.count(':') == 1 else hp


# ---- API（POST /__api/<名前>、本体も応答も JSON） ----
# 失敗は {ok:false, error:<種類>} で返し、文言は画面が訳す。
API = {}


class ApiError(Exception):
    def __init__(self, code, **extra):
        super().__init__(code)
        self.code, self.extra = code, extra


def api(name):
    def deco(fn):
        API[name] = fn
        return fn
    return deco


def last_run_at(player_id):
    """最後まで取得できた回の時刻（そのプレイヤーの物でなければ None）"""
    t = int(STORE.meta('last_run_at') or 0)
    who = STORE.meta('last_run_player')   # 無い＝この記録を始める前の DB（プレイヤーは1人だったとみなす）
    return t if t and player_id and who in (None, player_id) else None


def should_auto_refresh(v, now=None):
    """起動時に自動で取得するか: 前回の取得から auto_refresh_hours 以上たっている（0 なら毎回）か、まだ取得していない時だけ。
    それより近ければ取らない（画面の「更新」を押した時だけ取る）。ネットに出ない設定（テスト）では取らない。
    ScoreSaber のデータが前の枠のまま・枠を切り替えた後の取り直しが途中の時は、間隔に関係なく取る（_ss_switch_due。自動の取得を
    切る設定は無い＝間隔だけなので、次に起動した時に必ず入れ替わる）"""
    if not v['player_id'] or os.environ.get('BLN_NO_NET') == '1':
        return False
    last = last_run_at(v['player_id'])
    return last is None or (now or time.time()) - last >= v['auto_refresh_hours'] * 3600 or _ss_switch_due(v)


def _ss_switch_due(v):
    """ScoreSaber を使っていて、DB が前の枠のデータのまま（ss_refresh.old_realm）か、枠を切り替えた後の取り直しが最後まで済んでいないか"""
    st = _ss_if_any() if v['ss_player_id'] else None
    return st is not None and (ss_refresh.old_realm(st) or bool(st.meta('realm_todo') and st.meta('last_run_at') is None))


@api('status')
def _api_status(body):
    v = SETTINGS.values()
    return {'version': APP_VERSION, 'frozen': FROZEN, 'playerId': v['player_id'], 'lang': ui_lang(),
            'noNet': os.environ.get('BLN_NO_NET') == '1', 'lastRunAt': last_run_at(v['player_id']),
            'autoRefresh': should_auto_refresh(v), 'autoRefreshHours': v['auto_refresh_hours'], 'uiScale': v['ui_scale'],
            'presets': SETTINGS.presets(brief=True), 'activePreset': SETTINGS.active_preset(), 'difficulty': _difficulty_info(),
            'group': _group_ids(),   # 開いているセットの取り先の組のセット（交互に選ぶ順。画面の「組を交互に選び直す」）
            'ssPlayerId': v['ss_player_id'],   # ScoreSaber のプレイヤー（空＝使わない。タブの印・セットを足す時の取り先の欄）
            'archivedCount': len(SETTINGS.presets(brief=True, archived=True)),   # アーカイブしたセットの数（タブの並びの「アーカイブ」のボタン）
            **_practice_tabs(),   # 課題曲リストのタブ
            'setup': _setup_state(v), 'updateCheck': v['update_check'], 'justUpdated': UPDATER.just_updated,
            'statsPrivate': STORE.meta('stats_public') == '0', 'statsNotice': v['stats_notice'],
            # ScoreSaber の準備（web/js/sssetup.js）: 起動した時に「ScoreSaber も使いますか？」と聞くか（1回だけ）・途中で閉じた準備の続き
            'ssAsk': _ss_ask(v), 'ssSetup': _ss_setup_state(v)}


def _difficulty_info():
    """難しさの段階（左から順）。画面のスライダーと、難しさ違いのセットを作る小さな画面に使う（core/settings.py の DIFFICULTY）。
    setName は難しさ違いのセットを作る時のセットの名前、setDefault・setSize はその画面の初期値（作る段階・曲数）"""
    return {'levels': [{'id': k, 'values': dict(v), 'setName': made_names()['sets'][k]} for k, v in DIFFICULTY.items()],
            'setDefault': list(DIFFICULTY_SET_DEFAULT), 'setSize': DIFFICULTY_SET_SIZE}


def _preset_arg(body, key='preset'):
    """本体の中のセットの id（無ければ None＝画面で開いているセット）"""
    pid = body.get(key)
    if pid is not None and not isinstance(pid, str):
        raise ApiError('bad-request')
    return pid


def _settings_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except SettingsError as e:
        raise ApiError(e.code, key=e.key)


def _view(body):
    """本体の preset のセットから見た設定"""
    return _settings_call(SETTINGS.view, _preset_arg(body))


def _game_title(v):
    """セットの値 → ゲームの中のプレイリスト名（頭に [BL]・[SS]・[BL+SS] の印。sources.game_title）"""
    return sources.game_title(v['playlist_title'], sources.of(v))


@api('settings/get')
def _api_settings_get(body):
    """level は今の値が合う難しさの段階（どれとも合わなければ null＝カスタム）。gameTitle はゲームの中のプレイリスト名（頭に印）。
    coolGroup はクールダウンの値がこのセットと共通のセット（Settings.cooldown_group。無ければ空。settings/save・settings/reset も同じ）。
    names はプレイヤーの欄に出す名前（{bl, ss}。取得したデータの自分の名前。まだ取得していなければ null。通信はしない）"""
    view = _view(body)
    v = view.values()
    return {'values': v, 'spec': describe_settings(), 'preset': view.preset, 'presets': SETTINGS.presets(),
            'archivedCount': len(SETTINGS.presets(brief=True, archived=True)),
            'difficulty': _difficulty_info(), 'level': difficulty_of(v), 'gameTitle': _game_title(v),
            'coolGroup': SETTINGS.cooldown_group(view.preset),
            'names': {sources.BL: _player_name(STORE, v['player_id']), sources.SS: _player_name(_ss_if_any() if v['ss_player_id'] else None, v['ss_player_id'])},
            # 全曲データの欄: 最後に BeatLeader からランク譜面を取った時・変化を確かめた時・その全曲データの作成時刻
            'maps': {k: int(STORE.meta(m) or 0) for k, m in (('fetchedAt', 'maps_fetched_at'), ('checkedAt', 'maps_checked_at'), ('asOf', 'song_details_as_of'))}}


def _player_name(store, pid):
    """その DB に取得してある、そのプレイヤーの名前（DB が無い・まだ取得していなければ None）"""
    if store is None or not pid:
        return None
    r = store.q1('SELECT name FROM players WHERE player_id=?', (pid,))
    return (r['name'] or None) if r else None


@api('settings/save')
def _api_settings_save(body):
    """難しさのスライダーも、その段階の項目をまとめてここで保存する（changes に複数の項目）。
    セットの取り先（source）を変えた時は、★の範囲を新しい取り先のデータで入れ直す（_refill_stars。stars にその結果）。
    ScoreSaber のプレイヤーが無い時に ScoreSaber・BL＋SS にするのは no-ss-player"""
    changes, preset = body.get('changes'), _preset_arg(body)
    was = None   # 取り先を変える時の、前の取り先
    if isinstance(changes, dict) and 'source' in changes:
        _check_source(changes['source'], changes)
        was = _source(_view(body))
    if isinstance(changes, dict) and str(changes.get('output_filename')).lower() in PRACTICE.files():   # 課題曲リストのファイルを上書きし合わない
        raise ApiError('duplicate-filename', key='output_filename')
    v = _settings_call(SETTINGS.update, changes, preset=preset)
    stars = None
    if was is not None and was != _source(_view(body)):
        v, stars = _refill_stars(_view(body), was)
    return {'values': v, 'level': difficulty_of(v), 'gameTitle': _game_title(v), 'stars': stars, 'coolGroup': _cool_group(preset)}


@api('settings/reset')
def _api_settings_reset(body):
    preset = _preset_arg(body)
    v = _settings_call(SETTINGS.reset, body.get('keys'), preset=preset)
    return {'values': v, 'level': difficulty_of(v), 'gameTitle': _game_title(v), 'coolGroup': _cool_group(preset)}


def _cool_group(preset):
    """クールダウンの値が preset（None なら画面で開いているセット）と共通のセット（Settings.cooldown_group）"""
    return SETTINGS.cooldown_group(preset or SETTINGS.active_preset())


# ---- セットの取り先（BeatLeader / ScoreSaber / BL＋SS。docs/spec.md の「ScoreSaber 対応」「BL＋SS のセット」） ----
def _check_source(src, changes=None):
    """セットの取り先にしてよい値か。ScoreSaber・BL＋SS は ScoreSaber のプレイヤーがある時だけ（同じ changes で入れる時も）"""
    if src not in sources.SET_SOURCES:
        raise ApiError('bad-value', key='source')
    pid = (changes or {}).get('ss_player_id', SETTINGS.values()['ss_player_id'])
    if src != sources.BL and not pid:
        raise ApiError('no-ss-player')


def _source_arg(body):
    """本体の source（セットを足す・難しさ違いのセットを作る時の取り先。無ければ None＝写すセットの取り先のまま）"""
    src = body.get('source')
    if src is not None:
        _check_source(src)
    return src


def _refill_stars(view, was):
    """取り先を was から変えたセットの★の範囲を、新しい取り先のデータで入れ直す（同じ譜面でも BeatLeader と ScoreSaber で★が違い、
    同じ数字の範囲のままだと範囲より上・下の曲ばかりになることがある）。BeatLeader と BL＋SS の間は、どちらも BeatLeader の★なのでそのまま。
    難しさの段階が分かるセットは、その取り先の自己ベストの★から決めた
    その段階の範囲（assemble.auto_star_ranges。初回の準備と同じ）、分からない・データが足りなければ 下限 0（自動）・上限 0（無し）。
    ★の範囲を入れていないセット（下限も上限も 0）はそのまま（数字が無いので、どちらの★でも同じ意味）。
    返り値 (新しい値, {min, max, level: 段階の範囲で入れたらその段階・ほかは None, noData: 取り先のデータが無い, kept: 触らなかった})"""
    v = view.values()
    if sources.db_of(was) == sources.db_of(_source(view)) or (not v['star_min'] and not v['star_max']):
        return v, {'min': v['star_min'], 'max': v['star_max'], 'level': None, 'noData': False, 'kept': True}
    model, est = _engine(view).get(view)
    level = difficulty_of(v)
    ranges = auto_star_ranges(est, model, v['modes']) if model is not None else None
    lo, hi = ranges[level] if ranges and level in ranges else (0, 0)
    v = _settings_call(SETTINGS.update, {'star_min': lo, 'star_max': hi}, preset=view.preset)
    return v, {'min': lo, 'max': hi, 'level': level if ranges and level in ranges else None, 'noData': model is None, 'kept': False}


def _set_source(pid, src):
    """セット pid の取り先を src にする（違う時だけ。★の範囲も入れ直す＝_refill_stars）。セットを足す・難しさ違いのセットを作る時"""
    view = SETTINGS.view(pid)
    was = _source(view)
    if src is None or was == src:
        return
    _settings_call(SETTINGS.update, {'source': src}, preset=pid)
    _refill_stars(view, was)


# ---- セット（設定のパターン。core/settings.py） ----
@api('presets/add')
def _api_presets_add(body):
    """セットを足して開く。source（'bl' / 'ss' / 'both'）を渡すと、そのデータの取り先にする（写すセットと違えば★の範囲も入れ直す。
    省くと写すセットの取り先のまま・写さなければ BeatLeader）"""
    src = _source_arg(body)
    pid = _settings_call(SETTINGS.add_preset, body.get('name'), copy_from=_preset_arg(body, 'copyFrom'))
    _set_source(pid, src)
    SETTINGS.update({'active_preset': pid})
    return {'id': pid, 'presets': SETTINGS.presets(brief=True)}


@api('presets/difficulty-set')
def _api_presets_difficulty_set(body):
    """copyFrom のセット（無ければ画面で開いているセット）を写して、難しさ違いのセットを作り（Settings.add_difficulty_presets）、
    最初に作ったセットを開く。levels は作る段階（DIFFICULTY のキーの並び）、size は曲数（playlist_size の範囲）。どちらも省くと
    初期値（DIFFICULTY_SET_DEFAULT・DIFFICULTY_SET_SIZE）。作ったセットは組のセット（exclude_other_sets オン）になるので、前からある
    組のセットも含めた組全部のリストを、易しいセットから1曲ずつ交互に選んで作る（_draft。前からある組のセットのリストも変わる）。
    組は作ったセットと同じ取り先のセットどうし（ScoreSaber のセットは ScoreSaber のセットどうし）。
    source（'bl' / 'ss'）を渡すと作るセットをその取り先にする（写すセットと違えば、★の範囲をその取り先のデータで段階ごとに入れ直す。
    省くと写すセットの取り先のまま）。BL＋SS のセットは作れない（bad-value。BL＋SS のセットを写す時に省けば BeatLeader）。group は組のセットの id（選ぶ順）"""
    src = _preset_arg(body, 'copyFrom') or SETTINGS.active_preset()
    levels = body.get('levels', list(DIFFICULTY_SET_DEFAULT))
    size = body.get('size', DIFFICULTY_SET_SIZE)
    to = _source_arg(body)
    ids = _settings_call(SETTINGS.add_difficulty_presets, src, levels, size, to)
    _color_difficulty_sets([k for k in DIFFICULTY if k in levels], ids)
    for pid in ids if to is not None else ():   # 写すセットと★の目盛りが違う取り先: ★の範囲をその取り先のデータで段階ごとに
        _refill_stars(SETTINGS.view(pid), sources.of(SETTINGS.values(src)))
    SETTINGS.update({'active_preset': ids[0]})
    group = _group_ids()
    _draft([SETTINGS.view(p) for p in group])
    return {'ids': ids, 'presets': SETTINGS.presets(brief=True), 'activePreset': ids[0], 'group': group}


@api('presets/rename')
def _api_presets_rename(body):
    _settings_call(SETTINGS.rename_preset, _preset_arg(body, 'id'), body.get('name'))
    return {'presets': SETTINGS.presets(brief=True)}


@api('presets/order')
def _api_presets_order(body):
    """セットの並びを変える（おすすめの画面のタブをドラッグ・Alt+←→）。ids は今あるセットの id をちょうど1回ずつ並べた物
    （でなければ bad-request）。並び＝タブ・ホームの振り返りのタブ・全部のセットを書き込む／ワンクリックで入れる順。
    組のセットを交互に選ぶ順（_group_ids）は難しさの順なので変わらない"""
    _settings_call(SETTINGS.reorder_presets, body.get('ids'))
    return {'presets': SETTINGS.presets(brief=True)}


@api('presets/delete')
def _api_presets_delete(body):
    pid = _preset_arg(body, 'id')
    _settings_call(SETTINGS.delete_preset, pid)
    for st in _stores():   # そのセットの固定と保存したリストも消す（出力の記録は振り返りの数値の調整に使うので残す。取り先を変えたセットは両方に）
        with st.tx():
            st.conn.execute("DELETE FROM user_marks WHERE preset=? AND mark='pin'", (pid,))
            st.conn.execute('DELETE FROM rec_lists WHERE preset=?', (pid,))
    with _session_lock:
        SESSION.pop(pid, None)
    return _presets_state(archived=_archived_list())   # アーカイブしたセットも消せる（アーカイブの小さな画面）


# ---- アーカイブ（使わないセットをしまっておき、後で戻す。core/settings.py の archive_preset・restore_preset） ----
# アーカイブしたセットは SETTINGS.presets() などに出ないので、タブ・全部のセットを書き込む・組のセット（_group_ids・_other_songs＝
# ほかのセットの曲を外す）・先に作る推定（warm_engine）・ホームの振り返り・取得の比較対象の人数から自動で外れる＝ほかのセットに影響しない。
# 保存したリスト（rec_lists）・固定した曲・設定の値・画像は残す（戻すと元のとおり。リストは作った時のままで、今のデータで作り直すと
# 変わる時は、いつもの「作り直す」の知らせが出る）。ゲームに書き込んだプレイリストのファイルには触らない
def _archived_list():
    """アーカイブしたセット（新しくアーカイブした順）と、アーカイブの小さな画面に出す中身（難しさ・モード・曲数・保存したリストの曲数・
    最後に出力した時刻）"""
    out = []
    for p in SETTINGS.presets(archived=True):
        v = p['values']
        st = _db(sources.of(v))
        row = st.q1('SELECT payload FROM rec_lists WHERE preset=?', (p['id'],))
        lst = _saved_list(row['payload']) if row else None
        e = st.q1('SELECT MAX(e.exported_at) AS t FROM exports e JOIN recommendation_runs r ON r.run_id=e.run_id WHERE r.preset=?',
                  (p['id'],))
        out.append({'id': p['id'], 'name': p['name'], 'archivedAt': p['archived'], 'level': difficulty_of(v), 'modes': v['modes'],
                    'source': sources.of(v),
                    'playlistSize': v['playlist_size'], 'starMin': v['star_min'], 'starMax': v['star_max'],
                    'songs': len(lst['items']) if lst else None, 'lastExport': e['t'] if e else None})
    return sorted(out, key=lambda x: -x['archivedAt'])


def _presets_state(**extra):
    """セットを変える操作の応答（画面が並び・開いているセット・組・アーカイブの数を読み直す）"""
    return {'presets': SETTINGS.presets(brief=True), 'activePreset': SETTINGS.active_preset(), 'group': _group_ids(),
            'archivedCount': len(SETTINGS.presets(brief=True, archived=True)), **extra}


@api('presets/archived')
def _api_presets_archived(body):
    return {'archived': _archived_list(), 'max': MAX_ARCHIVED, 'maxPresets': MAX_PRESETS}


@api('presets/archive')
def _api_presets_archive(body):
    """id のセットをアーカイブする（使っているセットの最後の1つはできない）。開いていたセットなら最初のセットを開く。
    アプリを閉じるまでの外した・入れ替えた曲（SESSION）だけは忘れる（固定・保存したリストは残す）"""
    pid = _preset_arg(body, 'id')
    _settings_call(SETTINGS.archive_preset, pid, time.time())
    with _session_lock:
        SESSION.pop(pid, None)
    return _presets_state(archived=_archived_list())


@api('presets/restore')
def _api_presets_restore(body):
    """アーカイブした id のセットを戻して（タブの一番後ろ）開く。使っているセットが上限（10）なら too-many-presets"""
    pid = _preset_arg(body, 'id')
    _settings_call(SETTINGS.restore_preset, pid)
    SETTINGS.update({'active_preset': pid})
    return _presets_state(archived=_archived_list())


@api('presets/open')
def _api_presets_open(body):
    """画面で開くセットを覚える（おすすめ・似ている人の画面と、次に起動した時）"""
    _settings_call(SETTINGS.update, {'active_preset': _preset_arg(body, 'id')})
    return {'activePreset': SETTINGS.active_preset()}


# ---- プレイリストの画像（セット・課題曲リストごと） ----
# どれの画像かは what で渡す: セットの id（文字）か、課題曲リストの番号（数）。export_for_file などと同じ分け方
COVER_MAX = 2 * 1024 * 1024
PNG_SIG, JPEG_SIG = b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff'


def cover_of(what):
    """(画像のバイト列, 'image/png'|'image/jpeg', 選んだ画像か)。選んでいなければアプリのアイコン"""
    path = PRACTICE.cover_path(what) if isinstance(what, int) else SETTINGS.cover_path(what)
    try:
        if path:
            with open(path, 'rb') as f:
                return f.read(), 'image/jpeg' if path.endswith('.jpg') else 'image/png', True
        with open(os.path.join(WEB_DIR, 'icons', 'app.png'), 'rb') as f:
            return f.read(), 'image/png', False
    except OSError:
        return None, 'image/png', False


# 用意した画像（アプリのアイコンの色違い。web/icons/covers/<名前>.png。tools/make_icons.py が作る）。画面からは名前だけを受け取る
COVER_PRESETS = ('blue', 'purple', 'orange', 'red', 'slate', 'sky', 'lime', 'yellow', 'pink', 'brown', 'black')
DIFFICULTY_COVERS = {'steady': 'blue', 'challenge': 'red'}   # 難しさ違いのセットを作る時の画像（標準は写したセットのまま）


def _cover_preset_bytes(name):
    with open(os.path.join(WEB_DIR, 'icons', 'covers', name + '.png'), 'rb') as f:
        return f.read()


def _put_cover(what, data, ext='png'):
    """画像を置く。data が None ならアプリのアイコンに戻す"""
    if isinstance(what, int):
        _practice_call(PRACTICE.set_cover, what, data, ext)
    else:
        _settings_call(SETTINGS.set_cover, what, data, ext)


def _set_cover_preset(what, name):
    _put_cover(what, _cover_preset_bytes(name))


def _color_difficulty_sets(levels, ids):
    """難しさ違いのセットの画像の色を段階ごとに変える（ゲームのプレイリストの一覧で見分けられるように。標準は写したセットの画像のまま）"""
    for level, pid in zip(levels, ids):
        if DIFFICULTY_COVERS.get(level):
            _set_cover_preset(pid, DIFFICULTY_COVERS[level])


def _cover_arg(body):
    """本体から、どれの画像か: list があれば課題曲リストの番号、無ければセット（preset。省けば画面で開いているセット）の id。
    list がおかしい時はエラーにする（セットの画像に落として変えてしまわない）"""
    if 'list' in body:
        return _practice_call(PRACTICE.get, body['list'])['id']
    return _view(body).preset


def _cover_state(what):
    """画面に渡す今の画像。choice は今の画像がどれか（'app'＝アプリのアイコン・用意した画像の名前・None＝読み込んだ画像）、
    presets は用意した画像の名前（画面は icons/covers/<名前>.png で見せる）"""
    data, typ, custom = cover_of(what)
    choice = 'app' if not custom else None
    if custom and data:
        for name in COVER_PRESETS:
            try:
                if _cover_preset_bytes(name) == data:
                    choice = name
                    break
            except OSError:
                pass
    return {'dataUrl': 'data:%s;base64,%s' % (typ, base64.b64encode(data).decode('ascii')) if data else None, 'custom': custom,
            'choice': choice, 'presets': list(COVER_PRESETS)}


@api('cover/get')
def _api_cover_get(body):
    """セットか課題曲リスト（_cover_arg。下の3つも同じ）の今の画像"""
    return _cover_state(_cover_arg(body))


@api('cover/preset')
def _api_cover_preset(body):
    """用意した画像（COVER_PRESETS の名前）にする。名前が 'app' ならアプリのアイコンに戻す"""
    what = _cover_arg(body)
    name = body.get('name')
    if name == 'app':
        _put_cover(what, None)
    elif name in COVER_PRESETS:
        try:
            _set_cover_preset(what, name)
        except OSError:
            raise ApiError('bad-image')
    else:
        raise ApiError('bad-request')
    return _cover_state(what)


@api('cover/set')
def _api_cover_set(body):
    """画像を置く。画面が正方形に切り抜いて縮めた PNG/JPEG を base64 で送る（場所ではなく中身。種類と大きさは Python が確かめる）"""
    what = _cover_arg(body)
    data = body.get('data')
    if not isinstance(data, str) or len(data) > COVER_MAX * 4 // 3 + 8:
        raise ApiError('bad-image')
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError('bad-image')
    ext = 'png' if raw.startswith(PNG_SIG) else 'jpg' if raw.startswith(JPEG_SIG) else None
    if not ext or len(raw) > COVER_MAX:
        raise ApiError('bad-image')
    _put_cover(what, raw, ext)
    return _cover_state(what)


@api('cover/clear')
def _api_cover_clear(body):
    what = _cover_arg(body)
    _put_cover(what, None)
    return _cover_state(what)


@api('players/search')
def _api_players_search(body):
    name = body.get('name')
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 40:
        raise ApiError('bad-request')
    name = name.strip()
    try:
        rows = _player_by_id(name) if name.isascii() and name.isdigit() else bl.search_players(BLClient(USER_AGENT), name)
    except NetError as e:
        raise ApiError(e.code)
    return {'players': [{'id': r['player_id'], 'name': r['name'], 'country': r['country'], 'pp': r['pp'],
                         'rank': r['rank'], 'countryRank': r['country_rank'], 'avatar': r['avatar']} for r in rows]}


@api('ss/find')
def _api_ss_find(body):
    """ScoreSaber のプレイヤーの候補（設定で ss_player_id を選ぶ画面＝段階 2 が使う。選んだ ID は settings/save で入れる）。
    name を渡せば、その名前（数字だけなら ID）で探す。省くと BeatLeader の自分から探す: 同じ ID（Steam の人は BeatLeader と
    ScoreSaber で同じことが多い）の人がいればその人（match: 'id'）、いなければ BeatLeader の名前で探した人たち（match: 'name'）。
    返り値 {players: [{id, name, country, pp, rank, countryRank, avatar, target}], match: 'id'|'name'|'search'|None}"""
    name = body.get('name')
    c = ssapi.SSClient(USER_AGENT)
    try:
        if name is not None:
            if not isinstance(name, str) or not 2 <= len(name.strip()) <= 40:
                raise ApiError('bad-request')
            name = name.strip()
            rows = _ss_player_by_id(c, name) if name.isascii() and name.isdigit() else (
                ssapi.search_players(c, name) if len(name) >= 3 else [])
            match = 'search'
        else:
            pid = SETTINGS.values()['player_id']
            if not pid:
                raise ApiError('no-player')
            rows, match = _ss_player_by_id(c, pid), 'id'
            if not rows:
                me = STORE.q1('SELECT name FROM players WHERE player_id=?', (pid,))
                if me is None or not me['name']:   # まだ取得していない: BeatLeader で名前を引く
                    got = _player_by_id(pid)
                    me = {'name': got[0]['name']} if got else None
                nm = (me or {}).get('name') or ''
                rows, match = (ssapi.search_players(c, nm) if len(nm.strip()) >= 3 else []), 'name'
    except NetError as e:
        raise ApiError(e.code)
    # target: その人を選んだ時に入れる ScoreSaber の目標の国内順位（初回の準備の BeatLeader と同じ決め方＝initial_target。段階 3）
    return {'players': [{'id': r['player_id'], 'name': r['name'], 'country': r['country'], 'pp': r['pp'], 'rank': r['rank'],
                         'countryRank': r['country_rank'], 'avatar': r['avatar'], 'target': initial_target(r['country_rank'])} for r in rows],
            'match': match if rows else None}


def _ss_player_by_id(c, pid):
    """ScoreSaber でプレイヤーの ID で引く（[その人] か、いなければ []）"""
    try:
        return [ssapi.player(c, pid)]
    except NetError as e:
        if e.code in ('http-404', 'http-400'):
            return []
        raise


def _player_by_id(pid):
    """プレイヤーの ID で引く（[その人] か、いなければ []。つながらなければ NetError）"""
    try:
        return [bl.player(BLClient(USER_AGENT), pid)]
    except NetError as e:
        if e.code == 'http-404':
            return []
        raise


# ---- 初回の準備（web/js/setup.js の小さな画面） ----
# プレイヤーを選ぶ → 最初のセットを難しさ違いの3つに置き換える（setup/start）→ 画面が取得を始める → 取得が終わったら3つのリストを
# 交互に選んで作る（setup/lists）。途中で閉じても、次に開いた時に続きから（meta の setup_pending）。
# 3つのセットを設定の初期値にせず初回の準備で作るのは、前の版から使っている人（キーが無い＝初期値）のセットを変えないため
def _setup_state(v):
    """'player'＝プレイヤーを選ぶ所から、'lists'＝選んだ（取得が終わったらリストを作る）、None＝初回の準備は無い"""
    if not v['player_id']:
        return 'player'
    return 'lists' if STORE.meta('setup_pending') else None


@api('setup/start')
def _api_setup_start(body):
    """id の人を自分にする（BeatLeader で確かめ、国と目標の順位も合わせる）。手を付けていない最初のセットは、難しさ違いの3つのセットに
    する。取得は画面が続けて始める（refresh/start）"""
    pid = body.get('id')
    if not isinstance(pid, str) or not pid.isascii() or not pid.isdigit():
        raise ApiError('bad-request')
    try:
        rows = _player_by_id(pid)
    except NetError as e:
        raise ApiError(e.code)
    if not rows:
        raise ApiError('player-not-found')
    me = rows[0]
    changes = {'player_id': me['player_id']}
    if bl.is_country_code(me['country']):
        changes['country'] = me['country']
    target = initial_target(me['country_rank'])
    if target:
        changes['target_country_rank'] = target
    _settings_call(SETTINGS.update, changes)
    ids = _settings_call(SETTINGS.make_initial_sets)
    _color_difficulty_sets(list(DIFFICULTY), ids)
    if ids:   # ★の範囲を入れるのはこのセットだけ（人を選び直した時は ids が空＝前の記録のまま）
        STORE.set_meta('setup_sets', json.dumps(ids))
    STORE.set_meta('setup_pending', 1)
    if STORE.meta('ss_offer') is None:   # 初回の準備をする人には、起動した時に「ScoreSaber も使いますか？」と聞かない（最後の画面で案内する）
        STORE.set_meta('ss_offer', 'first')
    _remember_stats(me.get('stats_public'))
    return {'name': me['name'], 'statsPublic': me.get('stats_public')}


def _remember_stats(public):
    STORE.set_meta('stats_public', None if public is None else int(public))


@api('stats/check')
def _api_stats_check(body):
    """統計を公開にしたかを BeatLeader に確かめる（案内の「オンにした」。web/js/stats.js）。statsPublic は true・false・null（分からない）"""
    pid = SETTINGS.values()['player_id']
    if not pid:
        raise ApiError('no-player')
    try:
        rows = _player_by_id(pid)
    except NetError as e:
        raise ApiError(e.code)
    if not rows:
        raise ApiError('player-not-found')
    public = rows[0].get('stats_public')
    _remember_stats(public)
    return {'statsPublic': public}


@api('open/bl-settings')
def _api_open_bl_settings(body):
    """BeatLeader の設定（統計を公開にするページ）をブラウザで開く。開くのはこの決まったページだけ"""
    try:
        open_browser(bl.SETTINGS_SCORES_URL)
    except OSError as e:
        raise ApiError('open-failed', detail=str(e))
    return {}


@api('setup/lists')
def _api_setup_lists(body):
    """取得が終わった後に、初回の準備で作ったセットへ★の範囲を入れ（_set_auto_stars）、全部のセットのリストを作って保存する（組のセットは
    交互に選ぶ）。sets はセットごとの曲数と増える総PPの見込みと★の範囲（データが足りなければ曲数 0。ランク曲のスコアが無い人）"""
    _set_auto_stars()
    made = {}
    for src in sources.SET_SOURCES:   # 組は取り先ごと（初回の準備で作るのは BeatLeader のセットだけだが、前からあるセットも数える）
        group = _group_ids(src)
        made.update((_draft([SETTINGS.view(p) for p in group]) if len(group) >= 2 else None) or {})
    out = [_set_summary(p, made) for p in SETTINGS.presets(brief=True)]
    STORE.set_meta('setup_pending', None)
    return {'sets': out}


def _set_summary(p, made):
    """初回の準備・ScoreSaber の準備の最後の画面に出す、セット p（presets(brief=True) の1つ）のリストの曲数・見込み・★の範囲。
    リストは made（_draft で作った物）か、保存したリスト（無ければ作る）"""
    saved = made.get(p['id']) or _lists(SETTINGS.view(p['id']))[0]
    lst = saved['list'] if saved else {'items': [], 'summary': None}
    v = SETTINGS.values(p['id'])
    return {'id': p['id'], 'name': p['name'], 'source': p['source'], 'level': difficulty_of(v), 'songs': len(lst['items']),
            'gain': (lst.get('summary') or {}).get('gain'), 'starMin': v['star_min'], 'starMax': v['star_max'],
            'fewSimilar': lst.get('fewSimilar'), 'noClear': lst.get('noClear')}


def _set_auto_stars():
    """初回の準備で作ったセット（meta の setup_sets）に、自分の自己ベストの★から決めた★の範囲を入れる（_auto_stars）"""
    _auto_stars(STORE.meta_json('setup_sets') or [])
    STORE.set_meta('setup_sets', None)


def _auto_stars(ids):
    """セット ids に、そのセットの取り先の自分の自己ベストの★から決めた★の範囲を入れる（assemble.auto_star_ranges。初回の準備・
    ScoreSaber の準備）。もう消した・★の範囲を自分で入れた・段階を変えたセットには入れない。データが足りなければ入れない（0 のまま）"""
    for pid in ids:
        if pid not in SETTINGS.preset_ids():
            continue
        view = SETTINGS.view(pid)
        v = view.values()
        model, est = _engine(view).get(view)
        ranges = auto_star_ranges(est, model, v['modes']) if model is not None else None
        level = difficulty_of(v)
        if ranges and level in ranges and not v['star_min'] and not v['star_max']:
            lo, hi = ranges[level]
            _settings_call(SETTINGS.update, {'star_min': lo, 'star_max': hi}, preset=pid)


# ---- ScoreSaber の準備（web/js/sssetup.js の小さな画面。2026-12-13） ----
# BeatLeader を使っている人が ScoreSaber も使い始める流れ: ScoreSaber のプレイヤーを選ぶ（ss/setup/start）→ 画面が取得を始める（BeatLeader の
# 後に ScoreSaber）→ 取得が終わったら ScoreSaber のセットを難しさ違いの3つ（初回の準備と同じ段階・曲数・★の範囲の自動入力）で作り、組のリストを
# 交互に選んで作る（ss/setup/lists）。途中で閉じても、次に開いた時に続きから（meta の ss_setup_pending）。BeatLeader のセット・設定は変えない。
# 入口は、起動した時に1回だけ聞く（ssAsk）・ホームのボタン（home の ssStart）・初回の準備の最後の画面・設定の「ScoreSaber のプレイヤー」。
# 聞いたか（と答え）は meta の ss_offer: 'yes'＝準備する・'later'＝あとで・'no'＝使わない（ホームのボタンも出さない）・
# 'first'＝初回の準備をした（その最後の画面で案内した）。どの値でも、もう聞かない
SS_OFFER_ANSWERS = ('yes', 'later', 'no')


def _ss_used():
    """ScoreSaber を使うセット（ScoreSaber・BL＋SS）がある（アーカイブも数える。プレイヤーを外しただけの人には聞かない）"""
    return any(p['source'] != sources.BL for p in SETTINGS.presets(brief=True) + SETTINGS.presets(brief=True, archived=True))


def _ss_ask(v):
    """起動した時に「ScoreSaber も使いますか？」と聞くか: BeatLeader のプレイヤーがいて（初回の準備の途中でない）、ScoreSaber のプレイヤーも
    ScoreSaber のセットも無く、まだ聞いていない時だけ（新しい版にした前からの利用者に1回だけ）"""
    return bool(v['player_id']) and not v['ss_player_id'] and _setup_state(v) is None and STORE.meta('ss_offer') is None and not _ss_used()


def _ss_setup_state(v):
    """'lists'＝ScoreSaber の準備の途中（プレイヤーを選んだ。取得が終わったらセットとリストを作る）、None＝途中でない"""
    return 'lists' if v['ss_player_id'] and STORE.meta('ss_setup_pending') else None


def _ss_start(v):
    """ホームに出す ScoreSaber の準備のボタン: 'resume'＝続ける・'start'＝始める（ScoreSaber のプレイヤーが無く、「使わない」と答えていない）・None"""
    if _ss_setup_state(v):
        return 'resume'
    return 'start' if v['player_id'] and not v['ss_player_id'] and STORE.meta('ss_offer') != 'no' else None


def ss_last_run_at(pid):
    """ScoreSaber の取得が最後まで済んだ回の時刻（そのプレイヤーの物でなければ・まだなら・前の枠のデータのままなら None。テストは差し替える）"""
    st = _ss_if_any()
    if st is None or not pid or ss_refresh.old_realm(st):
        return None
    t = int(st.meta('last_run_at') or 0)
    return t if t and st.meta('last_run_player') == pid else None


@api('ss/offer')
def _api_ss_offer(body):
    """起動した時の「ScoreSaber も使いますか？」の答え（answer: yes / later / no）を覚える（もう聞かない）"""
    answer = body.get('answer')
    if answer not in SS_OFFER_ANSWERS:
        raise ApiError('bad-request')
    STORE.set_meta('ss_offer', answer)
    return {}


@api('ss/setup/start')
def _api_ss_setup_start(body):
    """id の人を ScoreSaber のプレイヤーにする（候補は ss/find。target はその人の目標の国内順位＝ss/find の target。無ければ今のまま）。
    BeatLeader のプレイヤーが無ければ no-player。fetched はその人の ScoreSaber のデータを取り終えているか（画面は取得を飛ばす）"""
    if not SETTINGS.values()['player_id']:
        raise ApiError('no-player')
    pid, target = body.get('id'), body.get('target')
    if not isinstance(pid, str) or not pid.isascii() or not pid.isdigit():
        raise ApiError('bad-request')
    changes = {'ss_player_id': pid}
    if target is not None:
        changes['ss_target_country_rank'] = target
    _settings_call(SETTINGS.update, changes)
    STORE.set_meta('ss_setup_pending', 1)
    if STORE.meta('ss_offer') is None:
        STORE.set_meta('ss_offer', 'yes')
    return {'fetched': ss_last_run_at(pid) is not None}


@api('ss/setup/lists')
def _api_ss_setup_lists(body):
    """ScoreSaber の取得が済んだ後に、ScoreSaber のセットを難しさ違いの3つ（着実・標準・チャレンジング。初期値から・取り先 ScoreSaber・
    曲数 INITIAL_SET_SIZE・★の範囲は ScoreSaber の自己ベストの★から）で作り、ScoreSaber の組のリストを交互に選んで作る（_draft）。
    同じ名前の ScoreSaber のセットが既にある段階は作らない（足りない段階だけ。名前はどの言語で作った物も見る＝Settings.add_difficulty_presets と同じ。
    作るセットの名前・プレイリスト名は作る時の表示言語＝settings.names()）。何も作らなかった時は、前からあるリストを作り直さない。
    セットが上限で作れない時は full（ほかは作らない）。BeatLeader のセット・開いているセットは変えない。
    sets は ScoreSaber のセット全部の曲数・見込み（_set_summary）、made は作ったセットの id。
    ScoreSaber のプレイヤーが無ければ no-ss-player、その人のデータをまだ取っていなければ no-ss-data（画面は取得する）"""
    pid = SETTINGS.values()['ss_player_id']
    if not pid:
        raise ApiError('no-ss-player')
    if ss_last_run_at(pid) is None:
        raise ApiError('no-ss-data')
    have = {p['name'] for p in SETTINGS.presets(brief=True) if p['source'] == sources.SS}
    levels = [k for k in DIFFICULTY if not have & {n['sets'][k] for n in MADE_NAMES.values()}]
    ids, full = [], False
    if levels:
        try:
            ids = SETTINGS.add_difficulty_presets(None, levels, INITIAL_SET_SIZE, sources.SS)
        except SettingsError as e:
            if e.code != 'too-many-presets':
                raise ApiError(e.code, key=e.key)
            full = True
        _color_difficulty_sets(levels, ids)
        _auto_stars(ids)
    group = _group_ids(sources.SS)
    made = (_draft([SETTINGS.view(p) for p in group]) if ids and len(group) >= 2 else None) or {}
    out = [_set_summary(p, made) for p in SETTINGS.presets(brief=True) if p['source'] == sources.SS]
    STORE.set_meta('ss_setup_pending', None)
    return {'sets': out, 'made': ids, 'full': full}


# ---- ScoreSaber の枠を切り替えた後（core/fetch/ss_refresh.py の _switch。前の枠 → PPv3。2026-12-20） ----
# ★の目盛りが変わるので、取り直しが最後まで済んだ後に1回だけ、ScoreSaber のセットの★の範囲を入れ直し、使っているセットのリストを作り直す。
# する事は ScoreSaber の DB の meta の realm_todo に残っているので、途中で落ちても次の起動（start_warm）か取得の終わりに続きをする
_realm_lock = threading.Lock()


def _realm_ranges(todo):
    """ScoreSaber のセット（アーカイブも）の新しい★の範囲 {セットの id: [下限, 上限]}。枠を切り替えた時から★の範囲を変えていない、範囲のあるセットだけ。
    自動で入れた範囲のままのセット（todo の auto。ss_refresh の _auto_sets）は、新しいデータから決めたその段階の範囲（_refill_stars と同じ
    auto_star_ranges）、利用者が自分で決めた範囲・データが足りないセットは、同じ数字の所の譜面の新しい★（ss_refresh.new_star。0＝自動・無しは 0 のまま）"""
    out = {}
    for p in SETTINGS.presets() + SETTINGS.presets(archived=True):
        v = p['values']
        was = [v['star_min'], v['star_max']]
        if p['source'] != sources.SS or not any(was) or todo['sets'].get(p['id']) != was:
            continue
        rng = None
        if p['id'] in todo['auto']:
            try:
                model, est = _ss()[1].get(types.SimpleNamespace(values=lambda: v, get=v.get))
                rng = (auto_star_ranges(est, model, v['modes']) or {}).get(difficulty_of(v)) if model is not None else None
            except Exception:
                log.exception('star range of %s failed', p['id'])
        if rng is None:
            lo, hi = (round(ss_refresh.new_star(todo['stars'], x), 1) for x in was)
            rng = (lo if not hi or lo < hi else max(0, round(hi - 0.1, 1)), hi)   # 丸めて同じ値になっても 下限 < 上限
        out[p['id']] = [min(SPEC['star_max']['max'], x) for x in rng]
    return out


def ss_realm_followup(progress=None):
    """枠を切り替えた後の、★の範囲とリストの入れ直し（する事があって、取り直しが最後まで済んでいる時だけ。返り値はしたか）。
    新しい範囲は先に meta（realm_todo の plan）へ残してから設定に書く: 設定と DB は別のファイルなので、間で落ちた時に、もう変えたセットをもう一度
    変えない（move_star_ranges は、今の範囲が切り替えた時と同じセットだけを変える）。リストは「全部のセットを作り直す」の ScoreSaber の分と同じ
    （BL＋SS のセットも。★の範囲は BeatLeader の★なので変えず、ScoreSaber の PP が変わるのでリストだけ作り直す）"""
    with _realm_lock:
        pid = SETTINGS.values()['ss_player_id']
        st = _ss_if_any() if pid else None
        todo = st.meta_json('realm_todo') if st is not None else None
        if not todo or ss_last_run_at(pid) is None:
            return False
        if progress:
            progress()
        if 'plan' not in todo:
            todo['plan'] = _realm_ranges(todo)
            st.set_meta('realm_todo', json.dumps(todo))
        SETTINGS.move_star_ranges({p: (todo['sets'][p], new) for p, new in todo['plan'].items()})
        out = _rebuild_all((sources.BOTH, sources.SS))
        log.info('scoresaber realm switched: star ranges %s, lists %s', todo['plan'], {k: out[k] for k in ('groups', 'single', 'failed')})
        with st.tx():
            st.set_meta('realm_todo', None)
            st.set_meta('realm_note', 1)   # まだ知らせていない（_after_ss_switch）
        return True


def _after_ss_switch(r):
    """取得の最後（画面に終わったと知らせる前。Refresher の before_finish）に、枠を切り替えた後の入れ直しをして、1回だけ知らせる（ss-ppv3）。
    取得が失敗・中止の時は、その知らせの方が出るので、次にうまくいった時に知らせる"""
    ss_realm_followup(lambda: r._ss_phase('ssLists'))
    st = _ss_if_any() if SETTINGS.values()['ss_player_id'] else None
    p = r.progress()
    if st is not None and st.meta('realm_note') and not p['error'] and not p['cancelled']:
        st.set_meta('realm_note', None)
        r._notice('ss-ppv3')


@api('refresh/start')
def _api_refresh_start(body):
    return {'progress': REFRESHER.start()}


@api('maps/refetch')
def _api_maps_refetch(body):
    """設定の「BeatLeader から全曲データを更新」: 次の取得でランク譜面の一覧を必ず取る印を付ける（maps_fetched_at を空に。画面が続けて refresh/start を呼ぶ）"""
    if not SETTINGS.get('player_id'):
        return {'ok': False, 'error': 'no-player'}
    if REFRESHER.progress()['running']:
        return {'ok': False, 'error': 'busy'}
    STORE.set_meta('maps_fetched_at', None)
    return {}


@api('refresh/progress')
def _api_refresh_progress(body):
    return {'progress': REFRESHER.progress()}


@api('refresh/cancel')
def _api_refresh_cancel(body):
    return {'progress': REFRESHER.cancel()}


def warm_engine():
    """全部のセットの推定（Engine）を先に作っておく。取得が終わった後（Refresher の on_finish。取得のスレッドで動く）と、
    アプリを起動した時（start_warm。app.py）に呼ぶ。データが変わると推定を作り直すので、前は取得の後に初めてプレイリストの画面を
    開いた時に数秒待たせていた。起動して最初の計算は譜面ごとの PP の曲線（ppcalc.get_curve。アプリを閉じるまで覚える）も作るので
    もっとかかった（2026-11-15 の利用者の要望）。画面で開いているセットから。計算の設定が同じセットは1回で済む。計算の途中で画面が
    開いた時は、Engine の鍵でその計算の終わりを待って同じ結果を使う（2回は計算しない）。
    始めた時の ENGINE・SETTINGS を最後まで使う（途中で差し替えられても＝テスト、前の物で終える）"""
    engine, both, settings = ENGINE, _both_engine(), SETTINGS
    active = settings.active_preset()
    for pid in sorted(settings.preset_ids(), key=lambda p: p != active):
        try:
            view = settings.view(pid)
            src = _source(view)
            (both if src == sources.BOTH else _ss()[1] if src == sources.SS else engine).get(view)
        except SettingsError:   # 計算している間にセットを消した
            continue
        except Exception:   # 先に作れなくても困らない（画面を開いた時に作り直し、失敗はそこで出る）
            log.exception('warm %s failed', pid)


def start_warm():
    """アプリを起動した時に、推定を裏で先に作り始める（warm_engine）。起動しても取得しない時（前回の取得から間が短い）に、最初に
    プレイリストの画面を開いて待たせないため。取得する時も、譜面ごとの PP の曲線を取得の間に作っておけるので、取得の後に先に作る分が
    速く終わる（取得はほとんど通信を待っているので、取得を遅くしない）。画面を出す起動だけ（app.py の main・このファイルを直に起動した時）。
    テストのサーバー（make_server）では始めない。ScoreSaber の枠を切り替えた後の入れ直しが残っていれば（その途中で落ちた時）、先に済ませる"""
    def work():
        try:
            ss_realm_followup()
        except Exception:
            log.exception('scoresaber realm followup failed')
        warm_engine()
    th = threading.Thread(target=work, name='warm', daemon=True)
    th.start()
    return th


def _home_source(v):
    """ホームの表示の取り先: 設定の home_source（ホームの上の切り替え）。ScoreSaber のプレイヤーが無ければ BeatLeader"""
    return sources.SS if v['home_source'] == sources.SS and v['ss_player_id'] else sources.BL


def _src_marks(v):
    """タブに BL/SS の印を出すか（presets.js の showMarks と同じ条件: ScoreSaber のプレイヤーがある・ScoreSaber を使うセットがある）"""
    return bool(v['ss_player_id']) or any(p['source'] != sources.BL for p in SETTINGS.presets(brief=True))


@api('home')
def _api_home(body):
    """ホーム（core/views.py）。ScoreSaber の表示（_home_source）は ScoreSaber の DB で作る（ScoreSaber 対応の段階 3）。
    source は表示している取り先、canSwitch は上の切り替えを出すか（ScoreSaber のプレイヤーがある時だけ。BeatLeader だけの人のホームは
    今までと同じ）、marks は振り返りのタブに BL/SS の印を出すか。
    improvedWidth は「自分が伸ばした曲」の列の幅（設定の home_improved_width。0＝窓に合わせる）と、つまみで決められる範囲。
    ssStart は見出しの右に出す ScoreSaber の準備のボタン（'start'・'resume'・null。_ss_start）"""
    v = SETTINGS.values()
    src = _home_source(v)
    d = views.home(_ss()[0] if src == sources.SS else STORE, SETTINGS)
    sw = SPEC['home_improved_width']
    return {**d, 'source': src, 'canSwitch': bool(v['ss_player_id']), 'marks': _src_marks(v),
            'improvedWidth': {'value': v['home_improved_width'], 'min': sw['min'], 'max': sw['max']}, 'ssStart': _ss_start(v)}


@api('home/avatar')
def _api_home_avatar(body):
    """ホームのプロフィールのカードのアバター（core/fetch/avatar.py）。今のホームの表示の取り先（_home_source）の DB の自分の avatar の
    URL から、アプリが取ってきてためた画像を data: URL で返す（画面の CSP は外の画像を読めない）。画面からは何も受け取らない（URL も場所も）。
    無い・取れない時は avatar が null（画面は名前の頭の1文字の丸のまま）。source は答えた取り先（画面は今の表示と違えば使わない）。
    取りに行く時は数秒かかることがあるので、画面はホームを描いた後に別に呼ぶ"""
    v = SETTINGS.values()
    src = _home_source(v)
    store = _ss()[0] if src == sources.SS else STORE
    me = store.q1('SELECT avatar FROM players WHERE player_id=? AND is_self=1', (sources.player_of(v, src),))
    got = AVATARS.get(me['avatar']) if me and me['avatar'] else None
    return {'source': src, 'avatar': 'data:%s;base64,%s' % (got[1], base64.b64encode(got[0]).decode('ascii')) if got else None}


@api('home/srcicons')
def _api_home_srcicons(body):
    """ホームの BL / SS の切り替えとプロフィールのカードに出す、BeatLeader・ScoreSaber の公式のアイコン（core/fetch/site_icon.py）。
    アプリが各サイトから取ってきてためた PNG を data: URL で返す（{icons: {bl, ss}}。無い・取れない物は null＝画面は「BL」「SS」の文字の印）。
    画面からは何も受け取らない（URL も場所も。取り先は site_icon.URLS の決まった物だけ）。出すのは ScoreSaber を使う時だけなので、
    ScoreSaber のプレイヤーが無ければ取りに行かずに null を返す（BeatLeader だけの人はサイトに取りに行かない）。
    初めては取りに行くので数秒かかることがある。画面はホームを描いた後に別に呼ぶ"""
    use = bool(SETTINGS.values()['ss_player_id'])
    got = {src: SRC_ICONS.get(src) if use else None for src in site_icon.URLS}
    return {'icons': {src: 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii') if raw else None for src, raw in got.items()}}


# ---- おすすめ ----
# 画面のリストは作った時のまま DB の rec_lists にセットごとに残し、データを取り直しても勝手には変えない（作り直すかは利用者が
# 決める。前に作ったリストの理由を、次のプレイまでの間に見直せるように）。作り直すのは、まだ無い時・リストに効く設定が
# 変わった時・画面の操作（外す・固定・入れ替え・戻す）の時・「作り直す」を押した時。今のデータで作り直すと変わる時は、
# そのことを画面に知らせる（pending）。出力するのも、この保存したリスト（画面に出ている物）
_ITEM_KEYS = ('leaderboard_id', 'kind', 'song', 'mapper', 'difficulty', 'mode', 'stars', 'duration', 'best_acc', 'best_pp', 'best_time',
              'base_acc', 'est_acc', 'est_pp', 'gain', 'rank_up', 'confidence', 'score', 'flags', 'similar_n', 'refs', 'upload_time',
              'pinned', 'pick', 'clear', 'challenge', 'notes', 'nps', 'njs', 'bpm', 'bombs', 'walls', 'peak_ebpm', 'tags',
              'acc_rating', 'pass_rating', 'tech_rating', 'best_mods', 'best_fc', 'best_miss', 'play_count', 'last_try',
              'tried', 'fails',   # tried: 自己ベストの無い曲の挑戦の記録（未クリア）、fails: クリアできなかった日で見込みを下げた時
              'p_up', 'gain_up',  # 推定の幅（recommend.py）: 自己ベストを超える見込み・超えた時の増える総PP の平均
              'acc_cap',          # 精度の上限（recommend.py）: 上限・その精度の譜面・窓の曲の数・推定の幅のうち上限より上の割合
              'ss',               # BL＋SS のセットだけ: ScoreSaber の分（both.py。譜面の ID・★・自己ベスト・PP・増える総PP など）
              'hash')             # 譜面のハッシュ（曲のカバー画像 /cover/<hash>.jpg。出力にも使う）
# 保存するリストの曲（出力・リプレイの頭を読むのに使う物も）。parts（推定の内訳）は出力の記録に残すだけで、画面には出さない
_KEEP_KEYS = _ITEM_KEYS + ('score_id', 'replay_url', 'parts')
_LIST_KEYS = ('slots', 'short', 'counts', 'summary', 'filters', 'similarCount', 'fewSimilar', 'noClear', 'range', 'calc')
# リストの中身に効かない設定（変えても作り直さない）
_NOT_LIST_KEYS = ('neighbor_display', 'beat_saber_dir', 'playerdata_path', 'output_filename', 'playlist_title',
                  'auto_refresh_hours', 'fetch_song_details', 'update_check', 'update_skip', 'stats_notice', 'lang', 'ui_scale', 'active_preset',
                  'home_source', 'ss_target_country_rank', 'home_improved_width', 'play_volume')


def _item(c):
    return {k: c.get(k) for k in _ITEM_KEYS}


def _calc_info(model, view):
    """開いた欄の説明に使う数値: 自分の★の範囲の上端と、その上で★1 あたり下げる精度・クリアの見込みの元にした日数・
    モードの★の換算の倍率（上端と下げ方は換算した★の値。画面がその曲のモードの★に直して出す）"""
    c = model.clear
    return {'starHi': model.star_hi, 'drop': beyond_drop(model, view.values()), 'starScale': model.star_scale,
            'clearDays': c.days if c else None, 'clearFails': c.fails if c else None}


def _sess(pid):
    """そのセットの一時的な操作（呼ぶ側で _session_lock を持つ）"""
    return SESSION.setdefault(pid, {'removed': set(), 'added': set()})


def _other_songs(view):
    """このセットの exclude_other_sets がオンなら、ほかのセットのうちオンのセットの保存したリストの曲（items）の hash（候補から外す。
    別難易度も外れる）。見るのは同じ取り先のセットと、BL＋SS のセット（_both_songs）。保存したリストは作った時のまま残るので、先に作った（作り直した）
    セットが先に選ぶ。BL＋SS のセットだけは、後から作っても BeatLeader・ScoreSaber のセットの曲を避けない（2026-12-20 に利用者と決めた。
    両方でランクの曲しか入れられないので、先に選ばせる）"""
    v = view.values()
    if not v['exclude_other_sets']:
        return set()
    src = _source(view)
    # 取り先の違うセット（その DB に保存したリストが無い・あっても前の取り先の古い物）は見ない
    out = set() if src == sources.BOTH else _both_songs(v)
    for p in SETTINGS.presets():
        if p['id'] != view.preset and p['values']['exclude_other_sets'] and p['source'] == src:
            out |= _list_songs(p['id'], _store(view))
    return out


def _both_songs(v):
    """BL＋SS のセット（exclude_other_sets がオンの物）の保存したリストの曲の hash。v は曲を避ける側のセットの値（オフなら避けない）"""
    out = set()
    for p in SETTINGS.presets() if v['exclude_other_sets'] else ():
        if p['source'] == sources.BOTH and p['values']['exclude_other_sets']:
            out |= _list_songs(p['id'], STORE, made_as=sources.BOTH)
    return out


def _list_songs(pid, store, made_as=None):
    """セット pid の保存したリストの曲の hash。made_as を渡すと、その取り先で作ったリストだけ（取り先を変えたばかりで、まだ作り直していない
    前の取り先のリストを見ない。BeatLeader と BL＋SS は同じ DB に置くので）"""
    row = store.q1('SELECT settings, payload FROM rec_lists WHERE preset=?', (pid,))
    lst = _saved_list(row['payload']) if row else None
    if not lst or (made_as and _made_as(row['settings']) != made_as):
        return set()
    return {c['hash'] for c in lst['items'] if c.get('hash')}


def _made_as(conf):
    """保存したリストの「作った時の設定」（_list_settings）→ その時の取り先"""
    try:
        return sources.of(json.loads(conf))
    except (TypeError, ValueError):
        return sources.BL


def _other_plays(view):
    """クールダウンで合わせて数える、もう片方の取り先の遊んだ日と自己ベスト（assemble.read_other_plays。BeatLeader・BL＋SS のセットには
    ScoreSaber の、ScoreSaber のセットには BeatLeader の）。ScoreSaber を使っていない人（ss_player_id が空）では、ScoreSaber の DB の
    ファイルが残っていても見ない（None）"""
    v = view.values()
    other = sources.other_of(sources.of(v))
    player = sources.player_of(v, other)
    if not player:
        return None
    return read_other_plays(_store(view), _ss_if_any() if other == sources.SS else STORE, player)


def _assembled(view, keep_ids=None):
    """今のデータで組み立てる。keep_ids を渡すと、その曲だけのリストになるように組み立てる（入れ替えと同じ仕組みで入れ、
    ほかは外す。_seed_list）。ほかのセットと同じ曲を入れない時（_other_songs）は、その曲を外す集合を別に渡す（SESSION とは混ぜない）"""
    model, est = _engine(view).get(view)
    if model is None:
        return None, None
    with _session_lock:
        ss = _sess(view.preset)
        sess = {'removed': set(ss['removed']), 'added': set(ss['added'])}
    if keep_ids is not None:
        sess = {'removed': {c['leaderboard_id'] for c in est} - set(keep_ids), 'added': set(keep_ids)}
    return model, assemble(est, model, view, _store(view), sess, other_songs=_other_songs(view), never_keys=_never_keys(),
                           other_plays=_other_plays(view))


def _make_list(view, keep_ids=None):
    """今のデータで組み立てたリスト（保存する形）。データが無ければ None"""
    model, res = _assembled(view, keep_ids)
    if res is None:
        return None
    return _as_list(model, view, res)


def _as_list(model, view, res):
    """組み立てた結果（assemble）→ 保存する形のリスト（_make_list と、交互に選ぶ時の _draft）"""
    keep = lambda c: {k: c.get(k) for k in _KEEP_KEYS}
    return {'items': [keep(c) for c in res['items']], 'runnersUp': [keep(c) for c in res['runnersUp']],
            'slots': res['slots'], 'short': res['short'], 'counts': res['counts'], 'summary': res['summary'],
            'filters': res['filters'], 'similarCount': len(model.similar),
            # 見込みの数字の確かさ（画面の「目安です」）: 似ている人が足りない・クリアの見込みが無い（全部クリアできる扱いの数字になる）
            'fewSimilar': model.few_similar, 'noClear': model.clear is None,
            'range': model.range, 'calc': _calc_info(model, view)}


def _list_settings(view):
    """リストを作った時の設定（変わったら作り直す）。取り先で使わない方のプレイヤー（BeatLeader のセットの ss_player_id など）は入れない
    （BL＋SS のセットはどちらのプレイヤーも効くので両方入れる）"""
    v = view.values()
    skip = set(_NOT_LIST_KEYS) | {sources.other_player_key(sources.of(v))}
    return json.dumps({k: v[k] for k in v if k not in skip}, ensure_ascii=False, sort_keys=True)


def _same_list_settings(stored, conf):
    """保存したリストを作った時の設定（JSON）と今の設定（_list_settings）が同じか。版が変わって設定の項目が増えた・減った
    だけでは作り直さない: 今は無い項目（なくした項目）は数えず、保存した時に無かった項目は初期値だったとみなす
    （2026-10-18: 項目を足した・なくした版に替えるたびに、作った時のまま残すはずのリストが作り直されていた）"""
    if stored == conf:
        return True
    try:
        old, new = json.loads(stored), json.loads(conf)
    except (TypeError, ValueError):
        return False
    if not isinstance(old, dict):
        return False
    return all(old.get(k, SPEC[k]['default'] if k in SPEC else None) == v for k, v in new.items())


def _saved_list(payload):
    """保存したリストの JSON → リスト。読めない・形が違う（JSON としては読めても items などが無い）なら None"""
    try:
        lst = json.loads(payload)
    except (TypeError, ValueError):
        return None
    if not isinstance(lst, dict) or not all(
            isinstance(lst.get(k), list) and all(isinstance(c, dict) and c.get('leaderboard_id') for c in lst[k])
            for k in ('items', 'runnersUp')):
        return None
    return lst


def _seed_list(view, live):
    """保存したリストがまだ無い時（この仕組みを足した版に替えた時など）に、そのセットで前回出力した曲のリストを作る（前回出した
    リストの理由を見直せるように。数値は今のデータで計算し直す）。出力が無い・今のリストと同じ曲なら None"""
    st = _store(view)
    e = st.q1('SELECT e.run_id FROM exports e JOIN recommendation_runs r ON r.run_id=e.run_id WHERE r.preset=? '
              'ORDER BY e.exported_at DESC, e.rowid DESC LIMIT 1', (view.preset,))
    if not e:
        return None
    ids = {r['leaderboard_id'] for r in st.q('SELECT leaderboard_id FROM recommendation_items WHERE run_id=? AND exported=1',
                                             (e['run_id'],))}
    if not ids or ids == {c['leaderboard_id'] for c in live['items']}:
        return None
    lst = _make_list(view, keep_ids=ids)
    if lst is None or not lst['items']:
        return None
    # ほかの曲は全部外して組み立てたので、次点・候補の数・フィルタの数は今のリストの物にする
    lst.update(runnersUp=[c for c in live['runnersUp'] if c['leaderboard_id'] not in ids], counts=live['counts'], filters=live['filters'])
    return lst


def _lists(view, rebuild=False, keep_order=False):
    """(保存したリスト, 今のデータで作ったリスト)。保存したリストは {made_at, data_at, list}。
    保存した物が無い・リストに効く設定が変わった・rebuild の時は、今の物を保存し直す（保存した物が無い時だけは前回の出力の曲で。
    _seed_list）。データが無ければ (None, None)。
    作り直した時の並び（items の順＝書き出す順）は基本の並び（order.default_order）。keep_order（画面の操作）の時は、保存して
    あったリストの手で並べた順を保ち、新しく入った曲だけを基本の並びの位置に入れる（order.merge_order。設定が変わっていれば基本の並び）"""
    live = _make_list(view)
    if live is None:
        return None, None
    conf = _list_settings(view)
    row = _store(view).q1('SELECT made_at, data_at, settings, payload FROM rec_lists WHERE preset=?', (view.preset,))
    if row and not rebuild and _same_list_settings(row['settings'], conf):
        lst = _saved_list(row['payload'])
        if lst is not None:   # 壊れていれば作り直す
            return {'made_at': row['made_at'], 'data_at': row['data_at'], 'list': lst}, live
    lst = (_seed_list(view, live) if row is None and not rebuild else None) or live
    old = _saved_list(row['payload']) if keep_order and row and _same_list_settings(row['settings'], conf) else None
    items = order.merge_order([c['leaderboard_id'] for c in old['items']], lst['items']) if old else order.default_order(lst['items'])
    return _store_list(view, {**lst, 'items': items}), live


def _store_list(view, lst):
    """リスト（保存する形）をそのセットの保存したリストにする。返り値は {made_at, data_at, list}。並び（items の順）が書き出す順"""
    st = _store(view)
    saved = {'made_at': int(time.time()), 'data_at': int(st.meta('last_run_at') or 0), 'list': lst}
    with st.tx():
        st.conn.execute('INSERT OR REPLACE INTO rec_lists(preset, made_at, data_at, settings, payload) VALUES(?,?,?,?,?)',
                        (view.preset, saved['made_at'], saved['data_at'], _list_settings(view),
                         json.dumps(lst, ensure_ascii=False)))
    return saved


def _drop_from_saved(lid, except_preset, store=None):
    """「今後出さない」にした曲を、ほかのセットの保存したリストからも抜く（全部のセットを書き込む時に入らないように）。
    ほかの曲はそのまま（代わりに入る曲は、そのセットを開いた時の「作り直す」の知らせで選んでもらう）。
    取り先をまたいで同じ曲（hash・モード・難易度）も抜く（store は lid の譜面のある DB。省くと BeatLeader の DB）"""
    lb = (store or STORE).q1('SELECT hash, mode, difficulty FROM leaderboards WHERE leaderboard_id=?', (lid,))
    key = sources.song_key(lb['hash'], lb['mode'], lb['difficulty']) if lb else None
    for st in _stores():
        with st.tx():
            for row in st.conn.execute('SELECT preset, payload FROM rec_lists WHERE preset<>?', (except_preset,)).fetchall():
                lst = _saved_list(row['payload'])
                hit = lambda c: (c['leaderboard_id'] == lid and st is (store or STORE)) or (
                    key is not None and c.get('hash') and sources.song_key(c.get('hash'), c.get('mode'), c.get('difficulty')) == key)
                if lst is None or not any(hit(c) for c in lst['items'] + lst['runnersUp']):
                    continue
                for k in ('items', 'runnersUp'):
                    lst[k] = [c for c in lst[k] if not hit(c)]
                st.conn.execute('UPDATE rec_lists SET payload=? WHERE preset=?', (json.dumps(lst, ensure_ascii=False), row['preset']))


def _songs(ids, store=None):
    """譜面の ID → [{id, song, difficulty, mode}]（並びはそのまま。名前を出すため）。store は譜面の DB（省くと BeatLeader）"""
    if not ids:
        return []
    rows = (store or STORE).q('SELECT leaderboard_id, song_name, difficulty, mode FROM leaderboards WHERE leaderboard_id IN (%s)'
                              % ','.join('?' * len(ids)), list(ids))
    by = {r['leaderboard_id']: r for r in rows}
    return [{'id': i, 'song': (by.get(i) or {}).get('song_name') or i, 'difficulty': (by.get(i) or {}).get('difficulty'),
             'mode': (by.get(i) or {}).get('mode')} for i in ids]


def _pending(saved, live, store=None):
    """今のデータで作り直すと変わる所（変わらなければ None）。in/out は入る・外れる曲、same は曲は同じで数値だけ変わる"""
    st = store or STORE
    sig = lambda c: (c['leaderboard_id'], round(c['est_acc'] or 0, 4), round(c['gain'] or 0, 2), round(c.get('best_acc') or 0, 4),
                     round((c.get('ss') or {}).get('gain') or 0, 2))   # BL＋SS のセットは ScoreSaber の増えも
    old, new = saved['list']['items'], live['items']
    if sorted(map(sig, old)) == sorted(map(sig, new)):
        return None
    o, n = [c['leaderboard_id'] for c in old], [c['leaderboard_id'] for c in new]
    return {'in': _songs([x for x in n if x not in o], st), 'out': _songs([x for x in o if x not in n], st), 'same': sorted(o) == sorted(n),
            'dataAt': int(st.meta('last_run_at') or 0)}


def _last_export(preset, items, store=None):
    """そのセットで最後に出力したリストとの違い。出した曲のうち今のリストに無い物（dropped）と、出した時刻・方法"""
    st = store or STORE
    e = st.q1('SELECT e.run_id, e.exported_at, e.method, e.path FROM exports e JOIN recommendation_runs r ON r.run_id=e.run_id '
                 'WHERE r.preset=? ORDER BY e.exported_at DESC, e.rowid DESC LIMIT 1', (preset,))
    if not e:
        return None, set()
    ids = [r['leaderboard_id'] for r in st.q('SELECT leaderboard_id FROM recommendation_items WHERE run_id=? AND exported=1',
                                             (e['run_id'],))]
    cur = {c['leaderboard_id'] for c in items}
    app = (e['path'] or '').split(':')[0] if e['method'] == 'oneclick' else None   # ワンクリックの記録は「アプリ: ファイル名」
    return {'at': e['exported_at'], 'method': e['method'] or 'write', 'app': app, 'n': len(ids),
            'dropped': _songs([x for x in ids if x not in cur], st)}, set(ids)


def _replay_urls(items, store=None):
    """保存したリストの曲（プレイ済み）→ {スコアの ID: リプレイの URL}。リストを作った時に URL が無かった曲（その後の取得で入った）は、
    同じスコアの ID の今の行から補う（ID が同じなら同じプレイ。2026-10-17: 取得が終わる前に保存したリストで JD が出なかった）"""
    urls = {c['score_id']: c.get('replay_url') for c in items if c.get('kind') == 'played' and isinstance(c.get('score_id'), int)}
    miss = [sid for sid, url in urls.items() if not url]
    if miss:
        rows = (store or STORE).q('SELECT score_id, replay_url FROM scores WHERE player_id=? AND replay_url IS NOT NULL AND score_id IN (%s)'
                                  % ','.join('?' * len(miss)), (SETTINGS.values()['player_id'], *miss))
        urls.update({r['score_id']: r['replay_url'] for r in rows})
    return urls


def _screen_items(items, exported=None, store=None, player=None, source=sources.BL):
    """保存したリストの曲 → 画面に出す形。自己ベストの時の JD・RT（リプレイの頭から読んだ物）と、前回の出力に入っていたかを足す。
    jd_state: ok / wait（まだ読んでいない）/ nourl（リプレイの URL が次の取得の後に入る）/ none（読めなかった）/
    changed（リストを作った後に自己ベストが変わり、作った時のプレイのリプレイが分からない）。
    ScoreSaber のセット（source が 'ss'）は JD・RT を足さない（アプリは ScoreSaber のリプレイのファイルを読まない）。BL＋SS のセットは BeatLeader と同じ"""
    if source == sources.SS:
        out = []
        for c in items:
            x = _item(c)
            if exported is not None:
                x['in_export'] = c['leaderboard_id'] in exported
            out.append(x)
        return out
    st = store or STORE
    info = replay.known(st, [c.get('score_id') for c in items])
    urls = _replay_urls(items, st)
    lids = [c['leaderboard_id'] for c in items if c.get('kind') == 'played']
    now_sid = {r['leaderboard_id']: r['score_id'] for r in st.q(
        'SELECT leaderboard_id, score_id FROM scores WHERE player_id=? AND leaderboard_id IN (%s)' % ','.join('?' * len(lids)),
        (player or SETTINGS.values()['player_id'], *lids))} if lids else {}
    out = []
    for c in items:
        x = _item(c)
        if c.get('kind') == 'played':
            r = info.get(c.get('score_id'))
            if r:
                x['jd'], x['jd_state'] = r['jd'], 'ok' if r['status'] == 'ok' else 'none'
            elif urls.get(c.get('score_id')):
                x['jd'], x['jd_state'] = None, 'wait'
            else:
                sid = now_sid.get(c['leaderboard_id'])
                x['jd'], x['jd_state'] = None, 'changed' if sid and c.get('score_id') and sid != c['score_id'] else 'nourl'
            x['rt'] = replay.rt_ms(x['jd'], c.get('njs'), c.get('best_mods'))
        if exported is not None:
            x['in_export'] = c['leaderboard_id'] in exported
        out.append(x)
    return out


def _rec_payload(view, rebuild=False, keep_order=False, **extra):
    """おすすめ画面に出す物。manualOrder は、一覧の並び（＝書き出す順）が基本の並びと違うか（「基本の並びに戻す」を押せるか）"""
    saved, live = _lists(view, rebuild, keep_order)
    src = _source(view)
    if saved is None:   # source: ScoreSaber・BL＋SS のセットなら、画面は ScoreSaber のデータが無い時の案内を出す
        return {'hasData': False, 'preset': view.preset, 'source': src}
    lst = saved['list']
    v = view.values()
    st, pl = _store(view), sources.player_of(v)
    with _session_lock:
        removed = len(_sess(view.preset)['removed'])
    exp, exported = _last_export(view.preset, lst['items'], st)
    # ★の範囲を選ぶ参考（このセットのモードで最近クリアした曲の★。assemble.recent_stars）は、リストの中身ではなく次に値を選ぶ
    # 材料なので今のデータの物にする（保存したリストが前の版で作った物＝参考が無い時にも出るように）
    filters = {**(lst.get('filters') or {}), 'recentStars': (live.get('filters') or {}).get('recentStars')}
    # gameTitle: ゲームの中のプレイリスト名（頭に [BL]・[SS]・[BL+SS] の印。書き出す時と同じ sources.game_title）
    return {'hasData': True, 'preset': view.preset, 'source': src, 'gameTitle': _game_title(v), **{k: lst.get(k) for k in _LIST_KEYS},
            'filters': filters, 'items': _screen_items(lst['items'], exported if exp else None, st, pl, src),
            'runnersUp': _screen_items(lst['runnersUp'], None, st, pl, src),
            'madeAt': saved['made_at'], 'dataAt': saved['data_at'], 'lastExport': exp, 'pending': _pending(saved, live, st),
            'manualOrder': not order.is_default(lst['items']),
            'removed': removed, 'neverCount': len(_never_keys()), **extra}


@api('recommend')
def _api_recommend(body):
    view = _view(body)
    if _source(view) != sources.BL:   # 枠を切り替えた後の入れ直しが残っていれば先に（前の★の範囲・PP のリストを出さない。ふだんは印を見るだけ）
        try:
            ss_realm_followup()
        except Exception:   # 入れ直せなくても、リストは今のデータで出す
            log.exception('scoresaber realm followup failed')
    return _rec_payload(view)


# ---- 組のセットを交互に選ぶ（組＝exclude_other_sets がオンのセットどうし。難しさ違いのセットを遊び比べる時） ----
# 組のセットどうしは同じ曲（別難易度も）を入れないので、先に作ったセットが先に良い曲を取ると、比べる時にそのセットが有利になる。
# そこで組全部を作る時は1曲ずつ交互に選ぶ（2026-10-18 に利用者が決めた）。順はスネーク（A, B, B, A, A, B, …。3つなら
# A, B, C, C, B, A, A, …）で、最初に選ぶ有利を打ち消す。最初に選ぶのは易しいセット。交互に選ぶのは、難しさ違いのセットを作った時と、
# 組のセットの「作り直す」で利用者が「組のセット全部を交互に選び直す」を選んだ時と、「全部のセットを作り直す」の時（_rebuild_all）だけ。
# 条件の変更での作り直しと「このセットだけ作り直す」は今までどおり、ほかのセットの保存したリストの曲を外してそのセットだけを作る（_other_songs）

def _group_ids(source=None):
    """組のセットの id（選ぶ順）。易しい順（DIFFICULTY の並び）で、どの段階とも合わないセット（カスタム）は後ろ。同じ段階どうしは id の順。
    組は取り先ごと（ScoreSaber のセットは ScoreSaber のセットどうし・BeatLeader は BeatLeader どうし。2026-12-09 に利用者が決めた。BL＋SS も
    BL＋SS どうし）。
    source を省くと、画面で開いているセットの取り先の組"""
    levels = list(DIFFICULTY)
    source = source or sources.of(SETTINGS.values())

    def key(p):
        lv = difficulty_of(p['values'])
        return levels.index(lv) if lv in levels else len(levels), int(p['id'][1:])
    return [p['id'] for p in sorted((p for p in SETTINGS.presets() if p['values']['exclude_other_sets']
                                     and sources.of(p['values']) == source), key=key)]


def _draft(views):
    """組のセット（views。選ぶ順）のリストを1曲ずつスネークの順に選んで作り、保存する。返り値は {セットの id: 保存したリスト}
    （データが無ければ何もせずに None）。
    1曲を選ぶ時は、そのセットがもう選んだ曲を入れ替えと同じ仕組み（SESSION の added）で必ず入れ、ほかのセットが選んだ曲の hash を
    other_songs で外して、そのセットの曲数のまま組み立て（assemble）、新しく入った曲のうち並び順の値が一番高い曲を取る。なので
    そのセットの条件（プレイ済みの比率の枠・挑戦枠・pass の上限・クリアの見込みの下限・同じ曲の別難易度・クールダウンなど）はそのまま
    効き、取り合う曲が無ければ、ふつうに作った時と同じリストになる。
    曲数を「選んだ数＋1」にして組み立てると、何曲目にプレイ済みと未プレイのどちらを取るかが比率の丸めで決まってしまう（比率 50% なら
    1曲目は必ずプレイ済み）ので、最後の曲数の枠のうちまだ空いている所から、一番値の高い曲を取る形にした。
    固定した曲・入れ替えで入れた曲は最初から入る（順番は使わない。ほかのセットはその曲も外す）。選べる曲が無くなったセットは飛ばす。
    BeatLeader の組・ScoreSaber の組では、組の外の BL＋SS のセットの保存したリストの曲（_both_songs）も最初から外す"""
    sets = []
    never = _never_keys()
    plays = {}   # 取り先 → もう片方の取り先の遊んだ日（_other_plays。何度も組み立てるので、読むのは1回だけ）
    for v in views:
        model, est = _engine(v).get(v)
        if model is None:
            return None
        with _session_lock:
            ss = _sess(v.preset)
            sess = {'removed': set(ss['removed']), 'added': set(ss['added'])}
        src = _source(v)
        if src not in plays:
            plays[src] = _other_plays(v)
        common = {'never_keys': never, 'other_plays': plays[src]}   # どの組み立てにも同じ物を渡す
        first = assemble(est, model, v, _store(v), sess, **common)
        fixed = [c for c in first['items'] if c['pick'] != 'auto']   # 固定・入れ替えの曲（どのフィルタよりも優先して入る）
        sets.append({'view': v, 'model': model, 'est': est, 'sess': sess, 'common': common, 'size': v.values()['playlist_size'],
                     'outside': set() if src == sources.BOTH else _both_songs(v.values()),
                     'rank': {c['leaderboard_id']: i for i, c in enumerate(est)},   # est は並び順の値の高い順
                     'have': {c['leaderboard_id'] for c in fixed}, 'hashes': {c['hash'] for c in fixed}, 'picks': [], 'done': False})

    def build(x):
        """x のもう選んだ曲を必ず入れ、ほかのセットの曲を外して組み立てる"""
        sess = {'removed': x['sess']['removed'], 'added': x['sess']['added'] | set(x['picks'])}
        others = x['outside'].union(*(y['hashes'] for y in sets if y is not x))
        return assemble(x['est'], x['model'], x['view'], _store(x['view']), sess, other_songs=others, **x['common']), others

    turn = 0
    while not all(x['done'] for x in sets):
        for x in sets if turn % 2 == 0 else sets[::-1]:   # スネーク: 0..n-1, n-1..0, 0..n-1, …
            if x['done']:
                continue
            new = [c for c in build(x)[0]['items'] if c['leaderboard_id'] not in x['have']] if len(x['have']) < x['size'] else []
            if not new:   # 曲数に届いた・選べる曲が無くなった
                x['done'] = True
                continue
            c = min(new, key=lambda c: x['rank'][c['leaderboard_id']])
            x['picks'].append(c['leaderboard_id'])
            x['have'].add(c['leaderboard_id'])
            x['hashes'].add(c['hash'])
        turn += 1

    out = {}
    for x in sets:
        v, est, model, picks = x['view'], x['est'], x['model'], set(x['picks'])
        res, others = build(x)
        # assemble は、固定した曲が片方の区分の枠を超えていると、もう片方の空いた枠（候補が足りなければ超えた方の区分の曲）を
        # 曲数を見ずに足す。選んだ曲は全部「固定」の扱いなので、足された曲（extra）が出ることがある。リストは選んだ曲だけにして
        # （ほかを全部外して組み立てる。まとめの数値もこれで）、足された曲は次点の先頭の候補に回す
        extra = [c for c in res['items'] if c['leaderboard_id'] not in x['have']]
        kept = assemble(est, model, v, _store(v), {'removed': {c['leaderboard_id'] for c in est} - x['have'],
                                                   'added': x['sess']['added'] | picks}, other_songs=others, **x['common'])
        runners = sorted([{k: c[k] for k in c if k != 'pick'} for c in extra] + res['runnersUp'],
                         key=lambda c: x['rank'][c['leaderboard_id']])[:RUNNERS_UP]
        # 候補の数・フィルタで外した数は、ほかのセットの曲を外してふつうに作った時の物（そのセットだけ作り直した時と同じ数え方）
        plain = assemble(est, model, v, _store(v), x['sess'], other_songs=others, **x['common'])
        lst = _as_list(model, v, {**kept, 'runnersUp': runners, 'counts': plain['counts'],
                                  'items': [{**c, 'pick': 'auto'} if c['leaderboard_id'] in picks else c for c in kept['items']],
                                  'filters': {**plain['filters'], 'challenge': kept['filters']['challenge']}})
        out[v.preset] = _store_list(v, {**lst, 'items': order.default_order(lst['items'])})
    return out


@api('recommend/rebuild')
def _api_recommend_rebuild(body):
    """今のデータで作り直す（画面の「作り直す」）。group: true なら、このセットの組（exclude_other_sets がオンのセットどうし）を
    全部、交互に選び直す（_draft。ほかのセットの保存したリストも変わる）。組でない（このセットがオフ・ほかにオンのセットが無い）
    時の group: true は bad-request。返り値は開いているセットの recommend と同じ形（組全部の時は、選び直したセットの id の並び group も）"""
    view = _view(body)
    group = body.get('group')
    if group is not None and not isinstance(group, bool):
        raise ApiError('bad-request')
    if not group:
        return _rec_payload(view, rebuild=True)
    ids = _group_ids(_source(view))
    if view.preset not in ids or len(ids) < 2:
        raise ApiError('bad-request')
    _draft([SETTINGS.view(p) for p in ids])
    return _rec_payload(view, group=ids)


def _rebuild_all(only=None):
    """使っているセット（アーカイブを除く）全部のリストを、今のデータで作り直して保存する（2026-12-16 の利用者の要望）。組のセットが2つ以上ある
    取り先は組を交互に選び直し（_draft）、残りのセットは1つずつ作り直す（_lists の rebuild）＝「組を交互に選び直す」と個別の「作り直す」を
    全部した時と同じ結果。出力はしない（出力の記録も付けない）。1つの組・1つのセットが作れなくても残りは続ける。
    課題曲リスト（アーカイブを除く・曲がある物）の今回のプレイリストも作り直す（practice）。
    作る順は BL＋SS のセット（組・1つずつとも）→ 残り（BeatLeader・ScoreSaber のセットが、新しい BL＋SS のリストの曲を避けられるように）。
    only（取り先の並び）を渡すと、その取り先のセットだけ（課題曲リストも作り直さない。ScoreSaber の枠を切り替えた後＝ss_realm_followup）。
    返り値は {groups: {取り先: 交互に選んだ組の id（選ぶ順）}, single: [1つずつ作り直した id], practice: [作り直した課題曲リストの番号],
    failed: [{preset, name, source, error}]（課題曲リストは preset・source の代わりに practice＝番号）}。
    error は no-data（その取り先のデータがまだ無い）・no-ss-player（ScoreSaber のプレイヤーがいない）・no-preset（計算の間に消した・しまった）・
    internal（想定外の失敗。ログに残す）"""
    sets = {p['id']: p for p in SETTINGS.presets(brief=True) if only is None or p['source'] in only}
    groups, single, failed = {}, [], []

    def make(src, ids, fn):
        """fn() でセット ids を作る。作れたら True（作れなければ failed に足す）"""
        try:
            error = None if fn() else 'no-ss-player' if src != sources.BL and not SETTINGS.values()['ss_player_id'] else 'no-data'
        except SettingsError as e:
            error = e.code
        except Exception:
            log.exception('rebuild %s failed', ids)
            error = 'internal'
        if error:
            failed.extend({'preset': i, 'name': sets[i]['name'], 'source': src, 'error': error} for i in ids)
        return not error

    def singles(ids):
        for i in ids:
            if make(sets[i]['source'], [i], lambda: _lists(SETTINGS.view(i), rebuild=True)[0]):
                single.append(i)

    rest = list(sets)
    for src in sources.SET_SOURCES:   # BL＋SS が先
        ids = [i for i in _group_ids(src) if i in sets]
        if len(ids) >= 2:
            rest = [i for i in rest if i not in ids]
            if make(src, ids, lambda: _draft([SETTINGS.view(i) for i in ids])):
                groups[src] = ids
        if src == sources.BOTH:
            singles([i for i in rest if sets[i]['source'] == src])
            rest = [i for i in rest if sets[i]['source'] != src]
    singles(rest)
    done = []
    for x in _practice_jobs() if only is None else ():
        try:
            PRACTICE.rebuild(x['id'])
            done.append(x['id'])
        except Exception as e:
            if not isinstance(e, practice.PracticeError):
                log.exception('rebuild practice %s failed', x['id'])
            failed.append({'practice': x['id'], 'name': x['name'], 'error': e.code if isinstance(e, practice.PracticeError) else 'internal'})
    return {'groups': groups, 'single': single, 'practice': done, 'failed': failed}


@api('recommend/rebuild-all')
def _api_recommend_rebuild_all(body):
    """全部のセットを今のデータで作り直す（画面の「全部のセットを作り直す」）。作り直すセットと作り方はサーバーが決める（_rebuild_all）。
    画面から受け取るのは開いているセット（preset）だけで、返り値はそのセットの recommend と同じ形＋結果（groups・single・practice・failed）。
    開いているセットが作れなかった時は hasData: false（理由は failed）"""
    view = _view(body)
    src = _source(view)
    out = _rebuild_all()
    if any(x.get('preset') == view.preset for x in out['failed']):
        return {'hasData': False, 'preset': view.preset, 'source': src, **out}
    return {**_rec_payload(view), **out}


@api('recommend/replays')
def _api_recommend_replays(body):
    """画面のリスト（と次点）のプレイ済みの曲の、自己ベストのリプレイの頭を読んで JD を出す（まだ読んでいない分だけ）"""
    view = _view(body)
    saved, _ = _lists(view)
    if saved is None:
        return {'hasData': False, 'preset': view.preset, 'source': _source(view)}
    if _source(view) == sources.SS:   # ScoreSaber のリプレイの頭（JD）は読まない
        return _rec_payload(view, replayFailed=0)
    urls = _replay_urls(saved['list']['items'] + saved['list']['runnersUp'])
    failed = replay.ensure(STORE, list(urls.items()), USER_AGENT)
    return _rec_payload(view, replayFailed=failed)


def _lb_exists(lid, store=None):
    return isinstance(lid, str) and (store or STORE).q1('SELECT 1 AS x FROM leaderboards WHERE leaderboard_id=?', (lid,)) is not None


def open_browser(url):
    """ページを既定のブラウザで開く（テストでは差し替える）。開けなければ OSError。
    外を起動するのは core/launch.py を通す（exe 版の DLL の探し先を引き継がせない）"""
    launch.start(url)


@api('open/beatleader')
def _api_open_beatleader(body):
    """BeatLeader のページをブラウザで開く。leaderboard＝その譜面のランキング（自分のリプレイは下の open/replay）。
    画面からは譜面の ID だけを受け取り、URL はここで組み立てる（任意のページを開く口にしない）"""
    lid, what = body.get('id'), body.get('what')
    if not _lb_exists(lid) or what != 'leaderboard':
        raise ApiError('bad-request')
    return _open_page(bl.leaderboard_url(lid))


def _open_page(url):
    try:
        open_browser(url)
    except OSError as e:
        raise ApiError('open-failed', detail=str(e))
    return {}


@api('open/scoresaber')
def _api_open_scoresaber(body):
    """ScoreSaber のこの譜面のランキングのページをブラウザで開く（ScoreSaber のセットの一覧の「ScoreSaber でこの譜面のランキングを見る」）。
    画面からは譜面の ID と種類（leaderboard だけ。自分のリプレイは下の open/replay）だけを受け取り、URL は core/fetch/scoresaber.py が
    組み立てる（任意のページを開く口にしない）。譜面は ScoreSaber の DB にある物だけ"""
    lid, what = body.get('id'), body.get('what', 'leaderboard')
    st = _ss_if_any()
    if what != 'leaderboard' or st is None or not _lb_exists(lid, st):
        raise ApiError('bad-request')
    return _open_page(ssapi.leaderboard_url(lid))


# 自分のリプレイ（画面の部品は web/js/replays.js。調べ方は core/fetch/my_replay.py）。画面から受け取るのは、曲のある取り先（source）・その取り先の
# 譜面の ID（id）・見る取り先（to）だけ（課題曲リストの曲は、source と id の代わりにリストの番号 list と曲の番号 song。手元に譜面が無い＝ランク外の曲でも
# 聞けるように）。スコアの ID と URL は画面に渡さない・画面から受け取らない（任意のページを開く口にしない）
def _replay_call(by_map, by_song, body):
    source, lid, to = body.get('source'), body.get('id'), body.get('to')
    if to not in sources.SOURCES:
        raise ApiError('bad-request')
    keys = _practice_call(PRACTICE.replay_keys, body['list'], body.get('song'), to) if body.get('list') is not None else None
    if keys is None and (source not in sources.SOURCES or not isinstance(lid, str)):
        raise ApiError('bad-request')
    try:
        return by_map(source, lid, to) if keys is None else by_song(keys, to)
    except ValueError:   # 知らない譜面・その取り先のプレイヤーを選んでいない
        raise ApiError('bad-request')


@api('replay/find')
def _api_replay_find(body):
    """その曲の自分のリプレイを to（'bl' / 'ss'）のページで見られるか。state: ok／none（自己ベストが無い）／gone（リプレイが残っていない）／
    unknown（確かめられなかった）。sure が False なら通信の失敗で確かめていない（画面は、曲を開き直した時にもう一度聞く）。
    要る時は相手の API に1回聞くので、数秒かかることがある（画面は取り先ごとに別々に呼ぶ）"""
    got = _replay_call(MY_REPLAYS.find, MY_REPLAYS.find_any, body)
    return {'state': got.state, 'sure': got.sure}


@api('open/replay')
def _api_open_replay(body):
    """その曲の自分のリプレイのページ（to の公式のビューアー）をブラウザで開く。開ける物が無ければ no-replay・確かめられなければ replay-unknown"""
    url, got = _replay_call(MY_REPLAYS.page, MY_REPLAYS.page_any, body)
    if url is None:
        raise ApiError('replay-unknown' if got.state == 'unknown' else 'no-replay')
    return _open_page(url)


@api('recommend/action')
def _api_recommend_action(body):
    """固定（そのセットだけ）・今後出さない（全セット）・外す・入れ替える（そのセットだけ・アプリを閉じるまで）"""
    view = _view(body)
    pid = view.preset
    st = _store(view)   # 印はそのセットの取り先の DB に残す（「今後出さない」は曲の鍵で両方に効く＝sources.never_keys）
    act, lid = body.get('action'), body.get('id')
    if act != 'reset' and not _lb_exists(lid, st):   # reset は曲を指さない（全部外して一覧が空の時は id が無い）
        raise ApiError('bad-request')
    now = int(time.time())
    with _session_lock:
        ss = _sess(pid)
        if act == 'pin':
            with st.tx():
                st.conn.execute("DELETE FROM user_marks WHERE leaderboard_id=? AND mark='never'", (lid,))
                st.conn.execute("INSERT OR REPLACE INTO user_marks(leaderboard_id, mark, preset, updated_at) VALUES(?, 'pin', ?, ?)",
                                (lid, pid, now))
            ss['removed'].discard(lid)
        elif act == 'never':    # どのセットにも出さない（全セットの固定も外す）
            with st.tx():
                st.conn.execute('DELETE FROM user_marks WHERE leaderboard_id=?', (lid,))
                st.conn.execute("INSERT INTO user_marks(leaderboard_id, mark, preset, updated_at) VALUES(?, 'never', '', ?)", (lid, now))
            for x in SESSION.values():
                x['removed'].discard(lid)
                x['added'].discard(lid)
            _drop_from_saved(lid, pid, st)
        elif act == 'unpin':
            with st.tx():
                st.conn.execute("DELETE FROM user_marks WHERE leaderboard_id=? AND mark='pin' AND preset=?", (lid, pid))
        elif act == 'unnever':   # 同じ曲の印は取り先をまたいで全部消す（もう片方の DB で付けた印も）
            _unnever(lid, st)
        elif act in ('remove', 'swap'):   # 今回のリストから外す（固定も外す）／次点と入れ替える
            other = body.get('with')
            if act == 'swap' and not _lb_exists(other, st):
                raise ApiError('bad-request')
            with st.tx():
                st.conn.execute("DELETE FROM user_marks WHERE leaderboard_id=? AND mark='pin' AND preset=?", (lid, pid))
            ss['added'].discard(lid)
            ss['removed'].add(lid)
            if act == 'swap':
                ss['removed'].discard(other)
                ss['added'].add(other)
        elif act == 'reset':    # 外した・入れ替えた分を元に戻す
            ss['removed'].clear()
            ss['added'].clear()
        else:
            raise ApiError('bad-request')
    # 利用者の操作なので、今のデータで作り直す。手で並べた順は保ち、新しく入った曲だけを基本の並びの位置に入れる
    return _rec_payload(view, rebuild=True, keep_order=True)


def _unnever(lid, store):
    """「今後出さない」を外す: その譜面と、両方の DB の同じ曲（sources.song_key）の印を消す"""
    lb = store.q1('SELECT hash, mode, difficulty FROM leaderboards WHERE leaderboard_id=?', (lid,))
    for st in _stores():
        ids = sources.same_song_ids(st, sources.song_key(lb['hash'], lb['mode'], lb['difficulty'])) if lb else []
        ids = set(ids) | ({lid} if st is store else set())
        with st.tx():
            st.conn.executemany("DELETE FROM user_marks WHERE leaderboard_id=? AND mark='never'", [(x,) for x in ids])


@api('recommend/order')
def _api_recommend_order(body):
    """一覧の並び（＝書き出す順）を変える（見出しで並べ替え・ドラッグ・Alt+↑↓）。ids は保存したリストの曲の ID を並べた物で、
    曲の集合が保存したリストの items と同じでなければ bad-request。default: true なら基本の並びに戻す。
    作り直さない（保存したリストの items の順だけを書き換える。作った時刻・元にしたデータの時刻はそのまま）"""
    view = _view(body)
    saved, _ = _lists(view)
    if saved is None:
        return {'hasData': False, 'preset': view.preset, 'source': _source(view)}
    lst = saved['list']
    if body.get('default') is True:
        items = order.default_order(lst['items'])
    else:
        ids, by = body.get('ids'), {c['leaderboard_id']: c for c in lst['items']}
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids) or set(ids) != set(by):
            raise ApiError('bad-request')
        items = [by[i] for i in ids]
    with _store(view).tx() as st:
        st.conn.execute('UPDATE rec_lists SET payload=? WHERE preset=?',
                        (json.dumps({**lst, 'items': items}, ensure_ascii=False), view.preset))
    return _rec_payload(view)


# ---- 出力（Beat Saber に書き込む／BSManager などのワンクリックで入れる／ファイルに保存。どれも振り返りに数える） ----
EXPORT_DESC = {'ja': '%s %s作成 / 国内%s位 / 見込み+%.1fPP・国内%s位',
               'en': '%s Made %s / Country #%s / Est. +%.1fPP → #%s'}
# BL＋SS のセット: 作った日の後に、BeatLeader と ScoreSaber の順位と見込みを並べる
EXPORT_DESC_BOTH = {'ja': ('%s %s作成', ' / %s: 国内%s位・見込み+%.1fPP・国内%s位'),
                    'en': ('%s Made %s', ' / %s: Country #%s, Est. +%.1fPP → #%s')}


def prepare_export(view):
    """出力する中身を作る。出すのは画面に出ている保存したリスト（_lists）。返り値 (model, リスト, 設定の値, .bplist の中身)。
    出す曲が無ければ ApiError"""
    model, _ = _engine(view).get(view)
    saved, _ = _lists(view)
    res = saved and saved['list']
    if not res or not res['items']:
        raise ApiError('nothing-to-export')
    s = view.values()
    sm = res['summary']
    # 名前・説明文の頭に取り先の印（[BL]・[SS]・[BL+SS]。2026-12-09 に利用者が決めた。ゲームの中で BeatLeader と ScoreSaber のリストを見分ける。
    # 国内順位も取り先の物）。設定の playlist_title は印なしのまま（sources.game_title が付ける。頭に同じ印を書いていても二重にしない）
    mark = sources.MARKS[_source(view)]
    # 説明文はゲームの中に出る＝アプリが作る字（日本語の表示なら今までのまま・ほかの言語は英語＝name_lang）
    nums = lambda x: (x['rank'] or '—', x['gain'], x['newRank'] or '—')
    if sm.get('ss'):
        head, part = EXPORT_DESC_BOTH[name_lang()]
        desc = head % (mark, time.strftime('%Y-%m-%d')) + ''.join(part % (k.upper(), *nums(x)) for k, x in ((sources.BL, sm), (sources.SS, sm['ss'])))
    else:
        desc = EXPORT_DESC[name_lang()] % (mark, time.strftime('%Y-%m-%d'), *nums(sm))
    img, typ, _ = cover_of(view.preset)
    content = bplist.build(res['items'], _game_title(s), desc, img, image_type=typ, sync_id=s['output_filename'])
    return model, res, s, content


def _record(view, model, res, s, path, method):
    """出力の記録（次回の振り返りとクールダウンに使う）。★の下限を自動で決めたリスト（star_min が 0）は、その時に決めた下限
    {モード: ★}（assemble.auto_star_min）も star_min_auto として設定の記録に残す（振り返りの条件の行に出す。tools/play_report.py）。
    BL＋SS のセットは ScoreSaber の DB にも残す（_record_ss。次の取得で、それぞれの DB の review.update が自分の取り先の結果を振り返る）"""
    auto = (res.get('filters') or {}).get('starMinAuto')
    if auto is not None:
        s = {**s, 'star_min_auto': auto}
    now = int(time.time())
    review.record_export(_store(view), model, res['items'], res['runnersUp'], s, path, now, preset=view.preset, method=method)
    if _source(view) == sources.BOTH:
        try:
            _record_ss(view, model, res, s, path, now, method)
        except Exception:   # もう出力は済んでいるので、ScoreSaber の振り返りに出ないだけ（出力の失敗にはしない）
            log.exception('scoresaber export record of %s failed', view.preset)


def _record_ss(view, model, res, s, path, now, method):
    """BL＋SS のセットの出力を ScoreSaber の DB に残す: 譜面の ID・PP・増える総PP は ScoreSaber の物（曲の ss）、出力した時点の自己ベストは
    ScoreSaber の自分のスコア（model.ss）。推定精度・クリアの見込みなどは BeatLeader の推定のまま"""
    st = _ss_usable()
    if st is None or model.ss is None:
        raise RuntimeError('no scoresaber data')

    def turn(items):
        return [{**c, 'leaderboard_id': x['id'], 'kind': 'played' if x['best_acc'] is not None else 'unplayed',
                 **{k: x[k] for k in ('best_acc', 'est_pp', 'gain', 'p_up', 'gain_up', 'rank_up')}} for c in items if (x := c.get('ss'))]
    review.record_export(st, model.ss, turn(res['items']), turn(res['runnersUp']), s, path, now, preset=view.preset, method=method)


def _write_file(view, content):
    """Beat Saber のフォルダに書く。view は values() に beat_saber_dir と output_filename を持つ物"""
    try:
        return bplist.write(view, DATA_DIR, content)
    except bplist.OutputError as e:
        raise ApiError(e.code, detail=e.detail)


def _write(view):
    model, res, s, content = prepare_export(view)
    path, copy = _write_file(view, content)
    _record(view, model, res, s, path, 'write')
    return {'path': path, 'copy': copy, 'songs': len(content['songs']), 'items': len(res['items'])}


@api('export')
def _api_export(body):
    """Beat Saber のフォルダの Playlists に書き込む"""
    return _write(_view(body))


def _export_presets(body):
    """全部のセットを出す操作のセット（タブの並び）。本体の source（'bl' / 'ss'）があれば、その取り先のセットだけ（ScoreSaber の準備の
    最後の画面は ScoreSaber のセットだけを出す＝BeatLeader のセットの出力の記録・振り返りを変えない）"""
    src = body.get('source')
    if src is not None and src not in sources.SOURCES:
        raise ApiError('bad-request')
    return [p for p in SETTINGS.presets(brief=True) if src is None or p['source'] == src]


def _export_jobs(body):
    """全部いっぺんに出す物 [(結果に入れる印, 出す物)]: セット（_export_presets。id）の後に、課題曲リスト（_practice_jobs。番号）。
    source で取り先を絞った時（ScoreSaber の準備の最後の画面）は課題曲リストを入れない"""
    jobs = [({'preset': p['id'], 'name': p['name']}, p['id']) for p in _export_presets(body)]
    if body.get('source') is None:
        jobs += [({'practice': x['id'], 'name': x['name']}, x['id']) for x in _practice_jobs()]
    return jobs


@api('export/all')
def _api_export_all(body):
    """全部のセットと課題曲リストを書き込む（source があればその取り先のセットだけ＝_export_jobs）。1つ失敗しても残りは続ける"""
    out = []
    for r, what in _export_jobs(body):
        try:
            r.update(ok=True, **(_practice_write(what) if isinstance(what, int) else _write(SETTINGS.view(what))))
        except ApiError as e:
            r.update(ok=False, error=e.code)
        out.append(r)
    return {'results': out}


@api('oneclick/info')
def _api_oneclick_info(body):
    """ワンクリック（bsplaylist://）を受けるアプリ（BSManager など）。登録が無ければ null"""
    return {'app': oneclick.handler_app()}


def _oneclick_app():
    """ワンクリックを受けるアプリの名前。無ければ ApiError"""
    app = oneclick.handler_app()
    if not app:
        raise ApiError('no-oneclick-app')
    if not SERVER['port']:
        raise ApiError('internal')
    return app


def _hand_over(content, fname):
    """プレイリストを棚に置いてリンクを開く（受けるアプリが起動して読みに来る）。返り値は棚の合言葉"""
    token = SHELF.put(bplist.dumps(content).encode('utf-8'), fname)
    try:
        oneclick.launch(oneclick.link(SERVER['port'], token, fname))
    except OSError as e:
        raise ApiError('launch-failed', detail=str(e))
    return token


def _oneclick(view, app):
    """1つのセットのリンクを開いて app に入れてもらう。返り値 (応答, 合言葉)"""
    model, res, s, content = prepare_export(view)
    fname = s['output_filename']
    token = _hand_over(content, fname)
    _record(view, model, res, s, '%s: %s' % (app, fname), 'oneclick')
    return {'app': app, 'songs': len(content['songs']), 'items': len(res['items'])}, token


@api('export/oneclick')
def _api_export_oneclick(body):
    """BSManager など（bsplaylist:// を受けるアプリ）を起動して入れてもらう。プレイリストはこのサーバーが一時的に配る"""
    view = _view(body)
    return _oneclick(view, _oneclick_app())[0]


ONECLICK_WAIT = 30   # まとめて渡す時に、アプリが前の分を読みに来るのを待つ最長の秒数（アプリが起動していなければ起動する時間も入る）


@api('export/oneclick/all')
def _api_export_oneclick_all(body):
    """全部のセットと課題曲リストをワンクリックで入れてもらう。BSManager はリンクごとに窓を開いて並べて入れるが、起動しきる前に次の
    リンクを渡すと取りこぼすおそれがあるので、アプリが前の分を読みに来てから次を渡す（来なければ、その後は待たない）。
    source があればその取り先のセットだけ（_export_jobs）。1つ失敗しても残りは続ける"""
    jobs = _export_jobs(body)
    app = _oneclick_app()
    out, last, wait = [], None, True
    for r, what in jobs:
        try:
            if last and wait:
                wait = SHELF.wait_fetched(last, ONECLICK_WAIT)
            res, last = _practice_oneclick(what, app) if isinstance(what, int) else _oneclick(SETTINGS.view(what), app)
            r.update(ok=True, **res)
        except ApiError as e:
            r.update(ok=False, error=e.code)
        out.append(r)
    return {'app': app, 'results': out}


def export_for_file(preset):
    """ファイルに保存する中身 (文字列, ファイル名, 保存した後に呼ぶ関数(保存先))。app.py の「名前を付けて保存」から呼ぶ。
    preset はセットの id（文字。None なら開いているセット）か、課題曲リストの番号（数）。だめなら ApiError（code を画面へ返す）"""
    if isinstance(preset, int):
        row, rec, content = _practice_export(preset)
        return bplist.dumps(content), row['filename'], lambda path: PRACTICE.record(row['id'], rec, 'file', path)
    view = _settings_call(SETTINGS.view, preset)
    model, res, s, content = prepare_export(view)
    return bplist.dumps(content), s['output_filename'], lambda path: _record(view, model, res, s, path, 'file')


@api('export/file')
def _api_export_file(body):
    """ファイルに保存（ブラウザで開いている時＝開発中の確認用。exe 版はネイティブの「名前を付けて保存」＝app.py）。
    中身を返し、画面がダウンロードさせる"""
    text, fname, done = export_for_file(_preset_arg(body))
    done('(browser download) ' + fname)
    return {'text': text, 'filename': fname}


# ---- 課題曲リスト（core/practice.py。画面は web/js/screens/practice.js・web/js/practicelists.js。docs/開発メモ/課題曲リスト.md） ----
# 画面から受け取るのは、リストと曲の番号・曲の鍵（取り先と譜面の ID）・セットの id・名前と曲数と選び方・曲を集める所の番号と条件と言葉だけ（場所・URL・
# ファイル名は受け取らない）。
# 今までのセットの保存したリスト・出力の記録・振り返りには触らない（ほかのセットから入れる時に、保存したリストを読むだけ）
def _practice_est():
    """課題曲リストの「伸びそうな順」と推定の表示に使う推定 (取り先, 推定の並び): 使っている BeatLeader のセットの先頭の設定で計算した物
    （無ければ BL＋SS のセット、それも無ければ ScoreSaber のセットの先頭）。データが無ければ並びは空。セットの条件（★の範囲など）は効かない（組み立ての条件なので）"""
    ps = SETTINGS.presets(brief=True)
    p = min(ps, key=lambda p: (sources.BL, sources.BOTH, sources.SS).index(p['source']))   # 同じ取り先なら並びの先頭
    view, src = SETTINGS.view(p['id']), sources.db_of(p['source'])
    return src, (_ss()[1] if src == sources.SS else ENGINE).get(view)[1]   # BL＋SS のセットの設定でも、曲は BeatLeader のランクの全部


def _practice_tabs():
    """タブの並びに出す物（status と、リストを変える操作の応答）: 使っている課題曲リストと、アーカイブした数"""
    return {'practice': [{k: x[k] for k in ('id', 'name', 'songs')} for x in PRACTICE.lists()], 'practiceArchived': len(PRACTICE.lists(True))}


def _practice_jobs():
    """全部いっぺんの操作（作り直す・書き込む・ワンクリック）に入れる課題曲リスト: 使っている（アーカイブを除く）・曲がある物"""
    return [x for x in PRACTICE.lists() if x['songs']]


def _practice_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (practice.PracticeError, SettingsError) as e:
        raise ApiError(e.code, key=e.key)


def _practice_refs(songs):
    """画面から来た曲の鍵 [{source, id}] → [(取り先, 譜面の ID)]。中身は Practice._lookup が手元の DB で確かめる"""
    if not isinstance(songs, list) or not 0 < len(songs) <= practice.MAX_SONGS or not all(isinstance(x, dict) for x in songs):
        raise ApiError('bad-request')
    return [(x.get('source'), x.get('id')) for x in songs]


def _practice_dest(body):
    """曲の送り先: to（今あるリストの番号）か、name（新しく作るリストの名前）。返り値 (番号, 新しく作ったか)"""
    if body.get('name') is not None:
        return _practice_call(PRACTICE.create, body['name']), True
    return body.get('to'), False


def _practice_put(body, put):
    """曲を送り先に入れる（put(送り先の番号) → {added, already}）。入れられなければ、そのために作ったリストは残さない"""
    to, made = _practice_dest(body)
    try:
        out = _practice_call(put, to)
    except ApiError:
        if made:
            PRACTICE.delete(to)
        raise
    return {**out, 'to': to, 'name': _practice_call(PRACTICE.get, to)['name']}


@api('practice/get')
def _api_practice_get(body):
    """課題曲リストの画面に出す物（Practice.state）"""
    return _practice_call(PRACTICE.state, body.get('id'))


@api('practice/create')
def _api_practice_create(body):
    lid = _practice_call(PRACTICE.create, body.get('name'))
    return {'id': lid, **_practice_tabs()}


@api('practice/save')
def _api_practice_save(body):
    """名前・ゲームの中の名前・曲数・選び方・難易度（practice.DIFFS）を変える（changes に変える物だけ）"""
    _practice_call(PRACTICE.save, body.get('id'), body.get('changes'))
    return {**_practice_call(PRACTICE.state, body['id']), **_practice_tabs()}


@api('practice/reorder')
def _api_practice_reorder(body):
    """タブの並びを変える（ids は今ある課題曲リストの番号をちょうど1回ずつ）"""
    _practice_call(PRACTICE.reorder, body.get('ids'))
    return _practice_tabs()


@api('practice/archived')
def _api_practice_archived(body):
    return {'archived': PRACTICE.lists(True)}


@api('practice/archive')
def _api_practice_archive(body):
    _practice_call(PRACTICE.archive, body.get('id'))
    return _practice_tabs()


@api('practice/restore')
def _api_practice_restore(body):
    _practice_call(PRACTICE.restore, body.get('id'))
    return {**_practice_tabs(), 'archived': PRACTICE.lists(True)}


@api('practice/delete')
def _api_practice_delete(body):
    """リストと集めた曲を消す（アーカイブしたリストも）。ゲームに書き込んだファイルには触らない"""
    _practice_call(PRACTICE.delete, body.get('id'))
    return {**_practice_tabs(), 'archived': PRACTICE.lists(True)}


@api('practice/where')
def _api_practice_where(body):
    """「課題曲に入れる」「移す・写す」の小さな画面に出す物（曲の名前と、送り先の課題曲リスト。has はもう入っているか）。
    曲は {source, id}（譜面の鍵）か、{list, song}（課題曲リストの中の曲）"""
    if body.get('list') is not None:
        return _practice_call(PRACTICE.song_where, body['list'], body.get('song'))
    return _practice_call(PRACTICE.where, *_practice_refs([body])[0])


@api('practice/songs/add')
def _api_practice_add(body):
    """曲（songs: [{source, id}]）を課題曲リストに入れる。送り先は to（番号）か name（新しいリストを作って入れる）。
    preset はほかのセットから入れた時のそのセットの id・find は探して入れたか（どこから入れたかの記録だけに使う）"""
    refs, pid = _practice_refs(body.get('songs')), _preset_arg(body)
    origin = 'set:' + _settings_call(SETTINGS.view, pid).preset if pid is not None else 'find' if body.get('find') is True else 'song'
    return {**_practice_put(body, lambda to: PRACTICE.add(to, refs, origin)), **_practice_tabs()}


@api('practice/songs/send')
def _api_practice_send(body):
    """課題曲リスト id の曲 song を、ほかの課題曲リスト（to か name）へ移す（move: true）・写す"""
    if not isinstance(body.get('move'), bool):
        raise ApiError('bad-request')
    out = _practice_put(body, lambda to: PRACTICE.send(body.get('id'), body.get('song'), to, body['move']))
    return {**_practice_call(PRACTICE.state, body['id']), 'sent': out, **_practice_tabs()}


@api('practice/songs/action')
def _api_practice_action(body):
    """課題曲リスト id の曲 song への操作: remove（集めた曲から外す）・undo（外した曲を元に戻す）・always / unalways（毎回必ず入れるの印）・
    skip（今回は外す）・unskip（今回は外した曲を全部戻す。song は要らない）"""
    lid, song = body.get('id'), body.get('song')
    acts = {'remove': lambda: PRACTICE.remove(lid, song), 'undo': lambda: PRACTICE.undo(lid, song), 'always': lambda: PRACTICE.always(lid, song, True),
            'unalways': lambda: PRACTICE.always(lid, song, False), 'skip': lambda: PRACTICE.skip(lid, song), 'unskip': lambda: PRACTICE.unskip(lid)}
    act = body.get('action')
    if not isinstance(act, str) or act not in acts:
        raise ApiError('bad-request')
    _practice_call(acts[act])
    return {**_practice_call(PRACTICE.state, lid), **_practice_tabs()}


@api('practice/rebuild')
def _api_practice_rebuild(body):
    """今回のプレイリストを今のデータで作り直す"""
    _practice_call(PRACTICE.rebuild, body.get('id'))
    return _practice_call(PRACTICE.state, body['id'])


@api('practice/order')
def _api_practice_order(body):
    """今回のプレイリストの並び（書き出す順）を変える。ids は曲の番号、default: true なら基本の並びに戻す"""
    if body.get('default') is not True and body.get('ids') is None:
        raise ApiError('bad-request')
    _practice_call(PRACTICE.order, body.get('id'), None if body.get('default') is True else body['ids'])
    return _practice_call(PRACTICE.state, body['id'])


@api('practice/set-songs')
def _api_practice_set_songs(body):
    """ほかのセットから入れる小さな画面に出す物: セット preset の保存したリストの曲（has はもう入っているか）。リストをまだ作っていなければ
    songs は null（ここでは作らない＝今までのセットには何も書かない）。難易度を決めない課題曲リストでは、同じ曲は1つにし、難易度は空・★は曲の幅。
    source は曲の譜面の ID がどちらの取り先の物か（BL＋SS のセットは BeatLeader）"""
    view = _view(body)
    src = sources.db_of(_source(view))
    have, whole = _practice_call(PRACTICE.keys, body.get('id')), _practice_call(PRACTICE.get, body.get('id'))['diffs'] == 'song'
    row = _store(view).q1('SELECT payload FROM rec_lists WHERE preset=?', (view.preset,))
    lst = _saved_list(row['payload']) if row else None
    if whole and lst is not None:
        songs = {}
        for c in lst['items']:
            songs.setdefault((c.get('hash') or '').lower(), c)
        stars = PRACTICE.stars(songs)
        return {'preset': view.preset, 'source': src, 'songs': [
            {'id': c['leaderboard_id'], 'hash': c.get('hash'), 'song': c.get('song'), 'mapper': c.get('mapper'), 'difficulty': '', 'mode': '',
             **{k: stars[h][k] for k in ('stars', 'starsMin', 'source')}, 'has': (h, '', '') in have} for h, c in songs.items()]}
    return {'preset': view.preset, 'source': src, 'songs': None if lst is None else [
        {'id': c['leaderboard_id'], 'hash': c.get('hash'), 'song': c.get('song'), 'mapper': c.get('mapper'), 'difficulty': c.get('difficulty'),
         'mode': c.get('mode'), 'stars': c.get('stars'), 'has': sources.song_key(c.get('hash'), c.get('mode'), c.get('difficulty')) in have}
        for c in lst['items']]}


# 曲を集める（core/practice_collect.py。画面は web/js/practicecollect.js）。ゲームのプレイリストは一覧の番号で選び、取り込みの番号で続ける
@api('practice/import/list')
def _api_practice_import_list(body):
    """設定の Beat Saber のフォルダの Playlists の中のプレイリストの一覧（あれば、ゲームの中でお気に入りにした曲が一番上）。フォルダが未設定なら no-beat-saber-dir、無くなっていれば beat-saber-dir-missing"""
    return _practice_call(COLLECT.playlists)


@api('practice/import/open')
def _api_practice_import_open(body):
    """一覧の playlist 番を、課題曲リスト id への取り込みとして開く。手元に無い曲があれば BeatSaver に聞き始める（進み具合は progress）"""
    return _practice_call(COLLECT.open, body.get('id'), body.get('playlist'))


@api('practice/import/progress')
def _api_practice_import_progress(body):
    return _practice_call(COLLECT.progress, body.get('import'))


@api('practice/import/cancel')
def _api_practice_import_cancel(body):
    return _practice_call(COLLECT.cancel, body.get('import'))


@api('practice/import/retry')
def _api_practice_import_retry(body):
    return _practice_call(COLLECT.retry, body.get('import'))


@api('practice/import/preview')
def _api_practice_import_preview(body):
    """条件 cond（省いた項目は初めの値）で絞った結果"""
    return _practice_call(COLLECT.preview, body.get('import'), body.get('cond'))


@api('practice/import/put')
def _api_practice_import_put(body):
    """絞った結果を入れる。off は入れない曲の番号（preview の並びの何番目か）"""
    return {**_practice_call(COLLECT.put, body.get('import'), body.get('cond'), body.get('off', [])), **_practice_tabs()}


@api('practice/find')
def _api_practice_find(body):
    """手元のランク譜面から、言葉 q と条件 cond で探す（通信しない）。入れるのは practice/songs/add"""
    return _practice_call(COLLECT.find, body.get('id'), body.get('q'), body.get('cond'))


# 出力の3通り。中身は bplist.build、名前の印は sources.game_title（[MY]）。記録は practice_exports（今までのセットの振り返りには混ぜない）
PRACTICE_DESC = {'ja': '%s %s作成 / 課題曲 %d曲 / %s', 'en': '%s Made %s / Practice list, %d songs / %s'}
PRACTICE_PICKS = {'ja': {'stale': 'しばらく遊んでいない順', 'gain': '伸びそうな順', 'mix': '半分ずつ'},
                  'en': {'stale': 'Longest since played', 'gain': 'Most to gain', 'mix': 'Half and half'}}


def _practice_export(lid):
    """課題曲リスト → (リスト, 記録の中身, .bplist の中身)。曲が無ければ ApiError"""
    row, items, rec = _practice_call(PRACTICE.export, lid)
    lang = name_lang()
    desc = PRACTICE_DESC[lang] % (sources.MARKS[sources.MY], time.strftime('%Y-%m-%d'), len(items), PRACTICE_PICKS[lang][row['pick']])
    img, typ, _ = cover_of(row['id'])
    return row, rec, bplist.build(items, PRACTICE.game_title(row), desc, img, image_type=typ, sync_id=row['filename'])


def _practice_write(lid):
    row, rec, content = _practice_export(lid)
    out = types.SimpleNamespace(values=lambda: {'beat_saber_dir': SETTINGS.get('beat_saber_dir'), 'output_filename': row['filename']})
    path, copy = _write_file(out, content)
    PRACTICE.record(row['id'], rec, 'write', path)
    return {'path': path, 'copy': copy, 'songs': len(content['songs']), 'items': len(rec['items'])}


def _practice_oneclick(lid, app):
    """返り値 (応答, 合言葉)"""
    row, rec, content = _practice_export(lid)
    token = _hand_over(content, row['filename'])
    PRACTICE.record(row['id'], rec, 'oneclick', '%s: %s' % (app, row['filename']))
    return {'app': app, 'songs': len(content['songs']), 'items': len(rec['items'])}, token


@api('practice/export')
def _api_practice_export(body):
    return _practice_write(body.get('id'))


@api('practice/export/oneclick')
def _api_practice_export_oneclick(body):
    return _practice_oneclick(body.get('id'), _oneclick_app())[0]


@api('practice/export/file')
def _api_practice_export_file(body):
    """ファイルに保存（ブラウザで開いている時。exe 版は app.py の「名前を付けて保存」＝export_for_file に番号を渡す）"""
    lid = _practice_call(PRACTICE.get, body.get('id'))['id']
    text, fname, done = export_for_file(lid)
    done('(browser download) ' + fname)
    return {'text': text, 'filename': fname}


# ---- 手元の曲の音（core/local_songs.py。画面は web/js/player.js） ----
# 画面から受け取るのは曲の hash だけ。場所・ファイル名は返さない
LOCAL_WAIT = 1   # 秒。手元の曲を調べ終わるのを待つ最長（ふだんは一瞬。初めてで時間がかかる時は running を返し、画面がまた聞く）


@api('songs/local')
def _api_songs_local(body):
    """手元にある曲の hash の一覧（▶ を出す曲）。gen は画面が持っている一覧の番号で、変わっていなければ hashes を返さない"""
    return LOCAL_SONGS.state(body.get('gen'), LOCAL_WAIT)


@api('song/play')
def _api_song_play(body):
    """曲を鳴らす時: 音の URL（使い捨ての番号）・鳴らし始める位置（ゲームの試聴の始まり。秒）・曲名・今の音の大きさ"""
    if not local_songs.is_hash(body.get('hash')):
        raise ApiError('bad-request')
    try:
        audio = LOCAL_SONGS.audio(body['hash'])
    except local_songs.SongError as e:
        raise ApiError(e.code)
    return {'url': '/song/' + SONG_TICKETS.put(audio), 'start': audio.start, 'name': audio.name, 'volume': SETTINGS.get('play_volume')}


# ---- 出力先（Beat Saber のフォルダ） ----
# 候補を探して Beat Saber.exe があるかを確かめるのは Python だけ。画面からは「何番目の候補にするか」だけを受け取る
# （画面の JavaScript から任意のパスを渡せないようにする。docs/spec.md の「プレイリスト出力」）
_BS = {'choices': []}
_bs_lock = threading.Lock()


def bs_offer(paths, source):
    """候補を覚えて、画面に出す形（id 付き）で返す。app.py のフォルダ選択で中に複数あった時にも使う"""
    with _bs_lock:
        _BS['choices'] = [{'path': p, 'source': source if isinstance(source, str) else source[i]} for i, p in enumerate(paths)]
        return [{'id': i, **c, **bsfind.describe(c['path'])} for i, c in enumerate(_BS['choices'])]


@api('bs/find')
def _api_bs_find(body):
    found = bsfind.find_installs()
    cands = bs_offer([f['path'] for f in found], [f['source'] for f in found])
    for c, f in zip(cands, found):
        c['last'] = bool(f.get('last'))   # BSManager で最後に起動した版
    cur = SETTINGS.get('beat_saber_dir')
    return {'current': cur, 'currentOk': bsfind.is_root(cur) if cur else False, 'candidates': cands}


@api('bs/use')
def _api_bs_use(body):
    i = body.get('id')
    with _bs_lock:
        ch = _BS['choices']
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(ch):
            raise ApiError('bad-request')
        path = ch[i]['path']
    if not bsfind.is_root(path):   # 選んでいる間に消えた等
        raise ApiError('not-beat-saber')
    SETTINGS.update({'beat_saber_dir': path}, trusted=True)
    return {'path': path}


# ---- アプリ内の更新（core/app_update.py。画面は web/js/update.js） ----
# 取得先の URL・差し替える物は app_update.py に固定。画面からは何も受け取らない（開くページも決まった名前だけ）
def _update_call(fn, *a):
    try:
        return fn(*a)
    except app_update.UpdateError as e:
        raise ApiError(e.code, detail=e.detail)


@api('update/check')
def _api_update_check(body):
    """skipped は「更新しない」を選んだ版より新しくない時（起動時には知らせない）"""
    r = _update_call(UPDATER.check)
    skip = app_update.vtuple(SETTINGS.values()['update_skip'])
    return {**r, 'skipped': bool(skip and app_update.vtuple(r['latest']) <= skip)}


@api('update/download')
def _api_update_download(body):
    return _update_call(UPDATER.start_download)


@api('update/progress')
def _api_update_progress(body):
    return UPDATER.progress()


@api('update/cancel')
def _api_update_cancel(body):
    return UPDATER.cancel()


@api('update/apply')
def _api_update_apply(body):
    """差し替え役（新しい版の exe）を起動する。この後、画面がアプリを閉じる（quit_app）"""
    return _update_call(UPDATER.apply, name_lang())   # 差し替え役の知らせの言語（--lang ja|en。版をまたぐ約束のまま）


@api('update/open')
def _api_update_open(body):
    """決まったページだけをブラウザで開く（画面からは名前だけを受け取る）。issues は不具合の報告の新規作成のページ（issue_url）"""
    pages = {'releases': lambda: app_update.RELEASES_URL, 'notes': lambda: app_update.NOTES_URL, 'repo': lambda: app_update.REPO_URL,
             'issues': issue_url}
    what = body.get('what')
    if not isinstance(what, str) or what not in pages:
        raise ApiError('bad-request')
    try:
        open_browser(pages[what]())
    except OSError as e:
        raise ApiError('open-failed', detail=str(e))
    return {}


# ---- 不具合の報告（設定の「このアプリについて」） ----
# 報告は GitHub の Issues に書いてもらう。新規作成のページを、版と Windows の版を入れた本文付きで開く（URL の引数）。
# 本文に個人の情報（プレイヤーの ID・名前・PC の中の場所）は入れない。ログ（logs/）は自動では送らず、利用者が見て添える
# （ログには BeatLeader・ScoreSaber に問い合わせた URL＝プレイヤー ID・探した名前が入るため）。<!-- --> の中は書き方の案内で、GitHub の表示には出ない
ISSUES_URL = app_update.REPO_URL + '/issues/new'
ISSUE_TITLE = {'ja': '[不具合] ', 'en': '[Bug] '}
ISSUE_BODY_EN = '''### What happened
<!-- If a message was shown, please copy it as it is -->


### What you did before that
<!-- e.g. changed the star range on the Playlists screen and pressed "Rebuild" -->


### What you expected


### Environment (filled in by the app)
- blnext: {version}
- Windows: {windows}

<!-- If you attach blnext.log from the folder opened by Settings → About this app → "Open log folder" (drag it here), it is easier to find the cause.
The log may contain the URLs sent to BeatLeader and ScoreSaber (your and other players' IDs, and names you typed when searching for a player) and, after a failure, the location of the app's folder -->
'''
ISSUE_BODY = '''### 起きたこと
<!-- 出たメッセージがあれば、そのまま写してください -->


### その前にした操作
<!-- 例: プレイリストの画面で★の範囲を変えて「作り直す」を押した -->


### 期待したこと


### 環境（アプリが自動で入れました）
- blnext: {version}
- Windows: {windows}

<!-- 設定 → このアプリについて →「ログのフォルダを開く」で開くフォルダの blnext.log を、ここへドラッグして添えてもらえると、原因を調べやすくなります。
ログには BeatLeader・ScoreSaber に問い合わせた URL（あなたやほかの人のプレイヤー ID と、プレイヤーを探した時に入れた名前）と、失敗した時はこのアプリのフォルダの場所が入ることがあります -->
'''


def windows_version():
    """報告に入れる Windows の版（例 'Windows 11 Professional 10.0.26300 AMD64'）。Windows 以外は OS の名前。読めなければ sys.platform"""
    try:
        if sys.platform != 'win32':
            return platform.platform()
        rel, ver = platform.win32_ver()[:2]
        return ' '.join(x for x in ('Windows', rel, platform.win32_edition(), ver, platform.machine()) if x)
    except Exception:
        return sys.platform


def issue_url():
    """不具合の報告の新規作成のページ（REPO の Issues）。タイトルと本文（書く欄の見出し・版・Windows の版）を入れておく"""
    # 表示言語が日本語なら日本語の欄・ほかの言語は英語の欄（name_lang）
    if name_lang() == 'ja':
        version, body = '%s（%s）' % (APP_VERSION or '?', 'exe 版' if FROZEN else '開発用の起動'), ISSUE_BODY
    else:
        version, body = '%s (%s)' % (APP_VERSION or '?', 'exe' if FROZEN else 'development'), ISSUE_BODY_EN
    body = body.format(version=version, windows=windows_version())
    return ISSUES_URL + '?' + urlencode({'title': ISSUE_TITLE[name_lang()], 'body': body}, quote_via=quote)


@api('open/logs')
def _api_open_logs(body):
    """書き込み先の logs/（core/logs.py。exe 版は exe の隣）をエクスプローラーで開く。無ければ作る。
    画面からは何も受け取らない（決まった場所だけを開く）。外の起動は core/launch.py を通す"""
    d = logs.log_dir(DATA_DIR)
    try:
        os.makedirs(d, exist_ok=True)   # 同じ名前のファイルがあれば OSError（ファイルは開かない）
        launch.start(d)
    except OSError as e:
        raise ApiError('open-failed', detail=str(e))
    return {}


# ---- 表示言語と言語パック（core/langpack.py。設定の画面の「表示言語」と、言語パックの小さな画面 web/js/langpack.js） ----
# 画面から受け取るのは言語の記号だけ（ひな形）。パックのインストールは app.py のネイティブのダイアログ（pick_lang_pack→lang_install）か、
# パックのフォルダ（config/lang/）に置いてもらう＝画面から場所・ファイルの中身は受け取らない

def _lang_status():
    return LANGS.status(SETTINGS.raw_value('lang'))


@api('lang/dict')
def _api_lang_dict(body):
    """今の言語と重ねた辞書（画面の起動・言語を切り替えた時の i18n.js の loadLang）・言語の一覧・設定・OS の言語"""
    return LANGS.dict_reply(SETTINGS.raw_value('lang'))


@api('lang/status')
def _api_lang_status(body):
    """言語の一覧（言語パックの小さな画面）"""
    return _lang_status()


def lang_install(name, raw):
    """app.py のネイティブのダイアログで選んだ言語パックを入れる（名前と中身。書く場所は LANGS が記号から決める）→ 答え＋今の一覧"""
    try:
        r = LANGS.install(name, raw)
    except langpack.LangError as e:
        return {'ok': False, 'error': e.code}
    return {'ok': True, **r, 'status': _lang_status()}


@api('lang/template')
def _api_lang_template(body):
    """訳す人に渡すひな形を言語パックのフォルダに書く（code＝言語の記号。中身は今の言語の訳・注釈に日本語と英語）"""
    try:
        return LANGS.template(body.get('code'), APP_VERSION)
    except langpack.LangError as e:
        raise ApiError(e.code)


@api('lang/open')
def _api_lang_open(body):
    """言語パックのフォルダ（config/lang/。無ければ作る）をエクスプローラーで開く。画面からは何も受け取らない"""
    try:
        d = LANGS.open_dir()
        launch.start(d)
    except (OSError, langpack.LangError) as e:
        raise ApiError('open-failed', detail=str(e))
    return {}


# ---- 似ている人 ----
def _similar_groups(preset):
    """似ている人の画面のタブ。使っているセット（アーカイブしたセットは入れない）を、似ている人の計算に効く設定の値
    （engine.model_key＝Engine が model を共有する組と同じ鍵。値はセットから見た値なので、初期値と同じ値を書いたセットも同じ）が
    同じものどうしでまとめる。まとまりの並びも中のセットの並びもタブの並び（presets の並び）。on は preset のセットが入っているまとまり。
    画面はまとまりが2つ以上の時だけタブを出す（全部のセットで同じ表になる時に、同じ表のタブを並べない）"""
    groups = {}
    for p in SETTINGS.presets():
        groups.setdefault(model_key(p['values']), []).append(p)
    return [{'ids': [p['id'] for p in g], 'names': [p['name'] for p in g], 'on': any(p['id'] == preset for p in g),
             # まとまりの取り先（タブの印）。source は MODEL_KEYS にあるのでまとまりの中は同じ。BL＋SS のセットは BeatLeader の似ている人の表
             'source': sources.db_of(sources.of(g[0]['values']))}
            for g in groups.values()]


@api('similar')
def _api_similar(body):
    view = _view(body)
    model, _ = _engine(view).get(view)   # 似ている人の数え方（人数・共通曲の数など）はセットの計算の設定による
    if model is None:
        return {'hasData': False}
    sim_ids = {p.player_id for p in model.similar}

    def share(st):
        tot = sum(x or 0 for x in st)
        return [((x or 0) / tot) if tot else None for x in st]
    rows = sorted(model.pool, key=lambda p: (p.player_id not in sim_ids, -(p.sim if p.sim is not None else -9)))
    return {'hasData': True, 'me': {'name': model.me.name, 'countryRank': model.me.country_rank, 'style': share(model.me.style),
                                    'scores': model.me.n_scores},
            'players': [{'id': p.player_id, 'name': p.name, 'countryRank': p.country_rank, 'pp': p.pp, 'sim': p.sim, 'corr': p.corr,
                         'overlap': p.overlap, 'styleSim': p.style_sim, 'style': share(p.style), 'similar': p.player_id in sim_ids}
                        for p in rows],
            # 画面の「比較対象 n 人」は実際に比べた人（表の行）の数。スコアが少なくて取らなかった人を入れない
            'poolSize': len(model.pool), 'fewScores': model.skipped_few_scores, 'groups': _similar_groups(view.preset),
            'marks': _src_marks(SETTINGS.values())}   # タブに BL/SS の印を出すか（プレイリストの画面のタブと同じ条件）


@api('similar/compare')
def _api_similar_compare(body):
    view = _view(body)
    model, _ = _engine(view).get(view)
    pid = body.get('id')
    p = next((x for x in (model.pool if model else []) if x.player_id == pid), None)
    if p is None:
        raise ApiError('bad-request')
    common = [k for k in p.acc if k in model.me.acc]
    lbs = {}
    if common:
        for r in _store(view).q('SELECT leaderboard_id, hash, song_name, difficulty, mode, stars FROM leaderboards WHERE leaderboard_id IN (%s)'
                                % ','.join('?' * len(common)), common):
            lbs[r['leaderboard_id']] = r
    out = []
    for k in common:
        lb = lbs.get(k) or {}
        out.append({'id': k, 'hash': lb.get('hash'), 'song': lb.get('song_name'), 'difficulty': lb.get('difficulty'), 'stars': lb.get('stars'),
                    'myAcc': model.me.acc.get(k), 'theirAcc': p.acc.get(k), 'myRes': model.me.residuals.get(k),
                    'theirRes': p.residuals.get(k), 'theirMods': p.mods.get(k, '')})
    out.sort(key=lambda x: -(x['stars'] or 0))
    return {'name': p.name, 'source': sources.db_of(_source(view)), 'maps': out}   # source: 曲の譜面の ID がどちらの取り先の物か（自分のリプレイの行）


class Handler(http.server.SimpleHTTPRequestHandler):
    # 接続を使い回す（HTTP/1.1 の keep-alive）。HTTP/1.0 だと要求のたびに接続を作って捨て、画面を開くたびに約30本の接続ができる。
    # 画面のテストで何百回も開くと Windows のソケットが足りなくなり、読み込みが ERR_NO_BUFFER_SPACE で失敗した（2026-10-16）。
    # 応答には必ず Content-Length を付けること（付けないと受け手が終わりを判断できない）。使われない接続は timeout 秒で閉じる
    protocol_version = 'HTTP/1.1'
    timeout = 60

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def handle_one_request(self):
        # 使い回している接続を相手（画面・ブラウザ）が切るのはよくあること（閉じた・使わなくなった）。例外の表示を出さずに閉じる
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            self.close_connection = True

    def _access_ok(self, write=False):
        if _hostname(self.headers.get('Host')) not in ALLOWED_HOSTS:
            return False
        origin = self.headers.get('Origin')
        if origin and origin != 'null' and _hostname(urlsplit(origin).netloc) not in ALLOWED_HOSTS:
            return False
        if write and self.headers.get('X-BLN-Request') != '1':
            return False
        if write or not _is_public(self.path):
            given = (self.headers.get('X-BLN-Token') or '').encode('utf-8', 'replace')
            return hmac.compare_digest(given, SESSION_TOKEN.encode('ascii'))
        return True

    def _deny(self):
        self._drain()   # 拒否する時も本体を読み捨ててから応答する（_drain の説明）
        self.send_error(403, 'Forbidden (local server: this host/origin is not allowed, or the access key is missing.'
                             ' Open the URL shown when the server started.)')

    def translate_path(self, path):
        parts = _url_parts(path)
        # Windows では '\' やドライブ名（'C:'）もパスの区切りとして効くため、1要素でもそれを含めば配信しない（NLM のセキュリティ点検 2026-09-28）
        if any(p == '..' or '\\' in p or ':' in p or os.path.splitdrive(p)[0] for p in parts):
            return os.path.join(WEB_DIR, '__forbidden__')   # 存在しないパス＝404
        return os.path.join(WEB_DIR, *parts) if parts else WEB_DIR

    def list_directory(self, path):   # フォルダの一覧は見せない
        self.send_error(404, 'File not found')
        return None

    def do_HEAD(self):
        if not self._access_ok():
            return self._deny()
        return super().do_HEAD()

    def do_GET(self):
        parts = _url_parts(self.path)
        if len(parts) == 3 and parts[0] == 'oneclick':
            return self._oneclick(parts[1], parts[2])
        if len(parts) == 2 and parts[0] == 'cover':
            return self._song_cover(parts[1])
        if len(parts) == 2 and parts[0] == 'song':
            return self._song_audio(parts[1])
        if not self._access_ok():
            return self._deny()
        if self.path.split('?', 1)[0] in ('', '/'):
            self.path = '/index.html'
        if self.path.startswith('/fonts/'):
            # 内蔵フォント（2つで約7MB）は覚えさせ、使う前に変わっていないかを確かめさせる（変わっていなければ Last-Modified で
            # 304 を返して中身を送らない）。no-store のままだと、画面のテストでページを読み直すたびに 7MB を送ってフォントを
            # 解析し直し、テストを同時に流すと CPU を取り合っていた（2026-11-15）。アプリは画面を切り替えても読み直さないので変わらない
            self._cache_control = 'no-cache'
        return super().do_GET()

    def _oneclick(self, token, filename):
        """ワンクリックで入れるプレイリスト（core/output/oneclick.py）。読みに来るのは BSManager などのアプリで、合言葉の
        ヘッダーは付けられない。代わりに URL の中の推測できない合言葉（数分で消える）で守る。Host の確かめはほかと同じ"""
        if _hostname(self.headers.get('Host')) not in ALLOWED_HOSTS:
            return self._deny()
        body = SHELF.get(token, filename)
        if body is None:
            return self.send_error(404, 'File not found')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Disposition', 'attachment; filename="%s"' % filename)   # 英数字と - _ . だけ（設定の決まり）
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _same_site(self):
        """合言葉のヘッダーを付けられない読み込み（<img>・<audio>）の確かめ: Host がローカルで、ほかのサイトのページからでない"""
        return (_hostname(self.headers.get('Host')) in ALLOWED_HOSTS
                and (self.headers.get('Sec-Fetch-Site') or 'same-origin') in ('same-origin', 'none'))

    def _song_audio(self, token):
        """手元の曲の音（core/local_songs.py）。<audio> は合言葉のヘッダーを付けられないので、合言葉の要る song/play が渡した推測できない番号で守る。
        Range に応える（つまみで飛ぶ時・後ろの長さの情報を読む時にブラウザが使う）。少しずつ読んで送るので、止めている間は送るのも待つ（ブラウザが
        読まない間。timeout 秒で切れ、続きはブラウザがまた Range で聞く）。曲を替えた・つまみを動かした時にブラウザが途中で切るのはふつうの事なので、
        記録には残さずに接続を閉じる（途中で読めなくなった時も同じ。長さを約束した後なので、閉じるしかない）"""
        if not self._same_site():
            return self._deny()
        audio = SONG_TICKETS.get(token)
        if audio is None or not audio.alive():
            return self.send_error(404, 'File not found')
        rng = local_songs.parse_range(self.headers.get('Range'), audio.size)
        start, end = rng or (0, audio.size - 1)
        self.send_response(416 if rng is False else 206 if rng else 200)
        self.send_header('Content-Type', audio.type)
        self.send_header('Accept-Ranges', 'bytes')
        if rng is False:
            self.send_header('Content-Range', 'bytes */%d' % audio.size)
        elif rng:
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, audio.size))
        self.send_header('Content-Length', '0' if rng is False else str(end + 1 - start))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        if rng is False:
            return
        try:
            for data in audio.chunks(start, end):
                self.wfile.write(data)
        except OSError:   # 相手が切った（ConnectionResetError など）・時間切れ（TimeoutError）・ファイルが読めなくなった
            self.close_connection = True

    def _song_cover(self, name):
        """曲のカバー画像（core/fetch/cover.py）。<img> は合言葉のヘッダーを付けられないので合言葉なしで返す（中身は BeatSaver の
        公開の画像か代わりの絵だけ。取り先は CDN だけで、画面からはハッシュしか受け取らない）。Host の確かめはほかと同じ。
        ほかのサイトのページからの読み込み（Sec-Fetch-Site が same-origin・none 以外）は断る（アプリに CDN へ取りに行かせない）。
        ハッシュごとに中身は変わらないので、ブラウザに長く覚えさせる。代わりの絵は覚えさせない（後で取れたら出るように）"""
        if not self._same_site():
            return self._deny()
        h = song_cover.parse_name(name)
        if not h:
            return self.send_error(404, 'File not found')
        got = SONG_COVERS.get(h)
        if got:
            body, typ = got
            self._cache_control = 'private, max-age=31536000, immutable'
        else:
            body, typ = _no_cover(), 'image/svg+xml'
        self.send_response(200)
        self.send_header('Content-Type', typ)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        cache = self.__dict__.pop('_cache_control', None)   # 曲のカバー画像だけ長く覚えさせる（_song_cover）
        if cache:
            self.send_header('Cache-Control', cache)
        else:
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.send_header('Pragma', 'no-cache')
            self.send_header('Expires', '0')
        super().end_headers()

    def log_message(self, *a):   # 静かに
        pass

    _DRAIN_MAX = 16 * 1024 * 1024
    _BODY_MAX = 4 * 1024 * 1024   # API の本体の上限（JSON の設定・操作だけなので小さい）

    def _content_length(self):
        if self.command != 'POST':
            return 0
        try:
            return max(0, int(self.headers.get('Content-Length', 0) or 0))
        except ValueError:
            return 0

    def _raw_body(self):
        # POST の本体は1回だけ読む
        if getattr(self, '_raw', None) is None:
            n = self._content_length()
            if n > self._BODY_MAX:
                raise ApiError('too-large')
            self._raw = self.rfile.read(n) if n > 0 else b''
        return self._raw

    def _drain(self):
        # 応答する前に、まだ読んでいない本体を読み捨てる。読まずに応答して閉じると、Windows では残ったデータのせいで
        # 接続がリセットされ、応答が届かずに通信エラーになることがある（NLM 2026-10-05）。拒否する要求に大きなメモリを
        # 使わせないよう、保存せずに少しずつ読み、上限を超える本体は諦める
        # 読みきれなかった時は、この応答で接続を閉じる（残りを次の要求として読んでしまわないように。HTTP/1.1 で接続を使い回すため）
        if getattr(self, '_raw', None) is not None:
            return
        n, self._raw = self._content_length(), b''
        if n <= 0:
            return
        if n > self._DRAIN_MAX:
            self.close_connection = True
            return
        try:
            self.connection.settimeout(2)
            while n > 0:
                d = self.rfile.read(min(n, 65536))
                if not d:
                    break
                n -= len(d)
        except OSError:
            pass
        if n > 0:
            self.close_connection = True

    def _reply(self, code, obj):
        self._drain()
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        if self.close_connection:
            self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self._raw = None
        if not self._access_ok(write=True):
            return self._deny()
        path = self.path.split('?', 1)[0]
        if not path.startswith('/__api/'):
            return self._reply(404, {'ok': False, 'error': 'unknown-endpoint'})
        fn = API.get(path[len('/__api/'):])
        if fn is None:
            return self._reply(404, {'ok': False, 'error': 'unknown-endpoint'})
        try:
            body = json.loads(self._raw_body() or b'{}')
            if not isinstance(body, dict):
                raise ApiError('bad-request')
            res = fn(body)
            return self._reply(200, {'ok': True, **(res or {})})
        except ApiError as e:
            return self._reply(200, {'ok': False, 'error': e.code, **e.extra})
        except ValueError:
            return self._reply(200, {'ok': False, 'error': 'bad-request'})
        except Exception as e:   # 想定外の失敗も画面へ返す（無言で止めない）
            return self._reply(500, {'ok': False, 'error': 'internal', 'detail': '%s: %s' % (type(e).__name__, e)})


_NO_COVER = {}


def _no_cover():
    """代わりの絵（web/icons/no-cover.svg）の中身。1回だけ読む"""
    if 'body' not in _NO_COVER:
        with open(NO_COVER, 'rb') as f:
            _NO_COVER['body'] = f.read()
    return _NO_COVER['body']


def on_closing():
    """ウィンドウを閉じる時に app.py が呼ぶ（UI スレッド。待たずにすぐ返すこと）。取得の途中なら止めるよう頼むだけ
    （取得済みの分は1人分・1段階ごとに保存済み）。課題曲リストへの取り込みで BeatSaver に聞いている途中も同じ"""
    REFRESHER.cancel()
    COLLECT.stop()
    LOCAL_SONGS.stop()


def make_server(port=8139, bind='127.0.0.1'):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    httpd = http.server.ThreadingHTTPServer((bind, port), Handler)
    SERVER['port'] = httpd.server_address[1]
    return httpd


if __name__ == '__main__':
    port = next((int(a.split('=', 1)[1]) for a in sys.argv[1:] if a.startswith('--port=')), 8139)
    httpd = make_server(port=port)
    url = access_url(port)
    # 表示は英語（ASCII）だけ: 日本語は、日本語を表せない文字コードの環境で出力をファイルへ回すと変換に失敗して起動前に落ちる
    print('Local server is running. Open this URL in Chrome / Edge'
          ' (it contains an access key that changes every time the server starts):', flush=True)
    print('  ' + url, flush=True)
    print('Press Ctrl+C to stop.', flush=True)
    start_warm()
    if '--no-browser' not in sys.argv:
        try:
            launch.start(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
