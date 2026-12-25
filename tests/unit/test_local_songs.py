# 手元（Beat Saber のフォルダ）にある曲の対応表と、その音を返す口（core/local_songs.py・serve.py の songs/local・song/play・GET /song/<番号>）。
# フォルダと音は作り物（_lib/fakesongs.py）。本物のゲームのフォルダは読まない
import http.client, json, os, socket, threading, time

import pytest

import serve
from core import local_songs as ls
from fakebs import make_bs
from fakesongs import make_song, ogg, touch, wav, write_table

H = 'ab' * 20


class S:
    """設定の代わり（beat_saber_dir だけ）"""
    def __init__(self, d):
        self.d = str(d)

    def get(self, k):
        assert k == 'beat_saber_dir'
        return self.d


@pytest.fixture
def bs(tmp_path):
    return make_bs(tmp_path, 'BS')


@pytest.fixture
def songs(bs, tmp_path):
    s = S(bs)
    x = ls.LocalSongs(lambda: s, str(tmp_path / 'data' / 'local_songs.json'))
    x.conf = s
    return x


def have(x, **kw):
    r = x.state(wait=20, **kw)
    assert not r['running']
    return set(r['hashes'])


# ---- 対応表 ----
def test_table_and_computed(bs, songs):
    """表にある曲は表の hash・表に無い曲（ゲームを起動する前に入れた）は自分で計算。2.x（info.dat の小文字も）と 4.x。曲でない物は数えない"""
    make_song(bs, 'in table')
    _, v2 = make_song(bs, 'new 2.x', info='info.dat')
    _, v4 = make_song(bs, 'new 4.x', v4=True)
    (bs / 'Beat Saber_Data' / 'CustomLevels' / 'empty').mkdir()
    touch(bs / 'Beat Saber_Data' / 'CustomLevels' / 'empty', 100)
    (bs / 'Beat Saber_Data' / 'CustomLevels' / 'file.zip').write_bytes(b'x')
    write_table(bs, {'in table': H, 'deleted': 'cd' * 20})
    assert have(songs) == {H, v2, v4} and songs.computed == 3   # empty も見た（Info.dat が無い）
    assert {songs.audio(h).name for h in (H, v2, v4)} == {'作り物の曲'}


def test_no_table_and_broken_table(bs, songs):
    _, h = make_song(bs, 'a')
    assert have(songs) == {h}
    p = write_table(bs, {'a': H}, ago=-5)
    with open(p, 'w', encoding='utf-8') as f:
        f.write('{broken')
    assert have(songs) == {h} and songs.computed == 1   # 計算した物を覚えている


def test_table_with_bom_and_other_places(bs, songs):
    """表は BOM があっても読む。CustomLevels の外（作りかけの曲・足したフォルダ）の物・形のおかしい物は使わない"""
    make_song(bs, 'a')
    p = write_table(bs, {})
    with open(p, 'w', encoding='utf-8-sig') as f:
        json.dump({'.\\Beat Saber_Data\\CustomLevels\\A': {'songHash': H}, '.\\Beat Saber_Data\\CustomWIPLevels\\b': {'songHash': 'cd' * 20},
                   '.\\Beat Saber_Data\\CustomLevels\\a\\..\\..\\x': {'songHash': 'ef' * 20}, 'x': {'songHash': H}, 'y': 1,
                   '.\\Beat Saber_Data\\CustomLevels\\c': {'songHash': 'nothash'}}, f)
    assert ls.read_table(p) == {'a': H}
    assert have(songs) == {H}


def test_changed_folder_is_computed_again(bs, songs):
    """表より後に変わったフォルダ（中身を入れ替えた）は、自分で計算した hash に直す"""
    d, h = make_song(bs, 'a')
    write_table(bs, {'a': H}, ago=100)
    touch(d, 50)
    assert have(songs) == {h} and songs.computed == 1


def test_notices_changes_cheaply(bs, songs, monkeypatch):
    _, a = make_song(bs, 'a')
    r = songs.state(wait=20)
    assert set(r['hashes']) == {a}
    scans = []
    real = ls.read_table
    monkeypatch.setattr(ls, 'read_table', lambda p: scans.append(p) or real(p))
    again = songs.state(gen=r['gen'], wait=20)
    assert again == {'gen': r['gen'], 'running': False} and not scans   # 変わっていない: 一覧も返さず、表も読み直さない
    _, b = make_song(bs, 'b', name='x')
    r2 = songs.state(gen=r['gen'], wait=20)
    assert set(r2['hashes']) == {a, b} and r2['gen'] != r['gen'] and songs.computed == 2   # 足した曲だけ計算
    for n in os.listdir(bs / 'Beat Saber_Data' / 'CustomLevels' / 'a'):
        os.remove(bs / 'Beat Saber_Data' / 'CustomLevels' / 'a' / n)
    os.rmdir(bs / 'Beat Saber_Data' / 'CustomLevels' / 'a')
    assert set(songs.state(gen=r2['gen'], wait=20)['hashes']) == {b}


def test_fresh_folder_waits(bs, songs):
    """できたばかりのフォルダ（まだ書いている途中かもしれない）は、次の時に調べる"""
    d, h = make_song(bs, 'a', old=0)
    assert have(songs) == set() and songs.computed == 0
    touch(d, 60)
    assert have(songs) == {h}


def test_remembers_computed(bs, songs, tmp_path):
    """計算した hash はファイルに覚え、次に起動した時は計算し直さない。ほかの Beat Saber のフォルダの物・壊れたファイルは使わない"""
    _, h = make_song(bs, 'a')
    assert have(songs) == {h}
    again = ls.LocalSongs(lambda: songs.conf, songs._cache)
    assert have(again) == {h} and again.computed == 0
    other = make_bs(tmp_path, 'BS2')
    _, h2 = make_song(other, 'a', name='ほか')
    again.conf = S(other)
    x = ls.LocalSongs(lambda: again.conf, songs._cache)
    assert have(x) == {h2} and x.computed == 1
    for text in ('{broken', '[]', json.dumps({'root': str(bs), 'songs': {'a': [1], 'b': 'x', 'c': [1, 'zz']}})):
        with open(songs._cache, 'w', encoding='utf-8') as f:
            f.write(text)
        y = ls.LocalSongs(lambda: songs.conf, songs._cache)
        assert have(y) == {h} and y.computed == 1


def test_no_folder_set_or_missing(songs, tmp_path):
    songs.conf.d = ''
    r = songs.state()
    assert r == {'gen': r['gen'], 'running': False, 'hashes': []}
    songs.conf.d = str(tmp_path / 'gone')
    assert have(songs) == set()


def test_switching_beat_saber_folder(bs, songs, tmp_path):
    _, a = make_song(bs, 'a')
    assert have(songs) == {a}
    other = make_bs(tmp_path, 'BS2')
    _, b = make_song(other, 'b', name='ほか')
    songs.conf.d = str(other)
    with pytest.raises(ls.SongError):   # 替えた後に、前のフォルダの曲は鳴らさない
        songs.audio(a)
    assert have(songs) == {b}


def test_linked_custom_levels(bs, songs, tmp_path):
    """CustomLevels がリンク（BSManager の共通コンテンツ）でも読む。その中のリンクの曲のフォルダはたどらない"""
    _winapi = pytest.importorskip('_winapi')
    shared = make_bs(tmp_path, 'Shared')
    _, h = make_song(shared, 'a')
    _, out = make_song(tmp_path / 'outside', 'x', name='外')
    cl = bs / 'Beat Saber_Data' / 'CustomLevels'
    cl.rmdir()
    _winapi.CreateJunction(str(shared / 'Beat Saber_Data' / 'CustomLevels'), str(cl))
    _winapi.CreateJunction(str(tmp_path / 'outside' / 'Beat Saber_Data' / 'CustomLevels' / 'x'), str(cl / 'link'))
    assert have(songs) == {h}


def test_publishes_on_the_way_and_stops(bs, songs, monkeypatch):
    """計算に時間がかかる時: 表の分は先に出し、待つ時間が過ぎたら running を返す。途中の分も出す。閉じる時は1曲分で止まる"""
    make_song(bs, 'in table')
    hs = [make_song(bs, 'n%d' % i, name=str(i))[1] for i in range(4)]
    write_table(bs, {'in table': H}, ago=10)
    gate, real = threading.Semaphore(0), ls.folder_hash

    def slow(d):
        gate.acquire()
        return real(d)
    monkeypatch.setattr(ls, 'folder_hash', slow)
    monkeypatch.setattr(ls, 'PUBLISH_EVERY', 0)
    r = songs.state(wait=0.05)
    end = time.time() + 5
    while not r.get('hashes') and time.time() < end:
        r = songs.state(gen=r['gen'], wait=0.05)
    assert r['running'] and set(r['hashes']) == {H}
    gate.release()
    r2 = {}
    while not r2.get('hashes') and time.time() < end:
        r2 = songs.state(gen=r['gen'], wait=0.05)
    assert r2['running'] and len(r2['hashes']) == 2 and set(r2['hashes']) - {H} <= set(hs)
    songs.stop()
    gate.release()
    with songs._cond:
        assert songs._cond.wait_for(lambda: not songs._running, 5)
    assert songs.computed == 2 and songs.state()['running'] is False   # 閉じた後は始めない


# ---- 音のファイル ----
def test_audio_fields(bs, songs):
    _, a = make_song(bs, 'a', start=12.5, name='曲\u202e名\n')
    d, b = make_song(bs, 'b', v4=True, audio='S.WAV', data=b'', start=-3)
    wav(os.path.join(d, 's.wav'), 1)   # 大文字・小文字が違っても同じファイル
    _, c = make_song(bs, 'c', start='x', name=5, audio='x.ogg')
    have(songs)
    x, y, z = (songs.audio(h) for h in (a, b, c))
    assert (x.type, x.start, x.name, x.size) == ('audio/ogg', 12.5, '曲 名', len(ogg()))
    assert (y.type, y.start) == ('audio/wav', 0.0)
    assert (z.type, z.start, z.name) == ('audio/ogg', 0.0, '')
    for bad in (float('nan'), float('inf'), True, 10 ** 400, None):
        assert ls.read_audio(make_song(bs, 'd', start=bad)[0]).start == 0.0


@pytest.mark.parametrize('name', ['../secret.ogg', '..\\secret.ogg', 'C:\\secret.ogg', '\\' * 2 + 'server\\x\\secret.ogg', 'sub/secret.ogg', 'sub\\secret.ogg',
                                  './song.egg', 'song.egg:x', 'song.egg.', 'song.egg ', '', '.', '..', None, 5, ['song.egg'], 'CON.ogg', 'sub.ogg', 'no.egg', 'song.mp3', 'Info.dat'])
def test_audio_name_is_not_a_path(bs, name):
    """Info.dat に書かれた音のファイルの名前は、曲のフォルダの直下の普通のファイルの名前と同じ時だけ使う"""
    d, _ = make_song(bs, 'a')
    info = json.loads(open(os.path.join(d, 'Info.dat'), encoding='utf-8').read())
    info['_songFilename'] = name
    with open(os.path.join(d, 'Info.dat'), 'w', encoding='utf-8') as f:
        json.dump(info, f)
    os.mkdir(os.path.join(d, 'sub'))
    os.mkdir(os.path.join(d, 'sub.ogg'))
    for p in (os.path.join(d, 'sub', 'secret.ogg'), os.path.join(os.path.dirname(d), 'secret.ogg'), os.path.join(d, 'song.mp3')):
        with open(p, 'wb') as f:
            f.write(ogg(1))
    with pytest.raises(ls.SongError) as e:
        ls.read_audio(d)
    assert e.value.code == 'bad-song-audio'


def test_audio_must_be_ogg_or_wav(bs, monkeypatch):
    for data in (b'MZ' + bytes(100), b'ID3' + bytes(100), b'RIFF1234AVI ' + bytes(50), b'Ogg', b'{"secret": 1}'):
        with pytest.raises(ls.SongError) as e:
            ls.read_audio(make_song(bs, 'a', data=data)[0])
        assert e.value.code == 'bad-song-audio'
    monkeypatch.setattr(ls, 'MAX_AUDIO', 100)
    with pytest.raises(ls.SongError):   # 大きすぎる
        ls.read_audio(make_song(bs, 'a')[0])


def test_audio_link_is_refused(bs, monkeypatch):
    # ファイルのシンボリックリンクを作るには権限が要るので、リンクと答えるふり（見分け方そのものは test_linked_custom_levels のジャンクション）
    d, _ = make_song(bs, 'a')
    assert ls.read_audio(d)
    monkeypatch.setattr(ls, '_is_link', lambda e: e.name == 'song.egg')
    with pytest.raises(ls.SongError):
        ls.read_audio(d)


@pytest.mark.parametrize('v4', [False, True])
def test_too_many_or_too_big_levels(bs, v4, monkeypatch):
    """同じ難易度のファイルの名前を何万回も書いた曲（細工した物）は、読まずに「分からない」にする。読む大きさの合計にも上限"""
    d, h = make_song(bs, 'a', v4=v4)
    assert ls.folder_hash(d) == h
    monkeypatch.setattr(ls, 'MAX_HASHED', 10)
    assert ls.folder_hash(d) is None
    monkeypatch.undo()
    p = os.path.join(d, 'Info.dat')
    with open(p, encoding='utf-8') as f:
        doc = json.load(f)
    many = (doc['difficultyBeatmaps'] if v4 else doc['_difficultyBeatmapSets'][0]['_difficultyBeatmaps'])
    many += [many[0]] * 20000
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(doc, f)
    monkeypatch.setattr(ls, '_read', lambda path, limit, real=ls._read: real(path, limit) if path == p else pytest.fail('難易度のファイルを読んだ'))
    assert ls.folder_hash(d) is None


def test_broken_info(bs):
    d, _ = make_song(bs, 'a')
    for text in ('{broken', '[]', '"x"', '[' * 100000, '{"_difficultyBeatmapSets": 5}', '{"audio": [], "difficultyBeatmaps": {"a": 1}}', '{"_difficultyBeatmapSets": [1, {"_difficultyBeatmaps": [null, {}]}]}'):
        with open(os.path.join(d, 'Info.dat'), 'w', encoding='utf-8') as f:
            f.write(text)
        assert ls.folder_hash(d) is None or len(ls.folder_hash(d)) == 40
        with pytest.raises(ls.SongError):
            ls.read_audio(d)
    os.remove(os.path.join(d, 'Info.dat'))
    assert ls.folder_hash(d) is None


@pytest.mark.parametrize('header,want', [
    (None, None), ('', None), ('bytes=0-', (0, 99)), ('bytes=10-19', (10, 19)), ('bytes=90-500', (90, 99)), ('bytes=99-', (99, 99)), ('bytes=-5', (95, 99)),
    ('bytes=-500', (0, 99)), ('bytes=100-', False), ('bytes=200-300', False), ('bytes=-0', False), ('bytes=5-3', None), ('bytes=-', None),
    ('bytes=0-1,5-6', None), ('items=0-5', None), ('bytes=a-b', None), ('bytes=٣-', None), ('bytes=' + '9' * 30 + '-', None), (' bytes = 1 - 2 ', (1, 2))])
def test_parse_range(header, want):
    assert ls.parse_range(header, 100) == want


def test_tickets():
    t = ls.Tickets()
    xs = [t.put(i) for i in range(ls.MAX_TICKETS + 2)]
    assert all(len(x) >= 40 for x in xs) and len(set(xs)) == len(xs)          # 推測できない長さ・毎回違う
    assert [t.get(x) for x in xs] == [None, None, 2, 3, 4, 5] and t.get('x') is None   # 新しい物だけ使える


# ---- serve.py ----
@pytest.fixture(scope='module')
def server():
    httpd = serve.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def song(bs, songs, monkeypatch):
    """サーバーに作り物の曲を1つ（.wav 1 秒＝約 176KB。続きの確かめができるよう中身は番号）。返り値 (hash, 音の中身)"""
    d, h = make_song(bs, 'a', audio='s.wav', data=b'RIFF0000WAVE' + bytes(i % 251 for i in range(700000)), start=7)
    monkeypatch.setattr(serve, 'LOCAL_SONGS', songs)
    monkeypatch.setattr(serve, 'SONG_TICKETS', ls.Tickets())
    with open(os.path.join(d, 's.wav'), 'rb') as f:
        return h, f.read()


def call(port, name, body=None, token=True):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=20)
    c.request('POST', '/__api/' + name, json.dumps(body or {}), {'X-BLN-Request': '1', **({'X-BLN-Token': serve.SESSION_TOKEN} if token else {})})
    r = c.getresponse()
    data = r.read()
    c.close()
    return json.loads(data) if r.status == 200 else r.status


def get(port, path, headers=None, host=None, conn=None):
    c = conn or http.client.HTTPConnection('127.0.0.1', port, timeout=20)
    c.request('GET', path, headers={**({'Host': host} if host else {}), **(headers or {})})
    r = c.getresponse()
    body = r.read()
    if not conn:
        c.close()
    return r.status, r.headers, body


def test_serve_play(server, song):
    h, data = song
    r = call(server, 'songs/local')
    assert r['hashes'] == [h] and call(server, 'songs/local', {'gen': r['gen']}) == {'ok': True, 'gen': r['gen'], 'running': False}
    p = call(server, 'song/play', {'hash': h})
    assert set(p) == {'ok', 'url', 'start', 'name', 'volume'} and p['start'] == 7 and p['volume'] == 30 and p['name'] == '作り物の曲'   # 場所・ファイル名は無い
    assert p['url'].startswith('/song/') and len(p['url']) > 45 and p['url'] != call(server, 'song/play', {'hash': h})['url']
    st, hd, body = get(server, p['url'])
    assert st == 200 and body == data and hd['Content-Type'] == 'audio/wav' and hd['Accept-Ranges'] == 'bytes' and hd['Content-Length'] == str(len(data))
    assert hd['X-Content-Type-Options'] == 'nosniff' and 'no-store' in hd['Cache-Control']


def test_serve_range_keeps_connection(server, song):
    """Range（206・416）の後も同じ接続を使い回せる（Content-Length が合っている）"""
    h, data = song
    call(server, 'songs/local')
    url, n = call(server, 'song/play', {'hash': h})['url'], len(data)
    c = http.client.HTTPConnection('127.0.0.1', server, timeout=20)
    for rng, want in (('bytes=0-', (0, n - 1)), ('bytes=5-9', (5, 9)), ('bytes=%d-' % (n - 3), (n - 3, n - 1)), ('bytes=-4', (n - 4, n - 1)),
                      ('bytes=100000-600000', (100000, 600000))):
        st, hd, body = get(server, url, {'Range': rng}, conn=c)
        assert st == 206 and body == data[want[0]:want[1] + 1] and hd['Content-Range'] == 'bytes %d-%d/%d' % (*want, n), rng
    st, hd, body = get(server, url, {'Range': 'bytes=%d-' % n}, conn=c)
    assert st == 416 and body == b'' and hd['Content-Range'] == 'bytes */%d' % n
    st, _, body = get(server, url, {'Range': 'bytes=0-1,3-4'}, conn=c)
    assert st == 200 and body == data          # 2つ以上の範囲は、全部を返す
    assert get(server, '/index.html', conn=c)[0] == 200
    c.close()


def test_serve_guards(server, song):
    h, _ = song
    assert call(server, 'songs/local', token=False) == 403 and call(server, 'song/play', {'hash': h}, token=False) == 403   # 合言葉
    call(server, 'songs/local')
    for bad in (None, 5, '', H[:-1], h.upper(), '../' + h, [h]):
        assert call(server, 'song/play', {'hash': bad})['error'] == 'bad-request', bad
    assert call(server, 'song/play', {'hash': H}) == {'ok': False, 'error': 'no-local-song'}
    url = call(server, 'song/play', {'hash': h})['url']
    assert get(server, url, host='evil.example')[0] == 403                                # DNS リバインディング
    for site, st in (('cross-site', 403), ('same-site', 403), ('same-origin', 200), ('none', 200)):
        assert get(server, url, {'Sec-Fetch-Site': site})[0] == st
    for path in ('/song/' + 'x' * 43, '/song/' + h, '/song/%2e%2e'):
        assert get(server, path)[0] in (403, 404), path                                   # 番号を知らなければ何も返さない
    assert get(server, url + '/x')[0] == 403                                              # ほかの形の場所は、合言葉の要る静的ファイルの扱い


def test_serve_file_gone_or_replaced(server, song, bs):
    h, _ = song
    call(server, 'songs/local')
    url = call(server, 'song/play', {'hash': h})['url']
    p = bs / 'Beat Saber_Data' / 'CustomLevels' / 'a' / 's.wav'
    p.write_bytes(b'RIFF0000WAVE' + bytes(700000))     # 入れ替えた: 途中から違う中身を送らない
    touch(p, 500)
    assert get(server, url)[0] == 404
    assert get(server, call(server, 'song/play', {'hash': h})['url'])[0] == 200
    p.unlink()
    assert call(server, 'song/play', {'hash': h})['error'] == 'bad-song-audio'
    for f in p.parent.iterdir():
        f.unlink()
    p.parent.rmdir()
    assert call(server, 'song/play', {'hash': h})['error'] == 'no-local-song'


def test_serve_client_stops_reading(server, song, bs, capfd):
    """つまみを動かした時などに、ブラウザが途中で切る: 記録に何も出さず、スレッドも残らない。読むのを止めている間も、曲のフォルダは消せる"""
    h, _ = song
    p = bs / 'Beat Saber_Data' / 'CustomLevels' / 'a' / 's.wav'
    p.write_bytes(b'RIFF0000WAVE' + bytes(30_000_000))
    call(server, 'songs/local')
    url = call(server, 'song/play', {'hash': h})['url']
    senders = lambda: sum('process_request' in t.name for t in threading.enumerate())   # 接続ごとのスレッド

    def wait_for(n):
        end = time.time() + 10
        while senders() != n and time.time() < end:
            time.sleep(0.02)
        return senders() == n
    assert wait_for(0)   # ここまでの接続は終わっている
    socks = []
    for _ in range(3):
        s = socket.create_connection(('127.0.0.1', server))
        s.sendall(('GET %s HTTP/1.1\r\nHost: 127.0.0.1\r\nRange: bytes=0-\r\n\r\n' % url).encode())
        assert s.recv(1000).startswith(b'HTTP/1.1 206')
        socks.append(s)
    time.sleep(0.3)
    assert senders() == 3                  # 送る側は、読まれるのを待って止まっている
    assert call(server, 'status')['ok']    # その間も、ほかの答えは返る
    p.unlink()
    for s in socks:
        s.close()
    assert wait_for(0)
    assert capfd.readouterr().err == ''


def test_volume_is_not_a_list_setting(server):
    assert 'play_volume' in serve._NOT_LIST_KEYS                       # 変えてもプレイリストを作り直さない
    try:
        assert call(server, 'settings/save', {'changes': {'play_volume': 45}})['ok'] and serve.SETTINGS.get('play_volume') == 45
        for bad in (-1, 101, 1.5, '30', None, True):
            assert call(server, 'settings/save', {'changes': {'play_volume': bad}})['error'] == 'bad-value', bad
    finally:
        serve.SETTINGS.reset(['play_volume'])
    assert serve.SETTINGS.get('play_volume') == 30
