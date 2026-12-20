# 課題曲リスト（v2.1.0。docs/spec.md の「課題曲リスト」・docs/開発メモ/課題曲リスト.md）。自分で集めた曲の中から、毎回プレイリストを作る。
# 画面にも通信にも依存しない。serve.py の practice/* と、全部いっぺんの操作（作り直す・書き込む・ワンクリック）が使う。
#  - 点を取るためのセット（設定ファイルの presets・rec_lists・exports・振り返り）とは別の物で、互いに影響しない。クールダウン・今後出さない・
#    ほかのセットと同じ曲を入れない、も効かせない。持つ所は BeatLeader の DB の practice_* の表（core/store/db.py の移行 8）
#  - リストごとに「難易度」を選べる（DIFFS）。初めは「決めない（曲だけ）」で、1曲（hash）を1つに数え、難易度はゲームの中で選んでもらう（書き出す物にも
#    難易度を入れない）。集めた曲の行を、画面に出す1つずつにまとめた物を、ここでは「曲」と呼ぶ（_groups）
#  - 曲は取り先をまたぐ鍵（sources.song_key＝hash・モード・難易度。難易度を決めずに入れた曲はモードと難易度が空）で持つ。画面に出す★・自己ベスト・
#    遊んだ日・推定は、そのつど今のデータから鍵で引く（facts。難易度を決めない曲は、手元で分かる難易度の全部から）。ランク外の曲も同じ形
#    （★・推定が無い。自己ベストと遊んだ日は、取得の最後に BeatLeader に聞いた practice_scores から）
#  - 今回のプレイリスト（practice_current）は作った時のまま残し、データを取り直しても変えない。作り直すのは、曲数・選び方を変えた時と
#    「作り直す」の時だけ（_rebuild）。曲を入れた・外した時は、空いた所だけを足す（_refill。手で並べた順もそのまま）
#  - 曲を集める所（ゲームのプレイリストからの取り込み・マッパーや曲名で探す）は practice_collect.py
import json, os, re, threading
import time as _time
from collections import OrderedDict

from . import sources
from .fsutil import write_atomic
from .settings import check, check_name

PICKS = ('stale', 'gain', 'mix')   # 選び方: しばらく遊んでいない順・伸びそうな順・半分ずつ
WHY = ('always', 'gain', 'stale')  # その曲が入った訳（この順に並べる）
DIFFS = ('song', 'one', 'all')     # 難易度: 決めない（曲だけ）・1曲に1つ（選び方の順で先に来た難易度だけ）・同じ曲の違う難易度も
MAX_LISTS = 10      # 使っている（アーカイブしていない）リストの数の上限（タブに並ぶ数。セットと同じ）
MAX_ARCHIVED = 20   # アーカイブしたリストの数の上限
MAX_SONGS = 500     # 1つのリストに集める曲の数の上限（難易度を決めるリストでは、同じ曲の違う難易度を別に数える）
DEFAULT_SIZE = 10   # 今回のプレイリストの曲数の初期値（変えられる範囲は、セットの曲数 playlist_size と同じ）
FILE_STEM = 'blnext-my-'   # 出力ファイル名は blnext-my-<番号>.bplist（番号は使い回さないので、ほかの課題曲リストと重ならない）
MAX_ASK = 200       # 1回の取得で BeatLeader に記録を聞くランク外の譜面の数の上限（超えた分は、次の取得で先に聞く）
MAX_REPLAY = 5      # 難易度を決めない曲の「自分のリプレイ」で、自己ベストを出した難易度が分からない時に調べる難易度の数の上限
MAX_UNDO = 50       # 「元に戻す」のために覚えておく、外した曲の数（アプリを閉じるまで）
HASH = sources.HASH
FILE_NAME = re.compile(r'[A-Za-z0-9_-]{1,80}\.bplist$')
_RECORD = ('score_id', 'acc', 'timeset', 'last_try_time', 'play_count', 'modifiers', 'full_combo', 'missed_notes', 'bad_cuts')   # practice_scores に残す物
_INFO = ('song_name', 'mapper', 'duration', 'notes', 'nps', 'njs', 'bpm')   # 入れた時に写しておく物（手元の譜面の一覧から無くなっても名前が出る）
_PER_DIFF = {'notes': None, 'nps': None, 'njs': None}   # その中の、難易度ごとに違う物（難易度を決めない曲では空）


class PracticeError(Exception):
    def __init__(self, code, key=''):
        super().__init__(code)
        self.code, self.key = code, key


def cover_names(list_id):
    """リストの画像に使うファイル名（config/covers/ の中。画像の種類 → 名前）。セットの画像（p<番号>.…）とは重ならない"""
    return {ext: 'my-%d.%s' % (list_id, ext) for ext in ('png', 'jpg')}


def past_files(stores, presets):
    """今までのセットが使っている・使っていた出力ファイル名（小文字）。presets はアーカイブも入れたセット（Settings.presets）。
    消したセットの分は出力の記録（exports.path。ワンクリックは「アプリ: ファイル名」）から拾う"""
    out = {p['values']['output_filename'].lower() for p in presets}
    for st in stores:
        for r in st.q('SELECT DISTINCT path FROM exports WHERE path IS NOT NULL'):
            m = FILE_NAME.search(r['path'])
            if m:
                out.add(m.group(0).lower())
    return out


def stale_key(s):
    """しばらく遊んでいない順: 「最後に遊んだ日時」と「今回は外すを押した時刻」の新しい方が古い順（どちらも無い曲が一番前）・同じなら入れた順"""
    return max(s['last'] or 0, s['skipped_at'] or 0), s['id']


def stale_order(rest, songs, one):
    """rest をしばらく遊んでいない順に並べる。one（同じ曲は1つの難易度だけ）なら曲（hash）ごとに数える: 同じ曲のどれかの難易度を遊べば、その曲は
    後ろへ回る（難易度ごとに数えると、Expert+ を遊んだ次の回に、まだ遊んでいない Expert が一番前に来て同じ曲が続く）。同じ曲の中では、しばらく
    遊んでいない難易度が先＝曲の番が回ってくるたびに難易度が替わる"""
    if not one:
        return sorted(rest, key=stale_key)
    last = {}   # 曲 → どれかの難易度を最後に遊んだ（外した）時刻
    for s in songs:
        last[s['hash']] = max(last.get(s['hash'], 0), stale_key(s)[0])
    return sorted(rest, key=lambda s: (last[s['hash']], *stale_key(s)))


def rank(songs, pick, size, one=False):
    """集めた曲を、選び方の順に並べる → [(曲, 訳)]。前から size 曲（「毎回必ず入れる」の曲が多ければその数）が今回のプレイリスト。
    one（同じ曲は1つの難易度だけ）なら、同じ曲（hash）は順番で先に来た難易度だけを残す。「毎回必ず入れる」の曲は、同じ曲で2つ以上あっても全部残す
    （印が優先。印のある曲の、印の無い難易度は入れない）。「毎回必ず入れる」の曲が先で、残りを選び方で決める:
     - stale: しばらく遊んでいない順（stale_order）。遊んだ曲だけが後ろへ回るので、遊ばなかった曲は次にも残る
     - gain: 伸びそうな順（今の推定の並び順の値）。見込みが無い・推定の無い曲は入れず、足りない分を stale の順で埋める。「今回は外す」を
       押した曲は、このリストの曲を次に遊ぶまで（＝今回のうち）は見込みがあっても選ばない
     - mix: 残りの枠の半分（端数は切り捨て）を gain、あとを stale"""
    always = [s for s in songs if s['always']]
    rest = [s for s in songs if not s['always']]
    out = [(s, 'always') for s in always]
    # もう選んだ物（one なら曲＝hash、でなければ譜面）。順に見て、初めての物だけを選ぶ
    key = (lambda s: s['hash']) if one else (lambda s: s['id'])
    taken = {key(s) for s in always}

    def take(xs):
        got = []
        for s in xs:
            if key(s) not in taken:
                taken.add(key(s))
                got.append(s)
        return got
    if pick in ('gain', 'mix'):
        played = max((s['last'] or 0 for s in songs), default=0)
        good = sorted((s for s in rest if (s['score'] or 0) > 0 and (s['skipped_at'] or 0) <= played), key=lambda s: (-s['score'], s['id']))
        good = take(good)
        if pick == 'mix':   # 使わない分は、しばらく遊んでいない順の方で選び直せるように戻す
            half = max(0, size - len(always)) // 2
            taken -= {key(s) for s in good[half:]}
            good = good[:half]
        out += [(s, 'gain') for s in good]
    return out + [(s, 'stale') for s in take(stale_order(rest, songs, one))]


def _base_order(items):
    """今回のプレイリストの基本の並び（訳の順・同じ訳の中は選んだ順）"""
    return sorted(items, key=lambda x: (WHY.index(x['why']), x['n']))


class Practice:
    def __init__(self, settings, stores, estimate):
        """settings: 設定（Settings）を返す関数。stores: 取り先 → その DB を返す関数（無ければ None）。estimate: 伸びそうな順に使う推定
        (取り先, 推定の並び＝Engine の est) を返す関数。どれも使う時に呼ぶ（テストが差し替える）"""
        self.settings, self.stores, self.estimate = settings, stores, estimate
        self._lock = threading.RLock()   # 読んでから書く操作が重ならないように
        self._removed = OrderedDict()    # (リスト, 曲の番号) → 集めた曲から外した時の中身（「元に戻す」。新しい方から MAX_UNDO 曲・アプリを閉じるまで）

    @property
    def store(self):
        return self.stores[sources.BL]()

    # ---- リスト ----
    def lists(self, archived=False):
        """使っているリスト（タブの並び）。archived ならアーカイブしたリスト（新しくしまった順）。songs は集めた曲の数"""
        rows = self.store.q("SELECT l.*, (SELECT COUNT(DISTINCT CASE WHEN l.diffs='song' THEN s.hash ELSE s.song_id END) FROM practice_songs s "
                            'WHERE s.list_id=l.list_id) AS songs FROM practice_lists l '
                            'WHERE l.archived_at IS %s NULL ORDER BY %s' % (('NOT', 'l.archived_at DESC, l.list_id DESC') if archived
                                                                            else ('', 'l.position, l.list_id')))
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(r):
        return {'id': r['list_id'], 'name': r['name'], 'title': r['title'], 'size': r['size'], 'pick': r['pick'], 'filename': r['filename'],
                'diffs': r['diffs'], 'archivedAt': r['archived_at'], 'songs': r['songs']}

    def get(self, list_id, archived=False):
        """番号のリスト。無い・（archived でなければ）アーカイブしたリストなら no-list"""
        if isinstance(list_id, int) and not isinstance(list_id, bool):
            for x in self.lists() + (self.lists(True) if archived else []):
                if x['id'] == list_id:
                    return x
        raise PracticeError('no-list')

    def files(self):
        """課題曲リスト（アーカイブも）の出力ファイル名（小文字）。セットの出力ファイル名に同じ名前を付けさせないため"""
        return {x['filename'].lower() for x in self.lists() + self.lists(True)}

    def create(self, name, now=None):
        """リストを作って番号を返す"""
        name = check_name(name)
        with self._lock:
            if len(self.lists()) >= MAX_LISTS:
                raise PracticeError('too-many-lists')
            stores = [st for st in (f() for f in self.stores.values()) if st is not None]
            taken = past_files(stores, self.settings().presets() + self.settings().presets(archived=True))
            with self.store.tx() as st:
                pos = st.conn.execute('SELECT COALESCE(MAX(position), 0) + 1 FROM practice_lists').fetchone()[0]
                lid = st.conn.execute('INSERT INTO practice_lists(name, size, pick, filename, position, created_at) VALUES(?,?,?,?,?,?)',
                                      (name, DEFAULT_SIZE, PICKS[0], '', pos, int(now or _time.time()))).lastrowid
                fname, n = '%s%d.bplist' % (FILE_STEM, lid), 2
                while fname.lower() in taken:   # 今までのセットがたまたま同じ名前を使っていた
                    fname, n = '%s%d-%d.bplist' % (FILE_STEM, lid, n), n + 1
                st.conn.execute('UPDATE practice_lists SET filename=? WHERE list_id=?', (fname, lid))
            return lid

    def save(self, list_id, changes, now=None):
        """名前（name）・ゲームの中の名前（title。空ならリストの名前のまま）・曲数（size）・選び方（pick）・難易度（diffs。DIFFS）を
        変える。1つでもだめなら何も変えない。曲数・選び方・難易度を変えたら今回のプレイリストを作り直す（集めた曲の行は変えない＝戻せば元どおり）"""
        if not isinstance(changes, dict) or not changes or set(changes) - {'name', 'title', 'size', 'pick', 'diffs'}:
            raise PracticeError('bad-request')
        ok = {}
        for k, v in changes.items():
            if k == 'name':
                v = check_name(v)
            elif k == 'title':
                if not isinstance(v, str):
                    raise PracticeError('bad-request')
                v = check('playlist_title', v.strip()) if v.strip() else None
            elif k == 'size':
                v = check('playlist_size', v)
            elif v not in {'pick': PICKS, 'diffs': DIFFS}[k]:
                raise PracticeError('bad-request')
            ok[k] = v
        with self._lock:
            row = self.get(list_id)
            with self.store.tx() as st:
                for k, v in ok.items():
                    st.conn.execute('UPDATE practice_lists SET %s=? WHERE list_id=?' % k, (v, row['id']))
            if any(k in ok and ok[k] != row[k] for k in ('size', 'pick', 'diffs')):
                self._rebuild(self.get(list_id), now)

    def reorder(self, ids):
        """使っているリストの並び（タブの並び・全部いっぺんの操作の順）を変える。ids は今あるリストの番号をちょうど1回ずつ"""
        with self._lock:
            have = [x['id'] for x in self.lists()]
            if not isinstance(ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in ids) or sorted(ids) != sorted(have):
                raise PracticeError('bad-request')
            with self.store.tx() as st:
                st.conn.executemany('UPDATE practice_lists SET position=? WHERE list_id=?', [(i + 1, x) for i, x in enumerate(ids)])

    def archive(self, list_id, now=None):
        """しまっておく（曲・今回のプレイリスト・設定・画像は残す）。しまっている間は、タブ・全部いっぺんの操作・「課題曲に入れる」の送り先に出ない"""
        with self._lock:
            row = self.get(list_id)
            if len(self.lists(True)) >= MAX_ARCHIVED:
                raise PracticeError('too-many-archived')
            with self.store.tx() as st:
                st.conn.execute('UPDATE practice_lists SET archived_at=? WHERE list_id=?', (max(1, int(now or _time.time())), row['id']))

    def restore(self, list_id):
        """アーカイブから戻す（タブの一番後ろ）"""
        with self._lock:
            row = self.get(list_id, archived=True)
            if row['archivedAt'] is None:
                raise PracticeError('no-list')
            if len(self.lists()) >= MAX_LISTS:
                raise PracticeError('too-many-lists')
            with self.store.tx() as st:
                st.conn.execute('UPDATE practice_lists SET archived_at=NULL, position=(SELECT MAX(position) + 1 FROM practice_lists) WHERE list_id=?',
                                (row['id'],))

    def delete(self, list_id):
        """リストと集めた曲・画像を消す（アーカイブしたリストも）。出力の記録は残す（今までのセットを消した時と同じ）"""
        with self._lock:
            row = self.get(list_id, archived=True)
            with self.store.tx() as st:
                for t in ('practice_lists', 'practice_songs', 'practice_current'):
                    st.conn.execute('DELETE FROM %s WHERE list_id=?' % t, (row['id'],))
            self._remove_covers(row['id'])

    # ---- プレイリストの画像（セットの画像と同じ config/covers/ に置く。core/settings.py の set_cover） ----
    def cover_path(self, list_id):
        """リストの画像のファイル。選んでいない・列の値がこのリストの物でない・ファイルが無ければ None（＝アプリのアイコン）"""
        r = self.store.q1('SELECT cover FROM practice_lists WHERE list_id=?', (list_id,))
        if not r or r['cover'] not in cover_names(list_id).values():
            return None
        path = os.path.join(self.settings().cover_dir, r['cover'])
        return path if os.path.isfile(path) else None

    def set_cover(self, list_id, data, ext):
        """リストの画像を置く（中身の確かめは呼ぶ側。ファイル名はここで付ける）。data=None で消す（アプリのアイコンに戻る）"""
        with self._lock:
            row = self.get(list_id)
            if ext not in cover_names(row['id']):
                raise PracticeError('bad-image')
            name = None
            if data is not None:
                name = cover_names(row['id'])[ext]
                os.makedirs(self.settings().cover_dir, exist_ok=True)
                write_atomic(os.path.join(self.settings().cover_dir, name), data)
            with self.store.tx() as st:
                st.conn.execute('UPDATE practice_lists SET cover=? WHERE list_id=?', (name, row['id']))
            self._remove_covers(row['id'], keep=name)

    def _remove_covers(self, list_id, keep=None):
        """リストの画像のファイルを消す（keep は残す。種類が変わった時に前の物が残らないように）"""
        for name in cover_names(list_id).values():
            if name != keep:
                try:
                    os.remove(os.path.join(self.settings().cover_dir, name))
                except OSError:
                    pass

    # ---- 集めた曲 ----
    def _lookup(self, refs):
        """画面から来た曲の鍵（[(取り先, 譜面の ID)]）→ 入れる曲の情報（同じ曲は1つに）。手元に無い譜面・hash の分からない譜面は bad-request"""
        out = {}
        for source, lid in refs:
            st = self.stores[source]() if source in sources.SOURCES and isinstance(lid, str) else None
            r = st.q1('SELECT * FROM leaderboards WHERE leaderboard_id=?', (lid,)) if st is not None else None
            key = sources.song_key(r['hash'], r['mode'], r['difficulty']) if r else None
            if key is None or not HASH.fullmatch(key[0]) or not key[1] or not key[2]:   # 画面からおかしな物が来た・hash の無い譜面
                raise PracticeError('bad-request')
            out.setdefault(key, {k: r[k] for k in _INFO})
        return out

    def _groups(self, row):
        """集めた曲の行を、画面に出す1つずつ（曲）にまとめる → [[行, …], …]（入れた順）。難易度を決めないリストは同じ曲（hash）の行をまとめ
        （難易度つきで入れた行も）、ほかは1行ずつ。曲の番号は、先頭の行の song_id"""
        rows = self.store.q('SELECT * FROM practice_songs WHERE list_id=? ORDER BY song_id', (row['id'],))
        if row['diffs'] != 'song':
            return [[r] for r in rows]
        out = {}
        for r in rows:
            out.setdefault(r['hash'], []).append(r)
        return list(out.values())

    def _insert(self, conn, row, songs, origin, now):
        """曲（鍵 → _INFO）をリスト row に入れる。難易度を決めないリストには、曲だけ（モードと難易度が空の行）を入れる。もう入っている曲はそのまま。
        返り値 (入れた数, 入れようとした数)。上限を超えるなら1曲も入れずに too-many-songs"""
        list_id, have = row['id'], self._keys(row)
        if row['diffs'] == 'song':
            whole = {}
            for k, v in songs.items():
                whole.setdefault((k[0], '', ''), {**{c: v[c] for c in _INFO}, **_PER_DIFF})
            songs = whole
        new = [(k, v) for k, v in songs.items() if k not in have]
        if len(have) + len(new) > MAX_SONGS:
            raise PracticeError('too-many-songs')
        conn.executemany('INSERT INTO practice_songs(list_id, hash, mode, difficulty, %s, added_at, added_from) VALUES(%s)' % (
            ', '.join(_INFO), ','.join('?' * (len(_INFO) + 6))), [(list_id, *k, *(v[x] for x in _INFO), now, origin) for k, v in new])
        return len(new), len(songs)

    def add(self, list_id, refs, origin='song', now=None):
        """曲を入れる。refs は [(取り先, 譜面の ID)]。返り値は put と同じ"""
        self.get(list_id)
        return self.put(list_id, self._lookup(refs), origin, now)

    def put(self, list_id, songs, origin, now=None):
        """曲（鍵 → _INFO の項目の dict。並びの順に入れる）を入れる。ランク外の曲でもよい。origin はどこから入れたか（'song'＝1曲ずつ・
        'set:p1'＝セットの保存したリスト・'find'＝探した・'playlist:<題名>'＝ゲームのプレイリスト・'favorites'＝ゲームのお気に入り）。
        難易度を決めないリストでは、鍵のモードと難易度は捨て、同じ曲は1つに数える。
        返り値 {added: 入れた数, already: もう入っていた数}。今回のプレイリストに空きがあれば、空いている分だけ足す"""
        now = int(now or _time.time())
        with self._lock:
            row = self.get(list_id)
            if not songs:
                raise PracticeError('bad-request')
            with self.store.tx() as st:
                n, total = self._insert(st.conn, row, songs, origin, now)
            if n:
                self._refill(row, now)
            return {'added': n, 'already': total - n}

    def _song(self, row, song_id):
        """曲 song_id の行の並び（_groups の1つ。難易度を決めないリストでは同じ曲の行の全部）。無ければ no-song"""
        s = None
        if isinstance(song_id, int) and not isinstance(song_id, bool):
            s = self.store.q1('SELECT * FROM practice_songs WHERE list_id=? AND song_id=?', (row['id'], song_id))
        if s is None:
            raise PracticeError('no-song')
        return [s] if row['diffs'] != 'song' else self.store.q('SELECT * FROM practice_songs WHERE list_id=? AND hash=? ORDER BY song_id', (row['id'], s['hash']))

    def remove(self, list_id, song_id, now=None):
        """集めた曲から外す（今回のプレイリストからも抜け、空いた所に次の曲が入る）。外した中身は覚えておく（undo）"""
        with self._lock:
            row = self.get(list_id)
            rows, cur = self._song(row, song_id), self._current(row)
            song_id = rows[0]['song_id']
            self._delete_rows(rows)
            self._refill(row, now)
            old = {'rows': rows, 'diffs': row['diffs'], 'made_at': cur and cur['made_at'], 'at': None, 'item': None, 'filled': [],
                   'skipped': bool(cur) and song_id in cur['skipped']}
            for i, x in enumerate(cur['items'] if cur else []):
                if x['song'] == song_id:
                    had = {x['song'] for x in cur['items']}
                    old.update(at=i, item=x, filled=[y['song'] for y in self._current(row)['items'] if y['song'] not in had])
            self._removed.pop((row['id'], song_id), None)
            self._removed[(row['id'], song_id)] = old
            while len(self._removed) > MAX_UNDO:
                self._removed.popitem(last=False)

    def _delete_rows(self, rows):
        with self.store.tx() as st:
            st.conn.executemany('DELETE FROM practice_songs WHERE song_id=?', [(r['song_id'],) for r in rows])

    def undo(self, list_id, song_id, now=None):
        """集めた曲から外した曲を元に戻す: 番号（＝入れた順の場所）・「毎回必ず入れる」「今回は外す」の印もそのまま。今回のプレイリストに入っていた
        曲なら、外した後に作り直していなければ、元の場所に戻す（外した時に代わりに入った曲が抜ける）。もう入れ直していれば何もしない"""
        with self._lock:
            row = self.get(list_id)
            old = self._removed.get((row['id'], song_id)) if isinstance(song_id, int) and not isinstance(song_id, bool) else None
            if old is None:
                raise PracticeError('no-undo')
            have = self._keys(row)
            rows = [s for s in old['rows'] if ((s['hash'], '', '') if row['diffs'] == 'song' else _key(s)) not in have]
            if rows and len(have) + (1 if row['diffs'] == 'song' else len(rows)) > MAX_SONGS:
                raise PracticeError('too-many-songs')
            with self.store.tx() as st:
                for s in rows:
                    st.conn.execute('INSERT INTO practice_songs(%s) VALUES(%s)' % (', '.join(s), ','.join('?' * len(s))), list(s.values()))
            del self._removed[(row['id'], song_id)]
            if not rows:
                return
            cur = self._current(row)
            if cur and cur['made_at'] == old['made_at'] and row['diffs'] == old['diffs']:
                if old['skipped']:
                    cur['skipped'].append(song_id)
                if old['item']:
                    self._put_back(row, cur, old)
            self._refill(row, now, cur)

    def _put_back(self, row, cur, old):
        """今回のプレイリスト cur の元の場所に、外した曲を戻す。曲数を超える分は、外した時に代わりに入った曲・後から選んだ曲の順に抜く
        （「毎回必ず入れる」の曲は抜かない。そのせいで場所が空かなければ戻さない）"""
        items, always = cur['items'], old['item']['why'] == 'always'
        if row['diffs'] == 'one' and not always:   # 外している間に入った、同じ曲の違う難易度
            same = {r['song_id'] for r in self.store.q('SELECT song_id FROM practice_songs WHERE list_id=? AND hash=?', (row['id'], old['rows'][0]['hash']))}
            items = [x for x in items if x['song'] not in same or x['why'] == 'always']
        out = old['filled'][::-1] + [x['song'] for x in sorted(items, key=lambda x: -x['n'])]
        for i in out:
            if len(items) < row['size']:
                break
            items = [x for x in items if x['song'] != i or x['why'] == 'always']
        if len(items) < row['size'] or always:
            items.insert(old['at'], old['item'])
        cur['items'] = items

    def send(self, list_id, song_id, to, move, now=None):
        """曲をほかの課題曲リスト to へ写す（move なら元のリストから外す）。「毎回必ず入れる」「今回は外す」の印はリストごとの物なので写さない。
        難易度を決めない曲を、難易度を決めるリストへ送る時は、持っている行のまま（難易度つきで入れた行があればその難易度、無ければ難易度なし）。
        返り値は add と同じ"""
        now = int(now or _time.time())
        with self._lock:
            row, dest = self.get(list_id), self.get(to)
            rows = self._song(row, song_id)
            if dest['id'] == row['id']:
                raise PracticeError('bad-request')
            with self.store.tx() as st:
                n, total = self._insert(st.conn, dest, {_key(s): s for s in rows}, 'list:%d' % row['id'], now)
            if n:
                self._refill(dest, now)
            if move:
                self._delete_rows(rows)
                self._refill(row, now)
            return {'added': n, 'already': total - n}

    def always(self, list_id, song_id, on, now=None):
        """「毎回必ず入れる」の印を付ける・外す。付けた曲は今回のプレイリストにもすぐ入る（満杯なら、選び方の順で一番後ろの曲と入れ替わる）。
        外した時は今回のプレイリストには残る（次に作り直した時から、ほかの曲と同じ扱い）"""
        if not isinstance(on, bool):
            raise PracticeError('bad-request')
        with self._lock:
            row = self.get(list_id)
            rows, cur = self._song(row, song_id), self._current(row)
            song_id = rows[0]['song_id']
            mark = [r['song_id'] for r in rows if r['always']] or [song_id] if on else []   # 難易度つきで入れた行が2つ以上ある曲も、付けるのは1つだけ
            with self.store.tx() as st:
                st.conn.executemany('UPDATE practice_songs SET always=?, skipped_at=CASE WHEN ? THEN NULL ELSE skipped_at END WHERE song_id=?',
                                    [(int(r['song_id'] in mark), on, r['song_id']) for r in rows])
            if cur is not None:
                plain = cur['items'] == _base_order(cur['items'])
                for x in cur['items']:
                    if x['song'] == song_id:
                        x['why'] = 'always' if on else 'stale'
                if plain:   # 手で並べていなければ、印を付けた曲が前へ来る
                    cur['items'] = _base_order(cur['items'])
                if on:
                    cur['skipped'] = [i for i in cur['skipped'] if i != song_id]
            self._refill(row, now, cur)

    def skip(self, list_id, song_id, now=None):
        """今回は外す: 今回のプレイリストから抜き、空いた所に次の曲を入れる。外した曲は「しばらく遊んでいない順」の一番後ろへ回る。
        「1曲に1つ」のリストでは、同じ曲の違う難易度も一緒に回す（外した所に、同じ曲の違う難易度が入ってこないように）"""
        now = int(now or _time.time())
        with self._lock:
            row = self.get(list_id)
            cur = self._current(row)
            if cur is None or not any(x['song'] == song_id for x in cur['items']):
                raise PracticeError('no-song')
            ids = [song_id]
            if row['diffs'] == 'one':
                ids += [r['song_id'] for r in self.store.q('SELECT b.song_id FROM practice_songs a JOIN practice_songs b ON b.list_id=a.list_id AND b.hash=a.hash '
                                                           'WHERE a.song_id=? AND b.song_id<>a.song_id AND b.always=0 ORDER BY b.song_id', (song_id,))]
            with self.store.tx() as st:
                st.conn.executemany('UPDATE practice_songs SET skipped_at=? WHERE song_id=?', [(now, r['song_id']) for i in ids for r in self._song(row, i)])
            cur['items'] = [x for x in cur['items'] if x['song'] not in ids]
            cur['skipped'] += [i for i in ids if i not in cur['skipped']]
            self._refill(row, now, cur)

    def unskip(self, list_id, now=None):
        """今回のプレイリストで「今回は外す」にした曲を全部戻す（印を消して作り直す）"""
        with self._lock:
            row = self.get(list_id)
            cur = self._current(row)
            out = set(cur['skipped'] if cur else [])
            with self.store.tx() as st:
                st.conn.executemany('UPDATE practice_songs SET skipped_at=NULL WHERE song_id=?',
                                    [(r['song_id'],) for g in self._groups(row) if g[0]['song_id'] in out for r in g])
            self._rebuild(row, now)

    def where(self, source, lid):
        """1曲を入れる小さな画面に出す物: 曲の名前と、使っているリスト（has＝もう入っているか・whole＝難易度を決めない＝曲だけが入るリストか）"""
        (key, info), = self._lookup([(source, lid)]).items()
        return {'song': {'song': info['song_name'], 'difficulty': key[2], 'mode': key[1]}, 'lists': self._has([key])}

    def song_where(self, list_id, song_id):
        """移す・写す小さな画面に出す物（where と同じ形。自分のリストは除く）"""
        row = self.get(list_id)
        rows = self._song(row, song_id)
        s = rows[0] if row['diffs'] != 'song' else {**rows[0], 'difficulty': '', 'mode': ''}
        return {'song': {'song': s['song_name'], 'difficulty': s['difficulty'], 'mode': s['mode']},
                'lists': [x for x in self._has([_key(r) for r in rows]) if x['id'] != row['id']]}

    def replay_keys(self, list_id, song_id, to):
        """「自分のリプレイ」を取り先 to で調べる譜面の鍵の並び（前から順に調べ、見られる物があればそこまで）。難易度の決まった曲は、その譜面だけ。
        難易度を決めない曲は、to に自己ベストのある難易度のうち、一番最近遊んだ物（一覧に出しているのと同じ決め方）だけ。to に分かっている自己ベストが
        無ければ、もう片方の取り先に自己ベストのある物と、記録のまだ分からない難易度を MAX_REPLAY 個まで（難しい順。難易度が1つも分からない曲は、
        両手の全部の難易度を試す）"""
        row = self.get(list_id)
        rows = self._song(row, song_id)
        s = rows[0]
        if row['diffs'] != 'song' and s['difficulty']:
            return [_key(s)]
        diffs = _by_song(self.facts([_key(r) for r in rows if r['difficulty']], {s['hash']})).get(s['hash'], [])
        mine = [x for x in diffs if (x[1].get(to) or {}).get('acc') is not None]
        if mine:
            return [_latest(mine)[0]]
        other = [x for x in diffs if _bests(x[1])]
        out = [_latest(other)[0]] if other else []
        out += [k for k, f in diffs if k not in out and not (f.get(to) or {}).get('ranked') and not (to == sources.BL and f['checked'])]
        if not diffs:
            out = [(s['hash'], 'Standard', d) for d in sources.DIFFICULTIES[::-1]]
        return out[:MAX_REPLAY]

    def _has(self, keys):
        """使っているリストに、曲（その行の鍵の並び）がもう入っているか"""
        have = {}
        for r in self.store.q('SELECT list_id, hash, mode, difficulty FROM practice_songs WHERE hash=?', (keys[0][0],)):
            have.setdefault(r['list_id'], set()).add(_key(r))
        return [{'id': x['id'], 'name': x['name'], 'songs': x['songs'], 'whole': x['diffs'] == 'song',
                 'has': bool(have.get(x['id'])) if x['diffs'] == 'song' else set(keys) <= have.get(x['id'], set())} for x in self.lists()]

    def _keys(self, row):
        rows = self.store.q('SELECT hash, mode, difficulty FROM practice_songs WHERE list_id=?', (row['id'],))
        return {(r['hash'], '', '') if row['diffs'] == 'song' else _key(r) for r in rows}

    def keys(self, list_id):
        """集めた曲の鍵の集合（「もう入っている」を出すため）。難易度を決めないリストは (hash, '', '')"""
        return self._keys(self.get(list_id))

    # ---- 今のデータ ----
    def facts(self, keys, songs=()):
        """曲の鍵 → 今のデータの値 {'bl'・'ss': {lid, ranked, stars, acc, time, mods, fc, miss}（手元に譜面か記録のある取り先だけ）, 'last': 最後に
        遊んだ日時, 'checked': ランク外の曲の記録を BeatLeader に聞いた時刻（まだなら None）}。songs は難易度を決めない曲の hash で、その曲の手元で
        分かる難易度（両方の DB の譜面・聞いた記録。どれもランクでなければ BeatSaver に聞いた難易度も）を全部、鍵にして足す。
        遊んだ日時は、挑戦の記録（練習は除く）・自己ベストの最後に挑戦した日時・自己ベストの日時（ScoreSaber はこれだけ）の一番新しい物。
        ランク外の曲の自己ベストは practice_scores から（bl に入れる。手元に譜面が無いので lid は None）。
        同じ鍵の譜面が2つ以上あれば、ランク・自分のスコアがある・新しいスコアの順に選ぶ（遊んだ日時は全部から）"""
        out = {k: {'last': None, 'checked': None} for k in keys}
        songs = set(songs)

        def new(k):   # 鍵の値を入れる所（難易度を決めない曲の、初めて見た難易度なら作る。ほかの曲の譜面なら None）
            f = out.get(k)
            if f is None and k[0] in songs and k[1] and k[2]:
                f = out[k] = {'last': None, 'checked': None}
            return f
        v = self.settings().values()
        hashes = json.dumps(sorted({k[0] for k in out} | songs))
        for src in sources.SOURCES:
            st = self.stores[src]()
            if st is None:
                continue
            lbs = {}
            for r in st.q('SELECT leaderboard_id, hash, mode, difficulty, status, stars FROM leaderboards '
                          'WHERE hash IN (SELECT value FROM json_each(?))', (hashes,)):
                key = sources.song_key(r['hash'], r['mode'], r['difficulty'])
                if new(key) is not None:
                    lbs[r['leaderboard_id']] = (key, r)
            pid, ids = sources.player_of(v, src), json.dumps(sorted(lbs))
            mine, tries = {}, {}
            if pid:
                mine = {r['leaderboard_id']: r for r in st.q(
                    'SELECT leaderboard_id, acc, timeset, last_try_time, modifiers, full_combo, missed_notes, bad_cuts FROM scores '
                    'WHERE player_id=? AND leaderboard_id IN (SELECT value FROM json_each(?))', (pid, ids))}
                tries = {r['leaderboard_id']: r['t'] for r in st.q(
                    'SELECT leaderboard_id, MAX(timeset) AS t FROM attempts WHERE end_type IN (1, 2, 3, 4) AND timeset>0 '
                    'AND leaderboard_id IN (SELECT value FROM json_each(?)) GROUP BY leaderboard_id', (ids,))}
            best = {}
            for lid, (key, r) in lbs.items():
                s, f = mine.get(lid), out[key]
                f['last'] = max(f['last'] or 0, tries.get(lid) or 0, *((s['timeset'] or 0, s['last_try_time'] or 0) if s else ())) or None
                order = (r['status'] == 3, s is not None, (s or {}).get('timeset') or 0)
                if key in best and best[key] >= order:
                    continue
                best[key] = order
                f[src] = {'lid': lid, 'ranked': r['status'] == 3, 'stars': r['stars'] if r['status'] == 3 else None,
                          'acc': s and s['acc'], 'time': s and s['timeset'], 'mods': s and s['modifiers'] or None,
                          'fc': bool(s['full_combo']) if s else None, 'miss': _miss(s) if s else None}
        for s in self.store.q('SELECT * FROM practice_scores WHERE player_id=? AND hash IN (SELECT value FROM json_each(?))',
                              (sources.player_of(v, sources.BL), hashes)):
            f = new(_key(s))
            if f is None:
                continue
            f['checked'] = s['checked_at']
            f['last'] = max(f['last'] or 0, s['timeset'] or 0, s['last_try_time'] or 0) or None
            b = f.get(sources.BL) or {'lid': None, 'ranked': False, 'stars': None, 'acc': None, 'time': None}
            if s['acc'] is None or (b['acc'] is not None and (b['ranked'] or (b['time'] or 0) >= (s['timeset'] or 0))):
                continue   # 聞いたがスコアは無かった・手元の自己ベストの方が新しい（ランクから外れた曲など）
            f[sources.BL] = {**b, 'acc': s['acc'], 'time': s['timeset'], 'mods': s['modifiers'] or None, 'fc': bool(s['full_combo']), 'miss': _miss(s)}
        loose = songs - {k[0] for k, f in out.items() if _is_ranked(f)}
        for r in self.store.q('SELECT hash, payload FROM beatsaver_maps WHERE payload IS NOT NULL AND hash IN (SELECT value FROM json_each(?))',
                              (json.dumps(sorted(loose)),)) if loose else []:
            for d in json.loads(r['payload']).get('diffs', []):
                if d['notes'] != 0:   # ノーツの無い難易度（光だけ）には記録が無い
                    new((r['hash'], d['mode'], d['difficulty']))
        return out

    def stars(self, hashes):
        """曲（hash）→ ★の幅（star_range）"""
        diffs = _by_song(self.facts((), hashes))
        return {h: star_range(diffs.get(h, [])) for h in hashes}

    # ---- ランク外の曲の記録（取得の最後に BeatLeader に1譜面1回聞く。core/fetch/refresh.py の _fetch_practice） ----
    def to_ask(self):
        """記録を聞く譜面の鍵の並び: 使っているリストの、今回のプレイリストか最後に出力した中身に入っている曲のうち、ランク外の物（前に聞いたのが
        古い順に MAX_ASK 個まで。まだ聞いていない譜面が先）。難易度を決めない曲は、分かっている難易度ごとに1回ずつ。記録の取れる取り先（BeatLeader と、
        プレイヤーを選んだ ScoreSaber）のどちらかでランクの曲は、いつもの取得で分かるので聞かない（難易度を決めない曲は、ランクの難易度が1つでもあれば）"""
        want, rows = {}, set()   # want は見つけた順に重なりなし。rows は、難易度を決めない曲の、難易度つきで入れた行の鍵（ほかに分かる物が無くても聞けるように）
        with self._lock:
            for row in self.lists():
                cur = self._current(row)
                groups = self._groups(row)
                by = {g[0]['song_id']: (g[0]['hash'], '', '') if row['diffs'] == 'song' else _key(g[0]) for g in groups}
                if row['diffs'] == 'song':
                    rows.update(_key(r) for g in groups for r in g if r['difficulty'])
                want.update(dict.fromkeys(by[x['song']] for x in (cur['items'] if cur else []) if x['song'] in by))
                want.update(dict.fromkeys(sorted(self._exported(row['id'])[1])))
        if not want:
            return []
        loose = {k[0] for k in want if not k[2]}
        facts = self.facts([k for k in want if k[2]] + [k for k in rows if k[0] in loose], loose)
        v, whole = self.settings().values(), _by_song(facts)
        known = lambda f: any(src in f and f[src]['ranked'] and sources.player_of(v, src) for src in sources.SOURCES)
        out = {}
        for k in want:
            xs = [(k, facts[k])] if k[2] else whole.get(k[0], [])
            if not any(known(f) for _, f in xs):
                out.update(dict.fromkeys(x for x, _ in xs))
        return sorted(out, key=lambda k: facts[k]['checked'] or 0)[:MAX_ASK]

    def save_record(self, player_id, key, rec, now=None):
        """聞いた記録を残す。rec は core/fetch/beatleader.py の my_record（スコアが無ければ None）。記録を知らないまま今回のプレイリストに入れた曲は、
        入れた時より前の自己ベストだと分かれば、それを「入れた時の自己ベスト」にする（その後に伸びたかを比べられるように）"""
        now = int(now or _time.time())
        row = {**{c: None for c in _RECORD}, **({c: rec[c] for c in _RECORD} if rec else {}), 'player_id': player_id, 'hash': key[0], 'mode': key[1],
               'difficulty': key[2], 'checked_at': now}
        with self._lock:
            with self.store.tx() as st:
                st.conn.execute('INSERT OR REPLACE INTO practice_scores(%s) VALUES(%s)' % (', '.join(row), ','.join('?' * len(row))), list(row.values()))
            best = {sources.BL: [row['acc'], row['timeset']]} if row['acc'] is not None else {}
            lists = {}   # この譜面の曲のあるリスト（アーカイブも）→ (難易度の選び方, 曲の番号)
            for r in self.store.q('SELECT s.*, l.diffs FROM practice_songs s JOIN practice_lists l ON l.list_id=s.list_id WHERE s.hash=? ORDER BY s.song_id', (key[0],)):
                ids = lists.setdefault(r['list_id'], (r['diffs'], []))[1]
                if not ids if r['diffs'] == 'song' else not r['difficulty'] or _key(r) == tuple(key):
                    ids.append(r['song_id'])
            for lid, (diffs, ids) in lists.items():
                cur, done = self._current({'id': lid, 'diffs': diffs}), False
                for x in cur['items'] if cur else []:
                    if x['song'] not in ids or (row['timeset'] or 0) > x['at']:
                        continue
                    if 'bests' in x and _name(key) not in x['bests']:
                        x['bests'][_name(key)], done = best, True
                    elif x.get('unknown'):
                        del x['unknown']
                        x['best'], done = best, True
                if done:
                    self._store_current(lid, cur['made_at'], cur['items'], cur['skipped'])

    def _songs(self, row):
        """集めた曲（入れた順。_groups の1つずつ）に今のデータの値と推定を付けた物。diffs は [(譜面の鍵, facts の値)]（難しい順。難易度の決まった曲は
        その1つ・難易度を決めない曲は手元で分かる難易度の全部）、whole は難易度を決めない曲か。遊んだ日はその中の一番新しい物、推定は一番伸びそうな
        難易度の物（est_key がどれか）"""
        groups = self._groups(row)
        whole = {g[0]['hash'] for g in groups if row['diffs'] == 'song' or not g[0]['difficulty']}
        facts = self.facts({_key(r) for g in groups for r in g if r['difficulty']}, whole)
        src, est = self.estimate() if groups else (None, [])
        hashes = {g[0]['hash'] for g in groups}
        ests = {sources.song_key(c['hash'], c['mode'], c['difficulty']): c for c in est if (c.get('hash') or '').lower() in hashes}
        all_diffs, all_ests = _by_song(facts, whole), _by_song(ests, whole)
        out = []
        for g in groups:
            r = g[0]
            if row['diffs'] == 'song' or not r['difficulty']:
                diffs = all_diffs.get(r['hash'], [])
                key, e = max(all_ests.get(r['hash'], []), key=lambda x: (x[1].get('score') or 0, x[1].get('gain') or 0), default=(None, {}))
            else:
                key = _key(r)
                diffs, e = [(key, facts[key])], ests.get(key) or {}
            out.append({'id': r['song_id'], 'hash': r['hash'], 'whole': row['diffs'] == 'song' or not r['difficulty'], 'always': any(x['always'] for x in g),
                        'skipped_at': max((x['skipped_at'] for x in g if x['skipped_at']), default=None), 'row': r, 'diffs': diffs,
                        'last': max((f['last'] for _, f in diffs if f['last']), default=None),
                        'est': e, 'est_key': key if e else None, 'est_source': src if e else None, 'score': e.get('score')})
        return out

    # ---- 今回のプレイリスト ----
    # 中身（payload）: {'items': [{song: 曲の番号, why: 入った訳, n: 選んだ順, at: 入れた時刻, best: {取り先: [精度, 日時]}（その時の自己ベスト）,
    # unknown: true（ランク外の曲の記録を、その時まだ聞いていなかった＝best が空でも「自己ベストが無い」とは限らない）}]
    # （並び＝書き出す順）, 'skipped': [「今回は外す」にした曲の番号（作り直すまでは戻さない）]}
    # 難易度を決めない曲は best・unknown の代わりに bests: {難易度（_name）: best と同じ物。入れた時に記録が分かっていた難易度だけ}
    def _current(self, row):
        """今回のプレイリスト。難易度を決めないリストでは、曲の番号を今のまとめ方（_groups）の番号に読み替え、同じ曲は1つにする（難易度を決めていた時に
        作った物を、作り直さずに出せるように。その時の自己ベストは、入っていた難易度の分だけが分かっている）"""
        cur = self._read_current(row['id'])
        if cur is None or row['diffs'] != 'song':
            return cur
        rows = {r['song_id']: r for r in self.store.q('SELECT song_id, hash, mode, difficulty FROM practice_songs WHERE list_id=? ORDER BY song_id', (row['id'],))}
        first = {}
        for i, r in rows.items():
            first.setdefault(r['hash'], i)
        unit = lambda i: first[rows[i]['hash']] if i in rows else i
        items = {}
        for x in cur['items']:
            r = rows.get(x['song'])
            if 'bests' not in x:
                known = r and r['difficulty'] and not x.get('unknown')
                x = {**{k: v for k, v in x.items() if k not in ('best', 'unknown')}, 'bests': {_name(_key(r)): x.get('best') or {}} if known else {}}
            items.setdefault(unit(x['song']), {**x, 'song': unit(x['song'])})
        return {**cur, 'items': list(items.values()), 'skipped': list(dict.fromkeys(unit(i) for i in cur['skipped']))}

    def _read_current(self, list_id):
        r = self.store.q1('SELECT made_at, payload FROM practice_current WHERE list_id=?', (list_id,))
        try:
            d = json.loads(r['payload']) if r else None
        except ValueError:
            d = None
        if not isinstance(d, dict) or not isinstance(d.get('items'), list) or not isinstance(d.get('skipped'), list):
            return None   # まだ無い・壊れている: 作り直す
        return {'made_at': r['made_at'], 'items': d['items'], 'skipped': d['skipped']}

    def _store_current(self, list_id, made_at, items, skipped):
        with self.store.tx() as st:
            st.conn.execute('INSERT OR REPLACE INTO practice_current(list_id, made_at, payload) VALUES(?,?,?)',
                            (list_id, made_at, json.dumps({'items': items, 'skipped': skipped}, ensure_ascii=False)))

    @staticmethod
    def _item(s, why, n, now):
        if s['whole']:
            return {'song': s['id'], 'why': why, 'n': n, 'at': now, 'bests': {_name(k): _bests(f) for k, f in s['diffs'] if _bests(f) or not _unasked(f)}}
        f = s['diffs'][0][1]
        best = _bests(f)
        return {'song': s['id'], 'why': why, 'n': n, 'at': now, 'best': best, **({'unknown': True} if not best and _unasked(f) else {})}

    def rebuild(self, list_id, now=None):
        """今回のプレイリストを今のデータで作り直す（並びは基本の並びに戻る）"""
        with self._lock:
            self._rebuild(self.get(list_id), now)

    def _rebuild(self, row, now=None):
        now = int(now or _time.time())
        songs = self._songs(row)
        n = max(row['size'], sum(1 for s in songs if s['always']))
        items = [self._item(s, why, i, now) for i, (s, why) in enumerate(rank(songs, row['pick'], row['size'], row['diffs'] == 'one')[:n])]
        self._store_current(row['id'], now, items, [])

    def _refill(self, row, now=None, cur=None):
        """集めた曲・印が変わった後に、今回のプレイリストを合わせる: 集めた曲から外した曲を抜き、「毎回必ず入れる」の曲を入れ、空いた分だけを
        選び方の順で足す（「今回は外す」にした曲は除く）。ほかの曲・手で並べた順・作った時刻はそのまま。難易度が「1曲に1つ」なら、もう入っている
        曲の違う難易度は足さず、「毎回必ず入れる」の曲の、印の無い難易度は抜く"""
        now = int(now or _time.time())
        cur = cur or self._current(row)
        if cur is None:
            return self._rebuild(row, now)
        songs = self._songs(row)
        by = {s['id']: s for s in songs}
        items = [x for x in cur['items'] if x['song'] in by]
        skipped = [i for i in cur['skipped'] if i in by]
        manual = items != _base_order(items)
        one, free = row['diffs'] == 'one', [s for s in songs if s['id'] not in skipped]
        order = rank(free, row['pick'], row['size'], one)
        if one:
            marked = {s['hash'] for s in songs if s['always']}
            items = [x for x in items if by[x['song']]['always'] or by[x['song']]['hash'] not in marked]
        have = {x['song'] for x in items}
        must = [(s, why) for s, why in order if why == 'always' and s['id'] not in have]
        size = max(row['size'], sum(1 for _, why in order if why == 'always'))
        over = len(items) + len(must) - size
        if must and over > 0:   # 満杯: 選び方の順で一番後ろの曲から抜く（「毎回必ず入れる」の曲は抜かない）
            pos = {s['id']: i for i, (s, _) in enumerate(rank(free, row['pick'], row['size']))}
            worst = sorted((x['song'] for x in items if not by[x['song']]['always']), key=lambda i: -pos.get(i, len(pos)))[:over]
            items = [x for x in items if x['song'] not in worst]
            have -= set(worst)
        n = max((x['n'] for x in items), default=-1) + 1
        songs_in = {by[x['song']]['hash'] for x in items} if one else set()
        rest = [x for x in order if x[1] != 'always' and x[0]['id'] not in have and x[0]['hash'] not in songs_in]
        for s, why in must + rest[:max(0, size - len(items) - len(must))]:
            items.append(self._item(s, why, n, now))
            n += 1
        self._store_current(row['id'], cur['made_at'], items if manual else _base_order(items), skipped)

    def order(self, list_id, ids):
        """今回のプレイリストの並び（書き出す順）を変える。ids は今の曲の番号をちょうど1回ずつ。None なら基本の並びに戻す"""
        with self._lock:
            row = self.get(list_id)
            cur = self._current(row)
            items = cur['items'] if cur else []
            if ids is None:
                items = _base_order(items)
            else:
                by = {x['song']: x for x in items}
                if not isinstance(ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in ids) or sorted(ids) != sorted(by):
                    raise PracticeError('bad-request')
                items = [by[i] for i in ids]
            if cur:
                self._store_current(row['id'], cur['made_at'], items, cur['skipped'])

    def _ready(self, row):
        """(今回のプレイリスト, 集めた曲)。まだ作っていなければ作る"""
        if self._read_current(row['id']) is None:
            self._rebuild(row)
        cur, songs = self._current(row), self._songs(row)
        by = {s['id'] for s in songs}
        return {**cur, 'items': [x for x in cur['items'] if x['song'] in by]}, songs

    def state(self, list_id):
        """画面に出す物: リスト・今回のプレイリスト（items。曲の番号と、作った後に遊んだか）・集めた曲（songs。今のデータの値つき）"""
        with self._lock:
            row = self.get(list_id)
            cur, songs = self._ready(row)
            by, now_in = {s['id']: s for s in songs}, {x['song'] for x in cur['items']}
            one = row['diffs'] == 'one'
            fresh = {s['id'] for s, _ in rank(songs, row['pick'], row['size'], one)[:max(row['size'], sum(1 for s in songs if s['always']))]}
            out = {by[i]['hash'] if one else i for i in cur['skipped'] if i in by}   # 「今回は外す」にした曲（同じ曲は1つに数える）
            return {'list': {**row, 'gameTitle': self.game_title(row), 'madeAt': cur['made_at'], 'skipped': len(out),
                             'manualOrder': cur['items'] != _base_order(cur['items']),
                             # 今のデータで作り直すと新しく入る曲の数（「今回は外す」にした曲は数えない。画面の「作り直すと n 曲入れ替わります」）
                             'changes': len(fresh - now_in - set(cur['skipped']))},
                    'items': [{'song': x['song'], 'why': x['why'], **_result(x, by[x['song']])} for x in cur['items']],
                    'songs': [_song_view(s) for s in songs], 'lastExport': self._last_export(row, cur['items'], by)}

    @staticmethod
    def game_title(row):
        """ゲームの中の名前（頭に [MY] の印）"""
        return sources.game_title(row['title'] or row['name'], sources.MY)

    # ---- 出力 ----
    def export(self, list_id):
        """書き出す物 (リスト, 曲＝bplist.build に渡す形で書き出す順, 記録の中身)。難易度を決めない曲は、モードと難易度が空。曲が無ければ nothing-to-export"""
        with self._lock:
            row = self.get(list_id)
            cur, songs = self._ready(row)
            by = {s['id']: s for s in songs}
            rows = [(x, by[x['song']]) for x in cur['items']]
        if not rows:
            raise PracticeError('nothing-to-export')
        items = [{'hash': s['hash'], 'mode': '' if s['whole'] else s['row']['mode'], 'difficulty': '' if s['whole'] else s['row']['difficulty'],
                  'song': s['row']['song_name'], 'mapper': s['row']['mapper']} for _, s in rows]
        # 記録: 出した曲と、その時の自己ベスト・推定（後で「この出力からどれだけ伸びたか」を出せるように）。自己ベストは今回のプレイリストと同じ形で、
        # 難易度を決めない曲は、分かっている難易度の全部（bests。後からは取り直せない）。estDiff は推定がどの難易度の物か
        bests = [{k: v for k, v in self._item(s, '', 0, 0).items() if k in ('best', 'bests', 'unknown')} for _, s in rows]
        rec = {'name': row['name'], 'title': row['title'], 'size': row['size'], 'pick': row['pick'], 'diffs': row['diffs'], 'madeAt': cur['made_at'],
               'items': [{**it, 'why': x['why'], **b, 'estAcc': s['est'].get('est_acc'), 'gain': s['est'].get('gain'), 'estSource': s['est_source'],
                          **({'estDiff': _name(s['est_key']) if s['est_key'] else None} if s['whole'] else {})} for it, b, (x, s) in zip(items, bests, rows)]}
        return row, items, rec

    def record(self, list_id, rec, method, path, now=None):
        """出力の記録（practice_exports）。method は write / oneclick / file"""
        with self.store.tx() as st:
            st.conn.execute('INSERT INTO practice_exports(list_id, exported_at, method, path, payload) VALUES(?,?,?,?,?)',
                            (list_id, int(now or _time.time()), method, path, json.dumps(rec, ensure_ascii=False)))

    def _exported(self, list_id):
        """(最後の出力の記録, 出した曲の鍵の集合)。まだ出力していなければ (None, 空)"""
        e = self.store.q1('SELECT * FROM practice_exports WHERE list_id=? ORDER BY exported_at DESC, export_id DESC LIMIT 1', (list_id,))
        try:
            return e, {(x['hash'], x['mode'], x['difficulty']) for x in json.loads(e['payload'])['items']} if e else set()
        except (ValueError, TypeError, KeyError):
            return e, set()

    def _last_export(self, row, items, by):
        """最後の出力 {at, method, app（ワンクリックで渡したアプリ）, changed（その後に変わった曲の数。0 なら今と同じ曲）}。無ければ None。
        難易度を決めないリストでは曲（hash）だけで比べる（難易度を決めていた時の出力とも）"""
        e, old = self._exported(row['id'])
        if not e:
            return None
        new = {(s['hash'], '', '') if s['whole'] else _key(s['row']) for s in (by[x['song']] for x in items)}
        if row['diffs'] == 'song':
            old = {(k[0], '', '') for k in old}
        return {'at': e['exported_at'], 'method': e['method'], 'app': (e['path'] or '').split(':')[0] if e['method'] == 'oneclick' else None,
                'changed': max(len(old - new), len(new - old))}


def _miss(s):
    """スコアの行のミスの数（分からなければ None）"""
    return (s['missed_notes'] or 0) + (s['bad_cuts'] or 0) if s['missed_notes'] is not None or s['bad_cuts'] is not None else None


def _key(r):
    """practice_songs・practice_scores の行 → 譜面の鍵（sources.song_key と同じ形）"""
    return r['hash'], r['mode'], r['difficulty']


def _name(key):
    """譜面の鍵 → 1曲の中の難易度の名前（今回のプレイリストと出力の記録の bests の鍵。例 'Standard/ExpertPlus'）"""
    return '%s/%s' % (key[1], key[2])


def _by_song(by_key, hashes=None):
    """{譜面の鍵: 値} → {hash: [(鍵, 値)]}（難しい順＝sources.diff_order）。hashes があれば、その曲だけ"""
    out = {}
    for k, v in by_key.items():
        if hashes is None or k[0] in hashes:
            out.setdefault(k[0], []).append((k, v))
    for xs in out.values():
        xs.sort(key=lambda x: sources.diff_order(x[0][1:]))
    return out


def _bests(facts):
    """取り先 → [自己ベストの精度, 日時]（自己ベストのある取り先だけ）"""
    return {src: [facts[src]['acc'], facts[src]['time']] for src in sources.SOURCES if src in facts and facts[src]['acc'] is not None}


def _latest(diffs):
    """[(鍵, facts の値)] の中で、一番最近遊んだ難易度（同じなら難しい方）"""
    return max(diffs, key=lambda x: x[1]['last'] or 0)


def _is_ranked(facts):
    return any(src in facts and facts[src]['ranked'] for src in sources.SOURCES)


def star_range(diffs):
    """難易度を決めない曲の★の幅: [(鍵, facts の値)] → {stars: 一番上, starsMin: 一番下, source: 'bl'（ScoreSaber だけなら 'ss'）, starList: ランクの
    難易度ごとの [{mode, difficulty, stars, source}]}。難易度ごとに BeatLeader の★、BeatLeader でランクでなければ ScoreSaber の★。ランクの難易度が
    無ければ、どれも None・空"""
    xs = []
    for k, f in diffs:
        for src in sources.SOURCES:
            if src in f and f[src]['stars'] is not None:
                xs.append({'mode': k[1], 'difficulty': k[2], 'stars': f[src]['stars'], 'source': src})
                break
    if not xs:
        return {'stars': None, 'starsMin': None, 'source': None, 'starList': []}
    stars = [x['stars'] for x in xs]
    return {'stars': max(stars), 'starsMin': min(stars), 'source': sources.BL if any(x['source'] == sources.BL for x in xs) else sources.SS, 'starList': xs}


def _unasked(facts):
    """どちらの取り先でもランクでなく、BeatLeader に記録を聞いてもいない曲か（遊んだ事があるか分からない）"""
    return facts['checked'] is None and not _is_ranked(facts)


def _result(item, s):
    """今回のプレイリストに入れた後に遊んだか（_result_of）。難易度を決めない曲は、難易度ごとに見て一番目立つ物（伸びた → 初クリア → 自己ベスト → 遊んだ。
    同じなら伸びの大きい方）を、どの難易度か（markDiff）を付けて出す。入れた時に記録を知らなかった難易度は、前の自己ベストが分からない"""
    if not s['whole']:
        return _result_of(item, s['diffs'][0][1])
    got = []
    for k, f in s['diffs']:
        was = (item.get('bests') or {}).get(_name(k))
        got.append((_result_of({'at': item['at'], 'best': was, **({'unknown': True} if was is None else {})}, f), k))
    rank_ = {'improved': 3, 'firstClear': 2, 'newBest': 1}
    r, k = max(got, key=lambda x: (rank_.get(x[0]['mark'], 0), x[0]['diff'] or 0), default=({'mark': None, 'diff': None}, None))
    if r['mark'] in rank_:
        return {**r, 'markDiff': {'mode': k[1], 'difficulty': k[2]}}
    return {'mark': 'played' if (s['last'] or 0) > item['at'] else None, 'diff': None}


def _result_of(item, facts):
    """今回のプレイリストに入れた後に遊んだか: mark は improved（自己ベストが伸びた。diff に伸びた精度）・firstClear（入れた時に無かった
    自己ベストができた）・newBest（自己ベストを出した。入れた時の自己ベストを知らないので、伸びたのか初クリアなのか分からない）・
    played（遊んだが伸びていない）・None（まだ）。ScoreSaber だけでランクの曲は、自己ベストを出した時しか分からない"""
    old = item.get('best') or {}
    mark = 'played' if (facts['last'] or 0) > item['at'] else None
    for src in sources.SOURCES:
        f = facts.get(src)
        if not f or f['acc'] is None or (f['time'] or 0) <= item['at']:
            continue
        if src in old:
            return {'mark': 'improved', 'diff': f['acc'] - (old[src][0] or 0)}
        if not old:
            mark = 'newBest' if item.get('unknown') else 'firstClear'
    return {'mark': mark, 'diff': None}


def _song_view(s):
    """集めた曲 → 画面に出す形。★は BeatLeader を先に、ランクでなければ ScoreSaber の物（source がどちらか。どちらのランクでもなければ null）。
    ranked はどちらかのランクの曲か、unasked はランク外で、記録を BeatLeader にまだ聞いていない（遊んだ事があるか分からない）曲か。
    自己ベストは BeatLeader を先に、無ければ ScoreSaber の物（bestSource）。難易度を決めない曲は _whole_view"""
    if s['whole']:
        return _whole_view(s)
    r, f = s['row'], s['diffs'][0][1]
    have = [src for src in sources.SOURCES if src in f]
    main = next((src for src in have if f[src]['ranked']), have[0] if have else None)
    best = next((src for src in have if f[src]['acc'] is not None), None)
    m, b, e = f.get(main) or {}, f.get(best) or {}, s['est']
    return {'song': s['id'], 'hash': r['hash'], 'mode': r['mode'], 'difficulty': r['difficulty'], 'name': r['song_name'], 'mapper': r['mapper'],
            'duration': r['duration'], 'notes': r['notes'], 'nps': r['nps'], 'njs': r['njs'], 'bpm': r['bpm'], 'always': s['always'],
            'source': main, 'id': m.get('lid'), 'stars': m.get('stars'), 'ranked': bool(m.get('ranked')), 'unasked': _unasked(f), 'last': s['last'],
            'bestSource': best, 'best': b.get('acc'), 'bestAt': b.get('time'), 'mods': b.get('mods'), 'fc': b.get('fc'), 'miss': b.get('miss'),
            'est': e.get('est_acc'), 'gain': e.get('gain'), 'pUp': e.get('p_up'), 'estSource': s['est_source']}


def _whole_view(s):
    """難易度を決めない曲 → 画面に出す形（_song_view と同じ項目。whole: true）。★は幅（star_range）、自己ベストは自己ベストのある難易度のうち一番最近遊んだ
    物（bestDiff がどれか）、推定は一番伸びそうな難易度の物（estDiff）、遊んだ日はどの難易度でも一番新しい日。ノーツ数などは難易度ごとに違うので出さない。
    unasked は、ランク外で、記録をまだ聞いていない難易度がある（どの難易度も分からない時も）"""
    r, e, diff = s['row'], s['est'], lambda k: {'mode': k[1], 'difficulty': k[2]} if k else None
    played = [x for x in s['diffs'] if _bests(x[1])]
    key, f = _latest(played) if played else (None, {})
    src = next((src for src in sources.SOURCES if src in _bests(f)), None) if played else None
    b, stars, ranked = f.get(src) or {}, star_range(s['diffs']), any(_is_ranked(f) for _, f in s['diffs'])
    return {'song': s['id'], 'whole': True, 'hash': r['hash'], 'mode': '', 'difficulty': '', 'name': r['song_name'], 'mapper': r['mapper'],
            'duration': r['duration'], **_PER_DIFF, 'bpm': r['bpm'], 'always': s['always'], 'id': None, **stars, 'ranked': ranked,
            'unasked': not ranked and (not s['diffs'] or any(_unasked(f) for _, f in s['diffs'])), 'last': s['last'],
            'bestSource': src, 'bestDiff': diff(key), 'best': b.get('acc'), 'bestAt': b.get('time'), 'mods': b.get('mods'), 'fc': b.get('fc'), 'miss': b.get('miss'),
            'est': e.get('est_acc'), 'gain': e.get('gain'), 'estDiff': diff(s['est_key']), 'pUp': e.get('p_up'), 'estSource': s['est_source']}
