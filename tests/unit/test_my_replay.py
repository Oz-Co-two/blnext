# 画面で押した曲の「自分のリプレイ」のページ（core/fetch/my_replay.py・beatleader.my_score・scoresaber.my_score・serve.py の replay/find・open/replay）。
# 作り物の BeatLeader（fakebl.py）と ScoreSaber（fakess.py）の1曲を引く口に聞く。譜面 LB%03d と 5000+番号 は同じ曲。ネットに出ない
import urllib.error

import pytest

import serve
from core.fetch import beatleader as bl, http as bhttp, my_replay, scoresaber as ss
from core.fetch.http import BLClient, NetError
from core.fetch.scoresaber import SSClient
from core.settings import Settings
from core.store.db import Store
from fakebl import FakeBL, Resp, _hash, _score_id
from fakess import FakeSS


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(bhttp, 'QUICK_INTERVAL', 0)
    monkeypatch.setattr(ss, 'QUICK_INTERVAL', 0)


def add(st, lid, h, sid=None, pid='', timeset=1, diff='ExpertPlus', mode='Standard'):
    """譜面を1つ（sid があれば pid のスコアも）DB に入れる"""
    with st.tx():
        st.upsert('leaderboards', {'leaderboard_id': lid, 'hash': h, 'difficulty': diff, 'mode': mode, 'status': 3}, ['leaderboard_id'])
        if sid is not None:
            st.upsert('scores', {'player_id': pid, 'leaderboard_id': lid, 'score_id': sid, 'acc': 0.9, 'timeset': timeset},
                      ['player_id', 'leaderboard_id'])


class Env:
    def __init__(self, tmp_path):
        self.bl, self.fss = FakeBL(), FakeSS()
        self.st, self.sst = Store(str(tmp_path / 'b.db')), Store(str(tmp_path / 's.db'), source='ss')
        self.s = Settings(str(tmp_path / 'config'))
        self.s.update({'player_id': self.bl.self_id, 'ss_player_id': self.fss.self_id})
        self.made = []
        self.mr = my_replay.MyReplays(lambda: self.s, {'bl': lambda: self.st, 'ss': lambda: self.sst},
                                      {'bl': lambda: self.client('bl'), 'ss': lambda: self.client('ss')})

    def client(self, src):
        self.made.append(src)
        return BLClient('t', opener=lambda r, t: self.bl(r, t), quick=True) if src == 'bl' else SSClient('t', opener=lambda r, t: self.fss(r, t), quick=True)

    def both(self, i, bl_sid=None, ss_sid=None):
        """両方でランクの曲（LB00i・500i）。スコアの ID は手元にある分だけ"""
        add(self.st, 'LB%03d' % i, _hash('LB%03d' % i), bl_sid, self.bl.self_id)
        add(self.sst, str(5000 + i), _hash('LB%03d' % i), ss_sid, self.fss.self_id)


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.st.close()
    e.sst.close()


# ---- 調べ方 ----

def test_beatleader_score_on_hand_is_not_asked(env):
    env.both(1, bl_sid=111)
    assert env.mr.find('bl', 'LB001', 'bl') == ('ok', 111, True)
    assert env.mr.find('ss', '5001', 'bl') == ('ok', 111, True)   # ScoreSaber のセットの曲からも、同じ曲の BeatLeader のスコア
    assert env.bl.calls == [] and env.made == []
    assert env.mr.page('ss', '5001', 'bl')[0] == 'https://replay.beatleader.com/?scoreId=111'


def test_song_ranked_only_on_one_side_is_asked(env):
    # ScoreSaber だけでランクの曲: BeatLeader の DB に無いので、BeatLeader に1回だけ聞く（その逆も）
    add(env.sst, '5002', _hash('LB002'), 50020, env.fss.self_id)
    assert env.mr.find('ss', '5002', 'bl') == ('ok', _score_id('LB002'), True)
    assert env.bl.calls == [('/score/%s/%s/ExpertPlus/Standard' % (env.bl.self_id, _hash('LB002')), {})]
    env.bl.unranked['a' * 40] = 777                # BeatLeader ではランクでない曲のスコアも返る
    add(env.sst, '9001', 'a' * 40)
    assert env.mr.page('ss', '9001', 'bl')[0] == 'https://replay.beatleader.com/?scoreId=777'
    add(env.st, 'LB003', _hash('LB003'), 3, env.bl.self_id)
    assert env.mr.find('bl', 'LB003', 'ss') == ('ok', 50030, True)
    assert env.fss.calls == [('/api/v2/players/%s/scores/hash/%s/SoloStandard/9' % (env.fss.self_id, _hash('LB003')), {'realmId': '1'})]   # 全部のプレイが入る枠
    assert env.mr.page('bl', 'LB003', 'ss')[0] == 'https://watch.scoresaber.com/?scoreId=50030'


def test_no_score_and_replay_gone(env):
    env.both(30)                                   # どちらにも自分のスコアが無い（作り物のスコアは 0〜19 の曲だけ）＝ 404
    assert env.mr.find('bl', 'LB030', 'bl') == env.mr.find('bl', 'LB030', 'ss') == ('none', None, True)
    env.both(4, bl_sid=4, ss_sid=50040)
    env.fss.no_replay = {'5004'}                   # スコアはあるが hasReplay が false
    assert env.mr.find('bl', 'LB004', 'ss') == ('gone', 50040, True)
    assert env.mr.page('bl', 'LB030', 'bl')[0] is None and env.mr.page('bl', 'LB004', 'ss')[0] is None


def test_scoresaber_is_always_asked_and_fails_to_the_score_on_hand(env):
    env.both(5, ss_sid=1)
    assert env.mr.find('ss', '5005', 'ss') == ('ok', 50050, True)   # 手元にあっても聞く（残っているかを確かめる）。ID は今の物
    env.both(6, bl_sid=6, ss_sid=60)
    env.fss.status_for['/api/v2/players/%s/scores/hash/%s/SoloStandard/9' % (env.fss.self_id, _hash('LB006'))] = 503
    n = len(env.fss.calls)
    assert env.mr.find('ss', '5006', 'ss') == ('ok', 60, False)     # 通信の失敗: 手元の ID でボタンを出す（確かめてはいない）
    assert len(env.fss.calls) == n + 1                              # やり直さない
    assert env.mr.page('ss', '5006', 'ss')[0] == 'https://watch.scoresaber.com/?scoreId=60' and len(env.fss.calls) == n + 1
    env.both(7, bl_sid=7)
    env.fss.fail['/api/v2/players/%s/scores/hash/%s/SoloStandard/9' % (env.fss.self_id, _hash('LB007'))] = 1
    assert env.mr.find('bl', 'LB007', 'ss') == ('unknown', None, False)
    assert env.mr.find('bl', 'LB007', 'ss') == ('ok', 50070, True)  # 失敗はためないので、次は聞き直す


@pytest.mark.parametrize('body', [None, [], 'x', {}, {'id': None, 'hasReplay': True}, {'id': 0, 'hasReplay': True}, {'id': -5, 'hasReplay': True},
                                  {'id': True, 'hasReplay': True}, {'id': 1.5, 'hasReplay': True}, {'id': '12; x', 'hasReplay': True},
                                  {'id': 2 ** 70, 'hasReplay': True}, {'id': 12}, {'id': 12, 'hasReplay': 'yes'}, b'<html>'])
def test_odd_answers_are_unknown(env, body):
    env.both(8)
    env.fss = lambda req, timeout: Resp(body)
    assert env.mr.find('bl', 'LB008', 'ss') == ('unknown', None, False)
    if body != {'id': 12} and body != {'id': 12, 'hasReplay': 'yes'}:   # BeatLeader はスコアの ID だけを見る
        env.bl = lambda req, timeout: Resp(body)
        env.bl.self_id = '1'
        assert env.mr.find('bl', 'LB008', 'bl') == ('unknown', None, False)


def test_score_id_may_be_digits(env):
    assert bhttp.score_id_of({'id': '123'}) == bhttp.score_id_of({'id': 123}) == 123
    assert bhttp.score_id_of({'id': '１２'}) is None


def test_bl_only_person_never_asks_scoresaber(env):
    env.both(1, bl_sid=111, ss_sid=1)
    env.s.update({'ss_player_id': ''})
    for f in (env.mr.find, env.mr.page):
        with pytest.raises(ValueError):
            f('bl', 'LB001', 'ss')
    assert env.fss.calls == [] and env.mr.find('bl', 'LB001', 'bl').state == 'ok'


def test_unknown_leaderboard(env):
    for lid in ('LB999', '5001'):
        with pytest.raises(ValueError):
            env.mr.find('bl', lid, 'bl')


def test_songs_that_cannot_be_asked(env):
    # hash が無い・形が違う、知らない難易度は聞かずに「確かめられなかった」。hash の無い譜面どうしを同じ曲にしない
    add(env.st, 'x1', '')
    add(env.st, 'x2', '', 5, env.bl.self_id)
    add(env.st, 'x3', '../../players')
    add(env.st, 'x4', _hash('LB001'), diff='Lawless')
    assert [env.mr.find('bl', i, 'bl').state for i in ('x1', 'x2', 'x3')] == ['unknown', 'ok', 'unknown']
    assert env.mr.find('bl', 'x4', 'ss').state == 'unknown'
    assert env.bl.calls == env.fss.calls == []


def test_same_song_has_two_leaderboards(env):
    # 同じ曲（hash・モード・難易度）の譜面の ID が2つ: 押した譜面のスコア、押した譜面に無ければ新しい方
    h = _hash('LB001')
    add(env.st, 'a', h, 1, env.bl.self_id, timeset=10)
    add(env.st, 'b', h, 2, env.bl.self_id, timeset=20)
    add(env.st, 'c', h)
    add(env.st, 'd', h, 4, env.bl.self_id, timeset=99, diff='Expert')   # 別の難易度は別の曲
    assert [env.mr.find('bl', i, 'bl').score_id for i in 'abcd'] == [1, 2, 2, 4]


# ---- ためる・忘れる ----

def test_answers_are_kept_until_the_data_or_the_player_changes(env):
    env.both(1, bl_sid=111)
    env.both(30)
    ask = lambda: (env.mr.find('bl', 'LB001', 'ss'), env.mr.find('ss', '5001', 'ss'), env.mr.find('bl', 'LB030', 'bl'))
    n = lambda: (len(env.fss.calls), len(env.bl.calls))
    first = ask()
    assert ask() == first and n() == (1, 1)        # 同じ曲は取り先が違う画面から開いても1回（無い、という答えもためる）
    assert env.made == ['ss', 'bl']                # 通信の口は使い回す（要求の間隔を空けるため）
    env.sst.set_meta('last_run_at', 5)             # 取得が終わった
    ask()
    assert n() == (2, 2)
    env.st.set_meta('self_scores_synced_at', 6)    # 自分のスコアまで取って、途中でやめた取得
    ask()
    assert n() == (3, 3)
    env.s.update({'ss_player_id': '7016'})         # プレイヤーを替えた
    ask()
    assert n() == (4, 4) and env.fss.calls[-1][0].startswith('/api/v2/players/7016/')


def test_answer_from_before_a_refresh_is_not_kept(env):
    # 聞いている間に取得が終わった: その答え（前の自己ベストかもしれない）は返すが、ためない
    env.both(1)
    real = env.fss

    def during(req, timeout):
        env.sst.set_meta('last_run_at', 7)
        return real(req, timeout)
    env.fss = during
    during.self_id = real.self_id
    assert env.mr.find('bl', 'LB001', 'ss').state == 'ok'
    env.fss = real
    env.mr.find('bl', 'LB001', 'ss')
    assert len(real.calls) == 2


# ---- 通信の口（quick） ----

def test_quick_clients(monkeypatch):
    seen = []

    def opener(req, timeout):
        seen.append(timeout)
        raise urllib.error.HTTPError(req.full_url, 429, 'x', {'Retry-After': '30'}, None)
    for c in (BLClient('t', opener=opener, quick=True), SSClient('t', opener=opener, quick=True)):
        del seen[:]
        with pytest.raises(NetError) as e:
            c.get('/x')
        assert e.value.code == 'http-429' and seen == [bhttp.QUICK_TIMEOUT]
        with pytest.raises(NetError) as e:         # 多すぎると言われた間は、待たずに「今は聞けない」
            c.get('/x')
        assert e.value.code == 'busy' and len(seen) == 1
    # 取得の最中に使っても、両方を足した回数が上限より下（BeatLeader 10秒50回・ScoreSaber 60秒400回）
    monkeypatch.undo()
    assert 10 / bhttp.GLOBAL_INTERVAL + 10 / bhttp.QUICK_INTERVAL < 50
    assert 60 / ss.INTERVAL + 60 / ss.QUICK_INTERVAL < 400
    assert BLClient('t', quick=True)._interval() == bhttp.QUICK_INTERVAL and BLClient('t')._interval() == bhttp.GLOBAL_INTERVAL
    assert SSClient('t', quick=True)._interval() == ss.QUICK_INTERVAL and SSClient('t')._interval() == ss.INTERVAL


def test_app_does_not_go_out_in_tests(env, monkeypatch):
    monkeypatch.setenv('BLN_NO_NET', '1')
    env.both(1)
    mr = my_replay.MyReplays(lambda: env.s, env.mr.stores, serve.MY_REPLAYS.clients)
    assert mr.find('bl', 'LB001', 'bl') == mr.find('bl', 'LB001', 'ss') == ('unknown', None, False)


# ---- API ----

@pytest.fixture
def api_env(env, monkeypatch):
    monkeypatch.setattr(serve, 'SETTINGS', env.s)
    monkeypatch.setattr(serve, 'STORE', env.st)
    monkeypatch.setattr(serve, 'SS_STORE', env.sst)
    monkeypatch.setattr(serve, 'MY_REPLAYS', my_replay.MyReplays(
        lambda: serve.SETTINGS, serve.MY_REPLAYS.stores, {'bl': lambda: env.client('bl'), 'ss': lambda: env.client('ss')}))
    env.opened = []
    monkeypatch.setattr(serve, 'open_browser', env.opened.append)
    return env


def err(fn, body):
    with pytest.raises(serve.ApiError) as e:
        fn(body)
    return e.value.code


def test_api_opens_only_pages_it_builds(api_env):
    env = api_env
    env.both(1, bl_sid=111)
    env.both(30)
    q = lambda to, src='bl', lid='LB001': {'source': src, 'id': lid, 'to': to}
    # 画面に返すのは、見られるかだけ（スコアの ID も URL も返さない）
    assert serve._api_replay_find(q('bl')) == serve._api_replay_find(q('ss', 'ss', '5001')) == {'state': 'ok', 'sure': True}
    assert serve._api_open_replay(q('bl')) == serve._api_open_replay(q('ss')) == {}
    assert env.opened == ['https://replay.beatleader.com/?scoreId=111', 'https://watch.scoresaber.com/?scoreId=50010']
    assert [err(serve._api_open_replay, q(to, lid='LB030')) for to in ('bl', 'ss')] == ['no-replay'] * 2
    # 知らない譜面・もう片方の取り先の ID・知らない取り先・URL を渡す、はどれも断る
    for fn in (serve._api_replay_find, serve._api_open_replay):
        for body in (q('bl', lid='LB999'), q('bl', lid='5001'), q('bl', 'ss', 'LB001'), q('xx'), q('bl', 'xx'), q(['bl']), q('bl', lid=['LB001']),
                     q('bl', lid=5001), q(None), {}, {'url': 'https://example.com/', 'to': 'bl'}, {**q('xx'), 'url': 'https://example.com/'}):
            assert err(fn, body) == 'bad-request', body
    assert len(env.opened) == 2
    # ScoreSaber を使っていない人
    env.s.update({'ss_player_id': ''})
    assert err(serve._api_replay_find, q('ss')) == err(serve._api_open_replay, q('ss')) == 'bad-request'


def test_api_open_failures(api_env, monkeypatch):
    env = api_env
    env.both(1, bl_sid=111)
    env.fss = lambda req, timeout: (_ for _ in ()).throw(urllib.error.URLError('down'))
    assert err(serve._api_open_replay, {'source': 'bl', 'id': 'LB001', 'to': 'ss'}) == 'replay-unknown'

    def fail(url):
        raise OSError('no browser')
    monkeypatch.setattr(serve, 'open_browser', fail)
    assert err(serve._api_open_replay, {'source': 'bl', 'id': 'LB001', 'to': 'bl'}) == 'open-failed'


def test_page_urls():
    assert bl.replay_url('5') == 'https://replay.beatleader.com/?scoreId=5' and ss.replay_url(5) == 'https://watch.scoresaber.com/?scoreId=5'
