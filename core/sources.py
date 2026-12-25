# データの取り先（BeatLeader / ScoreSaber）の小道具（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。
#  - BeatLeader が前提で ScoreSaber を足す。セットごとに取り先を選ぶ（設定の source。'bl' / 'ss'。初期値 'bl'）
#  - データは取り先ごとに別の DB（data/blnext.db・data/blnext-ss.db。同じ表の形。core/store/db.py の Store(source=…)）。
#    譜面の ID・ランク譜面・★・人が BeatLeader と ScoreSaber で全部別物なので混ぜない。推定の部品は store を受け取るので同じ物を使う
#  - プレイヤーは BeatLeader が player_id、ScoreSaber が ss_player_id（どちらも全部のセットで共通）
#  - 「今後出さない」は曲（hash・モード・難易度）で両方に効かせる（never_keys）。印はその曲を出した方の DB の user_marks に残す
#  - クールダウンは両方の遊んだ日を合わせて数える（core/estimate/assemble.py の read_other_plays）
#  - セットの取り先には「BL＋SS」（BOTH。2026-12-20・v2.2.0）もある: 両方でランクの譜面だけから作るセット。データの取り先（DB）は2つのままなので、
#    DB を回す所は SOURCES、セットを取り先ごとに回す所は SET_SOURCES を使う。BOTH のセットの物（保存したリスト・固定）は BeatLeader の DB に置く（db_of）。
#    PP と増える総PP だけ両方の式で求める（core/estimate/both.py）
import functools, re

BL, SS, BOTH = 'bl', 'ss', 'both'
SOURCES = (BL, SS)                # データの取り先（DB）。BOTH は入れない
SET_SOURCES = (BOTH, BL, SS)      # セットの取り先（設定の source）。並びはリストを作る順（BL＋SS のセットが先に曲を選ぶ＝serve.py の _other_songs・_rebuild_all）
DB_FILES = {BL: 'blnext.db', SS: 'blnext-ss.db'}
PLAYER_KEYS = {BL: 'player_id', SS: 'ss_player_id'}
# 課題曲リスト（core/practice.py）。データの取り先ではない（SOURCES・SET_SOURCES に入れない）が、ゲームの中の名前の印は取り先と同じ口で付ける
MY = 'my'
# ゲームの中のプレイリスト名の頭に付ける印（2026-12-09 に利用者が決めた。書き出す時に必ず付ける＝game_title）
MARKS = {BL: '[BL]', SS: '[SS]', BOTH: '[BL+SS]', MY: '[MY]'}


def game_title(title, source):
    """ゲームの中のプレイリスト名（書き込む・ワンクリック・ファイルに保存・全部のセットを渡す、のどれも同じ）。頭に取り先の印
    （[BL] / [SS] / [BL+SS]。課題曲リストは source に MY を渡して [MY]）を必ず付ける。利用者が頭に同じ印を書いていても二重にしない
    （大文字・小文字と印の後ろの空白は問わない。違う印は名前の一部とみなしてそのまま残す）。知らない取り先は KeyError（違う印を黙って付けない）。
    画面に出す「ゲームの中の名前」もこれで作る（設定画面の名前の欄の近く・プレイリストの画面のまとめ）"""
    mark = MARKS[source]
    t = (title or '').strip()
    if t[:len(mark)].upper() == mark:
        t = t[len(mark):].lstrip()
    return '%s %s' % (mark, t) if t else mark


def of(values):
    """セットの値（Settings.values）の取り先（'bl' / 'ss' / 'both'）。無い・知らない値は 'bl'"""
    v = values.get('source') if isinstance(values, dict) else None
    return v if v in SET_SOURCES else BL


def db_of(source):
    """セットの取り先 source のセットの物（保存したリスト・固定・譜面の ID・★）を置く DB の取り先。BL＋SS のセットは BeatLeader"""
    return BL if source == BOTH else source


def dbs_of(source):
    """セットの取り先 source のセットの出力を記録する DB の取り先（BL＋SS のセットは両方）"""
    return SOURCES if source == BOTH else (source,)


def player_of(values, source=None):
    """その取り先の自分のプレイヤーの ID（未設定なら ''。BL＋SS は、譜面の ID と同じ BeatLeader の自分）"""
    return values.get(PLAYER_KEYS[db_of(source or of(values))]) or ''


def other_of(source):
    """もう片方の取り先（BL＋SS は BeatLeader の DB に置くので ScoreSaber）"""
    return SS if db_of(source) == BL else BL


def other_player_key(source):
    """その取り先では使わない方のプレイヤーの項目（保存したリストの設定の比べ方で外す。BL＋SS はどちらも使うので None）"""
    return None if source == BOTH else PLAYER_KEYS[other_of(source)]


# 難易度の名前（易しい順）とモードの名前。DB・API・ゲームのプレイリストで大文字小文字が違うことがあるので、外から来た物はここでそろえる
DIFFICULTIES = ('Easy', 'Normal', 'Hard', 'Expert', 'ExpertPlus')
MODES = ('Standard', 'OneSaber', 'NoArrows', '90Degree', '360Degree', 'Lightshow', 'Lawless', 'Legacy')
HASH = re.compile(r'[0-9a-f]{40}')
_DIFFS = {d.lower(): d for d in DIFFICULTIES}
_MODES = {m.lower(): m for m in MODES}
_MODE = re.compile(r'[A-Za-z0-9_-]{1,40}')


def difficulty_of(v):
    """外から来た難易度の名前（'expertPlus'・'Expert+' など）→ DB の名前。知らなければ None"""
    return _DIFFS.get(v.strip().lower().replace('+', 'plus')) if isinstance(v, str) else None


def mode_of(v):
    """外から来たモードの名前 → DB の名前（知らない名前は、英数字だけの短い物ならそのまま）。形が違えば None"""
    if not isinstance(v, str):
        return None
    v = v.strip()
    return _MODES.get(v.lower()) or (v if _MODE.fullmatch(v) else None)


@functools.lru_cache(maxsize=256)   # 課題曲リストの500曲の難易度を並べるたびに呼ぶ（モードと難易度の組は数十しかない）
def diff_order(key):
    """1曲の中の難易度の並べ方 (モード, 難易度): 両手が先・同じモードの中は難しい順"""
    mode, diff = key
    return (MODES.index(mode) if mode in MODES else len(MODES), mode, -DIFFICULTIES.index(diff) if diff in DIFFICULTIES else 0)


def song_key(hash_, mode, difficulty):
    """取り先をまたいで同じ譜面を指す鍵（hash は小文字に）"""
    return ((hash_ or '').lower(), mode or '', difficulty or '')


def never_keys(stores):
    """「今後出さない」にした譜面の鍵（song_key）の集合。stores の全部の DB の印を合わせる（BeatLeader で外した曲は ScoreSaber でも外す）"""
    out = set()
    for st in stores:
        if st is None:
            continue
        for r in st.q("SELECT l.hash, l.mode, l.difficulty FROM user_marks m JOIN leaderboards l ON l.leaderboard_id=m.leaderboard_id "
                      "WHERE m.mark='never'"):
            out.add(song_key(r['hash'], r['mode'], r['difficulty']))
    return out


def same_song_ids(store, key):
    """その DB で鍵（song_key）の譜面の ID の並び（「今後出さない」を外す時に、両方の DB の印を消すため）"""
    h, mode, diff = key
    return [r['leaderboard_id'] for r in store.q('SELECT leaderboard_id FROM leaderboards WHERE lower(hash)=? AND mode=? AND difficulty=?',
                                                  (h, mode, diff))]


def source_of_conn(conn):
    """DB の接続から取り先（meta の source。無ければ 'bl'）。review.py・tools/play_report.py のように接続だけを持つ所で使う"""
    try:
        r = conn.execute("SELECT value FROM meta WHERE key='source'").fetchone()
    except Exception:
        return BL
    v = r[0] if r else None
    return v if v in SOURCES else BL
