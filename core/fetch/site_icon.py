# BeatLeader・ScoreSaber の公式のアイコン（各サービスのサイトのアイコン＝favicon）。ホームの BL / SS の切り替えとプロフィールのカードに、
# 取り先の名前と一緒に出す（ScoreSaber を使う時だけ。2026-12-13 の利用者の要望「SS と BL の表示の違いが分かりにくい」）。
# 他社のロゴの画像は、配る zip・リポジトリ（GitHub に公開される）に入れない。アプリが初めて要った時に各サービスのサイトから取ってきて、
# 書き込み先の data/site_icons/ にためる（利用者と決めた）。画面へは合言葉の要る API（serve.py の home/srcicons）が data: URL で返す
# （アバター＝avatar.py と同じ。画面の CSP は外の画像を読めない・合言葉なしで返す公開の口は増やさない）。
#  - 取り先は下の URLS の決まった URL だけ（各サイトの <link rel="icon"> の PNG。画面からは何も受け取らない）。転送は avatar.py と同じ
#    仕組みで、許すホスト（ALLOWED_HOSTS・https）の中だけ追う
#  - 中身は PNG の印があり、MAX_BYTES 以下・縦横が MIN_SIDE〜MAX_SIDE の物だけをためる（サイトの作りが変わって HTML などが返っても
#    ためない。画面は「BL」「SS」の文字の印のまま）
#  - 一度ためたら二度と取りに行かない（サービスがアイコンを変えても、ためた物を使い続ける）。ためる名前は URL から決めるので、URL を
#    変えた版では取り直す（前の URL の物は消す）
#  - 取れなかった時: 無い（4xx）・画像でない時は、ためる所の failed.json に残して GONE_DAYS 日は取りに行かない（アプリを開き直すたびに
#    取りに行かない）。通信の失敗・5xx・429 は、アプリを開いている間だけ NET_TTL 取り直さない
#  - ネットに出ない設定（BLN_NO_NET=1。テスト・使い方の画像）では取りに行かず、ためた物だけを返す
import hashlib, http.client, json, logging, os, struct, threading, time, urllib.error, urllib.request

from .. import fsutil
from . import avatar

log = logging.getLogger('bln.siteicon')

# 取り先 → アイコンの URL（2026-12-13 に各サイトのトップの <link rel="icon"> で確かめた。どちらも地が透明の PNG。ScoreSaber の大きい
# アイコン＝apple-touch-icon・icon-192 は地が塗ってあるので使わない）
URLS = {'bl': 'https://beatleader.com/assets/favicon-96x96.png',   # 96×96
        'ss': 'https://scoresaber.com/favicon-32x32.png'}          # 32×32（ドット絵）
ALLOWED_HOSTS = ('beatleader.com', 'beatleader.xyz', 'scoresaber.com')   # 取りに行ってよいホスト（その名前とその下。転送も）
MAX_BYTES = 256 * 1024   # 1枚の上限（どちらも数KB）
MIN_SIDE, MAX_SIDE = 16, 512
TIMEOUT = 5              # 秒
GONE_DAYS = 7            # 日。無い（4xx）・画像でない時に、取りに行かない間（failed.json に残す）
NET_TTL = 5 * 60         # 秒。通信の失敗・5xx・429 の時に、取り直さない間（アプリを開いている間だけ）
FAILED = 'failed.json'
PNG_SIG = b'\x89PNG\r\n\x1a\n'


def png_size(data):
    """PNG の (幅, 高さ)。PNG の印・IHDR が無ければ None"""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 24 or not data.startswith(PNG_SIG) or data[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', data[16:24])


def check(data):
    """ためてよいアイコンか（PNG・MAX_BYTES 以下・縦横が MIN_SIDE〜MAX_SIDE）"""
    size = png_size(data)
    return bool(size) and len(data) <= MAX_BYTES and all(MIN_SIDE <= x <= MAX_SIDE for x in size)


def name_of(src):
    """取り先 → ためるファイルの名前（<取り先>-<URL の SHA-256 の頭>.png。URL を変えた版では名前も変わる）"""
    return '%s-%s.png' % (src, hashlib.sha256(URLS[src].encode('utf-8')).hexdigest()[:16])


class _AllowedOnly(avatar._AllowedOnly):
    """転送は ALLOWED_HOSTS（https）の中だけ追う"""
    hosts = ALLOWED_HOSTS


_OPENER = urllib.request.build_opener(_AllowedOnly)


def _urlopen(req, timeout):
    return _OPENER.open(req, timeout=timeout)


class _Fail(Exception):
    """kind: gone（無い・画像でない。failed.json に残す）/ retry（5xx・429・つながらない。アプリを開いている間だけ覚える）"""
    def __init__(self, kind, detail):
        super().__init__('%s %s' % (kind, detail))
        self.kind = kind


class SiteIcons:
    """サービスのアイコンの置き場所。get('bl'|'ss') → PNG の中身か None（画面は「BL」「SS」の文字の印）"""

    def __init__(self, folder, user_agent, opener=None, clock=time.time):
        self.folder = folder
        self.user_agent = user_agent
        self._open = opener or _urlopen
        self._clock = clock               # 壁の時計（failed.json の時刻はアプリを開き直しても使う）
        self._lock = threading.Lock()     # 取りに行くのは1本ずつ（同じアイコンを2つの要求が同時に取りに行かない）
        self._retry_at = {}               # URL → この時刻までは取り直さない（通信の失敗。アプリを開いている間だけ）
        self._gone = None                 # URL → この時刻までは取りに行かない（無い・画像でない。failed.json。初めて要った時に読む）

    def path(self, src):
        return os.path.join(self.folder, name_of(src))

    def cached(self, src):
        """ためた物。無い・読めない・形が違えば None"""
        try:
            with open(self.path(src), 'rb') as f:
                data = f.read(MAX_BYTES + 1)
        except OSError:
            return None
        return data if check(data) else None

    def get(self, src):
        """取り先のアイコン（PNG の中身）。ためた物があればそれ、無ければ取ってためる。知らない取り先・取れない・取りに行かない時は None"""
        if src not in URLS:
            return None
        got = self.cached(src)
        url = URLS[src]
        if got or os.environ.get('BLN_NO_NET') == '1' or not self._may_fetch(url):
            return got
        with self._lock:
            got = self.cached(src)   # 待っている間に、ほかの要求が取ってためた
            if got or not self._may_fetch(url):
                return got
            try:
                data = self._download(url)
            except _Fail as e:
                log.warning('site icon %s: %s', src, e)
                if e.kind == 'gone':
                    self._remember_gone(url)
                else:
                    self._retry_at[url] = self._clock() + NET_TTL
                return None
            try:
                os.makedirs(self.folder, exist_ok=True)
                fsutil.write_atomic(self.path(src), data)
                self._drop_old(src)
                self._forget_gone(url)
            except OSError as e:   # ためられなくても、今回は返す
                log.warning('site icon %s: cannot save: %s', src, e)
            log.info('site icon %s %dB', src, len(data))
            return data

    def _may_fetch(self, url):
        now = self._clock()
        return now >= self._retry_at.get(url, 0.0) and now >= self._gone_map().get(url, 0.0)

    # ---- 取れなかった URL（無い・画像でない）を failed.json に残す（URL → この時刻までは取りに行かない） ----
    def _gone_map(self):
        if self._gone is None:
            try:
                with open(os.path.join(self.folder, FAILED), encoding='utf-8') as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = {}
            self._gone = {k: float(v) for k, v in d.items() if isinstance(k, str) and isinstance(v, (int, float))} if isinstance(d, dict) else {}
        return self._gone

    def _save_gone(self):
        now = self._clock()
        self._gone = {k: v for k, v in self._gone_map().items() if v > now and k in URLS.values()}   # 過ぎた物・今は使わない URL は消す
        p = os.path.join(self.folder, FAILED)
        try:
            if self._gone:
                os.makedirs(self.folder, exist_ok=True)
                fsutil.write_atomic(p, json.dumps(self._gone, indent=1))
            elif os.path.exists(p):
                os.remove(p)
        except OSError as e:
            log.warning('site icon: cannot save %s: %s', FAILED, e)

    def _remember_gone(self, url):
        self._gone_map()[url] = self._clock() + GONE_DAYS * 86400
        self._save_gone()

    def _forget_gone(self, url):
        if url in self._gone_map():
            del self._gone[url]
            self._save_gone()

    def _drop_old(self, src):
        """同じ取り先の、前の URL でためた物を消す（今の名前の物は残す。ほかの物には触らない）"""
        keep = name_of(src)
        for n in os.listdir(self.folder):
            if n.startswith(src + '-') and n.endswith('.png') and n != keep:
                try:
                    os.remove(os.path.join(self.folder, n))
                except OSError:
                    pass

    def _download(self, url):
        """1つの URL の中身（確かめたアイコン）。だめなら _Fail"""
        if not avatar.allowed(url, ALLOWED_HOSTS):
            raise _Fail('gone', 'not allowed')
        req = urllib.request.Request(url, headers={'User-Agent': self.user_agent, 'Accept': 'image/png'})
        try:
            with self._open(req, TIMEOUT) as r:
                status = getattr(r, 'status', 200)
                if status != 200:
                    raise _Fail('retry' if status >= 500 or status == 429 else 'gone', 'status %s' % status)
                try:
                    size = int((r.headers or {}).get('Content-Length') or 0)
                except (TypeError, ValueError):
                    size = 0
                if size > MAX_BYTES:
                    raise _Fail('gone', 'too large (%d)' % size)
                data = r.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            raise _Fail('retry' if e.code >= 500 or e.code == 429 else 'gone', 'http-%d' % e.code)
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:   # 時間切れ・途中切れも
            raise _Fail('retry', '%s: %s' % (type(e).__name__, e))
        if not check(data):
            raise _Fail('gone', 'not a PNG icon (%dB)' % len(data or b''))
        return data
