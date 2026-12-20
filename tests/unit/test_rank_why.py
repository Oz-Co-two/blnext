# ホームの「抜かれた人」の欄に出す、国内順位が下がった理由（core/views.py の _rank_why）と、その元の分け方（_rank_step・_seen_range）: 取得した範囲
# （自分の上下のページ）の外の増減・範囲の中で見えなくなった人と新しく見えた人・抜いた人と抜かれた人に分け、足すと必ず順位の動きになる。
# 国のランキングを丸ごと持つ作り物（World）から、本物の取得と同じページだけを DB に書いて確かめる（BeatLeader と ScoreSaber の両方）
import random

import pytest
from core import sources, views
from core.fetch import beatleader as bl, scoresaber as ss
from core.fetch.refresh import pool_pages
from core.settings import Settings
from core.store.db import Store

ME = '9001'


class World:
    """国内ランキング（people は順位の順。PP は 10 ずつ離す）。run() が 1 回の取得で、自分の上下 100 人と目標の順位のページだけを書く"""
    def __init__(self, tmp_path, source='bl', n=1300, me=876, target=None):
        self.st = Store(str(tmp_path / ('%s%d.sqlite' % (source, len(list(tmp_path.glob('*.sqlite')))))), source=source)
        self.s = Settings(str(tmp_path / 'config'))
        self.s.update({'ss_player_id' if source == sources.SS else 'player_id': ME})
        self.people = [{'id': 'p%d' % r, 'name': 'Player %d' % r, 'pp': 20000.0 - r * 10} for r in range(1, n + 1)]
        self.people[me - 1] = {'id': ME, 'name': 'わたし', 'pp': 20000.0 - me * 10}
        self.t, self.target, self.new = 1_800_000_000, target, 0

    def rank(self, pid=ME):
        return next(i for i, p in enumerate(self.people, 1) if p['id'] == pid)

    def at(self, rank):
        return self.people[rank - 1]

    def add(self, rank, pp=None):
        """rank 位に新しい人を入れる（PP は上下の人の間）"""
        self.new += 1
        hi = self.people[rank - 2]['pp'] if rank > 1 else self.people[0]['pp'] + 20
        p = {'id': 'new%d' % self.new, 'name': 'New %d' % self.new, 'pp': (hi + self.people[rank - 1]['pp']) / 2 if pp is None else pp}
        self.people.insert(rank - 1, p)
        return p

    def drop(self, rank):
        return self.people.pop(rank - 1)

    def move(self, pid, rank):
        """pid の人を rank 位へ（PP もその順位の間に）"""
        p = self.people.pop(self.rank(pid) - 1)
        p['pp'] = (self.people[rank - 2]['pp'] + self.people[rank - 1]['pp']) / 2 if rank > 1 else self.people[0]['pp'] + 5
        self.people.insert(rank - 1, p)
        return p

    def run(self, above=100, below=100, fail=(), step=3600, ranks=None):
        """1 回の取得。fail は取れなかったページ（'all' で全部）。ranks は {player_id: 順位}（途中で動いた時の、ずれた順位）。返り値は取得の回の時刻"""
        self.t += step
        mine = self.rank()
        pages = [] if fail == 'all' else [p for p in pool_pages(mine, above, below, self.target) if p not in fail]
        rows = {ME: (mine, self.at(mine))}
        for page in pages:
            for r in range((page - 1) * 100 + 1, min(page * 100, len(self.people)) + 1):
                rows[self.at(r)['id']] = (r, self.at(r))
        with self.st.tx():
            for pid, (r, p) in rows.items():
                r = (ranks or {}).get(pid, r)
                self.st.upsert('players', {'player_id': pid, 'name': p['name'], 'country': 'JP', 'pp': p['pp'], 'rank': r, 'country_rank': r,
                                           'seen_at': self.t, 'is_self': int(pid == ME)}, ['player_id'])
                self.st.conn.execute('INSERT INTO player_snapshots(run_at, player_id, pp, rank, country_rank) VALUES(?,?,?,?,?)',
                                     (self.t, pid, p['pp'], r, r))
            if pages:
                self.st.set_meta('ranking_at', self.t)
        return self.t

    def since(self, t):
        """取得の回 t の後に曲を伸ばしたことにする（「前回からの変化」の比べる回が t になる）"""
        with self.st.tx():
            for acc, ts, at in ((0.9, t - 50, t), (0.95, t + 5, t + 10)):
                self.st.conn.execute("INSERT INTO score_history(leaderboard_id, acc, pp, timeset, recorded_at) VALUES('L1', ?, 1, ?, ?)", (acc, ts, at))

    def home(self):
        return views.home(self.st, self.s)

    def why(self):
        return self.home()['rankWhy']

    def steps(self):
        """順位が動いた、続いた 2 つの取得の回ごとの分け方（_rank_step。新しい順。抜いた・抜かれた人は人数にする）"""
        me, runs = {'player_id': ME}, [r['t'] for r in self.st.q('SELECT DISTINCT run_at AS t FROM player_snapshots ORDER BY t DESC')]
        seen = [r for r in (views._ranking_of(self.st, me, t) for t in runs) if r]
        return [{**x, 'passed': len(x['passed']), 'passedBy': len(x['passedBy'])}
                for x in (views._rank_step(a, b) for b, a in zip(seen, seen[1:]) if a['rank'] != b['rank'])]


@pytest.fixture(params=['bl', 'ss'])
def world(tmp_path, request):
    made = []

    def make(**kw):
        made.append(World(tmp_path, request.param, **kw))
        return made[-1]
    yield make
    for w in made:
        w.st.close()


def total(x):
    """内訳を足した数（合わない分 rest も）。順位の動きと同じになるはず"""
    return x['passedBy'] - x['passed'] + len(x['inNew']) - len(x['inGone']) + x['out'] + x['rest']


def one(w):
    """順位が動いた回が 1 つだけで、足し算が順位の動きと合う（合わない分は無い）ことを確かめて、その回を返す"""
    (x,) = w.steps()
    assert total(x) == x['to'] - x['from'] and x['rest'] == 0 and not x['apart']
    return x


def who(rows):
    return [(x['countryRank'], x['name']) for x in rows]


def said(why):
    """画面に出す物: (前の順位, 今の順位, 範囲の上の端, 下の端, 範囲より上で増えた数, 新しく入った人, 抜き返された人, ほかに抜かれた人)"""
    return (*(why[k] for k in ('from', 'to', 'lo', 'hi', 'out')), *(who(why[k]) for k in ('inNew', 'back', 'also')))


def brief(x):
    return (x['from'], x['to'], x['out'], len(x['inNew']), len(x['inGone']), x['passed'], x['passedBy'])


def test_page_size_is_the_same():
    assert views.RANK_PAGE == bl.PLAYERS_PAGE == ss.PAGE


def test_added_above_the_range(world):
    # 701位より上で 2 人増えた: 範囲の全員が 2 つずつ下がる。「抜かれた人」には出ないので、理由を出す
    w = world()
    first = w.run()
    w.add(50), w.add(600)
    t = w.run()
    h = w.home()
    assert h['prevAt'] == first and h['passedBy'] == [] and h['me']['countryRank'] == 878
    assert brief(one(w)) == (876, 878, 2, 0, 0, 0, 0)
    assert h['rankWhy']['at'] == t and said(h['rankWhy']) == (876, 878, 701, 1000, 2, [], [], []) and h['rankWhy']['none'] is True
    # 動かない取得を続けても残り、上がったら消える（見るのは順位が動いた一番新しい回だけ）
    w.since(first)
    w.run()
    assert w.why() == h['rankWhy']
    w.drop(10)
    w.run()
    assert w.home()['prevAt'] == first and w.why() is None and w.rank() == 877


def test_removed_above_the_range_and_gone_inside(world):
    # 範囲より上で 2 人減り、範囲の中でも 2 人が見えなくなって上がった: 分けられるが、上がった時は何も出さない
    w = world()
    w.run()
    w.drop(950)
    w.drop(780), w.drop(710)
    w.drop(200), w.drop(3)
    w.run()
    x = one(w)
    assert brief(x) == (876, 872, -2, 0, 2, 0, 0) and [r for _, r in x['inGone']] == [710, 780]
    assert w.why() is None


def test_new_inside_the_range(world):
    # 範囲の中の自分より上に、前の回で見えなかった人（ランキングに戻った人・範囲の下から上がった人）。自分より下に入った人は数えない
    w = world()
    w.run()
    w.add(940)
    w.move('p1200', 750)
    w.add(800)
    w.run()
    assert brief(one(w)) == (876, 878, 0, 2, 0, 0, 0)
    assert said(w.why()) == (876, 878, 701, 1000, 0, [(750, 'Player 1200'), (800, 'New 2')], [], [])


def test_passed_by_and_added_above(world):
    # 抜かれた人と、範囲より上の増加が同時: 抜かれた人は今までどおり一覧に出て、足りない分だけを理由に出す
    w = world()
    w.run()
    w.move('p880', 860), w.move('p890', 720)
    w.add(100)
    w.run()
    h = w.home()
    assert brief(one(w)) == (876, 879, 1, 0, 0, 0, 2)
    assert [p['name'] for p in h['passedBy']] == ['Player 890', 'Player 880'] and said(h['rankWhy']) == (876, 879, 701, 1000, 1, [], [], [])


def test_the_list_is_enough(world):
    # 下がった数が、抜かれて一覧に出ている人で足りる時は出さない（ほかに増えた人と減った人がいて、差し引きで同じ数になった時も）
    w = world()
    w.run()
    w.move('p880', 860)
    w.run()
    h = w.home()
    assert (w.rank(), h['rankWhy'], [p['name'] for p in h['passedBy']]) == (877, None, ['Player 880'])
    w.move('p890', 850)
    w.add(20), w.drop(760)
    w.run()
    assert brief(w.steps()[0]) == (877, 878, 1, 0, 1, 0, 1) and w.why() is None


def test_climbed_out_of_the_range_is_counted_once(world):
    # 範囲の中の上の人が範囲より上へ上がった: その人は見えなくなり、代わりに 1 人が押し下げられて入ってくる（順位は動かない）。
    # 自分より下の人が範囲より上まで上がって自分を抜いた時は、範囲より上で増えた分になる（誰かは見えない）
    w = world()
    w.run()
    w.move('p750', 650)
    w.run()
    assert w.steps() == [] and w.why() is None and w.rank() == 876
    w.move('p900', 640)
    w.run()
    assert brief(one(w)) == (876, 877, 1, 0, 0, 0, 0) and w.why()['out'] == 1


def test_none_only_when_certain(world):
    # 「範囲の中にはいません」と言えるか（none）: 比べる回から今までに、範囲の中で自分より上に来た人も、合わない分も無い時だけ。一番新しく動いた回が
    # 範囲より上の増加だけでも、その前の回や、順位の動かない後の回に、範囲の中で上に来た人がいれば言わない
    w = world()
    w.since(w.run())
    w.add(720)                                                # 前の回: 範囲の中に新しく入った人
    w.run()
    assert w.why()['none'] is False and len(w.why()['inNew']) == 1
    w.add(10)
    w.run()
    assert said(w.why()) == (877, 878, 701, 1000, 1, [], [], []) and w.why()['none'] is False
    v = world()
    v.since(v.run())
    v.add(10)
    v.run()
    assert v.why()['none'] is True
    v.add(730), v.drop(760)                                   # 後の回: 1 人入って 1 人見えなくなった（順位は同じ）
    v.run()
    assert v.rank() == 877 and said(v.why()) == (876, 877, 701, 1000, 1, [], [], []) and v.why()['none'] is False
    u = world()                                               # 比べる回のランキングが取れていない: 言い切らない
    u.since(u.run(fail='all'))
    u.run()
    u.add(10)
    u.run()
    assert said(u.why()) == (876, 877, 701, 1000, 1, [], [], []) and u.why()['none'] is False


def test_only_passed(world):
    # 自分の PP が増えて抜いただけの回（上がった）は出さない
    w = world()
    w.run()
    w.move(ME, 870)
    w.run()
    h = w.home()
    assert h['rankWhy'] is None and len(h['passed']) == 6 and h['me']['countryRank'] == 870 and brief(one(w)) == (876, 870, 0, 0, 0, 6, 0)


def test_passed_and_passed_back(world):
    # 抜いた後に抜き返された人は、比べる回（最後に曲を伸ばす前の取得）と今だけを比べる一覧には出ないので、理由に名前を出す
    w = world()
    first = w.run()
    w.since(first)
    w.move(ME, 875)               # Player 875 を抜いた
    w.run()
    assert w.why() is None
    w.move('p875', 875)           # 抜き返された
    w.run()
    h = w.home()
    assert h['prevAt'] == first and h['passed'] == h['passedBy'] == [] and h['me']['countryRank'] == 876
    assert said(h['rankWhy']) == (875, 876, 701, 1000, 0, [], [(875, 'Player 875')], [])
    # 比べる回にはいなかった人（後から自分のすぐ下に入った人）に抜かれた時は「抜き返された」ではない
    p = w.add(877)
    w.run()
    w.move(p['id'], 870)
    w.run()
    h = w.home()
    assert h['prevAt'] == first and h['passedBy'] == [] and said(h['rankWhy']) == (876, 877, 701, 1000, 0, [], [], [(870, 'New 1')])


def test_range_from_the_top(world):
    # 範囲が 1 位からなら、その上は無い（上の人が増えた分も減った分も、誰かが分かる）
    w = world(me=80)
    w.run()
    w.drop(30)
    w.add(1), w.add(40)
    w.run()
    x = one(w)
    assert brief(x) == (80, 81, 0, 2, 1, 0, 0) and x['inGone'] == [('p30', 30)]
    assert said(w.why()) == (80, 81, 1, 200, 0, [(1, 'New 1'), (40, 'New 2')], [], [])


def test_range_top_changed(world):
    # 自分の順位が動いて取るページが変わった（601位から → 701位から）: 両方の回で見えている 701位を境にする
    w = world(me=800)
    w.run()
    w.move('p690', 710)                                       # 境より上にいた人が範囲の中へ（前の回で見えている）
    w.add(50), w.add(650)
    w.run()
    x = one(w)
    assert x['lo'] == 701 and brief(x) == (800, 802, 2, 0, 0, 0, 0) and said(w.why()) == (800, 802, 701, 1000, 2, [], [], [])
    # 逆（701位から → 601位から）。抜かれた人が、境より上で見えている時も 1 人と数える
    w.move('p900', 680)
    w.drop(10), w.drop(20), w.drop(30), w.drop(750)
    w.run()
    x = w.steps()[0]
    assert x['lo'] == 701 and total(x) == x['to'] - x['from'] and x['rest'] == 0
    assert brief(x) == (802, 799, -3, 0, 1, 0, 1)


def test_moved_beyond_the_range(world):
    # 1 回で大きく動いて、片方の回の範囲の外へ出た: 抜いた人・抜かれた人の多くが片方の回にしかいないので、分けない
    w = world()
    w.run()
    w.move(ME, 650)                                           # 前の範囲（701位から）より上まで
    w.run()
    (x,) = w.steps()
    assert x['apart'] and (x['from'], x['to'], x['passed']) == (876, 650, 99) and x['inGone'] == [] and x['out'] == x['rest'] == 0
    assert w.why() is None
    w.move(ME, 1000)                                          # この範囲（801位から）より上から落ちた
    w.run()
    x = w.steps()[0]
    assert x['apart'] and (x['from'], x['to'], x['inNew']) == (650, 1000, [])
    assert said(w.why()) == (650, 1000, 801, 1100, 0, [], [], [])   # 内訳は分からない（今の範囲だけを出す）


def test_moved_below_a_narrow_range(world):
    # 取る人数の設定で下の範囲が狭い時（下 0 人）: 前の範囲より下まで下がった・下から上がった時も同じ。国の最後のページの下に足された人は別
    w = world(me=720)
    w.run(below=0)
    w.move(ME, 890)
    w.run(below=0)
    x = w.steps()[0]
    assert x['apart'] and x['inNew'] == [] and said(w.why()) == (720, 890, 701, 900, 0, [], [], [])
    w.move(ME, 720)
    w.run(below=0)
    x = w.steps()[0]
    assert x['apart'] and x['inGone'] == [] and w.why() is None
    v = world(n=915, me=915)
    v.run()
    v.add(915), v.add(916)
    v.run()
    assert brief(one(v)) == (915, 917, 0, 2, 0, 0, 0) and said(v.why()) == (915, 917, 801, 917, 0, [(915, 'New 1'), (916, 'New 2')], [], [])


def test_far_target_page_is_not_in_the_range(world):
    # 目標の順位のためだけに取った離れたページ（1〜100位）は範囲に入れない。そこに見えている人の増減も「範囲より上」の分
    w = world(target=50)
    first = w.run()
    w.since(first)
    w.add(20)
    w.move('p95', 720)            # 目標のページにいた人が、自分より上の範囲の中へ下がった
    w.run()
    assert brief(one(w)) == (876, 877, 1, 0, 0, 0, 0) and said(w.why()) == (876, 877, 701, 1000, 1, [], [], [])
    # 目標のページまで上がって自分を抜いた人は「抜かれた人」に出るので、範囲より上の分には数えない
    w.move('p950', 60)
    w.run()
    assert w.home()['passedBy'][0]['name'] == 'Player 950' and brief(w.steps()[0]) == (877, 878, 0, 0, 0, 0, 1) and w.why() is None


def test_last_page_is_partial(world):
    # 国の最後のページは途中まで: 範囲の下の端は、実際の最後の順位
    w = world(n=915, me=890)
    w.run()
    w.add(5)
    w.drop(915)
    w.run()
    assert brief(one(w)) == (890, 891, 1, 0, 0, 0, 0) and said(w.why()) == (890, 891, 701, 915, 1, [], [], [])


def test_run_without_ranking_is_skipped(world):
    # ランキングが取れなかった回（自分の行だけ）は飛ばして、その前の回と比べる。自分のページだけ取れなかった回も同じ
    w = world()
    w.since(w.run())
    w.add(10)
    w.run(fail='all')
    w.add(10)
    w.run(fail=(9,))
    w.add(10)
    t = w.run()
    assert brief(one(w)) == (876, 879, 3, 0, 0, 0, 0) and (w.why()['at'], w.why()['out']) == (t, 3)
    # 最後の回が取れなかった時は、取れている回までを説明する
    w.add(10)
    w.run(fail='all')
    assert (w.why()['at'], w.why()['out']) == (t, 3)


def test_failed_top_page_narrows_the_range(world):
    # 上のページだけ取れなかった回は、見えていた 801位からを範囲にする（見えていない人を「見えなくなった」と言わない）
    w = world()
    w.run()
    w.add(10)
    w.run(fail=(8,))
    assert brief(one(w)) == (876, 877, 1, 0, 0, 0, 0) and said(w.why()) == (876, 877, 801, 1000, 1, [], [], [])


def test_two_runs_at_almost_the_same_time(world):
    # 同じ分のうちに 2 回取れていて、その間は動いていない: 動いた回を見る
    w = world()
    w.run()
    w.run(step=1)
    w.add(10)
    t = w.run()
    w.run(step=1)
    assert brief(one(w)) == (876, 877, 1, 0, 0, 0, 0) and (w.why()['at'], w.why()['out']) == (t, 1)


def test_only_the_newest_move(world):
    # 何度も下がっていても、出すのは一番新しい回だけ（前の版は 3 回分を並べて「細かすぎる」と言われた）
    w = world()
    w.since(w.run())
    w.add(10)
    w.run()
    w.add(820)
    t = w.run()
    assert [brief(x) for x in w.steps()] == [(877, 878, 0, 1, 0, 0, 0), (876, 877, 1, 0, 0, 0, 0)]
    assert w.why()['at'] == t and said(w.why()) == (877, 878, 701, 1000, 0, [(820, 'New 2')], [], [])


def test_rank_moved_while_fetching(world):
    # 取得の途中で順位が動いて、順位が 1 つ抜けた（範囲より上の人が増えて、押し下げられた 1 人をどのページでも見ていない）: 増えた分に
    # 寄せず、合わない分（rest）とし、画面には内訳が分からないと出す（どの数も無い）
    w = world()
    w.since(w.run())
    late = {p['id']: r + 1 for r, p in enumerate(w.people, 1) if r >= 801}
    w.run(ranks=late)                                         # 801位から後ろのページだけ、1 つずれた後の順位
    (x,) = w.steps()
    assert brief(x) == (876, 877, 0, 0, 0, 0, 0) and x['rest'] == 1 and total(x) == 1
    assert said(w.why()) == (876, 877, 701, 1000, 0, [], [], []) and w.why()['none'] is False   # はみ出した 1001位の 1 人で範囲を広げない
    # 次の取得でそろえば、残りは順位の動きと合う
    w.add(10), w.add(10)
    w.run()
    new, old = w.steps()
    assert brief(new) == (877, 878, 2, 0, 0, 0, 0) and new['rest'] == -1 and old['rest'] == 1   # 抜けていた 1 人が見えた分


def test_rank_moved_while_fetching_from_the_top(world):
    # 範囲が 1 位からの時も同じ（その上は無いので out にしない）。同じ順位の人が 2 人いる時は、合わない分が − になる
    w = world(me=80)
    w.run()
    w.run(ranks={p['id']: r + 1 for r, p in enumerate(w.people, 1) if r >= 41})
    (x,) = w.steps()
    assert brief(x) == (80, 81, 0, 0, 0, 0, 0) and x['rest'] == 1 and said(w.why()) == (80, 81, 1, 200, 0, [], [], [])
    v = world(me=80)
    v.run()
    v.run(ranks={p['id']: r - 1 for r, p in enumerate(v.people, 1) if r >= 41})
    (x,) = v.steps()
    assert brief(x) == (80, 79, 0, 0, 0, 0, 0) and x['rest'] == -1


def test_same_pp_and_missing_pp(world):
    # 範囲の端に同じ PP の人が並んでいても、上へ押し上げられた人は「範囲より上の減り」。PP が分からない人は範囲の中の分（言い切らない方）
    w = world()
    for r in range(695, 710):
        w.at(r)['pp'] = 13000.0
    w.run()
    w.drop(100), w.drop(100)
    w.run()
    assert brief(one(w)) == (876, 874, -2, 0, 0, 0, 0)
    w.add(90)
    for p in w.people[:720]:
        p['pp'] = None
    w.run()
    x = w.steps()[0]
    assert total(x) == 1 and x['rest'] == 0 and (x['out'], len(x['inNew'])) == (0, 1)


@pytest.mark.parametrize('ranks,mine,want', [
    (range(701, 1001), 876, (701, 1000)),
    ([*range(1, 101), *range(701, 1001)], 876, (701, 1000)),       # 離れた目標のページ
    ([*range(601, 701), *range(701, 1001)], 876, (601, 1000)),     # 続いている目標のページ
    ([700, *range(701, 1000)], 876, (701, 999)),                   # 上の隣のページの人がまざった（下の端は見えている最後の順位）
    ([*range(701, 1000), 1001], 876, (701, 1000)),                 # 下の隣のページの人がまざった
    ([*range(701, 801), *range(802, 1002)], 876, (701, 1000)),     # 途中の順位が抜けて、その分が下へはみ出した
    (range(701, 1004), 876, (701, 1003)),                          # 国の最後のページ（3人）
    (range(1, 13), 12, (1, 12)),                                   # 人の少ない国
    ([801, 900, *range(701, 801)], 876, None),                     # 自分のページが取れず、隣のページの人がまざっただけ
    ([], 876, None), ([], 1, None),                                # 自分の行だけ
    (range(1, 101), 876, None),                                    # 目標のページだけ
    (range(801, 1001), 1001, (801, 1001)),                         # 自分がページの先頭
    ([r for r in range(701, 1001) if r not in (705, 755, 890)], 876, (701, 1000)),
])
def test_seen_range(ranks, mine, want):
    assert views._seen_range([r for r in ranks if r != mine], mine) == want


def test_random_moves_always_add_up(tmp_path):
    # でたらめに増減・上下・自分の伸びを重ねても、内訳の足し算は順位の動きと合い、合わない分は出ない（順位が途切れずに並ぶ取得なら）
    rnd = random.Random(20261216)
    for source in ('bl', 'ss'):
        w = World(tmp_path, source, n=1200, me=730, target=40)
        w.run()
        seen = 0
        for _ in range(60):
            for _ in range(rnd.randint(0, 6)):
                kind, r = rnd.choice(('add', 'drop', 'move', 'me')), rnd.randint(1, len(w.people))
                if kind == 'add':
                    w.add(r)
                elif kind == 'drop' and w.at(r)['id'] != ME:
                    w.drop(r)
                elif kind == 'move' and w.at(r)['id'] != ME:
                    w.move(w.at(r)['id'], rnd.randint(1, len(w.people) - 1))
                elif kind == 'me':
                    w.move(ME, max(1, min(len(w.people) - 1, w.rank() + rnd.randint(-30, 25))))
            w.run()
            a, b = (views._ranking_of(w.st, {'player_id': ME}, t) for t in (w.t - 3600, w.t))
            x = views._rank_step(a, b)
            x = {**x, 'passed': len(x['passed']), 'passedBy': len(x['passedBy'])}
            if not x['apart']:
                seen += 1
                assert total(x) == x['to'] - x['from'] and x['rest'] == 0, x
        assert seen > 50
        w.st.close()
