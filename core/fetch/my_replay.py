# 画面で押した曲の「自分のリプレイ」を、BeatLeader・ScoreSaber のページで見られるかを調べる（2026-12-16。docs/開発メモ/組み立てとおすすめの画面.md の
# 「自分のリプレイのページ」）。JD を読む core/fetch/replay.py（リプレイのファイルの頭）とは別の物。
#  - 曲は取り先をまたぐ鍵（sources.song_key＝hash・モード・難易度）で結び付ける。手元の DB にあるのはランクの譜面の自分のスコアだけなので、
#    片方だけでランクの曲は、もう片方の API に1曲だけ聞く（beatleader.my_score・scoresaber.my_score）
#  - BeatLeader: 手元にスコアの ID があれば聞かない（ランク外の曲は、課題曲リストの記録 practice_scores にあればそれを使う）
#  - 課題曲リストの曲は、手元に譜面が無い（ランク外の）ことがあるので、譜面の ID でなく曲の鍵で聞く（find_any・page_any。難易度を決めない曲は、
#    調べる難易度の並び＝Practice.replay_keys）
#  - ScoreSaber: 古いスコアのリプレイは残っていない物が多く、後から消えることもあるので、いつも聞く（DB には残さない）
#  - 答えはメモリにためる。取得でデータが変わった・プレイヤーを替えた時に捨てる（_mark）。確かめられなかった答えはためない
#  - 通信は取得（Refresher）とは別の口（http.py の quick。やり直さない・短い時間切れ）で、取得の最中でも使える
import logging, re, threading
from collections import namedtuple

from .. import sources
from . import beatleader as bl, scoresaber as ss
from .http import NetError

log = logging.getLogger('bln.myreplay')

# state: ok（見られる）／none（自己ベストが無い）／gone（スコアはあるがリプレイが残っていない。ScoreSaber だけ）／unknown（確かめられなかった）。
# sure: 確かめた答えか（False＝通信の失敗。手元にスコアの ID があれば state は ok にして、開いてみられるようにする）
Found = namedtuple('Found', 'state score_id sure')
HASH = re.compile(r'[0-9a-f]{40}')
PAGES = {sources.BL: bl.replay_url, sources.SS: ss.replay_url}


class MyReplays:
    def __init__(self, settings, stores, clients):
        """settings: 設定（Settings）を返す関数。stores: 取り先 → その DB を返す関数（無ければ None）。clients: 取り先 → 通信の口（quick）を作る関数
        （初めて聞く時に1つ作って使い回す）"""
        self.settings, self.stores, self.clients = settings, stores, clients
        self._lock = threading.Lock()
        self._made = {}      # 取り先 → 通信の口
        self._seen = {}      # (聞く取り先, 曲の鍵) → Found
        self._stamp = None   # ためた答えのデータの印（_mark）

    def find(self, source, lid, to):
        """source の DB の譜面 lid の曲の、取り先 to での自分のリプレイ → Found。譜面が無い・to のプレイヤーを選んでいない時は ValueError"""
        return self.find_song(self._song(source, lid), to, lid if to == source else None)

    def find_song(self, key, to, lid=None):
        """曲の鍵 key の、取り先 to での自分のリプレイ → Found。lid は to の譜面の ID（分かる時。同じ曲の譜面が2つ以上ある時に選ぶため）"""
        pid = self._player(to)
        mine = self._local(to, key, pid, lid)
        if mine and to == sources.BL:
            return Found('ok', mine, True)
        stamp = self._fresh()
        with self._lock:
            got = self._seen.get((to, key))
        if got is not None:
            return got
        try:
            got = self._ask(to, key, pid)
        except NetError as e:
            log.info('my replay %s %s: %s', to, key[0], e.code)
            return Found('ok', mine, False) if mine else Found('unknown', None, False)
        with self._lock:
            if self._stamp == stamp:   # 聞いている間にデータが変わっていたら残さない
                self._seen[(to, key)] = got
        return got

    def page(self, source, lid, to):
        """開くページの URL（Found と一緒に返す。開ける物が無ければ URL は None）。ためた答えか手元のスコアの ID があれば、もう聞かない"""
        return self.page_song(self._song(source, lid), to, lid if to == source else None)

    def page_song(self, key, to, lid=None):
        pid = self._player(to)
        self._fresh()
        with self._lock:
            got = self._seen.get((to, key))
        if got is None:
            mine = self._local(to, key, pid, lid)
            got = Found('ok', mine, False) if mine else self.find_song(key, to, lid)
        return (PAGES[to](got.score_id) if got.state == 'ok' else None), got

    def find_any(self, keys, to):
        """曲の鍵の並び（難易度を決めない課題曲の、調べる難易度。前から順に）の中で、見られる自分のリプレイ → Found。見られる物があればそこまで。確かめられ
        なければ、残りは調べない（通信の失敗を難易度の数だけ待たない）。どれも無ければ none（スコアだけある物があれば gone）"""
        self._player(to)
        out = Found('none', None, True)
        for key in keys:
            got = self.find_song(key, to)
            if got.state == 'ok' or got.state == 'unknown':
                return got
            out = got if got.state == 'gone' else out
        return out

    def page_any(self, keys, to):
        """page_song を、見られる物が見つかるまで前から順に"""
        self._player(to)
        out = None, Found('none', None, True)
        for key in keys:
            url, got = self.page_song(key, to)
            if url or got.state == 'unknown':
                return url, got
            out = (url, got) if got.state == 'gone' else out
        return out

    # ---- 中身 ----
    def _player(self, to):
        pid = sources.player_of(self.settings().values(), to)
        if not pid:
            raise ValueError('no player of %s' % to)
        return pid

    def _song(self, source, lid):
        st = self.stores[source]()
        r = st.q1('SELECT hash, mode, difficulty FROM leaderboards WHERE leaderboard_id=?', (lid,)) if st is not None else None
        if r is None:
            raise ValueError('unknown leaderboard')
        return sources.song_key(r['hash'], r['mode'], r['difficulty'])

    def _local(self, to, key, pid, lid):
        """手元の DB の自分のスコアの ID（無ければ None）。同じ曲の譜面の ID が2つ以上ある時は、押した譜面（lid）・新しいスコアの順"""
        st = self.stores[to]()
        if st is None:
            return None
        ids = sources.same_song_ids(st, key) if key[0] else []   # hash の分からない譜面どうしを同じ曲にしない
        if lid is not None and lid not in ids:
            ids.append(lid)
        rows = st.q('SELECT leaderboard_id, score_id, timeset FROM scores WHERE player_id=? AND score_id>0 AND leaderboard_id IN (%s)'
                    % ','.join('?' * len(ids)), (pid, *ids)) if ids else []
        if to == sources.BL:   # 課題曲リストのランク外の曲（取得の時に聞いた記録）
            rows += st.q('SELECT NULL AS leaderboard_id, score_id, timeset FROM practice_scores WHERE player_id=? AND hash=? AND mode=? AND difficulty=? '
                         'AND score_id>0', (pid, *key))
        best = max(rows, key=lambda r: (lid is not None and r['leaderboard_id'] == lid, r['timeset'] or 0), default=None)
        return best['score_id'] if best else None

    def _ask(self, to, key, pid):
        h, mode, diff = key
        if not HASH.fullmatch(h) or not mode or not diff:
            raise NetError('bad-json', 'song %r' % (key,))
        with self._lock:
            c = self._made.get(to)
            if c is None:
                c = self._made[to] = self.clients[to]()
        if to == sources.BL:
            sid = bl.my_score(c, pid, h, mode, diff)
            return Found('ok', sid, True) if sid else Found('none', None, True)
        got = ss.my_score(c, pid, h, mode, diff)
        if got is None:
            return Found('none', None, True)
        return Found('ok' if got[1] else 'gone', got[0], True)

    def _mark(self):
        """データの印: 両方のプレイヤーと、両方の DB の取得の時刻（estimate/engine.py の印と同じ考え）・ランク外の曲の記録を聞いた時刻"""
        v = self.settings().values()
        out = [sources.player_of(v, s) for s in sources.SOURCES]
        for s in sources.SOURCES:
            st = self.stores[s]()
            out += [st.meta(k) if st is not None else None for k in ('last_run_at', 'self_scores_synced_at')]
        out.append(self.stores[sources.BL]().q1('SELECT MAX(checked_at) AS t FROM practice_scores')['t'])
        return tuple(out)

    def _fresh(self):
        """今のデータの印。前と違えば、ためた答えを捨てる"""
        m = self._mark()
        with self._lock:
            if m != self._stamp:
                self._seen.clear()
                self._stamp = m
        return m
