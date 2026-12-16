# プレイヤーのアバター画像（core/fetch/avatar.py と serve.py の POST /__api/home/avatar）: 許すホストだけ・転送で外へ出ない・
# 画像の印と大きさ・ためた URL は取り直さない・URL が変われば取る・取れなかった URL を覚える・ネットに出ない設定・ためる枚数の上限・
# API は今のホームの表示の取り先の DB の自分の URL から data: URL を返す。通信は作り物（ネットに出ない）。URL は作り物（本物の人の物ではない）
import base64, io, os, urllib.error, urllib.request

import pytest

import serve
from core.fetch import avatar
from core.settings import Settings
from core.store.db import Store
from fakebl import Resp

BL_URL = 'https://cdn.assets.beatleader.com/test-avatar.png'
SS_URL = 'https://cdn.scoresaber.com/avatars/test-avatar.jpg'
JPEG = b'\xff\xd8\xff\xe0' + b'jpeg-body' * 50
PNG = b'\x89PNG\r\n\x1a\n' + b'png-body' * 50
GIF = b'GIF89a' + b'gif-body' * 50
WEBP = b'RIFF\x10\x00\x00\x00WEBPVP8 ' + b'webp-body' * 50


def http_err(code):
    return urllib.error.HTTPError('https://x', code, 'x', {}, io.BytesIO(b''))


class Opener:
    """urlopen の代わり。URL → 答え（bytes なら 200 の本体・例外なら投げる・Resp ならそのまま。無ければ PNG）"""
    def __init__(self, answers=None):
        self.answers = answers or {}
        self.reqs = []

    def __call__(self, req, timeout):
        self.reqs.append(req)
        a = self.answers.get(req.full_url, PNG)
        if isinstance(a, BaseException):
            raise a
        return Resp(a) if isinstance(a, bytes) else a

    @property
    def urls(self):
        return [r.full_url for r in self.reqs]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def net(monkeypatch):
    """取りに行ける設定（テスト全体は BLN_NO_NET=1。通信は必ず作り物の Opener）"""
    monkeypatch.setenv('BLN_NO_NET', '0')


def make(tmp_path, answers=None):
    op, clock = Opener(answers), Clock()
    return avatar.Avatars(str(tmp_path / 'avatars'), 'blnext/test', opener=op, clock=clock), op, clock


# ---- URL と中身の確かめ ----

@pytest.mark.parametrize('url', [BL_URL, 'https://cdn.assets.beatleader.xyz/a.png', 'https://beatleader.com/a.gif', SS_URL,
                                 'https://avatars.steamstatic.com/abc_full.jpg', 'https://CDN.ScoreSaber.com/avatars/x.jpg',
                                 'https://cdn.scoresaber.com:443/avatars/x.jpg'])
def test_allowed_hosts(url):
    assert avatar.allowed(url)


@pytest.mark.parametrize('url', ['http://cdn.scoresaber.com/avatars/x.jpg',            # https だけ
                                 'https://evil.example/x.png', 'https://notscoresaber.com/x.jpg', 'https://scoresaber.com.evil.example/x.jpg',
                                 'https://user@cdn.scoresaber.com/x.jpg', 'https://cdn.scoresaber.com:8443/x.jpg',
                                 'https://127.0.0.1/x.png', 'file:///C:/x.png', 'data:image/png;base64,AAAA', '/x.png', '',
                                 'https://cdn.scoresaber.com/' + 'a' * avatar.MAX_URL, None, 123, 'https://cdn.scoresaber.com:abc/x.jpg'])
def test_other_urls_are_not_allowed(url):
    assert not avatar.allowed(url)


def test_image_type():
    assert avatar.image_type(JPEG) == 'image/jpeg' and avatar.image_type(PNG) == 'image/png'
    assert avatar.image_type(GIF) == 'image/gif' and avatar.image_type(b'GIF87a' + b'x') == 'image/gif'
    assert avatar.image_type(WEBP) == 'image/webp'
    assert avatar.image_type(b'RIFF\x10\x00\x00\x00WAVE') is None                # RIFF でも WebP でない物
    assert avatar.image_type(b'<html>not found</html>') is None and avatar.image_type(b'') is None and avatar.image_type(None) is None
    assert avatar.image_type(b'\x89PNG\r\n\x1a\n' + bytes(avatar.MAX_BYTES)) is None   # 大きすぎる


def test_name_follows_url():
    assert avatar.name_of(BL_URL) == avatar.name_of(BL_URL) != avatar.name_of(BL_URL + '?v=2')
    assert avatar.name_of(BL_URL).endswith(avatar.EXT) and '/' not in avatar.name_of(BL_URL)


# ---- 取ってためる ----

def test_fetch_and_store(tmp_path, net):
    a, op, _ = make(tmp_path, {BL_URL: GIF})
    assert a.get(BL_URL) == (GIF, 'image/gif')
    assert op.urls == [BL_URL] and op.reqs[0].get_header('User-agent') == 'blnext/test'
    with open(a.path(BL_URL), 'rb') as f:
        assert f.read() == GIF
    assert [n for n in os.listdir(tmp_path / 'avatars')] == [avatar.name_of(BL_URL)]   # 書き終えてから置き換える（.tmp が残らない）
    assert a.get(BL_URL) == (GIF, 'image/gif') and len(op.reqs) == 1                  # ためた URL は二度と取りに行かない


def test_new_url_is_fetched(tmp_path, net):
    """URL が変わった（アバターを変えた）ら取り直す。前の URL の物は残っていても使わない"""
    a, op, _ = make(tmp_path, {BL_URL: PNG, BL_URL + '?v=2': JPEG})
    assert a.get(BL_URL) == (PNG, 'image/png')
    assert a.get(BL_URL + '?v=2') == (JPEG, 'image/jpeg')
    assert op.urls == [BL_URL, BL_URL + '?v=2']


def test_not_allowed_is_not_fetched(tmp_path, net):
    a, op, _ = make(tmp_path)
    for url in ('https://evil.example/x.png', 'http://cdn.scoresaber.com/x.jpg', None, ''):
        assert a.get(url) is None
    assert op.reqs == []
    assert not os.path.exists(tmp_path / 'avatars')


@pytest.mark.parametrize('answer', [b'<html>404</html>', b'', Resp(PNG, headers={'Content-Length': str(avatar.MAX_BYTES + 1)}),
                                    b'\x89PNG\r\n\x1a\n' + bytes(avatar.MAX_BYTES)], ids=['html', 'empty', 'big-header', 'big-body'])
def test_not_an_image_is_not_stored(tmp_path, net, answer):
    a, op, clock = make(tmp_path, {SS_URL: answer})
    assert a.get(SS_URL) is None
    assert not os.path.exists(a.path(SS_URL))
    assert a.get(SS_URL) is None and len(op.reqs) == 1            # 覚えて、すぐには取り直さない
    clock.t += avatar.NET_TTL + 1
    assert a.get(SS_URL) is None and len(op.reqs) == 1            # 無い・画像でない物は長く覚える
    clock.t += avatar.GONE_TTL
    assert a.get(SS_URL) is None and len(op.reqs) == 2


def test_not_found_is_remembered(tmp_path, net):
    a, op, clock = make(tmp_path, {SS_URL: http_err(404)})
    assert a.get(SS_URL) is None and a.get(SS_URL) is None and len(op.reqs) == 1
    assert a.get(BL_URL) == (PNG, 'image/png')                     # ほかの URL は取りに行く
    clock.t += avatar.GONE_TTL + 1
    op.answers[SS_URL] = JPEG
    assert a.get(SS_URL) == (JPEG, 'image/jpeg')


@pytest.mark.parametrize('err', [http_err(503), http_err(429), urllib.error.URLError('offline'), TimeoutError('timed out')],
                         ids=['503', '429', 'offline', 'timeout'])
def test_network_failure_retries_sooner(tmp_path, net, err):
    a, op, clock = make(tmp_path, {SS_URL: err})
    assert a.get(SS_URL) is None and a.get(SS_URL) is None and len(op.reqs) == 1
    clock.t += avatar.NET_TTL + 1
    op.answers[SS_URL] = JPEG
    assert a.get(SS_URL) == (JPEG, 'image/jpeg') and len(op.reqs) == 2


def test_no_net_uses_only_stored(tmp_path, monkeypatch):
    monkeypatch.setenv('BLN_NO_NET', '1')
    a, op, _ = make(tmp_path)
    assert a.get(BL_URL) is None and op.reqs == []
    os.makedirs(tmp_path / 'avatars')
    (tmp_path / 'avatars' / avatar.name_of(BL_URL)).write_bytes(WEBP)
    assert a.get(BL_URL) == (WEBP, 'image/webp') and op.reqs == []


def test_broken_stored_file_is_fetched_again(tmp_path, net):
    a, op, _ = make(tmp_path)
    os.makedirs(tmp_path / 'avatars')
    (tmp_path / 'avatars' / avatar.name_of(BL_URL)).write_bytes(b'broken')
    assert a.get(BL_URL) == (PNG, 'image/png') and len(op.reqs) == 1
    assert a.cached(BL_URL) == (PNG, 'image/png')


def test_old_files_are_pruned(tmp_path, net):
    """ためる枚数は KEEP_FILES まで（古い順に消す。今ためた物と新しい物は残す）"""
    a, op, _ = make(tmp_path)
    urls = ['https://cdn.scoresaber.com/avatars/%d.jpg' % i for i in range(avatar.KEEP_FILES + 3)]
    for i, url in enumerate(urls):
        assert a.get(url)
        os.utime(a.path(url), (1000 + i, 1000 + i))   # 取った順に古い
    names = set(os.listdir(tmp_path / 'avatars'))
    assert len(names) == avatar.KEEP_FILES
    assert names == {avatar.name_of(u) for u in urls[-avatar.KEEP_FILES:]}
    os.makedirs(tmp_path / 'avatars' / 'other.txt.d')   # ほかの物には触らない
    assert a.get(urls[0]) and avatar.name_of(urls[0]) in os.listdir(tmp_path / 'avatars')


def test_redirect_only_within_allowed_hosts():
    hd = avatar._AllowedOnly()
    req = urllib.request.Request(SS_URL)
    assert hd.redirect_request(req, None, 302, 'Found', {}, 'https://evil.example/x.jpg') is None
    assert hd.redirect_request(req, None, 302, 'Found', {}, 'http://cdn.scoresaber.com/x.jpg') is None    # https だけ
    assert hd.redirect_request(req, None, 302, 'Found', {}, 'https://127.0.0.1/x.jpg') is None
    assert hd.redirect_request(req, None, 302, 'Found', {}, 'https://avatars.steamstatic.com/x.jpg').full_url == 'https://avatars.steamstatic.com/x.jpg'


# ---- serve.py の home/avatar ----

@pytest.fixture
def env(tmp_path, monkeypatch):
    """BeatLeader と ScoreSaber の DB に自分の行（avatar の URL）だけを入れる。アバターの置き場所は作り物の通信"""
    st = Store(str(tmp_path / 'data' / 'blnext.db'))
    sst = Store(str(tmp_path / 'data' / 'blnext-ss.db'), source='ss')
    s = Settings(str(tmp_path / 'config'))
    s.update({'player_id': '9001', 'ss_player_id': '7001'})
    with st.tx():
        st.conn.execute("INSERT INTO players(player_id, name, country, pp, is_self, avatar) VALUES('9001', 'BL さん', 'jp', 100, 1, ?)", (BL_URL,))
        st.conn.execute("INSERT INTO players(player_id, name, country, pp, is_self, avatar) VALUES('9002', 'ほかの人', 'jp', 90, 0, ?)",
                        ('https://cdn.assets.beatleader.com/other.png',))
    with sst.tx():
        sst.conn.execute("INSERT INTO players(player_id, name, country, pp, is_self, avatar) VALUES('7001', 'SS さん', 'jp', 50, 1, ?)", (SS_URL,))
    a, op, _ = make(tmp_path, {BL_URL: PNG, SS_URL: JPEG})
    monkeypatch.setattr(serve, 'SETTINGS', s)
    monkeypatch.setattr(serve, 'STORE', st)
    monkeypatch.setattr(serve, 'SS_STORE', sst)
    monkeypatch.setattr(serve, 'SS_ENGINE', None)
    monkeypatch.setattr(serve, 'AVATARS', a)
    yield {'st': st, 'sst': sst, 's': s, 'op': op}
    st.close()
    sst.close()


def data_url(raw, typ):
    return 'data:%s;base64,%s' % (typ, base64.b64encode(raw).decode('ascii'))


def test_api_returns_data_url_of_the_home_source(env, net):
    s, op = env['s'], env['op']
    r = serve._api_home_avatar({})
    assert r == {'source': 'bl', 'avatar': data_url(PNG, 'image/png')}
    # ScoreSaber の表示は ScoreSaber の DB の自分の物
    s.update({'home_source': 'ss'})
    assert serve._api_home_avatar({}) == {'source': 'ss', 'avatar': data_url(JPEG, 'image/jpeg')}
    assert op.urls == [BL_URL, SS_URL]
    # 画面から渡した物は使わない（URL も場所も受け取らない）
    assert serve._api_home_avatar({'url': 'https://evil.example/x.png', 'path': 'C:/x.png'})['avatar'] == data_url(JPEG, 'image/jpeg')
    assert len(op.reqs) == 2
    # ScoreSaber のプレイヤーを外すと BeatLeader の表示（home_source が ss のままでも）
    s.update({'ss_player_id': ''})
    assert serve._api_home_avatar({})['source'] == 'bl'


def test_api_without_avatar(env, net):
    st, op = env['st'], env['op']
    with st.tx():
        st.conn.execute("UPDATE players SET avatar='' WHERE player_id='9001'")
    assert serve._api_home_avatar({}) == {'source': 'bl', 'avatar': None}
    with st.tx():
        st.conn.execute("UPDATE players SET avatar='https://evil.example/x.png' WHERE player_id='9001'")   # 許さないホスト
    assert serve._api_home_avatar({}) == {'source': 'bl', 'avatar': None}
    env['s'].update({'player_id': ''})                                                                     # プレイヤーが無い
    assert serve._api_home_avatar({}) == {'source': 'bl', 'avatar': None}
    assert op.reqs == []


def test_api_no_net_returns_only_stored(env):
    # テスト全体の BLN_NO_NET=1 のまま: ためた物が無ければ null、あれば返す
    assert serve._api_home_avatar({}) == {'source': 'bl', 'avatar': None} and env['op'].reqs == []
    os.makedirs(os.path.dirname(serve.AVATARS.path(BL_URL)), exist_ok=True)
    with open(serve.AVATARS.path(BL_URL), 'wb') as f:
        f.write(GIF)
    assert serve._api_home_avatar({})['avatar'] == data_url(GIF, 'image/gif')


def test_api_needs_token():
    """合言葉の要る口（公開の口ではない）"""
    import http.client, threading
    httpd = serve.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        c.request('POST', '/__api/home/avatar', body=b'{}', headers={'Content-Type': 'application/json', 'X-BLN-Request': '1'})
        r = c.getresponse()
        r.read()
        assert r.status == 403
        c.request('POST', '/__api/home/avatar', body=b'{}', headers={'Content-Type': 'application/json', 'X-BLN-Request': '1',
                                                                    'X-BLN-Token': serve.SESSION_TOKEN})
        r = c.getresponse()
        assert r.status == 200 and b'"ok": true' in r.read()
        c.close()
    finally:
        httpd.shutdown()
        httpd.server_close()
