# 取得（core/fetch）: 差分更新・自己ベストの更新の検出・失敗のやり直し・429 の待ち。作り物の BeatLeader（fakebl.py）を使う
import pytest
from core.fetch import http as bhttp
from core.fetch.http import BLClient, NetError
from core.fetch.refresh import Refresher, pool_pages
from core.settings import Settings
from core.store.db import Store
from core import views
from core.estimate import clear
from fakebl import FakeBL


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    # 間隔の待ちを無くしてテストを速くする（待つべき秒数は sleeps に記録）
    monkeypatch.setattr(bhttp, 'GLOBAL_INTERVAL', 0)
    monkeypatch.setattr(bhttp, 'PLAYERS_INTERVAL', 0)
    sleeps = []
    monkeypatch.setattr(BLClient, '_sleep', lambda self, s: sleeps.append(s))
    return sleeps


def make(tmp_path, fake, **settings):
    st = Store(str(tmp_path / 'db.sqlite'))
    s = Settings(str(tmp_path / 'config'))
    s.update({'player_id': fake.self_id, 'pool_above': 5, 'pool_below': 5, 'target_country_rank': 3, **settings})
    return st, s, Refresher(st, s, lambda: BLClient('test/0', opener=fake))


def test_pool_pages():
    assert pool_pages(566, 100, 100, 500) == [5, 6, 7]
    assert pool_pages(566, 100, 100, 100) == [1, 5, 6, 7]
    assert pool_pages(30, 100, 100) == [1, 2]
    assert pool_pages(None, 100, 100) == []


def test_first_and_second_run(tmp_path):
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    p = r.run_sync()
    assert p['error'] is None and p['warnings'] == []
    assert st.q1('SELECT COUNT(*) AS n FROM leaderboards WHERE status=3')['n'] == 40    # 未ランクの難易度は入れない
    assert st.q1("SELECT upload_time FROM leaderboards WHERE leaderboard_id='LB001'")['upload_time'] == 1600001000
    assert st.q1('SELECT COUNT(*) AS n FROM scores WHERE player_id=?', (fake.self_id,))['n'] == 20
    pool = st.q1('SELECT COUNT(DISTINCT player_id) AS n FROM scores WHERE player_id<>?', (fake.self_id,))['n']
    assert pool == 10   # 上5人・下5人
    assert st.q1('SELECT COUNT(*) AS n FROM attempts')['n'] == 2

    # 2回目: 誰も変わっていなければ比較対象は取り直さない。ランク譜面の一覧も1日1回なので取らない
    fake.calls.clear()
    p = r.run_sync()
    assert p['skipped'] == 10
    paths = [c[0] for c in fake.calls]
    assert not any(x.endswith('/accgraph') and fake.self_id not in x for x in paths)
    assert '/maps' not in paths

    # 1人が新しいランクスコアを出したら、その人だけ取り直す
    fake.players[11]['lastRanked'] += 50     # 12位（自分の3つ下）
    fake.calls.clear()
    p = r.run_sync()
    got = [c[0] for c in fake.calls if c[0].endswith('/accgraph')]
    assert sorted(got) == sorted(['/player/%s/accgraph' % fake.self_id, '/player/9012/accgraph'])


def test_improvement_is_recorded(tmp_path):
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    assert views.home(st, s)['improved'] == []          # 初回の取り込みは「伸ばした」に数えない
    fake.my_scores['LB003'] = {'acc': 0.99, 'time': 1695000000}
    r.run_sync()
    imp = views.home(st, s)['improved']
    assert len(imp) == 1 and imp[0]['leaderboard_id'] == 'LB003' and imp[0]['acc'] == 0.99
    assert st.q1("SELECT COUNT(*) AS n FROM score_history WHERE leaderboard_id='LB003'")['n'] == 2
    # ホームに出す曲の情報（★・モード・譜面の難しさ・伸ばしたプレイの日時・前の自己ベストの日時・ミス・モディファイア・挑戦の回数）
    x, lb = imp[0], st.q1("SELECT stars, pass_rating, mode FROM leaderboards WHERE leaderboard_id='LB003'")
    assert (x['stars'], x['passRating'], x['mode'], x['ranked']) == (lb['stars'], lb['pass_rating'], 'Standard', True)
    old = st.q1("SELECT MIN(timeset) AS t FROM score_history WHERE leaderboard_id='LB003'")['t']
    assert (x['timeset'], x['old_timeset']) == (1695000000, old) and old < 1695000000
    assert (x['fc'], x['miss'], x['mods'], x['playCount']) == (False, 1, None, 3)
    # 今の自己ベストが、伸ばした時の後にまた変わっていたら（日時が違う）、プレイの詳しい値は出さない
    with st.tx():
        st.conn.execute("UPDATE scores SET timeset=timeset+1 WHERE leaderboard_id='LB003' AND player_id=?", (fake.self_id,))
    x = views.home(st, s)['improved'][0]
    assert (x['fc'], x['miss'], x['mods']) == (None, None, None) and x['stars'] == lb['stars']


def ranked_pps(st, pid):
    return {r['leaderboard_id']: r['pp'] for r in st.q('SELECT s.leaderboard_id, s.pp FROM scores s JOIN leaderboards l '
                                                       'USING(leaderboard_id) WHERE s.player_id=? AND l.status=3', (pid,))}


def test_improved_total_pp_gain(tmp_path):
    # 伸ばした曲の総PP（重み付きの合計）の増え: 曲ごと（その曲だけを前の並びに入れた差）と全部（前後の自己ベストの並びの総PP の差）。
    # 総PP の増えは曲の PP の増えを超えない。並びの下の方の曲は、曲の PP が増えても総PP の増えは小さい
    from core import review
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    before = ranked_pps(st, fake.self_id)
    low = min(before, key=before.get)                     # 自分の並びで一番下の曲
    fake.my_scores[low] = {'acc': fake.my_scores[low]['acc'] + 0.01, 'time': 1695000000}
    r.run_sync()
    h = views.home(st, s)
    (x,) = h['improved']
    raw = x['pp'] - x['old_pp']
    assert x['leaderboard_id'] == low and raw > 0
    assert x['old_pp'] == pytest.approx(before[low], abs=1e-6)
    assert 0 < x['gain'] < raw * 0.9                     # 下の方の曲なので重みの分だけ小さい
    assert h['improvedGain'] == pytest.approx(x['gain'])
    assert h['improvedGain'] == pytest.approx(review.total(ranked_pps(st, fake.self_id)) - review.total(before), abs=1e-6)

    # 2曲を同時に伸ばした時: 全部の増えは前後の並びの差で、曲ごとの増えはその曲だけを入れた差
    before = ranked_pps(st, fake.self_id)
    top = max(before, key=before.get)
    for lid in (low, top):
        fake.my_scores[lid] = {'acc': fake.my_scores[lid]['acc'] + 0.005, 'time': 1695000100}
    r.run_sync()
    h = views.home(st, s)
    by = {x['leaderboard_id']: x for x in h['improved']}
    assert set(by) == {low, top}
    assert by[top]['gain'] == pytest.approx(by[top]['pp'] - by[top]['old_pp'], abs=1e-6)   # 一番上の曲は重み 1
    assert h['improvedGain'] == pytest.approx(review.total(ranked_pps(st, fake.self_id)) - review.total(before), abs=1e-6)
    assert views.home(st, s)['improvedGain'] == h['improvedGain']


def test_changes_survive_refresh_without_changes(tmp_path):
    # 変化の無い取得を続けても、前の変化（伸ばした曲・抜いた人）は消えず、比べる時点は変化の前の取得のまま
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    first = views.home(st, s)['dataAt']
    assert views.home(st, s)['prevAt'] is None
    fake.my_scores['LB003'] = {'acc': 0.99, 'time': 1695000000}
    me, a = fake.players[14], fake.players[13]
    fake.players[13:15] = [me, a]
    me['pp'], a['pp'] = 9871, 9870
    r.run_sync()
    r.run_sync()                                         # 何も変わっていない取得
    h = views.home(st, s)
    assert h['prevAt'] == first and h['dataAt'] > first + 1
    assert [x['leaderboard_id'] for x in h['improved']] == ['LB003'] and h['improved'][0]['acc'] == 0.99
    assert [x['name'] for x in h['passed']] == [a['name']] and h['me']['prevCountryRank'] == 15

    # 次に変化があれば、比べるのはその前の取得（前の変化は出さない）
    before = h['dataAt']
    fake.my_scores['LB004'] = {'acc': 0.98, 'time': 1695000100}
    r.run_sync()
    h = views.home(st, s)
    assert h['prevAt'] == before
    assert [x['leaderboard_id'] for x in h['improved']] == ['LB004'] and h['passed'] == []


def test_improved_songs_survive_rank_moves(tmp_path):
    # 遊んでいない取得で、順位だけが動いても（上の人がランキングからいなくなった・下の人に抜かれた）、伸ばした曲は消えない。
    # 抜いた人・抜かれた人も、最後に曲を伸ばす前の取得から数える
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    first = views.home(st, s)['dataAt']
    rank = views.home(st, s)['me']['countryRank']
    fake.my_scores['LB003'] = {'acc': 0.99, 'time': first + 1}
    r.run_sync()
    gone = fake.players.pop(5)                           # 自分より上の人がいなくなった（自分の PP はそのまま）
    r.run_sync()
    h = views.home(st, s)
    assert gone['id'] != fake.self_id and h['me']['countryRank'] == rank - 1
    assert h['prevAt'] == first and [x['leaderboard_id'] for x in h['improved']] == ['LB003']
    i = next(i for i, p in enumerate(fake.players) if p['id'] == fake.self_id)
    me, low = fake.players[i], fake.players[i + 1]       # 下の人に抜かれた
    low['pp'] = me['pp'] + 0.5
    fake.players[i:i + 2] = [low, me]
    r.run_sync()
    h = views.home(st, s)
    assert h['prevAt'] == first and [x['leaderboard_id'] for x in h['improved']] == ['LB003']
    assert h['me']['countryRank'] == rank and h['me']['prevCountryRank'] == rank
    assert [x['name'] for x in h['passedBy']] == [low['name']]


def test_rank_moves_without_improved_songs(tmp_path):
    # さかのぼれる回に伸ばした曲が1つも無ければ、順位などが変わった一番新しい取得と比べる（その後の変化の無い取得で消えない）
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    r.run_sync()
    before = views.home(st, s)['dataAt']
    fake.players.pop(5)
    r.run_sync()
    r.run_sync()
    h = views.home(st, s)
    assert h['prevAt'] == before and h['improved'] == []
    assert h['me']['prevCountryRank'] == h['me']['countryRank'] + 1


def test_changes_without_any_change(tmp_path):
    # どこまでさかのぼっても変化が無ければ、直前の取得と比べる（「ありません」）
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    for _ in range(3):
        r.run_sync()
    runs = [x['run_at'] for x in st.q('SELECT DISTINCT run_at FROM player_snapshots ORDER BY run_at')]
    h = views.home(st, s)
    assert h['prevAt'] == runs[-2] and h['improved'] == [] and h['passed'] == [] and h['passedBy'] == []


def test_first_clear_is_shown(tmp_path):
    # 初クリア（前の取得の時点で自己ベストの記録が無かった曲）も「自分が伸ばした曲」に出し、総PP の増えにも入れる（2026-11-29 の利用者の要望）。
    # プレイリストの曲（そのプレイの時点で、セットの一番新しい出力に入っていた曲）には lists にセットが入る
    from types import SimpleNamespace
    from core import review
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    t = int(st.meta('last_run_at'))
    before = ranked_pps(st, fake.self_id)
    new = next(lb for lb, _, _ in fake.maps if lb not in fake.my_scores)
    item = {'leaderboard_id': 'LB003', 'kind': 'played', 'est_acc': 0.95, 'est_pp': 1.0, 'gain': 1.0, 'rank_up': 0, 'confidence': 1.0}
    review.record_export(st, SimpleNamespace(my_scores={}), [item], [], {}, 'x.bplist', t)   # LB003 だけのリストを出力した
    fake.my_scores['LB003'] = {'acc': 0.99, 'time': t + 1}
    fake.my_scores[new] = {'acc': 0.95, 'time': t + 2}       # リストの外の曲を初めてクリア
    r.run_sync()
    h = views.home(st, s)
    by = {x['leaderboard_id']: x for x in h['improved']}
    assert h['prevAt'] == t and sorted(by) == sorted([new, 'LB003'])
    # 並びは総PP の増えの大きい順（views._improved_since。画面はこの順のまま出す）
    assert [x['leaderboard_id'] for x in h['improved']] == sorted(by, key=lambda k: -by[k]['gain'])
    x = by[new]
    assert x['firstClear'] and (x['old_acc'], x['old_pp'], x['old_timeset']) == (None, None, None)
    assert x['acc'] == 0.95 and x['ranked'] and x['pp'] > 0 and 0 < x['gain'] <= x['pp'] + 1e-9
    assert not by['LB003']['firstClear'] and by['LB003']['old_acc'] is not None
    # 見出しの総PP の増えは初クリアの分も入れた、前後の自己ベストの並びの差
    assert h['improvedGain'] == pytest.approx(review.total(ranked_pps(st, fake.self_id)) - review.total(before), abs=1e-6)
    assert h['improvedGain'] > by['LB003']['gain']
    assert by['LB003']['lists'] == [{'preset': 'p1', 'name': s.presets(brief=True)[0]['name']}] and by[new]['lists'] == []


def test_old_play_is_not_first_clear(tmp_path):
    # 前の取得の後に初めて取れた自己ベストでも、プレイがその取得より前の物（新しくランクに入った譜面の昔のスコア・全部の取り直しで
    # 初めて取れたスコアなど）は初クリアに出さない。自分の PP が変わったので、比べる時点はさかのぼらない。
    # その後にその曲を伸ばせば、昔のプレイからの「伸ばした曲」（初クリアではない）
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    first = views.home(st, s)['dataAt']
    new = next(lb for lb, _, _ in fake.maps if lb not in fake.my_scores)
    fake.my_scores[new] = {'acc': 0.95, 'time': 1695000000}   # 1回目の取得より前の日時
    fake.players[14]['pp'] += 5
    r.run_sync()
    r.run_sync()
    h = views.home(st, s)
    assert h['prevAt'] == first and h['improved'] == []
    t = int(st.meta('last_run_at'))
    fake.my_scores[new] = {'acc': 0.97, 'time': t + 1}
    r.run_sync()
    (x,) = views.home(st, s)['improved']
    assert x['leaderboard_id'] == new and not x['firstClear'] and (x['old_acc'], x['old_timeset']) == (0.95, 1695000000)


T0 = 1_000_000   # 比べる取得の回（下の2つのテスト）


def _history(tmp_path, recs):
    """自己ベストの記録を DB に直接入れる。recs は [(譜面, 精度, PP, プレイの日時, 記録した取得の回, モディファイア)] を譜面ごとに古い順。
    今の自己ベスト（scores）は譜面ごとに一番新しい記録。譜面にレーティングが無いので、PP は記録の値のまま（review.fixer）"""
    st = Store(str(tmp_path / 'h.sqlite'))
    with st.tx():
        for lid, acc, pp, ts, rec, mods in recs:
            st.upsert('leaderboards', {'leaderboard_id': lid, 'song_name': 'Song ' + lid, 'status': 3, 'stars': 6.0}, ['leaderboard_id'])
            st.conn.execute('INSERT INTO score_history(leaderboard_id, acc, pp, timeset, recorded_at) VALUES(?,?,?,?,?)', (lid, acc, pp, ts, rec))
            st.upsert('scores', {'player_id': 'me', 'leaderboard_id': lid, 'acc': acc, 'pp': pp, 'timeset': ts, 'modifiers': mods},
                      ['player_id', 'leaderboard_id'])
    return st


def test_improved_since_kinds(tmp_path):
    # 伸ばした曲（前の取得の時点で記録があった）・初クリア（無かった）・昔のプレイ（前の取得の後に初めて記録したが、プレイはその前）の分け方。
    # NF のスコアも自己ベストに数える（review.py の初クリアの決め方と同じ）
    from core import review
    t = T0
    st = _history(tmp_path, [
        ('L1', 0.90, 100, t - 500, t - 400, ''), ('L1', 0.92, 110, t + 500, t + 1000, ''),    # 伸ばした
        ('L2', 0.85, 80, t + 600, t + 1000, ''),                                                # 初クリア
        ('L3', 0.88, 90, t - 600, t + 1000, ''),                                                # 昔のプレイ（新しくランクに入った譜面など）: 出さない
        ('L4', 0.80, 70, t - 700, t + 1000, ''), ('L4', 0.83, 75, t + 700, t + 1000, ''),      # 昔のプレイを初めて取った同じ回に伸ばした: 伸ばした
        ('L5', 0.70, 0, t - 800, t - 400, 'NF'), ('L5', 0.86, 85, t + 800, t + 1000, ''),     # NF の自己ベストしか無かった曲: 伸ばした
        ('L6', 0.75, 0, t + 900, t + 1000, 'NF'),                                               # 初めての自己ベストが NF: 初クリア（PP は 0）
        ('L7', 0.90, 95, t - 900, t - 400, ''), ('L7', 0.91, 96, t - 50, t + 1000, ''),        # 前の取得で取りこぼした直前のプレイ: 今までどおり
        ('L8', 0.74, 0, t + 850, t + 1000, 'NF'),                                               # L6 より前の NF の初クリア（総PP の増えが L6 と同じ 0）
    ])
    out, total = views._improved_since(st, t, 'me')
    # 並びは総PP の増え（gain）の大きい順（2026-12-08 の利用者の要望）。同じ値（L6・L8 の 0）なら新しい順。L3 は出さない
    assert [x['leaderboard_id'] for x in out] == ['L5', 'L2', 'L1', 'L4', 'L7', 'L6', 'L8']
    assert [x['gain'] for x in out] == sorted((x['gain'] for x in out), reverse=True)
    by = {x['leaderboard_id']: x for x in out}
    assert {k for k, x in by.items() if x['firstClear']} == {'L2', 'L6', 'L8'}
    assert (by['L2']['acc'], by['L2']['old_acc'], by['L2']['old_pp'], by['L2']['old_timeset']) == (0.85, None, None, None)
    assert (by['L4']['old_acc'], by['L4']['old_timeset']) == (0.80, t - 700)
    assert (by['L1']['old_acc'], by['L5']['old_acc'], by['L7']['old_acc']) == (0.90, 0.70, 0.90)
    # 総PP: 前の取得の時点の並び（昔のプレイの L3 も入る）に新しい自己ベストを入れた差。初クリアは並びに足すだけ
    base = {'L1': 100, 'L3': 90, 'L4': 70, 'L5': 0, 'L7': 95}
    new = {'L1': 110, 'L2': 80, 'L4': 75, 'L5': 85, 'L6': 0, 'L7': 96, 'L8': 0}
    assert total == pytest.approx(review.total({**base, **new}) - review.total(base))
    for lid, pp in new.items():
        assert by[lid]['pp'] == pp and by[lid]['gain'] == pytest.approx(review.total({**base, lid: pp}) - review.total(base)), lid
    assert by['L2']['gain'] > 0 and by['L6']['gain'] == by['L8']['gain'] == 0


def test_improved_in_lists(tmp_path):
    # プレイリストの印（views._in_lists）: そのプレイの時点で、各セットの一番新しい出力に入っていた曲。前の回にだけ入っていた曲・
    # プレイの後に出力した回は数えない。アーカイブしたセット・消したセットの出力も数える（消したセットは名前が無い）。並びはタブの並び
    t = T0
    s = Settings(str(tmp_path / 'config'))
    p2 = s.add_preset('ワンセイバー')
    p3 = s.add_preset('しまったセット')
    s.archive_preset(p3, t)
    names = {p['id']: p['name'] for p in s.presets(brief=True) + s.presets(brief=True, archived=True)}
    st = Store(str(tmp_path / 'db.sqlite'))

    def export(preset, at, songs):
        with st.tx():
            run = st.conn.execute('INSERT INTO recommendation_runs(created_at, settings, preset) VALUES(?,?,?)', (at, '{}', preset)).lastrowid
            for lid in songs:
                st.conn.execute("INSERT INTO recommendation_items(run_id, leaderboard_id, kind, exported) VALUES(?,?,'played',1)", (run, lid))
            st.conn.execute("INSERT INTO recommendation_items(run_id, leaderboard_id, kind, exported) VALUES(?,'X','played',0)", (run,))   # 次点
            st.conn.execute("INSERT INTO exports(run_id, exported_at, path, method) VALUES(?,?,'x','write')", (run, at))
    export('p1', t - 100, ['A', 'B'])
    export(p2, t + 50, ['C', 'D'])
    export(p3, t + 60, ['E'])          # アーカイブしたセット
    export('p9', t + 70, ['F'])        # 消したセット
    export('p1', t + 100, ['A', 'C'])  # p1 の次の出力（B は外れた）
    export(p2, t + 400, ['G'])         # G はプレイの後に出力した
    plays = [('A', t + 200), ('B', t + 200), ('B', t), ('C', t + 200), ('C', t + 80), ('E', t + 200), ('F', t + 200), ('G', t + 300),
             ('H', t + 200), ('X', t + 200)]
    items = [{'leaderboard_id': lid, 'timeset': ts} for lid, ts in plays]
    views._in_lists(st, s, items)
    got = [[(v['preset'], v['name']) for v in x['lists']] for x in items]
    assert got == [[('p1', names['p1'])], [], [('p1', names['p1'])], [('p1', names['p1']), (p2, 'ワンセイバー')], [(p2, 'ワンセイバー')],
                   [(p3, 'しまったセット')], [('p9', None)], [], [], []]


def test_map_range(tmp_path):
    # 自分のランクのスコアの譜面の特徴の範囲（中央・75%点・95%点と最大）。NF のスコアは数えない。少なすぎる時は出さない
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    rg = clear.map_range(st, fake.self_id)
    mine = lambda col: sorted(x[col] for x in st.q('SELECT l.%s FROM scores s JOIN leaderboards l USING(leaderboard_id) '
                                                   'WHERE s.player_id=?' % col, (fake.self_id,)))
    passes, techs = mine('pass_rating'), mine('tech_rating')
    assert len(passes) == 20 and rg['pass'] == {'p50': passes[9], 'p75': passes[14], 'p95': passes[18], 'max': passes[-1]}
    assert rg['tech']['p50'] == techs[9]    # R5（未プレイの曲の tech による下げ）の基準
    assert rg['njs']['max'] == max(x['njs'] for x in st.q('SELECT njs FROM leaderboards WHERE status=3 AND leaderboard_id IN '
                                                          '(SELECT leaderboard_id FROM scores WHERE player_id=?)', (fake.self_id,)))
    with st.tx():
        st.conn.execute("UPDATE scores SET modifiers='NF,FS' WHERE player_id=? AND leaderboard_id='LB019'", (fake.self_id,))
    few = clear.map_range(st, fake.self_id)             # NF を除くと19曲（20曲より少ない）: 95%点の代わりに最大
    assert few['pass']['p95'] == few['pass']['max'] and few.keys() == rg.keys()
    with st.tx():
        st.conn.execute("UPDATE scores SET modifiers='NF,FS' WHERE player_id=? AND leaderboard_id NOT IN ('LB000','LB001','LB002','LB003')", (fake.self_id,))
    assert clear.map_range(st, fake.self_id) == {}      # NF を除くと4曲（5曲より少ない）


def test_passed_and_passed_by(tmp_path):
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    me = fake.players[14]
    # 自分が2人を抜き、1人に抜かれる（並びを入れ替えて pp もそれらしく）
    a, b, c = fake.players[12], fake.players[13], fake.players[15]
    fake.players[12:16] = [me, a, c, b]
    fake.players[12]['pp'], fake.players[13]['pp'], fake.players[14]['pp'], fake.players[15]['pp'] = 9871, 9870, 9869, 9868
    r.run_sync()
    h = views.home(st, s)
    assert h['me']['countryRank'] == 13
    assert {x['name'] for x in h['passed']} == {a['name'], b['name']}
    assert h['passedBy'] == []


def test_home_target_and_neighbors(tmp_path):
    fake = FakeBL()
    st, s, r = make(tmp_path, fake, neighbor_display=2)
    r.run_sync()
    h = views.home(st, s)
    assert h['hasData'] and h['me']['countryRank'] == 15
    assert h['target']['rank'] == 3 and abs(h['target']['gap'] - 120) < 1e-6
    assert [n['countryRank'] for n in h['neighbors']] == [13, 14, 15, 16, 17]


def test_home_since_last_export(tmp_path):
    # 上下の人とタイルの「前回の出力から」: 一番新しい出力（どのセットでも）の時刻以前で一番新しい取得の回の PP・順位と、今の差。
    # 出力が無い時は出さない（None）
    fake = FakeBL()
    st, s, r = make(tmp_path, fake, neighbor_display=2)
    r.run_sync()
    h = views.home(st, s)
    assert h['sinceExport'] is None and h['me']['exportPp'] is None
    assert all(n['rankMove'] is None and n['ppMove'] is None for n in h['neighbors'])
    first = h['dataAt']
    export = lambda t: st.conn.execute("INSERT INTO exports(run_id, exported_at, path, method) VALUES(1, ?, 'x', 'write')", (t,))
    with st.tx():
        export(first)                                    # 1回目の取得の直後に出力（別のセットの古い出力も混ぜる）
        export(first - 5000)
    me, a = fake.players[14], fake.players[13]           # 自分（15位・9850PP）が 14位（9860PP）の人を抜く
    fake.players[13:15] = [me, a]
    me['pp'], a['pp'] = 9871, 9870
    r.run_sync()
    h = views.home(st, s)
    assert h['sinceExport'] == {'exportAt': first, 'at': first}
    assert (h['me']['exportCountryRank'], h['me']['exportPp'], h['me']['exportRank']) == (15, 9850, 150)
    assert h['me']['countryRank'] == 14
    by = {n['id']: n for n in h['neighbors']}
    assert by[me['id']]['self'] and by[me['id']]['rankMove'] == 1 and by[me['id']]['ppMove'] == pytest.approx(21)
    assert by[a['id']]['rankMove'] == -1 and by[a['id']]['ppMove'] == pytest.approx(10)
    assert all(n['rankMove'] == 0 and n['ppMove'] == 0 for n in h['neighbors'] if n['id'] not in (me['id'], a['id']))
    # 取得の後にもう一度出力した（まだ遊んでいない）: 比べる元は今の取得の回＝差は全部 0
    with st.tx():
        export(h['dataAt'] + 10)
    h = views.home(st, s)
    assert h['sinceExport']['at'] == h['dataAt'] and all(n['rankMove'] == 0 and n['ppMove'] == 0 for n in h['neighbors'])


def test_player_not_found(tmp_path):
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    s.update({'player_id': '999'})
    assert r.run_sync()['error'] == 'player-not-found'


def test_offline_keeps_old_data(tmp_path):
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    r.run_sync()
    fake.fail['/player/%s' % fake.self_id] = 99
    p = r.run_sync()
    assert p['error'] == 'offline'
    assert views.home(st, s)['hasData']


def test_retry_then_success(no_wait):
    fake = FakeBL()
    fake.fail['/player/9015'] = 2
    c = BLClient('t', opener=fake)
    assert c.get('/player/9015')['id'] == '9015'
    assert no_wait.count(1) == 1 and no_wait.count(2) == 1   # 1秒・2秒待ってやり直した


def test_retry_gives_up():
    fake = FakeBL()
    fake.fail['/player/9015'] = 99
    with pytest.raises(NetError) as e:
        BLClient('t', opener=fake).get('/player/9015')
    assert e.value.code == 'offline'
    assert len(fake.calls) == 1 + bhttp.RETRIES


def test_429_waits_and_gives_up(no_wait):
    fake = FakeBL()
    fake.status_for['/player/9015'] = 429
    with pytest.raises(NetError) as e:
        BLClient('t', opener=fake).get('/player/9015')
    assert e.value.code == 'http-429'
    assert len(fake.calls) == 1 + bhttp.RETRY_429
    assert 10.0 in no_wait   # 区切りの時刻が分からない時は10秒待つ


def test_4xx_is_not_retried():
    fake = FakeBL()
    with pytest.raises(NetError) as e:
        BLClient('t', opener=fake).get('/nope')
    assert e.value.code == 'http-404' and len(fake.calls) == 1


def test_user_agent_is_sent():
    seen = []
    fake = FakeBL()

    def opener(req, timeout):
        seen.append(req.get_header('User-agent'))
        return fake(req, timeout)
    BLClient('blnext/9.9', opener=opener).get('/player/9015')
    assert seen == ['blnext/9.9']


def test_cancel(tmp_path):
    fake = FakeBL()
    st, s, r = make(tmp_path, fake)
    c = BLClient('t', opener=fake)
    c.cancel_event.set()
    r.client_factory = lambda: c
    p = r.run_sync()
    assert p['cancelled'] and p['error'] is None
