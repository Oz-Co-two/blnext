# BeatSaver の API（core/fetch/beatsaver.py。v2.1.0）: 50曲ずつ・1曲の時の形・null と 404・前の版の hash・ためる・失敗・やめる・ネットに出ない
import gzip
import json
import threading

import pytest

from core.fetch import beatsaver as bs
from core.fetch.http import Cancelled, NetError
from core.store.db import Store
from fakebeatsaver import ALL, FakeBeatSaver, song
from fakebl import Resp


def h(i):
    return '%040x' % (i + 1)


@pytest.fixture
def st(tmp_path):
    s = Store(str(tmp_path / 'b.db'))
    yield s
    s.close()


@pytest.fixture
def fake():
    return FakeBeatSaver()


@pytest.fixture
def api(st, fake, monkeypatch):
    monkeypatch.setattr(bs, 'INTERVAL', 0)
    monkeypatch.setattr(bs, 'RETRY_WAIT', 0)
    return bs.BeatSaver(lambda: st, 'blnext/test', opener=fake)


def go(api, hashes, cancel=None):
    """聞く → 進み具合の並び"""
    out = []
    api.fetch(hashes, cancel or threading.Event(), lambda d, t: out.append((d, t)))
    return out


def test_asks_fifty_at_a_time_and_keeps_the_answers(api, fake):
    for i in range(0, 120, 2):
        fake.add(h(i), '曲%d' % i)
    hs = [h(i) for i in range(120)]
    assert go(api, hs + hs[:5]) == [(0, 120), (50, 120), (100, 120), (120, 120)]
    assert [len(c) for c in fake.calls] == [50, 50, 20] and sum(fake.calls, []) == hs and set(fake.agents) == {'blnext/test'}
    k = api.known(hs)
    assert len(k) == 120 and k[h(1)] is None and k[h(0)]['name'] == '曲0'
    assert k[h(2)] == {'name': '曲2', 'mapper': 'Mapper S', 'bpm': 174.0, 'duration': 151, 'diffs': [
        {'mode': 'Standard', 'difficulty': d, 'notes': 300 + 100 * i, 'nps': 2.5 + i, 'njs': 10 + 2 * i} for i, d in enumerate(ALL)]}
    assert go(api, hs) == [(0, 0)] and len(fake.calls) == 3       # 二度聞かない（無かった曲も）
    assert h(1) not in api.known(hs, now=bs.time.time() + bs.GONE_TTL + 5) and h(0) in api.known(hs, now=bs.time.time() + bs.GONE_TTL + 5)


def test_one_song_has_another_shape(api, fake):
    fake.add(h(0), '1曲')
    go(api, [h(0)])
    go(api, [h(1)])                                              # 無い時は 404
    assert api.known([h(0), h(1)]) == {h(0): api.known([h(0)])[h(0)], h(1): None} and api.known([h(0)])[h(0)]['name'] == '1曲'
    assert fake.calls == [[h(0)], [h(1)]]


def test_old_version_hash():
    new = song(h(9), 'x', versions=[h(9), h(1)])
    assert len(bs.normalize({h(5): new, h(6): None}, [h(5), h(6)])[h(5)]['diffs']) == 5     # 合う版が無い: 先頭の版を参考にする
    two = song(h(1), 'x')
    two['versions'] = [{'hash': h(9), 'diffs': [{'characteristic': 'Standard', 'difficulty': 'Easy'}]}, {'hash': h(1).upper(), 'diffs': [{'characteristic': 'OneSaber', 'difficulty': 'Hard'}]}]
    assert bs.normalize(two, [h(1)])[h(1)]['diffs'] == [{'mode': 'OneSaber', 'difficulty': 'Hard', 'notes': None, 'nps': None, 'njs': None}]


def test_odd_answers_are_not_kept():
    for bad in ([], 'x', None, 5):
        with pytest.raises(NetError):
            bs.normalize(bad, [h(0)])
    odd = {h(0): 'x', h(1): {}, h(2): {'versions': 'x'}, h(3): {'versions': [None, {'hash': h(3), 'diffs': 'x'}]}, h(4): {'versions': [{'diffs': [None, {'characteristic': 'Standard'}]}]}}
    assert bs.normalize(odd, [h(i) for i in range(6)]) == {}      # 形のおかしい曲・応答に無い曲は、次に聞き直す（無いとは決めない）
    m = song(h(0), '\n\x00', mapper=None, metadata={'bpm': 'fast', 'duration': 1e999, 'songName': None}, uploader={'name': 'U\u202e'})
    m['versions'][0]['diffs'][0].update(notes=True, nps='x', njs=float('nan'))
    got = bs.normalize(m, [h(0)])[h(0)]
    assert got['name'] == '/ uploaded name' and got['mapper'] == 'U' and got['bpm'] is None and got['duration'] is None
    assert got['diffs'][0] == {'mode': 'Standard', 'difficulty': 'Easy', 'notes': None, 'nps': None, 'njs': None}


def test_failures(api, fake):
    for i in range(120):
        fake.add(h(i), 'x')
    hs = [h(i) for i in range(120)]
    fake.fails = ['offline', 503]                                # 少しならやり直す
    go(api, hs[:50])
    assert len(fake.calls) == 3 and len(api.known(hs)) == 50
    fake.fails = ['offline'] * 3                                 # だめなら残りは聞かない
    with pytest.raises(NetError) as e:
        go(api, hs)
    assert e.value.code == 'offline' and len(fake.calls) == 6 and len(api.known(hs)) == 50
    fake.fails = [404]                                           # 2曲以上の 404 は「無い」と決めない
    with pytest.raises(NetError) as e:
        go(api, hs)
    assert e.value.code == 'http-404' and len(api.known(hs)) == 50
    go(api, hs)                                                  # 次は残りだけ
    assert [len(c) for c in fake.calls[-2:]] == [50, 20]


def test_cancel_keeps_what_was_fetched(api, fake):
    for i in range(120):
        fake.add(h(i), 'x')
    ev = threading.Event()
    fake.hook = lambda: len(fake.calls) == 2 and ev.set()
    with pytest.raises(Cancelled):
        go(api, [h(i) for i in range(120)], ev)
    assert len(fake.calls) == 2 and len(api.known([h(i) for i in range(120)])) == 100


def test_waits_a_second_between_requests(st, fake, monkeypatch):
    clock, waits = [100.0], []
    api = bs.BeatSaver(lambda: st, 'x', opener=fake, clock=lambda: clock[0])

    def wait(cancel, sec):
        waits.append(round(sec, 3))
        clock[0] += max(0.0, sec)
    monkeypatch.setattr(api, '_wait', wait)
    fake.hook = lambda: clock.__setitem__(0, clock[0] + 0.3)     # 応答に0.3秒かかるふり
    go(api, [h(i) for i in range(150)])
    assert waits[1:] == [0.7, 0.7] and waits[0] <= 0


def test_too_large_and_gzip(st, monkeypatch):
    monkeypatch.setattr(bs, 'RETRY_WAIT', 0)
    body = json.dumps(song(h(0), 'gz')).encode()
    ok = bs.BeatSaver(lambda: st, 'x', opener=lambda r, t: Resp(gzip.compress(body), headers={'Content-Encoding': 'gzip'}))
    go(ok, [h(0)])
    assert ok.known([h(0)])[h(0)]['name'] == 'gz'
    monkeypatch.setattr(bs, 'MAX_BYTES', 1000)
    for opener in (lambda r, t: Resp(b' ' * 1001 + body), lambda r, t: Resp(gzip.compress(b' ' * 10 ** 6 + body), headers={'Content-Encoding': 'gzip'}),
                   lambda r, t: Resp(gzip.compress(b'{}')[:-6], headers={'Content-Encoding': 'gzip'})):
        with pytest.raises(NetError) as e:
            go(bs.BeatSaver(lambda: st, 'x', opener=opener), [h(1)])
        assert e.value.code == 'offline'


def test_no_net(st):
    """BLN_NO_NET=1（テスト）では本物に聞かない"""
    api = bs.BeatSaver(lambda: st, 'x')
    with pytest.raises(NetError) as e:
        go(api, [h(0)])
    assert e.value.code == 'offline' and api.requests == 0 and api.known([h(0)]) == {}
