# BeatSaver の公開 API（https://api.beatsaver.com・ログイン不要）で、手元のランク譜面の一覧に無い曲（ランク外の曲）の名前と難易度を調べる（v2.1.0。
# ゲームのプレイリストから課題曲リストに取り込む時だけ。core/practice_collect.py が使う）。事実は docs/investigation.md の「BeatSaver の API」。
#  - 聞くのは GET /maps/hash/<hash をカンマ区切り> だけで、送るのは曲の hash だけ。一度に BATCH 曲まで（51曲以上を聞くと、黙って50曲分だけ返る）
#  - 1秒に1回まで・同時に1本。失敗は少し待って RETRIES 回までやり直し、だめなら残りは聞かずに終わる。User-Agent はアプリ名と版
#  - 結果は BeatLeader の DB の beatsaver_maps にためて、同じ曲を二度聞かない（無かった曲も GONE_TTL の間は聞かない）。★は使わない（ランクの曲は
#    手元の DB にあり、★はそちらで出す）
#  - ネットに出ない設定（BLN_NO_NET=1。テスト）では聞かない
import http.client, json, logging, math, os, threading, time, urllib.error, urllib.request, zlib

from .. import sources
from ..playlist_files import clean
from .cover import _urlopen   # 転送は https の beatsaver.com とその下だけを追う
from .http import Cancelled, NetError, _reset_wait

log = logging.getLogger('bln.beatsaver')

API_BASE = 'https://api.beatsaver.com'
BATCH = 50                     # 一度に聞く曲の数（API の上限）
INTERVAL = 1.0                 # 秒。要求の始めの間隔
TIMEOUT = 20                   # 秒
RETRIES = 2                    # 失敗（通信・5xx・429）のやり直しの回数
RETRY_WAIT = 3.0               # 秒。やり直すまでの待ち（回ごとに倍。429 は指示された時間。長くても MAX_WAIT）
MAX_WAIT = 30.0
MAX_BYTES = 16 * 1024 * 1024   # 応答の大きさの上限（展開した後。50曲で約 290KB）
GONE_TTL = 7 * 86400           # 秒。BeatSaver に無かった曲を、もう一度聞くまでの間


class BeatSaver:
    def __init__(self, store, user_agent, opener=None, clock=time.monotonic):
        """store: ためる DB（BeatLeader の DB）を返す関数"""
        self.store, self.user_agent = store, user_agent
        self._open = opener or _urlopen
        self._clock = clock
        self._lock = threading.Lock()   # 同時に1本
        self._next_at = 0.0
        self.requests = 0               # 聞いた回数（テストの確かめ用）

    def known(self, hashes, now=None):
        """ためてある曲の情報 {hash: 情報 か None（BeatSaver に無かった）}。まだ聞いていない曲・聞き直してよい曲は入らない。
        情報は {name, mapper, bpm, duration, diffs: [{mode, difficulty, notes, nps, njs}]}"""
        now = int(now or time.time())
        out = {}
        for r in self.store().q('SELECT hash, fetched_at, payload FROM beatsaver_maps WHERE hash IN (SELECT value FROM json_each(?))',
                                (json.dumps(sorted(set(hashes))),)):
            if r['payload'] is not None:
                out[r['hash']] = json.loads(r['payload'])
            elif now - (r['fetched_at'] or 0) < GONE_TTL:
                out[r['hash']] = None
        return out

    def fetch(self, hashes, cancel, progress=lambda done, total: None):
        """まだ知らない曲を聞いてためる。progress(済んだ曲数, 聞く曲数)。cancel（threading.Event）が立てば Cancelled、聞けなければ NetError
        （どちらも、それまでに聞けた分はためてある）"""
        have = self.known(hashes)
        todo = [h for h in dict.fromkeys(hashes) if h not in have and sources.HASH.fullmatch(h)]
        progress(0, len(todo))
        for i in range(0, len(todo), BATCH):
            part = todo[i:i + BATCH]
            got = self._ask(part, cancel)
            with self.store().tx() as st:
                st.conn.executemany('INSERT OR REPLACE INTO beatsaver_maps(hash, fetched_at, payload) VALUES(?,?,?)', [
                    (h, int(time.time()), None if v is None else json.dumps(v, ensure_ascii=False)) for h, v in got.items()])
            progress(i + len(part), len(todo))

    def _ask(self, part, cancel):
        if os.environ.get('BLN_NO_NET') == '1' and self._open is _urlopen:
            raise NetError('offline', 'BLN_NO_NET')
        url = '%s/maps/hash/%s' % (API_BASE, ','.join(part))
        fails = 0
        while True:
            while not self._lock.acquire(timeout=0.2):   # やめた取り込みの要求がまだ終わっていない
                self._wait(cancel, 0)
            try:
                self._wait(cancel, self._next_at - self._clock())
                self._next_at = self._clock() + INTERVAL
                status, headers, body = self._get(url)
            finally:
                self._lock.release()
            log.info('GET %s/maps/hash/ (%d maps) %s %dB', API_BASE, len(part), status or '-', len(body))
            if status == 200:
                try:
                    return normalize(json.loads(body), part)
                except (ValueError, RecursionError):
                    raise NetError('bad-json', 'beatsaver')
            if status == 404 and len(part) == 1:   # 1曲だけ聞いた時の「無い」（2曲以上なら 200 で null）
                return {part[0]: None}
            fails += 1
            if fails > RETRIES or (status is not None and status < 500 and status != 429):
                raise NetError('offline' if status is None else 'http-%d' % status, 'beatsaver')
            wait = RETRY_WAIT * 2 ** (fails - 1)
            self._wait(cancel, min(MAX_WAIT, _reset_wait(headers, wait) if status == 429 else wait))

    @staticmethod
    def _wait(cancel, seconds):
        if cancel.wait(max(0.0, seconds)) if seconds > 0 else cancel.is_set():
            raise Cancelled()

    def _get(self, url):
        """(status, headers, 本体)。つながらない・大きすぎる・途中で切れた時は status が None"""
        self.requests += 1
        req = urllib.request.Request(url, headers={'User-Agent': self.user_agent, 'Accept': 'application/json', 'Accept-Encoding': 'gzip'})
        try:
            with self._open(req, TIMEOUT) as r:
                body, headers = r.read(MAX_BYTES + 1), r.headers or {}
                if (headers.get('Content-Encoding') or '').lower() == 'gzip':
                    z = zlib.decompressobj(31)
                    body = z.decompress(body, MAX_BYTES + 1)
                    if not z.eof and len(body) <= MAX_BYTES:
                        raise ValueError('truncated gzip')
                if len(body) > MAX_BYTES:
                    raise ValueError('too large')
                return getattr(r, 'status', 200), headers, body
        except urllib.error.HTTPError as e:
            return e.code, e.headers or {}, b''
        except (urllib.error.URLError, OSError, ValueError, zlib.error, http.client.HTTPException) as e:
            log.warning('beatsaver: %s: %s', type(e).__name__, e)
            return None, {}, b''


# ---- 応答を使う形にそろえる ----
def normalize(res, asked):
    """応答 → {聞いた hash: 情報 か None（無い）}。応答に無い・形のおかしい曲は入れない（次に聞き直す）。
    2曲以上なら hash が鍵（無い曲は null）、1曲だけなら鍵の無い曲そのものが返る"""
    if not isinstance(res, dict):
        raise NetError('bad-json', 'beatsaver')
    if len(asked) == 1 and isinstance(res.get('versions'), list):
        res = {asked[0]: res}
    by = {k.lower(): v for k, v in res.items()}
    out = {}
    for h in asked:
        if h not in by:
            continue
        info = None if by[h] is None else _map(by[h], h)
        if info is not None or by[h] is None:
            out[h] = info
    return out


def _num(v, lo=0, hi=1e6):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi else None


def _int(v):
    v = _num(v)
    return None if v is None else int(v)


def _map(m, h):
    """1曲 → 情報。難易度は聞いた hash の版の物（前の版の hash で聞いて、合う版が無ければ先頭の版を参考にする）。難易度が1つも読めなければ None"""
    vs = [v for v in m.get('versions') or [] if isinstance(v, dict)] if isinstance(m, dict) and isinstance(m.get('versions'), list) else []
    if not vs:
        return None
    v = next((v for v in vs if isinstance(v.get('hash'), str) and v['hash'].lower() == h), vs[0])
    meta = m.get('metadata') if isinstance(m.get('metadata'), dict) else {}
    up = m.get('uploader') if isinstance(m.get('uploader'), dict) else {}
    diffs = {}
    for d in (v.get('diffs') if isinstance(v.get('diffs'), list) else [])[:100]:
        if not isinstance(d, dict):
            continue
        mode, diff = sources.mode_of(d.get('characteristic')), sources.difficulty_of(d.get('difficulty'))
        if mode and diff:
            diffs.setdefault((mode, diff), {'mode': mode, 'difficulty': diff, 'notes': _int(d.get('notes')), 'nps': _num(d.get('nps')), 'njs': _num(d.get('njs'))})
    if not diffs:
        return None
    return {'name': clean(meta.get('songName')) or clean(m.get('name')), 'mapper': clean(meta.get('levelAuthorName')) or clean(up.get('name')),
            'bpm': _num(meta.get('bpm')), 'duration': _int(meta.get('duration')), 'diffs': list(diffs.values())}
