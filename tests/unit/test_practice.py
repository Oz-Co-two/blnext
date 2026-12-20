# 課題曲リスト（core/practice.py。v2.1.0）: 選び方の順・今回のプレイリスト（作った時のまま残る・空いた分だけ足す）・毎回必ず入れる・今回は外す・
# 同じ曲は1つの難易度だけ・外した曲を元に戻す・ランク外の曲の記録・BeatLeader と ScoreSaber のどちらのランクの曲も・上限・おかしな入力・移す／写す・
# アーカイブ・プレイリストの画像。DB に作り物の譜面とスコアを直接入れる（ネットに出ない）。曲を集める所は test_practice_collect.py、記録を聞く所は test_practice_records.py
import json
import os
import sqlite3

import pytest

from core import practice, sources
from core.practice import Practice, PracticeError, rank
from core.settings import Settings, SettingsError
from core.store import db
from core.store.db import Store

ME, SS_ME = '100', '200'
T0 = 1_790_000_000
DAY = 86400


def h(i):
    return '%040x' % (i + 1)


class Box:
    """作り物の譜面 i（hash・Standard・ExpertPlus）の BeatLeader の ID は B<i>・ScoreSaber は S<i>"""

    def __init__(self, tmp_path):
        self.st = Store(str(tmp_path / 'data' / 'blnext.db'))
        self.sst = Store(str(tmp_path / 'data' / 'blnext-ss.db'), source='ss')
        self.s = Settings(str(tmp_path / 'config'))
        self.s.update({'player_id': ME, 'ss_player_id': SS_ME})
        self.est = []      # 推定の並び（Engine の est の、使う項目だけ）
        self.src = 'bl'
        self.use_ss = True
        self.p = Practice(lambda: self.s, {'bl': lambda: self.st, 'ss': lambda: self.sst if self.use_ss else None}, lambda: (self.src, self.est))

    def map(self, i, where='bl', stars=None, status=3, diff='ExpertPlus', mode='Standard'):
        st, pre = (self.st, 'B') if where == 'bl' else (self.sst, 'S')
        lid = pre + str(i) + ('' if diff == 'ExpertPlus' and mode == 'Standard' else diff + mode)
        with st.tx():
            st.conn.execute('INSERT INTO leaderboards(leaderboard_id, hash, song_name, mapper, difficulty, mode, status, stars, notes, duration, njs, nps, bpm) '
                            'VALUES(?,?,?,?,?,?,?,?,500,120,18,6.5,180)', (lid, h(i), '曲%d' % i, 'マッパー', diff, mode, status, stars or 5 + i / 100))
        return lid

    def maps(self, n, where='bl'):
        return [self.map(i, where) for i in range(n)]

    def score(self, lid, at, acc=0.9, last=None, **kw):
        st, me = (self.st, ME) if lid[0] == 'B' else (self.sst, SS_ME)
        row = {'player_id': me, 'leaderboard_id': lid, 'acc': acc, 'timeset': at, 'last_try_time': last, 'modifiers': kw.get('mods', ''),
               'missed_notes': 2, 'bad_cuts': 1, 'full_combo': 0}
        with st.tx():
            st.upsert('scores', row, ('player_id', 'leaderboard_id'))

    def attempt(self, lid, at, end=2):
        with self.st.tx():
            self.st.conn.execute('INSERT INTO attempts(leaderboard_id, timeset, end_type) VALUES(?,?,?)', (lid, at, end))

    def gain(self, i, score, **kw):
        self.est.append({'hash': h(i).upper(), 'mode': 'Standard', 'difficulty': 'ExpertPlus', 'score': score, 'gain': score, 'est_acc': 0.95, **kw})

    def new(self, name='課題', diffs='one', now=T0, **changes):
        """空のリスト。難易度は「1曲に1つ」（難易度を決めないリスト＝初めの値のテストは test_practice_songs.py）"""
        lid = self.p.create(name, now)
        self.p.save(lid, {'diffs': diffs, **changes}, now)
        return lid

    def list(self, n=0, name='課題', ids=None, size=None, pick=None, now=T0, diffs='one'):
        """曲 ids（省くと B0〜B<n-1>）を入れたリスト"""
        lid = self.new(name, diffs, now, **{k: v for k, v in (('size', size), ('pick', pick)) if v is not None})
        ids = ['B%d' % i for i in range(n)] if ids is None else ids
        if ids:
            self.p.add(lid, refs(ids), now=now)
        return lid

    def now(self, lid):
        """今回のプレイリストの曲（'曲3' → 3）"""
        st = self.p.state(lid)
        by = {s['song']: int(s['name'][1:]) for s in st['songs']}
        return [by[x['song']] for x in st['items']]

    def song(self, lid, i):
        """曲 i の、リストの中の番号"""
        return next(s['song'] for s in self.p.state(lid)['songs'] if s['name'] == '曲%d' % i)


def refs(ids):
    return [('bl' if x[0] == 'B' else 'ss', x) for x in ids]


@pytest.fixture
def b(tmp_path):
    x = Box(tmp_path)
    yield x
    x.st.close()
    x.sst.close()


def err(fn, *a, **kw):
    with pytest.raises((PracticeError, SettingsError)) as e:
        fn(*a, **kw)
    return e.value.code


# ---- 選び方 ----

def test_stale_puts_never_played_first_then_oldest(b):
    b.maps(6)
    b.score('B0', T0 - 5 * DAY)                              # 自己ベスト5日前
    b.score('B1', T0 - 90 * DAY, last=T0 - 1 * DAY)          # 自己ベストは昔・最後の挑戦は昨日
    b.score('B2', T0 - 30 * DAY)
    b.attempt('B3', T0 - 10 * DAY)                           # クリアしていない（挑戦の記録だけ）
    b.attempt('B4', T0 - 1 * DAY, end=5)                     # 練習は数えない＝まだ遊んでいない
    lid = b.list(6)
    assert b.now(lid) == [4, 5, 2, 3, 0, 1]                  # 一度も遊んでいない（入れた順）→ 古い順
    last = {s['name']: s['last'] for s in b.p.state(lid)['songs']}
    assert last['曲1'] == T0 - DAY and last['曲3'] == T0 - 10 * DAY and last['曲4'] is None


def test_only_played_songs_are_replaced(b):
    b.maps(10)
    for i in range(10):
        b.score('B%d' % i, T0 - (50 - i) * DAY)              # 0 が一番古い
    lid = b.list(10, size=4)
    assert b.now(lid) == [0, 1, 2, 3]
    b.score('B1', T0 - 49 * DAY, last=T0 + 100)              # 1 と 3 を遊んだ（伸びていない）
    b.attempt('B3', T0 + 200)
    st = b.p.state(lid)                                      # データを取り直しても勝手に変わらない
    assert b.now(lid) == [0, 1, 2, 3] and st['list']['changes'] == 2 and st['list']['madeAt'] == T0
    assert [x['mark'] for x in st['items']] == [None, 'played', None, 'played']
    b.p.rebuild(lid, T0 + DAY)
    assert b.now(lid) == [0, 2, 4, 5] and b.p.state(lid)['list']['changes'] == 0   # 遊んだ曲だけが入れ替わる
    assert b.p.state(lid)['list']['madeAt'] == T0 + DAY


def test_gain_order_and_filling_with_stale(b):
    b.maps(6)
    b.score('B4', T0 - DAY)
    b.score('B5', T0 - 9 * DAY)
    b.gain(0, 0.5), b.gain(1, 2.0), b.gain(2, 0.0), b.gain(3, 1.0)   # 2 は見込みなし・4 と 5 は推定なし
    lid = b.list(6, size=5, pick='gain')
    assert b.now(lid) == [1, 3, 0, 2, 5]                     # 見込みの順 → 足りない分はしばらく遊んでいない順（まだの 2 → 古い 5）
    st = b.p.state(lid)
    assert [x['why'] for x in st['items']] == ['gain'] * 3 + ['stale'] * 2
    s = {x['name']: x for x in st['songs']}
    assert s['曲1']['gain'] == 2.0 and s['曲1']['est'] == 0.95 and s['曲1']['estSource'] == 'bl' and s['曲4']['est'] is None and s['曲4']['estSource'] is None


def test_mix_takes_half_by_gain(b):
    b.maps(8)
    for i in range(8):
        b.gain(i, i + 1.0)                                   # 7 が一番伸びそう
        b.score('B%d' % i, T0 - (20 - i) * DAY)              # 0 が一番古い
    lid = b.list(8, size=5, pick='mix')
    assert b.now(lid) == [7, 6, 0, 1, 2]                     # 端数はしばらく遊んでいない順へ
    assert [x['why'] for x in b.p.state(lid)['items']] == ['gain', 'gain', 'stale', 'stale', 'stale']
    b.p.save(lid, {'size': 1}, T0)
    assert b.now(lid) == [0]
    b.est = []                                               # 推定が無ければ全部しばらく遊んでいない順
    b.p.save(lid, {'size': 4}, T0)
    assert b.now(lid) == [0, 1, 2, 3]


def test_rank_is_stable_for_equal_songs():
    s = lambda i, **k: {'id': i, 'always': False, 'last': None, 'skipped_at': None, 'score': None, **k}
    xs = [s(3), s(1), s(2, score=1.0), s(4, score=1.0)]
    assert [x['id'] for x, _ in rank(xs, 'stale', 2)] == [1, 2, 3, 4]
    assert [(x['id'], w) for x, w in rank(xs, 'gain', 2)] == [(2, 'gain'), (4, 'gain'), (1, 'stale'), (3, 'stale')]
    assert len(rank(xs, 'mix', 2)) == 4


# ---- 毎回必ず入れる・今回は外す ----

def test_always_songs_are_first_and_never_dropped(b):
    b.maps(6)
    for i in range(6):
        b.score('B%d' % i, T0 - (20 - i) * DAY)
    lid = b.list(6, size=3)
    assert b.now(lid) == [0, 1, 2]
    b.p.always(lid, b.song(lid, 5), True, T0 + 5)            # 満杯: 一番後ろの曲と入れ替わる
    st = b.p.state(lid)
    assert b.now(lid) == [5, 0, 1] and st['items'][0]['why'] == 'always' and st['list']['madeAt'] == T0 and not st['list']['manualOrder']
    b.score('B5', T0 + DAY, acc=0.95)                        # 遊んでも次も入る
    b.p.rebuild(lid, T0 + 2 * DAY)
    assert b.now(lid) == [5, 0, 1]
    for i in (2, 3, 4):                                      # 印の曲が曲数より多ければ、全部入る
        b.p.always(lid, b.song(lid, i), True)
    assert sorted(b.now(lid)) == [2, 3, 4, 5]
    b.p.rebuild(lid)
    assert b.now(lid) == [2, 3, 4, 5]
    b.p.always(lid, b.song(lid, 5), False)                   # 外しても今回は残り、作り直すとほかの曲と同じ扱い
    assert 5 in b.now(lid)
    b.p.rebuild(lid)
    assert b.now(lid) == [2, 3, 4]


def test_marking_a_song_already_in_the_playlist(b):
    b.maps(4)
    lid = b.list(4, size=3)
    b.p.always(lid, b.song(lid, 2), True)                    # 手で並べていなければ前へ来る
    assert b.now(lid) == [2, 0, 1] and not b.p.state(lid)['list']['manualOrder']
    b.p.order(lid, [b.song(lid, i) for i in (1, 2, 0)])
    b.p.always(lid, b.song(lid, 0), True)                    # 手で並べた順は保つ
    assert b.now(lid) == [1, 2, 0] and b.p.state(lid)['list']['manualOrder']


def test_skip_goes_to_the_back_of_the_line(b):
    b.maps(6)
    for i in range(6):
        b.score('B%d' % i, T0 - (20 - i) * DAY)
    lid = b.list(6, size=3)
    b.p.skip(lid, b.song(lid, 1), T0 + 10)
    assert b.now(lid) == [0, 2, 3] and b.p.state(lid)['list']['skipped'] == 1   # 抜けた所に次の曲
    b.p.skip(lid, b.song(lid, 0), T0 + 20)
    assert b.now(lid) == [2, 3, 4]
    b.p.rebuild(lid, T0 + 30)
    assert b.now(lid) == [2, 3, 4] and b.p.state(lid)['list']['skipped'] == 0   # 作り直しても一番後ろ
    # 2・3・4 を遊ぶと、外した 1・0 はその前に来る（外した時刻の方が古い）
    for i in (2, 3, 4):
        b.score('B%d' % i, T0 + DAY + i)
    b.p.rebuild(lid, T0 + 2 * DAY)
    assert b.now(lid) == [5, 1, 0]


def test_skipped_songs_do_not_come_back_until_rebuilt(b):
    b.maps(3)
    lid = b.list(3, size=3)
    b.p.skip(lid, b.song(lid, 0), T0 + 10)
    b.p.skip(lid, b.song(lid, 1), T0 + 20)                   # 代わりの曲が無ければ短くなる（外した曲は戻らない）
    assert b.now(lid) == [2] and b.p.state(lid)['list']['changes'] == 0
    b.p.unskip(lid, T0 + 30)                                 # 外した曲を戻す
    assert b.now(lid) == [0, 1, 2] and b.p.state(lid)['list']['skipped'] == 0
    b.p.skip(lid, b.song(lid, 0), T0 + 40)
    b.p.rebuild(lid, T0 + 50)                                # 集めた曲が足りない時は、作り直すと一番後ろに戻る
    assert b.now(lid) == [1, 2, 0]
    assert err(b.p.skip, lid, 9999) == 'no-song'


def test_skip_in_gain_order_lasts_until_you_play(b):
    b.maps(4)
    for i in range(4):
        b.gain(i, 10.0 - i)
    lid = b.list(4, size=2, pick='gain')
    assert b.now(lid) == [0, 1]
    b.p.skip(lid, b.song(lid, 0), T0 + 10)
    assert b.now(lid) == [1, 2]
    b.p.rebuild(lid, T0 + 20)
    assert b.now(lid) == [1, 2]                              # 見込みが一番でも、今回のうちは選ばない
    b.score('B1', T0 + DAY)
    b.p.rebuild(lid, T0 + 2 * DAY)
    assert b.now(lid) == [0, 1]


# ---- 曲を入れる・外す・並べる ----

def test_adding_fills_only_the_empty_places(b):
    b.maps(8)
    for i in range(8):
        b.score('B%d' % i, T0 - i * DAY)                     # 番号が大きいほど古い＝先に入る
    lid = b.list(2, size=3)
    assert b.now(lid) == [1, 0]
    b.p.order(lid, [b.song(lid, 0), b.song(lid, 1)])         # 手で並べた
    assert b.p.state(lid)['list']['manualOrder']
    assert b.p.add(lid, refs(['B5', 'B6', 'B1']), now=T0 + 5) == {'added': 2, 'already': 1}
    assert b.now(lid) == [0, 1, 6]                           # 空いている1曲分だけ・手で並べた順のまま・後ろに
    assert b.p.state(lid)['list']['changes'] == 1            # 作り直すと 5 が入る
    b.p.add(lid, refs(['B7']), now=T0 + 6)
    assert b.now(lid) == [0, 1, 6]
    b.p.order(lid, None)
    assert b.now(lid) == [1, 0, 6] and not b.p.state(lid)['list']['manualOrder']


def test_removing_a_song_fills_the_place(b):
    b.maps(5)
    lid = b.list(5, size=3)
    assert b.now(lid) == [0, 1, 2]
    b.p.remove(lid, b.song(lid, 1), T0 + 5)
    assert b.now(lid) == [0, 2, 3] and len(b.p.state(lid)['songs']) == 4
    assert err(b.p.remove, lid, 12345) == 'no-song' and err(b.p.remove, lid, '1') == 'no-song' and err(b.p.remove, lid, True) == 'no-song'
    other = b.list(name='別', ids=['B4'])
    assert err(b.p.remove, lid, b.song(other, 4)) == 'no-song'   # ほかのリストの曲は触れない


def test_order_needs_exactly_the_songs(b):
    b.maps(4)
    lid = b.list(4, size=3)
    ids = [x['song'] for x in b.p.state(lid)['items']]
    b.p.order(lid, ids[::-1])
    assert b.now(lid) == [2, 1, 0]
    for bad in (ids[:2], ids + [ids[0]], ids[:2] + [999], [str(i) for i in ids], 'x', [True] + ids[1:]):
        assert err(b.p.order, lid, bad) == 'bad-request'
    assert b.now(lid) == [2, 1, 0]


def test_songs_ranked_on_either_site(b):
    b.map(0), b.map(0, 'ss', stars=6.5)                      # 両方でランク
    b.map(1, 'ss', stars=7.5)                                # ScoreSaber だけ
    b.map(2), b.map(2, 'ss', status=None)                    # BeatLeader だけでランク
    b.score('S0', T0 - 3 * DAY, 0.91), b.score('B0', T0 - 5 * DAY, 0.93), b.score('S1', T0 - 8 * DAY, 0.88)
    lid = b.new('両方')
    assert b.p.add(lid, refs(['S0', 'B0', 'S1', 'B2']), now=T0) == {'added': 3, 'already': 0}   # S0 と B0 は同じ曲
    s = {x['name']: x for x in b.p.state(lid)['songs']}
    assert (s['曲0']['source'], s['曲0']['id'], s['曲0']['stars']) == ('bl', 'B0', 5.0)
    assert (s['曲0']['bestSource'], s['曲0']['best'], s['曲0']['last']) == ('bl', 0.93, T0 - 3 * DAY)   # 最後に遊んだのは新しい方
    assert (s['曲1']['source'], s['曲1']['id'], s['曲1']['stars'], s['曲1']['bestSource'], s['曲1']['best']) == ('ss', 'S1', 7.5, 'ss', 0.88)
    assert s['曲2']['source'] == 'bl' and s['曲2']['best'] is None and s['曲2']['last'] is None
    assert b.now(lid) == [2, 1, 0]
    b.use_ss = False                                         # ScoreSaber の DB が無くても、曲は残り名前も出る
    s = {x['name']: x for x in b.p.state(lid)['songs']}
    assert s['曲1']['source'] is None and s['曲1']['stars'] is None and s['曲1']['id'] is None and s['曲1']['notes'] == 500


def test_ss_player_removed_is_not_counted(b):
    b.map(0), b.map(0, 'ss')
    b.score('S0', T0 - DAY)
    lid = b.list(1)
    assert b.p.state(lid)['songs'][0]['last'] == T0 - DAY
    b.s.update({'ss_player_id': ''})
    x = b.p.state(lid)['songs'][0]
    assert x['last'] is None and x['best'] is None and x['stars'] == 5.0


def test_difficulties_are_separate_songs(b):
    b.map(0), b.map(0, diff='Expert'), b.map(0, mode='OneSaber')
    lid = b.new('難易度')
    b.p.save(lid, {'diffs': 'all'})
    assert b.p.add(lid, refs(['B0', 'B0ExpertStandard', 'B0ExpertPlusOneSaber']), now=T0)['added'] == 3
    row, items, _ = b.p.export(lid)
    assert [(x['mode'], x['difficulty']) for x in items] == [('Standard', 'ExpertPlus'), ('Standard', 'Expert'), ('OneSaber', 'ExpertPlus')]


# ---- 同じ曲は1つの難易度だけ ----

def keys(b, lid):
    """今回のプレイリストの [(曲, 難易度)]"""
    st = b.p.state(lid)
    by = {s['song']: (int(s['name'][1:]), s['difficulty']) for s in st['songs']}
    return [by[x['song']] for x in st['items']]


def num(b, lid, i, diff):
    return next(s['song'] for s in b.p.state(lid)['songs'] if s['name'] == '曲%d' % i and s['difficulty'] == diff)


def diffs(b, n):
    """曲 0〜n-1 の ExpertPlus・Expert・Hard の譜面 → 譜面の ID（曲の順・難しい順）"""
    return [b.map(i, diff=d) for i in range(n) for d in ('ExpertPlus', 'Expert', 'Hard')]


def test_one_difficulty_per_song(b):
    ids = diffs(b, 3)
    lid = b.list(ids=ids, size=5)
    assert b.p.get(lid)['diffs'] == 'one'
    assert keys(b, lid) == [(0, 'ExpertPlus'), (1, 'ExpertPlus'), (2, 'ExpertPlus')]   # 順番で先に来た難易度（同じなら先に入れた物）。足りなくても同じ曲は足さない
    b.score('B0', T0 - DAY)                                  # 曲ごとに数える: 遊んだ曲は後ろへ回り、番が来た時はまだの難易度になる
    st = b.p.state(lid)
    assert st['list']['changes'] == 1
    b.p.rebuild(lid, T0 + 5)
    assert keys(b, lid) == [(1, 'ExpertPlus'), (2, 'ExpertPlus'), (0, 'Expert')]
    b.p.save(lid, {'diffs': 'all'}, T0 + 10)               # オフ: 作り直して、同じ曲の違う難易度も入る
    assert keys(b, lid) == [(0, 'Expert'), (0, 'Hard'), (1, 'ExpertPlus'), (1, 'Expert'), (1, 'Hard')] and b.p.state(lid)['list']['madeAt'] == T0 + 10
    b.p.save(lid, {'diffs': 'one'}, T0 + 20)
    assert len(keys(b, lid)) == 3
    for bad in (1, 'on', None, True, ['one']):
        assert err(b.p.save, lid, {'diffs': bad}) == 'bad-request'


def test_stale_counts_by_song_only_when_one_difficulty(b):
    ids = diffs(b, 3)
    lid = b.list(ids=ids, size=2)
    b.score('B0', T0 - DAY)                                  # 曲0 の ExpertPlus を遊んだ
    b.p.rebuild(lid, T0)
    assert keys(b, lid) == [(1, 'ExpertPlus'), (2, 'ExpertPlus')]   # 次の回に、同じ曲の Expert は来ない
    b.p.save(lid, {'diffs': 'all'}, T0 + 1)                # 難易度ごとに数える時は、まだの難易度が先
    assert keys(b, lid) == [(0, 'Expert'), (0, 'Hard')]


def test_one_difficulty_in_gain_and_mix(b):
    ids = diffs(b, 4)
    for i in range(4):                                       # Expert が一番伸びそう
        for d, g in (('ExpertPlus', 1), ('Expert', 5), ('Hard', 3)):
            b.gain(i, g + (10 - i) / 100, difficulty=d)
    lid = b.list(ids=ids, size=3, pick='gain')
    assert keys(b, lid) == [(0, 'Expert'), (1, 'Expert'), (2, 'Expert')]
    b.p.save(lid, {'pick': 'mix', 'size': 4}, T0)            # 2曲は伸びそうな順・残りはしばらく遊んでいない順（もう選んだ曲は飛ばす）
    assert keys(b, lid) == [(0, 'Expert'), (1, 'Expert'), (2, 'ExpertPlus'), (3, 'ExpertPlus')]


def test_always_wins_over_one_difficulty(b):
    lid = b.list(ids=diffs(b, 3), size=3)
    b.p.always(lid, num(b, lid, 1, 'Hard'), True)            # 印を付けた難易度が入り、同じ曲の印の無い難易度は抜ける
    assert keys(b, lid) == [(1, 'Hard'), (0, 'ExpertPlus'), (2, 'ExpertPlus')]
    b.p.always(lid, num(b, lid, 1, 'Expert'), True)          # 同じ曲に2つ付ければ両方
    assert keys(b, lid)[:2] == [(1, 'Hard'), (1, 'Expert')] and len(keys(b, lid)) == 3
    b.p.rebuild(lid, T0)
    assert keys(b, lid) == [(1, 'Expert'), (1, 'Hard'), (0, 'ExpertPlus')]
    b.p.always(lid, num(b, lid, 1, 'Hard'), False)           # 1つ外すと、印のある方だけ
    assert keys(b, lid) == [(1, 'Expert'), (0, 'ExpertPlus'), (2, 'ExpertPlus')]


def test_adding_and_skipping_with_one_difficulty(b):
    lid = b.list(ids=diffs(b, 4), size=2)
    assert keys(b, lid) == [(0, 'ExpertPlus'), (1, 'ExpertPlus')]
    b.p.skip(lid, num(b, lid, 0, 'ExpertPlus'), T0 + 10)     # 同じ曲の違う難易度ではなく、次の曲が入る
    assert keys(b, lid) == [(1, 'ExpertPlus'), (2, 'ExpertPlus')] and b.p.state(lid)['list']['skipped'] == 1
    b.p.rebuild(lid, T0 + 20)                                # 作り直しても、曲ごと一番後ろ
    assert keys(b, lid) == [(1, 'ExpertPlus'), (2, 'ExpertPlus')]
    b.p.skip(lid, num(b, lid, 1, 'ExpertPlus'), T0 + 30)
    b.p.unskip(lid, T0 + 40)
    assert keys(b, lid) == [(1, 'ExpertPlus'), (2, 'ExpertPlus')]
    b.p.remove(lid, num(b, lid, 1, 'ExpertPlus'))            # 集めた曲から外すのは1つの難易度だけ（空いた所に、残りの難易度も入る）
    assert keys(b, lid) == [(2, 'ExpertPlus'), (1, 'Expert')]
    b.map(4), b.map(4, diff='Expert')
    b.p.save(lid, {'size': 6}, T0 + 50)
    b.p.add(lid, refs(['B4ExpertStandard', 'B4']), now=T0 + 60)
    assert [k for k in keys(b, lid) if k[0] == 4] == [(4, 'Expert')]


# ---- 外した曲を元に戻す ----

def test_undo_puts_everything_back(b):
    b.maps(6)
    lid = b.list(6, size=3)
    b.p.always(lid, b.song(lid, 1), True, T0)
    b.p.order(lid, [b.song(lid, i) for i in (2, 1, 0)] if 2 in b.now(lid) else None)
    before = b.p.state(lid)
    for i in (1, 0, 5):                                      # 毎回必ず入れる曲・今回のプレイリストの曲・入っていない曲
        s = b.song(lid, i)
        b.p.remove(lid, s, T0 + 5)
        assert len(b.p.state(lid)['songs']) == 5
        b.p.undo(lid, s, T0 + 9)
        assert b.p.state(lid) == before, i                   # 番号・入れた順・印・今回のプレイリストの場所と「入れた時」の記録も
    assert err(b.p.undo, lid, b.song(lid, 1)) == 'no-undo'   # もう戻した
    for bad in (None, 'x', 99, True):
        assert err(b.p.undo, lid, bad) == 'no-undo'


def test_undo_several_and_after_changes(b):
    b.maps(8)
    lid = b.list(8, size=3)
    a = b.p.state(lid)
    s = {i: b.song(lid, i) for i in range(8)}
    for i in (0, 1, 2):
        b.p.remove(lid, s[i], T0 + 1)
    assert b.now(lid) == [3, 4, 5]
    for i in (2, 1, 0):
        b.p.undo(lid, s[i])
    assert b.p.state(lid) == a
    b.p.remove(lid, s[0], T0 + 2)
    b.p.rebuild(lid, T0 + 100)                               # 外した後に作り直した: 集めた曲に戻すだけ（今回のプレイリストは作り直した物のまま）
    b.p.undo(lid, s[0])
    assert b.now(lid) == [1, 2, 3] and [x['name'] for x in b.p.state(lid)['songs']][0] == '曲0' and b.p.state(lid)['list']['changes'] == 1
    b.p.rebuild(lid, T0 + 200)
    b.p.remove(lid, s[0], T0 + 201)
    b.p.add(lid, refs(['B0']), now=T0 + 202)                 # 外した後に入れ直した: 二重にしない
    b.p.undo(lid, s[0])
    assert sorted(x['name'] for x in b.p.state(lid)['songs']) == ['曲%d' % i for i in range(8)]


def test_undo_with_one_difficulty_and_marks(b):
    lid = b.list(ids=diffs(b, 2), size=3)
    a = b.p.state(lid)
    s = num(b, lid, 0, 'ExpertPlus')
    b.p.remove(lid, s)
    assert keys(b, lid) == [(1, 'ExpertPlus'), (0, 'Expert')]
    b.p.undo(lid, s)
    assert b.p.state(lid) == a                               # 代わりに入った違う難易度が抜ける
    b.p.skip(lid, s, T0 + 10)                                # 「今回は外す」の印も戻る
    a = b.p.state(lid)
    b.p.remove(lid, s)
    b.p.undo(lid, s)
    assert b.p.state(lid) == a and b.p.state(lid)['list']['skipped'] == 1


def test_undo_limits(b, monkeypatch):
    monkeypatch.setattr(practice, 'MAX_UNDO', 2)
    b.maps(5)
    lid = b.list(5)
    s = [b.song(lid, i) for i in range(5)]
    for x in s[:3]:
        b.p.remove(lid, x)
    assert err(b.p.undo, lid, s[0]) == 'no-undo'             # 覚えておくのは新しい方から
    monkeypatch.setattr(practice, 'MAX_SONGS', 2)
    assert err(b.p.undo, lid, s[1]) == 'too-many-songs'
    monkeypatch.setattr(practice, 'MAX_SONGS', 500)
    b.p.undo(lid, s[1])                                      # だめだった時も、後でやり直せる
    b.p.archive(lid)
    assert err(b.p.undo, lid, s[2]) == 'no-list'


# ---- ランク外の曲 ----

def loose(b, lid, *nums, diff='ExpertPlus'):
    """手元に譜面の無い（ランク外の）曲 nums を入れる"""
    b.p.put(lid, {(h(i), 'Standard', diff): {'song_name': '曲%d' % i, 'mapper': 'M', 'duration': 100, 'notes': 400, 'nps': 4.0, 'njs': 16, 'bpm': 170} for i in nums}, 'x', T0)


def rec(at=None, acc=0.9, last=None):
    return {'score_id': 7, 'acc': acc, 'timeset': at, 'last_try_time': last, 'play_count': 3, 'modifiers': 'SF', 'full_combo': 0, 'missed_notes': 4, 'bad_cuts': 1}


def key(i, diff='ExpertPlus'):
    return h(i), 'Standard', diff


def test_unranked_songs_use_the_asked_record(b):
    b.maps(2)
    lid = b.list(2)
    loose(b, lid, 10, 11)
    s = {x['name']: x for x in b.p.state(lid)['songs']}
    assert (s['曲10']['ranked'], s['曲10']['unasked'], s['曲10']['stars'], s['曲10']['est'], s['曲10']['last']) == (False, True, None, None, None)
    assert s['曲0']['ranked'] and not s['曲0']['unasked'] and s['曲10']['nps'] == 4.0
    b.p.save_record(ME, key(10), rec(T0 - 9 * DAY, 0.91, T0 - DAY), T0 + 5)
    b.p.save_record(ME, key(11), None, T0 + 5)               # スコアが無い
    s = {x['name']: x for x in b.p.state(lid)['songs']}
    x = s['曲10']
    assert (x['best'], x['bestAt'], x['bestSource'], x['last'], x['miss'], x['fc'], x['mods'], x['unasked'], x['ranked']) == (
        0.91, T0 - 9 * DAY, 'bl', T0 - DAY, 5, False, 'SF', False, False)
    assert s['曲11']['best'] is None and not s['曲11']['unasked'] and s['曲11']['last'] is None
    b.p.rebuild(lid, T0 + 10)
    assert b.now(lid) == [0, 1, 11, 10]                      # しばらく遊んでいない順にも効く
    b.s.update({'player_id': '999'})                         # 記録は人ごと
    assert {x['name']: x for x in b.p.state(lid)['songs']}['曲10']['best'] is None


def test_unranked_result_marks(b):
    lid = b.new('ランク外')
    loose(b, lid, 0, 1, 2, 3, 4)
    b.p.save_record(ME, key(0), rec(T0 - DAY, 0.90), T0 - 1)       # 0 は入れる前に聞いてある
    b.p.save_record(ME, key(1), None, T0 - 1)                      # 1 は前に聞いて、スコアが無かった
    b.p.rebuild(lid, T0)
    marks = lambda: {n['name']: (x['mark'], x['diff'] and round(x['diff'], 4)) for st in [b.p.state(lid)] for x in st['items'] for n in st['songs'] if n['song'] == x['song']}
    assert set(marks().values()) == {(None, None)}
    b.p.save_record(ME, key(0), rec(T0 + 50, 0.93), T0 + 100)
    b.p.save_record(ME, key(1), rec(T0 + 50, 0.80), T0 + 100)
    b.p.save_record(ME, key(2), rec(T0 + 50, 0.80), T0 + 100)      # 初めて聞いた時にはもう出していた: 前の自己ベストを知らない
    b.p.save_record(ME, key(3), rec(T0 - 5 * DAY, 0.80, T0 + 50), T0 + 100)   # 前からの自己ベスト・遊んだが伸びていない
    assert marks() == {'曲0': ('improved', 0.03), '曲1': ('firstClear', None), '曲2': ('newBest', None), '曲3': ('played', None), '曲4': (None, None)}
    b.p.save_record(ME, key(3), rec(T0 + 200, 0.85), T0 + 300)     # 初めて聞いた時に分かった自己ベストと比べる
    b.p.save_record(ME, key(4), None, T0 + 300)
    b.p.save_record(ME, key(4), rec(T0 + 400, 0.7), T0 + 500)
    assert marks()['曲3'] == ('improved', 0.05) and marks()['曲4'] == ('firstClear', None)
    row, items, r = b.p.export(lid)
    assert [x.get('unknown') for x in r['items']] == [None] * 5
    loose(b, lid, 5)
    assert b.p.export(lid)[2]['items'][-1]['unknown'] is True      # 後で比べる時に、前の自己ベストを知らないと分かる


def test_song_ranked_later_or_dropped_from_ranked(b):
    lid = b.new('x')
    loose(b, lid, 0, 1)
    b.p.save_record(ME, key(0), rec(T0 - 5, 0.8), T0)
    b.p.save_record(ME, key(1), rec(T0 + 5, 0.8), T0)
    b.map(0), b.map(1, status=None)                          # 0 はランク入り・1 はランクから外れた（手元の譜面は残る）
    s = {x['name']: x for x in b.p.state(lid)['songs']}
    assert s['曲0']['ranked'] and s['曲0']['best'] == 0.8 and s['曲0']['stars'] == 5.0   # 自分のスコアをまだ取り直していなければ、聞いた記録
    b.score('B0', T0 - 20, 0.7), b.score('B1', T0 - 20, 0.7)
    s = {x['name']: x for x in b.p.state(lid)['songs']}
    assert s['曲0']['best'] == 0.7 and s['曲1']['best'] == 0.8 and not s['曲1']['ranked'] and s['曲1']['stars'] is None


def test_which_songs_are_asked(b, monkeypatch):
    b.maps(2)
    b.map(2, 'ss')                                           # ScoreSaber だけでランク
    a = b.list(2, size=3)
    assert b.p.to_ask() == []                                # ランク外の曲が無ければ聞かない
    b.p.add(a, refs(['S2']), now=T0)
    assert b.p.to_ask() == []
    b.s.update({'ss_player_id': ''})                         # ScoreSaber の記録を取っていない人には、BeatLeader に聞く
    assert b.p.to_ask() == [key(2)]
    b.s.update({'ss_player_id': SS_ME})
    c = b.new('ランク外')
    b.p.save(c, {'size': 2})
    loose(b, c, 10, 11, 12)
    loose(b, c, 10, diff='Hard')
    assert b.p.to_ask() == [key(10), key(11)]                # 今回のプレイリストにある曲だけ
    _, _, r = b.p.export(c)
    b.p.record(c, r, 'write', 'x', T0)
    b.p.skip(c, b.song(c, 10), T0 + 5)
    assert sorted(b.p.to_ask()) == sorted([key(10), key(11), key(12)])   # 最後に出力した中身にある曲も
    b.p.remove(c, b.song(c, 11))
    assert key(11) in b.p.to_ask()                           # 出力した後に集めた曲から外しても、ゲームには入っている
    d = b.new('もう1つ')
    loose(b, d, 12)
    assert len(b.p.to_ask()) == 3                            # ほかのリストと同じ曲は1回
    b.p.save_record(ME, key(12), None, T0 + 9)
    monkeypatch.setattr(practice, 'MAX_ASK', 2)
    assert key(12) not in b.p.to_ask() and len(b.p.to_ask()) == 2   # 上限を超えたら、前に聞いたのが古い曲から
    b.p.archive(c), b.p.archive(d)
    assert b.p.to_ask() == []                                # しまったリストの分は聞かない


# ---- 作った後に遊んだか ----

def test_result_marks(b):
    for i in range(5):
        b.map(i)
    b.map(5, 'ss')
    b.score('B0', T0 - 9 * DAY, 0.90), b.score('B1', T0 - 9 * DAY, 0.90), b.score('S5', T0 - 9 * DAY, 0.80)
    lid = b.list(ids=['B0', 'B1', 'B2', 'B3', 'B4', 'S5'], size=6)
    b.score('B0', T0 + 100, 0.92), b.score('B1', T0 - 9 * DAY, 0.90, last=T0 + 100), b.score('B2', T0 + 100, 0.85), b.attempt('B3', T0 + 100)
    b.score('S5', T0 + 100, 0.83)
    st = b.p.state(lid)
    name = {s['song']: s['name'] for s in st['songs']}
    got = {name[x['song']]: (x['mark'], x['diff'] and round(x['diff'], 4)) for x in st['items']}
    assert got == {'曲0': ('improved', 0.02), '曲1': ('played', None), '曲2': ('firstClear', None), '曲3': ('played', None), '曲4': (None, None),
                   '曲5': ('improved', 0.03)}
    b.p.rebuild(lid, T0 + DAY)                               # 作り直すと印は消える（その時からの結果にする）
    assert all(x['mark'] is None for x in b.p.state(lid)['items'])


# ---- リスト ----

def test_lists_names_order_archive_and_delete(b):
    b.maps(3)
    a, c = b.list(2, '  一軍  '), b.list(3, '練習')
    assert [(x['id'], x['name'], x['songs'], x['size'], x['pick']) for x in b.p.lists()] == [(a, '一軍', 2, 10, 'stale'), (c, '練習', 3, 10, 'stale')]
    b.p.reorder([c, a])
    assert [x['id'] for x in b.p.lists()] == [c, a]
    for bad in ([a], [a, a], [a, c, 99], ['1', '2'], None, [True, c]):
        assert err(b.p.reorder, bad) == 'bad-request'
    b.p.save(a, {'name': '二軍', 'title': ' 本気 '})
    assert b.p.state(a)['list']['name'] == '二軍' and b.p.state(a)['list']['gameTitle'] == '[MY] 本気'
    b.p.save(a, {'title': ''})
    assert b.p.state(a)['list']['gameTitle'] == '[MY] 二軍'  # 空ならリストの名前
    before = b.p.state(a)
    b.p.archive(a, T0)
    assert [x['id'] for x in b.p.lists()] == [c] and [(x['id'], x['archivedAt'], x['songs']) for x in b.p.lists(True)] == [(a, T0, 2)]
    assert err(b.p.state, a) == 'no-list' and err(b.p.archive, a) == 'no-list' and err(b.p.restore, c) == 'no-list'
    b.p.restore(a)
    assert [x['id'] for x in b.p.lists()] == [c, a] and b.p.state(a) == before   # 曲も今回のプレイリストもそのまま
    b.p.archive(a)
    b.p.delete(a)                                            # アーカイブした物も消せる
    b.p.delete(c)
    assert b.p.lists() + b.p.lists(True) == []
    for t in ('practice_songs', 'practice_current'):
        assert b.st.q('SELECT * FROM %s' % t) == []
    assert b.p.create('次') > c                              # 番号は使い回さない


def test_bad_input(b):
    b.maps(1)
    lid = b.list(1)
    for bad in ('', '   ', 'あ' * 31, 'a\nb', None, 5):
        assert err(b.p.create, bad) == 'bad-name' and err(b.p.save, lid, {'name': bad}) == 'bad-name'
    for bad in ({'size': 0}, {'size': 51}, {'size': '5'}, {'size': True}, {'title': 'a\tb'}, {'title': 'あ' * 61}):
        assert err(b.p.save, lid, bad) == 'bad-value'
    for bad in ({'pick': 'x'}, {'pick': None}, {'title': None}, {'filename': 'x.bplist'}, {}, None, {'size': 5, 'position': 1}):
        assert err(b.p.save, lid, bad) == 'bad-request'
    assert b.p.get(lid)['size'] == 10
    for bad in (None, '1', 0, 99, True, [lid]):
        assert err(b.p.state, bad) == 'no-list' and err(b.p.rebuild, bad) == 'no-list' and err(b.p.add, bad, refs(['B0'])) == 'no-list'
    for bad in ([('bl', 'B9')], [('ss', 'B0')], [('x', 'B0')], [(None, None)], [('bl', ['B0'])], [(['bl'], 'B0')], []):
        assert err(b.p.add, lid, bad) == 'bad-request'
    with b.st.tx():   # hash の分からない譜面は入れない（書き出せない）
        b.st.conn.execute("INSERT INTO leaderboards(leaderboard_id, hash, difficulty, mode, status) VALUES('BX', NULL, 'Expert', 'Standard', 3)")
    assert err(b.p.add, lid, [('bl', 'BX')]) == 'bad-request'
    assert err(b.p.always, lid, b.song(lid, 0), 1) == 'bad-request'


def test_limits(b, monkeypatch):
    monkeypatch.setattr(practice, 'MAX_LISTS', 2)
    monkeypatch.setattr(practice, 'MAX_ARCHIVED', 1)
    monkeypatch.setattr(practice, 'MAX_SONGS', 3)
    b.maps(5)
    a, c = b.list(2, 'A'), b.list(0, 'C')
    assert err(b.p.create, 'D') == 'too-many-lists'
    b.p.archive(c)
    d = b.new('D')
    assert err(b.p.archive, d) == 'too-many-archived' and err(b.p.restore, c) == 'too-many-lists'
    assert err(b.p.add, a, refs(['B2', 'B3'])) == 'too-many-songs' and len(b.p.state(a)['songs']) == 2   # 1曲も入れない
    assert b.p.add(a, refs(['B0', 'B2']))['added'] == 1
    b.p.add(d, refs(['B3']))
    assert err(b.p.send, d, b.song(d, 3), a, True) == 'too-many-songs' and b.now(d) == [3]   # 移せなければ元のまま


def test_move_and_copy(b):
    b.maps(4)
    a, c = b.list(3, 'A', size=2), b.list(0, 'C')
    b.p.always(a, b.song(a, 0), True)
    assert b.p.send(a, b.song(a, 0), c, False, T0) == {'added': 1, 'already': 0}   # 写す
    assert b.now(a) == [0, 1] and b.now(c) == [0] and not b.p.state(c)['songs'][0]['always']   # 印はリストごと
    assert b.p.send(a, b.song(a, 1), c, True, T0)['added'] == 1                    # 移す
    assert b.now(a) == [0, 2] and sorted(b.now(c)) == [0, 1]
    assert b.p.send(a, b.song(a, 0), c, True) == {'added': 0, 'already': 1}        # もう入っている所へ移す＝元から外れるだけ
    assert b.now(a) == [2] and len(b.p.state(c)['songs']) == 2
    assert err(b.p.send, a, b.song(a, 2), a, False) == 'bad-request' and err(b.p.send, a, b.song(a, 2), 99, False) == 'no-list'
    w = b.p.where('bl', 'B1')
    assert w == {'song': {'song': '曲1', 'difficulty': 'ExpertPlus', 'mode': 'Standard'},
                 'lists': [{'id': a, 'name': 'A', 'songs': 1, 'whole': False, 'has': False}, {'id': c, 'name': 'C', 'songs': 2, 'whole': False, 'has': True}]}
    assert [x['id'] for x in b.p.song_where(a, b.song(a, 2))['lists']] == [c]


def test_broken_current_is_rebuilt(b):
    b.maps(3)
    lid = b.list(3)
    with b.st.tx():
        b.st.conn.execute("UPDATE practice_current SET payload='{oops'")
    assert b.now(lid) == [0, 1, 2]


# ---- プレイリストの画像 ----

def covers(b):
    d = b.s.cover_dir
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def test_cover_put_change_and_back(b):
    a, c = b.new('A'), b.p.create('C')
    assert b.p.cover_path(a) is None and covers(b) == []     # 初めはアプリのアイコン
    b.p.set_cover(a, b'one', 'png')
    b.p.set_cover(c, b'two', 'png')
    assert os.path.basename(b.p.cover_path(a)) == 'my-%d.png' % a and read(b.p.cover_path(a)) == b'one'
    b.p.set_cover(a, b'three', 'jpg')                        # 種類が変わったら前のファイルは消す
    assert read(b.p.cover_path(a)) == b'three' and covers(b) == sorted(['my-%d.jpg' % a, 'my-%d.png' % c])
    b.p.set_cover(a, None, 'png')
    assert b.p.cover_path(a) is None and covers(b) == ['my-%d.png' % c] and read(b.p.cover_path(c)) == b'two'
    assert err(b.p.set_cover, a, b'x', 'svg') == 'bad-image' and err(b.p.set_cover, 99, b'x', 'png') == 'no-list'
    assert covers(b) == ['my-%d.png' % c]


def test_cover_stays_in_the_archive_and_goes_with_the_list(b):
    a, c = b.new('A'), b.p.create('C')
    b.p.set_cover(a, b'one', 'png')
    b.p.set_cover(c, b'two', 'jpg')
    b.p.archive(a)
    assert err(b.p.set_cover, a, b'x', 'png') == 'no-list'   # しまっている間は変えられない（ほかの操作と同じ）
    assert read(b.p.cover_path(a)) == b'one'
    b.p.restore(a)
    assert read(b.p.cover_path(a)) == b'one'
    b.p.delete(c)
    assert covers(b) == ['my-%d.png' % a]
    b.p.archive(a)
    b.p.delete(a)
    assert covers(b) == []


def test_broken_cover_is_the_app_icon(b):
    a, c = b.new('A'), b.p.create('C')
    b.p.set_cover(a, b'one', 'png')
    b.p.set_cover(c, b'two', 'png')
    with open(os.path.join(b.s.cover_dir, 'p1.png'), 'wb') as f:
        f.write(b'set')
    for bad in ('my-%d.png' % c, 'p1.png', '../settings.json', 'my-%d.gif' % a, 'my-0%d.png' % a, '', 5, b'my-%d.png' % a):
        with b.st.tx():
            b.st.conn.execute('UPDATE practice_lists SET cover=? WHERE list_id=?', (bad, a))
        assert b.p.cover_path(a) is None, bad
    b.p.set_cover(a, b'three', 'png')                        # 選び直せば直る。ほかの物のファイルには触らない
    assert read(b.p.cover_path(a)) == b'three' and covers(b) == sorted(['my-%d.png' % a, 'my-%d.png' % c, 'p1.png'])
    os.remove(b.p.cover_path(a))                             # ファイルだけ無くなった
    assert b.p.cover_path(a) is None
    b.p.delete(a)
    assert covers(b) == sorted(['my-%d.png' % c, 'p1.png'])


# ---- 出力 ----

def test_file_name_avoids_the_sets(b):
    first = b.new('A')
    assert b.p.get(first)['filename'] == 'blnext-my-%d.bplist' % first and b.p.files() == {'blnext-my-%d.bplist' % first}
    # 使っているセット・アーカイブしたセット・消したセット（出力の記録だけが残る）が同じ名前を使っていた
    b.s.update({'output_filename': 'BLNEXT-my-%d.bplist' % (first + 1)})
    old = b.s.add_preset('しまう')
    b.s.update({'output_filename': 'blnext-my-%d.bplist' % (first + 2)}, preset=old)
    b.s.archive_preset(old, T0)
    with b.sst.tx():
        b.sst.conn.execute("INSERT INTO exports VALUES(1, 1, 'BSManager: blnext-my-%d.bplist', 'oneclick')" % (first + 3))
    with b.st.tx():
        b.st.conn.execute("INSERT INTO exports VALUES(1, 1, ?, 'write')", ('D:\\BS\\Playlists\\blnext-my-%d.bplist' % (first + 4),))
    for i in range(1, 5):
        assert b.p.get(b.p.create('B'))['filename'] == 'blnext-my-%d-2.bplist' % (first + i)


def test_export_and_record(b):
    b.maps(4)
    b.score('B0', T0 - DAY, 0.9)
    b.gain(1, 1.5)
    lid = b.list(4, size=3)
    row, items, rec = b.p.export(lid)
    assert [x['song'] for x in items] == ['曲1', '曲2', '曲3'] and items[0]['hash'] == h(1) and row['id'] == lid
    assert b.p.state(lid)['lastExport'] is None
    b.p.record(lid, rec, 'oneclick', 'BSManager: x.bplist', T0 + 5)
    assert b.p.state(lid)['lastExport'] == {'at': T0 + 5, 'method': 'oneclick', 'app': 'BSManager', 'changed': 0}
    saved = json.loads(b.st.q1('SELECT payload FROM practice_exports')['payload'])
    assert saved['items'][0]['gain'] == 1.5 and saved['items'][0]['best'] == {} and saved['pick'] == 'stale' and saved['name'] == '課題'
    b.p.skip(lid, b.song(lid, 1), T0 + 10)
    assert b.p.state(lid)['lastExport']['changed'] == 1
    empty = b.new('空')
    assert err(b.p.export, empty) == 'nothing-to-export' and b.p.state(empty)['items'] == [] and b.p.state(empty)['songs'] == []
    b.p.delete(lid)                                          # 消しても出力の記録は残す
    assert b.st.q1('SELECT COUNT(*) AS n FROM practice_exports')['n'] == 1


def test_game_title_mark():
    assert sources.game_title('本気', sources.MY) == '[MY] 本気' and sources.game_title('[my] 本気', 'my') == '[MY] 本気'
    assert sources.MY not in sources.SOURCES and sources.of({'source': 'my'}) == 'bl'   # データの取り先ではない


# ---- 前の版の DB から ----

def test_migration_from_v7_keeps_everything(tmp_path):
    p = str(tmp_path / 'v7.db')
    c = sqlite3.connect(p, isolation_level=None)
    for i in range(7):
        for stmt in db._split_sql(db.MIGRATIONS[i]):
            c.execute(stmt)
    c.execute("INSERT INTO meta(key, value) VALUES('schema_version', '7')")
    c.execute("INSERT INTO meta(key, value) VALUES('last_run_at', '100')")
    c.execute("INSERT INTO leaderboards(leaderboard_id, stars) VALUES('L1', 5.0)")
    c.execute("INSERT INTO rec_lists(preset, made_at, payload) VALUES('p1', 5, '{}')")
    c.execute("INSERT INTO exports(run_id, exported_at, path, method) VALUES(1, 100, 'x.bplist', 'write')")
    c.close()
    st = Store(p)
    assert st.meta('schema_version') == str(len(db.MIGRATIONS)) and st.meta('last_run_at') == '100'
    assert st.q('SELECT leaderboard_id, stars FROM leaderboards') == [{'leaderboard_id': 'L1', 'stars': 5.0}]
    assert len(st.q('SELECT * FROM rec_lists')) == 1 and len(st.q('SELECT * FROM exports')) == 1
    for t in ('practice_lists', 'practice_songs', 'practice_current', 'practice_exports', 'practice_scores', 'beatsaver_maps'):
        assert st.q('SELECT * FROM %s' % t) == []
    st.close()
    Store(p).close()   # 開き直しても当て直さない


def test_migration_from_v8_keeps_the_lists(tmp_path):
    """画像の列（移行 9）の前の DB: リスト・曲・今回のプレイリスト・出力の記録はそのまま、画像はアプリのアイコン"""
    p = str(tmp_path / 'data' / 'blnext.db')
    os.makedirs(os.path.dirname(p))
    c = sqlite3.connect(p, isolation_level=None)
    for i in range(8):
        for stmt in db._split_sql(db.MIGRATIONS[i]):
            c.execute(stmt)
    c.execute("INSERT INTO meta(key, value) VALUES('schema_version', '8')")
    c.execute("INSERT INTO practice_lists VALUES(3, '課題', '本気', 4, 'mix', 'blnext-my-3.bplist', 1, NULL, 100, 0)")
    c.execute("INSERT INTO practice_songs(list_id, hash, mode, difficulty, song_name, always) VALUES(3, ?, 'Standard', 'Expert', '曲1', 1)", (h(1),))
    c.execute("INSERT INTO practice_current VALUES(3, 100, ?)", (json.dumps(
        {'items': [{'song': 1, 'why': 'always', 'n': 0, 'at': 100, 'best': {}}], 'skipped': []}),))
    c.execute("INSERT INTO practice_exports(list_id, exported_at, method, path, payload) VALUES(3, 100, 'write', 'x.bplist', '{}')")
    tables = ('practice_songs', 'practice_current', 'practice_exports')
    c.row_factory = sqlite3.Row
    before = {t: [dict(r) for r in c.execute('SELECT * FROM %s' % t)] for t in ('practice_lists', *tables)}
    c.close()
    x = Box(tmp_path)
    try:
        assert x.st.meta('schema_version') == str(len(db.MIGRATIONS))
        assert {t: x.st.q('SELECT * FROM %s' % t) for t in tables} == {t: before[t] for t in tables}
        assert x.st.q('SELECT * FROM practice_lists') == [{**before['practice_lists'][0], 'cover': None, 'diffs': 'all'}]
        s = x.p.state(3)
        assert s['list']['gameTitle'] == '[MY] 本気' and [i['song'] for i in s['items']] == [1] and x.p.cover_path(3) is None
        x.p.set_cover(3, b'one', 'png')
        assert read(x.p.cover_path(3)) == b'one' and x.p.create('次') == 4   # 番号の続きも同じ
    finally:
        x.st.close()
        x.sst.close()
