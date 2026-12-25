"""ホームの「抜かれた人」の欄に出す、国内順位の動きの理由（core/views.py の _rank_why の形。計算は unit/test_rank_why.py が確かめる）の作り物。
作り物のデータは 60人の国で、1ページに全員が入る＝範囲の外の動きが無いので、画面のテストは views.home の答えに重ねる"""
import time


def fake_rank_why(serve, monkeypatch, **kw):
    """views.home の答えに理由を重ねる。何も渡さなければ、どの数も無い＝内訳が分からない時（範囲の中にいないとも言い切れない）。返り値は重ねた物"""
    real = serve.views.home
    now = int(time.time())
    why = {'since': now - 86400, 'at': now - 3600, 'from': 1340, 'to': 1343, 'lo': 1201, 'hi': 1500, 'out': 0, 'inNew': [], 'inGone': [], 'rest': 0, 'none': False, **kw}
    monkeypatch.setattr(serve.views, 'home', lambda store, settings: {**real(store, settings), 'rankWhy': why})
    return why


def person(rank, name):
    return {'name': name, 'countryRank': rank}


# 範囲より上に入った分だけの時（一番多い形）
ABOVE = {'to': 1342, 'out': 2, 'none': True}
# 全部の文が出る時: 長い名前・HTML のタグに見える名前・名前が多くて省く
ALL = {'to': 1346, 'out': 2, 'inNew': [person(1206, 'とても長いプレイヤーの名前_' + 'ABCDEFGHIJ' * 4), person(1279, '<img src=x onerror="window.__xss=1">'),
                                       person(1280, 'New Player 3'), person(1281, 'New Player 4'), person(1282, 'New Player 5')],
       'inGone': [person(1333, 'Player Gone')]}
