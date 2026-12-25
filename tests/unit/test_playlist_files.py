# ゲームのプレイリストを読む（core/playlist_files.py。v2.1.0）: 難易度の指定の3通り・壊れた物・おかしな形・大きすぎる物・リンク・上限。
# ゲームの中でお気に入りにした曲（PlayerData.dat）も。どれも作り物で、この PC の本物は読まない
import json
import os
import subprocess

import pytest

from core import playlist_files as pf
from practicedata import favorites_data

A, B, C = 'a' * 40, 'b' * 40, 'c' * 40


def put(d, name, content, **kw):
    p = d.joinpath(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content if isinstance(content, bytes) else json.dumps(content, ensure_ascii=False, **kw).encode('utf-8'))
    return p


def pl(title='T', songs=(), **kw):
    return {'playlistTitle': title, 'playlistAuthor': 'x', 'image': 'data:image/png;base64,' + 'A' * 100, 'songs': list(songs), **kw}


def parse(d):
    return pf.parse(json.dumps(d).encode())


def test_three_kinds_of_difficulties():
    d = parse(pl(songs=[
        {'hash': A.upper(), 'songName': '指定なし'},
        {'hash': B, 'songName': '1つ', 'levelAuthorName': 'M', 'difficulties': [{'characteristic': 'Standard', 'name': 'expertPlus'}]},
        {'hash': C, 'difficulties': [{'characteristic': 'standard', 'name': n} for n in ('Easy', 'normal', 'hard', 'Expert', 'Expert+')]
            + [{'characteristic': 'OneSaber', 'name': 'expert'}]}]))
    assert d['title'] == 'T' and not d['own'] and not d['cut']
    a, b, c = d['songs']
    assert a == {'hash': A, 'name': '指定なし', 'mapper': '', 'spec': []}
    assert b == {'hash': B, 'name': '1つ', 'mapper': 'M', 'spec': [('Standard', 'ExpertPlus')]}
    assert c['spec'] == [('Standard', x) for x in ('Easy', 'Normal', 'Hard', 'Expert', 'ExpertPlus')] + [('OneSaber', 'Expert')]


def test_hash_from_levelid_and_odd_songs():
    d = parse(pl(songs=[
        {'levelid': 'custom_level_' + A.upper()}, {'levelid': 'custom_level_%s WIP' % B}, {'hash': 'zz', 'levelId': 'custom_level_' + C},
        {'levelid': 'BeatSaber'}, {'hash': A + 'a'}, {'levelid': 'custom_level_' + 'd' * 41}, {'hash': 5}, None, 'x', [], {}]))
    assert [s['hash'] for s in d['songs']] == [A, B, C]
    d = parse(pl(songs=[{'hash': A, 'difficulties': bad} for bad in (None, 'x', {}, 5)]
                 + [{'hash': A, 'difficulties': [None, 'x', {}, {'name': 'expert'}, {'characteristic': 'A/../b', 'name': 'hard'}, {'characteristic': 5, 'name': 'hard'},
                                                 {'characteristic': 'Standard', 'name': 'insane'}, {'characteristic': 'Custom_1', 'name': 'hard'}]}]))
    assert d['songs'] == [{'hash': A, 'name': '', 'mapper': '', 'spec': [('Standard', 'Expert'), ('Custom_1', 'Hard')]}]   # 同じ曲は1つにまとめる


def test_text_is_cleaned():
    d = parse(pl('改行\nと\tタブ\u202e ' + 'あ' * 300, [{'hash': A, 'songName': '<img src=x>\ud800', 'levelAuthorName': ['x']}]))
    assert d['title'].startswith('改行 と タブ あ') and len(d['title']) == pf.TITLE_LEN
    s = d['songs'][0]
    assert s['name'] == '<img src=x>?' and s['mapper'] == ''       # タグに見える字は文字のまま（画面が文字として出す）・保存できない字は置き換える
    s['name'].encode('utf-8')


@pytest.mark.parametrize('raw', [b'', b'{oops', b'[]', b'"x"', b'5', b'{}', b'{"songs": {}}', b'{"songs": null}', b'\x00\x01\x02', b'[' * 200000, b'{"songs": [' + b'9' * 5000 + b'.'])
def test_not_a_playlist(raw):
    assert pf.parse(raw) is None


def test_bom_and_encodings():
    text = json.dumps(pl('日本語', [{'hash': A}]), ensure_ascii=False)
    for enc in ('utf-8', 'utf-8-sig', 'utf-16'):
        assert pf.parse(text.encode(enc))['title'] == '日本語', enc
    assert pf.parse(text.encode('utf-8').replace('語'.encode(), b'\xff'))['songs'][0]['hash'] == A   # 題名の1文字が壊れていても読める


def test_own_mark():
    own = lambda v: parse(pl(customData=v))['own']
    assert own({'syncURL': 'blnext://playlist/blnext-next.bplist'})
    assert not any(own(v) for v in ({'syncURL': 'https://example.com/blnext://playlist/'}, {'syncURL': 5}, {}, None, 'x'))


def test_scan_folders_order_and_unreadable(tmp_path):
    root = tmp_path / 'Playlists'
    put(root, 'z.bplist', pl('いろは', [{'hash': A}, {'hash': B}]))
    put(root, 'b.JSON', pl('abc', [{'hash': A}]))
    put(root, 'own.bplist', pl('[BL] blnext', [{'hash': A}], customData={'syncURL': 'blnext://playlist/own.bplist'}))
    put(root, 'マッパー/深い/c.bplist', pl('', [{'hash': A}]))
    put(root, 'broken.bplist', b'{')
    put(root, 'cover.png', b'x')
    put(root, 'readme.txt', pl('x'))
    got, bad, more = pf.scan(str(root))
    assert [(x['title'], x['folder'], x['songs'], x['own']) for x in got] == [
        ('abc', '', 1, False), ('c', 'マッパー/深い', 1, False), ('いろは', '', 2, False), ('[BL] blnext', '', 1, True)]   # blnext の物は後ろ・題名が無ければファイル名
    assert bad == 1 and not more
    assert pf.scan(str(tmp_path / 'none')) == ([], 0, False)


def test_too_many_difficulties_of_one_song():
    # 同じ曲を何度も並べて、毎回違うモードの名前を付けた物（細工した物）は、上限までで止める（まとめる計算が何十分も続かない）
    d = parse(pl('x', [{'hash': A, 'difficulties': [{'characteristic': 'M%d' % (i * 50 + k), 'name': 'expert'} for k in range(50)]} for i in range(400)] + [
        {'hash': B, 'difficulties': [{'characteristic': 'Standard', 'name': 'hard'}]}]))
    assert [len(s['spec']) for s in d['songs']] == [pf.MAX_SPEC, 1] and d['songs'][0]['spec'][0] == ('M0', 'Expert')


def test_limits(tmp_path, monkeypatch):
    root = tmp_path / 'Playlists'
    put(root, 'a.bplist', pl('a', [{'hash': '%040x' % i} for i in range(30)]))
    put(root, 'b.bplist', pl('b', [{'hash': A}]))
    put(root, '1/2/3/c.bplist', pl('c'))
    monkeypatch.setattr(pf, 'MAX_SONGS', 10)
    d = pf.read(str(root / 'a.bplist'))
    assert len(d['songs']) == 10 and d['cut'] and not pf.read(str(root / 'b.bplist'))['cut']
    monkeypatch.setattr(pf, 'MAX_DEPTH', 2)
    assert [x['title'] for x in pf.scan(str(root))[0]] == ['a', 'b']
    monkeypatch.setattr(pf, 'MAX_BYTES', 1500)               # 大きすぎるファイルは読まない
    assert pf.read(str(root / 'a.bplist')) is None
    assert [x['title'] for x in pf.scan(str(root))[0]] == ['b'] and pf.scan(str(root))[1] == 1
    monkeypatch.setattr(pf, 'MAX_FILES', 1)
    assert pf.scan(str(root))[2]
    monkeypatch.setattr(pf, 'MAX_FILES', 500)
    monkeypatch.setattr(pf, 'MAX_ENTRIES', 1)
    assert pf.scan(str(root))[2]


def junction(link, target):
    r = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True)
    if r.returncode:
        pytest.skip('ジャンクションを作れない')


def test_links_are_not_followed(tmp_path):
    out = tmp_path / 'outside'
    put(out, 'secret.bplist', pl('外', [{'hash': A}]))
    root = tmp_path / 'real'
    put(root, 'a.bplist', pl('中', [{'hash': A}]))
    junction(root / 'link', out)
    junction(root / 'loop', root)
    try:   # ファイルのシンボリックリンクは、権限が無ければ作れない
        os.symlink(out / 'secret.bplist', root / 's.bplist')
    except OSError:
        pass
    else:
        assert pf.read(str(root / 's.bplist')) is None
    assert [x['title'] for x in pf.scan(str(root))[0]] == ['中']
    # Playlists そのものがリンク（BSManager の共通コンテンツ）なのはよい
    junction(tmp_path / 'Playlists', root)
    assert [x['title'] for x in pf.scan(str(tmp_path / 'Playlists'))[0]] == ['中']


def test_folder(tmp_path):
    for bad, code in (('', 'no-beat-saber-dir'), (str(tmp_path / 'x'), 'beat-saber-dir-missing')):
        with pytest.raises(pf.FolderError) as e:
            pf.folder(bad)
        assert e.value.code == code
    assert pf.folder(str(tmp_path)) == os.path.join(str(tmp_path), 'Playlists')


# ---- お気に入り（PlayerData.dat） ----

def favs(d):
    return pf.parse_favorites(d if isinstance(d, bytes) else json.dumps(d).encode())


def hashes(p):
    return [s['hash'] for s in p['songs']]


def test_favorites_of_every_player():
    lv = lambda h: 'custom_level_' + h
    p = favs(favorites_data([lv(A.upper()), 'BeatSaber', lv(B) + ' WIP', lv(A)], [lv(C), lv(A.upper()), 'BeatSaber', 'Escape'], playerName='x'))
    assert p == {'cut': False, 'skipped': 2, 'songs': [{'hash': h, 'name': '', 'mapper': '', 'spec': []} for h in (A, B, C)]}   # 順に合わせ、同じ曲は1つ
    for enc in ('utf-8', 'utf-8-sig'):
        assert hashes(favs(json.dumps(favorites_data([lv(A)])).encode(enc))) == [A]
    assert favs(favorites_data([lv('d' * 41), lv('zz'), lv('d' * 39)])) == {'cut': False, 'skipped': 3, 'songs': []}                # hash の形でない


@pytest.mark.parametrize('raw', [b'', b'{oops', b'[]', b'"x"', b'5', b'\x00\x01\x02', b'[' * 200000, b'{"localPlayers": [' + b'9' * 5000 + b'.'])
def test_broken_player_data(raw):
    assert pf.parse_favorites(raw) is None


def test_odd_player_data_is_skipped():
    none = {'cut': False, 'skipped': 0, 'songs': []}
    for d in ({}, {'localPlayers': None}, {'localPlayers': {}}, {'localPlayers': 'x'}, {'localPlayers': [None, 5, 'x', [], {}]},
              {'guestPlayers': [{'favoritesLevelIds': ['custom_level_' + A]}]}, {'favoritesLevelIds': ['custom_level_' + A]}):
        assert favs(d) == none, d
    for ids in (None, 5, 'custom_level_' + A, {'x': 1}, [None, 5, True, [], {}, '', ['custom_level_' + A]]):
        assert favs({'localPlayers': [{'favoritesLevelIds': ids}]}) == none, ids
    assert hashes(favs({'localPlayers': [{'favoritesLevelIds': 'x'}, {'favoritesLevelIds': [5, 'custom_level_' + A]}]})) == [A]   # 読める所だけ


def test_favorites_file(tmp_path, monkeypatch):
    path = put(tmp_path, 'fake/PlayerData.dat', favorites_data(['custom_level_' + x for x in (A, B, C)]))
    monkeypatch.setenv('BLN_PLAYER_DATA', str(path))
    before = path.read_bytes()
    assert hashes(pf.favorites()) == [A, B, C] and path.read_bytes() == before      # 読むだけ
    monkeypatch.setattr(pf, 'MAX_SONGS', 2)
    assert hashes(pf.favorites()) == [A, B] and pf.favorites()['cut']
    monkeypatch.setattr(pf, 'MAX_BYTES', len(before) - 1)                           # 大きすぎる
    assert pf.favorites() is None
    monkeypatch.undo()
    monkeypatch.setenv('BLN_PLAYER_DATA', str(path))
    for bad in (favorites_data(['BeatSaber']), favorites_data([]), b'{oops', {}):   # 入れられる曲が無い・壊れている
        put(tmp_path, 'fake/PlayerData.dat', bad)
        assert pf.favorites() is None, bad
    path.unlink()
    path.mkdir()                                                                    # ファイルでない
    assert pf.favorites() is None


def test_tests_never_read_the_real_player_data(tmp_path, monkeypatch):
    """テストでは、作り物が無くても本物（利用者のフォルダの下）へ落ちない。本物の代わりに、利用者のフォルダごと作り物にして確かめる"""
    real = put(tmp_path, 'home/AppData/LocalLow/Hyperbolic Magnetism/Beat Saber/PlayerData.dat', favorites_data(['custom_level_' + A]))
    assert not pf.player_data_path().startswith(os.path.expanduser('~') + os.sep + 'AppData' + os.sep + 'LocalLow')   # テストの初めの値
    assert not os.path.exists(pf.player_data_path()) and pf.favorites() is None
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    for fake, no_net in ((str(tmp_path / 'none.dat'), '1'), (str(tmp_path / 'none.dat'), '0'), (None, '1'), ('', '1')):
        if fake is None:
            monkeypatch.delenv('BLN_PLAYER_DATA')
        else:
            monkeypatch.setenv('BLN_PLAYER_DATA', fake)
        monkeypatch.setenv('BLN_NO_NET', no_net)
        assert pf.player_data_path() == (fake or None) and pf.favorites() is None, (fake, no_net)
    monkeypatch.delenv('BLN_PLAYER_DATA')                                           # テストの印がどちらも無い時（普段のアプリ）だけ、決まった場所
    monkeypatch.delenv('BLN_NO_NET')
    assert pf.player_data_path() == str(real) and hashes(pf.favorites()) == [A]
