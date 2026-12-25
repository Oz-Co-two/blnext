# ScoreSaber の取得（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。BeatLeader の取得（refresh.py の Refresher）が、
# 設定の ss_player_id がある時だけ、自分のプロフィールが取れた後に別のスレッドで始めて並べて取る（画面の「更新」1回・起動時の自動の取得も同じ）。
# ScoreSaber で失敗しても BeatLeader の結果は残す（Refresher が警告 ss にする）。保存は ScoreSaber の DB（data/blnext-ss.db。表の形は同じ）だけ。
# 流れは BeatLeader と同じ順: 自分 → 国内ランキング（自分の上下のページ）→ 順位の推移 → ランク譜面（全曲データで変化を確かめ、変わった時だけ）
#   → 自分のスコア → 振り返り（review.update）→ 新しいランク譜面の比較対象のスコア（_fill_new_maps）→ 比較対象のスコア
#   （BeatLeader と同じ model.pick_pool・同じ範囲と人数の設定）→ 譜面ごとの PP の曲線（_fetch_curves）
#  - 枠（realm）: ScoreSaber は★・PP・順位を枠ごとに持ち、見るのは PPv3（scoresaber.REALM）だけ。前の枠のデータがある DB は、最初の取得で
#    1回だけ入れ替える（old_realm・_switch。2026-12-20 に利用者と決めた。それからの取得で全部取り直す）。前の枠の値と PPv3 の値を、足し引きも
#    比べもしない。★の範囲とリストの入れ直しは、取得が終わった後に serve.py（ss_realm_followup）
#  - 1人分・1段階ごとに保存する（途中でやめても残る）。取得の回は ScoreSaber の DB の player_snapshots.run_at（BeatLeader とは別に数える）
#  - ScoreSaber には挑戦の記録・統計の公開の設定・FC の精度・acc/pass/tech のレーティングが無いので取らない（リプレイは ScoreSaber のページで見るだけ＝my_replay.py。JD は読まない）
#  - ランク譜面: 増えた・外れた譜面は、全曲データとの違いが変わったら、変わった曲だけ1曲ずつ取って直す（_fetch_songs）。曲が多い・取れない時・初回・
#    30日ごとは一覧を全部。全曲データの ScoreSaber の★は前の枠の物なので見ず、★の付け直しは新しいランク譜面（★の帯ごと）と自分の PP の上位の
#    譜面の★で、全曲データに載らない増減はランク譜面の数で気づく（_watch・_gap）
#  - 自分のスコア: 初回（とプレイヤーを変えた時・譜面の★が変わった時・ランク譜面が増えた時）は PP の高い順に全部（ランクの物だけ残す）、2回目からは
#    前回より後のスコアだけ（API の from。BeatLeader の lastTryTime と違い、ScoreSaber には自己ベストを伸ばした時のスコアしか無い）
#  - 比較対象: 取っていない人は全部、ランクのスコアが変わった（総ランクスコアが変わった）人は前回より後の分だけ取り足す。
#    精度は★に依らないので、譜面の★が変わっても取り直さない（スコアの★は譜面の一覧から入れ直す＝_sync_stars）。
#    ランクになる前に遊んでいたスコアは取り足しでは入らないので、新しくランクになった譜面ごとに国内の人のスコアを取って埋める（_fill_new_maps）
import json, logging, math, statistics, time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from . import scoresaber as ss, song_details as sd
from .http import Cancelled, NetError, MAX_CONCURRENCY
from .. import review
from ..estimate import sspp
from ..estimate.assemble import auto_star_ranges
from ..estimate.model import pick_pool
from ..settings import difficulty_of
from ..store.db import now

log = logging.getLogger('bln.ss')

MAPS_INTERVAL = 20 * 3600       # refresh.py と同じ（全曲データで確かめるのは1日1回まで）
MAPS_FALLBACK = 7 * 86400       # 同じ（全曲データが取れない・古い間の間隔）
# 変化が無くても一覧を全部取る間隔（BeatLeader と同じ）。全曲データには PPv3 の★が無く、_watch が見るページに無い譜面だけの★の付け直しは
# 分からないため（PPv3 の前は、★も全曲データで分かったので 90日だった）
MAPS_MAX_AGE = 30 * 86400
# _watch が新しい譜面の★を見る帯（★の下限, 上限）。帯ごとに1ページ。★の付け直しは新しい譜面に多く（古い譜面だけのページでは変化が無いことがある）、
# 絞らないと新しい譜面は★11 以上ばかりなので、低い帯も分けて見る。最初は必ず絞らない物（ランク譜面の数をその応答から読む）
WATCH_STARS = ((None, None), (None, 7), (7, 10))
TRY_MARGIN = 3600               # 前回より後のスコアを取る時の重なり（秒）
MAX_PAGES = 200
MISMATCH_TOL, MISMATCH_SHARE, MISMATCH_MIN_COMPARED = 0.5, 0.1, 10   # refresh.py と同じ（式と API の PP のずれの見張り）
STARS_CHANGED = 0.001           # ★が変わったと見る差
CURVE_ACC = 0.96                # 譜面の曲線を取るのは、自分の自己ベストがこの精度以上の譜面（曲線が譜面で大きく違うのは 95% より上だけ）
CURVE_MAX = 100                 # 1回の取得で取る曲線の数（残りは次の取得で）
# 前の枠の★ → 新しい★の対応（star_table）: 0.5 刻みの節ごとに、前の★が STAR_NEAR 以内の譜面（STAR_MIN 以上ある節だけ）の新しい★の中央値
STAR_STEP, STAR_NEAR, STAR_MIN = 0.5, 0.25, 5
AUTO_RANGE_TOL = 0.3            # セットの★の範囲が、自動で入れた物のままと見る差（入れた後に自己ベストが増えて、少しずれる）
REALM_TABLES = ('leaderboards', 'scores', 'score_history', 'player_snapshots', 'self_history')   # 枠ごとの値が入る表
# 切り替えで消す meta（取り直す印・前の枠の一覧と比べた物。last_run_at は、取り直しが最後まで済むまで「取れていない」にするため）
REALM_META = ('self_scores_synced_at', 'last_run_at', 'prev_run_at', 'ranking_at', 'maps_checked_at', 'maps_diff', 'maps_diff_sig', 'maps_gap',
              'song_details_etag', 'new_maps')


def _day(ts):
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


def old_realm(st):
    """ScoreSaber の DB が、前の枠（PPv3 の前）のデータのままか。まだ何も取っていない DB は違う"""
    return st.meta('realm') != str(ss.REALM) and any(st.q1('SELECT 1 AS x FROM %s LIMIT 1' % t) for t in REALM_TABLES)


def star_table(pairs):
    """同じ譜面の (前の枠の★, 新しい★) の並び → 対応 [[前の★, 新しい★]]（どちらも小さい順）。譜面が少なすぎれば空"""
    out, i = [], 1
    while i * STAR_STEP <= 20:
        s = i * STAR_STEP
        near = [b for a, b in pairs if abs(a - s) <= STAR_NEAR]
        if len(near) >= STAR_MIN:
            out.append([s, round(max([statistics.median(near)] + [v for _, v in out[-1:]]), 3)])
        i += 1
    return out


def new_star(table, x):
    """前の枠の★ x（★の範囲の端）→ 新しい★（star_table の節の間は直線。下の外は比・上の外は差を保つ）。0（自動・無し）は 0 のまま"""
    if not x or not table:
        return x
    (s0, v0), (s1, v1) = table[0], table[-1]
    if x <= s0:
        return x * v0 / s0
    if x >= s1:
        return v1 + (x - s1)
    (a, va), (b, vb) = next((p, q) for p, q in zip(table, table[1:]) if p[0] <= x <= q[0])
    return va + (x - a) / (b - a) * (vb - va)


class SSRefresh:
    """owner は Refresher（進み具合・警告・知らせを書く）。shared() は BeatLeader の取得がこの回に取っている全曲データを待って返す関数
    （(Parsed, ETag)。使えなければ None＝ここで取る）。BeatLeader の取得と同時に動くので、BeatLeader の DB には触らない"""
    def __init__(self, owner, store, client, settings, shared=None):
        self.o, self.store, self.c, self.settings, self.shared = owner, store, client, settings, shared
        self.pid = None

    # ---- 進み具合（Refresher が BeatLeader の分とは別に持つ） ----
    def _phase(self, name, total=0):
        self.o._ss_phase(name, total)

    def _progress(self, **kw):
        self.o._ss_progress(**kw)

    def _each(self, fn, items, code):
        """items を fn に渡して同時に MAX_CONCURRENCY 本まで動かし、終わった数を進み具合に出す。通信の失敗は警告（code）にして先へ進み、中止は
        残りを始めずに止める。返り値は、うまくいった (item, 結果) の並び"""
        out = []
        with ThreadPoolExecutor(max_workers=MAX_CONCURRENCY) as ex:
            futs = [(x, ex.submit(fn, x)) for x in items]
            for i, (x, f) in enumerate(futs):
                try:
                    out.append((x, f.result()))
                except Cancelled:
                    for _, g in futs:
                        g.cancel()
                    raise
                except NetError as e:
                    self.o._warn(code, e.code)
                self._progress(done=i + 1)
        return out

    def run(self):
        s = self.settings.values()
        pid = self.pid = s['ss_player_id']
        st, c = self.store, self.c
        run_at = max(now(), int(st.meta('last_run_started') or 0) + 1)
        st.set_meta('last_run_started', run_at)

        # 1. 自分
        self._phase('ssSelf')
        try:
            me = ss.player(c, pid)
        except NetError as e:
            if e.code == 'http-404':
                self.o._warn('ss-player-not-found', pid)
                return
            raise
        # 前の枠のデータがあれば入れ替える。PPv3 の一覧が全部そろってから、自分の値と一緒に1つのトランザクションで（途中でやめても・失敗しても、
        # 前の枠と PPv3 が混ざった DB を作らない。一覧がそろわなければ何も変えず、次の取得でやり直す）
        maps = None
        if old_realm(st):
            maps = self._list_maps()
            if maps is None or not maps[1]:
                return
        if st.meta('last_run_player') not in (None, pid):
            st.set_meta('self_scores_synced_at', None)   # 人を変えた: 前の人の「前回」から取り足さない
        with st.tx():
            if maps is not None:
                self._switch(maps[0], run_at)
            st.set_meta('realm', ss.REALM)
            prev_run = st.conn.execute('SELECT MAX(run_at) FROM player_snapshots WHERE player_id=?', (pid,)).fetchone()[0]
            st.upsert('players', {**me, 'seen_at': run_at, 'is_self': 1}, ['player_id'])
            st.conn.execute('INSERT OR REPLACE INTO player_snapshots(run_at, player_id, pp, rank, country_rank) VALUES(?,?,?,?,?)',
                            (run_at, pid, me['pp'], me['rank'], me['country_rank']))
            st.upsert('self_history', {'date': _day(run_at), 'pp': me['pp'], 'rank': me['rank'],
                                       'country_rank': me['country_rank'], 'source': 'run'}, ['date'])
            st.set_meta('prev_run_at', prev_run)
            st.set_meta('self_country', me['country'])
        country = me['country'] or s['country']

        # 2. 国内ランキング（自分の上下と、ScoreSaber の目標の順位の人のページ＝ホームの ScoreSaber の表示の「目標まで」。段階 3）
        from .refresh import pool_pages
        pages = pool_pages(me['country_rank'], s['pool_above'], s['pool_below'], s['ss_target_country_rank'], page_size=ss.PAGE)
        self._phase('ssRanking', len(pages))
        got_any = False
        for i, page in enumerate(pages):
            try:
                rows, _total = ss.country_page(c, country, page)
            except NetError as e:
                if isinstance(e, Cancelled):
                    raise
                self.o._warn('ss-ranking-page', '%d %s' % (page, e.code))
                continue
            got_any = True
            with st.tx():
                for r in rows:
                    st.upsert('players', {**r, 'seen_at': run_at}, ['player_id'])
                    st.conn.execute('INSERT OR REPLACE INTO player_snapshots(run_at, player_id, pp, rank, country_rank) '
                                    'VALUES(?,?,?,?,?)', (run_at, r['player_id'], r['pp'], r['rank'], r['country_rank']))
            self._progress(done=i + 1)
        if got_any or not pages:
            st.set_meta('ranking_at', run_at)

        # 3. 順位の推移（国内順位は無い。その日の起動時の値＝source 'run' の国内順位は残す）
        self._phase('ssHistory')
        try:
            hist = ss.history(c, pid)
            with st.tx():
                for h in hist:
                    d = _day(h['timestamp'])
                    if d == _day(run_at):
                        continue
                    st.upsert('self_history', {'date': d, 'pp': h['pp'], 'rank': h['rank'], 'source': 'api'}, ['date'])
        except NetError as e:
            if isinstance(e, Cancelled):
                raise
            self.o._warn('ss-history', e.code)

        # 4. ランク譜面（全曲データで変化を確かめて、変わった時だけ）。自分のスコアのある譜面の★が変わったら、自分のスコアを全部取り直す
        if self._update_maps(run_at):
            st.set_meta('self_scores_synced_at', None)

        # 5. 自分のスコアと振り返り
        self._fetch_self_scores(pid, run_at)
        review.update(st, pid, run_at)

        # 6. 新しくランクになった譜面の、比較対象のスコア（ランクになる前に遊んだ分）。7. より先にする: 7. で初めて全部取る人には要らず
        #    （ランクになった後に全部取るので入る）、残りの譜面は meta に覚えているので、どちらの途中でやめても次の取得で穴なく続けられる
        self._fill_new_maps(pid, country, s)

        # 7. 比較対象のスコア
        self._fetch_pool(pid, country, me['country_rank'], s, run_at)

        # 8. 自分の高い精度の自己ベストがある譜面の PP の曲線
        self._fetch_curves(pid)
        st.set_meta('last_run_at', run_at)
        st.set_meta('last_run_player', pid)

    # ---- 枠の切り替え（前の枠 → PPv3） ----
    def _switch(self, rows, run_at):
        """前の枠のデータを PPv3 の枠に入れ替える（rows は PPv3 のランク譜面の一覧の全部。呼ぶ側の tx の中）。
        譜面の★・スコアの★と PP を新しくし、前の枠の順位・PP・推移を消し、自分のスコアと比較対象を全部取り直す印を付ける（精度は枠で変わらないので、
        取り直す前の自己ベストもそのまま使える。PP はアプリの式で求めておき、取り直すと API の値になる）。残す物: 自己ベストの記録の精度と日時・出力の
        記録・振り返り・固定と今後出さない。保存したリストは作った時の設定を空にする（前の★と PP のリストを出さない。次に出す時に作り直す）。
        realm_at は入れ替えた時刻（それより前に出したリストの「見込み」は前の枠の PP なので、ホームに出さない＝review.py）、realm_todo は
        ★の範囲とリストの入れ直しに使う物（serve.py の ss_realm_followup）: stars＝前の★と新しい★の対応、sets＝その時の ScoreSaber のセット
        （アーカイブも）の★の範囲、auto＝そのうち、★の範囲が自動で入れた物のままのセット（_auto_sets）"""
        st, q = self.store, self.store.conn.execute
        old = {r[0]: r[1] for r in q('SELECT leaderboard_id, stars FROM leaderboards WHERE status=3 AND stars>0')}
        new = {r['leaderboard_id']: r['stars'] for r in rows}
        ss_sets = [p for p in self.settings.presets() + self.settings.presets(archived=True) if p['source'] == 'ss']
        auto = self._auto_sets(ss_sets, run_at)       # 前の★のうちに見る
        q('UPDATE leaderboards SET status=NULL, stars=NULL, pp_curve=NULL')
        for r in rows:
            self._put_map(r, run_at)
        self._sync_stars()
        for t in ('scores', 'score_history'):   # ランクでない譜面は★も PP も無し
            st.conn.executemany('UPDATE %s SET pp=? WHERE rowid=?' % t, [
                (sspp.pp(acc, new[lid]) if acc is not None and new.get(lid) else None, rowid)
                for rowid, lid, acc in q('SELECT rowid, leaderboard_id, acc FROM %s' % t).fetchall()])
        q('DELETE FROM player_snapshots')
        q('DELETE FROM self_history')
        q('UPDATE players SET pp=NULL, rank=NULL, country_rank=NULL, last_ranked_score_time=NULL, ranked_play_count=NULL, seen_at=NULL, '
          'scores_fetched_at=NULL, scores_last_ranked_time=NULL')
        q('UPDATE rec_lists SET settings=NULL')
        q('DELETE FROM meta WHERE key IN (%s)' % ','.join('?' * len(REALM_META)), REALM_META)
        sets = {p['id']: [p['values']['star_min'], p['values']['star_max']] for p in ss_sets}
        table = star_table([(v, new[k]) for k, v in old.items() if new.get(k)])
        st.set_meta('maps_fetched_at', run_at)
        st.set_meta('realm_at', run_at)
        st.set_meta('realm_todo', json.dumps({'stars': table, 'sets': sets, 'auto': auto}))
        log.info('ss switched to realm %d: %d ranked maps (%d before)', ss.REALM, len(new), len(old))

    def _auto_sets(self, presets, run_at):
        """★の範囲が、自動で入れた物（その難しさの段階の auto_star_ranges。準備の画面・取り先の切り替え）のままのセットの id。利用者が自分で決めた
        範囲を、段階の範囲で上書きしないため（前の枠の★で求めた段階の範囲と比べる。AUTO_RANGE_TOL まで）"""
        mine = self.store.q('SELECT s.leaderboard_id, s.modifiers, s.timeset, l.mode, l.stars FROM scores s JOIN leaderboards l USING(leaderboard_id) '
                            'WHERE s.player_id=? AND l.status=3 AND l.stars>0', (self.pid,))
        est = [{**r, 'kind': 'played'} for r in mine]
        model = SimpleNamespace(my_scores={r['leaderboard_id']: r for r in mine})
        out = []
        for p in presets:
            v = p['values']
            rng = (auto_star_ranges(est, model, v['modes'], run_at) or {}).get(difficulty_of(v))
            if rng and all(abs(a - b) <= AUTO_RANGE_TOL + 1e-9 for a, b in zip(rng, (v['star_min'], v['star_max']))):
                out.append(p['id'])
        return out

    # ---- ランク譜面 ----
    def _maps_check(self, run_at):
        st = self.store
        last = int(st.meta('maps_fetched_at') or 0)
        if last and run_at - int(st.meta('maps_checked_at') or 0) < MAPS_INTERVAL:
            return False, None
        return True, (st.meta('song_details_etag') if last else None)

    def _update_maps(self, run_at):
        """ランク譜面を取るかを決めて取る。1日1回、全曲データのランクの譜面の集合と手元を比べ、違いが前に取った時から変わったら、変わった曲だけ取る
        （_fetch_songs）。その後の手元が、ランク譜面の数・新しい譜面と自分の PP の上位の譜面の★（_watch）と合わない時・初回・MAPS_MAX_AGE たった時・
        全曲データが使えないまま MAPS_FALLBACK たった時・曲だけでは取れない時は一覧を全部（_fetch_maps）。この回に枠を切り替えて一覧を取った時は、比べる元を
        覚えるだけ。返り値は、自分のスコアを全部取り直すか（_save_maps）"""
        st = self.store
        last = int(st.meta('maps_fetched_at') or 0)
        due, want = self._maps_check(run_at)
        if not due:
            return False
        self._phase('ssMapsCheck')
        parsed, etag, usable = None, None, False
        as_of = int(st.meta('song_details_as_of') or 0)
        try:
            got = self.shared() if self.shared is not None else None   # BeatLeader の取得がこの回に取っている物（一番新しい。届くまで待つ）
            if got is None:
                from .refresh import _load_song_details
                bc = self.o._client   # 全曲データ（jsDelivr）は BeatLeader の取得と同じ通信の口で取る
                got = _load_song_details(bc._open, bc.user_agent, want, bc.cancel_event.is_set)
            parsed, etag = got
            if parsed is not None:
                as_of = parsed.scrape
            usable = run_at - as_of < MAPS_FALLBACK
        except sd.Unavailable as e:
            log.info('song details unavailable (ss): %s', e)
        st.set_meta('maps_checked_at', run_at)
        need = not last or run_at - last >= (MAPS_MAX_AGE if usable else MAPS_FALLBACK)
        check = bool(last) and last != run_at   # 初回は取るだけ・枠を切り替えた回は一覧を取ったばかり
        changed, complete, watch = False, True, (None, {})
        if check:
            watch = self._watch()
            if parsed is not None and usable and not need:
                songs = self._changed_songs(parsed.ss)
                if songs:
                    log.info('ss ranked maps changed: %d songs', len(songs))
                    got = self._fetch_songs(songs, run_at)
                    need = got is None
                    changed = bool(got)
            gap = self._gap(*watch)
            if gap and gap != st.meta('maps_gap'):
                log.info('ss ranked maps differ from the list: %s', gap[:200])
                need = True
        if need:
            got = self._fetch_maps(run_at)
            if got is None:
                return changed   # 取れなかった: 印を覚えないので、次に確かめた時にもう一度取る
            changed, complete = got[0] or changed, got[1]
        if check:   # 取り直しても残る食い違い。覚えておき、同じ食い違いで毎日取り直さない
            st.set_meta('maps_gap', self._gap(*watch) or None)
        if parsed is not None:
            self._apply_info(parsed.info)
            if complete:   # 一覧がそろわなかった時も覚えない（覚えると、抜けた譜面が「いつも残る違い」になり、次に全部取るまで気づかない）
                with st.tx():
                    st.set_meta('maps_diff', json.dumps(self._set_diff(parsed.ss)))
                    st.set_meta('song_details_etag', etag)
                    st.set_meta('song_details_as_of', as_of)
        return changed

    def _set_diff(self, ranked):
        """全曲データ（ScoreSaber でランクの譜面 {(ハッシュ, モード, 難易度): ★}）と手元のランク譜面の、集合の違い: [種類, ハッシュ, モード, 難易度] の
        並び。種類は new＝全曲データにだけある・gone＝手元にだけある。★は比べない（全曲データの ScoreSaber の★は、PPv3 でなく前の枠の★のまま）"""
        mine = {((r['hash'] or '').lower(), r['mode'], r['difficulty'])
                for r in self.store.q('SELECT hash, mode, difficulty FROM leaderboards WHERE status=3')}
        return [['new', *k] for k in sorted(set(ranked) - mine)] + [['gone', *k] for k in sorted(mine - set(ranked))]

    def _changed_songs(self, ranked):
        """全曲データとの今の違い（_set_diff）のうち、前に取った時（meta の maps_diff）に無かった物の曲 → ハッシュの並び。
        前にあって今は無い違いの曲は聞かない: new が消えるのは、手元に入ったか、全曲データがランクから外れたとした時（手元でもランクでない）、gone が
        消えるのは全曲データが手元と同じ譜面を載せた時で、どれも手元が合っている"""
        seen = {tuple(x) for x in self.store.meta_json('maps_diff') or []}
        return sorted({x[1] for x in self._set_diff(ranked) if tuple(x) not in seen})

    def _watch(self):
        """PPv3 の枠だけの変化に気づくために、新しいランク譜面を★の帯ごとに1ページ（WATCH_STARS）と、自分の PP の上位1ページを聞く →
        (ランク譜面の数, その譜面の {ID: ★})。全曲データには PPv3 の★が無く、載るのも遅れうるため。どれかが聞けなければ (None, {})（次に
        確かめた時に）"""
        try:
            pages = [ss.newest_ranked(self.c, lo, hi) for lo, hi in WATCH_STARS]
            got, _total = ss.scores_page(self.c, self.pid, 1, 'top')
            rows = [r for page, _n in pages for r in page] + [lb for _, lb in got if lb['status'] == 3]
            return pages[0][1], {r['leaderboard_id']: r['stars'] for r in rows}   # 数は絞らない応答の物（ほかは絞った後の数）
        except NetError as e:
            if isinstance(e, Cancelled):
                raise
            log.info('ss watch failed: %s', e.code)
            return None, {}

    def _gap(self, total, stars):
        """_watch の答えと手元のランク譜面の食い違いの印（無ければ空）"""
        mine = {r['leaderboard_id']: r['stars'] for r in self.store.q('SELECT leaderboard_id, stars FROM leaderboards WHERE status=3')}
        bad = sorted([k, mine[k], v] for k, v in stars.items() if k in mine and abs((mine[k] or 0) - (v or 0)) > STARS_CHANGED)
        return json.dumps([total, len(mine), bad]) if bad or (total is not None and total != len(mine)) else ''

    def _fetch_songs(self, songs, run_at):
        """変わった曲（ハッシュの並び）だけ1曲ずつ取って、その曲の譜面（増えた・★が変わった・ランクから外れた）を直す。返り値は _save_maps と同じ。
        一覧を全部取る方がよい時は None: 曲の数が一覧のページの数以上・無い曲（404）・通信の失敗（全部そろうまで手元は変えない）"""
        st = self.store
        if len(songs) >= math.ceil(st.q1('SELECT COUNT(*) AS n FROM leaderboards WHERE status=3')['n'] / ss.PAGE):
            return None
        self._phase('ssMaps', len(songs))
        rows, gone = [], []
        for i, h in enumerate(songs):
            try:
                got = [r for r in ss.map_leaderboards(self.c, h) if r['status'] == 3]
            except NetError as e:
                if isinstance(e, Cancelled):
                    raise
                log.info('ss map %s: %s - fetch the whole list', h, e.code)
                return None
            rows += got
            ids = {r['leaderboard_id'] for r in got}
            gone += [r['leaderboard_id'] for r in st.q('SELECT leaderboard_id FROM leaderboards WHERE status=3 AND hash=?', (h,))
                     if r['leaderboard_id'] not in ids]
            self._progress(done=i + 1)
        return self._save_maps(rows, run_at, gone)

    def _list_maps(self):
        """ランク譜面の一覧を全部取る（保存はしない）→ (leaderboards の行, 一覧がそろったか)。取れなければ警告にして None"""
        self._phase('ssMaps')
        rows, page, total = [], 1, None
        try:
            while True:
                got, n, total = ss.ranked_page(self.c, page)
                rows.extend(got)
                if total:
                    self._progress(total=math.ceil(total / ss.PAGE))
                self._progress(done=page)
                if n < ss.PAGE or page >= MAX_PAGES:
                    break
                page += 1
        except NetError as e:
            if isinstance(e, Cancelled):
                raise
            self.o._warn('ss-maps', e.code)
            return None
        # 一覧がそろっていない（取っている間にランク譜面が増えた・並びが揺れた）時は、無かった譜面を「ランクから外れた」と決めつけない
        n = len({r['leaderboard_id'] for r in rows})
        complete = bool(total) and n >= total
        if not complete:
            self.o._warn('ss-maps-incomplete', '%d/%s' % (n, total))
        return rows, complete

    def _fetch_maps(self, run_at):
        """ランク譜面の一覧を全部取って入れ替える。返り値は (_save_maps の返り値, 一覧がそろったか)。取れなければ None"""
        got = self._list_maps()
        return None if got is None else (self._save_maps(got[0], run_at, whole=got[1]), got[1])

    def _save_maps(self, rows, run_at, gone=(), whole=False):
        """取ったランク譜面の行を保存する。gone はランクから外れた譜面の ID、whole は rows がランク譜面の全部か（無かった譜面は外れた物とし、
        全部取った時刻を進める）。新しくランクになった譜面は、比較対象のスコアを埋める譜面に足す（_fill_new_maps。初めて一覧を取った時は
        除く）。返り値は、自分のスコアを全部取り直すか（自分のスコアのある譜面の★が変わった・ランク譜面が増えた）"""
        st = self.store
        with st.tx():
            old = {r['leaderboard_id']: r['stars'] for r in st.q('SELECT leaderboard_id, stars FROM leaderboards WHERE status=3')}
            mine = {r['leaderboard_id'] for r in st.q('SELECT leaderboard_id FROM scores WHERE player_id=?', (self.pid,))}
            if whole:
                st.conn.execute('UPDATE leaderboards SET status=NULL WHERE status=3')
                st.set_meta('maps_fetched_at', run_at)
            st.conn.executemany('UPDATE leaderboards SET status=NULL WHERE leaderboard_id=?', [(x,) for x in gone])
            for r in rows:
                self._put_map(r, run_at)
            self._sync_stars()
            new = {r['leaderboard_id']: r['stars'] for r in rows}
            grew = [k for k in new if k not in old] if old else []
            self._add_new_maps(grew)
        return any(k in old and v is not None and old[k] is not None and abs(old[k] - v) > STARS_CHANGED for k, v in new.items() if k in mine) or (
            bool(grew) and bool(mine))

    def _put_map(self, r, run_at=None):
        """譜面の行を入れる（呼ぶ側の tx の中）。アップロード日は全曲データの物（BeatSaver）を _apply_info が入れるので、前に入れた物を API の譜面を
        作った日時で上書きしない。★が変わった譜面の曲線は消す（曲線は★で変わる。_fetch_curves が取り直す）"""
        has = self.store.conn.execute('SELECT upload_time, stars FROM leaderboards WHERE leaderboard_id=?', (r['leaderboard_id'],)).fetchone()
        row = {k: v for k, v in r.items() if not (k == 'upload_time' and has is not None and has['upload_time'])}
        if has is not None and 'stars' in row and abs((has['stars'] or 0) - (row['stars'] or 0)) > STARS_CHANGED:
            row['pp_curve'] = None
        self.store.upsert('leaderboards', {**row, 'updated_at': run_at} if run_at else row, ['leaderboard_id'])

    def _apply_info(self, info):
        """全曲データの譜面の特徴（ノーツ数・NJS・爆弾・壁・曲の長さ・アップロード日）を ScoreSaber の譜面に入れる（1秒のノーツは ノーツ ÷ 長さ）"""
        st = self.store
        with st.tx():
            for r in st.q('SELECT leaderboard_id, hash, mode, difficulty FROM leaderboards WHERE status=3'):
                x = info.get(((r['hash'] or '').lower(), r['mode'], r['difficulty']))
                if not x:
                    continue
                nps = round(x['notes'] / x['duration'], 2) if x['notes'] and x['duration'] and x['duration'] > 1 else None
                st.conn.execute('UPDATE leaderboards SET notes=?, njs=?, bombs=?, walls=?, duration=?, nps=?, '
                                'upload_time=COALESCE(?, upload_time) WHERE leaderboard_id=?',
                                (x['notes'] or None, x['njs'], x['bombs'], x['walls'], x['duration'] if (x['duration'] or 0) > 1 else None,
                                 nps, x['upload_time'], r['leaderboard_id']))

    def _sync_stars(self):
        """スコアの★を今の譜面の★にそろえる（曲線に使うスコア＝CURVE_SKIP のモディファイアが無いランクの譜面だけ。ほかは空）。
        呼ぶ側で tx の中に入れる"""
        st = self.store
        stars = {r['leaderboard_id']: r['stars'] for r in st.conn.execute('SELECT leaderboard_id, stars FROM leaderboards WHERE status=3')}
        rows = st.conn.execute('SELECT player_id, leaderboard_id, modifiers, stars FROM scores').fetchall()
        up = []
        for r in rows:
            v = stars.get(r['leaderboard_id']) if ss.curve_ok(ss._mods(r['modifiers'])) else None
            if v != r['stars']:
                up.append((v, r['player_id'], r['leaderboard_id']))
        st.conn.executemany('UPDATE scores SET stars=? WHERE player_id=? AND leaderboard_id=?', up)

    # ---- 自分のスコア ----
    def _pages(self, pid, full, time_from, on_page=None):
        """そのプレイヤーのランクのスコアを取る。full なら PP の高い順に PP の無いスコアが出るまで、でなければ time_from より後の全部。
        返り値は (scores の行, leaderboards の行) の並び（ランクの譜面だけ）"""
        out, page = [], 1
        while True:
            got, total = ss.scores_page(self.c, pid, page, 'top' if full else 'recent', None if full else time_from)
            if on_page:
                on_page(page, total)
            out += [(r, lb) for r, lb in got if lb['status'] == 3 and r['acc'] is not None]
            if len(got) < ss.PAGE or page >= MAX_PAGES:
                break
            if full and any(not (r['pp'] or 0) for r, _ in got):   # ランクでない（PP の無い）スコアまで来た
                break
            page += 1
        return out

    def _fetch_self_scores(self, pid, run_at):
        st = self.store
        synced = int(st.meta('self_scores_synced_at') or 0)
        self._phase('ssSelfScores')

        def on_page(page, total):
            if total:
                self._progress(total=math.ceil(total / ss.PAGE))
            self._progress(done=page)
        got = self._pages(pid, not synced, synced - TRY_MARGIN, on_page)
        with st.tx():
            # 譜面の一覧より先に、自分のスコアで新しいランク譜面を知ることがある（全曲データに載る前）。その譜面は後で一覧を取っても
            # 「増えた」にならないので、比較対象のスコアを埋める譜面にここで足す
            ranked = {r['leaderboard_id'] for r in st.q('SELECT leaderboard_id FROM leaderboards WHERE status=3')}
            if ranked:
                self._add_new_maps([row['leaderboard_id'] for row, _ in got if row['leaderboard_id'] not in ranked])
            for row, lbrow in got:
                old = st.conn.execute('SELECT timeset FROM scores WHERE player_id=? AND leaderboard_id=?',
                                      (pid, row['leaderboard_id'])).fetchone()
                # 譜面の行も足す（ランク譜面の一覧をまだ取っていない譜面のため）。アップロード日は一覧と全曲データに任せる
                self._put_map({k: v for k, v in lbrow.items() if (v is not None and k != 'upload_time') or k == 'leaderboard_id'})
                if old is None or (row['timeset'] and old['timeset'] != row['timeset']):
                    st.conn.execute('INSERT OR IGNORE INTO score_history(leaderboard_id, acc, pp, timeset, recorded_at) VALUES(?,?,?,?,?)',
                                    (row['leaderboard_id'], row['acc'], row['pp'], row['timeset'], run_at))
                st.upsert('scores', {**row, 'player_id': pid}, ['player_id', 'leaderboard_id'])
            st.conn.execute('UPDATE players SET scores_fetched_at=?, scores_last_ranked_time=last_ranked_score_time WHERE player_id=?',
                            (run_at, pid))
        self._check_formula(got)
        st.set_meta('self_scores_synced_at', run_at)

    def _check_formula(self, rows):
        """アプリの ScoreSaber の式（sspp.py）と API の PP を比べる。合わなければ知らせる（ss-pp-formula。推定の PP がずれている）。比べるのは、譜面の
        曲線があるか、どの譜面でも曲線が同じ所のスコアだけ（sspp.exact。標準の曲線は高い精度で譜面ごとにずれるので、上手な人に誤って知らせない）。
        譜面の曲線があるのに合わない譜面は、曲線を消して取り直す（_fetch_curves。★が同じまま曲線だけ変わったのかもしれない）"""
        curves = {r['leaderboard_id']: r['pp_curve'] for r in self.store.q('SELECT leaderboard_id, pp_curve FROM leaderboards WHERE pp_curve IS NOT NULL')}
        compared, bad = 0, []
        for row, lb in rows:
            x = {**lb, 'pp_curve': curves.get(lb['leaderboard_id'])}
            if not row['pp'] or not lb.get('stars') or row['acc'] is None or not sspp.exact(row['acc'], x):
                continue
            compared += 1
            if abs(sspp.pp_from_row(row['acc'], x) - row['pp']) > MISMATCH_TOL:
                bad.append(lb['leaderboard_id'])
        if bad:
            with self.store.tx():
                self.store.conn.executemany('UPDATE leaderboards SET pp_curve=NULL WHERE leaderboard_id=?', [(x,) for x in bad])
        if compared >= MISMATCH_MIN_COMPARED and len(bad) >= compared * MISMATCH_SHARE:
            self.o._notice('ss-pp-formula', '%d/%d' % (len(bad), compared))

    def _fetch_curves(self, pid):
        """自分の自己ベストの精度が高い（CURVE_ACC 以上）ランク譜面の PP の曲線を、まだ無い物だけ PP の高い順に取る（1回の取得で CURVE_MAX まで。
        残りは次の取得で）。無ければ★の標準の曲線で求めるだけなので、取れなくても取得は失敗にしない（警告を1つ。残りは聞かない）"""
        st = self.store
        ids = [r['leaderboard_id'] for r in st.q(
            'SELECT s.leaderboard_id FROM scores s JOIN leaderboards l USING(leaderboard_id) WHERE s.player_id=? AND l.status=3 AND s.acc>=? '
            'AND l.pp_curve IS NULL ORDER BY s.pp DESC LIMIT ?', (pid, CURVE_ACC, CURVE_MAX))]
        if not ids:
            return
        self._phase('ssCurves', len(ids))
        failed = []

        def one(lid):
            if failed:
                return
            try:
                text = sspp.thin(ss.pp_curve(self.c, lid))
            except NetError as e:
                if isinstance(e, Cancelled):
                    raise
                if e.code != 'http-404':
                    failed.append(e.code)
                    return
                text = '[]'   # 曲線の無い譜面（もう聞かない）
            with st.tx():
                st.conn.execute('UPDATE leaderboards SET pp_curve=? WHERE leaderboard_id=?', (text, lid))
        self._each(one, ids, 'ss-curves')
        if failed:
            self.o._warn('ss-curves', failed[0])

    # ---- 比較対象 ----
    def _add_new_maps(self, ids):
        """比較対象のスコアを埋める譜面（meta の new_maps。ID の並び）に足す。前の残りがあっても失わない。呼ぶ側で譜面の保存と同じ tx の中に
        入れる（譜面だけ保存して、埋める印が無い形を作らない）"""
        if ids:
            self.store.set_meta('new_maps', json.dumps(list(dict.fromkeys((self.store.meta_json('new_maps') or []) + ids))))

    def _fill_new_maps(self, pid, country, s):
        """新しくランクになった譜面ごとに国内の人の自己ベストを取り、スコアを取ってある人（今の比較対象に入っていない人も。また入った時は前回より
        後の分しか取らないため）の分を足す・直す。ランクになる前に遊んでいたスコアは、比較対象の取り足し（前回より後の分だけ）では入らないため。
        スコアをまだ取っていない人には要らない（取る時に全部取る）。譜面は1つ済むごとに new_maps から消す＝途中でやめた・取れなかった譜面は
        次の取得で続ける。
        人の多い国では1譜面が何ページにもなるので、要求が、比較対象の全員を取り直す数の見込みより多くなるなら、全員の取り直しに切り替える。数え方:
          - 全員の取り直し＝スコアを取ってある人の多い順に pool_max 人の「ランクのスコアの数 ÷ 100 ＋ 1」ページの合計（今回の国内ランキングが
            取れなかった時でも数えられるように、今の範囲の人では数えない）
          - 譜面ごと＝どの譜面も1回は要るので、始める前は譜面の数。1ページ目を全部取ったら（それで済む譜面はそこで終わる）、残りのページの数"""
        st = self.store
        ids = st.meta_json('new_maps') or []
        if not ids:
            return
        with st.tx():   # 国を変えた人の、前の国の比較対象: 今の国のスコアには出てこないので、また使う時に全部取り直す
            st.conn.execute('UPDATE players SET scores_fetched_at=NULL WHERE scores_fetched_at IS NOT NULL AND player_id<>? AND country IS NOT ?',
                            (pid, country))
        people = st.q('SELECT player_id, ranked_play_count FROM players WHERE scores_fetched_at IS NOT NULL AND player_id<>?', (pid,))
        stars = {r['leaderboard_id']: r['stars'] for r in st.q('SELECT leaderboard_id, stars FROM leaderboards WHERE status=3')}
        todo = [x for x in ids if x in stars]   # 埋める前にまたランクから外れた譜面は要らない
        if not people or not todo:
            st.set_meta('new_maps', None)
            return
        who = {p['player_id'] for p in people}
        everyone = sum((p['ranked_play_count'] or 0) // ss.PAGE + 1 for p in pick_pool(people, s['pool_max']))

        def fetch(lid, page):
            got, pages = ss.leaderboard_scores(self.c, lid, stars[lid], country, page)
            with st.tx():
                for p, row in got:
                    if p in who and row['acc'] is not None:
                        st.upsert('scores', {**row, 'player_id': p}, ['player_id', 'leaderboard_id'])
                if page >= pages:   # この譜面は済んだ
                    st.set_meta('new_maps', json.dumps([x for x in st.meta_json('new_maps') or [] if x != lid]))
            return pages

        more = []
        if len(todo) <= everyone:
            self._phase('ssFill', len(todo))
            more = [(lid, pages) for lid, pages in self._each(lambda lid: fetch(lid, 1), todo, 'ss-fill') if pages > 1]
        if len(todo) > everyone or sum(pages - 1 for _, pages in more) > everyone:
            log.info('ss new ranked maps: fetch all players again (%d maps, %d pages for players)', len(todo), everyone)
            with st.tx():
                st.conn.execute('UPDATE players SET scores_fetched_at=NULL WHERE player_id<>?', (pid,))
                st.set_meta('new_maps', None)
        elif more:
            self._phase('ssFill', len(more))
            self._each(lambda x: [fetch(x[0], page) for page in range(2, x[1] + 1)], more, 'ss-fill')

    def _fetch_pool(self, pid, country, rank, s, run_at):
        st = self.store
        if not rank:
            return
        pool = st.q('SELECT player_id, last_ranked_score_time, ranked_play_count, scores_fetched_at, scores_last_ranked_time FROM players '
                    'WHERE country=? AND country_rank BETWEEN ? AND ? AND seen_at=? AND player_id<>?',
                    (country, rank - s['pool_above'], rank + s['pool_below'], run_at, pid))
        # ランクのスコアが min_scores より少ない人は取らない（refresh.py と同じ）。min_scores は ScoreSaber のセットの一番小さい値
        # （ScoreSaber のセットがまだ無ければ全部のセットの）
        ps = self.settings.presets()
        mine = [p for p in ps if p['values'].get('source') == 'ss'] or ps
        floor = min(p['values']['min_scores'] for p in mine)

        def few(p):
            return p['ranked_play_count'] is not None and p['ranked_play_count'] < floor

        def changed(p):
            return (p['last_ranked_score_time'] or 0) != (p['scores_last_ranked_time'] or 0)
        need = [p for p in pick_pool(pool, s['pool_max']) if not few(p) and (not p['scores_fetched_at'] or changed(p))]
        old = [p['player_id'] for p in pool if few(p) and p['scores_fetched_at'] and changed(p)]
        if old:
            with st.tx():
                st.conn.executemany('UPDATE players SET scores_fetched_at=NULL WHERE player_id=?', [(x,) for x in old])
        self._phase('ssPool', len(need))
        self._progress(skipped=len(pool) - len(need))
        if not need:
            return

        def one(p):
            full = not p['scores_fetched_at']
            rows = self._pages(p['player_id'], full, (p['scores_fetched_at'] or 0) - TRY_MARGIN)
            with st.tx():
                if full:
                    st.conn.execute('DELETE FROM scores WHERE player_id=?', (p['player_id'],))
                for r, _lb in rows:
                    st.upsert('scores', {**r, 'player_id': p['player_id']}, ['player_id', 'leaderboard_id'])
                st.conn.execute('UPDATE players SET scores_fetched_at=?, scores_last_ranked_time=? WHERE player_id=?',
                                (run_at, p['last_ranked_score_time'], p['player_id']))
            return len(rows)

        self._each(one, need, 'ss-pool')
