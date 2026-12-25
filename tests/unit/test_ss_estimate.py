# ScoreSaber のデータでの推定（core/estimate/sspp.py・model・recommend・assemble の ScoreSaber の分岐・review の PP・engine の鍵）。
# データは作り物の ScoreSaber（fakess.py）から取得して作る。ネットに出ない
import time

import pytest

from core import review, sources
from core.estimate import assemble as A, engine as E, sspp
from core.estimate.engine import Engine
from core.fetch import http as bhttp, scoresaber as ss
from core.fetch.http import BLClient, Cancelled
from core.fetch.refresh import Refresher
from core.fetch.scoresaber import SSClient
from core.settings import Settings
from core.store.db import Store
from fakebl import FakeBL
from fakess import FakeSS


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(bhttp, 'GLOBAL_INTERVAL', 0)
    monkeypatch.setattr(bhttp, 'PLAYERS_INTERVAL', 0)
    monkeypatch.setattr(ss, 'INTERVAL', 0)

    def _sleep(self, s):
        if self.cancel_event.is_set():
            raise Cancelled()
    monkeypatch.setattr(BLClient, '_sleep', _sleep)


def build(tmp_path, fss=None, **settings):
    bl, fss = FakeBL(), fss or FakeSS()
    st = Store(str(tmp_path / 'bl.sqlite'))
    sst = Store(str(tmp_path / 'ss.sqlite'), source='ss')
    s = Settings(str(tmp_path / 'config'))
    s.update({'player_id': bl.self_id, 'ss_player_id': fss.self_id, 'pool_above': 10, 'pool_below': 10, 'min_scores': 10,
              'min_overlap': 5, 'max_map_age_years': 0, 'challenge_max': 50, **settings})
    Refresher(st, s, lambda: BLClient('t', opener=bl), ss_store=sst, ss_client_factory=lambda: SSClient('t', opener=fss)).run_sync()
    return st, sst, s, fss


# ---- 式 ----

def test_standard_curve_and_pp():
    # 95% は★に依らず 1 で、そこまではどの★でも同じ。その上は★で違う（★が高いほど低い）。0% は 0・範囲の外は端の値
    for stars in (0.2, 3.0, 6.5, 12.8, 14.5, 20):
        assert sspp.curve_value(0.95, stars) == pytest.approx(1.0, abs=1e-3)
        assert sspp.curve_value(0, stars) == 0 and sspp.curve_value(1.2, stars) == sspp.curve_value(1.0, stars)
        xs = [sspp.curve_value(a / 1000, stars) for a in range(1, 1001)]
        assert all(a < b for a, b in zip(xs, xs[1:]))                       # 精度が上がれば必ず増える
    for acc in (0.5, 0.8, 0.9, 0.94):
        assert sspp.curve_value(acc, 3.0) == sspp.curve_value(acc, 11.0)
    assert sspp.curve_value(0.99, 3.0) > sspp.curve_value(0.99, 7.0) and sspp.curve_value(0.9, 14.5) > sspp.curve_value(0.9, 12.0)
    # 精度でも★でも、節の間は直線
    i, j = sspp.ACCS.index(0.91), sspp.STARS.index(6)
    a, b = sspp.TABLE[j][i], sspp.TABLE[j][i + 1]
    assert sspp.curve_value(0.915, 6) == pytest.approx((a + b) / 2)
    k = sspp.ACCS.index(0.99)
    assert sspp.curve_value(0.99, 6.25) == pytest.approx((sspp.TABLE[j][k] + sspp.TABLE[j + 1][k]) / 2)
    assert sspp.pp(0.95, 5.0) == pytest.approx(5 * sspp.PP_PER_STAR, rel=1e-3)
    f = sspp.pp_func(6.5)
    for a in (0.5, 0.7, 0.88853, 0.97, 0.999):
        assert f(a) == pytest.approx(sspp.pp(a, 6.5))
    assert f(0) == 0 and sspp.pp(0.9, 0) == 0 and sspp.pp_func(None)(0.9) == 0


def test_curve_of_the_map():
    # 譜面の曲線があればそれを使う。決まった節に間引いても元の曲線とほとんど同じ・読めない物と「曲線が無い」の印は無い物として標準の曲線
    points = sorted([(a / 1000, (a / 1000) ** 3) for a in range(0, 1001)])
    lb = {'stars': 8.0, 'pp_curve': sspp.thin(points)}
    for acc in (0.6, 0.943, 0.9512, 0.97, 0.9871, 1.0):
        assert sspp.pp_from_row(acc, lb) == pytest.approx(8 * sspp.PP_PER_STAR * acc ** 3, rel=2e-3 if acc > 0.94 else 0.05)
        assert sspp.pp_func_of_row(lb)(acc) == sspp.pp_from_row(acc, lb)
    plain = {'stars': 8.0}
    for bad in (None, '', '[]', 'x', '[1,2]'):
        assert sspp.curve_of({**plain, 'pp_curve': bad}) is None
        assert sspp.pp_from_row(0.97, {**plain, 'pp_curve': bad}) == sspp.pp(0.97, 8.0) == sspp.pp_from_row(0.97, plain)
    # 式で API と同じ値にできる所: 譜面の曲線があるか、どの譜面でも曲線が同じ精度・★
    assert sspp.exact(0.99, lb) and sspp.exact(0.95, plain) and not sspp.exact(0.951, plain) and not sspp.exact(0.9, {'stars': 13.5})


# ---- 推定 ----

def test_estimate_on_scoresaber_data(tmp_path):
    st, sst, s, fss = build(tmp_path)
    v = s.view()
    model, est = Engine(sst, s).get(v)
    assert model is not None and model.me.player_id == fss.self_id
    assert model.clear is None and model.range.get('pass') is None   # 挑戦の記録・pass のレーティングが無い
    assert len(est) == 40   # ランクの譜面は全部候補（レーティングが無くても飛ばさない）
    for c in est:
        assert c['est_pp'] == pytest.approx(sspp.pp(c['est_acc'], c['stars']))
        assert not {'fc', 'pass', 'tech', 'cleared1', 'cleared3', 'stall'} & set(c['flags'])
        assert c['clear'] is None and c['tried'] is None
    played = [c for c in est if c['kind'] == 'played']
    assert len(played) == 20 and all(c['p_up'] is not None for c in played)
    # 1日だけクリアした昔の自己ベストの直し（R6）も、挑戦の記録が無いので付かない（自己ベストはどれも 60 日以上前。R4 はそのまま付く）
    assert all(model.built_at - c['best_time'] > 60 * 86400 and 'old' not in c['flags'] and 'r6' not in c['parts'] and 'r4' in c['parts']
               for c in played)
    assert any(c['gain'] > 0 for c in est)


def test_bl_engine_is_unchanged_by_source_key(tmp_path):
    st, sst, s, fss = build(tmp_path)
    _m, est = Engine(st, s).get(s.view())
    assert est and est[0]['leaderboard_id'].startswith('LB')   # BeatLeader の DB の推定のまま
    assert E.model_key({**s.values(), 'source': 'bl'}) != E.model_key({**s.values(), 'source': 'ss'})
    assert E.model_key({**s.values(), 'source': 'ss'})[0] == fss.self_id   # ScoreSaber は ss_player_id で鍵を作る
    assert E.model_key({**s.values(), 'ss_player_id': '1'}) == E.model_key(s.values())   # BeatLeader のセットは ss_player_id に左右されない


def test_cooldown_from_personal_best_days(tmp_path):
    fss = FakeSS()
    now = int(time.time())
    fss.my_scores['5001'] = {'acc': 0.95, 'time': now - 86400, 'mods': []}   # 昨日伸ばした
    st, sst, s, fss = build(tmp_path, fss=fss)
    v = s.view()
    model, est = Engine(sst, s).get(v)
    cool = A.cooldown_ids(sst, model, v.values(), now)
    assert cool.get('5001') == 'gap' and '5000' not in cool
    res = A.assemble(est, model, v, sst, now=now)
    assert all(c['leaderboard_id'] != '5001' for c in res['items'])


def test_cooldown_counts_both_sources(tmp_path):
    """遊んだ日は BeatLeader（挑戦の記録）と ScoreSaber（自己ベストを出した日）を合わせて数える（どちらのセットでも）。譜面ごと
    （同じ曲の別の譜面・別のモードは休まない）。作り物の LB%03d と 5000+i は同じ譜面・0〜19 にはどちらにも昔の自己ベスト"""
    fss = FakeSS()
    now = int(time.time())
    ago = lambda n: now - n * 86400
    fss.my_scores['5002'] = {'acc': 0.95, 'time': ago(1), 'mods': []}   # ScoreSaber で昨日伸ばした
    fss.my_scores['5007'] = {'acc': 0.95, 'time': ago(1), 'mods': ['NF']}   # NF は数えない
    st, sst, s, fss = build(tmp_path, fss=fss)
    v = s.view()
    h = sst.q1("SELECT hash FROM leaderboards WHERE leaderboard_id='5001'")['hash']
    tries = {'LB001': [(1, 2)],                        # BeatLeader で昨日遊んだ（伸びなかった日）
             'LB030': [(6, 2), (4, 3), (2, 4)],        # どちらにも自己ベストの無い曲: クリアできない日が3日
             'LB031': [(6, 2), (4, 3), (2, 1)],        # BeatLeader だけでクリア済み（ScoreSaber にスコアが無い）→ 再プレイ
             'LB003': [(9, 1), (5, 2)]}                # ScoreSaber の3日前と合わせて3日
    with st.tx():
        st.conn.execute('DELETE FROM attempts')
        for lid, xs in tries.items():
            for n, end in xs:
                st.conn.execute('INSERT INTO attempts(leaderboard_id, timeset, acc, end_type, modifiers) VALUES(?,?,?,?,?)',
                                (lid, ago(n), 0.9, end, ''))
        st.conn.execute("INSERT INTO scores(player_id, leaderboard_id, acc, pp, modifiers, timeset) VALUES(?, 'LB031', 0.9, 1, '', ?)",
                        (s.get('player_id'), ago(2)))
    with sst.tx():
        sst.conn.execute("UPDATE scores SET timeset=? WHERE player_id=? AND leaderboard_id='5003'", (ago(3), fss.self_id))
        for lid, mode, diff in (('6001', 'Standard', 'Hard'), ('6002', 'OneSaber', 'ExpertPlus')):   # 5001 と同じ曲の別の譜面
            sst.upsert('leaderboards', {'leaderboard_id': lid, 'hash': h, 'mode': mode, 'difficulty': diff, 'status': 3}, ['leaderboard_id'])
    bl, ss_ = Engine(st, s).get(v)[0], Engine(sst, s).get(v)[0]
    # ScoreSaber のセット
    alone = {'5002': 'gap'}
    assert A.cooldown_ids(sst, ss_, v.values(), now) == {**alone}   # 5003 は3日前（3日あけたので出してよい）
    other = A.read_other_plays(sst, st, s.get('player_id'))
    assert A.cooldown_ids(sst, ss_, v.values(), now, other) == {
        '5001': 'gap', '5002': 'gap', '5003': 'rest', '5030': 'failRest', '5031': 'gap'}
    assert not {'6001', '6002'} & set(other) and other['5031']['pb'] and not other.get('5030', {}).get('pb')
    # BeatLeader のセット
    assert A.cooldown_ids(st, bl, v.values(), now) == {'LB001': 'gap', 'LB030': 'failRest', 'LB031': 'gap'}
    other = A.read_other_plays(st, sst, s.get('ss_player_id'))
    assert A.cooldown_ids(st, bl, v.values(), now, other) == {
        'LB001': 'gap', 'LB002': 'gap', 'LB003': 'rest', 'LB030': 'failRest', 'LB031': 'gap'}
    assert 'LB007' not in other   # NF の自己ベストは数えない
    # 組み立てにも効く。もう片方のプレイヤー・DB が無ければ見ない（ScoreSaber を使っていない人）
    est = Engine(sst, s).get(v)[1]
    assert A.assemble(est, ss_, v, sst, now=now, other_plays=A.read_other_plays(sst, st, s.get('player_id')))['filters']['cooldown'] >= 4
    assert A.read_other_plays(st, sst, '') is None and A.read_other_plays(st, None, '1') is None
    assert A.read_other_plays(st, sst, '999') == {}   # 選んだがまだ取得していない人


def test_never_keys_cross_sources(tmp_path):
    st, sst, s, fss = build(tmp_path)
    with st.tx():   # BeatLeader の LB000 と ScoreSaber の 5000 は同じ曲（作り物のハッシュ）
        st.conn.execute("INSERT INTO user_marks(leaderboard_id, mark, preset, updated_at) VALUES('LB000', 'never', '', 1)")
    keys = sources.never_keys([st, sst])
    lb = sst.q1('SELECT hash, mode, difficulty FROM leaderboards WHERE leaderboard_id=?', ('5000',))
    assert sources.song_key(lb['hash'], lb['mode'], lb['difficulty']) in keys
    assert A.marks(sst, 'p1', keys).get('5000') == 'never'
    assert A.marks(sst, 'p1').get('5000') is None
    assert sources.same_song_ids(sst, sources.song_key(lb['hash'], lb['mode'], lb['difficulty'])) == ['5000']


def test_review_pp_uses_scoresaber_formula(tmp_path):
    st, sst, s, fss = build(tmp_path)
    lb = sst.q1('SELECT stars FROM leaderboards WHERE leaderboard_id=?', ('5003',))
    assert review.acc_pp(sst.conn, '5003', 0.93) == pytest.approx(sspp.pp(0.93, lb['stars']))
    assert sources.source_of_conn(sst.conn) == 'ss' and sources.source_of_conn(st.conn) == 'bl'
    fix = review.fixer(sst.conn, fss.self_id)
    assert fix('5003', -1, 0.93, 1.0) == pytest.approx(sspp.pp(0.93, lb['stars']))   # 前の記録は今の式で求め直す


def test_auto_star_ranges_work_on_scoresaber(tmp_path):
    st, sst, s, fss = build(tmp_path)
    model, est = Engine(sst, s).get(s.view())
    r = A.auto_star_ranges(est, model, ['Standard'])
    assert r is not None and r['steady'][1] <= r['standard'][1] <= r['challenge'][1]
