# 取得の最後に、課題曲リストのランク外の曲の記録を BeatLeader に聞く（core/fetch/refresh.py の _fetch_practice。v2.1.0 の第2段階）: 要求の数・聞く曲・
# 404・文字の日時・やめる・失敗・課題曲リストが無い人の要求は増えない。聞く曲の選び方（Practice.to_ask）の細かい所は test_practice.py
import json
import urllib.error

import pytest

from core.fetch import beatleader as bl
from core.fetch.http import BLClient, NetError
from core.fetch.refresh import Refresher
from core.practice import Practice
from fakebl import FakeBL, Resp
from test_fetch_refresh import T0, at, make, no_wait   # noqa: F401（at・no_wait は fixture。待たない・時刻を決める）

INFO = dict.fromkeys(('song_name', 'mapper', 'duration', 'notes', 'nps', 'njs', 'bpm'))
X, Y, Z = 'a' * 40, 'b' * 40, 'c' * 40


def key(h, diff='ExpertPlus'):
    return h, 'Standard', diff


class World:
    def __init__(self, tmp_path, hook=None):
        self.fake = FakeBL()
        self.st, self.s, r = make(tmp_path, self.fake, hook)
        self.p = Practice(lambda: self.s, {'bl': lambda: self.st, 'ss': lambda: None}, lambda: ('bl', []))
        self.ref = Refresher(self.st, self.s, r.client_factory, practice=lambda: self.p)
        self.plain = r

    def songs(self, *keys, name='x', size=10):
        lid = self.p.create(name)
        self.p.save(lid, {'size': size, 'diffs': 'all'})
        self.p.put(lid, {k: INFO for k in keys}, 'x')
        return lid

    def asked(self):
        return [p for p, _ in self.fake.calls if p.startswith('/score/')]

    def records(self):
        return {(r['hash'], r['difficulty']): r for r in self.st.q('SELECT * FROM practice_scores')}


@pytest.fixture
def w(tmp_path):
    x = World(tmp_path)
    yield x
    x.st.close()


def test_people_without_practice_lists_are_asked_nothing_more(w, at, tmp_path):
    w.plain.run_sync()
    n = len(w.fake.calls)
    calls = list(w.fake.calls)
    w2 = World(tmp_path / 'b')
    assert w2.ref.run_sync()['error'] is None and sorted(map(repr, w2.fake.calls)) == sorted(map(repr, calls))   # リストが無い（同時に2本取るので、順は見ない）
    w3 = World(tmp_path / 'c')
    w3.plain.run_sync()
    w3.fake.calls.clear()
    w3.p.add(w3.p.create('ランクの曲だけ'), [('bl', 'LB001'), ('bl', 'LB030')])          # ランク外の曲が無い
    w3.st.conn.execute("DELETE FROM meta WHERE key IN ('self_scores_synced_at', 'maps_fetched_at', 'maps_checked_at')")
    p = w3.ref.run_sync()
    assert w3.asked() == [] and p['error'] is None and p['phase'] == 'pool' and n > 5
    w2.st.close(), w3.st.close()


def test_records_are_asked_once_per_song_at_the_end(w, at):
    w.fake.unranked = {X: {'id': 11, 'accuracy': 0.9123, 'timeset': str(T0 - 500), 'lastTryTime': T0 - 100, 'playCount': 7, 'modifiers': 'SF', 'fullCombo': True,
                           'missedNotes': 0, 'badCuts': 0},
                       (Y, 'Standard', 'Hard'): {'id': '12', 'timeset': T0 - 900, 'lastTryTime': 0, 'playCount': 0}}
    lid = w.songs(key(X), key(Y, 'Hard'), key(Z), key(Z, 'Easy'), size=3)                 # 今回のプレイリストは3曲
    w.songs(key(X), name='同じ曲')
    p = w.ref.run_sync()
    me = w.fake.self_id
    assert w.asked() == ['/score/%s/%s/%s/Standard' % (me, h, d) for h, d in ((X, 'ExpertPlus'), (Y, 'Hard'), (Z, 'ExpertPlus'))]
    assert [c[0] for c in w.fake.calls][-3:] == w.asked()                                   # いつもの取得が全部終わった後
    assert p['error'] is None and not p['warnings'] and (p['phase'], p['done'], p['total']) == ('practice', 3, 3)
    r = w.records()
    x = r[(X, 'ExpertPlus')]
    assert (x['acc'], x['timeset'], x['last_try_time'], x['play_count'], x['full_combo'], x['missed_notes'], x['modifiers'], x['score_id'], x['checked_at']) == (
        0.9123, T0 - 500, T0 - 100, 7, 1, 0, 'SF', 11, T0)                                  # 文字の日時も数に
    y = r[(Y, 'Hard')]
    assert (y['score_id'], y['last_try_time'], y['play_count']) == (12, None, None)         # 統計が非公開の人は 0 で返る
    assert r[(Z, 'ExpertPlus')]['acc'] is None and r[(Z, 'ExpertPlus')]['checked_at'] == T0   # スコアが無い（404）
    s = {(x['hash'], x['difficulty']): x for x in w.p.state(lid)['songs']}
    assert s[key(X)[0], 'ExpertPlus']['best'] == 0.9123 and s[(Z, 'Easy')]['unasked']
    at(T0 + 1000)                                                                          # 次の取得でも1曲1回
    w.fake.calls.clear()
    del w.fake.unranked[X]                                                                 # スコアが消えた
    w.ref.run_sync()
    assert len(w.asked()) == 3 and w.records()[(X, 'ExpertPlus')]['acc'] is None


def test_same_client_and_interval(w, at, monkeypatch):
    """いつもの取得と同じ通信の口で、続けて1曲ずつ聞く（間隔と上限は口が守る）"""
    w.songs(key(X), key(Y))
    made = []
    old = w.ref.client_factory
    w.ref.client_factory = lambda: made.append(old()) or made[-1]
    w.ref.run_sync()
    assert len(made) == 1 and made[0].requests == len([c for c in w.fake.calls]) and not made[0].quick


def test_failures_do_not_fail_the_refresh(tmp_path, at):
    bad = {}
    w = World(tmp_path, hook=lambda path, q: bad['a'](path) if path.startswith('/score/') else None)
    w.songs(key(X), key(Y), key(Z))
    bad['a'] = lambda path: Resp([]) if X in path else None                                # 1曲だけおかしな応答: 残りは聞く
    p = w.ref.run_sync()
    assert p['error'] is None and [x['code'] for x in p['warnings']] == ['practice'] and len(w.asked()) == 3 and set(w.records()) == {(Y, 'ExpertPlus'), (Z, 'ExpertPlus')}
    assert w.st.meta('last_run_at') == str(T0)
    at(T0 + 1000)
    w.fake.calls.clear()
    bad['a'] = lambda path: urllib.error.URLError('offline')                              # つながらない: やり直した後、残りは聞かない
    p = w.ref.run_sync()
    assert p['error'] is None and [x['code'] for x in p['warnings']] == ['practice'] and len(set(w.asked())) == 1
    assert w.st.meta('last_run_at') == str(T0 + 1000) and len(w.records()) == 2            # 前の記録は残る
    w.p.to_ask = lambda: 1 / 0                                                              # 課題曲リストの側の失敗も
    p = w.ref.run_sync()
    assert p['error'] is None and p['warnings'][0]['code'] == 'practice'
    w.st.close()


def test_cancel_in_the_middle(tmp_path, at):
    w = World(tmp_path, hook=lambda path, q: w.ref.cancel() and None if Y in path else None)
    w.songs(key(X), key(Y), key(Z))
    p = w.ref.run_sync()
    assert p['cancelled'] and len(w.asked()) == 2 and (X, 'ExpertPlus') in w.records() and (Z, 'ExpertPlus') not in w.records()
    assert w.st.meta('last_run_at') == str(T0)                                             # いつもの取得は終わっている
    w.st.close()


def test_one_record():
    def c(body):
        return BLClient('t', opener=lambda r, t: Resp(body))
    got = bl.my_record(c({'id': 5, 'accuracy': 0.5}), '1', X, 'Standard', 'Expert')
    assert got == {'score_id': 5, 'acc': 0.5, 'timeset': None, 'last_try_time': None, 'play_count': None, 'modifiers': '', 'full_combo': 0, 'missed_notes': None, 'bad_cuts': None}
    for bad in ({'id': 5}, {'id': 5, 'accuracy': 'x'}, {'accuracy': 0.5}, [], None, {'id': 5, 'accuracy': float('inf')}):
        with pytest.raises(NetError) as e:
            bl.my_record(c(json.dumps(bad).encode()), '1', X, 'Standard', 'Expert')
        assert e.value.code == 'bad-json', bad
