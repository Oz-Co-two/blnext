# 手元（Beat Saber のフォルダの CustomLevels）にある曲の対応表と、その音のファイル（v2.1.0。曲の画像の ▶ で鳴らす。
# docs/開発メモ/組み立てとおすすめの画面.md の「手元にある曲の音」）。読むだけで、曲のフォルダには何も書かない。ネットにも出ない。
#  - どの曲（hash）がどのフォルダにあるか: Mod の SongCore がゲームを起動した時に作る表（UserData/SongCore/SongHashData.dat）を読み、
#    載っていない・表より後に変わったフォルダだけ自分で計算する（folder_hash）。計算した物はファイルに覚える（全部を計算すると何 GB も読むので）
#  - 調べるのは裏のスレッド1つ（check）。前に調べた時からフォルダの名前と日時・表の日時が変わっていなければ、並びを見るだけで終わる
#  - 曲のフォルダの中身はほかの人が作った物なので信じない: 読むのは曲のフォルダの直下にある普通のファイルだけ（Info.dat に書かれた名前は
#    「フォルダの中のファイルの名前と同じか」を見るだけで、道として使わない＝.. や区切り・ドライブの付いた名前は何にも当たらない）。リンクは
#    たどらない。音は拡張子・頭の印・大きさを確かめる。CustomLevels そのものがリンクなのはよい（BSManager の共通コンテンツ）
#  - 画面から受け取るのは hash だけ。場所・ファイル名は画面に返さない
import hashlib, json, logging, os, re, secrets, threading, time

from . import fsutil
from .playlist_files import clean

log = logging.getLogger('bln.songs')

LEVELS = ('Beat Saber_Data', 'CustomLevels')
TABLE = ('UserData', 'SongCore', 'SongHashData.dat')
MAX_FOLDERS = 20000                  # 見る曲のフォルダの数
MAX_FILES = 1000                     # 1つの曲のフォルダの中で見るファイルの数
MAX_TABLE = 64 * 1024 * 1024         # SongCore の表・覚えた物のファイルの大きさ
MAX_INFO = 4 * 1024 * 1024           # Info.dat の大きさ（ふつうは数 KB）
MAX_LEVEL = 256 * 1024 * 1024        # 難易度のファイル1つの大きさ（hash の計算で読む）
MAX_LEVELS = 500                     # Info.dat に書かれた難易度のファイルの数（ふつうは多くても数十。同じ名前を何万回も書いた曲で計算が終わらなくなるのを防ぐ）
MAX_HASHED = 2 * 1024 * 1024 * 1024  # 1つの曲の hash の計算で読む大きさの合計
MAX_AUDIO = 256 * 1024 * 1024        # 音のファイルの大きさ（ふつうは数 MB。長い .wav でも足りる）
AUDIO_EXTS = ('.egg', '.ogg', '.wav')
FRESH = 5                            # 秒。できたばかりのフォルダは、まだ書いている途中かもしれないので次の時に調べる
PUBLISH_EVERY = 3                    # 秒。計算に時間がかかる時（SongCore の表が無い人の初めて）に、途中の分を出す間隔
CHUNK = 256 * 1024                   # 音を送る時に1回に読む大きさ
MAX_TICKETS = 4                      # 音の URL の番号を覚えておく数（新しい物から。1曲ずつ鳴らすので、前の曲の分はすぐ要らなくなる）
_HASH = re.compile(r'[0-9a-f]{40}')


class SongError(Exception):
    """code: no-local-song（手元に無い・フォルダが消えていた）/ bad-song-audio（音のファイルが無い・鳴らせない形）"""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def is_hash(h):
    return isinstance(h, str) and _HASH.fullmatch(h) is not None


# ---- 曲のフォルダを読む ----
def _is_link(e):
    """シンボリックリンク・ジャンクションか（分からなければリンク扱い＝読まない）"""
    try:
        return e.is_symlink() or e.is_junction()
    except OSError:
        return True


def _files(folder):
    """フォルダの直下の普通のファイル {小文字の名前: 場所}。読めなければ空"""
    out = {}
    try:
        with os.scandir(folder) as it:
            for i, e in enumerate(it):
                if i >= MAX_FILES:
                    break
                if not _is_link(e) and e.is_file(follow_symlinks=False):
                    out[e.name.lower()] = e.path
    except OSError:
        pass
    return out


def _pick(files, name):
    """Info.dat に書かれた名前 → フォルダの中のその名前のファイルの場所（無ければ None）"""
    return files.get(name.lower()) if isinstance(name, str) else None


def _read(path, limit):
    """ファイルの中身。読めない・limit より大きければ None。大きさを見てから読む（read(limit) だと、そのつど limit の大きさの場所を用意するので遅い）"""
    try:
        with open(path, 'rb') as f:
            size = os.fstat(f.fileno()).st_size
            return f.read(size) if size <= limit else None
    except OSError:
        return None


def _info(files):
    """Info.dat（info.dat も）→ (中身のバイト列, JSON の辞書)。無い・壊れていれば (None, None)"""
    path = files.get('info.dat')
    raw = _read(path, MAX_INFO) if path else None
    try:
        d = json.loads(raw.decode('utf-8-sig')) if raw else None
    except (ValueError, RecursionError):
        d = None
    return (raw, d) if isinstance(d, dict) else (None, None)


def _dict(v):
    return v if isinstance(v, dict) else {}


def _dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _is_v4(info):
    """Info.dat の形が 4.x か（2.x は項目の名前の頭に _ が付く）"""
    return 'audio' in info or 'difficultyBeatmaps' in info


def _level_files(info):
    """hash の計算に使うファイルの名前（Info.dat の順のまま。4.x は音の情報のファイルが先・難易度ごとに譜面と照明で、同じ照明のファイルは何度も数える）"""
    if _is_v4(info):
        return [_dict(info.get('audio')).get('audioDataFilename')] + [
            b.get(k) for b in _dicts(info.get('difficultyBeatmaps')) for k in ('beatmapDataFilename', 'lightshowDataFilename')]
    return [b.get('_beatmapFilename') for s in _dicts(info.get('_difficultyBeatmapSets')) for b in _dicts(s.get('_difficultyBeatmaps'))]


def folder_hash(folder):
    """曲のフォルダ → hash（BeatSaver・SongCore と同じ: Info.dat の中身の後ろに難易度のファイルをつないだ SHA-1。無いファイルは飛ばす）。
    Info.dat が無い・読めない・難易度のファイルが多すぎる・大きすぎる時は None"""
    files = _files(folder)
    raw, info = _info(files)
    names = _level_files(info) if info is not None else []
    if info is None or len(names) > MAX_LEVELS:
        return None
    sha, total = hashlib.sha1(raw), 0
    for name in names:
        path = _pick(files, name)
        if not path:
            continue
        data = _read(path, MAX_LEVEL)
        total += len(data or b'')
        if data is None or total > MAX_HASHED:
            return None
        sha.update(data)
    return sha.hexdigest()


def audio_type(head):
    """音のファイルの頭 → 'audio/ogg' / 'audio/wav'（違えば None）"""
    return 'audio/ogg' if head[:4] == b'OggS' else 'audio/wav' if head[:4] == b'RIFF' and head[8:12] == b'WAVE' else None


class Audio:
    """鳴らす音のファイル1つ: 種類・大きさ・ゲームの試聴の始まり（秒）・曲名"""
    def __init__(self, path, type_, stat, start, name):
        self.path, self.type, self.size, self.start, self.name = path, type_, stat.st_size, start, name
        self._at = stat.st_mtime_ns

    def alive(self):
        """まだ同じファイルがあるか（消した・入れ替えた後に、途中から違う中身を送らない）"""
        try:
            st = os.stat(self.path)
        except OSError:
            return False
        return st.st_size == self.size and st.st_mtime_ns == self._at

    def chunks(self, start, end):
        """start から end まで（end も含む）を少しずつ読む。読む時だけ開く: 止めている間は送るのも止まって待つので、開いたままだと、その間は
        曲のフォルダを消せない。途中で読めなくなったら OSError"""
        while start <= end:
            with open(self.path, 'rb') as f:
                f.seek(start)
                data = f.read(min(CHUNK, end + 1 - start))
            if not data:
                raise OSError('the file got shorter')
            yield data
            start += len(data)


def read_audio(folder):
    """曲のフォルダ → Audio。だめなら SongError"""
    files = _files(folder)
    info = _info(files)[1]
    if info is None:
        raise SongError('no-local-song')
    if _is_v4(info):
        au, song = _dict(info.get('audio')), _dict(info.get('song'))
        name, start, title = au.get('songFilename'), au.get('previewStartTime'), song.get('title')
    else:
        name, start, title = info.get('_songFilename'), info.get('_previewStartTime'), info.get('_songName')
    path = _pick(files, name)
    try:
        if not path or os.path.splitext(path)[1].lower() not in AUDIO_EXTS:
            raise SongError('bad-song-audio')
        with open(path, 'rb') as f:
            typ = audio_type(f.read(12))
        st = os.stat(path)
    except OSError:
        raise SongError('bad-song-audio')
    if not typ or st.st_size > MAX_AUDIO:
        raise SongError('bad-song-audio')
    ok = isinstance(start, (int, float)) and not isinstance(start, bool) and 0 < start < 86400   # おかしな値なら頭から
    return Audio(path, typ, st, float(start) if ok else 0.0, clean(title))


def parse_range(header, size):
    """Range のヘッダー → (最初, 最後)（最後も含む）・全部を返す時は None（無い・形が違う・2つ以上の範囲）・範囲がファイルの外なら False"""
    m = re.fullmatch(r'\s*bytes\s*=\s*(\d{0,18})\s*-\s*(\d{0,18})\s*', header or '', re.ASCII)
    if not m or m.group(1) == m.group(2) == '':
        return None
    if m.group(1) == '':   # 後ろから n バイト
        n = int(m.group(2))
        return (max(0, size - n), size - 1) if n and size else False
    start, end = int(m.group(1)), int(m.group(2)) if m.group(2) else size - 1
    if m.group(2) and end < start:
        return None
    return (start, min(end, size - 1)) if start < size else False


class Tickets:
    """音の URL の番号（/song/<番号>）。<audio> は合言葉のヘッダーを付けられないので、合言葉の要る API が推測できない番号を渡し、その番号の URL だけが
    音を返す。番号は鳴らすたびに新しく作り、新しい MAX_TICKETS 個だけが使える（時間では切らない: 長く止めた後にも続きを読みに来る）"""
    def __init__(self):
        self._items = {}
        self._lock = threading.Lock()

    def put(self, audio):
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._items[token] = audio
            for k in list(self._items)[:-MAX_TICKETS]:
                del self._items[k]
        return token

    def get(self, token):
        with self._lock:
            return self._items.get(token)


# ---- どの曲がどのフォルダにあるか ----
def scan_folders(levels):
    """CustomLevels の中の曲のフォルダ {名前: 日時（ナノ秒）}。リンクは除く。無ければ空"""
    out = {}
    try:
        with os.scandir(levels) as it:
            for e in it:
                if len(out) >= MAX_FOLDERS:
                    break
                try:
                    if not _is_link(e) and e.is_dir(follow_symlinks=False):
                        out[e.name] = e.stat(follow_symlinks=False).st_mtime_ns
                except OSError:
                    continue
    except OSError:
        pass
    return out


def read_table(path):
    """SongCore の表 → {小文字のフォルダの名前: hash}。鍵は「.\\Beat Saber_Data\\CustomLevels\\<フォルダ>」で、ほかの場所（作りかけの曲など）の物は
    使わない。無い・壊れていれば空（全部を自分で計算する）"""
    raw = _read(path, MAX_TABLE)
    try:
        d = json.loads(raw.decode('utf-8-sig', 'replace')) if raw else None
    except (ValueError, RecursionError):
        d = None
    out = {}
    for k, v in _dict(d).items():
        parts = re.split(r'[\\/]+', k)
        h = _dict(v).get('songHash')
        if len(parts) >= 3 and [p.lower() for p in parts[-3:-1]] == [p.lower() for p in LEVELS] and isinstance(h, str) and is_hash(h.lower()):
            out[parts[-1].lower()] = h.lower()
    return out


class LocalSongs:
    """手元にある曲の対応表。settings() は設定（beat_saber_dir を読む）、cache は自分で計算した hash を覚えるファイル"""

    def __init__(self, settings, cache, now=time.time):
        self._settings, self._cache, self._now = settings, cache, now
        self._cond = threading.Condition()
        self._root = None      # 対応表がどの Beat Saber のフォルダの物か
        self._names = {}       # hash → 曲のフォルダの名前
        self._gen = 0          # 対応表が変わるたびに増える（画面は持っている番号を送り、変わった時だけ一覧を受け取る）
        self._sig = None       # 最後まで調べた時の、フォルダの並びと日時・表の日時
        self._running = self._stopped = False
        self.computed = 0      # 自分で計算したフォルダの数（テストの確かめ用）

    def check(self):
        """変わっていないかを裏で調べ始める（調べている間なら何もしない）。すぐ返る"""
        root = self._settings().get('beat_saber_dir')
        with self._cond:
            if root != self._root:
                self._root, self._sig = root, None
                self._set({})
            if not root or self._running or self._stopped:
                return
            self._running = True
        threading.Thread(target=self._run, name='local-songs', daemon=True).start()

    def state(self, gen=None, wait=0):
        """調べ始めて、画面に返す物: gen（対応表の番号）・running（まだ調べている）・hashes（画面が持っている番号 gen と違う時だけ、手元にある曲の hash）。
        調べ終わるのを wait 秒まで待つ（ふだんは一瞬で終わるので、1回の答えで済む）"""
        self.check()
        with self._cond:
            self._cond.wait_for(lambda: not self._running, wait)
            out = {'gen': self._gen, 'running': self._running}
            if gen != self._gen:
                out['hashes'] = list(self._names)
            return out

    def audio(self, h):
        """hash の曲の Audio。手元に無い・鳴らせなければ SongError"""
        with self._cond:
            root, name = self._root, self._names.get(h)
        if not name or root != self._settings().get('beat_saber_dir'):
            raise SongError('no-local-song')
        return read_audio(os.path.join(root, *LEVELS, name))

    def stop(self):
        """アプリを閉じる時。計算の途中なら1曲分で止める（計算した分は覚えてある）"""
        with self._cond:
            self._stopped = True

    def _set(self, names):
        """対応表を置き換える（_cond を持って呼ぶ）"""
        if names != self._names:
            self._names = names
            self._gen += 1

    def _run(self):
        while True:
            with self._cond:
                root = self._root
            try:
                if root:
                    self._scan(root)
            except Exception:   # 調べられなくても ▶ が出ないだけ
                log.exception('local songs')
            with self._cond:
                if self._stopped or root == self._root or not self._root:   # 調べている間に Beat Saber のフォルダを替えたら、もう一度
                    self._running = False
                    self._cond.notify_all()
                    return

    def _scan(self, root):
        levels, table_path = os.path.join(root, *LEVELS), os.path.join(root, *TABLE)
        folders = scan_folders(levels)
        try:
            st = os.stat(table_path)
            table_at, sig = st.st_mtime_ns, (root, st.st_mtime_ns, st.st_size, folders)
        except OSError:
            table_at, sig = 0, (root, 0, 0, folders)
        if sig == self._sig:
            return
        t0 = time.monotonic()
        table, made = read_table(table_path) if table_at else {}, self._load(root)
        hashes, todo = {}, []   # フォルダの名前 → hash
        for name, at in folders.items():
            m = made.get(name)
            if m and m[0] == at:
                hashes[name] = m[1]
                continue
            # 表にある物はまず表のとおりに出す。表より後にフォルダが変わっていれば（中身を入れ替えたかもしれない）、後で計算して直す
            hashes[name] = table.get(name.lower())
            if not hashes[name] or at > table_at:
                todo.append(name)
        made = {k: v for k, v in made.items() if folders.get(k) == v[0]}
        if not self._publish(root, hashes):
            return
        last, n, later = time.monotonic(), 0, False
        for name in todo:
            at = folders[name]
            if 0 <= self._now() - at / 1e9 < FRESH:
                later = True
                continue
            h = folder_hash(os.path.join(levels, name))
            hashes[name], made[name] = h, [at, h]
            n += 1
            self.computed += 1
            if time.monotonic() - last > PUBLISH_EVERY:
                self._save(root, made)
                last = time.monotonic()
                if not self._publish(root, hashes):
                    return
            elif self._stopped:
                break
        if n:
            self._save(root, made)
        if self._publish(root, hashes):
            self._sig = None if later else sig
        log.info('local songs: %d folders, %d in the table, %d computed (%.1fs)', len(folders), len(table), n, time.monotonic() - t0)

    def _publish(self, root, hashes):
        """ここまでの分を画面に出す。続けてよければ True（閉じる時・調べている間に Beat Saber のフォルダを替えた時は False）"""
        names = {h: name for name, h in hashes.items() if h}
        with self._cond:
            if self._stopped or root != self._root:
                return False
            self._set(names)
            return True

    def _load(self, root):
        """前に自分で計算した物 {フォルダの名前: [日時, hash（計算できなかった物は None）]}。ほかの Beat Saber のフォルダの物・壊れた物は使わない"""
        raw = _read(self._cache, MAX_TABLE)
        try:
            d = _dict(json.loads(raw)) if raw else {}
        except (ValueError, RecursionError):
            d = {}
        if d.get('root') != root:
            return {}
        return {k: v for k, v in _dict(d.get('songs')).items()
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], int) and (v[1] is None or is_hash(v[1]))}

    def _save(self, root, made):
        try:
            os.makedirs(os.path.dirname(self._cache), exist_ok=True)
            fsutil.write_atomic(self._cache, json.dumps({'root': root, 'songs': made}, ensure_ascii=False).encode('utf-8'))
        except (OSError, ValueError) as e:   # 覚えられなくても、次に計算し直すだけ（ValueError は、文字にできないフォルダの名前）
            log.warning('local songs: cannot save: %s', type(e).__name__)
