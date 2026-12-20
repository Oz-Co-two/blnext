# ScoreSaber の枠の切り替え（前の枠 → PPv3。core/fetch/ss_refresh.py の old_realm・_switch・_fetch_curves・_check_formula、views・review の比べ方）。
# 作り物の ScoreSaber（fakess.py）は枠ごとに違う★・PP・順位を返す。前の枠のデータは、この版の取得に前の枠を見させて作る（old_frame）。ネットに出ない。
# 切り替えの後の★の範囲とリスト（serve.py）は test_ss_realm_serve.py、ランク譜面の変化の見張りは test_ss_new_maps.py
import json

import pytest

from core import review, views
from core.estimate import sspp
from core.fetch import scoresaber as ss, ss_refresh
from core.store.db import MIGRATIONS, Store
from fakebl import FakeBL
from fakess import FakeSS
from test_ss_fetch import SS_POOL, T0, at, make, n, no_wait   # noqa: F401（at・no_wait は fixture）

DAY = 86400
OLD_META = ('maps_diff', 'maps_diff_sig', 'maps_gap', 'prev_run_at', 'new_maps')


def old_frame(r, sst, monkeypatch):
    """前の版が取ったデータ: 枠 1 を見て取得し、枠の印を消す（前の版の DB には印が無い）"""
    with monkeypatch.context() as m:
        m.setattr(ss, 'REALM', 1)
        m.setattr(ss, 'REALM_START', 0)
        p = r.run_sync()
    assert p['warnings'] == []
    with sst.tx():
        sst.conn.execute("DELETE FROM meta WHERE key='realm'")
        sst.set_meta('maps_diff_sig', 'x')


@pytest.fixture
def old(tmp_path, at, monkeypatch):
    """前の枠のデータのある人（T0 に取った）。PPv3 の枠の始まりは T0 の 2 日後"""
    fss = FakeSS()
    fss.days = [(T0 + 2 * DAY, 5900, 160), (T0 + 3 * DAY, 5910, 155)]
    monkeypatch.setattr(ss, 'REALM_START', T0 + 2 * DAY)
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    old_frame(r, sst, monkeypatch)
    at(T0 + 4 * DAY)
    fss.calls.clear()
    return bl, fss, st, sst, s, r


def dump(sst):
    """DB の中身の全部（取得の回の番号だけは除く）"""
    tables = [t['name'] for t in sst.q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    return {t: [tuple(x.values()) for x in sst.q('SELECT * FROM %s ORDER BY 1, 2' % t) if x.get('key') != 'last_run_started'] for t in tables}


def codes(p):
    return [w['code'] for w in p['warnings']]


# ---- 渡す枠 ----

def test_every_request_names_the_realm(tmp_path, at):
    # realmId を省くと API の側で決めた枠になる: 全部の口で明示する（自分のリプレイを探す口だけは、全部のプレイが入る枠 1）
    fss = FakeSS()
    fss.my_scores['5001']['acc'] = 0.97                # 曲線を取る口も
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    r.run_sync()
    at(T0 + DAY)
    fss.rank('5050', 7.5)
    r.run_sync()
    c = ss.SSClient('t', opener=fss)
    ss.search_players(c, 'Player')
    assert {q.get('realmId') for p, q in fss.calls if '/realms/' not in p} == {'2'}
    assert {p for p, _ in fss.calls if '/realms/' in p} == {'/api/v2/realms/2/pp-curve'}
    assert len({p.split('/')[3] + p.split('/')[-1] for p, _ in fss.calls}) >= 5
    fss.calls.clear()
    assert ss.my_score(c, fss.self_id, fss.song_hash('5001'), 'Standard', 'ExpertPlus') == (50010, True)
    assert [q for _, q in fss.calls] == [{'realmId': '1'}]


# ---- 切り替え ----

def test_old_data_is_recognized(old, tmp_path):
    sst = old[3]
    assert ss_refresh.old_realm(sst) and sst.meta('realm') is None
    fresh = Store(str(tmp_path / 'new.sqlite'), source='ss')
    assert not ss_refresh.old_realm(fresh)             # まだ何も取っていない DB
    with fresh.tx():
        fresh.upsert('self_history', {'date': '2026-12-01', 'pp': 1}, ['date'])
    assert ss_refresh.old_realm(fresh)                 # 順位の記録だけでも、あれば前の枠の物


def test_switch_replaces_everything_of_the_old_realm(old):
    bl, fss, st, sst, s, r = old
    mine = fss.self_id
    before = {x['leaderboard_id']: x for x in sst.q('SELECT * FROM leaderboards')}
    assert before['5003']['stars'] == fss.old_stars('5003') != fss.stars_of('5003')
    me0 = sst.q1('SELECT * FROM players WHERE is_self=1')
    hist = sst.q('SELECT leaderboard_id, timeset, acc, recorded_at FROM score_history ORDER BY 1')
    pid = s.add_preset('SS', copy_from='p1')
    s.update({'source': 'ss', 'star_min': 4, 'star_max': 6}, preset=pid)
    with sst.tx():
        sst.conn.execute("INSERT INTO user_marks(leaderboard_id, mark, preset, updated_at) VALUES('5001', 'never', '', 1), ('5002', 'pin', ?, 1)", (pid,))
        sst.conn.execute("INSERT INTO recommendation_runs(run_id, created_at, preset) VALUES(1, 5, ?)", (pid,))
        sst.conn.execute('INSERT INTO recommendation_items(run_id, leaderboard_id, gain, reason, exported) VALUES(1, ?, 12.5, ?, 1)', ('5003', '{}'))
        sst.conn.execute('INSERT INTO exports(run_id, exported_at) VALUES(1, 5)')
        sst.conn.execute("INSERT INTO rec_lists(preset, made_at, settings, payload) VALUES(?, 5, '{}', '{}')", (pid,))
    kept = {t: sst.q('SELECT * FROM %s' % t) for t in ('user_marks', 'recommendation_runs', 'recommendation_items', 'exports')}

    p = r.run_sync()
    assert p['error'] is None and p['warnings'] == []
    run = T0 + 4 * DAY
    assert sst.meta('realm') == '2' and sst.meta('realm_at') == sst.meta('last_run_at') == sst.meta('maps_fetched_at') == str(run)
    # 譜面・スコアの★と PP・順位が PPv3 の物（全部 API の PPv3 の値）
    assert {x['leaderboard_id']: x['stars'] for x in sst.q('SELECT * FROM leaderboards WHERE status=3')} == {lb: v for lb, v, _ in fss.maps}
    rows = sst.q('SELECT * FROM scores')
    assert {x['player_id'] for x in rows} == SS_POOL | {mine}
    for x in rows:
        assert x['stars'] == fss.stars_of(x['leaderboard_id'])
        assert x['pp'] == pytest.approx(fss._score(x['leaderboard_id'], fss._scores_of(x['player_id'])[x['leaderboard_id']])['score']['pp'])
    me = sst.q1('SELECT * FROM players WHERE is_self=1')
    assert (me['pp'], me['country_rank']) == (fss.players[14]['pp'], 15) and me['pp'] != me0['pp'] and me['country_rank'] != me0['country_rank']
    assert {x['run_at'] for x in sst.q('SELECT * FROM player_snapshots')} == {run}
    assert [(x['date'], x['pp'], x['source']) for x in sst.q('SELECT * FROM self_history ORDER BY date')] == [
        (ss_refresh._day(T0 + 2 * DAY), 5900, 'api'), (ss_refresh._day(T0 + 3 * DAY), 5910, 'api'), (ss_refresh._day(run), me['pp'], 'run')]
    assert sst.q('SELECT player_id FROM players WHERE pp IS NOT NULL AND seen_at IS NOT ?', (run,)) == []
    # 自分のスコア・比較対象は全部取り直した
    assert [q['sort'] for q in fss.calls_to('/%s/scores' % mine)] == ['top']
    assert all(q['sort'] == 'top' for pth, q in fss.calls if pth.endswith('/scores'))
    # 自己ベストの記録は精度と日時が残り、PP は新しい式
    got = sst.q('SELECT * FROM score_history ORDER BY 1')
    assert [{k: x[k] for k in hist[0]} for x in got] == hist
    assert all(x['pp'] == pytest.approx(sspp.pp(x['acc'], fss.stars_of(x['leaderboard_id']))) for x in got)
    # 残す物・作り直す物
    assert {t: sst.q('SELECT * FROM %s' % t) for t in kept} == kept
    assert sst.q1('SELECT * FROM rec_lists')['settings'] is None          # 次に出す時に作り直す
    todo = sst.meta_json('realm_todo')
    assert todo['sets'] == {pid: [4, 6]} and todo['auto'] == [] and todo['stars'] and all(a < b for a, b in zip([v for _, v in todo['stars']], [v for _, v in todo['stars']][1:]))
    # BeatLeader の DB には枠の印を書かない
    assert st.meta('realm') is None and st.meta('realm_todo') is None

    # 2 回目は何も切り替えない
    with sst.tx():
        sst.set_meta('realm_todo', None)
    fss.calls.clear()
    ss_at = sst.meta('realm_at')
    p = r.run_sync()
    assert p['warnings'] == [] and fss.lists() == [] and sst.meta('realm_at') == ss_at and sst.meta('realm_todo') is None
    assert [q['sort'] for q in fss.calls_to('/%s/scores' % mine)] == ['recent']


def test_old_and_new_are_never_mixed_before_refetching(old, monkeypatch):
    # 切り替えの直後（自分のスコア・比較対象を取り直す前）に止まっても、前の枠の値は残らない
    bl, fss, st, sst, s, r = old
    with monkeypatch.context() as m:
        m.setattr(ss_refresh.SSRefresh, '_update_maps', lambda self, run_at: (r.cancel(), self.c.get('/x')))
        p = r.run_sync()
    assert p['cancelled'] and sst.meta('realm') == '2' and sst.meta('last_run_at') is None
    for x in sst.q('SELECT s.*, l.stars AS now FROM scores s JOIN leaderboards l USING(leaderboard_id)'):
        assert x['stars'] == x['now'] == fss.stars_of(x['leaderboard_id']) and x['pp'] == pytest.approx(sspp.pp(x['acc'], x['now']))
    assert sst.q('SELECT 1 FROM players WHERE scores_fetched_at IS NOT NULL') == []
    d = views.home(sst, s)
    assert d['hasData'] and d['me']['pp'] == fss.players[14]['pp'] and d['prevAt'] is None
    fss.calls.clear()
    p = r.run_sync()                                    # 続きから: もう切り替えず、残りを取る
    assert p['warnings'] == [] and fss.lists() == [] and sst.meta('last_run_at') and sst.meta_json('realm_todo')
    assert {x['player_id'] for x in sst.q('SELECT player_id FROM players WHERE scores_fetched_at IS NOT NULL')} == SS_POOL | {fss.self_id}


@pytest.mark.parametrize('why', ['incomplete', 'failed', 'cancelled'])
def test_nothing_changes_until_the_whole_list_is_fetched(old, why, monkeypatch):
    # PPv3 の一覧がそろわない・取れない・途中でやめた: 何も変えずに終わり、次の取得でやり直す
    bl, fss, st, sst, s, r = old
    before = dump(sst)
    with monkeypatch.context() as m:
        if why == 'incomplete':
            fss.hidden.add('5007')
        elif why == 'failed':
            fss.status_for['/api/v2/leaderboards'] = 500
        else:
            m.setattr(ss, 'PAGE', 5)
            real = ss.ranked_page
            m.setattr(ss, 'ranked_page', lambda c, page: (r.cancel() if page == 3 else None, real(c, page))[1])
        p = r.run_sync()
    assert dump(sst) == before and ss_refresh.old_realm(sst)
    assert codes(p) == {'incomplete': ['ss-maps-incomplete'], 'failed': ['ss-maps'], 'cancelled': []}[why] and p['cancelled'] == (why == 'cancelled')
    assert fss.calls_to('/%s/scores' % fss.self_id) == []    # 前の枠のデータに PPv3 の値を足さない
    fss.hidden.clear()
    fss.status_for.clear()
    assert r.run_sync()['warnings'] == [] and sst.meta('realm') == '2'


def test_unknown_total_is_not_a_whole_list(old, monkeypatch):
    # 一覧の件数が分からない時も切り替えない（そろったと言い切れない）
    bl, fss, st, sst, s, r = old
    before = dump(sst)
    real = ss.ranked_page
    monkeypatch.setattr(ss, 'ranked_page', lambda c, page: (*real(c, page)[:2], None))
    assert codes(r.run_sync()) == ['ss-maps-incomplete'] and dump(sst) == before


def test_maps_ranked_only_in_the_old_realm(tmp_path, at, monkeypatch):
    # PPv3 ではランクでない譜面: ランクから外し、★も PP も消す（前の枠の★を残さない）。自己ベストの記録は残す
    fss = FakeSS()
    fss.old_only['5077'] = 6.5
    fss.my_scores['5077'] = {'acc': 0.95, 'time': 1690000500, 'mods': []}
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    old_frame(r, sst, monkeypatch)
    assert sst.q1("SELECT stars FROM leaderboards WHERE leaderboard_id='5077'")['stars'] == 6.5
    at(T0 + DAY)
    assert r.run_sync()['warnings'] == []
    lb = sst.q1("SELECT * FROM leaderboards WHERE leaderboard_id='5077'")
    assert lb['status'] is None and lb['stars'] is None and lb['song_name']
    h = sst.q1("SELECT * FROM score_history WHERE leaderboard_id='5077'")
    assert h['acc'] == pytest.approx(0.95) and h['pp'] is None
    assert sst.q1("SELECT pp, stars FROM scores WHERE leaderboard_id='5077' AND player_id=?", (fss.self_id,)) == {'pp': None, 'stars': None}


def test_changing_the_player_and_the_realm_at_once(old):
    bl, fss, st, sst, s, r = old
    s.update({'ss_player_id': '7016'})
    assert r.run_sync()['warnings'] == []
    assert sst.meta('realm') == '2' and sst.meta('last_run_player') == '7016'
    assert [q['sort'] for q in fss.calls_to('/7016/scores')] == ['top']


# ---- ホーム: 前の枠の値と引き算しない ----

def test_home_after_the_switch(old, at):
    bl, fss, st, sst, s, r = old
    pid = s.add_preset('SS', copy_from='p1')
    s.update({'source': 'ss'}, preset=pid)
    t_export = T0 + DAY
    with sst.tx():                                      # 切り替えの前に出したリスト
        sst.conn.execute('INSERT INTO recommendation_runs(run_id, created_at, preset) VALUES(1, ?, ?)', (t_export, pid))
        for lid, gain in (('5003', 12.5), ('5004', 8.0)):
            sst.conn.execute('INSERT INTO recommendation_items(run_id, leaderboard_id, est_acc, gain, reason, exported) VALUES(1, ?, 0.95, ?, ?, 1)',
                             (lid, gain, json.dumps({'clear': 1, 'atExport': {'bestAcc': 0.93, 'bestTime': 1690000300}})))
        sst.conn.execute('INSERT INTO exports(run_id, exported_at) VALUES(1, ?)', (t_export,))
    fss.my_scores['5003'] = {'acc': 0.97, 'time': T0 + 2 * DAY, 'mods': []}
    r.run_sync()
    d = views.home(sst, s)
    me = d['me']
    assert d['prevAt'] is None and d['improved'] == [] and d['passed'] == d['passedBy'] == [] and d['rankWhy'] is None
    assert d['sinceExport'] == {'exportAt': t_export, 'at': None}        # 出力の時の順位・PP は前の枠の物なので、差を出さない
    assert me['exportPp'] is me['exportRank'] is me['exportCountryRank'] is me['prevCountryRank'] is None
    assert me['lastWeekPp'] is None and all(x['rankMove'] is None and x['ppMove'] is None for x in d['neighbors'])
    assert all(h['pp'] in (5900, 5910, me['pp']) for h in d['history'])
    run = d['review']['runs'][0]
    assert run['expected'] is None and [x['expGain'] for x in run['items']] == [None, None]   # 前の枠の PP の見込み
    x = next(x for x in run['items'] if x['id'] == '5003')
    new = sspp.pp(0.97, fss.stars_of('5003'))
    assert x['status'] == 'improved' and x['est'] == 0.95 and x['pp'] == pytest.approx(new) and 0 < x['contrib'] < new
    base = review.pp_at(sst.conn, fss.self_id, t_export)
    assert base['5003'] == pytest.approx(sspp.pp(0.93, fss.stars_of('5003')))                 # 前の自己ベストも今の式
    # 次の取得からは、切り替えた後の回どうしで比べる
    at(T0 + 5 * DAY)
    fss.my_scores['5004'] = {'acc': 0.98, 'time': T0 + 4 * DAY + 50, 'mods': []}
    r.run_sync()
    d = views.home(sst, s)
    assert d['prevAt'] == T0 + 4 * DAY and [x['leaderboard_id'] for x in d['improved']] == ['5004'] and d['me']['prevCountryRank'] == 15
    with sst.tx():                                      # 切り替えの後に出したリストの見込みは出す
        sst.conn.execute('INSERT INTO recommendation_runs(run_id, created_at, preset) VALUES(2, ?, ?)', (T0 + 5 * DAY, pid))
        sst.conn.execute("INSERT INTO recommendation_items(run_id, leaderboard_id, est_acc, gain, reason, exported) VALUES(2, '5005', 0.95, 3.5, '{}', 1)")
        sst.conn.execute('INSERT INTO exports(run_id, exported_at) VALUES(2, ?)', (T0 + 5 * DAY,))
    assert views.home(sst, s)['review']['runs'][0]['expected'] == 3.5


# ---- 譜面の曲線 ----

def steep(k):
    """標準と違う曲線（どの譜面の物か分かるように k で変える）"""
    return sorted([(a / 200, (a / 200) ** (3 + k / 10)) for a in range(201)])


def test_curves_of_my_best_maps(tmp_path, at, monkeypatch):
    # 自分の自己ベストが 96% 以上の譜面の曲線を PP の高い順に、1回の取得の上限まで。残りは次の取得で。取った曲線は推定・振り返りの PP に効く
    monkeypatch.setattr(ss_refresh, 'CURVE_MAX', 3)
    fss = FakeSS()
    high = ['5019', '5018', '5017', '5016', '5015']
    for i, lb in enumerate(high):
        fss.my_scores[lb] = {'acc': 0.97, 'time': 1690000000 + i, 'mods': []}
        fss.curves[lb] = steep(i)
    fss.no_curve.add('5018')
    fss.my_scores['5014'] = {'acc': 0.959, 'time': 1690000000, 'mods': []}
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    p = r.run_sync()
    asked = lambda: [q['leaderboardId'] for q in fss.calls_to('/pp-curve')]
    by_pp = sorted(high, key=lambda lb: -fss._score(lb, fss.my_scores[lb])['score']['pp'])
    assert p['warnings'] == [] and set(asked()) == set(by_pp[:3])
    fss.calls.clear()
    r.run_sync()
    assert set(asked()) == set(by_pp[3:])
    fss.calls.clear()
    r.run_sync()
    assert asked() == []                                # 曲線の無い譜面（404）も、もう聞かない
    for i, lb in enumerate(high):
        row = sst.q1('SELECT * FROM leaderboards WHERE leaderboard_id=?', (lb,))
        want = row['stars'] * sspp.PP_PER_STAR * 0.97 ** (3 + i / 10)
        if lb == '5018':
            assert row['pp_curve'] == '[]' and review.acc_pp(sst.conn, lb, 0.97) == sspp.pp(0.97, row['stars'])
        else:
            assert review.acc_pp(sst.conn, lb, 0.97) == pytest.approx(want, rel=1e-3) and abs(want - sspp.pp(0.97, row['stars'])) > 5
    assert sst.q1("SELECT pp_curve FROM leaderboards WHERE leaderboard_id='5014'")['pp_curve'] is None


def test_curve_failure_is_only_a_warning(tmp_path, at):
    fss = FakeSS()
    for lb in ('5017', '5018', '5019'):
        fss.my_scores[lb] = {'acc': 0.97, 'time': 1690000000, 'mods': []}
    fss.status_for['/api/v2/realms/2/pp-curve'] = 500
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    p = r.run_sync()
    assert p['error'] is None and codes(p) == ['ss-curves'] and sst.meta('last_run_at') == str(T0)   # 警告は1つだけ・取得は済んだ
    fss.status_for.clear()
    assert r.run_sync()['warnings'] == [] and n(sst, 'SELECT COUNT(*) AS n FROM leaderboards WHERE pp_curve IS NOT NULL') == 3


@pytest.mark.parametrize('answer', [{}, {'curve': []}, {'curve': [[0, 0], [0.9, 1]]}, {'curve': [[0, 0], [1, 'x']]}, {'curve': [[0, 0], [1, float('nan')]]}])
def test_unexpected_curves_are_refused(answer):
    class C:
        def get(self, path, **kw):
            return answer
    with pytest.raises(ss.NetError) as e:
        ss.pp_curve(C(), '1')
    assert e.value.code == 'bad-json'


# ---- 式のずれの見張り ----

def notices(p):
    return [x['code'] for x in p['notices']]


def test_formula_check_ignores_where_curves_differ(tmp_path, at):
    # 高い精度のスコアは譜面ごとに曲線が違う: 曲線を取っていない譜面のずれでは知らせない。95% 以下のずれは知らせる
    fss = FakeSS()
    for i, lb in enumerate(list(fss.my_scores)):
        fss.my_scores[lb] = {'acc': 0.98, 'time': 1690000000 + i, 'mods': []}
        fss.curves[lb] = steep(i)
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    assert notices(r.run_sync()) == []
    for i, lb in enumerate(list(fss.my_scores)):
        fss.my_scores[lb] = {'acc': 0.9, 'time': T0 + i, 'mods': []}
    with sst.tx():
        sst.conn.execute('UPDATE leaderboards SET pp_curve=NULL')
        sst.set_meta('self_scores_synced_at', None)
    at(T0 + 3600)
    assert notices(r.run_sync()) == ['ss-pp-formula']


def test_stale_curve_is_fetched_again(tmp_path, at):
    # 譜面の曲線があるのに PP が合わない（★は同じまま曲線だけ変わった）: 曲線を消して、その回に取り直す
    fss = FakeSS()
    fss.my_scores['5019'] = {'acc': 0.97, 'time': 1690000000, 'mods': []}
    fss.curves['5019'] = steep(1)
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    r.run_sync()
    fss.curves['5019'] = steep(9)
    fss.my_scores['5019'] = {'acc': 0.975, 'time': T0 + 10, 'mods': []}
    at(T0 + 3600)
    fss.calls.clear()
    p = r.run_sync()
    assert p['warnings'] == p['notices'] == [] and len(fss.calls_to('/pp-curve')) == 1
    lb = sst.q1("SELECT * FROM leaderboards WHERE leaderboard_id='5019'")
    assert sspp.pp_from_row(0.975, lb) == pytest.approx(fss._score('5019', fss.my_scores['5019'])['score']['pp'], abs=0.5)


# ---- ★の対応 ----

def test_star_table_and_new_star():
    pairs = [(a / 100, a / 100 * 1.2 - 0.5) for a in range(200, 1201)]
    t = ss_refresh.star_table(pairs)
    assert t[0][0] == 2.0 and t[-1][0] == 12.0
    assert ss_refresh.new_star(t, 6) == pytest.approx(6.7, abs=0.02) and ss_refresh.new_star(t, 6.2) == pytest.approx(6.94, abs=0.02)
    assert ss_refresh.new_star(t, 0) == 0 and ss_refresh.new_star([], 5) == 5       # 0（自動・無し）はそのまま・材料が無ければそのまま
    assert ss_refresh.new_star(t, 1) == pytest.approx(t[0][1] / 2) and ss_refresh.new_star(t, 13) == pytest.approx(t[-1][1] + 1)
    xs = [ss_refresh.new_star(t, a / 10) for a in range(1, 150)]
    assert all(a < b for a, b in zip(xs, xs[1:]))
    assert ss_refresh.star_table(pairs[:3]) == []                                      # 近い譜面が少なすぎる節は作らない
    wavy = [(s + k / 100, v) for s, v in ((3, 4.0), (3.5, 3.5), (4, 5.0)) for k in range(6)]
    assert [v for _, v in ss_refresh.star_table(wavy)] == [4.0, 4.0, 5.0]             # 逆転させない


# ---- DB の移行 ----

def test_migration_adds_the_curve_column(tmp_path, monkeypatch):
    # 前の版（移行 10 まで）の DB を開く: 中身はそのままで、曲線の列が空で増える
    path = str(tmp_path / 'old.sqlite')
    monkeypatch.setattr('core.store.db.MIGRATIONS', MIGRATIONS[:10])
    st = Store(path, source='ss')
    with st.tx():
        st.upsert('leaderboards', {'leaderboard_id': '1', 'stars': 5.5, 'status': 3}, ['leaderboard_id'])
    assert st.meta('schema_version') == '10' and 'pp_curve' not in st.q1('SELECT * FROM leaderboards')
    st.close()
    monkeypatch.undo()
    st = Store(path, source='ss')
    assert st.meta('schema_version') == str(len(MIGRATIONS)) and len(MIGRATIONS) >= 11
    row = st.q1('SELECT * FROM leaderboards')
    assert row['stars'] == 5.5 and row['pp_curve'] is None
    st.close()
