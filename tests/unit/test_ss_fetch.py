# ScoreSaber の取得（core/fetch/scoresaber.py・core/fetch/ss_refresh.py）。作り物の BeatLeader（fakebl.py）と ScoreSaber（fakess.py）を使い、
# ネットに出ない。BeatLeader と並べて取る所（中止・片方の失敗など）は test_ss_parallel.py、新しいランク譜面が入った時は test_ss_new_maps.py
import pytest

from core.fetch import http as bhttp, refresh, scoresaber as ss, ss_refresh
from core.fetch.http import BLClient, Cancelled
from core.fetch.refresh import Refresher
from core.fetch.scoresaber import SSClient
from core.settings import Settings
from core.store.db import Store
from fakebl import FakeBL
from fakess import FakeSS

T0 = 1_760_000_000


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(bhttp, 'GLOBAL_INTERVAL', 0)
    monkeypatch.setattr(bhttp, 'PLAYERS_INTERVAL', 0)
    monkeypatch.setattr(ss, 'INTERVAL', 0)

    def _sleep(self, s):
        if self.cancel_event.is_set():
            raise Cancelled()
    monkeypatch.setattr(BLClient, '_sleep', _sleep)


@pytest.fixture
def at(monkeypatch):
    t = [T0]
    monkeypatch.setattr(refresh, 'now', lambda: t[0])
    monkeypatch.setattr(ss_refresh, 'now', lambda: t[0])

    def set_(v):
        t[0] = v
    return set_


def make(tmp_path, bl=None, fss=None, **settings):
    bl = bl or FakeBL()
    fss = fss or FakeSS()
    st = Store(str(tmp_path / 'bl.sqlite'))
    sst = Store(str(tmp_path / 'ss.sqlite'), source='ss')
    s = Settings(str(tmp_path / 'config'))
    s.update({'player_id': bl.self_id, 'ss_player_id': fss.self_id, 'pool_above': 5, 'pool_below': 5, 'target_country_rank': 3,
              **settings})
    r = Refresher(st, s, lambda: BLClient('test/0', opener=bl), ss_store=sst,
                  ss_client_factory=lambda: SSClient('test/0', opener=fss))
    return bl, fss, st, sst, s, r


def n(st, sql, args=()):
    return st.q1(sql, args)['n']


SS_POOL = {'7%03d' % k for k in range(10, 21) if k != 15}   # 自分（15位）の上5人・下5人


# ---- そろえる・通信の口 ----

def test_norm_score_uses_modified_accuracy_and_drops_modded_stars():
    x = {'score': {'id': 1, 'accuracy': 0.9, 'unmodifiedScore': 900000, 'modifiedScore': 855000, 'pp': 100.0, 'mods': ['NO'],
                   'createdAt': '2025-06-07T08:09:10.054Z', 'missedNotes': 2, 'badCuts': 1, 'fullCombo': False},
         'leaderboard': {'id': 42, 'map': {'hash': 'ABC', 'songName': 'S', 'bpm': 150, 'bsid': 'abc1'},
                         'difficulty': {'difficulty': 7, 'gameMode': 'SoloOneSaber', 'rawDifficulty': '_Expert_SoloOneSaber'},
                         'createdAt': '2025-01-02T03:04:05.000Z',
                         'realm': {'leaderboardStatus': 'RANKED', 'stars': 5.5, 'rankedAt': '2025-02-03T04:05:06.000Z'}}}
    row, lb = ss.norm_score(x)
    assert row['acc'] == pytest.approx(0.855)   # PP の精度（モディファイアを掛けた点数）
    assert row['modifiers'] == 'NO' and row['stars'] is None   # 曲線には使わない
    assert row['timeset'] == 1749283750 and row['fc_acc'] is None and row['play_count'] is None
    assert lb == {**lb, 'leaderboard_id': '42', 'hash': 'abc', 'mode': 'OneSaber', 'difficulty': 'Expert', 'status': 3, 'stars': 5.5,
                  'bs_key': 'abc1'}
    plain = {**x, 'score': {**x['score'], 'mods': ['PM'], 'modifiedScore': 900000}}
    row, _ = ss.norm_score(plain)
    assert row['acc'] == pytest.approx(0.9) and row['stars'] == 5.5   # 点数の変わらないモディファイアは曲線に使う


def test_norm_player_marks_ranked_score_change():
    p = ss.norm_player({'id': '76', 'name': 'N', 'country': 'JP', 'avatar': 'a',
                        'stats': {'rank': 10, 'countryRank': 2, 'totalPP': 5000.5, 'totalRankedScore': '123456789',
                                  'totalPlayedRankedLeaderboards': 345}})
    assert p['country'] == 'jp' and p['last_ranked_score_time'] == 123456789 and p['ranked_play_count'] == 345
    assert p['acc_pp'] is None and p['pp'] == 5000.5


def test_names_of_modes_and_difficulties():
    assert ss.mode_name('SoloStandard') == 'Standard' and ss.mode_name('Solo90Degree') == '90Degree'
    assert ss.diff_name({'difficulty': 9}) == 'ExpertPlus' and ss.diff_name({'rawDifficulty': '_Hard_SoloStandard'}) == 'Hard'
    assert ss.iso(1749283750) == '2025-06-07T08:09:10.000Z'


def test_client_waits_when_a_window_runs_low():
    c = SSClient('t', opener=lambda req, timeout: None)
    c._watch_remaining('/api/v2/players', {'X-Ratelimit-Remaining-Short': '20', 'X-Ratelimit-Reset-Short': '1',
                                           'X-Ratelimit-Remaining-Long': '2', 'X-Ratelimit-Reset-Long': '40'})
    assert c._limiter.reserve('all', 0) > 39   # 一番遅い区切り（60秒の枠）まで待つ
    assert SSClient('t')._wait_429({'Retry-After': '3'}) == 3
    assert SSClient('t')._wait_429({'X-Ratelimit-Remaining-Medium': '0', 'X-Ratelimit-Reset-Medium': '7'}) == 7.5
    assert SSClient('t')._wait_429({}) == 10.0
    assert not SSClient('t')._players_path('/players')   # BeatLeader の /players の枠は使わない


# ---- 取得 ----

def test_no_ss_player_does_not_touch_scoresaber(tmp_path):
    bl, fss, st, sst, s, r = make(tmp_path, ss_player_id='')
    p = r.run_sync()
    assert p['error'] is None and p['warnings'] == []
    assert fss.calls == [] and sst.meta('last_run_at') is None
    assert st.meta('last_run_at')


def test_first_fetch_saves_scoresaber_data(tmp_path, at):
    bl, fss, st, sst, s, r = make(tmp_path)
    p = r.run_sync()
    assert p['error'] is None and p['warnings'] == [] and p['notices'] == []
    assert int(sst.meta('last_run_at')) == T0 and sst.meta('last_run_player') == fss.self_id and sst.meta('source') == 'ss'
    me = sst.q1('SELECT * FROM players WHERE is_self=1')
    assert me['player_id'] == fss.self_id and me['country_rank'] == 15
    assert n(sst, 'SELECT COUNT(*) AS n FROM leaderboards WHERE status=3') == 40
    # 自分のスコアはランクの譜面だけ（ランクでない 9999 は落とす）。全部 score_history にも入る
    assert n(sst, 'SELECT COUNT(*) AS n FROM scores WHERE player_id=?', (fss.self_id,)) == 20
    assert n(sst, 'SELECT COUNT(*) AS n FROM scores WHERE leaderboard_id=?', ('9999',)) == 0
    assert n(sst, 'SELECT COUNT(*) AS n FROM score_history') == 20
    assert [q['sort'] for q in fss.calls_to('/%s/scores' % fss.self_id)] == ['top']
    # 比較対象は範囲の 10人（BeatLeader と同じ pick_pool）
    got = {x['player_id'] for x in sst.q('SELECT DISTINCT player_id FROM scores WHERE player_id<>?', (fss.self_id,))}
    assert got == SS_POOL
    assert n(sst, 'SELECT COUNT(*) AS n FROM self_history WHERE source=?', ('api',)) == 5   # 順位が -1 の日は入れない
    # BeatLeader の DB は BeatLeader の物だけ
    assert n(st, 'SELECT COUNT(*) AS n FROM leaderboards') == 40 and n(st, "SELECT COUNT(*) AS n FROM players WHERE player_id LIKE '7%'") == 0
    assert p['requests'] >= len(fss.calls) + len(bl.calls) - 1


def test_ranking_pages_include_the_ss_target(tmp_path, at):
    # 国内ランキングは自分の上下のページと、ScoreSaber の目標の国内順位（ss_target_country_rank）の人のページ（ホームの「目標まで」。段階 3）。
    # BeatLeader の目標（target_country_rank）は見ない
    bl, fss, st, sst, s, r = make(tmp_path, ss_target_country_rank=250, target_country_rank=900)
    r.run_sync()
    assert [q['page'] for q in fss.calls_to('/api/v2/players') if 'countries' in q] == ['1', '3']


def test_bl_results_are_the_same_with_scoresaber(tmp_path, at):
    _bl1, _f1, st1, _s1, _x1, r1 = make(tmp_path / 'a', ss_player_id='')
    r1.run_sync()
    _bl2, _f2, st2, _s2, _x2, r2 = make(tmp_path / 'b')
    r2.run_sync()
    for t in ('players', 'leaderboards', 'scores', 'attempts', 'score_history', 'self_history'):
        q = 'SELECT * FROM %s ORDER BY 1, 2' % t
        assert st1.q(q) == st2.q(q), t


def test_second_fetch_takes_only_new_scores(tmp_path, at):
    bl, fss, st, sst, s, r = make(tmp_path)
    r.run_sync()
    fss.calls.clear()
    at(T0 + 3600)
    fss.my_scores['5030'] = {'acc': 0.93, 'time': T0 + 1000, 'mods': []}   # 新しい自己ベスト
    fss.players[11]['ranked'] += 5                                           # 12位の人のランクのスコアが変わった
    p = r.run_sync()
    assert p['warnings'] == []
    mine = fss.calls_to('/%s/scores' % fss.self_id)
    assert [q['sort'] for q in mine] == ['recent'] and mine[0]['from'] == ss.iso(T0 - ss_refresh.TRY_MARGIN)
    assert n(sst, 'SELECT COUNT(*) AS n FROM scores WHERE player_id=?', (fss.self_id,)) == 21
    pool = [p_ for p_, q in fss.calls if p_.endswith('/scores') and fss.self_id not in p_]
    assert pool == ['/api/v2/players/7012/scores']   # 変わった人だけ、前回より後の分
    assert fss.calls_to('/7012/scores')[0]['sort'] == 'recent'
    assert fss.calls_to('/api/v2/leaderboards') == []   # ランク譜面は1日1回まで


def test_scoresaber_failure_keeps_beatleader(tmp_path, at):
    fss = FakeSS()
    fss.status_for['/api/v2/players/%s' % fss.self_id] = 500
    bl, fss, st, sst, s, r = make(tmp_path, fss=fss)
    p = r.run_sync()
    assert p['error'] is None and [w['code'] for w in p['warnings']] == ['ss']
    assert int(st.meta('last_run_at')) == T0 and sst.meta('last_run_at') is None


def test_scoresaber_player_not_found(tmp_path, at):
    bl, fss, st, sst, s, r = make(tmp_path, ss_player_id='123')
    p = r.run_sync()
    assert p['error'] is None and [w['code'] for w in p['warnings']] == ['ss-player-not-found']


def test_song_details_shared_and_features_added(tmp_path, at):
    bl, fss = FakeBL(), FakeSS()
    fss.song_details(bl, T0 - 100, 'e1')
    bl, fss, st, sst, s, r = make(tmp_path, bl=bl, fss=fss)
    r.run_sync()
    assert bl.file_requests == [None]   # 全曲データは BeatLeader の取得が読んだ物を使い回す（2回取らない）
    assert sst.meta('song_details_etag') == 'e1' and st.meta('song_details_etag') == 'e1'
    lb = sst.q1('SELECT * FROM leaderboards WHERE leaderboard_id=?', ('5003',))
    assert (lb['notes'], lb['njs'], lb['bombs'], lb['walls'], lb['duration'], lb['nps'], lb['upload_time']) == (600, 16.0, 3, 5, 120, 5.0, 1500000000)
    # 次の日: 全曲データが同じなら ScoreSaber のランク譜面は取らない
    fss.calls.clear()
    at(T0 + 86400)
    r.run_sync()
    assert fss.calls_to('/api/v2/leaderboards') == [] and sst.meta('song_details_etag') == 'e1'
    # ScoreSaber の★が変わった（自分のスコアのある譜面）: 一覧を取り直し、自分のスコアを全部取り直す
    fss.maps[2] = ('5002', 9.9, fss.maps[2][2])
    fss.song_details(bl, T0 + 2 * 86400, 'e2')
    fss.calls.clear()
    at(T0 + 2 * 86400)
    p = r.run_sync()
    assert p['warnings'] == []
    assert len(fss.calls_to('/api/v2/leaderboards')) == 1
    assert [q['sort'] for q in fss.calls_to('/%s/scores' % fss.self_id)] == ['top']
    row = sst.q1('SELECT stars, pp FROM scores WHERE player_id=? AND leaderboard_id=?', (fss.self_id, '5002'))
    assert row['stars'] == 9.9


def test_pool_stars_follow_the_maps(tmp_path, at):
    bl, fss, st, sst, s, r = make(tmp_path)
    fss.pool_scores['7010'] = {'5000': {'acc': 0.9, 'time': 1690000000, 'mods': ['NA']},
                               **{lb: {'acc': 0.9, 'time': 1690000001, 'mods': []} for lb, _, _ in fss.maps[1:40]}}
    r.run_sync()
    assert sst.q1('SELECT stars FROM scores WHERE player_id=? AND leaderboard_id=?', ('7010', '5000'))['stars'] is None
    assert sst.q1('SELECT acc FROM scores WHERE player_id=? AND leaderboard_id=?', ('7010', '5000'))['acc'] == pytest.approx(0.63)
    assert sst.q1('SELECT stars FROM scores WHERE player_id=? AND leaderboard_id=?', ('7010', '5001'))['stars'] == 3.1


def test_changing_player_fetches_all_again(tmp_path, at):
    bl, fss, st, sst, s, r = make(tmp_path)
    r.run_sync()
    s.update({'ss_player_id': '7016'})
    fss.calls.clear()
    at(T0 + 3600)
    r.run_sync()
    assert [q['sort'] for q in fss.calls_to('/7016/scores')] == ['top']
    assert sst.q1('SELECT player_id FROM players WHERE player_id=? AND is_self=1', ('7016',))
