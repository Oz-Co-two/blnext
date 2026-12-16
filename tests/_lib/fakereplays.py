# 「自分のリプレイ」（serve.MY_REPLAYS。core/fetch/my_replay.py）の1曲を引く口を、作り物の BeatLeader・ScoreSaber に向ける（画面のテスト・画面の比較が使う）
from fakebl import FakeBL
from fakess import FakeSS


def fake_replays(serve, monkeypatch):
    """ネットに出ない・待たない。答えをためる所もテストごとに新しくする。返り値は (FakeBL, FakeSS)。作り物のデータと同じ曲
    （BeatLeader は LB000〜、ScoreSaber は 5000〜）で、自分のスコアがあるのはどちらも最初の20曲。ScoreSaber の 5005 はリプレイが残っていない"""
    from core.fetch import http as bhttp, my_replay, scoresaber as ssapi
    fbl, fss = FakeBL(n_players=60, self_rank=30, n_maps=120), FakeSS()
    fss.no_replay = {'5005'}
    monkeypatch.setattr(bhttp, 'QUICK_INTERVAL', 0)
    monkeypatch.setattr(ssapi, 'QUICK_INTERVAL', 0)
    old = serve.MY_REPLAYS
    monkeypatch.setattr(serve, 'MY_REPLAYS', my_replay.MyReplays(old.settings, old.stores, {
        'bl': lambda: bhttp.BLClient('t', opener=fbl, quick=True), 'ss': lambda: ssapi.SSClient('t', opener=fss, quick=True)}))
    return fbl, fss
