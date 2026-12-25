# ゲームのプレイリスト（Beat Saber のフォルダの Playlists の中の .bplist・.json）を読む（v2.1.0。docs/開発メモ/課題曲リスト.md の
# 「ゲームのプレイリストから取り込む」）。課題曲リストに取り込む時だけ読み、ファイルは変えない。
#  - 中身はほかの人が作った物なので信じない: 大きさ・数・深さ・曲数に上限を付け、壊れた物・JSON でない物は飛ばし、形のおかしい所は読める所だけを
#    使う。画像は読み捨てる。文字は制御文字を除いて短くする（画面は文字として出す）
#  - 読むのは Playlists の中だけ。中にあるリンク（シンボリックリンク・ジャンクション）はたどらない（外を指す物を読まない。中を指す物は、
#    指している先をそのまま読むので困らない）。Playlists そのものがリンクなのはよい（BSManager の共通コンテンツ。書き込みと同じ）
#  - ゲームの中でお気に入りにした曲（favorites）も、プレイリストと同じ形で読む。ゲームの記録のファイル PlayerData.dat の、お気に入りの所だけ
#    （成績などは使わない）。場所は決まっていて、設定・画面からは受け取らない
#  - 曲の難易度の指定（difficulties）は、無い・1つだけ・全部、のどれもある（2026-12-16 に本物で見た）。そのまま spec に入れ、使い方は
#    practice_collect.py が決める
import json, logging, os, re, unicodedata

from . import sources
from .output.bplist import SYNC_PREFIX

log = logging.getLogger('bln.playlists')

EXTS = ('.bplist', '.json')
MAX_FILES = 500                   # 読むファイルの数
MAX_ENTRIES = 5000                # 見るファイルとフォルダの数
MAX_DEPTH = 5                     # 下のフォルダの深さ
MAX_BYTES = 20 * 1024 * 1024      # 1つのファイルの大きさ（画像が入るので大きめ）
MAX_TOTAL = 300 * 1024 * 1024     # 一覧を作る時に読む大きさの合計
MAX_SONGS = 1000                  # 1つのプレイリストから読む曲の数
MAX_SPEC = 100                    # 1曲の難易度の指定の数（モードと難易度の組は数十しかない。同じ曲を何度も並べて増やされると、まとめるのに時間がかかる）
TITLE_LEN, NAME_LEN = 100, 200
PLAYER_DATA = ('AppData', 'LocalLow', 'Hyperbolic Magnetism', 'Beat Saber', 'PlayerData.dat')   # 利用者のフォルダの下（どの版のゲームも同じ1つを使う）
_LEVEL_ID = re.compile(r'custom_level_([0-9a-fA-F]{40})(?![0-9a-fA-F])')


class FolderError(Exception):
    """code: no-beat-saber-dir（未設定）/ beat-saber-dir-missing（無くなっている）"""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def folder(beat_saber_dir):
    """設定の Beat Saber のフォルダ → Playlists の場所（無ければそのフォルダはまだ無い）"""
    if not beat_saber_dir:
        raise FolderError('no-beat-saber-dir')
    if not os.path.isdir(beat_saber_dir):
        raise FolderError('beat-saber-dir-missing')
    return os.path.join(beat_saber_dir, 'Playlists')


def clean(v, n=NAME_LEN):
    """外から来た文字 → 画面と DB に入れてよい文字: 制御文字・向きを変える文字を空白にし、空白をまとめ、n 文字までにする。文字でなければ ''"""
    if not isinstance(v, str):
        return ''
    v = v[:n * 4].encode('utf-8', 'replace').decode('utf-8')   # 対になっていないサロゲート（JSON の "\ud800"）は保存できない
    v = ''.join(' ' if unicodedata.category(c) in ('Cc', 'Zl', 'Zp') or '\u202a' <= c <= '\u202e' or '\u2066' <= c <= '\u2069' else c for c in v)
    return ' '.join(v.split())[:n]


def _is_link(e):
    """シンボリックリンク・ジャンクションか（分からなければリンク扱い＝読まない）"""
    try:
        return e.is_symlink() or e.is_junction()
    except OSError:
        return True


def scan(root):
    """root（Playlists）の下のプレイリスト → (一覧, 読めなかった数, 上限で打ち切ったか)。一覧は {path, folder（下のフォルダの名前。直下なら ''）,
    title, songs（曲数）, own（blnext が書いた物）} で、blnext が書いた物を後ろに、題名の順"""
    out, bad, entries, total, more = [], 0, 0, 0, False
    todo = [(root, '', 0)]
    while todo:
        d, rel, depth = todo.pop(0)
        try:
            with os.scandir(d) as it:
                names = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in names:
            entries += 1
            if entries > MAX_ENTRIES or len(out) + bad >= MAX_FILES or total > MAX_TOTAL:
                more = True
                break
            if _is_link(e):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if depth < MAX_DEPTH:
                        todo.append((e.path, rel + '/' + e.name if rel else e.name, depth + 1))
                    continue
                if not e.is_file(follow_symlinks=False) or not e.name.lower().endswith(EXTS):
                    continue
                total += min(e.stat(follow_symlinks=False).st_size, MAX_BYTES)
            except OSError:
                continue
            p = read(e.path)
            if p is None:
                bad += 1
                continue
            out.append({'path': e.path, 'folder': clean(rel, TITLE_LEN), 'title': p['title'], 'songs': len(p['songs']), 'own': p['own']})
        if more:
            break
    out.sort(key=lambda x: (x['own'], x['title'].casefold(), x['folder'].casefold()))
    return out, bad, more


def _load(path):
    """ファイルの中身（バイト列）。無い・読めない・大きすぎる・リンクなら None"""
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, 'rb') as f:
            data = f.read(MAX_BYTES + 1)
    except OSError as e:
        log.info('cannot read a file of the game: %s', type(e).__name__)
        return None
    return data if len(data) <= MAX_BYTES else None


def _json(data):
    """中身（バイト列）→ JSON の一番上の dict。壊れている・dict でなければ None"""
    try:
        d = json.loads(data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig', 'replace'))
    except (ValueError, RecursionError):
        return None
    return d if isinstance(d, dict) else None


def read(path):
    """1つのファイル → parse の形（題名が無ければファイル名）。読めない・大きすぎる・プレイリストでない物は None"""
    data = _load(path)
    p = parse(data) if data is not None else None
    if p is not None and not p['title']:
        p['title'] = clean(os.path.splitext(os.path.basename(path))[0], TITLE_LEN)
    return p


def parse(data):
    """中身（バイト列）→ {title, own, cut（曲が多くて MAX_SONGS で切ったか）, songs: [{hash, name, mapper, spec: [(モード, 難易度)]}]}。
    プレイリストの形でなければ None。hash の分からない曲（ゲームの中の曲など）は飛ばし、同じ曲が2回あれば難易度の指定をまとめる"""
    d = _json(data)
    if d is None or not isinstance(d.get('songs'), list):
        return None
    custom = d.get('customData') if isinstance(d.get('customData'), dict) else {}
    sync = custom.get('syncURL')
    songs, cut = {}, False
    for s in d['songs']:
        h = _song_hash(s)
        if h is None:
            continue
        if h not in songs:
            if len(songs) >= MAX_SONGS:
                cut = True
                break
            songs[h] = {'hash': h, 'name': clean(s.get('songName')) or clean(s.get('name')), 'mapper': clean(s.get('levelAuthorName')), 'spec': []}
        spec = songs[h]['spec']
        if len(spec) < MAX_SPEC:
            spec += [x for x in _spec(s.get('difficulties')) if x not in spec][:MAX_SPEC - len(spec)]
    return {'title': clean(d.get('playlistTitle'), TITLE_LEN), 'own': isinstance(sync, str) and sync.startswith(SYNC_PREFIX), 'cut': cut,
            'songs': list(songs.values())}


def player_data_path():
    """PlayerData.dat の場所。テスト（環境変数 BLN_PLAYER_DATA か BLN_NO_NET=1 がある時）は、BLN_PLAYER_DATA の作り物だけ（無ければ None）で、
    本物は指さない"""
    fake = os.environ.get('BLN_PLAYER_DATA')
    if fake or os.environ.get('BLN_NO_NET') == '1':
        return fake or None
    return os.path.join(os.environ.get('USERPROFILE') or os.path.expanduser('~'), *PLAYER_DATA)


def favorites():
    """ゲームの中でお気に入りにした曲 → parse_favorites の形。ファイルが無い・読めない・入れられる曲が1曲も無ければ None"""
    path = player_data_path()
    data = _load(path) if path else None
    p = parse_favorites(data) if data is not None else None
    return p if p and p['songs'] else None


def parse_favorites(data):
    """PlayerData.dat の中身（バイト列）→ {cut, skipped: hash が無くて入れられない曲の数（ゲームに初めから入っている曲など）, songs: parse と同じ形}。
    お気に入りは localPlayers（遊ぶ人）ごとの曲の名前（custom_level_<hash>。後ろに ` WIP` などが付くことがある）の並びで、全員分を順に合わせる。
    曲の名前・難易度の指定は無い。JSON でなければ None、形の違う所は飛ばす"""
    d = _json(data)
    if d is None:
        return None
    songs, other, cut = {}, set(), False
    for p in d['localPlayers'] if isinstance(d.get('localPlayers'), list) else []:
        ids = p.get('favoritesLevelIds') if isinstance(p, dict) else None
        for v in ids if isinstance(ids, list) else []:
            if not isinstance(v, str) or not v:
                continue
            h = _level_hash(v)
            if h is None:
                other.add(v)
            elif h not in songs:
                if len(songs) >= MAX_SONGS:
                    cut = True
                else:
                    songs[h] = {'hash': h, 'name': '', 'mapper': '', 'spec': []}
    return {'cut': cut, 'skipped': len(other), 'songs': list(songs.values())}


def _level_hash(v):
    """曲の名前 custom_level_<hash> → hash（小文字）。違う形なら None"""
    m = _LEVEL_ID.search(v[:300]) if isinstance(v, str) else None
    return m.group(1).lower() if m else None


def _song_hash(s):
    """曲の hash（小文字）。hash が無い・形が違えば levelid の custom_level_<hash> から。どちらも無ければ None"""
    if not isinstance(s, dict):
        return None
    h = s.get('hash')
    if isinstance(h, str) and sources.HASH.fullmatch(h.strip().lower()):
        return h.strip().lower()
    for k in ('levelid', 'levelId', 'levelID'):
        h = _level_hash(s.get(k))
        if h:
            return h
    return None


def _spec(diffs):
    """難易度の指定 [{characteristic, name}] → [(モード, 難易度)]。モードが無ければ両手（Standard）。知らない形・名前は飛ばす"""
    out = []
    for x in diffs[:50] if isinstance(diffs, list) else []:
        if not isinstance(x, dict):
            continue
        mode = sources.mode_of(x.get('characteristic')) if x.get('characteristic') is not None else 'Standard'
        diff = sources.difficulty_of(x.get('name'))
        if mode and diff and (mode, diff) not in out:
            out.append((mode, diff))
    return out
