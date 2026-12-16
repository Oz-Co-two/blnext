# BeatLeader の公開API（https://api.beatleader.com・ログイン不要）への通信。
# アクセス量の約束（docs/spec.md の「アクセス量の約束」・上限は docs/investigation.md）:
#  - 全体は1秒4回まで（上限は10秒に50回）、/players は2秒に1回まで（上限は10秒に10回）、同時接続は2本まで
#  - 応答の X-Rate-Limit-Remaining が少なくなったら X-Rate-Limit-Reset まで待つ
#  - 失敗は待ち時間を伸ばしながら3回までやり直す。429 は指示された時間だけ待ってやり直す
#  - User-Agent にアプリ名と版を入れる
#  - 画面の操作の答えに使う口（quick=True。1曲の自分のスコアを聞く core/fetch/my_replay.py）は、取得（Refresher）とは別の口で、やり直さず・
#    長く待たずに失敗にする。取得の最中に使っても両方を足した回数が上限より下に収まる間隔にする
#    （BeatLeader: 取得の10秒40回 ＋ 8回 ＜ 50回。ScoreSaber は scoresaber.QUICK_INTERVAL）
# これらの数は利用者に変えさせない定数（仕様書）。
import gzip, http.client, json, logging, os, threading, time, urllib.error, urllib.parse, urllib.request, zlib
from datetime import datetime, timezone

API_BASE = 'https://api.beatleader.com'
GLOBAL_INTERVAL = 0.25     # 秒。1秒4回
PLAYERS_INTERVAL = 2.0     # 秒。/players は別に数えられ、上限が厳しい
MAX_CONCURRENCY = 2
RETRIES = 3                # 失敗（通信・5xx）のやり直しの回数
RETRY_429 = 5              # 429 のやり直しの回数
LOW_REMAINING = 3          # 残りがこれ以下なら区切りの時刻まで待つ
TIMEOUT = 30
QUICK_INTERVAL = 1.25      # 秒。quick の口の要求の間隔（BeatLeader）
QUICK_TIMEOUT = 5          # 秒。quick の口の時間切れ
QUICK_WAIT = 3.0           # 秒。quick の口で、順番をこれより長く待つ時は聞かずに失敗（busy）にする

log = logging.getLogger('bln.net')


class NetError(Exception):
    """code: offline / http-<番号> / bad-json / cancelled / no-net / busy（quick の口で、今は聞けない）"""
    def __init__(self, code, detail=''):
        super().__init__(f'{code} {detail}'.strip())
        self.code, self.detail = code, detail


class Cancelled(NetError):
    def __init__(self):
        super().__init__('cancelled')


class _Limiter:
    """要求の開始の間隔を、区分（bucket）ごとに空ける"""
    def __init__(self, clock=time.monotonic):
        self._lock = threading.Lock()
        self._next = {}
        self._clock = clock

    def reserve(self, bucket, interval, limit=None):
        """次に始めてよい時刻までの待ち秒を返し、その次の枠を予約する。待ちが limit 秒より長ければ予約せずに None"""
        with self._lock:
            now = self._clock()
            t = max(now, self._next.get(bucket, 0.0))
            if limit is not None and t - now > limit:
                return None
            self._next[bucket] = t + interval
            return t - now

    def hold(self, bucket, seconds):
        """今から seconds 秒は bucket の要求を始めない"""
        with self._lock:
            self._next[bucket] = max(self._next.get(bucket, 0.0), self._clock() + seconds)


def _reset_wait(headers, default):
    """429 や残りわずかの時に待つ秒。Retry-After（秒）→ X-Rate-Limit-Reset（ISO時刻）→ default"""
    ra = headers.get('Retry-After')
    if ra:
        try:
            return max(0.0, min(120.0, float(ra)))
        except ValueError:
            pass
    rs = headers.get('X-Rate-Limit-Reset')
    if rs:
        try:
            t = datetime.fromisoformat(rs.replace('Z', '+00:00'))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            return max(0.0, min(120.0, (t - datetime.now(timezone.utc)).total_seconds() + 0.5))
        except ValueError:
            pass
    return default


def score_id_of(res):
    """1曲の自分のスコアの応答（BeatLeader・ScoreSaber の my_score）のスコアの ID。正の整数（数字だけの文字も）でなければ None"""
    v = res.get('id') if isinstance(res, dict) else None
    if isinstance(v, str) and v.isascii() and v.isdigit() and len(v) < 19:
        v = int(v)
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 2 ** 63 else None


def _urlopen(req, timeout):
    return urllib.request.urlopen(req, timeout=timeout)


def _no_net(req, timeout):
    raise urllib.error.URLError('BLN_NO_NET')


class BLClient:
    def __init__(self, user_agent, opener=None, base=API_BASE, quick=False):
        """quick: 画面の操作の答えに使う口（上の説明。やり直さない・短い時間切れ・長く待たない）"""
        self.quick = quick
        if opener is None:
            opener = _no_net if os.environ.get('BLN_NO_NET') == '1' else _urlopen
        self.user_agent = user_agent
        self.base = base.rstrip('/')
        self._open = opener
        self._limiter = _Limiter()
        self._sem = threading.BoundedSemaphore(MAX_CONCURRENCY)
        self.cancel_event = threading.Event()
        self.requests = 0   # 数えるだけ（テストと進捗の表示用）

    def _sleep(self, seconds):
        if seconds > 0 and self.cancel_event.wait(seconds):
            raise Cancelled()
        if self.cancel_event.is_set():
            raise Cancelled()

    def _turn(self, bucket, interval):
        """要求を始めてよい時まで待つ。quick の口は長く待たずに busy"""
        wait = self._limiter.reserve(bucket, interval, QUICK_WAIT if self.quick else None)
        if wait is None:
            raise NetError('busy', bucket)
        self._sleep(wait)

    def url(self, path, params=None):
        q = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        return self.base + path + ('?' + q if q else '')

    def get(self, path, **params):
        """GET して JSON を返す。だめなら NetError"""
        url = self.url(path, params)
        if self._open is _no_net:   # ネットに出ない設定（テスト）。やり直しで待たずにすぐ失敗にする
            raise NetError('offline', 'BLN_NO_NET')
        fails = limited = 0
        while True:
            self._turn('all', self._interval())
            if self._players_path(path):
                self._turn('players', PLAYERS_INTERVAL)
            t0 = time.monotonic()
            status, headers, body, err = self._fetch(url)
            self.requests += 1
            ms = int((time.monotonic() - t0) * 1000)
            if status == 200:
                log.info('GET %s 200 %dms %dB', url, ms, len(body))
                self._watch_remaining(path, headers)
                try:
                    return json.loads(body)
                except ValueError as e:
                    log.warning('bad json %s: %s', url, e)
                    raise NetError('bad-json', url)
            log.warning('GET %s %s %dms %s', url, status or '-', ms, err or '')
            if self.quick:   # やり直さない。多すぎると言われた時は、その間は次も聞かない（busy）
                if status == 429:
                    self._limiter.hold('all', self._wait_429(headers))
                raise NetError('offline' if status is None else 'http-%d' % status, err or url)
            if status == 429:
                limited += 1
                if limited > RETRY_429:
                    raise NetError('http-429', url)
                wait = self._wait_429(headers)
                self._limiter.hold('all', wait)
                self._sleep(wait)
                continue
            if status is None or status >= 500:
                fails += 1
                if fails > RETRIES:
                    raise NetError('offline' if status is None else 'http-%d' % status, err or url)
                self._sleep(2 ** (fails - 1))   # 1, 2, 4 秒
                continue
            raise NetError('http-%d' % status, url)   # 4xx はやり直しても同じ

    # ---- 相手ごとに違う所（ScoreSaber は core/fetch/scoresaber.py の SSClient が差し替える） ----
    def _interval(self):
        """要求の始めの間隔（秒）。テストが GLOBAL_INTERVAL を 0 にするので、その時の値を読む"""
        return QUICK_INTERVAL if self.quick else GLOBAL_INTERVAL

    def _players_path(self, path):
        """上限の厳しい /players か（別に間隔を空ける）"""
        return path.startswith('/players')

    def _wait_429(self, headers):
        return _reset_wait(headers, 10.0)

    def _watch_remaining(self, path, headers):
        try:
            remaining = int(headers.get('X-Rate-Limit-Remaining', ''))
        except ValueError:
            return
        if remaining <= LOW_REMAINING:
            wait = _reset_wait(headers, 10.0)
            log.info('rate limit low (%d left) — wait %.1fs', remaining, wait)
            self._limiter.hold('players' if path.startswith('/players') else 'all', wait)

    def _fetch(self, url):
        """(status, headers, body, error)。通信できなければ status は None"""
        req = urllib.request.Request(url, headers={'User-Agent': self.user_agent, 'Accept': 'application/json',
                                                   'Accept-Encoding': 'gzip'})
        with self._sem:
            if self.cancel_event.is_set():
                raise Cancelled()
            try:
                with self._open(req, QUICK_TIMEOUT if self.quick else TIMEOUT) as r:
                    body = r.read()
                    headers = r.headers
                    status = getattr(r, 'status', 200)
            except urllib.error.HTTPError as e:
                try:
                    e.read()
                except Exception:
                    pass
                return e.code, e.headers or {}, b'', str(e)
            except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:   # 本文の途中切れ（IncompleteRead）も
                return None, {}, b'', '%s: %s' % (type(e).__name__, e)
        if (headers.get('Content-Encoding') or '').lower() == 'gzip':
            try:
                body = gzip.decompress(body)
            except (OSError, EOFError, zlib.error) as e:   # 途中で切れた・壊れた gzip も通信の失敗としてやり直す
                return None, {}, b'', 'gzip: %s' % e
        return status, headers, body, None
