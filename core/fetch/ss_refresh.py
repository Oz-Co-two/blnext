# ScoreSaber の取得（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。BeatLeader の取得（refresh.py の Refresher）が、
# 設定の ss_player_id がある時だけ、自分のプロフィールが取れた後に別のスレッドで始めて並べて取る（画面の「更新」1回・起動時の自動の取得も同じ）。
# ScoreSaber で失敗しても BeatLeader の結果は残す（Refresher が警告 ss にする）。保存は ScoreSaber の DB（data/blnext-ss.db。表の形は同じ）だけ。
# 流れは BeatLeader と同じ順: 自分 → 国内ランキング（自分の上下のページ）→ 順位の推移 → ランク譜面（全曲データで変化を確かめ、変わった時だけ）
#   → 自分のスコア → 振り返り（review.update）→ 新しいランク譜面の比較対象のスコア（_fill_new_maps）→ 比較対象のスコア
#   （BeatLeader と同じ model.pick_pool・同じ範囲と人数の設定）
#  - 1人分・1段階ごとに保存する（途中でやめても残る）。取得の回は ScoreSaber の DB の player_snapshots.run_at（BeatLeader とは別に数える）
#  - ScoreSaber には挑戦の記録・統計の公開の設定・FC の精度・acc/pass/tech のレーティングが無いので取らない（リプレイは ScoreSaber のページで見るだけ＝my_replay.py。JD は読まない）
#  - ランク譜面: 全曲データとの違いが変わったら、変わった曲だけ1曲ずつ取って直す（_fetch_songs）。曲が多い・取れない時・初回・90日ごとは一覧を全部
#  - 自分のスコア: 初回（とプレイヤーを変えた時・譜面の★が変わった時・ランク譜面が増えた時）は PP の高い順に全部（ランクの物だけ残す）、2回目からは
#    前回より後のスコアだけ（API の from。BeatLeader の lastTryTime と違い、ScoreSaber には自己ベストを伸ばした時のスコアしか無い）
#  - 比較対象: 取っていない人は全部、ランクのスコアが変わった（総ランクスコアが変わった）人は前回より後の分だけ取り足す。
#    精度は★に依らないので、譜面の★が変わっても取り直さない（スコアの★は譜面の一覧から入れ直す＝_sync_stars）。
#    ランクになる前に遊んでいたスコアは取り足しでは入らないので、新しくランクになった譜面ごとに国内の人のスコアを取って埋める（_fill_new_maps）
import json, logging, math, time
from concurrent.futures import ThreadPoolExecutor

from . import scoresaber as ss, song_details as sd
from .http import Cancelled, NetError, MAX_CONCURRENCY
from .. import review
from ..estimate import sspp
from ..estimate.model import pick_pool
from ..store.db import now

log = logging.getLogger('bln.ss')

MAPS_INTERVAL = 20 * 3600       # refresh.py と同じ（全曲データで確かめるのは1日1回まで）
MAPS_FALLBACK = 7 * 86400       # 同じ（全曲データが取れない・古い間の間隔）
# 変化が無くても一覧を全部取る間隔は BeatLeader（30日）より長い: ScoreSaber の譜面の情報で使うのは★とランクかどうかだけで、どちらも全曲データで
# 変化が分かる（BeatLeader のような「★が同じままのレーティングのやり直し」が無い）。念のための取り直しだけなので、約60回の要求を月1回は使わない
MAPS_MAX_AGE = 90 * 86400
TRY_MARGIN = 3600               # 前回より後のスコアを取る時の重なり（秒）
MAX_PAGES = 200
MISMATCH_TOL, MISMATCH_SHARE, MISMATCH_MIN_COMPARED = 0.5, 0.1, 10   # refresh.py と同じ（式と API の PP のずれの見張り）


def _day(ts):
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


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
        if st.meta('last_run_player') not in (None, pid):
            st.set_meta('self_scores_synced_at', None)   # 人を変えた: 前の人の「前回」から取り足さない
        prev_run = st.q1('SELECT MAX(run_at) AS t FROM player_snapshots WHERE player_id=?', (pid,))['t']
        with st.tx():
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
        st.set_meta('last_run_at', run_at)
        st.set_meta('last_run_player', pid)

    # ---- ランク譜面 ----
    def _maps_check(self, run_at):
        st = self.store
        last = int(st.meta('maps_fetched_at') or 0)
        if last and run_at - int(st.meta('maps_checked_at') or 0) < MAPS_INTERVAL:
            return False, None
        return True, (st.meta('song_details_etag') if last else None)

    def _update_maps(self, run_at):
        """ランク譜面を取るかを決めて取る。1日1回、全曲データの ScoreSaber の★と手元の★を比べ、違いが前に取った時から変わったら、変わった曲だけ
        取る（_fetch_songs）。初回・MAPS_MAX_AGE たった時・全曲データが使えないまま MAPS_FALLBACK たった時・曲だけでは取れない時は一覧を全部
        （_fetch_maps）。返り値は、自分のスコアを全部取り直すか（_save_maps）"""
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
        ranked = parsed.ss if parsed is not None else None
        rows = lambda: st.q('SELECT hash, mode, difficulty, stars FROM leaderboards WHERE status=3')
        need = not last or run_at - last >= (MAPS_MAX_AGE if usable else MAPS_FALLBACK)
        changed, complete = False, True
        if ranked is not None and usable and not need:
            songs = self._changed_songs(sd.diff_items(ranked, rows()), sd.signature(sd.changes(ranked, rows())))
            if songs:
                log.info('ss ranked maps changed: %d songs', len(songs))
                got = self._fetch_songs(songs, run_at)
                need = got is None
                changed = bool(got)
        if need:
            got = self._fetch_maps(run_at)
            if got is None:
                return False   # 取れなかった: 印を覚えないので、次に確かめた時にもう一度取る
            changed, complete = got
        if parsed is not None:
            self._apply_info(parsed.info)
            if complete:   # 一覧がそろわなかった時も覚えない（覚えると、抜けた譜面が「いつも残る違い」になり、次に全部取るまで気づかない）
                with st.tx():
                    st.set_meta('maps_diff', json.dumps(sd.diff_items(ranked, rows())))
                    st.set_meta('maps_diff_sig', sd.signature(sd.changes(ranked, rows())))
                    st.set_meta('song_details_etag', etag)
                    st.set_meta('song_details_as_of', as_of)
        return changed

    def _changed_songs(self, items, sig):
        """全曲データとの今の違い（sd.diff_items）のうち、前に取った時（meta の maps_diff）に無かった物の曲 → ハッシュの並び。
        前にあって今は無い違いの曲は聞かない: new・stars が消えるのは、手元（API で取った値）に全曲データが追いついたか、全曲データがランクから
        外れたとした時（new は手元でもランクでない。stars は gone に変わるのでここに入る）、gone が消えるのは全曲データが手元と同じ★で
        載せた時で、どれも手元が合っている。
        前の版のデータには並びが無く、印（maps_diff_sig）だけがある: 印が同じなら変化なし、違えば違いの全部の曲"""
        seen = self.store.meta_json('maps_diff')
        if isinstance(seen, list):
            seen = {tuple(x) for x in seen}
            items = [x for x in items if tuple(x) not in seen]
        elif sig == self.store.meta('maps_diff_sig'):
            items = []
        return sorted({x[1] for x in items})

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

    def _fetch_maps(self, run_at):
        """ランク譜面の一覧を全部取って入れ替える。返り値は (_save_maps の返り値, 一覧がそろったか)。取れなければ None"""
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
        complete = not total or n >= total
        if not complete:
            self.o._warn('ss-maps-incomplete', '%d/%d' % (n, total))
        return self._save_maps(rows, run_at, whole=complete), complete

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
                # アップロード日は全曲データの物（BeatSaver）を _apply_info が入れる。前に入れた物を API の譜面を作った日時で上書きしない
                has = st.conn.execute('SELECT upload_time FROM leaderboards WHERE leaderboard_id=?', (r['leaderboard_id'],)).fetchone()
                row = {k: v for k, v in r.items() if not (k == 'upload_time' and has is not None and has[0])}
                st.upsert('leaderboards', {**row, 'updated_at': run_at}, ['leaderboard_id'])
            self._sync_stars()
            new = {r['leaderboard_id']: r['stars'] for r in rows}
            grew = [k for k in new if k not in old] if old else []
            self._add_new_maps(grew)
        return any(k in old and v is not None and old[k] is not None and abs(old[k] - v) > 0.001 for k, v in new.items() if k in mine) or (
            bool(grew) and bool(mine))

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
                st.upsert('leaderboards', {k: v for k, v in lbrow.items() if (v is not None and k != 'upload_time') or k == 'leaderboard_id'},
                          ['leaderboard_id'])
                if old is None or (row['timeset'] and old['timeset'] != row['timeset']):
                    st.conn.execute('INSERT OR IGNORE INTO score_history(leaderboard_id, acc, pp, timeset, recorded_at) VALUES(?,?,?,?,?)',
                                    (row['leaderboard_id'], row['acc'], row['pp'], row['timeset'], run_at))
                st.upsert('scores', {**row, 'player_id': pid}, ['player_id', 'leaderboard_id'])
            st.conn.execute('UPDATE players SET scores_fetched_at=?, scores_last_ranked_time=last_ranked_score_time WHERE player_id=?',
                            (run_at, pid))
        self._check_formula(got)
        st.set_meta('self_scores_synced_at', run_at)

    def _check_formula(self, rows):
        """アプリの ScoreSaber の式（sspp.py）と API の PP を比べる。合わなければ知らせる（ss-pp-formula。推定の PP がずれている）"""
        compared = bad = 0
        for row, lb in rows:
            if not row['pp'] or not lb.get('stars') or row['acc'] is None:
                continue
            compared += 1
            if abs(sspp.pp(row['acc'], lb['stars']) - row['pp']) > MISMATCH_TOL:
                bad += 1
        if compared >= MISMATCH_MIN_COMPARED and bad >= compared * MISMATCH_SHARE:
            self.o._notice('ss-pp-formula', '%d/%d' % (bad, compared))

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
