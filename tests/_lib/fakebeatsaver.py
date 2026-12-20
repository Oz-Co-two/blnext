# 作り物の BeatSaver（core/fetch/beatsaver.py の BeatSaver の opener に渡す）。応答の形は 2026-12-16 に確かめた物
# （docs/investigation.md の「BeatSaver の API」）。曲は全部作り物
import io
import urllib.error
from urllib.parse import urlsplit

from fakebl import Resp

ALL = ('Easy', 'Normal', 'Hard', 'Expert', 'ExpertPlus')


def song(h, name, mapper='Mapper S', diffs=tuple(('Standard', d) for d in ALL), versions=None, **kw):
    """1曲の応答。diffs は [(モード, 難易度)]。versions を渡すと版の hash の並び（先頭の版だけに難易度がある）"""
    rows = [{'characteristic': m, 'difficulty': d, 'notes': 300 + 100 * ALL.index(d), 'nps': 2.5 + ALL.index(d), 'njs': 10 + 2 * ALL.index(d), 'bombs': 0,
             'obstacles': 0, 'seconds': 150.5} for m, d in diffs]
    return {'id': h[:5], 'name': name + ' / uploaded name', 'metadata': {'bpm': 174.0, 'duration': 151, 'songName': name, 'songSubName': '', 'songAuthorName': 'Artist',
                                                                        'levelAuthorName': mapper},
            'uploader': {'name': 'Uploader'}, 'automapper': False, 'ranked': False, 'blRanked': False,
            'versions': [{'hash': v, 'state': 'Published', 'diffs': rows if not i else []} for i, v in enumerate(versions or [h])], **kw}


class FakeBeatSaver:
    """maps: {hash: 曲（song の形）}。calls: 聞かれた hash の並びの並び。fails: 次の何回を失敗にするか（'offline' か状態コード）の並び"""
    def __init__(self, maps=None):
        self.maps = dict(maps or {})
        self.calls, self.agents, self.fails = [], [], []
        self.hook = None   # 要求のたびに呼ぶ関数（途中でやめる・待たせるテスト用）

    def add(self, h, name, **kw):
        self.maps[h] = song(h, name, **kw)

    def __call__(self, req, timeout):
        u = urlsplit(req.full_url)
        assert (u.scheme, u.netloc) == ('https', 'api.beatsaver.com') and u.path.startswith('/maps/hash/') and not u.query, req.full_url
        hs = u.path[len('/maps/hash/'):].split(',')
        self.calls.append(hs)
        self.agents.append(req.get_header('User-agent'))
        if self.hook:
            self.hook()
        if self.fails:
            f = self.fails.pop(0)
            if f == 'offline':
                raise urllib.error.URLError('fake offline')
            raise urllib.error.HTTPError(req.full_url, f, 'x', {}, io.BytesIO(b''))
        if len(hs) == 1:   # 1曲だけの時は、鍵の無い曲そのもの。無ければ 404
            if hs[0] not in self.maps:
                raise urllib.error.HTTPError(req.full_url, 404, 'nf', {}, io.BytesIO(b''))
            return Resp(self.maps[hs[0]])
        return Resp({h.lower(): self.maps.get(h) for h in hs[:50]})   # 51曲目からは黙って捨てる


def fake_beatsaver(serve, monkeypatch, fake=None):
    """serve.COLLECT の BeatSaver の口を作り物に向ける（待たない）。返り値は FakeBeatSaver"""
    from core.fetch import beatsaver
    fake = fake or FakeBeatSaver()
    monkeypatch.setattr(beatsaver, 'INTERVAL', 0)
    monkeypatch.setattr(beatsaver, 'RETRY_WAIT', 0)
    monkeypatch.setattr(serve.COLLECT, 'maps', beatsaver.BeatSaver(lambda: serve.STORE, 'blnext/test', opener=fake))
    return fake
