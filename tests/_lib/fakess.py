# テスト用の作り物の ScoreSaber（SSClient の opener に渡す。core/fetch/scoresaber.py の v2 の API の形）。プレイヤー・譜面・スコアはすべて作り物。
# 譜面 i の曲（hash）は作り物の BeatLeader（fakebl.py）の譜面 'LB%03d' と同じ（両方で同じ曲の「今後出さない」を確かめるため）。
# PP はアプリの式（core/estimate/sspp.py）で出す。
# 枠（realm）: 本物と同じく、realmId を省くと枠 1（PPv3 の前）で答える。枠 1 は★・PP・順位・総PP が枠 2（PPv3）と違い、ランクでない譜面のスコアも
# 混ざるので、アプリが realmId を渡し忘れるとテストの値が合わなくなる。maps・players の値は枠 2 の物（アプリが見る方）
import io
from datetime import datetime, timezone
from urllib.parse import urlsplit, parse_qs
import urllib.error

from fakebl import Resp, _hash, song_details_gz
from core.estimate import sspp
from core.fetch import scoresaber as ssapi

PAGE = 100


def _iso(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _ts(iso):
    return int(datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp())


class FakeSS:
    """players: 国内ランキング順の [{id, name, pp, ranked(総ランクスコア＝変わった印), count(ランクのスコアの数)}]・self_id。
    maps: [(leaderboard_id, ★, 作った日時)]（全部ランク）。my_scores: {leaderboard_id: {acc, time, mods}}（素の精度・モディファイアの並び）。
    unranked: 自分のランクでないスコアの譜面（PP 0。取得で落ちることを確かめる）。maps に無い譜面はどれもランクでない。
    diffs: {leaderboard_id: (同じ曲の譜面の ID, difficulty の数)}（1曲に難易度が2つ以上ある時。無ければ1曲に ExpertPlus だけ）。
    known: ランクではないが ScoreSaber にある譜面（1曲を引く /maps/hash に UNRANKED で出す。maps にも known にも無い曲は 404）。
    old_only: 枠 1 でだけランクの譜面 {leaderboard_id: 枠 1 の★}。枠 2 の /maps/hash には、本物と同じく枠 1 の行のまま混ざる。
    days: 枠 2 の始まりより後の順位の推移 [(日時, PP, 世界順位)]（始まりより前の日は、枠 2 でも枠 1 の値が返る）。
    curves: {leaderboard_id: [(精度, 倍率)]}（譜面の曲線。無ければ★の標準の曲線）。no_curve: 曲線が無い（404）譜面"""
    def __init__(self, n_players=30, self_rank=15, n_maps=40, self_id=None):
        self.players = [{'id': '7%03d' % r, 'name': 'SS Player %d' % r, 'pp': 6000 - r * 10.0, 'ranked': 100000 + r, 'count': 50}
                        for r in range(1, n_players + 1)]
        if self_id:
            self.players[self_rank - 1]['id'] = self_id
        self.self_id = self.players[self_rank - 1]['id']
        self.maps = [('%d' % (5000 + i), round(3 + i * 0.1, 2), 1600000000 + i * 1000) for i in range(n_maps)]
        self.my_scores = {lb: {'acc': 0.9 + (i % 5) * 0.01, 'time': 1690000000 + i * 100, 'mods': []}
                          for i, (lb, _, _) in enumerate(self.maps[:20])}
        self.unranked = ['9999']
        self.no_replay = set()  # 自分のスコアはあるが、リプレイが残っていない譜面（hasReplay が false）
        self.diffs = {}
        self.known = []
        self.old_only = {}
        self.days = []
        self.curves = {}
        self.no_curve = set()
        self.hidden = set()     # 一覧（/api/v2/leaderboards）に出ない譜面（件数には数える＝取っている間に並びが揺れたふり）
        self.score_pages = {}   # leaderboard_id → /leaderboards/{id}/scores の totalPages（人の多い国のふり。中身は増えない）
        self.pool_scores = {}   # プレイヤーの ID → {leaderboard_id: {acc, time, mods}}（無ければ順位から作る）
        self.calls = []
        self.fail = {}          # パス → 失敗させる回数
        self.status_for = {}    # パス → 返す状態コード（ずっと）
        self.headers = {}       # 応答に付けるヘッダー（上限の確かめ）

    def rank_of(self, pid):
        return next(i for i, p in enumerate(self.players, 1) if p['id'] == pid)

    def stars_of(self, lb):
        return next(st for l, st, _ in self.maps if l == lb)

    def is_ranked(self, lb):
        return any(l == lb for l, _, _ in self.maps)

    def old_stars(self, lb):
        """枠 1 の★（枠 2 と必ず違う。順は同じ）"""
        return self.old_only[lb] if lb in self.old_only else round(self.stars_of(lb) * 0.7 + 1.5, 2)

    def curve_of(self, lb):
        """譜面の曲線（sspp の形）"""
        c = self.curves.get(lb)
        return ([a for a, _ in c], [v for _, v in c]) if c else sspp.standard(self.stars_of(lb))

    def lists(self):
        """ランク譜面の一覧を全部取る要求（古い順にページをめくる。見張りの watches は除く）"""
        return [q for q in self.calls_to('/api/v2/leaderboards') if q['sortDirection'] == 'asc']

    def watches(self):
        """1日1回の見張りの要求（新しい順の1ページ。★の帯ごと）"""
        return [q for q in self.calls_to('/api/v2/leaderboards') if q['sortDirection'] == 'desc']

    def song_hash(self, lb):
        return _hash('LB%03d' % (int(self.diffs.get(lb, (lb,))[0]) - 5000))

    def rank(self, lb, stars, created=1700000000):
        """譜面 lb をランクにする。その譜面のスコアがある人は、総ランクスコアとランクのスコアの数も増える"""
        self.maps.append((lb, stars, created))
        for p in self.players:
            if lb in self._scores_of(p['id']):
                p['ranked'] += 1000
                p['count'] += 1

    def _player(self, p, r, realm=2):
        if realm == 1:   # 枠 1 の順位・PP
            p, r = {**p, 'pp': p['pp'] - 1500.25, 'ranked': p['ranked'] + 7}, r + 2
        return {'id': p['id'], 'name': p['name'], 'country': p.get('country', 'JP'), 'avatar': 'https://cdn.scoresaber.com/avatars/x.jpg',
                'stats': {'rank': r * 10, 'countryRank': r, 'totalPP': p['pp'], 'totalRankedScore': str(p['ranked']),
                          'totalPlayedRankedLeaderboards': p['count']}}

    def _lb(self, lb, realm=2):
        i = int(lb) - 5000
        ranked = self.is_ranked(lb) or (realm == 1 and lb in self.old_only)
        d = self.diffs.get(lb, (lb, 9))[1]
        stars = 0 if not ranked else self.stars_of(lb) if realm == 2 else self.old_stars(lb)
        created = next((c for l, _, c in self.maps if l == lb), 1600000000)
        return {'id': int(lb), 'map': {'id': i, 'hash': self.song_hash(lb).upper(), 'songName': 'SS Song %s' % lb, 'songSubName': '',
                                       'songAuthorName': 'A', 'levelAuthorName': 'M', 'bpm': 120, 'bsid': 'a%d' % i},
                'difficulty': {'id': int(lb), 'difficulty': d, 'gameMode': 'SoloStandard',
                               'rawDifficulty': '_%s_SoloStandard' % {7: 'Expert', 9: 'ExpertPlus'}[d]},
                'maxScore': 1000000, 'createdAt': _iso(created),
                'realm': {'realmId': realm, 'leaderboardStatus': 'RANKED' if ranked else 'UNRANKED', 'positiveModifiers': False,
                          'stars': stars, 'rankedAt': _iso(created + 86400) if ranked else None}}

    def _scores_of(self, pid):
        if pid == self.self_id:
            src = dict(self.my_scores)
            for lb in self.unranked:
                src[lb] = {'acc': 0.95, 'time': 1690000050, 'mods': []}
            return src
        if pid in self.pool_scores:
            return self.pool_scores[pid]
        r = self.rank_of(pid)
        return {lb: {'acc': 0.86 + (r % 7) * 0.01 + i * 0.001, 'time': 1690000000 + i, 'mods': []}
                for i, (lb, _, _) in enumerate(self.maps[: 10 + r])}

    def _score(self, lb, s, realm=2):
        mult = 1.0 + sum({'NF': -0.5, 'NO': -0.05, 'NA': -0.3, 'SS': -0.3, 'NB': -0.1}.get(m, 0) for m in s['mods'])
        unmod = int(s['acc'] * 1000000)
        if realm == 1:
            pp = 40 * self.old_stars(lb) * s['acc'] * mult if self.is_ranked(lb) or lb in self.old_only else 0
        else:
            pp = sspp.pp(s['acc'] * mult, self.stars_of(lb), self.curve_of(lb)) if self.is_ranked(lb) else 0
        return {'score': {'id': int(lb) * 10, 'accuracy': s['acc'], 'unmodifiedScore': unmod, 'modifiedScore': int(unmod * mult),
                          'pp': pp, 'weight': 1, 'mods': list(s['mods']), 'badCuts': 1, 'missedNotes': 2, 'fullCombo': False,
                          'createdAt': _iso(s['time'])},
                'leaderboard': self._lb(lb, realm)}

    def _song(self, h, realm=2):
        """/api/v2/maps/hash/{hash} の応答（1曲の全難易度。その枠でランクでない難易度は、枠 1 の行で混ざる）。/api/v2/leaderboards の1行と違い、difficulty が数字のまま・gameMode と
        rawDifficulty が外側にあり、曲の情報は親にある。無い曲は None"""
        lbs = [self._lb(lb, realm if self.is_ranked(lb) else 1) for lb in [l for l, _, _ in self.maps] + self.known + list(self.old_only)
               if self.song_hash(lb) == h.lower()]
        if not lbs:
            return None
        return {**lbs[0]['map'], 'verified': True, 'leaderboards': [
            {**{k: v for k, v in lb.items() if k != 'map'}, **{k: lb['difficulty'][k] for k in ('difficulty', 'gameMode', 'rawDifficulty')}}
            for lb in lbs]}

    def song_details(self, bl_fake, scrape, etag, ss_stars=None):
        """作り物の BeatLeader（bl_fake）の全曲データを、BeatLeader の譜面と ScoreSaber の譜面の両方を入れて出す。ss_stars は ScoreSaber の
        ★を差し替える {leaderboard_id: ★}（maps に無い譜面を書くと、全曲データにだけある譜面になる）。ScoreSaber の譜面にはノーツ 600・
        NJS 16・爆弾 3・壁 5・曲の長さ 120 秒を入れる"""
        bl = {_hash(lb): st for lb, st, _ in bl_fake.maps}
        ss = {}   # ハッシュ → {難易度の数（全曲データの数え方）: ★}
        for lb, st in {**{lb: st for lb, st, _ in self.maps}, **(ss_stars or {})}.items():
            ss.setdefault(self.song_hash(lb), {})[{7: 3, 9: 4}[self.diffs.get(lb, (lb, 9))[1]]] = st
        songs = []
        for h in sorted(set(bl) | set(ss)):
            states = (2 if h in bl else 0) | (1 if h in ss else 0)
            diffs = [(1, d, round(bl[h] * 100) if h in bl and d == 4 else 0,
                      {4: round(ss[h][d] * 100), 6: 1600, 7: 3, 8: 600, 9: 5} if d in ss.get(h, {}) else {})
                     for d in sorted(set(ss.get(h, {})) | ({4} if h in bl else set()))]
            songs.append((h, states, diffs, {4: 1500000000, 6: 120}))
        bl_fake.song_details = (song_details_gz(songs, scrape), etag)

    def __call__(self, req, timeout):
        u = urlsplit(req.full_url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = u.path
        self.calls.append((path, q))
        if self.fail.get(path, 0) > 0:
            self.fail[path] -= 1
            raise urllib.error.URLError('fake offline')
        if path in self.status_for:
            raise urllib.error.HTTPError(req.full_url, self.status_for[path], 'x', {}, io.BytesIO(b''))
        page, limit = int(q.get('page', 1)), int(q.get('limit', 50))
        realm = int(q.get('realmId', 1))
        if realm not in (1, 2):
            raise urllib.error.HTTPError(req.full_url, 404, 'no realm', {}, io.BytesIO(b''))
        if path == '/api/v2/players':
            if 'search' in q:
                rows = [self._player(p, r, realm) for r, p in enumerate(self.players, 1) if q['search'].lower() in p['name'].lower()][:limit]
                return Resp({'data': rows, 'metadata': {'totalItems': len(rows)}}, headers=self.headers)
            rows = [self._player(p, r, realm) for r, p in enumerate(self.players, 1)]
            return Resp({'data': rows[(page - 1) * limit: page * limit], 'metadata': {'totalItems': len(rows), 'page': page}},
                        headers=self.headers)
        parts = path.split('/')
        if path.startswith('/api/v2/players/') and len(parts) == 5:
            pid = parts[4]
            p = next((x for x in self.players if x['id'] == pid), None)
            if not p:
                raise urllib.error.HTTPError(req.full_url, 404, 'nf', {}, io.BytesIO(b''))
            return Resp(self._player(p, self.rank_of(pid), realm), headers=self.headers)
        if path.startswith('/api/v2/players/') and '/scores/hash/' in path:   # 1曲の自分のスコア（…/scores/hash/{hash}/{SoloStandard}/{9}）
            pid, (h, mode, diff) = parts[4], parts[7:]
            lb = next((l for l in self._scores_of(pid) if self.song_hash(l) == h.lower()
                       and (mode, diff) == ('SoloStandard', str(self.diffs.get(l, (l, 9))[1]))), None)
            if lb is None:
                raise urllib.error.HTTPError(req.full_url, 404, 'nf', {}, io.BytesIO(b''))
            return Resp({**self._score(lb, self._scores_of(pid)[lb], realm)['score'], 'hasReplay': lb not in self.no_replay}, headers=self.headers)
        if path.endswith('/history'):
            start = ssapi.REALM_START or 1797260481
            days = [(start - k * 86400, 4300 - k, 260 + k) for k in range(5, 0, -1)]      # 枠 2 の始まりより前は、どちらの枠でも枠 1 の値
            days += self.days if realm == 2 else [(t, pp - 1500, r + 100) for t, pp, r in self.days]
            return Resp([{'rank': -1, 'totalPP': 0, 'createdAt': _iso(1690000000)}]
                        + [{'rank': r, 'totalPP': pp, 'createdAt': _iso(t)} for t, pp, r in days], headers=self.headers)
        if path.endswith('/scores') and path.startswith('/api/v2/players/'):
            pid = parts[4]
            items = [self._score(lb, s, realm) for lb, s in self._scores_of(pid).items() if realm == 1 or self.is_ranked(lb)]
            if q.get('sort') == 'recent':
                items.sort(key=lambda x: -_ts(x['score']['createdAt']))
            else:
                items.sort(key=lambda x: (-x['score']['pp'], x['leaderboard']['id']))
            if 'from' in q:
                t = _ts(q['from'])
                items = [x for x in items if _ts(x['score']['createdAt']) >= t]
            return Resp({'data': items[(page - 1) * limit: page * limit], 'metadata': {'totalItems': len(items), 'page': page}},
                        headers=self.headers)
        if path == '/api/v2/leaderboards':
            rows = [self._lb(lb, realm) for lb in [l for l, _, _ in self.maps] + (list(self.old_only) if realm == 1 else [])]
            # 本物と同じ: ★の絞り込みはその枠の★で境目を含み、totalItems は絞った後の数。作った日の順は sortBy を渡した時だけ
            lo, hi = float(q.get('minStars', '-inf')), float(q.get('maxStars', 'inf'))
            rows = [x for x in rows if lo <= x['realm']['stars'] <= hi]
            if q.get('sortBy') == 'createdAt':
                rows.sort(key=lambda x: _ts(x['createdAt']), reverse=q.get('sortDirection') == 'desc')
            total = len(rows)
            rows = [x for x in rows if str(x['id']) not in self.hidden]
            return Resp({'data': rows[(page - 1) * limit: page * limit], 'metadata': {'totalItems': total, 'page': page}}, headers=self.headers)
        if path.startswith('/api/v2/maps/hash/'):
            song = self._song(parts[5], realm)
            if song is None:
                raise urllib.error.HTTPError(req.full_url, 404, 'nf', {}, io.BytesIO(b''))
            return Resp(song, headers=self.headers)
        if path.startswith('/api/v2/leaderboards/') and path.endswith('/scores'):
            lb = parts[4]
            rows = [{**self._score(lb, self._scores_of(p['id'])[lb], realm)['score'], 'rank': 1,
                     'player': {'id': p['id'], 'name': p['name'], 'country': p.get('country', 'JP')}}
                    for p in self.players if lb in self._scores_of(p['id']) and p.get('country', 'JP') == q['scope'].upper()]
            rows.sort(key=lambda x: -x['pp'])
            return Resp({'data': rows[(page - 1) * limit: page * limit], 'metadata': {
                'page': page, 'itemsPerPage': limit, 'totalItems': len(rows),
                'totalPages': self.score_pages.get(lb, -(-len(rows) // limit))}}, headers=self.headers)
        if path == '/api/v2/realms/2/pp-curve' and self.is_ranked(q.get('leaderboardId', '')) and q['leaderboardId'] not in self.no_curve:
            c = [[a, v] for a, v in zip(*self.curve_of(q['leaderboardId']))]
            return Resp({'curve': c[::-1], 'positiveModifierCurve': [[1, 9], [0, 0]], 'maxPP': 0, 'maxScore': 1000000}, headers=self.headers)
        raise urllib.error.HTTPError(req.full_url, 404, 'nf', {}, io.BytesIO(b''))

    def calls_to(self, suffix):
        return [q for p, q in self.calls if p.endswith(suffix)]
