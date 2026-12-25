# ScoreSaber に新しいランク譜面が入った時に、変わった分だけ取る所（core/fetch/ss_refresh.py）: 変わった曲だけ取る（_changed_songs・_fetch_songs）・
# 新しい譜面の比較対象のスコアを譜面ごとに埋める（_fill_new_maps）。作り物の ScoreSaber（fakess.py）で、ネットに出ない
import json

import pytest

from core.fetch import scoresaber as ssapi, song_details as sd, ss_refresh
from core.fetch.http import Cancelled, NetError
from fakebl import FakeBL
from fakess import FakeSS
from test_ss_fetch import SS_POOL, T0, at, make as _make, n, no_wait   # noqa: F401（at・no_wait は fixture）

DAY = 86400
LIST = '/api/v2/leaderboards'
WHOLE = 9   # 一覧を全部取る要求の数（40譜面 ÷ 5 と、終わりを確かめる空の1ページ）


@pytest.fixture(autouse=True)
def small_pages(monkeypatch):
    """1ページ 5件にする（一覧が8ページ。100件のままだと 40譜面は 1ページで、いつも「一覧を全部取る方が少ない」になる）"""
    monkeypatch.setattr(ssapi, 'PAGE', 5)


@pytest.fixture
def world(tmp_path, at):
    """1回目の取得（T0）まで済んだ所。publish(etag, **kw) で今の ScoreSaber の譜面の全曲データを出し、run(日) でその日の取得をする"""
    return World(tmp_path, at)


class World:
    def __init__(self, tmp_path, at, prepare=None, **settings):
        self.at, self.t = at, T0
        self.bl, self.fss = FakeBL(), FakeSS()
        if prepare:
            prepare(self.fss)
        self.publish('e0')
        _b, _f, self.st, self.sst, self.s, self.r = _make(tmp_path, bl=self.bl, fss=self.fss, **settings)
        self.run(0)

    def publish(self, etag, **stars):
        self.fss.song_details(self.bl, self.t - 100, etag, ss_stars={k[1:]: v for k, v in stars.items()})

    def run(self, day, seconds=0):
        self.t = T0 + int(day * DAY) + seconds
        self.at(self.t)
        self.fss.calls.clear()
        return self.r.run_sync()

    def next(self, day, etag, **stars):
        """day 日目に、今の譜面の全曲データを出してから取得する"""
        self.t = T0 + int(day * DAY)
        self.publish(etag, **stars)
        return self.run(day)

    def songs(self):
        """1曲ずつ取った曲（ハッシュ）"""
        return [p.split('/')[-1] for p, _ in self.fss.calls if p.startswith('/api/v2/maps/hash/')]

    def filled(self):
        """比較対象のスコアを埋めるために取った譜面とページ"""
        return sorted((p.split('/')[4], q['page']) for p, q in self.fss.calls if p.startswith(LIST + '/'))

    def lists(self):
        return len(self.fss.lists())

    def my_sorts(self):
        """自分のスコアの取り方（1日1回の見張りで★を見る1ページ＝見張りの要求がある回の最初の物は除く）"""
        sorts = [q['sort'] for q in self.fss.calls_to('/%s/scores' % self.fss.self_id)]
        return set(sorts[1:] if self.fss.watches() else sorts)

    def restar(self, **stars):
        """譜面の★を付け直す（_5030=5.5 の形）"""
        new = {k[1:]: v for k, v in stars.items()}
        assert set(new) <= {m[0] for m in self.fss.maps}
        self.fss.maps = [(lb, new.get(lb, st), t) for lb, st, t in self.fss.maps]

    def watched(self):
        """今の ScoreSaber で、見張りの各ページに載る譜面の ID（絞り無し・★7 以下・★7〜10・自分の PP の上位）"""
        c = ssapi.SSClient('t', opener=self.fss)
        pages = [[r['leaderboard_id'] for r in ssapi.newest_ranked(c, lo, hi)[0]] for lo, hi in ss_refresh.WATCH_STARS]
        return pages + [[lb['leaderboard_id'] for _, lb in ssapi.scores_page(c, self.fss.self_id, 1, 'top')[0]]]

    def pool(self):
        """スコアを取った比較対象の人と取り方"""
        return {(p.split('/')[4], q['sort']) for p, q in self.fss.calls
                if p.startswith('/api/v2/players/') and p.endswith('/scores') and self.fss.self_id not in p}

    def lb(self, lb):
        return self.sst.q1('SELECT * FROM leaderboards WHERE leaderboard_id=?', (lb,))

    def left(self):
        return self.sst.meta_json('new_maps')


def codes(p):
    return [w['code'] for w in p['warnings']]


def played_before_rank(fss, lb, t=1690000000):
    """比較対象の人（とそれ以外の人）が、まだランクでない譜面 lb を遊んでいた。モディファイアも混ぜる"""
    mods = {'7011': ['NO'], '7012': ['NA'], '7013': ['PM']}
    for i, p in enumerate(fss.players):
        if p['id'] == fss.self_id or i % 3 == 2:
            continue
        fss.pool_scores.setdefault(p['id'], dict(fss._scores_of(p['id'])))[lb] = {
            'acc': 0.9 + i * 0.001, 'time': t + i, 'mods': mods.get(p['id'], [])}


# ---- 応答の読み方 ----

def test_norm_map_has_the_same_rows_as_the_list():
    # 1曲を引いた応答（difficulty が数字・gameMode と rawDifficulty が外側・曲の情報が親）→ 一覧の1行と同じ行になる。ランクでない難易度も入る
    fss = FakeSS()
    fss.diffs['5050'] = ('5003', 7)
    fss.known.append('5050')
    h = fss.song_hash('5003')
    rows = ssapi.norm_map(fss._song(h))
    assert rows[0] == ssapi.norm_leaderboard(fss._lb('5003')) and rows[0]['hash'] == h and rows[0]['mode'] == 'Standard'
    assert [(r['leaderboard_id'], r['difficulty'], r['status']) for r in rows] == [('5003', 'ExpertPlus', 3), ('5050', 'Expert', None)]


class Answer:
    """決めた応答を返す通信の口"""
    def __init__(self, res):
        self.res = res

    def get(self, path, **params):
        return self.res


def test_unexpected_answers_are_failures():
    # 想定外の形を「ランクの譜面が無い」「スコアが無い」と読まない（ランクから外す・済んだことにするのを防ぐ）
    song = FakeSS()._song(FakeSS().song_hash('5003'))
    h = song['hash'].lower()
    assert len(ssapi.map_leaderboards(Answer(song), h)) == 1
    for bad in ({}, [], {**song, 'leaderboards': []}, {**song, 'leaderboards': None}, {**song, 'hash': 'ff'}, {**song, 'leaderboards': [{'id': None}]}):
        with pytest.raises(NetError) as e:
            ssapi.map_leaderboards(Answer(bad), h)
        assert e.value.code == 'bad-json'
    for bad in ({}, [], {'data': None}):
        with pytest.raises(NetError):
            ssapi.leaderboard_scores(Answer(bad), '5003', 5.0, 'jp', 1)
    assert ssapi.leaderboard_scores(Answer({'data': [], 'metadata': {'totalItems': 0, 'totalPages': 0}}), '5003', 5.0, 'jp', 1) == ([], 0)
    assert ssapi.leaderboard_scores(Answer({'data': [{'id': 1}], 'metadata': {'totalItems': 12}}), '5003', 5.0, 'jp', 1) == ([], 3)


def test_score_rows_are_the_same_from_both_apis():
    # 譜面ごとに取ったスコアの行は、その人のスコアを取った時の行と同じ（モディファイアの精度・曲線に使わないスコアの★も）
    fss = FakeSS()
    for mods in ([], ['NO'], ['PM'], ['NF', 'FS']):
        x = fss._score('5004', {'acc': 0.91, 'time': 1690000000, 'mods': mods})
        flat = {**x['score'], 'player': {'id': '7010', 'country': 'JP'}}
        got, _ = ssapi.leaderboard_scores(Answer({'data': [flat], 'metadata': {'totalPages': 1}}), '5004', fss.stars_of('5004'), 'jp', 1)
        assert got == [('7010', ssapi.norm_score(x)[0])]


# ---- 変わった曲だけ取る ----

def test_new_songs_are_fetched_one_by_one(world):
    # 2曲・3譜面が新しくランクになった: 一覧は取らず、その2曲だけを聞く。自分のスコアは全部取り直す
    w = world
    assert w.lists() == WHOLE and w.songs() == [] and w.left() is None        # 初回は一覧を全部
    w.fss.diffs['5051'] = ('5050', 7)
    for lb in ('5050', '5051', '5060'):
        w.fss.rank(lb, 7.5)
    p = w.next(1, 'e1')
    assert p['warnings'] == [] and w.lists() == 0
    assert w.songs() == sorted([w.fss.song_hash('5050'), w.fss.song_hash('5060')])
    assert n(w.sst, 'SELECT COUNT(*) AS n FROM leaderboards WHERE status=3') == 43
    row = w.lb('5051')
    assert (row['difficulty'], row['stars'], row['status'], row['notes'], row['upload_time']) == ('Expert', 7.5, 3, 600, 1500000000)
    assert w.my_sorts() == {'top'}
    assert w.sst.meta('maps_fetched_at') == str(T0) and w.sst.meta('song_details_etag') == 'e1'   # 全部取った時刻は進めない
    w.next(2, 'e2')                                                       # 次の日は何も変わっていない
    assert w.songs() == [] and w.lists() == 0 and w.filled() == [] and w.my_sorts() == {'recent'}


def test_changed_stars_are_found_from_my_top_scores(world):
    # ★の付け直し: 全曲データには前の枠の★しか無いので、自分の PP の上位1ページの譜面の★で気づき、一覧を全部取る
    w = world
    w.restar(_5030=5.5)              # 自分のスコアが無く、新しい方のページにも無い譜面だけ: 気づかない（30日ごとに一覧を取る時に直る）
    assert not any('5030' in p for p in w.watched())
    w.next(1, 'e1')
    assert w.songs() == [] and w.lists() == 0 and w.my_sorts() == {'recent'} and w.pool() == set() and w.lb('5030')['stars'] == 6.0
    top = [q for q in w.fss.calls_to('/%s/scores' % w.fss.self_id) if q['sort'] == 'top']
    assert [q['page'] for q in top] == ['1']                              # 確かめは1ページだけ
    lid = max(w.fss.my_scores, key=lambda x: w.fss._score(x, w.fss.my_scores[x])['score']['pp'])
    with w.sst.tx():
        w.sst.conn.execute('UPDATE leaderboards SET pp_curve=?', ('[]',))
    w.restar(**{'_' + lid: 6.8})
    assert [lid in p for p in w.watched()] == [False, False, False, True]    # 自分の上位のページにだけある
    w.next(2, 'e2')
    assert w.songs() == [] and w.lists() == WHOLE and w.my_sorts() == {'top'} and w.filled() == []
    assert {r['stars'] for r in w.sst.q('SELECT stars FROM scores WHERE leaderboard_id=?', (lid,))} == {6.8}   # 比較対象のスコアの★も
    assert w.lb('5030')['stars'] == 5.5 and w.lb(lid)['upload_time'] == 1500000000
    gone = {r['leaderboard_id'] for r in w.sst.q('SELECT leaderboard_id FROM leaderboards WHERE pp_curve IS NULL AND status=3')}
    assert gone == {lid, '5030'}                                          # ★が変わった譜面の曲線だけ消える
    w.next(3, 'e3')
    assert w.lists() == 0 and w.sst.meta('maps_gap') is None


def test_the_number_of_ranked_maps_is_watched(world):
    # 全曲データに載らないランク譜面の増減: PPv3 のランク譜面の数が手元と合わなければ一覧を全部取る
    w = world
    w.fss.rank('5050', 7.5)
    p = w.run(1)                                                          # 全曲データは前のまま
    assert p['warnings'] == [] and w.songs() == [] and w.lists() == WHOLE and w.lb('5050')['status'] == 3
    assert w.sst.meta('maps_gap') is None
    w.next(2, 'e2')                                                       # 全曲データが追いついた
    assert w.lists() == 0 and w.songs() == []
    # 取り直しても数が合わない（一覧に出ない譜面がある）: 同じ食い違いで毎日取り直さない。食い違いが変わったらまた取る
    w.fss.maps.append(('5060', 7.5, 1700000000))
    w.fss.hidden.add('5060')
    p = w.run(3)
    assert codes(p) == ['ss-maps-incomplete'] and w.lists() == WHOLE and json.loads(w.sst.meta('maps_gap')) == [42, 41, []]
    p = w.run(4)
    assert p['warnings'] == [] and w.lists() == 0
    w.fss.maps.append(('5061', 7.5, 1700000001))
    w.fss.hidden.add('5061')
    w.run(5)
    assert w.lists() == WHOLE and json.loads(w.sst.meta('maps_gap')) == [43, 41, []]


WATCHES = [{'status': 'RANKED', 'limit': '5', 'page': '1', 'sortBy': 'createdAt', 'sortDirection': 'desc', 'realmId': '2', **band}
           for band in ({}, {'maxStars': '7'}, {'minStars': '7', 'maxStars': '10'})]


@pytest.fixture
def bands(tmp_path, at):
    """見張りの4つのページがどれも重ならない所: 新しい5件（5035〜）は★12、★7〜10 は 5025〜5034（1ページは 5030〜）で、★7 以下の1ページは
    5020〜5024。自分のスコアは 5000〜5019 の物だけ。★12 の 5029 はどのページにも無い"""
    def prepare(fss):
        fss.maps = [(lb, 12.0 if i >= 35 or i == 29 else 8.0 if i >= 25 else st, t) for i, (lb, st, t) in enumerate(fss.maps)]
    w = World(tmp_path, at, prepare)
    pages = w.watched()
    assert [sorted(p) for p in pages[:3]] == [['50%d' % i for i in range(a, a + 5)] for a in (35, 20, 30)]
    assert len(pages[3]) == 5 and set(pages[3]) <= set(w.fss.my_scores)
    return w


@pytest.mark.parametrize('lid,stars', [('5037', 12.4), ('5022', 5.6), ('5032', 8.3)])
def test_changed_stars_are_found_in_each_band(bands, lid, stars):
    # 自分のスコアが無い譜面だけの★の付け直しにも、新しい譜面のページ（絞り無し・★7 以下・★7〜10）のどれかで気づいて、一覧を全部取る
    w = bands
    w.restar(**{'_' + lid: stars})
    assert sum(lid in p for p in w.watched()) == 1 and lid not in w.fss.my_scores
    p = w.next(1, 'e1')
    assert p['warnings'] == [] and w.songs() == [] and w.lists() == WHOLE and w.lb(lid)['stars'] == stars
    assert w.sst.meta('maps_fetched_at') == str(T0 + DAY) and w.sst.meta('maps_gap') is None
    assert w.my_sorts() == {'recent'} and w.pool() == set() and w.filled() == []    # 自分のスコアの無い譜面: スコアは取り直さない
    w.next(2, 'e2')
    assert w.lists() == 0


def test_changed_stars_outside_the_watched_pages_wait_for_the_whole_list(bands):
    # 見張りのどのページにも無い譜面だけの付け直し（帯ごとに1つと、自分の上位でないスコアの譜面）は気づかず、30日ごとの取り直しで直る
    w = bands
    new = {'_5029': 12.5, '_5026': 8.4, '_5000': 3.1}
    old = {k: w.lb(k[1:])['stars'] for k in new}
    w.restar(**new)
    assert '5000' in w.fss.my_scores and not {k[1:] for k in new} & {x for p in w.watched() for x in p}
    w.next(1, 'e1')
    assert w.lists() == 0 and {k: w.lb(k[1:])['stars'] for k in new} == old and w.sst.meta('maps_gap') is None
    w.next(30, 'e30')
    assert w.lists() == WHOLE and {k: w.lb(k[1:])['stars'] for k in new} == new


def test_watch_requests(bands):
    # 見張りの要求: 1日1回の確かめの時だけ、帯ごとに1ページと、自分の上位の1ページ。変化の無い日は、ほかに何も増えない
    w = bands
    w.next(1, 'e1')
    assert w.fss.watches() == w.fss.calls_to(LIST) == WATCHES
    day = [(p, q.get('sort')) for p, q in w.fss.calls]
    w.run(1, 3600)                                                        # 同じ日の2回目: 見張りは無い
    assert w.fss.calls_to(LIST) == []
    for x in [(p, q.get('sort')) for p, q in w.fss.calls]:
        day.remove(x)
    assert day == [(LIST, None)] * 3 + [('/api/v2/players/%s/scores' % w.fss.self_id, 'top')]


def test_the_number_is_read_from_the_page_without_a_band(bands):
    # ランク譜面の数は絞り無しの応答の物（★で絞った応答の数は、その帯の数）。数だけが変わったのに気づき、食い違いの印にもその数が入る
    w = bands
    c = ssapi.SSClient('t', opener=w.fss)
    assert [ssapi.newest_ranked(c, lo, hi)[1] for lo, hi in ss_refresh.WATCH_STARS] == [40, 25, 9]
    w.next(1, 'e1')
    assert w.lists() == 0 and w.sst.meta('maps_gap') is None
    w.fss.maps.append(('5060', 12.0, 1700000000))                         # どの一覧にも出ないが、絞り無しの数にだけ入る
    w.fss.hidden.add('5060')
    w.run(2)
    assert w.lists() == WHOLE and json.loads(w.sst.meta('maps_gap')) == [41, 40, []]


@pytest.mark.parametrize('left', ['[41, 40, []]', '[40, 40, [["5001", 3.1, 3.3]]]'])
def test_old_gap_is_cleared_when_nothing_differs(bands, left):
    # 前の版が残した食い違いの印があっても、今は食い違いが無ければ取り直さずに消すだけ
    w = bands
    w.sst.set_meta('maps_gap', left)
    w.next(1, 'e1')
    assert w.lists() == 0 and w.sst.meta('maps_gap') is None


def test_star_filter_of_the_fake_includes_the_edges():
    # 作り物の ScoreSaber の★の絞り込みは、本物と同じ（境目を含む・見ている枠の★・新しい順）
    fss = FakeSS()
    fss.maps = [('5001', 7.0, 100), ('5002', 10.0, 300), ('5003', 6.99, 200), ('5004', 10.01, 400)]
    c = ssapi.SSClient('t', opener=fss)
    got = [[r['leaderboard_id'] for r in ssapi.newest_ranked(c, lo, hi)[0]] for lo, hi in ss_refresh.WATCH_STARS]
    assert got == [['5004', '5002', '5003', '5001'], ['5003', '5001'], ['5002', '5001']]
    assert [r['leaderboard_id'] for r in ssapi.ranked_page(c, 1)[0]] == ['5001', '5003', '5002', '5004']


@pytest.mark.parametrize('broken', range(len(WATCHES)))
def test_watch_failure_does_not_stop_the_fetch(world, broken):
    # 見張りのどれか1つを聞けなかった: 何も変えずに取得は最後まで進み、次に確かめた時に気づく（聞けた分だけで決めない）
    w = world
    w.fss.rank('5050', 7.5)
    w.restar(_5038=6.7)
    real = w.fss.__class__.__call__

    class Broken(w.fss.__class__):
        def __call__(self, req, timeout):
            res = real(self, req, timeout)
            if self.calls[-1] == (LIST, WATCHES[broken]):
                raise OSError('x')
            return res
    w.fss.__class__ = Broken
    p = w.run(1)
    assert WATCHES[broken] in w.fss.watches()
    assert p['warnings'] == [] and w.lists() == 0 and w.lb('5050') is None and w.sst.meta('last_run_at') == str(T0 + DAY)
    assert w.lb('5038')['stars'] == 6.8
    w.fss.__class__ = FakeSS
    w.run(2)
    assert w.lb('5050')['status'] == 3 and w.lb('5038')['stars'] == 6.7


def test_cancel_while_watching(world):
    # 見張りの途中で「やめる」: 失敗とはみなさず、そこで止まる
    w = world
    w.fss.rank('5050', 7.5)
    real = w.fss.__class__.__call__

    class Stop(w.fss.__class__):
        def __call__(self, req, timeout):
            if 'maxStars=7' in req.full_url:
                w.r.cancel()
            return real(self, req, timeout)
    w.fss.__class__ = Stop
    p = w.run(1)
    assert p['cancelled'] and p['warnings'] == [] and w.fss.watches() == WATCHES[:2] and w.lists() == 0
    assert w.fss.calls_to('/%s/scores' % w.fss.self_id) == [] and w.sst.meta('last_run_at') == str(T0)


def test_unranked_map_is_removed(world):
    w = world
    w.fss.known.append(w.fss.maps.pop(2)[0])
    w.next(1, 'e1')
    assert w.songs() == [w.fss.song_hash('5002')] and w.lists() == 0 and w.lb('5002')['status'] is None
    assert {r['stars'] for r in w.sst.q("SELECT stars FROM scores WHERE leaderboard_id='5002'")} == {None}
    assert n(w.sst, 'SELECT COUNT(*) AS n FROM leaderboards WHERE status=3') == 39
    # またランクになった: 増えた譜面として扱う（自分のスコアを取り直し、比較対象の分を埋める）
    w.fss.known.clear()
    w.fss.rank('5002', 3.2)
    w.next(2, 'e2')
    assert w.lb('5002')['status'] == 3 and w.my_sorts() == {'top'} and [lb for lb, _ in w.filled()][:1] == ['5002']


def test_lasting_differences_are_not_asked_again(tmp_path, at):
    # 全曲データではランクなのに ScoreSaber ではランクでない難易度（いつも残る違い）は、前に取った時からあれば聞かない。全曲データの ScoreSaber の
    # ★は前の枠の物なので、★だけが変わっても聞かない
    w = World(tmp_path, at)
    w.fss.known.append('5070')
    w.next(1, 'e1', x5070=5.0)
    assert w.songs() == [w.fss.song_hash('5070')] and w.lists() == 0 and w.lb('5070') is None and w.left() is None
    w.fss.rank('5050', 7.5)
    w.next(2, 'e2', x5070=5.0)
    assert w.songs() == [w.fss.song_hash('5050')]
    w.next(3, 'e3', x5070=5.0)
    assert w.songs() == []
    w.next(4, 'e4', x5070=5.5, x5003=1.1)
    assert w.songs() == [] and w.lists() == 0
    w.next(5, 'e5')                                # 違いが解けた（全曲データが追いついた）: 聞かない
    assert w.songs() == [] and w.lists() == 0 and w.sst.meta_json('maps_diff') == []


def test_rows_of_the_old_realm_are_not_ranked(world):
    # 1曲を引いた応答には、PPv3 の枠に無い難易度が前の枠の行のまま混ざる（本物は★ 0。前の枠ではランクで★がある行も確かめる）: ランクとも★とも
    # みなさない
    w = world
    w.fss.diffs['5051'] = ('5050', 7)
    w.fss.old_only['5051'] = 4.4
    w.fss.rank('5050', 7.5)
    h = w.fss.song_hash('5050')
    rows = w.fss._song(h)['leaderboards']
    assert [(r['realm']['realmId'], r['realm']['leaderboardStatus'], r['realm']['stars']) for r in rows] == [(2, 'RANKED', 7.5), (1, 'RANKED', 4.4)]
    p = w.next(1, 'e1')
    assert p['warnings'] == [] and w.songs() == [h] and w.lists() == 0 and w.lb('5050')['stars'] == 7.5 and w.lb('5051') is None
    assert ssapi.norm_map(w.fss._song(h))[1] == {**ssapi.norm_map(w.fss._song(h))[1], 'status': None, 'stars': None, 'ranked_time': None}


@pytest.mark.parametrize('why', ['404', 'offline', 'many'])
def test_falls_back_to_the_whole_list(world, why):
    # 無い曲・通信の失敗・曲の数が一覧のページ数以上: 今までどおり一覧を全部取る
    w = world
    new = ['50%d' % i for i in range(50, 58 if why == 'many' else 51)]
    for lb in new:
        w.fss.rank(lb, 7.5)
    if why == '404':
        w.fss.status_for['/api/v2/maps/hash/' + w.fss.song_hash('5050')] = 404
    elif why == 'offline':
        w.fss.fail['/api/v2/maps/hash/' + w.fss.song_hash('5050')] = 99
    p = w.next(1, 'e1')
    assert p['warnings'] == [] and w.lists() >= WHOLE and all(w.lb(x)['status'] == 3 for x in new)
    assert (w.songs() == []) == (why == 'many')    # 多い時は1曲も聞かない
    assert w.sst.meta('maps_fetched_at') == str(T0 + DAY) and w.left() in (None, [])
    assert {x for x, _ in w.filled()} == set(new)  # 一覧を全部取った時も、比較対象は新しい譜面の分だけ


def test_failed_fetch_is_tried_again(world):
    # 曲も一覧も取れなかった: 手元は変えず、印も覚えないので、次に確かめた時にもう一度取る
    w = world
    before = {k: w.sst.meta(k) for k in ('maps_diff', 'maps_gap', 'song_details_etag', 'maps_fetched_at')}
    w.fss.rank('5050', 7.5)
    w.fss.status_for.update({'/api/v2/maps/hash/' + w.fss.song_hash('5050'): 500, LIST: 500})
    p = w.next(1, 'e1')
    assert codes(p) == ['ss-maps'] and w.lb('5050') is None and before == {k: w.sst.meta(k) for k in before}
    w.fss.status_for.clear()
    p = w.run(2)
    assert p['warnings'] == [] and w.songs() == [w.fss.song_hash('5050')] and w.lb('5050')['status'] == 3


def test_incomplete_list_is_completed_next_time(world):
    # 一覧がそろわなかった（取っている間に並びが揺れた）: 抜けた譜面を「いつも残る違い」にせず、次に確かめた時にその曲を聞く
    w = world
    w.fss.rank('5050', 7.5)
    w.fss.hidden.add('5050')
    w.fss.status_for['/api/v2/maps/hash/' + w.fss.song_hash('5050')] = 404
    p = w.next(1, 'e1')
    assert codes(p) == ['ss-maps-incomplete'] and w.lb('5050') is None and w.sst.meta('maps_fetched_at') == str(T0)
    assert n(w.sst, 'SELECT COUNT(*) AS n FROM leaderboards WHERE status=3') == 40
    w.fss.status_for.clear()
    p = w.run(2)
    assert p['warnings'] == [] and w.songs() == [w.fss.song_hash('5050')] and w.lists() == 0 and w.lb('5050')['status'] == 3


def test_whole_list_every_30_days(world):
    # 変化が無くても一覧を全部取るのは 30日ごと（BeatLeader と同じ。見張りのページに無い譜面だけの★の付け直しはここで直る）
    w = world
    w.restar(_5030=5.5)
    for d in range(6, 30, 6):
        w.next(d, 'd%d' % d)
        assert w.lists() == 0 and w.lb('5030')['stars'] == 6.0, d
    w.next(30, 'd30')
    assert w.lists() == WHOLE and w.sst.meta('maps_fetched_at') == str(T0 + 30 * DAY) and w.lb('5030')['stars'] == 5.5


# ---- 新しいランク譜面の、比較対象のスコアを埋める ----

def scores(sst, who):
    return [r for r in sst.q('SELECT * FROM scores ORDER BY player_id, leaderboard_id') if r['player_id'] in who]


def test_filling_gives_the_same_scores_as_fetching_everyone(tmp_path, at, monkeypatch):
    # 新しい譜面の分だけ埋めた結果は、比較対象を全員取り直した時と同じ（モディファイアの精度・★も）。要求はずっと少ない
    def run(name):
        (tmp_path / name).mkdir()
        w = World(tmp_path / name, at, lambda fss: [played_before_rank(fss, lb) for lb in ('5050', '5060')])
        for lb in ('5050', '5060'):
            w.fss.rank(lb, 7.5)
        p = w.next(1, 'e1')
        assert p['warnings'] == []
        return w
    a = run('fill')
    assert a.filled() == [(lb, '%d' % k) for lb in ('5050', '5060') for k in (1, 2, 3, 4)]    # 20人 ÷ 5
    assert {s for _, s in a.pool()} == {'recent'} and a.left() == []
    requests = len(a.fss.calls)

    def everyone(self, pid, country, s):
        with self.store.tx():
            self.store.conn.execute('UPDATE players SET scores_fetched_at=NULL WHERE player_id<>?', (pid,))
    monkeypatch.setattr(ss_refresh.SSRefresh, '_fill_new_maps', everyone)
    b = run('all')
    assert {s for _, s in b.pool()} == {'top'} and b.filled() == []
    assert scores(a.sst, SS_POOL) == scores(b.sst, SS_POOL) and len(scores(a.sst, SS_POOL)) > 100
    assert requests < len(b.fss.calls) / 2
    rows = {r['player_id']: r for r in scores(a.sst, SS_POOL) if r['leaderboard_id'] == '5050'}
    assert rows['7010']['stars'] == 7.5 and rows['7011']['stars'] is None and rows['7013']['stars'] == 7.5
    assert rows['7011']['acc'] == pytest.approx((0.9 + 10 * 0.001) * 0.95, abs=1e-5) and rows['7011']['modifiers'] == 'NO'


def test_only_players_with_scores_are_filled(tmp_path, at):
    # スコアを取ってある人だけに入れる: 今は比較対象の範囲の外の人にも入れ、一度も取っていない人・自分には入れない
    w = World(tmp_path, at, lambda fss: played_before_rank(fss, '5050'))
    w.s.update({'pool_above': 2, 'pool_below': 2})                 # 範囲が狭まった（7010 などは外れる。スコアは残っている）
    w.fss.rank('5050', 7.5)
    w.next(1, 'e1')
    have = {r['player_id'] for r in w.sst.q("SELECT player_id FROM scores WHERE leaderboard_id='5050'")}
    assert have == {p for p in SS_POOL if '5050' in w.fss._scores_of(p)} and '7010' in have and w.fss.self_id not in have
    assert {p for p, _ in w.pool()} <= {'7013', '7014', '7016', '7017'}
    assert n(w.sst, 'SELECT COUNT(*) AS n FROM players WHERE scores_fetched_at IS NOT NULL') == 11   # 取り直しの印は付けない


def test_first_fetch_does_not_fill(world):
    assert world.left() is None and not [p for p, _ in world.fss.calls if p.startswith(LIST + '/')]


def test_failed_map_is_filled_next_time(tmp_path, at):
    # 取れなかった譜面は警告にして先へ進み、次の取得（譜面の変化を確かめない回でも）で残りだけ続ける。間に別の譜面がランクになっても失わない
    def prepare(fss):
        for lb in ('5050', '5051', '5052'):
            played_before_rank(fss, lb)
    w = World(tmp_path, at, prepare)
    w.fss.rank('5050', 7.5)
    w.fss.rank('5051', 7.6)
    path = LIST + '/5051/scores'
    w.fss.status_for[path] = 500
    p = w.next(1, 'e1')
    assert codes(p) == ['ss-fill'] and w.left() == ['5051'] and int(w.sst.meta('last_run_at')) == T0 + DAY
    assert n(w.sst, "SELECT COUNT(*) AS n FROM scores WHERE leaderboard_id='5050'") == 8
    w.fss.rank('5052', 7.7)
    p = w.next(2, 'e2')
    assert codes(p) == ['ss-fill'] and w.left() == ['5051']        # 5052 だけ埋まった
    w.fss.status_for.clear()
    p = w.run(2, 3600)
    assert p['warnings'] == [] and {lb for lb, _ in w.filled()} == {'5051'} and w.songs() == [] and w.left() == []
    for lb in ('5051', '5052'):
        assert n(w.sst, 'SELECT COUNT(*) AS n FROM scores WHERE leaderboard_id=?', (lb,)) == 8
    assert w.run(2, 7200)['warnings'] == [] and w.filled() == []


def test_cancel_while_filling_continues_next_time(tmp_path, at):
    # 埋めている途中で「やめる」: 済んだ譜面は残り、残りの譜面を覚えている。次の取得で続きから（比較対象の取り足しも抜けない）
    lbs = ['50%d' % i for i in range(50, 55)]
    w = World(tmp_path, at, lambda fss: [played_before_rank(fss, lb) for lb in lbs])
    for lb in lbs:
        w.fss.rank(lb, 7.5)
    real, seen = w.fss.__class__.__call__, []

    class Stop(w.fss.__class__):
        def __call__(self, req, timeout):
            if '/leaderboards/' in req.full_url and 'page=4' in req.full_url:
                seen.append(1)
                if len(seen) == 2:
                    w.r.cancel()
            return real(self, req, timeout)
    w.fss.__class__ = Stop
    p = w.next(1, 'e1')
    assert p['cancelled'] and p['warnings'] == [] and w.pool() == set()
    left = w.left()
    assert 0 < len(left) < 5 and set(left) < set(lbs)
    w.fss.__class__ = FakeSS
    p = w.run(1, 3600)
    assert not p['cancelled'] and p['warnings'] == [] and {lb for lb, _ in w.filled()} == set(left) and w.left() == []
    for pid in SS_POOL:
        want = {lb for lb in w.fss._scores_of(pid) if w.fss.is_ranked(lb)}
        assert {r['leaderboard_id'] for r in w.sst.q('SELECT leaderboard_id FROM scores WHERE player_id=?', (pid,))} == want, pid


def test_new_map_known_from_my_score_is_filled(tmp_path, at):
    # 全曲データに載る前に、自分の新しいスコアで知ったランク譜面: 後で一覧を取っても「増えた」にならないので、その回に埋める
    w = World(tmp_path, at, lambda fss: played_before_rank(fss, '5050'))
    w.fss.rank('5050', 7.5)
    w.fss.my_scores['5050'] = {'acc': 0.93, 'time': T0 + 1000, 'mods': []}
    p = w.run(0, 3600)                                              # 1日1回の確かめの前
    assert p['warnings'] == [] and w.songs() == [] and w.lb('5050')['status'] == 3
    assert {lb for lb, _ in w.filled()} == {'5050'} and w.left() == []
    assert n(w.sst, "SELECT COUNT(*) AS n FROM scores WHERE leaderboard_id='5050'") == 9   # 比較対象の 8人と自分
    w.next(1, 'e1')
    assert w.songs() == [] and w.filled() == []


def test_too_many_maps_fetch_everyone(world):
    # 歯止め 1: 譜面の数だけで、全員を取り直す数の見込みより多い → 譜面ごとには1回も取らず、全員を取り直す
    w = world
    w.s.update({'min_scores': 5})
    for p in w.fss.players:
        p['count'] = 5                                              # 1人 5 ÷ 5 ＋ 1 ＝ 2ページ・10人で 20ページ
    for i in range(50, 71):                                         # 21譜面
        w.fss.rank('50%d' % i, 7.5)
    p = w.next(1, 'e1')
    assert p['warnings'] == [] and w.filled() == [] and w.pool() == {(x, 'top') for x in SS_POOL} and w.left() is None


def test_crowded_maps_fetch_everyone(world):
    # 歯止め 2: 1ページ目を取ったら、残りのページの数が全員を取り直す数（50スコア ÷ 5 ＋ 1 の 10人分）より多い → 全員を取り直す
    w = world
    w.fss.rank('5050', 7.5)
    w.fss.rank('5051', 7.5)
    w.fss.score_pages = {'5050': 112}
    p = w.next(1, 'e1')
    assert p['warnings'] == [] and w.filled() == [('5050', '1'), ('5051', '1')] and w.pool() == {(x, 'top') for x in SS_POOL}
    assert w.left() is None
    w.fss.rank('5052', 7.5)
    w.fss.score_pages = {'5052': 111}                               # ちょうど同じなら譜面ごと（後ろのページまで全部）
    p = w.next(2, 'e2')
    assert len(w.filled()) == 111 and {s for _, s in w.pool()} <= {'recent'} and w.left() == []


def test_map_unranked_before_filling_is_dropped(world):
    w = world
    w.sst.set_meta('new_maps', json.dumps(['5070', '5071']))        # もうランクでない譜面
    p = w.run(0, 3600)
    assert p['warnings'] == [] and w.filled() == [] and w.left() is None


def test_players_of_another_country_are_fetched_again(world):
    # 国を変えた人の前の国の比較対象: 今の国のスコアには出てこないので、また使う時に全部取り直す印に戻す
    w = world
    with w.sst.tx():
        for pid, country in (('8001', 'us'), ('8002', 'jp')):
            w.sst.upsert('players', {'player_id': pid, 'name': 'X', 'country': country, 'scores_fetched_at': 5, 'ranked_play_count': 9}, ['player_id'])
    w.fss.rank('5050', 7.5)
    w.next(1, 'e1')
    got = {r['player_id']: r['scores_fetched_at'] for r in w.sst.q("SELECT player_id, scores_fetched_at FROM players WHERE player_id>'8'")}
    assert got == {'8001': None, '8002': 5} and w.left() == []


def test_cancelled_is_not_swallowed_by_each():
    # 同時に動かす部品（_each）: 失敗は警告にして続け、中止は残りを始めずに止める
    class Owner:
        warned, done = [], []

        def _warn(self, code, detail):
            self.warned.append((code, detail))

        def _ss_progress(self, **kw):
            self.done.append(kw['done'])
    o = Owner()
    r = ss_refresh.SSRefresh(o, None, None, None)

    def fn(x):
        if x == 2:
            raise NetError('http-500')
        return x * 10
    assert r._each(fn, [1, 2, 3], 'ss-x') == [(1, 10), (3, 30)]
    assert o.warned == [('ss-x', 'http-500')] and o.done == [1, 2, 3]

    def stop(x):
        raise Cancelled()
    with pytest.raises(Cancelled):
        r._each(stop, range(50), 'ss-x')
