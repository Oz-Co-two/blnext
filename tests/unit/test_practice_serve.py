# 課題曲リストの口（serve.py の practice/*。v2.1.0）: 曲を入れる → 作り直す → 書き出す（3通り）・全部いっぺんの操作・今までのセットに影響しないこと・
# プレイリストの画像・画面から受け取る物の守り・ScoreSaber だけでランクの曲。中身の決まりは test_practice.py。
# 準備は test_serve_data.py（BeatLeader だけ）と test_ss_serve.py（ScoreSaber も）の物を使う。本物の API・ブラウザ・BSManager は動かない
import base64
import json
import os
import re

import pytest

import serve
from core import practice
from test_cover_presets import png_of
from test_serve_data import act, built, call, data, ids, read_json, server, sql   # noqa: F401（built・data・server は fixture）
from test_ss_serve import env, no_wait   # noqa: F401（fixture）


def ok(port, name, body=None):
    r = call(port, name, body)
    assert r['ok'], (name, body, r)
    return r


def make(port, songs=(), name='練習したい曲', diffs='one', **changes):
    """課題曲リストを作って曲（BeatLeader の譜面の ID）を入れる → 番号。難易度は「1曲に1つ」（難易度を決めないリスト＝初めの値のテストは
    test_practice_songs.py）"""
    lid = ok(port, 'practice/create', {'name': name})['id']
    ok(port, 'practice/save', {'id': lid, 'changes': {'diffs': diffs}})
    if songs:
        ok(port, 'practice/songs/add', {'to': lid, 'songs': [{'source': 'bl', 'id': x} for x in songs]})
    if changes:
        ok(port, 'practice/save', {'id': lid, 'changes': changes})
    return lid


def now_ids(port, lid):
    """今回のプレイリストの譜面の ID（書き出す順）"""
    r = ok(port, 'practice/get', {'id': lid})
    by = {s['song']: s['id'] for s in r['songs']}
    return [by[x['song']] for x in r['items']]


def sets_state():
    """今までのセットの物（保存したリスト・印・出力の記録・振り返り・設定ファイル）"""
    out = {t: serve.STORE.q('SELECT * FROM %s ORDER BY 1, 2' % t) for t in
           ('rec_lists', 'user_marks', 'exports', 'recommendation_runs', 'recommendation_items', 'reviews')}
    with open(serve.SETTINGS.path, encoding='utf-8') as f:
        return out, f.read()


# ---- 集める・作り直す ----

def test_collect_rebuild_and_status(server, data):
    assert ok(server, 'status')['practice'] == [] and ok(server, 'status')['practiceArchived'] == 0
    rec = call(server, 'recommend')
    songs = ids(rec['items'])
    lid = make(server, songs[:8], size=3)
    st = ok(server, 'status')
    assert st['practice'] == [{'id': lid, 'name': '練習したい曲', 'songs': 8}]
    r = ok(server, 'practice/get', {'id': lid})
    assert r['list']['gameTitle'] == '[MY] 練習したい曲' and len(r['items']) == 3 and len(r['songs']) == 8 and r['lastExport'] is None
    s = {x['id']: x for x in r['songs']}
    c = rec['items'][0]
    x = s[c['leaderboard_id']]
    assert (x['name'], x['stars'], x['best'], x['est'], x['gain'], x['source']) == (c['song'], c['stars'], c['best_acc'], c['est_acc'], c['gain'], 'bl')
    # 伸びそうな順＝今の推定の並び順の値の高い順（セットの条件＝★の範囲・クールダウンなどは効かない）
    ok(server, 'practice/save', {'id': lid, 'changes': {'pick': 'gain'}})
    _, est = serve.ENGINE.get(serve.SETTINGS.view('p1'))
    assert now_ids(server, lid) == [e['leaderboard_id'] for e in est if e['leaderboard_id'] in songs[:8]][:3]
    act(server, 'never', now_ids(server, lid)[0])            # 今後出さない・★の範囲は課題曲リストには効かない
    ok(server, 'settings/save', {'changes': {'star_min': 14}})
    before = now_ids(server, lid)
    ok(server, 'practice/rebuild', {'id': lid})
    assert now_ids(server, lid) == before and len(before) == 3


def test_song_actions(server, data):
    songs = ids(call(server, 'recommend')['items'])
    lid = make(server, songs[:6], size=3)
    r = ok(server, 'practice/get', {'id': lid})
    inside = [x['song'] for x in r['items']]
    first, last = inside[0], next(s['song'] for s in r['songs'] if s['song'] not in inside)
    do = lambda action, song=None: ok(server, 'practice/songs/action', {'id': lid, 'action': action, 'song': song})
    r = do('skip', first)
    assert first not in [x['song'] for x in r['items']] and len(r['items']) == 3 and r['list']['skipped'] == 1
    assert first in [x['song'] for x in do('unskip')['items']]
    assert do('always', last)['items'][0] == {'song': last, 'why': 'always', 'mark': None, 'diff': None}
    assert not next(s for s in do('unalways', last)['songs'] if s['song'] == last)['always']
    assert len(do('remove', last)['songs']) == 5
    order = [x['song'] for x in ok(server, 'practice/get', {'id': lid})['items']]
    r = ok(server, 'practice/order', {'id': lid, 'ids': order[::-1]})
    assert [x['song'] for x in r['items']] == order[::-1] and r['list']['manualOrder']
    assert [x['song'] for x in ok(server, 'practice/order', {'id': lid, 'default': True})['items']] == order
    # ほかのリストへ写す・移す（新しいリストを作って入れる）
    r = ok(server, 'practice/songs/send', {'id': lid, 'song': first, 'move': False, 'name': '二軍'})
    to = r['sent']['to']
    assert r['sent'] == {'added': 1, 'already': 0, 'to': to, 'name': '二軍'} and len(r['songs']) == 5 and [x['songs'] for x in r['practice']] == [5, 1]
    second = next(s['song'] for s in r['songs'] if s['song'] != first)
    assert len(ok(server, 'practice/songs/send', {'id': lid, 'song': second, 'move': True, 'to': to})['songs']) == 4
    w = ok(server, 'practice/where', {'list': lid, 'song': first})
    assert [(x['id'], x['has'], x['songs']) for x in w['lists']] == [(to, True, 2)]


def test_add_from_a_set_only_reads_its_list(server, data):
    songs = ids(call(server, 'recommend')['items'])
    lid = make(server, songs[:2])
    before = sets_state()
    r = ok(server, 'practice/set-songs', {'id': lid, 'preset': 'p1'})
    assert ids(call(server, 'recommend')['items']) == [x['id'] for x in r['songs']] and [x['has'] for x in r['songs']][:3] == [True, True, False]
    assert r['source'] == 'bl' and set(r['songs'][0]) == {'id', 'hash', 'song', 'mapper', 'difficulty', 'mode', 'stars', 'has'}
    out = ok(server, 'practice/songs/add', {'to': lid, 'preset': 'p1', 'songs': [{'source': 'bl', 'id': x} for x in songs]})
    assert (out['added'], out['already']) == (len(songs) - 2, 2)
    assert {x['added_from'] for x in serve.STORE.q('SELECT added_from FROM practice_songs')} == {'song', 'set:p1'}
    assert sets_state() == before
    pid = serve.SETTINGS.add_preset('B', copy_from='p1')     # まだリストを作っていないセットのリストを、ここでは作らない
    assert ok(server, 'practice/set-songs', {'id': lid, 'preset': pid})['songs'] is None
    assert serve.STORE.q1('SELECT 1 AS x FROM rec_lists WHERE preset=?', (pid,)) is None


# ---- 今までのセットに影響しない ----

def test_sets_are_not_touched(server, data):
    ok(server, 'settings/save', {'changes': {'exclude_other_sets': True}})   # ほかのセットと同じ曲を入れない、も課題曲リストとは関係しない
    rec = ok(server, 'recommend')
    songs = ids(rec['items'])
    before, home, similar = sets_state(), ok(server, 'home'), ok(server, 'similar')
    lid = make(server, songs, size=15)
    first = ok(server, 'practice/get', {'id': lid})['items'][0]['song']
    for a in ('always', 'skip'):
        ok(server, 'practice/songs/action', {'id': lid, 'action': a, 'song': first})
    ok(server, 'practice/rebuild', {'id': lid})
    ok(server, 'practice/export', {'id': lid})
    assert sets_state() == before and ok(server, 'home') == home and ok(server, 'similar') == similar
    r = ok(server, 'recommend/rebuild')                      # 作り直しても、課題曲リストの曲・出力は見ない
    assert ids(r['items']) == songs and r['lastExport'] == rec['lastExport']


# ---- 書き出し ----

def test_write_to_beat_saber(server, data):
    songs = ids(call(server, 'recommend')['items'])
    lid = make(server, songs[:5], size=4)
    ok(server, 'practice/save', {'id': lid, 'changes': {'title': '本気の練習'}})
    r = ok(server, 'practice/export', {'id': lid})
    assert r['items'] == 4 and os.path.basename(r['path']) == 'blnext-my-%d.bplist' % lid and os.path.exists(r['copy'])
    pl = read_json(r['path'])
    assert pl['playlistTitle'] == '[MY] 本気の練習' and pl['customData'] == {'syncURL': 'blnext://playlist/blnext-my-%d.bplist' % lid}
    assert re.fullmatch(r'\[MY\] \d{4}-\d\d-\d\d作成 / 課題曲 4曲 / しばらく遊んでいない順', pl['playlistDescription'])
    assert pl['image'].startswith('data:image/png;base64,') and pl['playlistAuthor'] == 'blnext'
    want = [serve.STORE.q1('SELECT hash FROM leaderboards WHERE leaderboard_id=?', (x,))['hash'] for x in now_ids(server, lid)]
    assert [s['hash'] for s in pl['songs']] == want and pl['songs'][0]['difficulties'] == [{'characteristic': 'Standard', 'name': 'expertPlus'}]
    # 記録は専用の表に。画面の「前回の出力」も
    rows = serve.STORE.q('SELECT list_id, method, path FROM practice_exports')
    assert rows == [{'list_id': lid, 'method': 'write', 'path': r['path']}]
    e = ok(server, 'practice/get', {'id': lid})['lastExport']
    assert e['method'] == 'write' and e['changed'] == 0
    ok(server, 'settings/save', {'changes': {'lang': 'en'}})
    pl = read_json(ok(server, 'practice/export', {'id': lid})['path'])
    assert re.fullmatch(r'\[MY\] Made \d{4}-\d\d-\d\d / Practice list, 4 songs / Longest since played', pl['playlistDescription'])


def test_oneclick_and_file(server, data, monkeypatch):
    songs = ids(call(server, 'recommend')['items'])
    lid = make(server, songs[:3])
    links = []
    monkeypatch.setattr(serve.oneclick, 'handler_app', lambda: 'BSManager')
    monkeypatch.setattr(serve.oneclick, 'launch', links.append)
    r = ok(server, 'practice/export/oneclick', {'id': lid})
    assert (r['app'], r['items'], r['songs']) == ('BSManager', 3, 3) and links[0].endswith('/blnext-my-%d.bplist' % lid)
    f = ok(server, 'practice/export/file', {'id': lid})
    assert f['filename'] == 'blnext-my-%d.bplist' % lid and json.loads(f['text'])['playlistTitle'] == '[MY] 練習したい曲'
    # exe 版の「名前を付けて保存」は、同じ口に番号を渡す（app.py の save_playlist → export_for_file）
    text, fname, done = serve.export_for_file(lid)
    assert fname == f['filename'] and json.loads(text)['songs'] == json.loads(f['text'])['songs']
    done('D:\\x.bplist')
    assert [(x['method'], x['path']) for x in serve.STORE.q('SELECT method, path FROM practice_exports ORDER BY export_id')] == [
        ('oneclick', 'BSManager: ' + fname), ('file', '(browser download) ' + fname), ('file', 'D:\\x.bplist')]
    empty = make(server, name='空')
    for name in ('practice/export', 'practice/export/oneclick', 'practice/export/file'):
        assert call(server, name, {'id': empty})['error'] == 'nothing-to-export'
    with pytest.raises(serve.ApiError):
        serve.export_for_file(99)


def test_set_cannot_take_the_file_name(server, data):
    lid = make(server)
    bad = {'output_filename': 'Blnext-My-%d.bplist' % lid}
    assert call(server, 'settings/save', {'changes': bad})['error'] == 'duplicate-filename'
    ok(server, 'practice/archive', {'id': lid})              # しまっている間も（戻した時に上書きし合わない）
    assert call(server, 'settings/save', {'changes': bad})['error'] == 'duplicate-filename'
    ok(server, 'settings/save', {'changes': {'output_filename': 'blnext-my-99.bplist', 'playlist_size': 9}})
    assert call(server, 'settings/save', {'changes': {'output_filename': 5}})['error'] == 'bad-value'


# ---- 全部いっぺんの操作 ----

def three(server):
    """セット p1・曲のある課題曲リスト2つ・空のリスト・アーカイブしたリスト → 曲のある2つの番号"""
    songs = ids(call(server, 'recommend')['items'])
    a, b, gone = make(server, songs[:4], 'A'), make(server, songs[2:6], 'B', pick='gain'), make(server, songs[:2], 'しまう')
    make(server, name='空')
    ok(server, 'practice/archive', {'id': gone})
    return a, b


def test_rebuild_all_includes_practice_lists(server, data, monkeypatch):
    a, b = three(server)
    sql('UPDATE practice_current SET made_at=1')
    r = ok(server, 'recommend/rebuild-all', {'preset': 'p1'})
    assert r['single'] == ['p1'] and r['practice'] == [a, b] and r['failed'] == [] and r['preset'] == 'p1'
    assert all(ok(server, 'practice/get', {'id': x})['list']['madeAt'] > 1 for x in (a, b))
    # 1つ作れなくても残りは続け、名前と番号を返す
    real = serve.PRACTICE.rebuild
    monkeypatch.setattr(serve.PRACTICE, 'rebuild', lambda x: (_ for _ in ()).throw(RuntimeError('x')) if x == a else real(x))
    r = ok(server, 'recommend/rebuild-all', {'preset': 'p1'})
    assert r['practice'] == [b] and r['failed'] == [{'practice': a, 'name': 'A', 'error': 'internal'}] and r['hasData']


def test_export_all_includes_practice_lists(server, data):
    a, b = three(server)
    out = ok(server, 'export/all')['results']
    assert [(x.get('preset'), x.get('practice'), x['name'], x['ok']) for x in out] == [('p1', None, 'スタンダード', True), (None, a, 'A', True), (None, b, 'B', True)]
    files = os.listdir(data / 'FakeBeatSaber' / 'Playlists')
    assert {'blnext-my-%d.bplist' % a, 'blnext-my-%d.bplist' % b, 'blnext-next.bplist'} <= set(files) and len([f for f in files if '-my-' in f]) == 2
    # 取り先を絞って出す所（ScoreSaber の準備の最後の画面など）には入れない
    n = serve.STORE.q1('SELECT COUNT(*) AS n FROM practice_exports')['n']
    assert [x.get('preset') for x in ok(server, 'export/all', {'source': 'bl'})['results']] == ['p1'] and ok(server, 'export/all', {'source': 'ss'})['results'] == []
    assert serve.STORE.q1('SELECT COUNT(*) AS n FROM practice_exports')['n'] == n


def test_oneclick_all_includes_practice_lists(server, data, monkeypatch):
    a, b = three(server)
    links = []

    def launch(url):   # 渡すとすぐ読みに来るアプリのふり（前の分が読まれてから次を渡す）
        links.append(url)
        token, fname = re.search(r'/oneclick/([^/]+)/([^/]+)$', url).groups()
        assert serve.SHELF.get(token, fname)
    monkeypatch.setattr(serve.oneclick, 'handler_app', lambda: 'BSManager')
    monkeypatch.setattr(serve.oneclick, 'launch', launch)
    r = ok(server, 'export/oneclick/all')
    assert [x['name'] for x in r['results'] if x['ok']] == ['スタンダード', 'A', 'B'] and len(links) == 3
    assert links[1].endswith('blnext-my-%d.bplist' % a) and links[2].endswith('blnext-my-%d.bplist' % b)
    assert len(ok(server, 'export/oneclick/all', {'source': 'bl'})['results']) == 1


# ---- プレイリストの画像（cover/* に list＝番号） ----

JPEG = b'\xff\xd8\xff\xe0' + b'1' * 50


def data_url(raw, typ='image/png'):
    return 'data:%s;base64,%s' % (typ, base64.b64encode(raw).decode())


def cover_files():
    d = serve.SETTINGS.cover_dir
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def test_cover_of_a_list(server, data):
    a, b = make(server, name='A'), make(server, name='B')
    ok(server, 'cover/preset', {'preset': 'p1', 'name': 'red'})
    before = sets_state()
    g = ok(server, 'cover/get', {'list': a})
    assert g['choice'] == 'app' and not g['custom'] and g['dataUrl'] == ok(server, 'cover/preset', {'list': a, 'name': 'app'})['dataUrl']
    r = ok(server, 'cover/preset', {'list': a, 'name': 'blue'})
    assert r['choice'] == 'blue' and r['custom'] and r['dataUrl'] == data_url(png_of('blue')) and ok(server, 'cover/get', {'list': a}) == r
    r = ok(server, 'cover/set', {'list': a, 'data': base64.b64encode(JPEG).decode()})   # 読み込んだ画像（種類が変わる）
    assert r['choice'] is None and r['custom'] and r['dataUrl'] == data_url(JPEG, 'image/jpeg')
    assert cover_files() == ['my-%d.jpg' % a, 'p1.png']
    # ほかの課題曲リスト・セットの画像には影響しない。逆も
    assert ok(server, 'cover/get', {'list': b})['choice'] == 'app' and ok(server, 'cover/get')['choice'] == 'red' and sets_state() == before
    ok(server, 'cover/preset', {'preset': 'p1', 'name': 'orange'})
    ok(server, 'cover/clear', {'preset': 'p1'})
    assert ok(server, 'cover/get', {'list': a})['dataUrl'] == r['dataUrl'] and cover_files() == ['my-%d.jpg' % a]
    assert 'cover' not in ok(server, 'practice/get', {'id': a})['list']                # リストの応答に画像は入れない
    assert ok(server, 'cover/clear', {'list': a})['choice'] == 'app' and cover_files() == []
    # アーカイブ・戻すでは残り、消すとファイルも消える
    ok(server, 'cover/preset', {'list': a, 'name': 'slate'})
    ok(server, 'practice/archive', {'id': a})
    assert call(server, 'cover/get', {'list': a})['error'] == 'no-list'
    ok(server, 'practice/restore', {'id': a})
    assert ok(server, 'cover/get', {'list': a})['choice'] == 'slate'
    ok(server, 'practice/delete', {'id': a})
    assert cover_files() == [] and call(server, 'cover/get', {'list': a})['error'] == 'no-list'


def test_bad_cover_requests_change_nothing(server, data):
    lid = make(server)
    ok(server, 'cover/preset', {'list': lid, 'name': 'blue'})
    ok(server, 'cover/preset', {'preset': 'p1', 'name': 'red'})
    good = base64.b64encode(png_of('slate')).decode()
    for bad in (None, 'x', str(lid), 99, 0, True, [lid], {'id': lid}, 1.5, 'p1', '../p1'):   # list がおかしい時に、セットの画像へ落とさない
        for name, body in (('cover/get', {}), ('cover/preset', {'name': 'slate'}), ('cover/set', {'data': good}), ('cover/clear', {})):
            assert call(server, name, {**body, 'list': bad})['error'] == 'no-list', (name, bad)
            assert call(server, name, {**body, 'list': bad, 'preset': 'p1'})['error'] == 'no-list'
    for bad in ('../app', 'green', None, 5, ['blue']):
        assert call(server, 'cover/preset', {'list': lid, 'name': bad})['error'] == 'bad-request'
    for bad in (None, 5, 'x', 'C:/x.png', base64.b64encode(b'GIF89a').decode(), 'A' * (serve.COVER_MAX * 2)):
        assert call(server, 'cover/set', {'list': lid, 'data': bad})['error'] in ('bad-image', 'too-large')
    assert ok(server, 'cover/get', {'list': lid})['choice'] == 'blue' and ok(server, 'cover/get')['choice'] == 'red'
    assert cover_files() == ['my-%d.png' % lid, 'p1.png']


def test_cover_goes_into_every_output(server, data, monkeypatch):
    songs = ids(call(server, 'recommend')['items'])
    a, b = make(server, songs[:2], 'A'), make(server, songs[:3], 'B')
    ok(server, 'cover/preset', {'list': a, 'name': 'purple'})
    ok(server, 'cover/set', {'list': b, 'data': base64.b64encode(JPEG).decode()})
    want = {a: data_url(png_of('purple')), b: data_url(JPEG, 'image/jpeg')}
    handed = []

    def launch(url):   # 渡すとすぐ読みに来るアプリのふり
        handed.append(json.loads(serve.SHELF.get(*re.search(r'/oneclick/([^/]+)/([^/]+)$', url).groups())))
    monkeypatch.setattr(serve.oneclick, 'handler_app', lambda: 'BSManager')
    monkeypatch.setattr(serve.oneclick, 'launch', launch)
    for lid in (a, b):
        assert read_json(ok(server, 'practice/export', {'id': lid})['path'])['image'] == want[lid]
        ok(server, 'practice/export/oneclick', {'id': lid})
        assert handed.pop()['image'] == want[lid]
        assert json.loads(ok(server, 'practice/export/file', {'id': lid})['text'])['image'] == want[lid]
        assert json.loads(serve.export_for_file(lid)[0])['image'] == want[lid]         # exe 版の「名前を付けて保存」
    app = ok(server, 'cover/get')['dataUrl']                                           # セット（選んでいない）はアプリのアイコンのまま
    out = ok(server, 'export/all')['results']
    assert [read_json(x['path'])['image'] for x in out] == [app, want[a], want[b]]
    ok(server, 'export/oneclick/all')
    assert [x['image'] for x in handed] == [app, want[a], want[b]]
    os.remove(serve.PRACTICE.cover_path(a))                                            # ファイルが無くなったらアプリのアイコン
    assert ok(server, 'cover/get', {'list': a})['choice'] == 'app'
    assert read_json(ok(server, 'practice/export', {'id': a})['path'])['image'] == app


# ---- 画面から受け取る物 ----

def test_bad_requests(server, data):
    songs = ids(call(server, 'recommend')['items'])
    lid = make(server, songs[:2])
    e = lambda name, body: call(server, name, body)['error']
    for bad in (None, 'x', 99, True, [lid], {'id': 1}, 1.5):
        for name in ('practice/get', 'practice/rebuild', 'practice/archive', 'practice/delete', 'practice/export', 'practice/export/file'):
            assert e(name, {'id': bad}) == 'no-list', (name, bad)
    one = [{'source': 'bl', 'id': songs[0]}]
    for bad in (None, [], 'x', [songs[0]], [{'source': 'bl'}], [{'id': songs[0]}], [{'source': 'x', 'id': songs[0]}], [{'source': ['bl'], 'id': songs[0]}],
                [{'source': 'bl', 'id': 'https://example.com/'}], [{'source': 'bl', 'id': ['x']}], one * (practice.MAX_SONGS + 1)):
        assert e('practice/songs/add', {'to': lid, 'songs': bad}) == 'bad-request', bad
    assert e('practice/songs/add', {'songs': one}) == 'no-list' and e('practice/songs/add', {'to': lid, 'songs': one, 'preset': 'p9'}) == 'no-preset'
    for bad in (None, 'x', ['skip'], 'delete'):
        assert e('practice/songs/action', {'id': lid, 'song': 1, 'action': bad}) == 'bad-request'
    assert e('practice/songs/action', {'id': lid, 'song': 'x', 'action': 'remove'}) == 'no-song'
    assert e('practice/songs/send', {'id': lid, 'song': 1, 'to': lid}) == 'bad-request'
    assert e('practice/order', {'id': lid}) == 'bad-request' and e('practice/reorder', {'ids': ['1']}) == 'bad-request'
    assert e('practice/where', {}) == 'bad-request' and e('practice/where', {'list': lid, 'song': 99}) == 'no-song'
    assert e('practice/create', {}) == 'bad-name' and e('practice/create', {'name': 'x' * 31}) == 'bad-name'
    assert e('practice/save', {'id': lid, 'changes': {'filename': '../x.bplist'}}) == 'bad-request'   # ファイル名は画面から変えられない
    # 新しいリストを作って入れる: 曲がおかしければ、リストも残さない
    n = len(ok(server, 'status')['practice'])
    assert e('practice/songs/add', {'name': '新しい', 'songs': [{'source': 'bl', 'id': 'nope'}]}) == 'bad-request'
    assert e('practice/songs/send', {'id': lid, 'song': 99, 'move': True, 'name': '新しい'}) == 'no-song'
    assert len(ok(server, 'status')['practice']) == n
    assert ok(server, 'practice/songs/add', {'name': '新しい', 'songs': one})['added'] == 1
    assert [x['name'] for x in ok(server, 'status')['practice']] == ['練習したい曲', '新しい']


def test_archive_restore_delete(server, data):
    songs = ids(call(server, 'recommend')['items'])
    a, b = make(server, songs[:2], 'A'), make(server, songs[:3], 'B')
    assert [x['id'] for x in ok(server, 'practice/reorder', {'ids': [b, a]})['practice']] == [b, a]
    r = ok(server, 'practice/archive', {'id': b})
    assert [x['id'] for x in r['practice']] == [a] and r['practiceArchived'] == 1
    assert [(x['name'], x['songs']) for x in ok(server, 'practice/archived')['archived']] == [('B', 3)]
    r = ok(server, 'practice/restore', {'id': b})
    assert [x['id'] for x in r['practice']] == [a, b] and r['archived'] == []
    r = ok(server, 'practice/delete', {'id': a})
    assert [x['id'] for x in r['practice']] == [b] and call(server, 'practice/get', {'id': a})['error'] == 'no-list'


def test_without_any_data(server, tmp_path, monkeypatch):
    """取得する前でも、リストは作れて画面が開ける（推定は無し）"""
    from core.estimate.engine import Engine
    from core.settings import Settings
    from core.store.db import Store
    st, s = Store(str(tmp_path / 'd' / 'data' / 'blnext.db')), Settings(str(tmp_path / 'd' / 'config'))
    for k, v in (('SETTINGS', s), ('STORE', st), ('ENGINE', Engine(st, s)), ('DATA_DIR', str(tmp_path / 'd'))):
        monkeypatch.setattr(serve, k, v)
    lid = make(server)
    r = ok(server, 'practice/get', {'id': lid})
    assert r['items'] == [] and r['songs'] == [] and ok(server, 'practice/set-songs', {'id': lid, 'preset': 'p1'})['songs'] is None
    st.close()


# ---- ScoreSaber も使う人 ----

def test_songs_ranked_only_on_scoresaber(env, server):
    st, sst = env['st'], env['sst']
    with st.tx():   # 5006 と同じ曲が BeatLeader ではランクでない（手元に譜面が無い）
        st.conn.execute("DELETE FROM leaderboards WHERE leaderboard_id='LB006'")
    lid = make(server, name='両方')
    refs = [{'source': 'ss', 'id': '5006'}, {'source': 'ss', 'id': '5003'}, {'source': 'bl', 'id': 'LB003'}]   # 5003 と LB003 は同じ曲
    assert ok(server, 'practice/songs/add', {'to': lid, 'songs': refs})['added'] == 2
    s = {x['id']: x for x in ok(server, 'practice/get', {'id': lid})['songs']}
    assert set(s) == {'5006', 'LB003'} and s['5006']['source'] == 'ss' and s['LB003']['source'] == 'bl'
    star = lambda db, x: db.q1('SELECT stars FROM leaderboards WHERE leaderboard_id=?', (x,))['stars']
    assert s['5006']['stars'] == star(sst, '5006') and s['LB003']['stars'] == star(st, 'LB003')
    t = sst.q1("SELECT timeset, acc FROM scores WHERE leaderboard_id='5006' AND player_id=?", (env['fss'].self_id,))
    assert s['5006']['last'] == t['timeset'] and s['5006']['best'] == t['acc'] and s['5006']['bestSource'] == 'ss'
    assert s['LB003']['estSource'] == 'bl' and s['LB003']['est'] and s['5006']['est'] is None   # 推定は BeatLeader のセットの先頭の物
    assert sst.q('SELECT * FROM practice_lists') == [] and len(st.q('SELECT * FROM practice_lists')) == 1   # 持つ所は BeatLeader の DB だけ
    r = ok(server, 'practice/export/file', {'id': lid})
    assert len(json.loads(r['text'])['songs']) == 2
    # ScoreSaber のセットのリストからも入れられる
    serve._api_recommend({'preset': env['p2']})
    got = ok(server, 'practice/set-songs', {'id': lid, 'preset': env['p2']})
    assert got['source'] == 'ss' and got['songs']


def test_estimate_comes_from_the_first_beatleader_set(env, server):
    s = env['s']
    s.reorder_presets([env['p2'], 'p1'])
    assert serve._practice_est()[0] == 'bl'
    s.update({'source': 'ss'}, preset='p1')                  # BeatLeader のセットが無ければ ScoreSaber の先頭
    src, est = serve._practice_est()
    assert src == 'ss' and est and est[0]['leaderboard_id'].isdigit()


def test_refresh_uses_the_practice_lists():
    """取得（REFRESHER）が、ランク外の曲の記録を聞く課題曲リストを受け取っている"""
    assert serve.REFRESHER.practice() is serve.PRACTICE and serve.COLLECT.practice is serve.PRACTICE
