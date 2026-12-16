# BeatLeader と ScoreSaber を並べて取る所（core/fetch/refresh.py の _start_ss・_finish_ss・_do_ss・_shared_details）: 同時に進む・両方終わるまで
# 取得中・中止・片方の失敗・全曲データを1回だけ取って両方で使う・進み具合の形。順番は Event で決める（時間の待ちに頼らない）。ネットに出ない
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

from core.fetch import refresh, ss_refresh
from core.fetch.http import BLClient, Cancelled
from core.fetch.refresh import Refresher
from core.fetch.scoresaber import SSClient
from core.settings import Settings
from core.store.db import Store
from fakebl import FakeBL
from fakess import FakeSS
from test_ss_fetch import T0, SS_POOL, at, n, no_wait   # noqa: F401（at・no_wait は fixture）

WAIT = 20   # Event を待つ上限（届かなければ False で確かめが落ちる）


def make(tmp_path, bl_hook=None, ss_hook=None, bl=None, fss=None, **settings):
    """hook(path, query) は作り物のサーバーが答える前に呼ばれる（待たせる・記録する。例外を返すと、それを投げる）"""
    bl, fss = bl or FakeBL(), fss or FakeSS()
    st, sst = Store(str(tmp_path / 'bl.sqlite')), Store(str(tmp_path / 'ss.sqlite'), source='ss')
    s = Settings(str(tmp_path / 'config'))
    s.update({'player_id': bl.self_id, 'ss_player_id': fss.self_id, 'pool_above': 5, 'pool_below': 5, 'target_country_rank': 3, **settings})

    def opener(fake, hook):
        def call(req, timeout):
            u = urlsplit(req.full_url)
            a = hook(u.path, {k: v[0] for k, v in parse_qs(u.query).items()}) if hook else None
            if isinstance(a, BaseException):
                raise a
            return fake(req, timeout)
        return call
    r = Refresher(st, s, lambda: BLClient('test/0', opener=opener(bl, bl_hook)), ss_store=sst,
                  ss_client_factory=lambda: SSClient('test/0', opener=opener(fss, ss_hook)))
    return bl, fss, st, sst, s, r


def bl_done_event(r):
    """BeatLeader の分が終わった（ScoreSaber の終わりを待ち始める）時に立つ Event"""
    ev, real = threading.Event(), r._finish_ss
    r._finish_ss = lambda: (ev.set(), real())
    return ev


def codes(p):
    return [w['code'] for w in p['warnings']]


# ---- 並べて進む・終わり方 ----

def test_scoresaber_runs_while_beatleader_is_waiting(tmp_path, at):
    # BeatLeader の国内ランキングが返らない間に、ScoreSaber は比較対象まで進む
    reached, waited = threading.Event(), []

    def bl_hook(p, q):
        if p == '/players':
            waited.append(reached.wait(WAIT))

    def ss_hook(p, q):
        if p == '/api/v2/players/7010/scores':   # 比較対象
            reached.set()
    bl, fss, st, sst, s, r = make(tmp_path, bl_hook, ss_hook)
    p = r.run_sync()
    assert waited == [True] and p['error'] is None and p['warnings'] == [] and not p['cancelled']
    assert int(st.meta('last_run_at')) == T0 and int(sst.meta('last_run_at')) == T0   # run_sync も両方を待つ
    assert {x['player_id'] for x in sst.q('SELECT DISTINCT player_id FROM scores')} == SS_POOL | {fss.self_id}


def test_beatleader_requests_do_not_change(tmp_path, at):
    # 並べても、BeatLeader への要求の中身と順は変わらない（比較対象は前から2本同時なので、その中の順は見ない）
    def run(name, **kw):
        (tmp_path / name).mkdir()
        bl, _f, _st, _sst, _s, r = make(tmp_path / name, **kw)
        r.run_sync()
        pool = [c for c in bl.calls if c[0].endswith('/accgraph') and bl.self_id not in c[0]]
        return [c for c in bl.calls if c not in pool], sorted(c[0] for c in pool)
    assert run('both') == run('only', ss_player_id='')


def test_running_until_both_end(tmp_path, at):
    # BeatLeader が先に終わっても、ScoreSaber が終わるまで取得中（ScoreSaber の分だけが動いていると分かる）。on_finish は両方の後に1回
    release, finished, seen = threading.Event(), threading.Event(), []

    def ss_hook(p, q):
        if p == '/api/v2/players/7015':
            release.wait(WAIT)
    bl, fss, st, sst, s, r = make(tmp_path, ss_hook=ss_hook)
    r.on_finish = lambda: (seen.append((r.progress(), sst.meta('last_run_at'))), finished.set())
    bl_done = bl_done_event(r)
    assert r.start()['running'] and bl_done.wait(WAIT)
    p = r.progress()
    assert p['running'] and not p['blRunning'] and p['finishedAt'] is None and not seen
    assert p['phase'] == 'pool' and p['ss'] == {'phase': 'ssSelf', 'done': 0, 'total': 0, 'skipped': 0}
    assert int(st.meta('last_run_at')) == T0 and sst.meta('last_run_at') is None
    assert r.start()['startedAt'] == p['startedAt']   # 取得中なので、もう一度は始めない
    release.set()
    assert finished.wait(WAIT) and len(seen) == 1
    p, ss_at = seen[0]
    assert not p['running'] and p['ss'] is None and p['finishedAt'] and int(ss_at) == T0


def test_progress_has_both_parts(tmp_path, at):
    # 段階・件数は BeatLeader と ScoreSaber で別（片方がもう片方の値を上書きしない）。ScoreSaber を使わない人の ss はいつも None
    entered, release, snap = threading.Event(), threading.Event(), {}

    def bl_hook(p, q):
        if p == '/players':
            entered.wait(WAIT)
            snap['both'] = r.progress()
            release.set()

    def ss_hook(p, q):
        if p == '/api/v2/players' and 'countries' in q:
            entered.set()
            release.wait(WAIT)
    bl, fss, st, sst, s, r = make(tmp_path, bl_hook, ss_hook)
    p = r.run_sync()
    b = snap['both']
    assert b['running'] and b['blRunning'] and (b['phase'], b['done'], b['total']) == ('ranking', 0, 1)
    assert (b['ss']['phase'], b['ss']['done'], b['ss']['total']) == ('ssRanking', 0, 2)   # 目標の順位の人のページも
    assert p['phase'] == 'pool' and p['done'] == p['total'] == 10 and p['skipped'] == 0 and p['ss'] is None
    b['ss']['phase'] = 'x'                     # 返した物を書き換えても中身は変わらない
    s.update({'ss_player_id': ''})
    snaps = []
    r.client_factory = lambda: BLClient('t', opener=lambda req, timeout: (snaps.append(r.progress()), bl(req, timeout))[1])
    r.run_sync()
    assert snaps and all(x['ss'] is None and x['blRunning'] for x in snaps)


def test_skipped_is_counted_separately(tmp_path, at):
    # 2回目: どちらの比較対象も変わっていない。BeatLeader の「取らなかった人数」を ScoreSaber の分が書き換えない
    states = []
    bl, fss, st, sst, s, r = make(tmp_path, fss=FakeSS(self_rank=3))   # ScoreSaber は上に2人しかいない
    r.run_sync()
    real = r._ss_progress
    r._ss_progress = lambda **kw: (real(**kw), states.append(dict(r._ss_state)))
    at(T0 + 3600)
    p = r.run_sync()
    assert p['skipped'] == 10 and [x['skipped'] for x in states if x['phase'] == 'ssPool'] == [7]


# ---- 中止・失敗 ----

def test_cancel_stops_both(tmp_path, at):
    # どちらも途中の時に「やめる」: 両方止まる（警告・エラーにしない）
    cancelled, at_scores = threading.Event(), threading.Event()

    def bl_hook(p, q):
        if p.endswith('/scores'):
            at_scores.set()
            cancelled.wait(WAIT)

    def ss_hook(p, q):
        if p.endswith('/scores'):
            at_scores.wait(WAIT)
            r.cancel()
            cancelled.set()
    bl, fss, st, sst, s, r = make(tmp_path, bl_hook, ss_hook)
    p = r.run_sync()
    assert p['cancelled'] and p['error'] is None and p['warnings'] == [] and not p['running'] and p['ss'] is None
    assert st.meta('last_run_at') is None and sst.meta('last_run_at') is None
    assert [c for c, _ in bl.calls if c.endswith('/accgraph')] == []   # 続きの段階へ進まない


def test_cancel_after_beatleader_finished(tmp_path, at):
    # BeatLeader が終わって ScoreSaber だけの間に「やめる」: BeatLeader の結果は残る
    def ss_hook(p, q):
        if p.endswith('/scores'):
            assert bl_done.wait(WAIT)
            r.cancel()
    bl, fss, st, sst, s, r = make(tmp_path, ss_hook=ss_hook)
    bl_done = bl_done_event(r)
    p = r.run_sync()
    assert p['cancelled'] and p['error'] is None and not p['running']
    assert int(st.meta('last_run_at')) == T0 and sst.meta('last_run_at') is None


@pytest.mark.parametrize('where', ['store', 'run'])
def test_unexpected_error_in_scoresaber_ends_the_refresh(tmp_path, at, monkeypatch, where):
    # ScoreSaber のスレッドの想定外の例外: 警告 ss にして、取得は終わる（いつまでも取得中にならない）。BeatLeader の結果は残る
    bl, fss, st, sst, s, r = make(tmp_path)

    def boom(*a):
        raise RuntimeError('boom')
    if where == 'store':
        r.ss_store = boom
    else:
        monkeypatch.setattr(ss_refresh.SSRefresh, 'run', boom)
    p = r.run_sync()
    assert not p['running'] and p['error'] is None and codes(p) == ['ss'] and 'internal RuntimeError: boom' in p['warnings'][0]['detail']
    assert int(st.meta('last_run_at')) == T0


def test_beatleader_failure_keeps_scoresaber(tmp_path, at):
    # BeatLeader が途中で失敗しても、ScoreSaber は最後まで取って残す。エラーは BeatLeader の物
    bl = FakeBL()
    bl.status_for['/player/%s/scores' % bl.self_id] = 502

    def ss_hook(p, q):
        if p == '/api/v2/players/7015':
            bl_done.wait(WAIT)                 # BeatLeader が失敗した後に ScoreSaber が始まる
    bl, fss, st, sst, s, r = make(tmp_path, ss_hook=ss_hook, bl=bl)
    bl_done = bl_done_event(r)
    p = r.run_sync()
    assert p['error'] == 'http-502' and p['phase'] == 'selfScores' and p['warnings'] == [] and not p['running']
    assert st.meta('last_run_at') is None and int(sst.meta('last_run_at')) == T0
    assert n(sst, 'SELECT COUNT(*) AS n FROM scores WHERE player_id=?', (fss.self_id,)) == 20


@pytest.mark.parametrize('why', ['no-player', 'player-not-found', 'offline'])
def test_no_beatleader_profile_no_scoresaber(tmp_path, at, why):
    # BeatLeader の自分のプロフィールが取れない時は、ScoreSaber も取らない（今までどおり）
    bl = FakeBL()
    pid = {'no-player': '', 'player-not-found': '123', 'offline': bl.self_id}[why]
    if why == 'offline':
        bl.fail['/player/' + pid] = 99
    bl, fss, st, sst, s, r = make(tmp_path, bl=bl, player_id=pid)
    p = r.run_sync()
    assert p['error'] == why and fss.calls == [] and p['ss'] is None and not p['running']


# ---- 全曲データは1回だけ取って両方で使う ----

def test_scoresaber_waits_for_shared_song_details(tmp_path, at):
    # ScoreSaber が先にランク譜面の所まで来ても、BeatLeader が取っている全曲データを待って使う（自分では取らない）
    bl, fss = FakeBL(), FakeSS()
    fss.song_details(bl, T0 - 100, 'e1')
    waiting, got = threading.Event(), []

    def bl_hook(p, q):
        if p.startswith('/gh/'):
            got.append(waiting.wait(WAIT))     # ScoreSaber が待ち始めるまで、全曲データを返さない
    bl, fss, st, sst, s, r = make(tmp_path, bl_hook, bl=bl, fss=fss)
    real = r._shared_details
    r._shared_details = lambda: (waiting.set(), real())[1]
    p = r.run_sync()
    assert got == [True] and bl.file_requests == [None] and p['warnings'] == []
    assert st.meta('song_details_etag') == sst.meta('song_details_etag') == 'e1'
    assert sst.q1("SELECT notes FROM leaderboards WHERE leaderboard_id='5003'")['notes'] == 600
    assert r._pre is None and r._details is None   # 大きいので、終わったら持っておかない


def test_shared_song_details_survive_beatleader_failure(tmp_path, at):
    # BeatLeader が全曲データを使う前に失敗しても、待っている ScoreSaber には届く（待ち続けない・取り直さない）
    bl, fss = FakeBL(), FakeSS()
    fss.song_details(bl, T0 - 100, 'e1')
    waited = []

    def bl_hook(p, q):
        if p.startswith('/gh/'):
            waited.append(bl_done.wait(WAIT))
        if p.endswith('/history/compact'):
            return RuntimeError('boom')
    bl, fss, st, sst, s, r = make(tmp_path, bl_hook, bl=bl, fss=fss)
    bl_done = bl_done_event(r)
    p = r.run_sync()
    assert waited == [True] and p['error'] == 'internal' and codes(p) == ['internal'] and not p['running']
    assert bl.file_requests == [None] and sst.meta('song_details_etag') == 'e1' and int(sst.meta('last_run_at')) == T0
    assert st.meta('maps_checked_at') is None


def test_scoresaber_uses_its_own_etag_when_beatleader_has_nothing_new(tmp_path, at):
    # BeatLeader は前と同じ（304）で中身が無い: ScoreSaber は自分の ETag で取る（前に ScoreSaber だけ失敗した回の後など）
    bl, fss = FakeBL(), FakeSS()
    fss.song_details(bl, T0 - 100, 'e1')
    bl, fss, st, sst, s, r = make(tmp_path, bl=bl, fss=fss)
    r.run_sync()
    sst.set_meta('song_details_etag', 'old')
    bl.file_requests.clear()
    at(T0 + 86400)
    p = r.run_sync()
    assert p['warnings'] == [] and bl.file_requests == ['e1', 'old'] and sst.meta('song_details_etag') == 'e1'
    # BeatLeader が今回は確かめない（1日1回まで）: ScoreSaber だけが確かめる
    bl.file_requests.clear()
    sst.set_meta('maps_checked_at', T0)
    at(T0 + 86400 + 60)
    r.run_sync()
    assert bl.file_requests == ['e1']


def test_shared_result_of_the_prefetch():
    # 先取りの結果の受け取り方: 途中でやめた（stop）・取れない → None（自分で取る）、待つ間の中止 → Cancelled
    cancel, hold = threading.Event(), threading.Event()

    def opener(req, timeout):
        hold.wait(WAIT)
        return FakeBL()(req, timeout)          # 全曲データは無い（404）
    pre = refresh._SongDetailsPrefetch(opener, 't', None, cancel.is_set)
    cancel.set()
    with pytest.raises(Cancelled):
        pre.shared(cancel)                     # 届くのを待たない
    cancel.clear()
    hold.set()
    assert pre.shared(cancel) is None
    bl = FakeBL()
    bl.publish_song_details(T0, 'e1')
    pre = refresh._SongDetailsPrefetch(bl, 't', None, lambda: True)   # 読んでいる途中でやめた
    assert pre.shared(cancel) is None
    pre = refresh._SongDetailsPrefetch(bl, 't', 'e1', cancel.is_set)  # 304
    assert pre.result(cancel) == (None, 'e1') and pre.shared(cancel) is None
    pre = refresh._SongDetailsPrefetch(bl, 't', None, cancel.is_set)
    assert pre.shared(cancel)[1] == 'e1'


# ---- 取得の途中で ScoreSaber のプレイヤーを選んだ ----

@pytest.mark.parametrize('before', ['', '7016'])
def test_player_chosen_during_the_refresh_is_fetched(tmp_path, at, before):
    # 起動した時の自動の取得の途中で選んだ（変えた）人も、その回で取る
    def bl_hook(p, q):
        if p.endswith('/history/compact'):
            assert before == '' or ran.wait(WAIT)
            s.update({'ss_player_id': '7015'})
    ran = threading.Event()
    bl, fss, st, sst, s, r = make(tmp_path, bl_hook, lambda p, q: ran.set(), ss_player_id=before)
    p = r.run_sync()
    assert p['error'] is None and p['warnings'] == [] and sst.meta('last_run_player') == '7015'
    assert ('/api/v2/players/7016' in [c for c, _ in fss.calls]) == bool(before)
