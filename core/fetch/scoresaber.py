# ScoreSaber の公開 API（https://scoresaber.com/api/v2・ログイン不要）の呼び出しと、応答を保存の層の形（BeatLeader と同じ表の行）に
# そろえる処理（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。想定外の応答は項目単位で読み飛ばしてログに残す。
# 通信は BeatLeader と同じ BLClient の仕組みを SSClient で使う（アクセス量の約束は下）。
#
# アクセス量の約束（応答のヘッダー X-Ratelimit-* で 1秒25回・10秒100回・60秒400回。docs/開発メモ/取得と保存.md の「ScoreSaber へのアクセス」）:
#  - 要求の始めの間隔は 0.25 秒（1分 240回＝60秒の上限の6割）、同時は2本まで（BeatLeader と同じ MAX_CONCURRENCY）
#  - 応答の X-Ratelimit-Remaining-Short/Medium/Long のどれかが少なくなったら、その区切り（X-Ratelimit-Reset-*。秒）まで待つ
#  - 429 は Retry-After（無ければ残りが 0 の区切りの秒・それも無ければ 10 秒）待ってやり直す。User-Agent はアプリ名と版
#
# 保存の形（BeatLeader の DB と同じ表。ScoreSaber に無い項目は空）:
#  - 譜面の ID は ScoreSaber の leaderboard id（数字の文字列）。モードは gameMode の Solo を外した名前（SoloStandard → Standard）
#  - スコアの精度は「モディファイアを掛けた点数 ÷ 最大の点数」（＝ScoreSaber の PP と自己ベストの比べ方の精度。API の accuracy は
#    モディファイアを掛ける前なので、modifiedScore / unmodifiedScore を掛ける。NO で 0.95 倍など）
#  - スコアの★は、曲線（core/estimate/model.py）に使ってよいスコアだけ譜面の★を入れ、点数が変わる・遊び方が変わるモディファイアの
#    スコア（CURVE_SKIP）は空（BeatLeader の accgraph のような「モディファイアで直した★」が無いので、曲線から外す）
#  - 枠（realm）: ScoreSaber は★・PP・順位を枠ごとに持つ。見るのは今の順位の PPv3（REALM）だけで、前の枠（1＝Default）の値は混ぜない
#    （2026-12-20。それまでは前の枠を見ていた。切り替えは ss_refresh.py の _switch）。realmId を省くと API の側で決めた枠になり、後で変わる
#    かもしれないので、枠を受け取る口には必ず渡す。譜面・スコアの ID と精度はどの枠でも同じ
#  - 人の「ランクのスコアが変わった印」（players.last_ranked_score_time。BeatLeader は最後のランクのスコアの日時）には、ScoreSaber に
#    その日時が無いので総ランクスコア（totalRankedScore）を入れる。変わった人だけスコアを取り直す（ss_refresh.py）
import logging, math
from datetime import datetime, timezone
from urllib.parse import quote

from .http import BLClient, LOW_REMAINING, NetError, score_id_of

log = logging.getLogger('bln.ss')

API_BASE = 'https://scoresaber.com'
SITE = 'https://scoresaber.com'
REPLAY_SITE = 'https://watch.scoresaber.com'   # リプレイを見るページ（公式のビューアー。?scoreId=スコアのID）
INTERVAL = 0.25          # 要求の始めの間隔（秒）。テストは 0 にする
QUICK_INTERVAL = 0.5     # 画面の操作の答えに使う口（http.py の quick）の間隔（秒）。取得の60秒240回 ＋ 120回 ＜ 400回
PAGE = 100               # 1ページの数（v2 の上限）
REALM = 2                # 見る枠（2＝PPv3）。枠を変えた版では、前の枠のデータを次の取得で入れ替える（ss_refresh.py の _switch。DB の meta の realm）
REALM_START = 1797260481  # PPv3 の始まり（2026-12-14T15:01:21Z。API の realms/2 の startDate）。順位の推移のこれより前は、前の枠の値が返る
ALL_PLAYS_REALM = 1      # ランクでない譜面のスコアも全部入っている枠（自分のリプレイを探す時だけ使う。my_score）
SEARCH_COUNT = 10
STATUS = {'RANKED': 3, 'QUALIFIED': 2, 'LOVED': 4, 'UNRANKED': 0}   # BeatLeader の status の数に合わせる（3＝ランク）
DIFFICULTIES = {1: 'Easy', 3: 'Normal', 5: 'Hard', 7: 'Expert', 9: 'ExpertPlus'}
# 曲線に使わないスコアのモディファイア: 点数の倍率が変わる物（NF・NO・NB・NA・SS）と、遊び方が難しくなる物（FS・SF・DA・GN。ランクの譜面は
# 上乗せが効かないので点数は同じだが、精度が下がる）
CURVE_SKIP = frozenset(('NF', 'NO', 'NB', 'NA', 'SS', 'FS', 'SF', 'DA', 'GN'))


def leaderboard_url(lb_id):
    """譜面（1難易度）のランキングのページ（段階 2 の画面で使う）"""
    return '%s/leaderboard/%s' % (SITE, quote(str(lb_id), safe=''))


def replay_url(score_id):
    """スコアのリプレイを見るページ（リプレイが残っているスコアだけ見られる＝my_score の hasReplay）"""
    return '%s/?scoreId=%d' % (REPLAY_SITE, int(score_id))


def player_url(pid):
    return '%s/u/%s' % (SITE, quote(str(pid), safe=''))


class SSClient(BLClient):
    """ScoreSaber の API への通信（BLClient の待ち方・やり直し・中止を使い、間隔と上限の読み方だけ差し替える）"""
    def __init__(self, user_agent, opener=None, base=API_BASE, quick=False):
        super().__init__(user_agent, opener=opener, base=base, quick=quick)

    def _interval(self):
        return QUICK_INTERVAL if self.quick else INTERVAL

    def _players_path(self, path):
        return False

    @staticmethod
    def _windows(headers):
        """(残り, 区切りまでの秒) の並び（Short・Medium・Long のうち読めた物）"""
        out = []
        for w in ('Short', 'Medium', 'Long'):
            try:
                out.append((int(headers.get('X-Ratelimit-Remaining-' + w, '')), float(headers.get('X-Ratelimit-Reset-' + w, ''))))
            except (TypeError, ValueError):
                continue
        return out

    def _wait_429(self, headers):
        ra = headers.get('Retry-After')
        try:
            if ra:
                return max(0.0, min(120.0, float(ra)))
        except ValueError:
            pass
        zero = [r for n, r in self._windows(headers) if n <= 0 and math.isfinite(r)]
        return max(0.5, min(120.0, max(zero) + 0.5)) if zero else 10.0

    def _watch_remaining(self, path, headers):
        low = [r for n, r in self._windows(headers) if n <= LOW_REMAINING and math.isfinite(r)]
        if low:
            wait = max(0.0, min(120.0, max(low) + 0.5))
            log.info('ss rate limit low — wait %.1fs', wait)
            self._limiter.hold('all', wait)


def _f(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _i(v):
    try:
        n = int(float(v))
    except (TypeError, ValueError, OverflowError):
        return None
    return n if -2 ** 63 <= n < 2 ** 63 else None   # DB（SQLite）の整数に入らない大きさも値なし


def _s(v):
    s = v if isinstance(v, str) else ('' if v is None else str(v))
    return s.encode('utf-8', 'replace').decode('utf-8')   # 対になっていないサロゲート（JSON の "\ud83d" だけの字）は DB に保存できず、取得全体が止まる


def _t(v):
    """ISO の日時（'2026-10-25T00:42:14.054Z'）→ 秒。読めなければ None"""
    if not isinstance(v, str) or not v:
        return None
    try:
        t = datetime.fromisoformat(v.replace('Z', '+00:00'))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return int(t.timestamp())


def iso(ts):
    """秒 → API の from に渡す ISO の日時"""
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def mode_name(game_mode):
    """'SoloStandard' → 'Standard'（BeatLeader の modeName と同じ名前にそろえる）"""
    g = _s(game_mode)
    return g[4:] if g.startswith('Solo') and len(g) > 4 else g


def diff_name(d):
    """difficulty の {difficulty: 9, rawDifficulty: '_ExpertPlus_SoloStandard'} → 'ExpertPlus'"""
    raw = _s(d.get('rawDifficulty') or d.get('difficultyRaw'))
    parts = [x for x in raw.split('_') if x]
    if parts and parts[0] in DIFFICULTIES.values():
        return parts[0]
    return DIFFICULTIES.get(_i(d.get('difficulty')), '')


def realm_of(lb):
    """応答の譜面の枠の中身（★・ランクかどうか・ランクになった日）。見ている枠（REALM）の物でなければ空: /api/v2/maps/hash は、その枠に無い
    難易度を前の枠の行（★ 0）で混ぜて返す。前の枠の★・ランクを混ぜないよう、枠の番号が無い物も使わない"""
    r = lb.get('realm')
    return r if isinstance(r, dict) and _i(r.get('realmId')) == REALM else {}


def curve_ok(mods):
    """そのスコアを曲線（推定の自分・比較対象の曲線）に使ってよいか（CURVE_SKIP のモディファイアが無い）"""
    return not (set(mods) & CURVE_SKIP)


def _mods(v):
    """mods（['NF', 'NO']）か modifiers（'NF,NO'）→ 名前の並び"""
    if isinstance(v, list):
        return [x for x in (_s(m).strip() for m in v) if x]
    return [x.strip() for x in _s(v).split(',') if x.strip()]


# ---- そろえる ----

def norm_player(p):
    """/api/v2/players/{id} と /api/v2/players の1行 → players の1行"""
    pid = _s(p.get('id'))
    if not pid:
        raise ValueError('player without id')
    st = p.get('stats') if isinstance(p.get('stats'), dict) else {}
    return {
        'player_id': pid, 'name': _s(p.get('name')), 'country': _s(p.get('country')).lower(),
        'pp': _f(st.get('totalPP')), 'rank': _i(st.get('rank')), 'country_rank': _i(st.get('countryRank')),
        'acc_pp': None, 'pass_pp': None, 'tech_pp': None,
        'last_ranked_score_time': _i(st.get('totalRankedScore')),          # ランクのスコアが変わった印（上の説明）
        'ranked_play_count': _i(st.get('totalPlayedRankedLeaderboards')),
        'last_week_pp': None, 'last_week_rank': None, 'last_week_country_rank': None,
        'avatar': _s(p.get('avatar')),
    }


def norm_leaderboard(lb):
    """v2 の譜面（/api/v2/leaderboards の1行・スコアの leaderboard）→ leaderboards の行。ScoreSaber に無い項目（レーティング・
    ノーツ数など）は入れない（ノーツ数・NJS などは全曲データから足す。ss_refresh.py）。別の枠の行はランクとみなさない（realm_of）"""
    lid = _s(lb.get('id'))
    if not lid:
        raise ValueError('leaderboard without id')
    m = lb.get('map') if isinstance(lb.get('map'), dict) else {}
    d = lb.get('difficulty') if isinstance(lb.get('difficulty'), dict) else {}
    r = realm_of(lb)
    return {
        'leaderboard_id': lid, 'hash': _s(m.get('hash')).lower(), 'song_name': _s(m.get('songName')),
        'sub_name': _s(m.get('songSubName')), 'song_author': _s(m.get('songAuthorName')), 'mapper': _s(m.get('levelAuthorName')),
        'difficulty': diff_name(d), 'mode': mode_name(d.get('gameMode')), 'status': STATUS.get(_s(r.get('leaderboardStatus'))),
        'stars': _f(r.get('stars')), 'upload_time': _t(lb.get('createdAt')), 'ranked_time': _t(r.get('rankedAt')),
        'bpm': _f(m.get('bpm')), 'bs_key': _s(m.get('bsid')) or None,
    }


def norm_map(m):
    """/api/v2/maps/hash/{hash} の曲 → その曲の全難易度の leaderboards の行（ランクでない難易度も。status で見分ける）。1難易度の形が
    /api/v2/leaderboards の1行と違う（difficulty が数字のまま・gameMode と rawDifficulty が外側・曲の情報が親にある）ので、同じ形に組み直す。
    読めない難易度があれば ValueError（読めた物だけで「ランクから外れた」と決めつけない）"""
    return [norm_leaderboard({**lb, 'map': m, 'difficulty': {k: lb.get(k) for k in ('difficulty', 'gameMode', 'rawDifficulty')}})
            for lb in m['leaderboards']]


def _score_row(sc, lid, stars, max_score=None):
    """v2 のスコア1件 → 譜面 lid の scores の行。stars はランクの譜面の★（ランクでなければ None。曲線に使わないスコアには入れない）"""
    mods = _mods(sc.get('mods'))
    acc = _f(sc.get('accuracy'))
    mod, unmod = _f(sc.get('modifiedScore')), _f(sc.get('unmodifiedScore'))
    if acc is not None and mod is not None and unmod:
        acc *= mod / unmod                       # PP の精度（モディファイアを掛けた点数）
    elif acc is None and mod is not None and _f(max_score):
        acc = mod / _f(max_score)
    return {
        'leaderboard_id': lid, 'score_id': _i(sc.get('id')), 'acc': acc, 'pp': _f(sc.get('pp')),
        'fc_acc': None, 'fc_pp': None, 'weight': _f(sc.get('weight')), 'acc_pp': None, 'pass_pp': None, 'tech_pp': None,
        'modifiers': ','.join(mods), 'stars': stars if curve_ok(mods) else None,
        'timeset': _t(sc.get('createdAt')), 'play_count': None, 'last_try_time': None,
        'missed_notes': _i(sc.get('missedNotes')), 'bad_cuts': _i(sc.get('badCuts')), 'bomb_cuts': None, 'walls_hit': None,
        'full_combo': 1 if sc.get('fullCombo') else 0, 'replay_url': None,
    }


def norm_score(x):
    """/api/v2/players/{id}/scores の1件（{score, leaderboard}）→ (scores の行, leaderboards の行)"""
    sc = x.get('score') if isinstance(x.get('score'), dict) else {}
    lb = x.get('leaderboard') if isinstance(x.get('leaderboard'), dict) else {}
    lbrow = norm_leaderboard(lb)
    return _score_row(sc, lbrow['leaderboard_id'], lbrow['stars'] if lbrow['status'] == 3 else None, lb.get('maxScore')), lbrow


def norm_history(h):
    """/api/v2/players/{id}/history の1日 → {timestamp, pp, rank, country_rank}（国内順位は無い）"""
    ts = _t(h.get('createdAt'))
    if not ts:
        raise ValueError('history without time')
    rank = _i(h.get('rank'))
    if not rank or rank < 0:
        raise ValueError('history without rank')
    return {'timestamp': ts, 'pp': _f(h.get('totalPP')), 'rank': rank, 'country_rank': None}


def each(rows, fn, what):
    out = []
    for r in rows or []:
        try:
            out.append(fn(r))
        except (AttributeError, TypeError, ValueError, KeyError) as e:
            log.warning('skip ss %s: %s', what, e)
    return out


def _data(res):
    if isinstance(res, dict):
        d = res.get('data')
        return d if isinstance(d, list) else []
    return res if isinstance(res, list) else []


def _total(res):
    try:
        return int(res['metadata']['totalItems'])
    except (TypeError, KeyError, ValueError):
        return None


# ---- 呼び出し ----

def player(c, pid):
    return norm_player(c.get('/api/v2/players/%s' % quote(str(pid), safe=''), realmId=REALM))


def search_players(c, name, count=SEARCH_COUNT):
    """名前で探す（3文字以上。ScoreSaber の search の下限）"""
    return each(_data(c.get('/api/v2/players', search=name, limit=count, realmId=REALM)), norm_player, 'player')


def country_page(c, country, page):
    res = c.get('/api/v2/players', countries=country, limit=PAGE, page=page, realmId=REALM)
    return each(_data(res), norm_player, 'player'), _total(res)


def history(c, pid):
    """順位の推移（1日1行）。前の枠の日（_before_realm）は捨てる"""
    rows = _data(c.get('/api/v2/players/%s/history' % quote(str(pid), safe=''), realmId=REALM))
    return each([h for h in rows if not _before_realm(h)], norm_history, 'history')


def _before_realm(h):
    """順位の推移の1行が、枠の始まり（REALM_START）より前か。realmId を渡しても、前の日は前の枠の PP・順位のまま返る（始まりの日は2行ある）"""
    t = _t(h.get('createdAt')) if isinstance(h, dict) else None
    return t is not None and t < REALM_START


def scores_page(c, pid, page, sort='top', time_from=None):
    """そのプレイヤーの自己ベスト（PPv3 の枠ではランクの物だけが返るが、前の枠のようにランクでない譜面が混ざっても、使う側が落とす）。sort='top' は PP の高い順（ランクの物が先）、'recent' は新しい順。
    time_from（秒）より前のスコアは返らない"""
    res = c.get('/api/v2/players/%s/scores' % quote(str(pid), safe=''), limit=PAGE, page=page, sort=sort, realmId=REALM,
                **({'from': iso(time_from)} if time_from else {}))
    return each(_data(res), norm_score, 'score'), _total(res)


def my_score(c, pid, h, mode, difficulty):
    """1曲（ハッシュ・モード・難易度の名前）の、その人の自己ベスト → (スコアの ID, リプレイが残っているか)。スコアか譜面が無ければ None
    （ランクかどうかに関係なく返る）。リプレイは古いスコアでは残っていない物が多く、後から消えることもあるので、開く前に毎回ここで確かめる
    （docs/investigation.md の「ScoreSaber のリプレイのページ」）。想定外の形は NetError bad-json。
    枠は全部のプレイが入る ALL_PLAYS_REALM を渡す（PPv3 の枠はランクの譜面のための物で、ランクでない曲が返らなくなっても困らないように。
    スコアの ID とリプレイがあるかは、どの枠でも同じ）"""
    n = next((k for k, v in DIFFICULTIES.items() if v == difficulty), None)
    if n is None:
        raise NetError('bad-json', 'difficulty %r' % (difficulty,))
    path = '/api/v2/players/%s/scores/hash/%s/%s/%d' % (quote(str(pid), safe=''), quote(str(h), safe=''), quote('Solo' + mode, safe=''), n)
    try:
        res = c.get(path, realmId=ALL_PLAYS_REALM)
    except NetError as e:
        if e.code == 'http-404':
            return None
        raise
    sid = score_id_of(res)
    has = res.get('hasReplay') if isinstance(res, dict) else None
    if sid is None or not isinstance(has, bool):
        raise NetError('bad-json', 'score of %s' % path)
    return sid, has


def _ranked(c, page, direction, **stars):
    """ランク譜面の一覧の1ページ（譜面を作った日時の順）→ (leaderboards の行, 応答の行の数, 全部の数)"""
    res = c.get('/api/v2/leaderboards', status='RANKED', limit=PAGE, page=page, sortBy='createdAt', sortDirection=direction, realmId=REALM, **stars)
    rows = each(_data(res), norm_leaderboard, 'leaderboard')
    return [r for r in rows if r['status'] == 3], len(_data(res)), _total(res)


def ranked_page(c, page):
    """ランク譜面の一覧の1ページ → (leaderboards の行, 応答の行の数, 全部の数)。譜面を作った日時の順（rankedAt の順は同じ値・空の譜面が
    多く、ページをまたいで並びが揺れて 6243 件のうち 86 件が重なり・抜けた。createdAt の順は全部そろった。2026-12-09 に確かめた）"""
    return _ranked(c, page, 'asc')


def newest_ranked(c, star_min=None, star_max=None):
    """作った日の新しいランク譜面の1ページ → (leaderboards の行, 全部の数。分からなければ None)。star_min・star_max で★（枠 REALM の★。境目を含む）を
    絞ると、数も絞った後の数になる"""
    stars = {k: v for k, v in (('minStars', star_min), ('maxStars', star_max)) if v is not None}
    rows, _n, total = _ranked(c, 1, 'desc', **stars)
    return rows, total


def pp_curve(c, lid):
    """譜面 lid の PP の曲線 → [(精度, 倍率)]（精度の小さい順・点は 100〜1000 個で、間は直線）。無い譜面は NetError http-404・想定外の形は bad-json。
    positiveModifierCurve は positiveModifiers が true の譜面の物で、ランクの譜面は全部 false なので使わない"""
    res = c.get('/api/v2/realms/%d/pp-curve' % REALM, leaderboardId=lid)
    try:
        pts = sorted((float(a), float(v)) for a, v in res['curve'])
        if len(pts) < 2 or pts[0][0] > 0 or pts[-1][0] != 1 or not all(math.isfinite(v) and v >= 0 for _, v in pts):
            raise ValueError('not a curve from 0 to 1')
        return pts
    except (TypeError, ValueError, KeyError) as e:
        raise NetError('bad-json', 'curve of %s: %s' % (lid, e))


def map_leaderboards(c, h):
    """1曲（ハッシュ。小文字）の全難易度の leaderboards の行（ランクでない物も。別の枠の行もランクでない物になる＝realm_of）。無い曲は NetError http-404・想定外の形は bad-json"""
    res = c.get('/api/v2/maps/hash/%s' % quote(str(h), safe=''), realmId=REALM)
    try:
        if _s(res['hash']).lower() != h or not res['leaderboards']:
            raise ValueError('another hash or no leaderboards')
        return norm_map(res)
    except (AttributeError, TypeError, ValueError, KeyError) as e:
        raise NetError('bad-json', 'map %s: %s' % (h, e))


def leaderboard_scores(c, lid, stars, country, page):
    """ランク譜面 lid（★は stars）の、その国の人の自己ベストの1ページ → ([(プレイヤーの ID, scores の行)], 全部のページの数)。
    行は norm_score（1人ずつ取った時）と同じ形・同じ精度と★"""
    res = c.get('/api/v2/leaderboards/%s/scores' % quote(str(lid), safe=''), scope=country.upper(), limit=PAGE, page=page,
                realmId=REALM)
    if not isinstance(res, dict) or not isinstance(res.get('data'), list):   # 中身が分からないのに「この譜面は済んだ」にしない
        raise NetError('bad-json', 'scores of %s' % lid)

    def one(x):
        pid = _s(x['player']['id'])
        if not pid:
            raise ValueError('score without player')
        return pid, _score_row(x, lid, stars)
    m = res.get('metadata') if isinstance(res.get('metadata'), dict) else {}
    pages = _i(m.get('totalPages'))
    return each(res['data'], one, 'score'), pages if pages is not None else math.ceil((_total(res) or 0) / PAGE)
