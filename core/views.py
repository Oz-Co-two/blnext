# 画面に出す内容を DB から組み立てる（画面の都合の集計。計算＝推定は core/estimate）。
# ホームは BeatLeader の DB でも ScoreSaber の DB（data/blnext-ss.db）でも同じ関数で作る（store.source で、自分のプレイヤー・目標の順位の設定・
# 「前回のプレイリストの結果」に出すセットを選ぶ。ScoreSaber 対応の段階 3。docs/spec.md の「ScoreSaber 対応」）
import time

from . import review, sources
from .estimate.ppcalc import total_pp


# 「前回からの変化」で、曲を伸ばしていない取得が続いた時にさかのぼる回数の上限
CHANGE_LOOKBACK = 30
# 取り先ごとの目標の国内順位の設定（ホームの「目標まで」）
TARGET_KEYS = {sources.BL: 'target_country_rank', sources.SS: 'ss_target_country_rank'}
# ScoreSaber の「先週から」: 順位の推移（self_history）の何日前から何日前までで一番新しい日の値を使うか（BeatLeader は API の先週の値）
LAST_WEEK_DAYS = (7, 10)


def _improved_since(store, t, player_id):
    """取得の回 t より後に記録した自己ベスト（総PP の増え gain の大きい順。同じなら新しい順）と、それで増えた総PP（重み付きの合計）。
    返り値は (曲の並び, 全部を一度に入れた総PP の差)。
    曲は、伸ばした曲（前の自己ベスト old_* がある）と初クリア（firstClear。前の自己ベストが無い）。初クリアは 2026-11-29 の利用者の要望
    「伸びた曲全部を表示してほしい」で足した（それまでは出さず、リストの外で初めてクリアした曲がホームのどこにも出なかった）。
    前の自己ベストは、t までに記録した物か、t より前のプレイの物（t の後に初めて記録した昔のプレイ）。NF のスコアも自己ベストに数える
    （review.py の初クリアの決め方と同じ。NF の自己ベストしか無かった曲を NF なしでクリアしたのは「伸ばした」、初めての自己ベストが NF なら初クリア）。
    初クリアは、そのプレイが t より後（timeset > t）の物だけ: t の後に初めて記録した自己ベストでも、新しくランクに入った譜面の昔のスコア・
    全部の取り直し（統計を公開にした後・PP の式の版やリウェイトの後）で初めて取れたスコア・プレイヤーを替えた後の取得は、前の取得の後に
    遊んだ曲ではない（refresh._save_self_scores は、手元に無かったスコアをプレイの日時に関係なく score_history に足す）。
    伸ばした曲は今までどおり（t までに記録のあった曲の、t の後に記録した自己ベスト。前の取得で取りこぼした t の直前のプレイも出る）。
    曲の PP（old_pp・pp）は今の式にそろえる（review.fixer。score_history の PP は記録した時の式の値で、リウェイトの前の記録は古い式のまま）。
    gain はその曲の新しい自己ベストだけを t の時点の並び（review.pp_at に、伸ばした曲の前の自己ベストを重ねた物。初クリアの曲は並びに無い）に
    入れた時の総PP の差で、振り返りの表の「総PP」と同じ求め方。曲の PP が増えても、自分の上位の曲に入らなければ総PP はほとんど増えない
    （2026-11-09 の利用者の要望で、曲の PP の増えと並べて出す）。ランクでない譜面は 0"""
    with store.lock:   # 接続を直に使う（review.pp_at など）間、取得のスレッドの書き込みと混ざらないように
        conn = store.conn
        rows = []
        for r in conn.execute('SELECT h.leaderboard_id AS lid, h.acc, h.pp, MAX(h.timeset) AS timeset, l.status '
                              'FROM score_history h LEFT JOIN leaderboards l ON l.leaderboard_id=h.leaderboard_id '
                              'WHERE h.recorded_at > ? GROUP BY h.leaderboard_id ORDER BY timeset DESC', (t,)).fetchall():
            old = conn.execute('SELECT acc, pp, timeset, recorded_at FROM score_history WHERE leaderboard_id=? AND timeset < ? '
                               'AND (recorded_at <= ? OR timeset <= ?) ORDER BY timeset DESC LIMIT 1',
                               (r['lid'], r['timeset'], t, t)).fetchone()
            if r['timeset'] > t:
                rows.append((r, old))       # 伸ばした（前の自己ベストがある）・初クリア（無い）
            elif old is not None and old['recorded_at'] <= t:
                rows.append((r, old))       # 前の取得で取りこぼした、その直前のプレイの更新（今までどおり出す）
        if not rows:
            return [], 0.0
        fix = review.fixer(conn, player_id)
        out, before, after = [], {}, {}
        for r, old in rows:
            a = fix(r['lid'], old['timeset'], old['acc'], old['pp']) if old else None
            b = fix(r['lid'], r['timeset'], r['acc'], r['pp'])
            if r['status'] == 3:
                after[r['lid']] = b
                if old:
                    before[r['lid']] = a
            out.append({'leaderboard_id': r['lid'], 'firstClear': old is None, 'old_acc': old['acc'] if old else None, 'old_pp': a,
                        'acc': r['acc'], 'pp': b, 'timeset': r['timeset'], 'old_timeset': old['timeset'] if old else None})
        base = {**review.pp_at(conn, player_id, t, fix), **before}
    for x in out:
        lid = x['leaderboard_id']
        x['gain'] = review.gain(base, {lid: after[lid]}) if lid in after else 0.0
    # 並びは総PP の増えの大きい順（2026-12-08 の利用者の要望「増えた有効 PP 順に」）。同じ値なら新しい順のまま（安定な並べ替え。
    # 小数の誤差で同じ値の順が入れ替わらないよう丸めて比べる）。ホームの画面はこの順のまま出す
    out.sort(key=lambda x: -round(x['gain'], 9))
    return out, review.gain(base, after)


def _in_lists(store, settings, items):
    """伸ばした曲ごとに、そのプレイの時点（自己ベストの timeset）で各セットの一番新しい出力に入っていたか（x['lists'] に
    [{preset, name}]）。ホームで「プレイリスト」の印を付け、見出しに「プレイリスト n・ほか m」と出す（2026-11-29 の利用者の要望
    「プレイリストとそれ以外で、伸びた曲全部を表示してほしい」）。
    セットの一番新しい出力は、そのプレイより前に最初に出力した回（review._recent_runs と同じく、同じリストを出し直した分は1回）で一番新しい物。
    ゲームの中のそのセットのプレイリストは、出力のたびに置き換わるので、前の回にだけ入っていた曲は数えない。プレイの後に出力した回も数えない。
    アーカイブしたセットも数える（しまう前に遊んだかもしれない。ゲームの中のファイルも消さない）。消したセットの出力も数え、名前は None。
    並びはタブの並び（アーカイブしたセットはその後ろ）"""
    if not items:
        return
    runs = store.q('SELECT e.run_id, r.preset, MIN(e.exported_at) AS at FROM exports e JOIN recommendation_runs r ON r.run_id=e.run_id '
                   'GROUP BY e.run_id ORDER BY at, e.run_id')
    ps = settings.presets(brief=True) + settings.presets(brief=True, archived=True)
    names = {p['id']: p['name'] for p in ps}
    order = {p['id']: i for i, p in enumerate(ps)}
    songs = {}   # run_id → その回に出力した曲
    for x in items:
        latest = {}
        for r in runs:
            if r['at'] is None:
                continue
            if r['at'] > x['timeset']:
                break
            latest[r['preset'] or 'p1'] = r['run_id']
        lists = []
        for preset, run_id in latest.items():
            if run_id not in songs:
                songs[run_id] = {v['leaderboard_id'] for v in store.q(
                    'SELECT leaderboard_id FROM recommendation_items WHERE run_id=? AND exported=1', (run_id,))}
            if x['leaderboard_id'] in songs[run_id]:
                lists.append({'preset': preset, 'name': names.get(preset)})
        x['lists'] = sorted(lists, key=lambda v: (order.get(v['preset'], len(order)), v['preset']))


def _compare(store, me, players, t):
    """取得の回 t と今の比較（伸ばした曲・抜いた人・抜かれた人）。players は今回のランキングの人"""
    snap = {x['player_id']: x for x in store.q('SELECT player_id, pp, country_rank FROM player_snapshots WHERE run_at=?', (t,))}
    prev = {k: v['country_rank'] for k, v in snap.items()}
    mine = snap.get(me['player_id'])
    my_prev = mine['country_rank'] if mine else None
    rank = me['country_rank']
    passed, passed_by = [], []
    if my_prev and rank:
        for r in players:
            p = prev.get(r['player_id'])
            if not p or r['player_id'] == me['player_id'] or not r['country_rank']:
                continue
            if p < my_prev and r['country_rank'] > rank:
                passed.append({'name': r['name'], 'countryRank': r['country_rank'], 'pp': r['pp']})
            elif p > my_prev and r['country_rank'] < rank:
                passed_by.append({'name': r['name'], 'countryRank': r['country_rank'], 'pp': r['pp']})
    passed.sort(key=lambda x: x['countryRank'])
    passed_by.sort(key=lambda x: x['countryRank'])
    improved, gain = _improved_since(store, t, me['player_id'])
    moved = bool(mine) and (my_prev != rank or abs((mine['pp'] or 0) - (me['pp'] or 0)) >= 0.005)
    return {'prev': prev, 'prevAt': t, 'myPrev': my_prev, 'improved': improved, 'improvedGain': gain, 'passed': passed,
            'passedBy': passed_by, 'changed': bool(improved or passed or passed_by or moved)}


def _changes(store, me, ranking_at, run_at):
    """「前回からの変化」。比べる回は、自分が伸ばした曲が見つかる所（最後に曲を伸ばす前の取得）まで前の取得へさかのぼる。抜いた・抜かれた人も
    同じ回から数える。遊んでいない日の取得で、伸ばした曲の一覧が空にならないように（順位の変化でさかのぼるのをやめると、上の人が
    ランキングからいなくなった・抜かれただけの取得で、前に伸ばした曲が消える。2026-12-15 に利用者の報告で直した）。
    さかのぼれる回に伸ばした曲が無ければ、ほかの変化（抜いた／抜かれた・自分の順位や PP）のある一番新しい回、それも無ければ直前の回と比べる"""
    runs = [r['run_at'] for r in store.q('SELECT DISTINCT run_at FROM player_snapshots WHERE player_id=? AND run_at < ? '
                                         'ORDER BY run_at DESC LIMIT ?', (me['player_id'], run_at, CHANGE_LOOKBACK))] if run_at else []
    if not runs:
        return {'prev': {}, 'prevAt': None, 'myPrev': None, 'improved': [], 'improvedGain': 0.0, 'passed': [], 'passedBy': []}
    players = store.q('SELECT player_id, name, pp, country_rank FROM players WHERE country=? AND seen_at=?', (me['country'], ranking_at))
    first = moved = None
    for t in runs:
        c = _compare(store, me, players, t)
        if c['improved']:
            return c
        first = first or c
        moved = moved or (c if c['changed'] else None)
    return moved or first


def _at_export(store, me):
    """「前回の出力から」の比べる元: 一番新しい出力（どのセットでも）の時刻と、その時刻以前で一番新しい取得の回の各人の PP・順位。
    返り値 ({exportAt, at}, {player_id: {pp, rank, country_rank}})。出力が無ければ (None, {})、出力の前に取得していなければ at が None。
    上下の人の表とタイルに出す（1週間に何回も遊ぶので「先週から」だけでは今回どうだったかが分からない。2026-11-01 の利用者の要望）"""
    e = store.q1('SELECT MAX(exported_at) AS t FROM exports')
    if not e or not e['t']:
        return None, {}
    r = store.q1('SELECT MAX(run_at) AS t FROM player_snapshots WHERE player_id=? AND run_at<=?', (me['player_id'], e['t']))
    if not r or not r['t']:
        return {'exportAt': e['t'], 'at': None}, {}
    snap = {x['player_id']: x for x in store.q('SELECT player_id, pp, rank, country_rank FROM player_snapshots WHERE run_at=?', (r['t'],))}
    return {'exportAt': e['t'], 'at': r['t']}, snap


def _review(store, settings, player_id, source):
    """前回のプレイリストの結果（review.last）。セットの並び（設定の presets の順＝おすすめの画面のタブの順）に並べ、セットの名前と
    取り先（source。タブの印）を付ける。出すのは今その取り先のセット（ScoreSaber の表示は ScoreSaber のセットの出力だけ。取り先を
    切り替えたセットの、前の取り先の DB に残った出力は出さない）。消したセット・アーカイブしたセットの分は出さない"""
    ps = [p for p in settings.presets(brief=True) if p.get('source', sources.BL) == source]
    rv = review.last(store, player_id, [p['id'] for p in ps])
    if not rv:
        return None
    names = {p['id']: p['name'] for p in ps}
    return {**rv, 'runs': [{**r, 'presetName': names[r['preset']], 'source': source} for r in rv['runs']]}


def _day(ts):
    return time.strftime('%Y-%m-%d', time.gmtime(ts))   # ss_refresh の self_history の日（UTC）と同じ


def _last_week(store, me, source, now=None):
    """タイルの「先週から」の元 (PP, 世界順位, 国内順位)。BeatLeader は API の先週の値。ScoreSaber は API に無いので、順位の推移
    （self_history。ScoreSaber の history＝PP・世界順位）の 7〜10日前で一番新しい日の値（国内順位は、その日にこのアプリで取得した時だけ）。
    無ければ None（画面は「—」）"""
    if source != sources.SS:
        return me['last_week_pp'], me['last_week_rank'], me['last_week_country_rank']
    now = now or time.time()
    r = store.q1('SELECT pp, rank, country_rank FROM self_history WHERE date BETWEEN ? AND ? ORDER BY date DESC LIMIT 1',
                 (_day(now - LAST_WEEK_DAYS[1] * 86400), _day(now - LAST_WEEK_DAYS[0] * 86400)))
    return (r['pp'], r['rank'], r['country_rank']) if r else (None, None, None)


def home(store, settings):
    """ホームの内容。store の取り先（BeatLeader / ScoreSaber）の自分（player_id / ss_player_id）・目標の順位（TARGET_KEYS）で作る。
    ScoreSaber に無い物（acc/pass/tech 別の PP・挑戦の回数・譜面の pass/acc/tech）は空のまま返る（画面は空の所を出さない）"""
    s = settings.values()
    source = getattr(store, 'source', sources.BL)
    me = store.q1('SELECT * FROM players WHERE player_id=? AND is_self=1', (sources.player_of(s, source),))
    if not me or me['pp'] is None:
        return {'hasData': False}
    country = me['country']
    rank = me['country_rank']
    ranking_at = int(store.meta('ranking_at') or 0)
    snap = store.q1('SELECT MAX(run_at) AS t FROM player_snapshots WHERE player_id=?', (me['player_id'],))
    run_at = snap['t'] if snap else None
    chg = _changes(store, me, ranking_at, run_at)
    since, then = _at_export(store, me)
    mine = then.get(me['player_id']) or {}

    # 目標順位の人と、そこまでの差（その人を超えるのに要る PP）
    target = s[TARGET_KEYS.get(source, 'target_country_rank')]
    trow = store.q1('SELECT name, pp, country_rank FROM players WHERE country=? AND country_rank=? AND seen_at=?',
                    (country, target, ranking_at))
    target_out = {'rank': target}
    if trow and trow['pp'] is not None:
        target_out.update(name=trow['name'], pp=trow['pp'], gap=max(0.0, trow['pp'] - me['pp']))

    # 上下の人。rankMove・ppMove は前回の出力の時点（_at_export）からの国内順位の上がり・PP の増え（その時に取得の範囲にいなかった人は None）
    n = s['neighbor_display']
    near = []
    if rank:
        # 自分はいつも入れる（ランキングが取れなかった回は、他の人は前回の値・自分は今回の値）
        rows = store.q('SELECT player_id, name, pp, country_rank, rank FROM players WHERE country=? AND (seen_at=? OR player_id=?) '
                       'AND country_rank BETWEEN ? AND ? ORDER BY country_rank, player_id=? DESC',
                       (country, ranking_at, me['player_id'], rank - n, rank + n, me['player_id']))
        for r in rows:
            o = then.get(r['player_id']) or {}
            near.append({'id': r['player_id'], 'name': r['name'], 'pp': r['pp'], 'countryRank': r['country_rank'],
                         'diff': (r['pp'] - me['pp']) if r['pp'] is not None else None,
                         'rankMove': (o['country_rank'] - r['country_rank']) if (o.get('country_rank') and r['country_rank']) else None,
                         'ppMove': (r['pp'] - o['pp']) if (o.get('pp') is not None and r['pp'] is not None) else None,
                         'self': r['player_id'] == me['player_id']})

    # 国内の PP の分布（取得した範囲の人）
    pool_pp = [r['pp'] for r in store.q('SELECT pp FROM players WHERE country=? AND seen_at=? AND pp IS NOT NULL',
                                        (country, ranking_at))]

    # 前回からの変化: 自分が伸ばした曲（初クリアも。曲の情報を足す。hash は曲のカバー画像）。★・モード・譜面の pass/acc/tech と、伸ばしたプレイの
    # フルコンボ・ミス（取り逃し＋バッドカット）・モディファイア・挑戦の回数（2026-11-27 の利用者の要望「★の数とか情報を増やしてほしい」）。
    # プレイの詳しい値は今の自己ベスト（scores）の物なので、伸ばした後にもう一度伸ばして日時が違う時は出さない。
    # プレイリストの曲か（lists）は _in_lists
    improved = []
    for x in chg['improved']:
        lid = x['leaderboard_id']
        lb = store.q1('SELECT hash, song_name, mapper, difficulty, mode, stars, pass_rating, acc_rating, tech_rating, status '
                      'FROM leaderboards WHERE leaderboard_id=?', (lid,)) or {}
        sc = store.q1('SELECT timeset, full_combo, missed_notes, bad_cuts, modifiers, play_count FROM scores '
                      'WHERE player_id=? AND leaderboard_id=?', (me['player_id'], lid))
        same = bool(sc) and sc['timeset'] == x['timeset']
        miss = None
        if same and (sc['missed_notes'] is not None or sc['bad_cuts'] is not None):
            miss = (sc['missed_notes'] or 0) + (sc['bad_cuts'] or 0)
        improved.append({**x, 'hash': lb.get('hash'), 'song': lb.get('song_name'), 'mapper': lb.get('mapper'),
                         'difficulty': lb.get('difficulty'), 'mode': lb.get('mode'), 'stars': lb.get('stars'),
                         'passRating': lb.get('pass_rating'), 'accRating': lb.get('acc_rating'), 'techRating': lb.get('tech_rating'),
                         'ranked': lb.get('status') == 3,
                         'fc': bool(sc['full_combo']) if same and sc['full_combo'] is not None else None, 'miss': miss,
                         'mods': (sc['modifiers'] or None) if same else None, 'playCount': sc['play_count'] if sc else None})
    _in_lists(store, settings, improved)

    # 総PPの確かめ（移植した計算の重み付けで、保存しているランクのスコアから計算し直す）
    pps = [r['pp'] for r in store.q('SELECT s.pp FROM scores s JOIN leaderboards l ON l.leaderboard_id=s.leaderboard_id '
                                    'WHERE s.player_id=? AND l.status=3', (me['player_id'],))]
    calc = total_pp(pps) if pps else None
    lw_pp, lw_rank, lw_country = _last_week(store, me, source)

    return {
        'hasData': True,
        'me': {'name': me['name'], 'pp': me['pp'], 'rank': me['rank'], 'countryRank': rank, 'country': country,
               'accPp': me['acc_pp'], 'passPp': me['pass_pp'], 'techPp': me['tech_pp'],
               'lastWeekPp': lw_pp, 'lastWeekRank': lw_rank, 'lastWeekCountryRank': lw_country, 'prevCountryRank': chg['myPrev'],
               # 前回の出力の時点（_at_export）の自分の PP・世界順位・国内順位（タイルの「前回の出力から」）
               'exportPp': mine.get('pp'), 'exportRank': mine.get('rank'), 'exportCountryRank': mine.get('country_rank')},
        'target': target_out, 'neighbors': near, 'poolPp': pool_pp,
        'improved': improved, 'improvedGain': chg['improvedGain'], 'passed': chg['passed'], 'passedBy': chg['passedBy'],
        'dataAt': run_at, 'prevAt': chg['prevAt'], 'sinceExport': since,
        'ppCheck': {'api': me['pp'], 'calc': calc, 'ok': calc is None or abs(calc - me['pp']) < 0.5},
        'history': store.q('SELECT date, pp, country_rank AS countryRank FROM self_history ORDER BY date DESC LIMIT 60'),
        'review': _review(store, settings, me['player_id'], source),
    }
