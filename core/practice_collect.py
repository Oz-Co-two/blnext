# 課題曲リストの曲を集める（v2.1.0 の第2段階。docs/開発メモ/課題曲リスト.md の「ゲームのプレイリストから取り込む」「探す」）:
#  - ゲームのプレイリストから取り込む: 一覧（playlists）→ 1つ選ぶ（open。手元に無い曲は BeatSaver で調べる。別のスレッド・途中でやめられる）→
#    条件で絞った結果を見る（preview。何度でも）→ 入れる（put）。画面から受け取るのは、一覧の番号・取り込みの番号・条件・外した曲の番号だけで、
#    ファイルの場所・名前・hash は受け取らない。ゲームの中でお気に入りにした曲も、一覧の一番上の1つとして同じ流れで取り込む
#  - マッパー・曲名・アーティスト名で探す（find）: 手元のランク譜面だけ。通信しない
#  - 難易度を決めないリスト（practice.py の DIFFS の song）では、どちらも曲だけを入れる: 条件は★の範囲だけ（初めは空）で、難易度1つ分の代わりに
#    モードと難易度が空の物（WHOLE）を1つ返す
# 画面には依存しない。★は手元の DB から（BeatLeader を先に、BeatLeader でランクでなければ ScoreSaber。課題曲リストの見せ方と同じ）
import itertools, json, logging, math, threading, unicodedata

from . import playlist_files, sources
from .fetch.http import Cancelled, NetError
from .practice import MAX_SONGS, PracticeError

log = logging.getLogger('bln.collect')

# ランク外の曲の難易度の決め方: 一番上の難易度（初期値。「指定された難易度だけ」がオンなら指定の中で）・指定された難易度を全部（指定の無い曲は一番上）・その難易度（無ければその下で一番上）・入れない
UNRANKED = ('top', 'spec', *sources.DIFFICULTIES[::-1], 'none')
FAV = object()      # 一覧の番号の指す物のうち、お気に入り（ファイルの場所の代わり）
WHOLE = ('', '')    # 難易度を決めない曲の（モード, 難易度）
FIND_MAX = 200      # 探した結果に出す曲の数
QUERY_LEN = 100
# 入らない訳: stars（★の範囲に入る難易度が無い）・mode（選んだモードの難易度が無い）・unranked（ランク外の曲は入れない）・nodiff（選んだ難易度も
# その下の難易度も無い）・missing（BeatSaver に無く、難易度の指定も無い）・unasked（まだ調べていない・調べられなかった。難易度の指定も無い）
WHY_OUT = ('stars', 'mode', 'unranked', 'nodiff', 'missing', 'unasked')


def check_cond(c, defaults):
    """画面から来た条件 → 全部そろった条件 {starMin, starMax, specOnly, modes, unranked}（難易度を決めないリストでは starMin・starMax だけ）。
    無い項目は defaults。形が違う・defaults に無い項目があれば bad-request"""
    if c is None:
        c = {}
    if not isinstance(c, dict) or set(c) - set(defaults):
        raise PracticeError('bad-request')
    out = {**defaults, **c}
    for k in ('starMin', 'starMax'):
        v = out[k]
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 100):
            raise PracticeError('bad-value')
    if 'modes' not in defaults:
        return out
    if not isinstance(out['specOnly'], bool) or out['unranked'] not in UNRANKED:
        raise PracticeError('bad-request')
    if not isinstance(out['modes'], list) or not all(isinstance(m, str) for m in out['modes']):
        raise PracticeError('bad-request')
    return out


def in_range(stars, c):
    """★が範囲に入るか（画面に出るのと同じ小数2桁で比べる。空なら無し）"""
    s = round(stars, 2)
    return (c['starMin'] is None or s >= c['starMin']) and (c['starMax'] is None or s <= c['starMax'])


def choose(song, c):
    """1曲から入れる難易度を決める → (難易度の鍵の並び, 入らない訳 か None)。song は {spec: 指定, diffs: {鍵: {stars, …}}（分かっている難易度。指定も
    入る）, missing: BeatSaver に無かったか}。ランクの難易度が1つでもあれば★の範囲で選び（範囲に入る物を全部）、無ければランク外の決め方で選ぶ"""
    if not song['diffs']:
        return [], 'missing' if song['missing'] else 'unasked'
    use = [d for d in sorted(song['diffs'], key=sources.diff_order) if d[0] in c['modes'] and (not c['specOnly'] or not song['spec'] or d in song['spec'])]
    if not use:
        return [], 'mode'
    ranked = [d for d in use if song['diffs'][d]['stars'] is not None]
    if ranked:
        got = [d for d in ranked if in_range(song['diffs'][d]['stars'], c)]
        return got, None if got else 'stars'
    how = c['unranked']
    if how == 'none':
        return [], 'unranked'
    if how == 'spec' and song['spec']:
        got = [d for d in use if d in song['spec']]
        return got, None if got else 'nodiff'
    top = len(sources.DIFFICULTIES) - 1 if how in ('spec', 'top') else sources.DIFFICULTIES.index(how)
    got = {}   # モードごとに、一番上の難易度（use は難しい順）
    for d in use:
        if sources.DIFFICULTIES.index(d[1]) <= top:
            got.setdefault(d[0], d)
    return list(got.values()), None if got else 'nodiff'


def choose_whole(song, c):
    """難易度を決めないリストで、1曲を入れるか → ([WHOLE] か [], 入らない訳 か None)。名前が分かれば入る（ランク外の曲・BeatSaver に無い曲も）。
    ★の範囲は、入れた時だけ「その範囲の難易度が1つでもある曲」に絞る（ランクの難易度の無い曲は入らない）"""
    if not song['name']:
        return [], 'missing' if song['missing'] else 'unasked'
    stars = [x['stars'] for x in song['diffs'].values() if x['stars'] is not None]
    if (c['starMin'] is not None or c['starMax'] is not None) and not any(in_range(v, c) for v in stars):
        return [], 'stars' if stars else 'unranked'
    return [WHOLE], None


def _whole(diffs, info=None):
    """難易度ごとの {stars, source, …} → 難易度を決めない曲の1つ分 {stars: 一番上, starsMin: 一番下, source, info}（★の無い曲は None）"""
    xs = [x for x in diffs.values() if x['stars'] is not None]
    return {'stars': max((x['stars'] for x in xs), default=None), 'starsMin': min((x['stars'] for x in xs), default=None), 'info': info,
            'source': None if not xs else sources.BL if any(x['source'] == sources.BL for x in xs) else sources.SS}


def _norm(s):
    return unicodedata.normalize('NFKC', s or '').casefold()


class Collector:
    def __init__(self, practice, maps):
        """practice: 課題曲リスト（Practice）。maps: BeatSaver（core/fetch/beatsaver.py）"""
        self.practice, self.maps = practice, maps
        self._lock = threading.Lock()
        self._nums = itertools.count(1)   # 一覧・取り込みの番号（使い回さない＝古い画面の番号が別の物を指さない）
        self._files = {}                  # 一覧の番号 → ファイルの場所（最後に出した一覧の分だけ。お気に入りは FAV）
        self._job = None                  # 今の取り込み（1つだけ。新しく選ぶと前の物は捨てる）

    # ---- ゲームのプレイリスト ----
    def playlists(self):
        """Playlists の中のプレイリストの一覧 {playlists: [{no, title, folder, songs, own, fav}], unread: 読めなかった数, more: 多すぎて打ち切ったか}。
        ゲームの中でお気に入りにした曲（入れられる曲が1曲以上ある時だけ）は一番上に、fav を付けて出す（題名は画面が付ける）"""
        try:
            root = playlist_files.folder(self.practice.settings().get('beat_saber_dir'))
        except playlist_files.FolderError as e:
            raise PracticeError(e.code)
        found, unread, more = playlist_files.scan(root)
        fav = playlist_files.favorites()
        if fav:
            found.insert(0, {'path': FAV, 'folder': '', 'title': '', 'songs': len(fav['songs']), 'own': False})
        with self._lock:
            files = {next(self._nums): x for x in found}
            self._files = {no: x['path'] for no, x in files.items()}
        return {'playlists': [{'no': no, **{k: x[k] for k in ('title', 'folder', 'songs', 'own')}, 'fav': x['path'] is FAV} for no, x in files.items()],
                'unread': unread, 'more': more}

    def open(self, list_id, no):
        """一覧の no 番のプレイリスト（お気に入りも）を、課題曲リスト list_id への取り込みとして開く。手元のランク譜面に無い曲があれば BeatSaver に聞き始める。
        返り値は progress と同じ"""
        row = self.practice.get(list_id)
        path = self._files.get(no) if isinstance(no, int) and not isinstance(no, bool) else None
        if path is None:
            raise PracticeError('no-playlist')
        fav = path is FAV
        p = playlist_files.favorites() if fav else playlist_files.read(path)
        if p is None:
            raise PracticeError('bad-playlist')
        job = {'no': next(self._nums), 'list': row['id'], 'title': '' if fav else p['title'], 'fav': fav, 'skipped': p['skipped'] if fav else 0,
               'cut': p['cut'], 'songs': p['songs'], 'done': 0, 'total': 0, 'running': False, 'error': None, 'cancel': threading.Event()}
        self.stop()
        with self._lock:
            self._job = job
        self._look_up(job)
        return self._progress(job)

    def _find_job(self, no):
        with self._lock:
            if self._job is None or isinstance(no, bool) or self._job['no'] != no:
                raise PracticeError('no-import')
            return self._job

    def stop(self):
        """調べている途中ならやめる（別の取り込みを始めた・小さな画面を閉じた・アプリを閉じる）"""
        with self._lock:
            if self._job is not None:
                self._job['cancel'].set()

    def cancel(self, no):
        self._find_job(no)['cancel'].set()
        return self.progress(no)

    def retry(self, no):
        """調べられなかった曲を、もう一度調べる"""
        job = self._find_job(no)
        if not job['running']:
            job.update(error=None, cancel=threading.Event())
            self._look_up(job)
        return self._progress(job)

    def progress(self, no):
        return self._progress(self._find_job(no))

    def _progress(self, job):
        """left は、まだ情報の分からない曲の数（やめた・聞けなかった分）。fav はお気に入りか、skipped はその中の入れられない曲（hash の無い曲）の数"""
        return {'import': job['no'], **{k: job[k] for k in ('title', 'fav', 'skipped', 'cut', 'running', 'done', 'total', 'error')},
                'songs': len(job['songs']), 'left': 0 if job['running'] else len(self._unknown(job))}

    def _is_whole(self, list_id):
        """難易度を決めない（曲だけの）リストか"""
        return self.practice.get(list_id)['diffs'] == 'song'

    def _unknown(self, job):
        """BeatSaver に聞く曲の hash: 手元のランク譜面に無い曲と、指定された難易度がどれもランクでない曲（難易度を決めないリストでは聞かない）のうち、
        まだ調べていない物"""
        ranked, whole = self._ranked([s['hash'] for s in job['songs']]), self._is_whole(job['list'])
        need = [s['hash'] for s in job['songs'] if not any(whole or not s['spec'] or d in s['spec'] for d in ranked.get(s['hash'], {}))]
        have = self.maps.known(need)
        return [h for h in need if h not in have]

    def _look_up(self, job):
        ask = self._unknown(job)
        if not ask:
            return
        job.update(running=True, done=0, total=len(ask))

        def work():
            try:
                self.maps.fetch(ask, job['cancel'], lambda done, total: job.update(done=done, total=total))
            except Cancelled:
                job['error'] = 'cancelled'
            except NetError as e:
                job['error'] = e.code
            except Exception:
                log.exception('beatsaver lookup failed')
                job['error'] = 'internal'
            finally:
                job['running'] = False
        threading.Thread(target=work, name='beatsaver', daemon=True).start()   # アプリを閉じる時に待たない

    # ---- 手元のランク譜面 ----
    def _rows(self, where='', args=()):
        """両方の DB のランク譜面 → [(取り先, 行)]（BeatLeader が先）"""
        out = []
        for src in sources.SOURCES:
            st = self.practice.stores[src]()
            if st is not None:
                out += [(src, r) for r in st.q('SELECT leaderboard_id, hash, song_name, sub_name, song_author, mapper, difficulty, mode, stars, duration, notes, '
                                               'nps, njs, bpm FROM leaderboards WHERE status=3 AND stars IS NOT NULL' + where, args)]
        return out

    @staticmethod
    def _by_song(rows):
        """→ {hash: {(モード, 難易度): {stars, source, id, row}}}。同じ譜面が両方でランクなら BeatLeader の物"""
        out = {}
        for src, r in rows:
            h, mode, diff = sources.song_key(r['hash'], r['mode'], r['difficulty'])
            if sources.HASH.fullmatch(h) and mode and diff:
                out.setdefault(h, {}).setdefault((mode, diff), {'stars': r['stars'], 'source': src, 'id': r['leaderboard_id'], 'row': r})
        return out

    def _ranked(self, hashes):
        return self._by_song(self._rows(' AND hash IN (SELECT value FROM json_each(?))', (json.dumps(sorted(set(hashes))),)))

    def top_stars(self):
        """自分がクリアしてきた★の一番上（0.1 に切り上げ。NF・SS の付いた自己ベストは数えない）。BeatLeader に無ければ ScoreSaber。分からなければ None"""
        v = self.practice.settings().values()
        for src in sources.SOURCES:
            st, pid = self.practice.stores[src](), sources.player_of(v, src)
            r = st.q1("SELECT MAX(l.stars) AS top FROM scores s JOIN leaderboards l ON l.leaderboard_id=s.leaderboard_id WHERE s.player_id=? AND l.status=3 "
                      "AND instr(COALESCE(s.modifiers, ''), 'NF')=0 AND instr(COALESCE(s.modifiers, ''), 'SS')=0", (pid,)) if st is not None and pid else None
            if r and r['top']:
                return math.ceil(round(r['top'] * 10, 6)) / 10
        return None

    # ---- 条件で絞った結果と、入れる ----
    def _songs(self, job):
        """取り込む曲に、分かっている難易度（手元のランク譜面 → BeatSaver → プレイリストの指定）を付けた物"""
        hashes = [s['hash'] for s in job['songs']]
        ranked, saver = self._ranked(hashes), self.maps.known(hashes)
        out = []
        for s in job['songs']:
            got, info = ranked.get(s['hash'], {}), saver.get(s['hash'])
            row = next(iter(got.values()))['row'] if got else {}
            base = {'song_name': row.get('song_name') or (info or {}).get('name') or s['name'], 'mapper': row.get('mapper') or (info or {}).get('mapper') or s['mapper'],
                    'duration': row.get('duration') or (info or {}).get('duration'), 'bpm': row.get('bpm') or (info or {}).get('bpm')}
            diffs = {k: {'stars': x['stars'], 'source': x['source'], 'info': {**base, **{c: x['row'][c] for c in ('notes', 'nps', 'njs', 'duration', 'bpm')}}} for k, x in got.items()}
            for d in (info or {}).get('diffs', []):
                diffs.setdefault((d['mode'], d['difficulty']), {'stars': None, 'source': None, 'info': {**base, **{c: d[c] for c in ('notes', 'nps', 'njs')}}})
            for k in s['spec']:
                diffs.setdefault(k, {'stars': None, 'source': None, 'info': {**base, 'notes': None, 'nps': None, 'njs': None}})
            out.append({'hash': s['hash'], 'name': base['song_name'], 'mapper': base['mapper'], 'spec': s['spec'], 'diffs': diffs, 'base': base,
                        'missing': s['hash'] in saver and info is None})
        return out

    def _plan(self, job, cond):
        """(曲ごとの [(曲, 入れる難易度, 入らない訳)], 使った条件, 中にあるモードの並び)。難易度を決めないリストでは、入れる難易度は [WHOLE] で、
        モードと難易度の指定は出さない"""
        songs = self._songs(job)
        if self._is_whole(job['list']):
            c = check_cond(cond, {'starMin': None, 'starMax': None})
            rows = [(s, *choose_whole(s, c)) for s in songs]
            return [({**s, 'spec': [], 'diffs': {WHOLE: _whole(s['diffs'], {**s['base'], 'notes': None, 'nps': None, 'njs': None})}}, got, why) for s, got, why in rows], c, []
        modes = sorted({d[0] for s in songs for d in s['diffs']}, key=lambda m: sources.diff_order((m, '')))
        spec = {d[0] for s in songs for d in s['spec']}
        c = check_cond(cond, {'starMin': None, 'starMax': self.top_stars(), 'specOnly': True, 'unranked': 'top',
                              # 初めに選んでおくモード: 指定のある難易度のモード。指定が無ければ両手だけ（両手が無ければ全部）
                              'modes': [m for m in modes if m in spec] or [m for m in modes if m == 'Standard'] or modes})
        return [(s, *choose(s, c)) for s in songs], c, modes

    def preview(self, no, cond=None):
        """条件で絞った結果 {songs: [{hash, name, mapper, picks: [{mode, difficulty, stars, source, has}], why}]（プレイリストの順。番号は並びの何番目か）,
        cond: 使った条件, modes: 中にあるモード, spec: 難易度の指定が1つでもあるか, unranked: ランクの難易度の無い曲の数, room: あと何譜面入るか}"""
        job = self._find_job(no)
        have = self.practice.keys(job['list'])
        rows, c, modes = self._plan(job, cond)
        return {'songs': [{'hash': s['hash'], 'name': s['name'], 'mapper': s['mapper'], 'why': why, 'picks': [
                    {'mode': d[0], 'difficulty': d[1], **{k: s['diffs'][d][k] for k in ('stars', 'starsMin', 'source') if k in s['diffs'][d]}, 'has': (s['hash'], *d) in have}
                    for d in got]} for s, got, why in rows],
                'cond': c, 'modes': modes, 'spec': any(s['spec'] for s, _, _ in rows),
                'unranked': sum(1 for s, _, _ in rows if s['diffs'] and WHOLE not in s['diffs'] and all(x['stars'] is None for x in s['diffs'].values())),
                'room': MAX_SONGS - len(have)}

    def put(self, no, cond, off=()):
        """絞った結果を課題曲リストに入れる。off は入れない曲の番号（preview の並びの何番目か）。返り値は Practice.put と同じ"""
        job = self._find_job(no)
        if not isinstance(off, (list, tuple)) or not all(isinstance(i, int) and not isinstance(i, bool) for i in off):
            raise PracticeError('bad-request')
        off, songs = set(off), {}
        for i, (s, got, _) in enumerate(self._plan(job, cond)[0]):
            if i not in off:
                songs.update({(s['hash'], *d): s['diffs'][d]['info'] for d in got})
        return self.practice.put(job['list'], songs, 'favorites' if job['fav'] else 'playlist:' + job['title'])

    # ---- 探す ----
    def find(self, list_id, query, cond=None):
        """手元のランク譜面から、マッパー名・曲名・アーティスト名の一部で探す。空白で区切った言葉を全部含む曲（どれかの名前に。大文字と小文字・全角と
        半角は区別しない）。返り値 {songs: [{hash, name, mapper, picks: [{mode, difficulty, stars, source, id, has}]}]（曲名の順。FIND_MAX 曲まで）,
        total: 見つかった曲の数, hidden: 言葉は合うが★の範囲・モードで外した曲の数, cond, modes: 見つかった曲にあるモード, room}"""
        row = self.practice.get(list_id)
        if not isinstance(query, str) or len(query) > QUERY_LEN:
            raise PracticeError('bad-request')
        words = _norm(query).split()
        hits = {}
        for h, diffs in (self._by_song(self._rows()) if words else {}).items():
            r = next(iter(diffs.values()))['row']
            names = [_norm(r[k]) for k in ('song_name', 'sub_name', 'song_author', 'mapper')]
            if all(any(w in n for n in names) for w in words):
                hits[h] = (r, diffs)
        whole = row['diffs'] == 'song'
        modes = [] if whole else sorted({d[0] for _, diffs in hits.values() for d in diffs}, key=lambda m: sources.diff_order((m, '')))
        c = check_cond(cond, {'starMin': None, 'starMax': None} if whole else
                       {'starMin': None, 'starMax': self.top_stars(), 'specOnly': False, 'unranked': 'none', 'modes': modes})
        have, songs = self.practice.keys(row['id']), []
        for h, (r, diffs) in sorted(hits.items(), key=lambda x: (_norm(x[1][0]['song_name']), x[0])):
            order = sorted(diffs, key=sources.diff_order)
            got = [d for d in order if (whole or d[0] in c['modes']) and in_range(diffs[d]['stars'], c)]
            if got and whole:   # 曲だけ（入れる時に送る譜面の ID は、その取り先のどの難易度でもよい）
                x = _whole(diffs)
                songs.append({'hash': h, 'name': r['song_name'], 'mapper': r['mapper'], 'picks': [
                    {'mode': '', 'difficulty': '', 'stars': x['stars'], 'starsMin': x['starsMin'], 'source': x['source'],
                     'id': next(diffs[d]['id'] for d in order if diffs[d]['source'] == x['source']), 'has': (h, '', '') in have}]})
            elif got:
                songs.append({'hash': h, 'name': r['song_name'], 'mapper': r['mapper'], 'picks': [
                    {'mode': d[0], 'difficulty': d[1], **{k: diffs[d][k] for k in ('stars', 'source', 'id')}, 'has': (h, *d) in have} for d in got]})
        return {'songs': songs[:FIND_MAX], 'total': len(songs), 'hidden': len(hits) - len(songs), 'cond': c, 'modes': modes, 'room': MAX_SONGS - len(have)}
