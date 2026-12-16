"""画面のテスト用のデータフォルダ（config/ と data/blnext.db）を作る。作り物の BeatLeader（fakebl.py）から取得して作るので、
本物の取得と同じ形の DB になる。崩れ・安全の確かめのため、とても長い名前・日本語・絵文字・HTML のタグに見える名前を混ぜる。
前回の出力の振り返りが出る状態（出力 → 1曲伸ばす・リストの外の1曲を初めてクリアする → もう一度取得）まで作る。
自己ベストのリプレイの頭（JD）も読んでおく。ただし1曲だけはリプレイの URL を消し、「次の更新の後に出ます」の表示にする
（返り値の no_replay。最後の取得の後のおすすめに入るプレイ済みの曲の最初の1曲）。
おすすめに入る未プレイの曲の1曲には、クリアできなかった挑戦の記録（失敗・やり直し・途中でやめた・練習）を付け、「未クリア」の
表示にする（返り値の tried）。
ScoreSaber のデータ（data/blnext-ss.db）も作り物の ScoreSaber（fakess.py）から取得して作っておく。ただし設定の ss_player_id は入れずに戻す
（BeatLeader だけの人の画面のまま。ScoreSaber のセットを見るテストが ss_player_id＝返り値の ss_id を入れる）。ScoreSaber も2回取得し、
その間に1曲伸ばす・1曲初めてクリアする・1人抜く（ホームの ScoreSaber の表示の「前回からの変化」）。人の PP は自分の総PP がスコアから
求めた値と合うように並べる（ホームの「総PP が合いません」の知らせを出さない）。

  build(data_dir) → {'self_id', 'beat_saber', 'no_replay', 'tried', 'first_clear', 'ss_id'}   （数秒もかからない。tests/e2e/conftest.py と tools/cdp.py が使う）
"""
import os, time

from fakebl import FakeBL
from fakess import FakeSS

EVIL = '<img src=x onerror="window.__xss=1">'
LONG = 'とても長いプレイヤー名のテスト_' + 'ABCDEFGHIJ' * 4


def _ss_pp(fss):
    """作り物の ScoreSaber の人の PP を、自分の総PP（自分のスコアの PP から求めた値）を中心に、順位の順に 10 ずつ離して並べる"""
    from core.estimate.ppcalc import total_pp
    tot = total_pp([fss._score(lb, sc)['score']['pp'] for lb, sc in fss.my_scores.items()], f32=False)
    me = fss.rank_of(fss.self_id)
    for r, p in enumerate(fss.players, 1):
        p['pp'] = round(tot + (me - r) * 10, 2)


def build(data_dir, n_players=60, self_rank=30, n_maps=120, tricky=True):
    """tricky=False は、画面の守りを試す名前（HTML の字・とても長い名前など）を入れず、ふつうの名前（Song LB… ・Player …）のままにする
    （使い方の画像＝tools/make_guide_images.py。利用者が見る画像にテスト用の字を写さない。2026-12-13 の利用者の指示）"""
    from core.fetch import http as bhttp, scoresaber as ssapi
    from core.fetch.http import BLClient
    from core.fetch.scoresaber import SSClient
    from core.fetch.refresh import Refresher
    from core.fetch import replay
    from core.estimate.engine import Engine
    from core.estimate.assemble import assemble
    from core.settings import Settings
    from core.store.db import Store
    from core import review

    fake = FakeBL(n_players=n_players, self_rank=self_rank, n_maps=n_maps)
    if tricky:
        fake.players[self_rank - 2]['name'] = EVIL
        fake.players[self_rank]['name'] = LONG
        fake.players[self_rank + 1]['name'] = '日本語の名前🎵'
        fake.names['LB003'] = 'An Extremely Long Song Title That Should Be Cut With An Ellipsis In Narrow Columns (Extended Mix)'
        fake.names['LB005'] = EVIL
        fake.tags['LB005'] = 'tech,' + EVIL
        fake.names['LB040'] = '曲名に日本語と記号 ★☆♪'

    bs = os.path.join(data_dir, 'FakeBeatSaber')
    os.makedirs(os.path.join(bs, 'Playlists'), exist_ok=True)
    open(os.path.join(bs, 'Beat Saber.exe'), 'wb').close()
    s = Settings(os.path.join(data_dir, 'config'))
    s.update({'player_id': fake.self_id, 'pool_above': 20, 'pool_below': 20, 'target_country_rank': 5, 'min_scores': 10,
              'min_overlap': 5, 'max_map_age_years': 0,
              'challenge_max': 50})   # 作り物の未プレイの曲はどれも範囲の外なので、挑戦枠で絞らない
    s.update({'beat_saber_dir': bs}, trusted=True)
    st = Store(os.path.join(data_dir, 'data', 'blnext.db'))
    old = bhttp.GLOBAL_INTERVAL, bhttp.PLAYERS_INTERVAL, ssapi.INTERVAL
    bhttp.GLOBAL_INTERVAL = bhttp.PLAYERS_INTERVAL = ssapi.INTERVAL = 0
    try:
        ref = Refresher(st, s, lambda: BLClient('test', opener=fake))
        ref.run_sync()
        model, est = Engine(st, s).get()
        res = assemble(est, model, s, st)
        review.record_export(st, model, res['items'], res['runnersUp'], s.values(), os.path.join(bs, 'Playlists', 'x.bplist'),
                             int(time.time()) - 100)
        played = [c['leaderboard_id'] for c in res['items'] if c['kind'] == 'played']
        if played:
            fake.my_scores[played[0]] = {'acc': 0.995, 'time': int(time.time()) - 50}
        # リストの外の曲を1曲、初めてクリアする（返り値の first_clear。ホームの「自分が伸ばした曲」の初クリア・「ほか」）。
        # 前回の出力にも自分のスコアにも無い曲で、1回目の取得より後のプレイ（それより前の日時は昔のプレイとして出さない＝views._improved_since）
        listed = {c['leaderboard_id'] for c in res['items']}
        first_clear = next(lb for lb, _, _ in fake.maps if lb not in fake.my_scores and lb not in listed)
        fake.my_scores[first_clear] = {'acc': 0.93, 'time': int(st.meta('last_run_at')) + 1}
        fake.players[self_rank - 1]['pp'] += 1   # 誰かの順位を動かす（「前回から」の表示）
        ref.run_sync()
        # リプレイの URL を消す1曲（返り値の no_replay）: 最後の取得の後のおすすめ（画面で開いているセット）に入るプレイ済みの
        # 曲の最初の1曲。無ければ次点の、それも無ければ自分のスコアの譜面の ID の最も小さい曲。
        # 前の版の DB から上げた直後の、URL がまだ無いスコアと同じ形になる（画面は「次の更新の後に出ます」）
        model, est = Engine(st, s).get()
        res = assemble(est, model, s, st)
        no_replay = next((c['leaderboard_id'] for c in res['items'] + res['runnersUp'] if c['kind'] == 'played'), None)
        if no_replay is None:
            no_replay = st.q1('SELECT MIN(leaderboard_id) AS id FROM scores WHERE player_id=?', (fake.self_id,))['id']
        with st.tx():
            st.conn.execute('UPDATE scores SET replay_url=NULL WHERE player_id=? AND leaderboard_id=?', (fake.self_id, no_replay))
        # 未クリアの曲（返り値の tried）: 最後の取得の後のおすすめに入る未プレイの曲の最初の1曲に、クリアできなかった挑戦の記録を
        # 2日に分けて入れる（途中でやめた・練習 → 8日後にやり直し・失敗。練習は回数に数えない）。挑戦の記録の取得と同じ形で DB に直接。
        # 出力より前の日時なので、クールダウンには数えない。作り物の記録は少ないので、クリアの見込みは求めない（推定は変わらない）
        tried = next((c['leaderboard_id'] for c in res['items'] if c['kind'] == 'unplayed'), None)
        if tried:
            t = int(time.mktime(time.localtime(time.time() - 10 * 86400)[:3] + (12, 0, 0, 0, 0, -1)))   # 10日前の昼
            with st.tx():
                for acc, et, ts in ((0.66, 4, t), (0.71, 5, t + 600), (0.74, 3, t + 8 * 86400), (0.781, 2, t + 8 * 86400 + 120)):
                    st.conn.execute('INSERT INTO attempts(leaderboard_id, timeset, acc, pp, end_type, modifiers) VALUES(?,?,?,?,?,?)',
                                    (tried, ts, acc, 0, et, ''))
        # ほかの自己ベストはリプレイの頭を読んで JD を入れておく（画面を開いても読みに行く分は無い）
        pairs = [(r['score_id'], r['replay_url']) for r in st.q(
            'SELECT score_id, replay_url FROM scores WHERE player_id=? AND replay_url IS NOT NULL ORDER BY leaderboard_id', (fake.self_id,))]
        for i in range(0, len(pairs), replay.MAX_PER_CALL):
            assert replay.ensure(st, pairs[i:i + replay.MAX_PER_CALL], 'test', opener=fake, sleep=lambda _: None) == 0
        # ScoreSaber のデータ（ScoreSaber の取得だけを動かす。BeatLeader の取得の回は増やさない＝ホームの「前回から」を変えない）。
        # 全曲データには ScoreSaber の譜面（ノーツ・NJS など）も入れる。ss_player_id は消して戻す（キーも残さない）。
        # 2回取得し、その間に自己ベストを1曲伸ばし（5005）・1曲初めてクリアし（5030）・上の人（14位）を抜く（ホームの ScoreSaber の表示の
        # 「前回からの変化」。伸ばしたプレイは1回目の取得より後の日時）
        fss = FakeSS()
        fss.song_details(fake, int(time.time()) - 100, 'ss1')
        _ss_pp(fss)
        sst = Store(os.path.join(data_dir, 'data', 'blnext-ss.db'), source='ss')
        try:
            s.update({'ss_player_id': fss.self_id})
            r = Refresher(st, s, lambda: BLClient('test', opener=fake), ss_store=sst,
                          ss_client_factory=lambda: SSClient('test', opener=fss))
            r._new_clients()
            r._do_ss()
            assert not r.progress()['warnings'], r.progress()['warnings']
            assert sst.q1('SELECT COUNT(*) AS n FROM scores')['n'] > 0
            t = int(sst.meta('last_run_at')) + 1
            fss.my_scores['5005'] = {'acc': fss.my_scores['5005']['acc'] + 0.03, 'time': t, 'mods': []}
            fss.my_scores['5030'] = {'acc': 0.9, 'time': t, 'mods': []}
            i = fss.rank_of(fss.self_id) - 1
            fss.players[i - 1], fss.players[i] = fss.players[i], fss.players[i - 1]
            fss.players[i]['ranked'] += 1
            _ss_pp(fss)
            r._new_clients()
            r._do_ss()
            assert not r.progress()['warnings'], r.progress()['warnings']
        finally:
            s.reset(['ss_player_id'])
            sst.close()
        # 起動した時の「ScoreSaber も使いますか？」はもう答えた（あとで）ことにする（画面のテスト・tools/cdp.py・使い方の画像で勝手に出さない。
        # ホームの見出しの右の「ScoreSaber も使う」のボタンは出る。聞く所を見るテストは meta の ss_offer を消す。serve.py の _ss_ask）
        st.set_meta('ss_offer', 'later')
        # 2回の取得が同じ秒に終わると、最後の取得の回（last_run_at）は今より1秒先になる（refresh の run_at は前回＋1）。そのまま
        # その秒のうちに出力すると「取得の前の出力」に見えて、同じリストを続けて出したのが2回に数えられた（作ってすぐに動いたテストだけ
        # 落ちた）。その時刻になるまで待つ（多くて1秒）
        while time.time() < int(st.meta('last_run_at') or 0):
            time.sleep(0.05)
    finally:
        bhttp.GLOBAL_INTERVAL, bhttp.PLAYERS_INTERVAL, ssapi.INTERVAL = old
        st.close()
    return {'self_id': fake.self_id, 'beat_saber': bs, 'no_replay': no_replay, 'tried': tried, 'first_clear': first_clear,
            'ss_id': fss.self_id}
