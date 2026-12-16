# プレイヤーのアバター画像（ホームのプロフィールのカード。BeatLeader・ScoreSaber のプロフィールの丸い画像）。DB の players.avatar の
# URL から取ってきて、書き込み先の data/avatars/ にためる。画面の CSP（img-src 'self' data: blob:）は外の画像を読めないので、
# serve.py の API（home/avatar）が、ためた画像を data: URL にして返す（合言葉の要る口。合言葉なしで返す公開の口は増やさない）。
# 曲のカバー画像（cover.py）と同じ考え方:
#  - 取り先は https の、許すホスト（ALLOWED_HOSTS とその下）だけ。転送（リダイレクト）もその中だけ追う。ほかのホストの URL は取らない
#    （DB の URL は BeatLeader・ScoreSaber の応答の値。画面からは URL も場所も受け取らない）
#  - 中身は JPEG・PNG・GIF・WebP の印があり、MAX_BYTES 以下の物だけをためる
#  - ためる名前は URL から決める（URL が変われば＝アバターを変えたら取り直す）。一度ためた URL は二度と取りに行かない。
#    古いのは KEEP_FILES より多くなったら古い順に消す（アバターを何度変えても増え続けないように）
#  - 取れなかった URL はしばらく覚えて、すぐには取り直さない（アプリを開いている間だけ。無い・画像でない＝長め、通信の失敗＝短め）。
#    時間切れは短め（ホームの表示は待たせないが、画像が出るのが遅れる）
#  - ネットに出ない設定（BLN_NO_NET=1。テスト）では取りに行かず、ためた物だけを返す
import hashlib, http.client, logging, os, threading, time, urllib.error, urllib.request
from urllib.parse import urlsplit

from .. import fsutil

log = logging.getLogger('bln.avatar')

# 取りに行ってよいホスト（その名前とその下）。BeatLeader（cdn.assets.beatleader.com・旧 .xyz）・ScoreSaber（cdn.scoresaber.com）・
# Steam のアバター（avatars.steamstatic.com など。BeatLeader・ScoreSaber が Steam の画像をそのまま返す人がいる）
ALLOWED_HOSTS = ('beatleader.com', 'beatleader.xyz', 'scoresaber.com', 'steamstatic.com')
MAX_BYTES = 2 * 1024 * 1024   # 1枚の上限（ふつうは数十〜数百KB。動く GIF は大きいことがある）
MAX_URL = 2048                # URL の長さの上限
TIMEOUT = 5                   # 秒
GONE_TTL = 6 * 3600           # 秒。無い（4xx）・画像でない時に、取り直さない間
NET_TTL = 5 * 60              # 秒。通信の失敗・5xx・429 の時に、取り直さない間
KEEP_FILES = 8                # ためておく枚数の上限（BeatLeader と ScoreSaber の自分の分に、変えた後の分の余裕）
EXT = '.img'
SIGS = ((b'\xff\xd8\xff', 'image/jpeg'), (b'\x89PNG\r\n\x1a\n', 'image/png'), (b'GIF87a', 'image/gif'), (b'GIF89a', 'image/gif'))


def allowed(url, hosts=ALLOWED_HOSTS):
    """取りに行ってよい URL か（https・許すホスト hosts とその下・ポートは無しか 443・ユーザー名などを含まない・長すぎない）。
    hosts はサービスのアイコン（site_icon.py）が自分の許すホストを渡す"""
    if not isinstance(url, str) or not url or len(url) > MAX_URL:
        return False
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return False
    host = (u.hostname or '').lower().rstrip('.')
    if u.scheme != 'https' or u.username is not None or u.password is not None or port not in (None, 443):
        return False
    return any(host == h or host.endswith('.' + h) for h in hosts)


def image_type(data):
    """中身 → 'image/jpeg' / 'image/png' / 'image/gif' / 'image/webp'。画像の印が無い・大きすぎる・空なら None"""
    if not data or len(data) > MAX_BYTES:
        return None
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    return next((typ for sig, typ in SIGS if data.startswith(sig)), None)


def name_of(url):
    """URL → ためるファイルの名前（URL の SHA-256。URL が変われば名前も変わる）"""
    return hashlib.sha256(url.encode('utf-8')).hexdigest() + EXT


class _AllowedOnly(urllib.request.HTTPRedirectHandler):
    """転送は許すホスト（https）の中だけ追う（hosts はサービスのアイコン＝site_icon.py の受け継いだ物が差し替える）"""
    hosts = ALLOWED_HOSTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl, self.hosts):
            return None   # 追わない（元の 3xx が HTTPError になり、失敗として扱う）
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_AllowedOnly)


def _urlopen(req, timeout):
    return _OPENER.open(req, timeout=timeout)


class _Fail(Exception):
    """kind: gone（無い・画像でない。長く覚える）/ retry（5xx・429・つながらない。短く覚える）"""
    def __init__(self, kind, detail):
        super().__init__('%s %s' % (kind, detail))
        self.kind = kind


class Avatars:
    """アバター画像の置き場所。get(URL) → (中身, 種類) か None（画面は名前の頭の1文字の丸を出す）"""

    def __init__(self, folder, user_agent, opener=None, clock=time.monotonic):
        self.folder = folder
        self.user_agent = user_agent
        self._open = opener or _urlopen
        self._clock = clock
        self._lock = threading.Lock()   # 取りに行くのは1本ずつ（同じ URL を2つの要求が同時に取りに行かない）
        self._retry_at = {}             # URL → この時刻までは取り直さない（取れなかった）
        self.fetches = 0                # 取りに行った回数（テストの確かめ用）

    def path(self, url):
        return os.path.join(self.folder, name_of(url))

    def cached(self, url):
        """ためた物 (中身, 種類)。無い・読めない・形が違えば None"""
        try:
            with open(self.path(url), 'rb') as f:
                data = f.read(MAX_BYTES + 1)
        except OSError:
            return None
        typ = image_type(data)
        return (data, typ) if typ else None

    def get(self, url):
        """URL のアバター (中身, 種類)。ためた物があればそれ、無ければ取ってためる。許さない URL・取れない・取りに行かない時は None"""
        if not allowed(url):
            return None
        got = self.cached(url)
        if got or os.environ.get('BLN_NO_NET') == '1' or not self._may_fetch(url):
            return got
        with self._lock:
            got = self.cached(url)   # 待っている間に、ほかの要求が取ってためた
            if got or not self._may_fetch(url):
                return got
            try:
                data = self._download(url)
            except _Fail as e:
                log.warning('avatar: %s', e)
                self._retry_at[url] = self._clock() + (GONE_TTL if e.kind == 'gone' else NET_TTL)
                return None
            typ = image_type(data)
            try:
                os.makedirs(self.folder, exist_ok=True)
                fsutil.write_atomic(self.path(url), data)
                self._prune(keep=name_of(url))
            except OSError as e:   # ためられなくても、今回は返す
                log.warning('avatar: cannot save: %s', e)
            log.info('avatar %dB', len(data))
            return data, typ

    def _may_fetch(self, url):
        return self._clock() >= self._retry_at.get(url, 0.0)

    def _prune(self, keep):
        """ためた画像が KEEP_FILES より多ければ、古い順に消す（今ためた物は残す）"""
        files = []
        for n in os.listdir(self.folder):
            if n.endswith(EXT) and n != keep:
                p = os.path.join(self.folder, n)
                try:
                    files.append((os.path.getmtime(p), p))
                except OSError:
                    pass
        files.sort()
        for _, p in files[:max(0, len(files) + 1 - KEEP_FILES)]:
            try:
                os.remove(p)
            except OSError:
                pass

    def _download(self, url):
        """1つの URL の中身（確かめた画像）。だめなら _Fail。ログには URL を残さない（プレイヤーの ID が入る）"""
        self.fetches += 1
        req = urllib.request.Request(url, headers={'User-Agent': self.user_agent,
                                                   'Accept': 'image/jpeg,image/png,image/gif,image/webp'})
        try:
            with self._open(req, TIMEOUT) as r:
                status = getattr(r, 'status', 200)
                if status != 200:
                    raise _Fail('retry' if status >= 500 else 'gone', 'status %s' % status)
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
        if not image_type(data):
            raise _Fail('gone', 'not an image (%dB)' % len(data or b''))
        return data
