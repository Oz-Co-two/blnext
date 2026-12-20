# 課題曲リストの曲を集める（core/practice_collect.py・serve.py の practice/import/*・practice/find。v2.1.0 の第2段階）: ★の範囲に入る難易度は全部・
# ランク外の曲の難易度の決め方・指定の無い曲・BeatSaver で調べる（作り物）・数と訳・画面から受け取る物の守り・ゲームのお気に入り・探す。ネットに出ない
import json
import time

import pytest

import serve
from core import playlist_files, practice_collect as pc
from core.practice import PracticeError
from fakebeatsaver import ALL, FakeBeatSaver, fake_beatsaver, song
from fakebl import _hash
from practicedata import favorites_data
from test_practice import DAY, ME, SS_ME, T0, Box, err, h, refs
from test_practice_serve import make, ok
from test_serve_data import built, call, data, server   # noqa: F401（fixture）

STD = [('Standard', d) for d in ALL]


# ---- 難易度の決め方（choose） ----

COND = {'starMin': None, 'starMax': None, 'specOnly': True, 'modes': ['Standard'], 'unranked': 'spec'}


def s_(stars=(), spec=(), missing=False):
    """stars は {鍵: ★ か None（ランク外と分かっている）}"""
    return {'spec': list(spec), 'missing': missing, 'diffs': {k: {'stars': v} for k, v in {**dict.fromkeys(spec), **dict(stars)}.items()}}


def pick(song, **c):
    got, why = pc.choose(song, {**COND, **c})
    return [d[1] if d[0] == 'Standard' else d for d in got] or why


def test_every_ranked_difficulty_in_the_range():
    s = s_(zip(STD, (2.0, 3.5, 5.0, 7.004, 9.0)))
    assert pick(s) == ['ExpertPlus', 'Expert', 'Hard', 'Normal', 'Easy']          # 範囲が空なら全部（難しい順）
    assert pick(s, starMin=3.5, starMax=7.0) == ['Expert', 'Hard', 'Normal']      # 端は入る（画面に出る小数2桁で比べる）
    assert pick(s, starMax=1) == 'stars' and pick(s, starMin=9.01) == 'stars'
    s = s_(zip(STD, (2.0, 3.5, 5.0, 7.0, 9.0)), spec=[STD[4], STD[2]])
    assert pick(s, starMax=8) == ['Hard']                                         # 指定された難易度だけ
    assert pick(s, starMax=8, specOnly=False) == ['Expert', 'Hard', 'Normal', 'Easy']
    s = s_({STD[4]: 9.0}, spec=STD)                                               # ランクの難易度があれば、範囲の外でもランク外の決め方にはしない
    assert pick(s, starMax=8) == 'stars' and pick(s) == ['ExpertPlus']
    s = s_({STD[4]: 9.0}, spec=[STD[2]])                                          # 指定した難易度がランクでない曲は、ランク外の決め方
    assert pick(s, starMax=8) == ['Hard']


def test_modes():
    one = ('OneSaber', 'Expert')
    s = s_({STD[4]: 8.0, one: 5.0})
    assert pick(s) == ['ExpertPlus'] and pick(s, modes=['OneSaber']) == [one] and pick(s, modes=['OneSaber', 'Standard']) == ['ExpertPlus', one]
    assert pick(s, modes=['Lawless']) == 'mode' and pick(s, modes=[]) == 'mode'


def test_unranked_rules():
    s = s_(spec=[STD[3]], stars={d: None for d in STD})
    assert pick(s) == ['Expert'] and pick(s, specOnly=False) == ['Expert'] and pick(s, unranked='top', specOnly=False) == ['ExpertPlus']
    assert pick(s, unranked='none') == 'unranked'
    s = s_({d: None for d in STD[:4]})                                            # 指定の無い曲: 初めの決め方でも一番上が入る
    assert pick(s) == ['Expert'] and pick(s, unranked='ExpertPlus') == ['Expert'] and pick(s, unranked='Normal') == ['Normal']
    assert pick(s_({STD[4]: None}), unranked='Hard') == 'nodiff'                  # その難易度もその下も無い
    s = s_({STD[4]: None, STD[0]: None, ('OneSaber', 'Hard'): None, ('OneSaber', 'Easy'): None})
    assert pick(s, modes=['Standard', 'OneSaber'], unranked='Expert') == ['Easy', ('OneSaber', 'Hard')]   # モードごとに
    assert pick(s_()) == 'unasked' and pick(s_(missing=True)) == 'missing' and pick(s_(spec=[STD[1]], missing=True)) == ['Normal']


def test_conditions_from_the_screen():
    d = dict(COND)
    assert pc.check_cond(None, d) == d and pc.check_cond({'starMax': 7.5}, d)['starMax'] == 7.5 and pc.check_cond({'starMax': None}, {**d, 'starMax': 5})['starMax'] is None
    for bad in ('x', [], {'x': 1}, {'specOnly': 1}, {'unranked': 'Insane'}, {'unranked': ['top']}, {'modes': 'Standard'}, {'modes': [1]}, {'modes': None}):
        assert err(pc.check_cond, bad, d) == 'bad-request', bad
    for bad in ({'starMin': '5'}, {'starMin': True}, {'starMax': float('nan')}, {'starMax': -1}, {'starMin': 1e9}):
        assert err(pc.check_cond, bad, d) == 'bad-value', bad


# ---- 取り込み（Collector） ----

class World(Box):
    """作り物の Beat Saber のフォルダ・BeatSaver つきの Box。曲 i の hash は h(i)"""

    def __init__(self, tmp_path, monkeypatch):
        super().__init__(tmp_path)
        from core.fetch import beatsaver
        monkeypatch.setattr(beatsaver, 'INTERVAL', 0)
        monkeypatch.setattr(beatsaver, 'RETRY_WAIT', 0)
        self.dir = tmp_path / 'BS' / 'Playlists'
        self.dir.mkdir(parents=True)
        self.s.update({'beat_saber_dir': str(tmp_path / 'BS')}, trusted=True)
        self.saver = FakeBeatSaver()
        self.c = pc.Collector(self.p, beatsaver.BeatSaver(lambda: self.st, 'blnext/test', opener=self.saver))

    def file(self, name, songs, **kw):
        (self.dir / name).write_text(json.dumps({'playlistTitle': name.split('.')[0], 'songs': songs, **kw}), encoding='utf-8')

    def open(self, lid, title):
        """題名のプレイリストを開いて、調べ終わるまで待つ → 取り込みの番号"""
        no = next(x['no'] for x in self.c.playlists()['playlists'] if x['title'] == title)
        return self.wait(self.c.open(lid, no)['import'])

    def wait(self, no):
        end = time.time() + 10
        while self.c.progress(no)['running']:
            assert time.time() < end
            time.sleep(0.005)
        return no


@pytest.fixture
def w(tmp_path, monkeypatch):
    x = World(tmp_path, monkeypatch)
    yield x
    x.st.close()
    x.sst.close()


def spec(*names, mode='Standard'):
    return {'difficulties': [{'characteristic': mode, 'name': n} for n in names]}


def rows(r):
    return {s['hash']: [p['difficulty'] for p in s['picks']] or s['why'] for s in r['songs']}


def test_import_ranked_songs_with_the_range(w):
    for i in range(3):
        for d, st in zip(ALL, (2, 3, 5, 7, 9 + i)):
            w.map(i, diff=d, stars=st + i / 10)
    w.map(3, 'ss', stars=6.5)
    w.map(4), w.map(4, 'ss', stars=1.0)
    w.score('B1ExpertStandard', T0, 0.9), w.score('B2', T0, 0.5, mods='NF')          # クリアしてきた★の一番上 = 7.1（NF は数えない）
    w.file('全部指定.bplist', [{'hash': h(i).upper(), **spec('easy', 'normal', 'hard', 'expert', 'expertPlus')} for i in range(3)]
           + [{'hash': h(3), **spec('expertPlus')}, {'hash': h(4), **spec('expertPlus')}])
    lid = w.new('x')
    no = w.open(lid, '全部指定')
    r = w.c.preview(no)
    assert w.saver.calls == []                                                       # 全部ランクの曲なら BeatSaver には聞かない
    assert r['cond'] == {'starMin': None, 'starMax': 7.1, 'specOnly': True, 'modes': ['Standard'], 'unranked': 'top'}
    assert rows(r) == {h(0): ['Expert', 'Hard', 'Normal', 'Easy'], h(1): ['Expert', 'Hard', 'Normal', 'Easy'], h(2): ['Hard', 'Normal', 'Easy'],
                       h(3): ['ExpertPlus'], h(4): ['ExpertPlus']}
    p = {s['hash']: s['picks'][0] for s in r['songs']}
    assert (p[h(3)]['source'], p[h(3)]['stars'], p[h(4)]['source'], p[h(4)]['stars']) == ('ss', 6.5, 'bl', 5.04)   # ★は BeatLeader を先に
    assert r['spec'] and r['unranked'] == 0 and r['room'] == 500 and r['modes'] == ['Standard']
    cond = {'starMin': 5, 'starMax': 7.1}
    assert w.c.put(no, cond, off=[1]) == {'added': 5, 'already': 0}
    st = w.p.state(lid)
    assert [(s['name'], s['difficulty']) for s in st['songs']] == [('曲0', 'Expert'), ('曲0', 'Hard'), ('曲2', 'Hard'), ('曲3', 'ExpertPlus'), ('曲4', 'ExpertPlus')]
    assert len(st['items']) == 4 and st['songs'][0]['notes'] == 500 and st['songs'][0]['mapper'] == 'マッパー'
    assert {x['added_from'] for x in w.st.q('SELECT added_from FROM practice_songs')} == {'playlist:全部指定'}
    r = w.c.preview(no, cond)                                                         # もう入っている分が分かる
    assert [[p['has'] for p in s['picks']] for s in r['songs']] == [[True, True], [False, False], [True], [True], [True]] and r['room'] == 495
    assert w.c.put(no, cond) == {'added': 2, 'already': 5}


def test_import_unranked_songs_from_beatsaver(w):
    w.map(0)
    w.saver.add(h(1), 'ランク外1', diffs=[('Standard', d) for d in ALL[:4]] + [('Lightshow', 'ExpertPlus')])
    w.saver.add(h(2), 'ランク外2', diffs=[('OneSaber', 'Hard')])
    w.file('指定なし.bplist', [{'hash': h(i), 'songName': '名前%d' % i, 'levelAuthorName': 'M%d' % i} for i in range(4)])
    lid = w.new('x')
    no = w.open(lid, '指定なし')
    assert w.saver.calls == [[h(1), h(2), h(3)]]
    assert w.c.progress(no) == {'import': no, 'title': '指定なし', 'fav': False, 'skipped': 0, 'songs': 4, 'cut': False, 'running': False, 'done': 3, 'total': 3, 'error': None, 'left': 0}
    r = w.c.preview(no)
    assert rows(r) == {h(0): ['ExpertPlus'], h(1): ['Expert'], h(2): 'mode', h(3): 'missing'}   # 指定が無くても、初めの値のままで入る
    assert not r['spec'] and r['unranked'] == 2 and r['modes'] == ['Standard', 'OneSaber', 'Lightshow'] and r['cond']['modes'] == ['Standard']
    assert r['cond']['starMax'] is None and [s['name'] for s in r['songs']] == ['曲0', 'ランク外1', 'ランク外2', '名前3']
    c = {'modes': ['Standard', 'OneSaber'], 'unranked': 'Normal'}
    assert rows(w.c.preview(no, c)) == {h(0): ['ExpertPlus'], h(1): ['Normal'], h(2): 'nodiff', h(3): 'missing'}
    assert rows(w.c.preview(no, {**c, 'unranked': 'none'}))[h(1)] == 'unranked'
    w.c.put(no, {'modes': ['Standard', 'OneSaber'], 'unranked': 'top'})
    s = {x['name']: x for x in w.p.state(lid)['songs']}
    x = s['ランク外1']
    assert (x['difficulty'], x['notes'], x['nps'], x['njs'], x['bpm'], x['duration'], x['mapper'], x['ranked'], x['unasked']) == ('Expert', 600, 5.5, 16, 174.0, 151, 'Mapper S', False, True)
    assert s['ランク外2']['mode'] == 'OneSaber' and len(s) == 3
    w.open(lid, '指定なし')                                                            # 二度目は聞かない
    assert len(w.saver.calls) == 1


def test_import_when_beatsaver_cannot_be_asked(w):
    """通信できなくても、難易度の指定があればプレイリストの情報だけで入れられる"""
    w.file('a.bplist', [{'hash': h(1), 'songName': '名前1', 'levelAuthorName': 'M1', **spec('expert', 'hard')}, {'hash': h(2), 'songName': '名前2'}])
    w.saver.fails = ['offline'] * 3
    lid = w.new('x')
    no = w.open(lid, 'a')
    p = w.c.progress(no)
    assert (p['error'], p['left'], p['running']) == ('offline', 2, False)
    assert rows(w.c.preview(no)) == {h(1): ['Expert'], h(2): 'unasked'}
    assert w.c.put(no, None)['added'] == 1
    x = w.p.state(lid)['songs'][0]
    assert (x['name'], x['mapper'], x['notes'], x['nps']) == ('名前1', 'M1', None, None)
    w.saver.add(h(2), '名前2')
    w.c.retry(no)                                                                     # もう一度調べる
    w.wait(no)
    assert w.c.progress(no)['left'] == 0 and w.c.progress(no)['error'] is None and rows(w.c.preview(no))[h(2)] == ['ExpertPlus']


def test_lookup_can_be_cancelled(w):
    w.file('a.bplist', [{'hash': h(i)} for i in range(120)])
    for i in range(120):
        w.saver.add(h(i), 'x')
    lid = w.new('x')
    w.saver.hook = lambda: len(w.saver.calls) == 2 and w.c.stop()
    no = w.open(lid, 'a')
    p = w.c.progress(no)
    assert (p['error'], p['done'], p['total'], p['left']) == ('cancelled', 100, 120, 20) and len(w.saver.calls) == 2
    assert sum(1 for v in rows(w.c.preview(no)).values() if v == ['ExpertPlus']) == 100
    w.saver.hook = None
    w.c.retry(no)
    w.wait(no)
    assert w.c.progress(no)['left'] == 0 and [len(c) for c in w.saver.calls] == [50, 50, 20]
    assert w.c.cancel(no)['import'] == no                                             # 終わった後に押しても困らない


def test_only_numbers_choose_the_file(w):
    w.file('a.bplist', [{'hash': h(0)}])
    w.file('own.bplist', [{'hash': h(0)}], customData={'syncURL': 'blnext://playlist/x'})
    lid = w.new('x')
    first = w.c.playlists()['playlists']
    assert [(x['title'], x['own'], x['songs']) for x in first] == [('a', False, 1), ('own', True, 1)] and set(first[0]) == {'no', 'title', 'folder', 'songs', 'own', 'fav'}
    second = w.c.playlists()['playlists']
    for bad in (first[0]['no'], None, 'a.bplist', str(w.dir / 'a.bplist'), True, -1, [second[0]['no']], 1.0):   # 前の一覧の番号・場所
        assert err(w.c.open, lid, bad) == 'no-playlist', bad
    assert err(w.c.open, 99, second[0]['no']) == 'no-list'
    for f in (w.c.progress, w.c.cancel, w.c.retry, w.c.preview):
        assert err(f, 1) == 'no-import' and err(f, None) == 'no-import'
    (w.dir / 'a.bplist').unlink()
    assert err(w.c.open, lid, second[0]['no']) == 'bad-playlist'                      # 一覧を出した後に消えた
    no = w.open(lid, 'own')
    for bad in ('x', [True], ['0'], None):
        assert err(w.c.put, no, None, bad) == 'bad-request', bad
    assert err(w.c.put, no, {'unranked': 'none'}) == 'bad-request'                    # 入る曲が無い


def test_folder_not_set(w, tmp_path):
    w.s.reset(['beat_saber_dir'])
    assert err(w.c.playlists) == 'no-beat-saber-dir'
    w.s.update({'beat_saber_dir': str(tmp_path / 'gone')}, trusted=True)
    assert err(w.c.playlists) == 'beat-saber-dir-missing'
    (tmp_path / 'new').mkdir()
    w.s.update({'beat_saber_dir': str(tmp_path / 'new')}, trusted=True)               # Playlists がまだ無い
    assert w.c.playlists() == {'playlists': [], 'unread': 0, 'more': False}


def test_too_many_songs_adds_nothing(w, monkeypatch):
    from core import practice
    monkeypatch.setattr(practice, 'MAX_SONGS', 3)
    monkeypatch.setattr(pc, 'MAX_SONGS', 3)
    w.file('a.bplist', [{'hash': h(i), **spec('expert')} for i in range(4)])
    lid = w.new('x')
    no = w.open(lid, 'a')
    assert w.c.preview(no)['room'] == 3
    assert err(w.c.put, no, None) == 'too-many-songs' and w.p.state(lid)['songs'] == []
    assert w.c.put(no, None, off=[0])['added'] == 3


# ---- ゲームの中でお気に入りにした曲 ----

@pytest.fixture
def fav(tmp_path, monkeypatch):
    """作り物のお気に入りを置く関数（遊ぶ人ごとの曲の名前の並び）→ ファイル"""
    path = tmp_path / 'PlayerData.dat'
    monkeypatch.setenv('BLN_PLAYER_DATA', str(path))

    def put(*players):
        path.write_text(json.dumps(favorites_data(*players)), encoding='utf-8')
        return path
    return put


def level(i):
    return 'custom_level_' + h(i).upper()


def test_favorites_are_first_in_the_list(w, fav):
    w.file('a.bplist', [{'hash': h(0)}])
    titles = lambda: [(x['title'], x['songs'], x['fav']) for x in w.c.playlists()['playlists']]
    assert titles() == [('a', 1, False)]                                              # ファイルが無い
    fav(['BeatSaber'], [])
    assert titles() == [('a', 1, False)]                                              # 入れられる曲が無い
    fav([level(0), 'BeatSaber', level(1) + ' WIP'], [level(0), level(2)])
    r = w.c.playlists()['playlists']
    assert titles() == [('', 3, True), ('a', 1, False)] and set(r[0]) == set(r[1])    # 一番上。題名は画面が付ける・場所は出さない
    (w.dir / 'a.bplist').unlink()
    assert titles() == [('', 3, True)]                                                # Playlists が空でも出る
    w.s.reset(['beat_saber_dir'])
    assert err(w.c.playlists) == 'no-beat-saber-dir'                                  # フォルダを選ぶのが先（今までどおり）


def test_import_favorites(w, fav):
    for i in (0, 1):
        for d, st in zip(ALL, (2, 3, 5, 7, 9 + i)):
            w.map(i, diff=d, stars=st)
        w.map(i, diff='Expert', mode='OneSaber', stars=4)
    w.score('B1ExpertStandard', T0, 0.9)                                              # クリアしてきた★の一番上 = 7
    w.saver.add(h(5), 'ランク外', diffs=[('Standard', 'Hard'), ('Standard', 'Expert')])
    path = fav([level(1), level(5) + ' WIP', 'BeatSaber', level(6)], [level(0), level(1), 'Escape'])
    before = path.read_bytes()
    lid = w.new('x')
    no = w.wait(w.c.open(lid, w.c.playlists()['playlists'][0]['no'])['import'])
    j = w.c.progress(no)
    assert (j['fav'], j['title'], j['songs'], j['skipped'], j['cut'], j['left']) == (True, '', 4, 2, False, 0)
    assert w.saver.calls == [[h(5), h(6)]]                                            # 手元に無い曲だけを、hash で調べる
    r = w.c.preview(no)                                                               # 難易度の指定の無いプレイリストと同じ初めの値
    assert r['cond'] == {'starMin': None, 'starMax': 7, 'specOnly': True, 'modes': ['Standard'], 'unranked': 'top'} and not r['spec']
    assert rows(r) == {h(1): ['Expert', 'Hard', 'Normal', 'Easy'], h(5): ['Expert'], h(6): 'missing', h(0): ['Expert', 'Hard', 'Normal', 'Easy']}
    # 2曲だけ選ぶ: 入れない曲は、範囲の外の曲も全部送られてくる。条件で入らない曲に印があっても入らない
    cond = {'starMin': 6, 'starMax': 8}
    assert rows(w.c.preview(no, cond)) == {h(1): ['Expert'], h(5): ['Expert'], h(6): 'missing', h(0): ['Expert']}
    assert w.c.put(no, cond, off=[0]) == {'added': 2, 'already': 0}
    assert {(s['hash'], s['difficulty']) for s in w.p.state(lid)['songs']} == {(h(5), 'Expert'), (h(0), 'Expert')}
    assert {x['added_from'] for x in w.st.q('SELECT added_from FROM practice_songs')} == {'favorites'}
    assert path.read_bytes() == before
    w.file('a.bplist', [{'hash': h(0)}, {'levelid': 'BeatSaber'}])                    # ほかのプレイリストでは数えない（今までどおり）
    j = w.c.progress(w.open(lid, 'a'))
    assert (j['fav'], j['title'], j['skipped']) == (False, 'a', 0)


def test_favorites_number_is_not_reused(w, fav):
    fav([level(0)])
    w.file('a.bplist', [{'hash': h(0)}])
    lid = w.new('x')
    old = w.c.playlists()['playlists'][0]['no']
    new = w.c.playlists()['playlists']
    assert new[0]['fav'] and old not in [x['no'] for x in new] and err(w.c.open, lid, old) == 'no-playlist'
    fav(['BeatSaber'])                                                                # 一覧を出した後に外した・ファイルが消えた
    assert err(w.c.open, lid, new[0]['no']) == 'bad-playlist'
    fav([level(0)]).unlink()
    assert err(w.c.open, lid, new[0]['no']) == 'bad-playlist'
    assert [x['fav'] for x in w.c.playlists()['playlists']] == [False] and err(w.c.open, lid, new[0]['no']) == 'no-playlist'


# ---- 探す ----

def test_find(w):
    for i, (name, mapper) in enumerate([('Night Song', 'AliceMaps'), ('ナイト', 'alicemaps & Bob'), ('Morning', 'Bob'), ('Evening Night', 'Carol')]):
        for d, st in (('ExpertPlus', 8 + i / 10), ('Expert', 5 + i / 10)):
            b = w.map(i, diff=d, stars=st)
            with w.st.tx():
                w.st.conn.execute('UPDATE leaderboards SET song_name=?, mapper=?, song_author=? WHERE leaderboard_id=?', (name, mapper, 'Band' if i == 2 else '', b))
    w.map(0, 'ss', stars=3.0), w.map(9, 'ss', stars=6.0)
    with w.sst.tx():
        w.sst.conn.execute("UPDATE leaderboards SET song_name='SS Night', mapper='Dave' WHERE hash=?", (h(9),))
    w.map(5, status=None)
    lid = w.new('x')
    f = lambda q, **c: w.c.find(lid, q, {'starMax': None, **c})
    names = lambda r: [s['name'] for s in r['songs']]
    assert names(f('alice')) == ['Night Song', 'ナイト'] and names(f('ＮＩＧＨＴ')) == ['Evening Night', 'Night Song', 'SS Night']   # 大文字小文字・全角半角を区別しない
    assert names(f('bob ナイ')) == ['ナイト'] and names(f('band')) == ['Morning'] and names(f('  ')) == names(f('')) == names(f('曲5')) == []
    r = f('night')
    s = {x['name']: x for x in r['songs']}
    assert [(p['difficulty'], p['stars'], p['source'], p['id']) for p in s['Night Song']['picks']] == [('ExpertPlus', 8.0, 'bl', 'B0'), ('Expert', 5.0, 'bl', 'B0ExpertStandard')]
    assert s['SS Night']['picks'][0]['source'] == 'ss' and r['modes'] == ['Standard'] and r['total'] == 3 and r['hidden'] == 0
    r = f('night', starMin=6, starMax=8.2)
    assert [(x['name'], [p['stars'] for p in x['picks']]) for x in r['songs']] == [('Night Song', [8.0]), ('SS Night', [6.0])] and r['hidden'] == 1
    assert f('night', modes=['OneSaber'])['songs'] == []
    w.p.add(lid, refs(['B0']), now=T0)
    assert [p['has'] for p in {x['name']: x for x in f('night')['songs']}['Night Song']['picks']] == [True, False]
    w.score('B2ExpertStandard', T0, 0.9)
    assert w.c.find(lid, 'bob')['cond']['starMax'] == 5.2                             # 初めに出す上限は、クリアしてきた★の一番上
    for bad in (None, 5, 'x' * 101, ['a']):
        assert err(w.c.find, lid, bad) == 'bad-request'
    assert err(w.c.find, 99, 'a') == 'no-list'


def test_find_limit(w, monkeypatch):
    monkeypatch.setattr(pc, 'FIND_MAX', 3)
    w.maps(5)
    r = w.c.find(w.p.create('x'), 'マッパー')
    assert len(r['songs']) == 3 and r['total'] == 5


# ---- API（serve.py） ----

@pytest.fixture
def lists(data, monkeypatch):
    """作り物のデータの Beat Saber のフォルダにプレイリストを置く"""
    fake = fake_beatsaver(serve, monkeypatch)
    d = data / 'FakeBeatSaber' / 'Playlists'

    def put(name, songs):
        (d / name).write_text(json.dumps({'playlistTitle': name, 'songs': songs}), encoding='utf-8')
    put('a.bplist', [{'hash': _hash('LB%03d' % i)} for i in range(6)] + [{'hash': 'e' * 40, 'songName': 'ランク外'}])
    fake.add('e' * 40, 'ランク外', diffs=[('Standard', 'Hard')])
    return fake


def test_import_api(server, data, lists):
    lid = make(server, ['LB000'])
    r = ok(server, 'practice/import/list', {'id': lid})
    assert not any(str(data) in json.dumps(x) or '.bplist' in x['folder'] for x in r['playlists'])   # 場所は画面に渡さない
    no = next(x['no'] for x in r['playlists'] if x['title'] == 'a.bplist')
    job = ok(server, 'practice/import/open', {'id': lid, 'playlist': no})['import']
    end = time.time() + 10
    while ok(server, 'practice/import/progress', {'import': job})['running'] and time.time() < end:
        time.sleep(0.01)
    assert lists.calls == [['e' * 40]]
    r = ok(server, 'practice/import/preview', {'import': job, 'cond': {'starMax': 3.3}})
    assert [bool(s['picks']) for s in r['songs']] == [True] * 4 + [False] * 2 + [True]
    out = ok(server, 'practice/import/put', {'import': job, 'cond': {'starMax': 3.3}, 'off': [1]})
    assert (out['added'], out['already']) == (3, 1) and out['practice'][0]['songs'] == 4
    for name in ('progress', 'cancel', 'retry', 'preview', 'put'):
        assert call(server, 'practice/import/' + name, {'import': 'x'})['error'] == 'no-import'
    assert call(server, 'practice/import/open', {'id': lid, 'playlist': 'C:\\x.bplist'})['error'] == 'no-playlist'
    serve.SETTINGS.update({'beat_saber_dir': ''}, trusted=True)
    assert call(server, 'practice/import/list')['error'] == 'no-beat-saber-dir'


def test_import_favorites_api(server, data, lists, fav):
    path = fav(['custom_level_' + _hash('LB%03d' % i) for i in range(3)] + ['BeatSaber'])
    lid = make(server)
    r = ok(server, 'practice/import/list', {'id': lid})
    assert r['playlists'][0] == {'no': r['playlists'][0]['no'], 'title': '', 'folder': '', 'songs': 3, 'own': False, 'fav': True}
    assert path.name not in json.dumps(r) and not any(x['fav'] for x in r['playlists'][1:])          # 場所は画面に渡さない
    job = ok(server, 'practice/import/open', {'id': lid, 'playlist': r['playlists'][0]['no']})
    assert job['fav'] and job['skipped'] == 1 and not job['running'] and lists.calls == []
    assert path.name not in json.dumps(ok(server, 'practice/import/preview', {'import': job['import']}))
    assert ok(server, 'practice/import/put', {'import': job['import'], 'off': [0, 2]})['added'] == 1
    assert [s['id'] for s in ok(server, 'practice/get', {'id': lid})['songs']] == ['LB001']


def test_find_api(server, data):
    lid = make(server)
    r = ok(server, 'practice/find', {'id': lid, 'q': 'song lb00', 'cond': {'starMax': 3.45}})
    assert [p['id'] for s in r['songs'] for p in s['picks']][:2] == ['LB000', 'LB001']
    songs = [{'source': p['source'], 'id': p['id']} for s in r['songs'] for p in s['picks']]
    assert ok(server, 'practice/songs/add', {'to': lid, 'songs': songs, 'find': True})['added'] == len(songs)
    assert {x['added_from'] for x in serve.STORE.q('SELECT added_from FROM practice_songs')} == {'find'}
    assert call(server, 'practice/find', {'id': lid, 'q': 'a', 'cond': {'starMin': 'x'}})['error'] == 'bad-value'


def test_replay_of_a_practice_song(server, data, lists, monkeypatch):
    """課題曲リストの番号と曲の番号で「自分のリプレイ」を聞く（手元に譜面の無いランク外の曲でも。記録を聞いてあれば、もう聞かない）"""
    from fakereplays import fake_replays
    fbl, _ = fake_replays(serve, monkeypatch)
    fbl.unranked['e' * 40] = 777
    opened = []
    monkeypatch.setattr(serve, 'open_browser', opened.append)
    lid = make(server, ['LB001'])
    serve.PRACTICE.put(lid, {('e' * 40, 'Standard', 'ExpertPlus'): dict.fromkeys(('song_name', 'mapper', 'duration', 'notes', 'nps', 'njs', 'bpm')),
                             ('f' * 40, 'Standard', 'ExpertPlus'): dict.fromkeys(('song_name', 'mapper', 'duration', 'notes', 'nps', 'njs', 'bpm'))}, 'x')
    ranked, a, b = [s['song'] for s in ok(server, 'practice/get', {'id': lid})['songs']]
    q = lambda name, song, to='bl', lst=lid: call(server, name, {'list': lst, 'song': song, 'to': to})
    assert q('replay/find', a) == {'ok': True, 'state': 'ok', 'sure': True} and len(fbl.calls) == 1
    assert q('replay/find', b)['state'] == 'none' and q('open/replay', b)['error'] == 'no-replay'
    assert q('open/replay', a)['ok'] and opened == ['https://replay.beatleader.com/?scoreId=777']
    assert q('replay/find', ranked)['state'] == 'ok' and len(fbl.calls) == 2            # ランクの曲は手元のスコア
    serve.PRACTICE.save_record(serve.SETTINGS.get('player_id'), ('f' * 40, 'Standard', 'ExpertPlus'), {
        'score_id': 888, 'acc': 0.9, 'timeset': 5, 'last_try_time': 5, 'play_count': 1, 'modifiers': '', 'full_combo': 0, 'missed_notes': 0, 'bad_cuts': 0})
    assert q('open/replay', b)['ok'] and opened[-1].endswith('=888') and len(fbl.calls) == 2
    assert q('replay/find', 99)['error'] == 'no-song' and q('replay/find', a, lst=99)['error'] == 'no-list'
    assert q('replay/find', a, to='x')['error'] == 'bad-request' and q('replay/find', a, to='ss')['error'] == 'bad-request'   # ScoreSaber を使っていない


def test_closing_stops_the_lookup(server, data, lists, monkeypatch):
    calls = []
    monkeypatch.setattr(serve.COLLECT, 'stop', lambda: calls.append(1))
    monkeypatch.setattr(serve.REFRESHER, 'cancel', lambda: None)
    serve.on_closing()
    assert calls == [1]
