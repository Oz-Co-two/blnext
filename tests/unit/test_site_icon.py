# BeatLeader・ScoreSaber の公式のアイコン（core/fetch/site_icon.py と serve.py の POST /__api/home/srcicons）: 決まった URL だけを取る・
# 転送で外へ出ない・PNG の印と大きさ・一度ためたら取りに行かない・取れなかった時（無い・画像でない＝ファイルに残して開き直しても取らない／
# 通信の失敗＝開いている間だけ）・ネットに出ない設定・画面から場所や URL を渡せない・ScoreSaber を使わない人は取りに行かない。
# 通信は作り物（ネットに出ない）。アイコンの中身も作り物の PNG（他社のロゴの画像はリポジトリに入れない）
import base64, io, json, os, struct, urllib.error, urllib.request, zlib

import pytest

import serve
from core.fetch import site_icon
from core.settings import Settings
from fakebl import Resp

BL, SS = site_icon.URLS['bl'], site_icon.URLS['ss']


def png(w=32, h=32, rgb=(255, 0, 0)):
    """w×h の一色の PNG（作り物のアイコン）"""
    raw = b''.join(b'\x00' + bytes(rgb) * w for _ in range(h))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


BL_PNG, SS_PNG = png(96, 96, (255, 0, 128)), png(32, 32, (255, 220, 0))


def http_err(code):
    return urllib.error.HTTPError('https://x', code, 'x', {}, io.BytesIO(b''))


class Opener:
    """urlopen の代わり。URL → 答え（bytes なら 200 の本体・例外なら投げる・Resp ならそのまま。無ければ作り物の PNG）"""
    def __init__(self, answers=None):
        self.answers = answers or {}
        self.reqs = []

    def __call__(self, req, timeout):
        self.reqs.append(req)
        a = self.answers.get(req.full_url, BL_PNG if req.full_url == BL else SS_PNG)
        if isinstance(a, BaseException):
            raise a
        return Resp(a) if isinstance(a, bytes) else a

    @property
    def urls(self):
        return [r.full_url for r in self.reqs]


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def net(monkeypatch):
    """取りに行ける設定（テスト全体は BLN_NO_NET=1。通信は必ず作り物の Opener）"""
    monkeypatch.setenv('BLN_NO_NET', '0')


def make(tmp_path, answers=None, clock=None):
    op, clock = Opener(answers), clock or Clock()
    return site_icon.SiteIcons(str(tmp_path / 'site_icons'), 'blnext/test', opener=op, clock=clock), op, clock


# ---- 中身の確かめ ----

def test_check():
    assert site_icon.png_size(BL_PNG) == (96, 96) and site_icon.check(BL_PNG) and site_icon.check(SS_PNG)
    assert site_icon.check(png(16, 16)) and site_icon.check(png(512, 16))
    assert not site_icon.check(png(8, 8)) and not site_icon.check(png(600, 32))            # 小さすぎる・大きすぎる絵
    assert not site_icon.check(SS_PNG + bytes(site_icon.MAX_BYTES))                         # 大きすぎる中身
    for bad in (b'<html>not found</html>', b'', None, b'\xff\xd8\xff\xe0jpeg', b'GIF89a' + bytes(30), b'\x89PNG\r\n\x1a\n' + bytes(20)):
        assert not site_icon.check(bad)


def test_urls_are_fixed_https_of_the_services():
    assert set(site_icon.URLS) == {'bl', 'ss'}
    for url in site_icon.URLS.values():
        assert url.startswith('https://') and url.endswith('.png')
    assert site_icon.avatar.allowed(BL, site_icon.ALLOWED_HOSTS) and site_icon.avatar.allowed(SS, site_icon.ALLOWED_HOSTS)
    assert not site_icon.avatar.allowed('https://avatars.steamstatic.com/x.png', site_icon.ALLOWED_HOSTS)   # アバターだけのホスト


def test_name_follows_url(monkeypatch):
    a = site_icon.name_of('bl')
    assert a.startswith('bl-') and a.endswith('.png') and '/' not in a and site_icon.name_of('ss').startswith('ss-')
    monkeypatch.setitem(site_icon.URLS, 'bl', BL + '?v=2')
    assert site_icon.name_of('bl') != a


# ---- 取ってためる ----

def test_fetch_and_store(tmp_path, net):
    a, op, _ = make(tmp_path)
    assert a.get('bl') == BL_PNG and a.get('ss') == SS_PNG
    assert op.urls == [BL, SS] and op.reqs[0].get_header('User-agent') == 'blnext/test'
    assert sorted(os.listdir(tmp_path / 'site_icons')) == sorted([site_icon.name_of('bl'), site_icon.name_of('ss')])   # .tmp も failed.json も無い
    assert a.get('bl') == BL_PNG and a.get('ss') == SS_PNG and len(op.reqs) == 2    # 一度ためたら二度と取りに行かない
    b, op2, _ = make(tmp_path)                                                    # アプリを開き直しても
    assert b.get('bl') == BL_PNG and op2.reqs == []


@pytest.mark.parametrize('src', ['xx', '', None, '../bl', 'bl/../ss', 'https://evil.example/x.png', 'C:/x.png'])
def test_unknown_source_is_not_fetched(tmp_path, net, src):
    a, op, _ = make(tmp_path)
    assert a.get(src) is None and op.reqs == []
    assert not os.path.exists(tmp_path / 'site_icons')


@pytest.mark.parametrize('answer', [b'<!DOCTYPE html><html>app</html>', b'', png(8, 8), Resp(SS_PNG, headers={'Content-Length': str(site_icon.MAX_BYTES + 1)}),
                                    http_err(404), http_err(403)], ids=['html', 'empty', 'tiny', 'big-header', '404', '403'])
def test_gone_is_remembered_across_restarts(tmp_path, net, answer):
    """無い・画像でない時はためず、failed.json に残して GONE_DAYS 日は取りに行かない（アプリを開き直しても）"""
    clock = Clock()
    a, op, _ = make(tmp_path, {SS: answer}, clock)
    assert a.get('ss') is None and not os.path.exists(a.path('ss'))
    assert a.get('ss') is None and len(op.reqs) == 1
    with open(tmp_path / 'site_icons' / site_icon.FAILED, encoding='utf-8') as f:
        assert list(json.load(f)) == [SS]
    assert a.get('bl') == BL_PNG                                                   # ほかの取り先は取りに行く
    b, op2, _ = make(tmp_path, {SS: answer}, clock)                                # 開き直した
    assert b.get('ss') is None and op2.reqs == []
    clock.t += site_icon.GONE_DAYS * 86400 + 1                                     # 過ぎたら取り直す（取れたら覚えた物を消す）
    c, op3, _ = make(tmp_path, clock=clock)
    assert c.get('ss') == SS_PNG and op3.urls == [SS]
    assert not os.path.exists(tmp_path / 'site_icons' / site_icon.FAILED)


@pytest.mark.parametrize('err', [http_err(503), http_err(429), urllib.error.URLError('offline'), TimeoutError('timed out'), Resp(SS_PNG, status=502)],
                         ids=['503', '429', 'offline', 'timeout', 'status-502'])
def test_network_failure_retries_sooner(tmp_path, net, err):
    """通信の失敗は、アプリを開いている間 NET_TTL だけ取り直さない（ファイルには残さない＝開き直したら取る）"""
    a, op, clock = make(tmp_path, {SS: err})
    assert a.get('ss') is None and a.get('ss') is None and len(op.reqs) == 1
    assert not os.path.exists(tmp_path / 'site_icons' / site_icon.FAILED)
    clock.t += site_icon.NET_TTL + 1
    op.answers[SS] = SS_PNG
    assert a.get('ss') == SS_PNG and len(op.reqs) == 2
    b, op2, _ = make(tmp_path / 'other', {SS: err})
    assert b.get('ss') is None
    c, op3, _ = make(tmp_path / 'other')
    assert c.get('ss') == SS_PNG and len(op3.reqs) == 1


def test_broken_failed_file_is_ignored(tmp_path, net):
    os.makedirs(tmp_path / 'site_icons')
    (tmp_path / 'site_icons' / site_icon.FAILED).write_text('{broken', encoding='utf-8')
    a, op, _ = make(tmp_path)
    assert a.get('bl') == BL_PNG and len(op.reqs) == 1
    (tmp_path / 'site_icons' / site_icon.FAILED).write_text(json.dumps([1, 2]), encoding='utf-8')
    b, op2, _ = make(tmp_path)
    assert b.get('ss') == SS_PNG and len(op2.reqs) == 1


def test_no_net_uses_only_stored(tmp_path, monkeypatch):
    monkeypatch.setenv('BLN_NO_NET', '1')
    a, op, _ = make(tmp_path)
    assert a.get('bl') is None and op.reqs == []
    os.makedirs(tmp_path / 'site_icons')
    (tmp_path / 'site_icons' / site_icon.name_of('bl')).write_bytes(BL_PNG)
    assert a.get('bl') == BL_PNG and a.get('ss') is None and op.reqs == []


def test_broken_stored_file_is_fetched_again(tmp_path, net):
    a, op, _ = make(tmp_path)
    os.makedirs(tmp_path / 'site_icons')
    (tmp_path / 'site_icons' / site_icon.name_of('bl')).write_bytes(b'<html>broken</html>')
    assert a.get('bl') == BL_PNG and len(op.reqs) == 1 and a.cached('bl') == BL_PNG


def test_new_url_fetches_again_and_drops_old(tmp_path, net, monkeypatch):
    """URL を変えた版では取り直し、同じ取り先の前の物は消す（ほかの取り先・ほかのファイルには触らない）"""
    a, op, _ = make(tmp_path)
    assert a.get('bl') == BL_PNG and a.get('ss') == SS_PNG
    old = site_icon.name_of('bl')
    (tmp_path / 'site_icons' / 'note.txt').write_text('x', encoding='utf-8')
    monkeypatch.setitem(site_icon.URLS, 'bl', BL + '?v=2')
    other = png(64, 64)
    op.answers[BL + '?v=2'] = other
    assert a.get('bl') == other and op.urls[-1] == BL + '?v=2'
    names = set(os.listdir(tmp_path / 'site_icons'))
    assert old not in names and {site_icon.name_of('bl'), site_icon.name_of('ss'), 'note.txt'} <= names


def test_redirect_only_within_allowed_hosts():
    hd = site_icon._AllowedOnly()
    req = urllib.request.Request(SS)
    for bad in ('https://evil.example/x.png', 'http://scoresaber.com/x.png', 'https://avatars.steamstatic.com/x.png', 'https://127.0.0.1/x.png'):
        assert hd.redirect_request(req, None, 302, 'Found', {}, bad) is None, bad
    assert hd.redirect_request(req, None, 302, 'Found', {}, 'https://www.scoresaber.com/f.png').full_url == 'https://www.scoresaber.com/f.png'
    # アバターの転送の決まりは変わらない（steamstatic は許す）
    assert site_icon.avatar._AllowedOnly().redirect_request(req, None, 302, 'Found', {}, 'https://avatars.steamstatic.com/x.png')


# ---- serve.py の home/srcicons ----

@pytest.fixture
def env(tmp_path, monkeypatch):
    s = Settings(str(tmp_path / 'config'))
    s.update({'player_id': '9001', 'ss_player_id': '7001'})
    icons, op, _ = make(tmp_path)
    monkeypatch.setattr(serve, 'SETTINGS', s)
    monkeypatch.setattr(serve, 'SRC_ICONS', icons)
    return {'s': s, 'op': op, 'icons': icons}


def data_url(raw):
    return 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')


def test_api_returns_data_urls(env, net):
    r = serve._api_home_srcicons({})
    assert r == {'icons': {'bl': data_url(BL_PNG), 'ss': data_url(SS_PNG)}}
    # 画面から渡した物は使わない（URL も場所も取り先の名前も受け取らない）
    assert serve._api_home_srcicons({'url': 'https://evil.example/x.png', 'path': 'C:/x.png', 'src': '../x'}) == r
    assert env['op'].urls == [BL, SS]


def test_api_bl_only_does_not_fetch(env, net):
    """ScoreSaber を使わない人（ScoreSaber のプレイヤーが無い）には出さないので、サイトに取りに行かない"""
    env['s'].update({'ss_player_id': ''})
    assert serve._api_home_srcicons({}) == {'icons': {'bl': None, 'ss': None}}
    assert env['op'].reqs == []


def test_api_failure_and_no_net(env, net, monkeypatch, tmp_path):
    env['op'].answers[SS] = http_err(404)
    assert serve._api_home_srcicons({}) == {'icons': {'bl': data_url(BL_PNG), 'ss': None}}   # 取れない物は null（画面は文字の印）
    monkeypatch.setenv('BLN_NO_NET', '1')
    icons, op, _ = make(tmp_path / 'no_net')
    monkeypatch.setattr(serve, 'SRC_ICONS', icons)
    assert serve._api_home_srcicons({}) == {'icons': {'bl': None, 'ss': None}} and op.reqs == []


def test_api_needs_token():
    """合言葉の要る口（公開の口ではない）"""
    import http.client, threading
    httpd = serve.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        c.request('POST', '/__api/home/srcicons', body=b'{}', headers={'Content-Type': 'application/json', 'X-BLN-Request': '1'})
        r = c.getresponse()
        r.read()
        assert r.status == 403
        c.request('POST', '/__api/home/srcicons', body=b'{}', headers={'Content-Type': 'application/json', 'X-BLN-Request': '1',
                                                                      'X-BLN-Token': serve.SESSION_TOKEN})
        r = c.getresponse()
        assert r.status == 200 and b'"ok": true' in r.read()
        c.close()
    finally:
        httpd.shutdown()
        httpd.server_close()
