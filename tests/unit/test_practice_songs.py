# 難易度を決めない（曲だけの）課題曲リスト（core/practice.py の DIFFS の song。v2.1.0 の初めの値）: 1曲を1つに数える・どの難易度の値を出すか・選び方・
# 難易度つきで集めた曲をまとめる／設定を戻しても失わない・前の版で作った今回のプレイリスト・書き出し・ランク外の曲の記録・取り込みと探す・
# 「自分のリプレイ」・移行 10。難易度を決めるリストのテストは test_practice.py などのほかのファイル
import json
import sqlite3

import pytest

import serve
from core import practice, practice_collect as pc
from core.output import bplist
from core.store import db
from fakebeatsaver import ALL, fake_beatsaver
from practicedata import favorites_data
from test_practice import DAY, ME, SS_ME, T0, Box, b, err, h, rec, refs   # noqa: F401（b は fixture）
from test_practice_collect import level, spec, w   # noqa: F401（w は fixture）
from test_practice_serve import ok
from test_serve_data import built, call, data, read_json, server   # noqa: F401（fixture）


def songs(b, n):
    """曲 0〜n-1 の全部の難易度の譜面（★は Easy の 3 から 1 ずつ。曲の番号 / 100 を足す）"""
    for i in range(n):
        for j, d in enumerate(ALL):
            b.map(i, diff=d, stars=3 + j + i / 100)


def mid(i, diff='ExpertPlus', where='bl'):
    """曲 i の譜面の ID（Box.map と同じ付け方）"""
    return ('B' if where == 'bl' else 'S') + str(i) + ('' if diff == 'ExpertPlus' else diff + 'Standard')


def view(b, lid):
    return {s['name']: s for s in b.p.state(lid)['songs']}


def rows_of(b, lid):
    return [(int(r['song_name'][1:]), r['mode'], r['difficulty']) for r in b.st.q('SELECT * FROM practice_songs WHERE list_id=? ORDER BY song_id', (lid,))]


def info(i):
    return {'song_name': '曲%d' % i, 'mapper': 'M', 'duration': 100, 'notes': 400, 'nps': 4.0, 'njs': 16, 'bpm': 170}


def loose(b, lid, *nums):
    """手元に譜面の無い（ランク外の）曲"""
    return b.p.put(lid, {(h(i), '', ''): info(i) for i in nums}, 'x', T0)


def saver(b, i, *diffs, notes=300):
    """BeatSaver に聞いてある曲 i の難易度"""
    with b.st.tx() as st:
        st.conn.execute('INSERT OR REPLACE INTO beatsaver_maps(hash, fetched_at, payload) VALUES(?,?,?)', (h(i), T0, json.dumps(
            {'name': '曲%d' % i, 'mapper': 'M', 'bpm': 170, 'duration': 100, 'diffs': [{'mode': m, 'difficulty': d, 'notes': notes, 'nps': 3.0, 'njs': 12} for m, d in diffs]})))


# ---- 1曲を1つに ----

def test_new_lists_collect_songs_only(b):
    songs(b, 2)
    lid = b.p.create('x')
    assert b.p.get(lid)['diffs'] == 'song'                   # 初めの値
    assert b.p.add(lid, refs(['B0', mid(0, 'Hard'), mid(1, 'Easy')]), now=T0) == {'added': 2, 'already': 0}
    assert b.p.add(lid, refs([mid(0, 'Normal')]), now=T0) == {'added': 0, 'already': 1}   # どの難易度から入れても同じ曲
    assert rows_of(b, lid) == [(0, '', ''), (1, '', '')] and b.p.lists()[0]['songs'] == 2
    s = view(b, lid)['曲0']
    assert s['whole'] and (s['mode'], s['difficulty'], s['notes'], s['nps'], s['njs']) == ('', '', None, None, None)   # 難易度ごとに違う物は出さない
    assert s['duration'] == 120 and s['bpm'] == 180 and s['mapper'] == 'マッパー'
    assert b.now(lid) == [0, 1] and b.p.keys(lid) == {(h(0), '', ''), (h(1), '', '')}


def test_values_come_from_any_difficulty(b):
    songs(b, 3)
    b.map(0, 'ss', stars=11.0), b.map(0, 'ss', mode='OneSaber', stars=2.5)   # BeatLeader でランクでない難易度（ワンセイバー）だけ ScoreSaber の★
    b.map(7, 'ss', diff='Hard', stars=6.0), b.map(7, 'ss', stars=8.0)
    b.score(mid(0, 'Hard'), T0 - 20 * DAY, 0.97, last=T0 - 2 * DAY)          # 自己ベストのある中で、一番最近遊んだのは Hard（自己ベストは昔）
    b.score('B0', T0 - 10 * DAY, 0.88)
    b.attempt(mid(0, 'Expert'), T0 - DAY)                                    # Expert は昨日、クリアできなかった（自己ベスト無し）
    b.score(mid(7, 'Hard', 'ss'), T0 - 5 * DAY, 0.9)
    b.gain(0, 1.0, est_acc=0.90), b.gain(0, 3.0, difficulty='Expert', est_acc=0.93)
    b.gain(1, 0.0, difficulty='Hard', est_acc=0.91), b.gain(1, None, difficulty='Easy', est_acc=0.99)
    lid = b.p.create('x')
    b.p.add(lid, refs(['B0', 'B1', 'B2', 'S7']), now=T0)
    s = view(b, lid)
    x = s['曲0']
    assert (x['starsMin'], x['stars'], x['source'], x['ranked']) == (2.5, 7.0, 'bl', True)
    assert [(y['mode'], y['difficulty'], y['stars'], y['source']) for y in x['starList']] == [
        ('Standard', 'ExpertPlus', 7.0, 'bl'), ('Standard', 'Expert', 6.0, 'bl'), ('Standard', 'Hard', 5.0, 'bl'), ('Standard', 'Normal', 4.0, 'bl'),
        ('Standard', 'Easy', 3.0, 'bl'), ('OneSaber', 'ExpertPlus', 2.5, 'ss')]
    assert x['last'] == T0 - DAY                                             # どの難易度でも一番新しい日
    assert (x['best'], x['bestDiff'], x['bestSource'], x['bestAt']) == (0.97, {'mode': 'Standard', 'difficulty': 'Hard'}, 'bl', T0 - 20 * DAY)
    assert (x['est'], x['gain'], x['estDiff'], x['estSource']) == (0.93, 3.0, {'mode': 'Standard', 'difficulty': 'Expert'}, 'bl')
    assert s['曲1']['estDiff']['difficulty'] == 'Hard' and s['曲1']['best'] is None and s['曲1']['bestDiff'] is None
    assert s['曲2']['est'] is None and s['曲2']['estDiff'] is None and s['曲2']['estSource'] is None
    assert (s['曲7']['starsMin'], s['曲7']['stars'], s['曲7']['source'], s['曲7']['bestSource']) == (6.0, 8.0, 'ss', 'ss')


def test_picking_counts_by_song(b):
    songs(b, 5)
    for i in range(5):
        b.score(mid(i, 'Expert'), T0 - (20 - i) * DAY)       # 0 が一番古い
    lid = b.p.create('x')
    b.p.save(lid, {'size': 3}, T0)
    b.p.add(lid, refs(['B%d' % i for i in range(5)]), now=T0)
    assert b.now(lid) == [0, 1, 2]
    b.attempt(mid(1, 'Easy'), T0 + 50)                       # どの難易度で遊んでも、その曲は後ろへ回る
    assert [x['mark'] for x in b.p.state(lid)['items']] == [None, 'played', None] and b.p.state(lid)['list']['changes'] == 1
    b.p.rebuild(lid, T0 + DAY)
    assert b.now(lid) == [0, 2, 3]
    for i, g in ((1, 1.0), (4, 5.0)):                        # 伸びそうな順は、その曲の中で一番伸びそうな難易度の値
        b.gain(i, g, difficulty='Hard'), b.gain(i, 0.5)
    b.gain(0, 2.0)
    b.p.save(lid, {'pick': 'gain'}, T0 + DAY)
    assert b.now(lid) == [4, 0, 1] and [x['why'] for x in b.p.state(lid)['items']] == ['gain'] * 3
    b.p.save(lid, {'pick': 'mix', 'size': 2}, T0 + DAY)
    assert b.now(lid) == [4, 0]


def test_marks_and_actions_are_for_the_song(b):
    songs(b, 6)
    lid = b.p.create('x')
    b.p.save(lid, {'size': 3}, T0)
    b.p.add(lid, refs(['B%d' % i for i in range(6)]), now=T0)
    b.p.always(lid, b.song(lid, 4), True, T0)
    assert b.now(lid) == [4, 0, 1]
    b.p.skip(lid, b.song(lid, 0), T0 + 10)
    assert b.now(lid) == [4, 1, 2] and b.p.state(lid)['list']['skipped'] == 1
    b.p.unskip(lid, T0 + 20)
    assert b.now(lid) == [4, 0, 1] and b.p.state(lid)['list']['skipped'] == 0
    b.p.order(lid, [b.song(lid, i) for i in (1, 4, 0)])
    before = b.p.state(lid)
    n = b.song(lid, 4)
    b.p.remove(lid, n, T0 + 30)
    assert b.now(lid) == [1, 0, 2] and len(b.p.state(lid)['songs']) == 5
    b.p.undo(lid, n, T0 + 40)
    assert b.p.state(lid) == before
    b.p.remove(lid, n, T0 + 50)
    b.p.add(lid, refs([mid(4, 'Easy')]), now=T0 + 60)        # 外した後に、違う難易度から入れ直した: 二重にしない
    b.p.undo(lid, n)
    assert len(b.p.state(lid)['songs']) == 6 and len(rows_of(b, lid)) == 6


def test_result_marks_say_which_difficulty(b):
    songs(b, 5)
    b.score(mid(0, 'Hard'), T0 - 9 * DAY, 0.90), b.score('B0', T0 - 9 * DAY, 0.80), b.score('B1', T0 - 9 * DAY, 0.80)
    lid = b.p.create('x')
    b.p.add(lid, refs(['B%d' % i for i in range(5)]), now=T0)
    b.score(mid(0, 'Hard'), T0 + 100, 0.91), b.score('B0', T0 + 50, 0.85)    # 両方伸びた: 伸びの大きい方
    b.score(mid(1, 'Expert'), T0 + 100, 0.7)                 # 前に Expert+ をクリアしていた曲の Expert を初めてクリア
    b.score(mid(2, 'Easy'), T0 + 100, 0.99)
    b.attempt(mid(3, 'Easy'), T0 + 100)
    st = b.p.state(lid)
    name = {s['song']: s['name'] for s in st['songs']}
    got = {name[x['song']]: (x['mark'], x['diff'] and round(x['diff'], 4), (x.get('markDiff') or {}).get('difficulty')) for x in st['items']}
    assert got == {'曲0': ('improved', 0.05, 'ExpertPlus'), '曲1': ('firstClear', None, 'Expert'), '曲2': ('firstClear', None, 'Easy'),
                   '曲3': ('played', None, None), '曲4': (None, None, None)}


# ---- 難易度つきで集めた曲・設定を変える ----

def test_switching_keeps_every_row(b):
    songs(b, 3)
    lid = b.new('x', 'all', size=10)
    b.p.add(lid, refs(['B0', mid(0, 'Hard'), 'B1', mid(1, 'Expert')]), now=T0)
    b.p.always(lid, next(s['song'] for s in b.p.state(lid)['songs'] if (s['name'], s['difficulty']) == ('曲1', 'Expert')), True, T0)
    all_ = b.p.state(lid)
    b.p.save(lid, {'diffs': 'song'}, T0 + 10)                # 決めない: 同じ曲の行が1つにまとまる
    st = b.p.state(lid)
    assert [(s['name'], s['whole'], s['always']) for s in st['songs']] == [('曲0', True, False), ('曲1', True, True)] and b.now(lid) == [1, 0]
    assert b.p.get(lid)['songs'] == 2 and st['list']['madeAt'] == T0 + 10 and len(rows_of(b, lid)) == 4
    b.p.add(lid, refs(['B0', 'B2']), now=T0 + 20)            # 曲0 はもう入っている
    b.p.always(lid, b.song(lid, 0), True), b.p.always(lid, b.song(lid, 0), False)
    b.p.save(lid, {'diffs': 'one'}, T0 + 30)                 # 戻す: 難易度つきの行は元どおり・曲だけの行は「難易度なし」の1行
    s = [(x['name'], x['difficulty'], x.get('whole', False), x['always']) for x in b.p.state(lid)['songs']]
    assert s == [('曲0', 'ExpertPlus', False, False), ('曲0', 'Hard', False, False), ('曲1', 'ExpertPlus', False, False), ('曲1', 'Expert', False, True), ('曲2', '', True, False)]
    x = b.p.state(lid)['songs'][-1]
    assert (x['starsMin'], x['stars']) == (3.02, 7.02)       # 難易度なしの行は、難易度を決めるリストでも曲全体の値
    b.p.remove(lid, b.song(lid, 2))
    b.p.save(lid, {'diffs': 'all'}, T0)
    assert b.p.state(lid) == all_


def test_always_marks_only_one_row(b):
    """難易度つきの行が3つある曲に印を付けても、難易度を決めるリストに戻した時に3つとも必ず入ったりしない。印を外す時は全部から"""
    songs(b, 2)
    lid = b.new('x', 'all')
    b.p.add(lid, refs(['B0', mid(0, 'Expert'), mid(0, 'Hard'), 'B1']), now=T0)
    b.p.save(lid, {'diffs': 'song'}, T0)
    marks = lambda: [r['always'] for r in b.st.q('SELECT always FROM practice_songs ORDER BY song_id')]
    b.p.always(lid, b.song(lid, 0), True)
    assert marks() == [1, 0, 0, 0]
    with b.st.tx() as st:
        st.conn.execute('UPDATE practice_songs SET always=1 WHERE difficulty=?', ('Hard',))
    b.p.always(lid, b.song(lid, 0), True)                    # もう付いている行はそのまま
    assert marks() == [1, 0, 1, 0]
    b.p.always(lid, b.song(lid, 0), False)
    assert marks() == [0, 0, 0, 0]


def test_removing_and_skipping_take_all_the_rows(b):
    songs(b, 3)
    lid = b.new('x', 'all', size=2)
    b.p.add(lid, refs(['B0', mid(0, 'Hard'), 'B1', 'B2']), now=T0)
    b.p.save(lid, {'diffs': 'song'}, T0)
    a, rows = b.p.state(lid), rows_of(b, lid)
    n = b.song(lid, 0)
    b.p.remove(lid, n, T0 + 5)
    assert b.now(lid) == [1, 2] and [r[0] for r in rows_of(b, lid)] == [1, 2]
    b.p.undo(lid, n, T0 + 6)
    assert b.p.state(lid) == a and rows_of(b, lid) == rows
    b.p.skip(lid, n, T0 + 10)
    assert b.now(lid) == [1, 2] and {r['skipped_at'] for r in b.st.q('SELECT skipped_at FROM practice_songs WHERE hash=?', (h(0),))} == {T0 + 10}
    b.p.unskip(lid, T0 + 20)
    assert b.now(lid) == [0, 1] and {r['skipped_at'] for r in b.st.q('SELECT skipped_at FROM practice_songs')} == {None}
    b.p.remove(lid, n, T0 + 30)                              # 外した後に難易度を決めるリストに変えた: 元に戻すと行が全部戻る
    b.p.save(lid, {'diffs': 'all'}, T0 + 30)
    b.p.undo(lid, n, T0 + 31)
    assert rows_of(b, lid) == rows


def test_send_between_lists(b):
    songs(b, 3)
    a, c, d = b.p.create('曲だけ'), b.new('難易度', 'all'), b.p.create('曲だけ2')
    b.p.add(a, refs(['B0', 'B1']), now=T0)
    b.p.add(c, refs(['B2', mid(2, 'Hard')]), now=T0)
    two = [s['song'] for s in b.p.state(c)['songs']]
    assert b.p.send(c, two[0], a, False) == {'added': 1, 'already': 0} and b.p.send(c, two[1], a, False) == {'added': 0, 'already': 1}
    assert rows_of(b, a)[-1] == (2, '', '')                  # 難易度を決めないリストには曲だけ
    assert b.p.send(a, b.song(a, 0), c, True) == {'added': 1, 'already': 0} and b.now(a) == [1, 2]
    assert rows_of(b, c)[-1] == (0, '', '')                  # 難易度を決めるリストへは「難易度なし」で
    assert b.p.send(a, b.song(a, 1), d, True)['added'] == 1 and rows_of(b, d) == [(1, '', '')]
    x = b.p.where('bl', mid(2, 'Expert'))
    assert [(y['id'], y['whole'], y['has']) for y in x['lists']] == [(a, True, True), (c, False, False), (d, True, False)]   # 曲だけのリストは、どの難易度でも
    x = b.p.song_where(a, b.song(a, 2))
    assert x['song'] == {'song': '曲2', 'difficulty': '', 'mode': ''} and [(y['id'], y['has']) for y in x['lists']] == [(c, False), (d, False)]


def test_limit_counts_songs(b, monkeypatch):
    monkeypatch.setattr(practice, 'MAX_SONGS', 3)
    songs(b, 5)
    lid = b.new('x', 'all')
    b.p.add(lid, refs(['B0', mid(0, 'Hard'), mid(0, 'Easy')]), now=T0)
    b.p.save(lid, {'diffs': 'song'})
    assert b.p.add(lid, refs(['B1', 'B2']))['added'] == 2    # 曲の数で数える（行は5つ）
    assert err(b.p.add, lid, refs(['B3'])) == 'too-many-songs' and b.p.add(lid, refs([mid(0, 'Normal')]))['already'] == 1
    n = b.song(lid, 0)
    b.p.remove(lid, n)
    b.p.add(lid, refs(['B3']))
    assert err(b.p.undo, lid, n) == 'too-many-songs'


# ---- 前の版（難易度を決めるリスト）で作った物 ----

def migrated(b):
    """難易度を決めるリストで作った物を、移行 10 と同じように、列だけを変えて難易度を決めないリストにする"""
    songs(b, 4)
    b.score('B0', T0 - 9 * DAY, 0.80), b.score(mid(1, 'Hard'), T0 - 9 * DAY, 0.90)
    lid = b.new('x', 'one', size=3)
    b.p.add(lid, refs(['B0', mid(0, 'Expert'), 'B1', mid(1, 'Hard'), 'B2', 'B3']), now=T0)
    num = {(s['name'], s['difficulty']): s['song'] for s in b.p.state(lid)['songs']}
    for x in (('曲1', 'Hard'), ('曲1', 'ExpertPlus')):       # 同じ曲の2つの難易度に印（両方入っている）
        b.p.always(lid, num[x], True, T0)
    b.p.order(lid, [num[x] for x in (('曲1', 'Hard'), ('曲0', 'Expert'), ('曲1', 'ExpertPlus'))])
    b.p.skip(lid, num['曲0', 'Expert'], T0 + 1)              # 代わりに 曲2 が入る。曲0 の2つの難易度が「今回は外す」に
    _, _, r = b.p.export(lid)
    b.p.record(lid, r, 'write', 'x.bplist', T0 + 2)
    with b.st.tx() as st:
        st.conn.execute("UPDATE practice_lists SET diffs='song'")
    return lid


def test_playlists_made_before_are_shown_as_they_were(b):
    lid = migrated(b)
    old = b.st.q1('SELECT * FROM practice_current')
    assert len(json.loads(old['payload'])['items']) == 3 and 'bests' not in old['payload']
    assert b.now(lid) == [1, 2] and [s['name'] for s in b.p.state(lid)['songs']] == ['曲0', '曲1', '曲2', '曲3']   # 同じ曲は1つに
    st = b.p.state(lid)
    assert st['list']['madeAt'] == T0 and st['list']['skipped'] == 1 and [x['why'] for x in st['items']] == ['always', 'stale']
    assert st['lastExport'] == {'at': T0 + 2, 'method': 'write', 'app': None, 'changed': 0}                     # 曲は出した物と同じ
    assert b.st.q1('SELECT * FROM practice_current') == old                                                     # 見ただけでは書き換えない
    b.score(mid(1, 'Hard'), T0 + 50, 0.92)                   # 入れた時の自己ベストは、入っていた難易度の分だけ分かる
    x = b.p.state(lid)['items'][0]
    assert (x['mark'], round(x['diff'], 4), x['markDiff']['difficulty']) == ('improved', 0.02, 'Hard')
    b.score(mid(2, 'Easy'), T0 + 50, 0.92)
    assert b.p.state(lid)['items'][1]['mark'] == 'newBest'
    _, items, _ = b.p.export(lid)
    assert [(x['song'], x['mode'], x['difficulty']) for x in items] == [('曲1', '', ''), ('曲2', '', '')] and b.p.to_ask() == []
    b.p.always(lid, b.song(lid, 1), False)                   # 操作もできる
    assert b.now(lid) == [1, 2, 3]                           # 2つの行が1曲になって空いた所に、次の曲が入る（外した 0 は作り直すまで戻らない）
    b.p.order(lid, [b.song(lid, i) for i in (3, 1, 2)])
    b.p.remove(lid, b.song(lid, 2), T0 + 55)
    assert b.now(lid) == [3, 1]
    b.p.rebuild(lid, T0 + DAY)
    assert len(b.now(lid)) == 3 and all('bests' in x for x in json.loads(b.st.q1('SELECT payload FROM practice_current')['payload'])['items'])


def test_unknown_records_before_the_switch(b):
    """難易度を決めるリストで、記録をまだ聞いていなかったランク外の曲が入っている"""
    lid = b.new('x', 'one')
    b.p.put(lid, {(h(9), 'Standard', 'Hard'): info(9)}, 'x', T0)
    with b.st.tx() as st:
        st.conn.execute("UPDATE practice_lists SET diffs='song'")
    assert b.p.to_ask() == b.p.replay_keys(lid, b.song(lid, 9), 'bl') == [(h(9), 'Standard', 'Hard')]   # 難易度つきで入れた行の難易度は分かる
    saver(b, 9, ('Standard', 'Hard'), ('Standard', 'Expert'))
    assert b.p.to_ask() == [(h(9), 'Standard', 'Expert'), (h(9), 'Standard', 'Hard')]
    b.p.save_record(ME, (h(9), 'Standard', 'Hard'), rec(T0 - DAY, 0.8), T0 + 5)      # 入れる前の自己ベストと分かった
    b.p.save_record(ME, (h(9), 'Standard', 'Hard'), rec(T0 + 100, 0.85), T0 + 200)
    x = b.p.state(lid)['items'][0]
    assert (x['mark'], round(x['diff'], 4), x['markDiff']['difficulty']) == ('improved', 0.05, 'Hard')


# ---- 書き出し・記録 ----

def test_export_without_difficulties(b):
    songs(b, 3)
    b.score('B0', T0 - DAY, 0.9), b.score(mid(0, 'Hard'), T0 - 2 * DAY, 0.95), b.gain(0, 1.5, difficulty='Hard')
    lid = b.p.create('x')
    b.p.add(lid, refs(['B1', 'B0']), now=T0)
    loose(b, lid, 9)
    saver(b, 9, ('Standard', 'Hard'))
    _, items, r = b.p.export(lid)
    assert sorted((x['song'], x['mode'], x['difficulty']) for x in items) == [('曲0', '', ''), ('曲1', '', ''), ('曲9', '', '')]
    pl = bplist.build(items, 't', 'd')
    assert [set(s) for s in pl['songs']] == [{'hash', 'songName', 'levelAuthorName'}] * 3   # difficulties の項目ごと無い
    x = {i['song']: i for i in r['items']}
    assert r['diffs'] == 'song' and x['曲0']['bests'] == {'Standard/ExpertPlus': {'bl': [0.9, T0 - DAY]}, 'Standard/Hard': {'bl': [0.95, T0 - 2 * DAY]},
                                                        **{'Standard/' + d: {} for d in ('Expert', 'Normal', 'Easy')}}      # 難易度ごとの自己ベストを残す
    assert (x['曲0']['gain'], x['曲0']['estDiff']) == (1.5, 'Standard/Hard') and x['曲1']['estDiff'] is None and 'best' not in x['曲0']
    assert x['曲9']['bests'] == {}                           # 記録を聞いていない難易度は入れない＝前の自己ベストを知らない
    b.p.record(lid, r, 'write', 'x', T0)
    assert b.p.state(lid)['lastExport']['changed'] == 0
    b.p.skip(lid, b.song(lid, 1), T0 + 5)
    assert b.p.state(lid)['lastExport']['changed'] == 1
    b.p.save(lid, {'diffs': 'one'}, T0 + 9)                  # 難易度を決めるリストに変えても、曲だけの行は同じ物が出る
    assert b.p.state(lid)['lastExport']['changed'] == 0


def test_bplist_difficulties():
    c = lambda i, diff='', mode='': {'hash': h(i), 'song': 's', 'mapper': 'm', 'mode': mode, 'difficulty': diff}
    f = lambda *xs: bplist.build(xs, 't', 'd')['songs']
    assert f(c(1), c(1, 'Expert', 'Standard')) == f(c(1, 'Expert', 'Standard'), c(1)) == f(c(1, 'Expert', 'Standard'))   # 同じ曲の、難易度つきの行を残す
    assert f(c(1, 'ExpertPlus', 'OneSaber')) == [{'hash': h(1), 'songName': 's', 'levelAuthorName': 'm', 'difficulties': [{'characteristic': 'OneSaber', 'name': 'expertPlus'}]}]
    assert 'difficulties' not in f(c(1), c(1))[0] and len(f(c(1), c(1), c(2))) == 2


# ---- ランク外の曲の記録 ----

def test_every_known_difficulty_is_asked(b, monkeypatch):
    b.map(0), b.map(1, 'ss', diff='Hard')                    # 0 は BeatLeader・1 は ScoreSaber だけでランク
    lid = b.p.create('x')
    b.p.add(lid, refs(['B0', mid(1, 'Hard', 'ss')]), now=T0)
    loose(b, lid, 8, 9)
    saver(b, 0, ('Standard', 'Easy'))
    assert b.p.to_ask() == []                                # ランクの難易度のある曲は聞かない・難易度の分からない曲は聞けない
    s = view(b, lid)
    assert s['曲8']['unasked'] and not s['曲8']['ranked'] and s['曲8']['stars'] is None and not s['曲0']['unasked']
    saver(b, 8, ('OneSaber', 'Hard'), ('Standard', 'Expert'), ('Standard', 'ExpertPlus'))
    saver(b, 9, ('Lightshow', 'Easy'), notes=0)
    k = lambda i, d, m='Standard': (h(i), m, d)
    assert b.p.to_ask() == [k(8, 'ExpertPlus'), k(8, 'Expert'), k(8, 'Hard', 'OneSaber')]   # 難易度ごとに1回（ノーツの無い難易度は聞かない）
    b.s.update({'ss_player_id': ''})
    assert k(1, 'Hard') in b.p.to_ask()                      # ScoreSaber の記録を取っていない人には、BeatLeader に聞く
    b.s.update({'ss_player_id': SS_ME})
    b.p.save_record(ME, k(8, 'ExpertPlus'), None, T0 + 5)
    assert view(b, lid)['曲8']['unasked']                    # まだ聞いていない難易度がある
    assert b.p.to_ask()[-1] == k(8, 'ExpertPlus')            # 聞いたのが古い順
    b.p.save_record(ME, k(8, 'Expert'), rec(T0 - 9 * DAY, 0.9, last=T0 - DAY), T0 + 5)
    b.p.save_record(ME, k(8, 'Hard', 'OneSaber'), rec(T0 - 3 * DAY, 0.95), T0 + 6)
    x = view(b, lid)['曲8']
    assert not x['unasked'] and (x['best'], x['bestDiff'], x['last']) == (0.9, {'mode': 'Standard', 'difficulty': 'Expert'}, T0 - DAY)
    _, _, r = b.p.export(lid)
    monkeypatch.setattr(practice, 'MAX_ASK', 2)
    assert b.p.to_ask() == [k(8, 'ExpertPlus'), k(8, 'Expert')]
    b.p.remove(lid, b.song(lid, 8))                          # 今回のプレイリストに無い曲は聞かない
    assert b.p.to_ask() == []
    b.p.record(lid, r, 'write', 'x', T0 + 11)
    assert len(b.p.to_ask()) == 2                            # 最後に出力した中身にある曲は聞く


def test_unranked_marks(b):
    lid = b.p.create('x')
    loose(b, lid, 8)
    saver(b, 8, ('Standard', 'Expert'), ('Standard', 'ExpertPlus'), ('Standard', 'Hard'))
    k = lambda d: (h(8), 'Standard', d)

    def mark():
        x = b.p.state(lid)['items'][0]
        return x['mark'], x['diff'] and round(x['diff'], 4), (x.get('markDiff') or {}).get('difficulty')
    b.p.save_record(ME, k('Expert'), rec(T0 - DAY, 0.8), T0 + 100)     # 初めて聞いて、入れる前の自己ベストと分かった
    b.p.save_record(ME, k('ExpertPlus'), None, T0 + 100)
    assert mark() == (None, None, None)
    b.p.save_record(ME, k('Hard'), rec(T0 + 50, 0.9), T0 + 100)        # 初めて聞いた時には、もう出していた
    assert mark() == ('newBest', None, 'Hard')
    b.p.save_record(ME, k('ExpertPlus'), rec(T0 + 200, 0.7), T0 + 300)
    assert mark() == ('firstClear', None, 'ExpertPlus')
    b.p.save_record(ME, k('Expert'), rec(T0 + 200, 0.85), T0 + 300)
    assert mark() == ('improved', 0.05, 'Expert')


def test_replay_of_the_shown_difficulty(b):
    songs(b, 2)
    b.map(0, 'ss'), b.map(0, 'ss', diff='Hard')
    b.score(mid(0, 'Hard'), T0 - DAY), b.score('B0', T0 - 9 * DAY), b.score('S0', T0 - 9 * DAY)
    lid = b.p.create('x')
    b.p.add(lid, refs(['B0', 'B1']), now=T0)
    loose(b, lid, 8, 9)
    k = lambda i, d: (h(i), 'Standard', d)
    assert b.p.replay_keys(lid, b.song(lid, 0), 'bl') == [k(0, 'Hard')]      # 一覧に出している自己ベスト
    assert b.p.replay_keys(lid, b.song(lid, 0), 'ss') == [k(0, 'ExpertPlus')]   # 取り先ごとに、自己ベストのある難易度
    assert b.p.replay_keys(lid, b.song(lid, 1), 'bl') == []                  # どの難易度も自己ベストが無いと分かっている
    assert len(b.p.replay_keys(lid, b.song(lid, 1), 'ss')) == 5
    saver(b, 8, ('Standard', 'Expert'), ('Standard', 'Hard'))
    assert b.p.replay_keys(lid, b.song(lid, 8), 'bl') == [k(8, 'Expert'), k(8, 'Hard')]   # まだ聞いていない難易度を、難しい順に
    b.p.save_record(ME, k(8, 'Expert'), None, T0)
    assert b.p.replay_keys(lid, b.song(lid, 8), 'bl') == [k(8, 'Hard')]
    assert b.p.replay_keys(lid, b.song(lid, 9), 'bl') == [k(9, d) for d in ALL[::-1]]     # 難易度の分からない曲は、両手の全部
    assert err(b.p.replay_keys, lid, 99, 'bl') == 'no-song'


# ---- 取り込む・探す ----

def test_import_songs(w, monkeypatch):
    for i, top in ((0, 5.0), (1, 12.0)):
        for j, d in enumerate(ALL):
            w.map(i, diff=d, stars=top - 4 + j)
    w.score('B0', T0, 0.9)                                                            # クリアしてきた★の上限（5）は使わない
    w.saver.add(h(2), 'ランク外', diffs=[('OneSaber', 'Hard')])
    w.file('a.bplist', [{'hash': h(0), **spec('easy')}, {'hash': h(1), **spec('expert')}, {'hash': h(2)}, {'hash': h(3), 'songName': '名前だけ'}, {'hash': h(4)}])
    lid = w.p.create('x')
    no = w.open(lid, 'a')
    assert w.saver.calls == [[h(2), h(3), h(4)]]
    r = w.c.preview(no)
    got = lambda r: {s['hash']: [(p['mode'], p['difficulty'], p['starsMin'], p['stars'], p['has']) for p in s['picks']] or s['why'] for s in r['songs']}
    assert r['cond'] == {'starMin': None, 'starMax': None} and (r['modes'], r['spec'], r['unranked']) == ([], False, 0)   # 難易度の条件は出さない
    assert got(r) == {h(0): [('', '', 1.0, 5.0, False)], h(1): [('', '', 8.0, 12.0, False)], h(2): [('', '', None, None, False)],
                      h(3): [('', '', None, None, False)], h(4): 'missing'}             # 名前が分かれば入る
    assert got(w.c.preview(no, {'starMin': 6, 'starMax': 9})) == {h(0): 'stars', h(1): [('', '', 8.0, 12.0, False)], h(2): 'unranked', h(3): 'unranked', h(4): 'missing'}
    assert err(w.c.preview, no, {'modes': ['Standard']}) == 'bad-request' and err(w.c.preview, no, {'starMin': 'x'}) == 'bad-value'
    assert w.c.put(no, None, off=[1]) == {'added': 3, 'already': 0}
    assert [(s['name'], s['whole'], s['bpm'], s['duration']) for s in w.p.state(lid)['songs']] == [('曲0', True, 180, 120), ('ランク外', True, 174.0, 151), ('名前だけ', True, None, None)]
    assert {(r['mode'], r['difficulty'], r['notes'], r['added_from']) for r in w.st.q('SELECT * FROM practice_songs')} == {('', '', None, 'playlist:a')}
    r = w.c.preview(no)
    assert [p['has'] for s in r['songs'] for p in s['picks']] == [True, False, True, True] and r['room'] == 497
    assert w.p.to_ask() == [(h(2), 'OneSaber', 'Hard')]
    monkeypatch.setattr(pc, 'MAX_SONGS', 4), monkeypatch.setattr(practice, 'MAX_SONGS', 4)
    assert w.c.preview(no)['room'] == 1 and w.c.put(no, None) == {'added': 1, 'already': 3}


def test_import_favorites_without_a_name(w, tmp_path, monkeypatch):
    path = tmp_path / 'PlayerData.dat'
    monkeypatch.setenv('BLN_PLAYER_DATA', str(path))
    path.write_text(json.dumps(favorites_data([level(0), level(1)])), encoding='utf-8')
    w.map(0, diff='Hard')
    w.saver.fails = ['offline'] * 3
    lid = w.p.create('x')
    no = w.wait(w.c.open(lid, w.c.playlists()['playlists'][0]['no'])['import'])
    assert [(s['name'], s['why']) for s in w.c.preview(no)['songs']] == [('曲0', None), ('', 'unasked')]   # 名前の分からない曲は入らない
    assert w.c.put(no, None)['added'] == 1


def test_find_songs(w):
    for i in range(3):
        for j, d in enumerate(ALL):
            w.map(i, diff=d, stars=3 + j + i)
    w.map(3, 'ss', stars=6.0), w.map(3, 'ss', diff='Easy', stars=2.0)
    w.map(1, mode='OneSaber', stars=1.5)
    lid = w.p.create('x')
    w.p.add(lid, refs(['B1']), now=T0)
    r = w.c.find(lid, '曲')
    assert r['cond'] == {'starMin': None, 'starMax': None} and r['modes'] == [] and r['room'] == 499
    assert [(s['name'], [(p['difficulty'], p['starsMin'], p['stars'], p['source'], p['has']) for p in s['picks']]) for s in r['songs']] == [
        ('曲0', [('', 3, 7, 'bl', False)]), ('曲1', [('', 1.5, 8, 'bl', True)]), ('曲2', [('', 5, 9, 'bl', False)]), ('曲3', [('', 2.0, 6.0, 'ss', False)])]
    got = r['songs']
    r = w.c.find(lid, '曲', {'starMin': 8.5, 'starMax': None})
    assert [s['name'] for s in r['songs']] == ['曲2'] and r['hidden'] == 3
    w.p.add(lid, [(p['source'], p['id']) for s in got for p in s['picks']], 'find', T0)
    assert sorted(rows_of(w, lid)) == [(i, '', '') for i in range(4)]


# ---- 口（serve.py） ----

def test_api(server, data):
    lid = ok(server, 'practice/create', {'name': '曲だけ'})['id']
    items = call(server, 'recommend')['items']
    r = ok(server, 'practice/set-songs', {'id': lid, 'preset': 'p1'})
    assert [x['hash'] for x in r['songs']] == list(dict.fromkeys(c['hash'] for c in items)) and {(x['difficulty'], x['mode'], x['has']) for x in r['songs']} == {('', '', False)}
    assert all(x['starsMin'] <= x['stars'] and x['source'] == 'bl' for x in r['songs'])
    out = ok(server, 'practice/songs/add', {'to': lid, 'preset': 'p1', 'songs': [{'source': 'bl', 'id': x['id']} for x in r['songs'][:3]]})
    assert out['added'] == 3 and out['practice'] == [{'id': lid, 'name': '曲だけ', 'songs': 3}]
    assert [x['has'] for x in ok(server, 'practice/set-songs', {'id': lid, 'preset': 'p1'})['songs']][:4] == [True] * 3 + [False]
    pl = read_json(ok(server, 'practice/export', {'id': lid})['path'])
    assert len(pl['songs']) == 3 and not any('difficulties' in s for s in pl['songs']) and '課題曲 3曲' in pl['playlistDescription']
    assert json.loads(ok(server, 'practice/export/file', {'id': lid})['text'])['songs'] == pl['songs']
    assert all('difficulties' in s for s in read_json(ok(server, 'export')['path'])['songs'])                  # 点を取るためのセットは今までどおり
    r = ok(server, 'practice/save', {'id': lid, 'changes': {'diffs': 'one'}})
    assert r['list']['diffs'] == 'one' and all(s['whole'] for s in r['songs'])
    for bad in (None, 'none', True, ['song'], 1):
        assert call(server, 'practice/save', {'id': lid, 'changes': {'diffs': bad}})['error'] == 'bad-request'


def test_replay_api(server, data, monkeypatch):
    """自己ベストを出した難易度のリプレイを開く。自己ベストの分からない曲は、分かっている難易度を前から順に調べる（見つかったら、そこまで）"""
    from core.fetch.my_replay import Found
    from fakereplays import fake_replays
    fake_beatsaver(serve, monkeypatch)
    fbl, _ = fake_replays(serve, monkeypatch)
    opened = []
    monkeypatch.setattr(serve, 'open_browser', opened.append)
    lid = ok(server, 'practice/create', {'name': 'x'})['id']
    ok(server, 'practice/songs/add', {'to': lid, 'songs': [{'source': 'bl', 'id': 'LB001'}]})
    with serve.STORE.tx() as t:
        t.conn.execute('INSERT INTO beatsaver_maps VALUES(?,?,?)', ('e' * 40, T0, json.dumps({'name': 'x', 'mapper': 'm', 'bpm': 1, 'duration': 1, 'diffs': [
            {'mode': 'Standard', 'difficulty': d, 'notes': 5, 'nps': 1, 'njs': 1} for d in ('Expert', 'Hard', 'Easy')]})))
    serve.PRACTICE.put(lid, {('e' * 40, '', ''): info(1), ('f' * 40, '', ''): info(2)}, 'x')
    ranked, a, c = [s['song'] for s in ok(server, 'practice/get', {'id': lid})['songs']]
    q = lambda name, song: call(server, name, {'list': lid, 'song': song, 'to': 'bl'})
    asked = []

    def ask(to, key, pid):                                   # e の Hard だけに自己ベストがある
        asked.append(key[2])
        return Found('ok', 777, True) if key[0][0] == 'e' and key[2] == 'Hard' else Found('none', None, True)
    monkeypatch.setattr(serve.MY_REPLAYS, '_ask', ask)
    assert q('replay/find', ranked)['state'] == 'ok' and asked == [] and q('open/replay', ranked)['ok'] and len(opened) == 1
    assert q('replay/find', a) == {'ok': True, 'state': 'ok', 'sure': True} and asked == ['Expert', 'Hard']
    assert q('open/replay', a)['ok'] and opened[-1].endswith('=777') and asked == ['Expert', 'Hard']            # 調べた答えを使う
    assert q('replay/find', c)['state'] == 'none' and asked[2:] == list(ALL[::-1]) and q('open/replay', c)['error'] == 'no-replay'

    def offline(to, key, pid):
        from core.fetch.http import NetError
        asked.append(key[2])
        raise NetError('offline')
    asked.clear()
    serve.MY_REPLAYS._seen.clear()
    monkeypatch.setattr(serve.MY_REPLAYS, '_ask', offline)
    assert q('replay/find', c) == {'ok': True, 'state': 'unknown', 'sure': False} and len(asked) == 1           # つながらなければ、残りは調べない


# ---- 移行 10 ----

def test_migration_from_v9(tmp_path):
    """今あるリストは難易度を決めないリストになる。自分で「同じ曲の違う難易度も」にしたリストだけはそのまま"""
    p = tmp_path / 'data' / 'blnext.db'
    p.parent.mkdir()
    c = sqlite3.connect(str(p), isolation_level=None)
    c.row_factory = sqlite3.Row
    for i in range(9):
        for stmt in db._split_sql(db.MIGRATIONS[i]):
            c.execute(stmt)
    c.execute("INSERT INTO meta(key, value) VALUES('schema_version', '9')")
    for i, one in ((1, 1), (2, 0)):
        c.execute("INSERT INTO practice_lists(list_id, name, size, pick, filename, position, one_diff, cover) VALUES(?, 'x', 5, 'stale', ?, ?, ?, 'my-1.png')", (i, 'f%d' % i, i, one))
        for d in ('Expert', 'Hard'):
            c.execute("INSERT INTO practice_songs(list_id, hash, mode, difficulty, song_name) VALUES(?, ?, 'Standard', ?, '曲1')", (i, h(1), d))
        c.execute('INSERT INTO practice_current VALUES(?, 100, ?)', (i, json.dumps({'items': [{'song': 2 * i, 'why': 'stale', 'n': 0, 'at': 100, 'best': {}}], 'skipped': []})))
    before = [dict(r) for r in c.execute('SELECT * FROM practice_songs')]
    c.close()
    x = Box(tmp_path)
    try:
        assert x.st.meta('schema_version') == str(len(db.MIGRATIONS)) and [(y['id'], y['diffs'], y['songs']) for y in x.p.lists()] == [(1, 'song', 1), (2, 'all', 2)]
        assert x.st.q('SELECT * FROM practice_songs') == before and [r['cover'] for r in x.st.q('SELECT cover FROM practice_lists')] == ['my-1.png'] * 2
        st = x.p.state(1)
        assert [i['song'] for i in st['items']] == [1] and st['list']['madeAt'] == 100 and [i['song'] for i in x.p.state(2)['items']] == [4]
        assert x.p.export(1)[1][0]['difficulty'] == '' and x.p.export(2)[1][0]['difficulty'] == 'Hard'
    finally:
        x.st.close()
        x.sst.close()
