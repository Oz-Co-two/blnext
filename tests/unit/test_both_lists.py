# BL＋SS のセット（v2.2.0）の、ほかのセットとの避け方・作り直す順（serve.py の _other_songs・_draft・_rebuild_all）と、出力を両方の DB に残す記録
# （_record_ss）・ホームの振り返り（core/views.py の _review）。推定・組み立て・取り先の切り替えは test_both.py（準備もそこの物）。ネットに出ない
import json
import time

import pytest

import serve
from core import review, views
from test_both import rec, w   # noqa: F401（w は fixture）
from test_ss_serve import env, no_wait   # noqa: F401（fixture）


def hashes(r):
    return {c['hash'] for c in r['items']}


# ---- ほかのセットと同じ曲を入れない ----

@pytest.fixture
def g(w):
    """全部オン: BL＋SS のセット b・BeatLeader の p1・ScoreSaber の p2（どれも5曲・6割プレイ済み）"""
    for pid in (w['b'], 'p1', w['p2']):
        w['s'].update({'exclude_other_sets': True, 'playlist_size': 5, 'played_ratio': 60}, preset=pid)
    return w


def test_others_avoid_the_both_set(g):
    s, b, p2 = g['s'], g['b'], g['p2']
    alone = {p: hashes(rec(g, p)) for p in ('p1', p2)}     # BL＋SS のリストがまだ無い
    top = hashes(rec(g))
    assert top & (alone['p1'] | alone[p2])                  # 先に作ったセットがあっても、BL＋SS は避けない
    for p in ('p1', p2):
        if top & alone[p]:
            assert rec(g, p)['pending']['in']               # 作り直すと変わる（知らせるだけで、勝手には変えない）
        r = serve._api_recommend_rebuild({'preset': p})
        assert len(r['items']) == 5 and not hashes(r) & top and r['filters']['otherOut'] >= 5 and r['pending'] is None
    r = serve._api_recommend_rebuild({'preset': b})
    assert hashes(r) == top and r['filters']['otherOut'] == 0
    # BL＋SS の方をオフにすれば避けない。避ける方がオフでも避けない
    s.update({'exclude_other_sets': False}, preset=b)
    assert serve._other_songs(s.view('p1')) == set()
    s.update({'exclude_other_sets': True}, preset=b)
    s.update({'exclude_other_sets': False}, preset='p1')
    assert serve._other_songs(s.view('p1')) == set() and serve._other_songs(s.view(p2)) == top


def test_list_made_before_the_switch_is_not_avoided(g):
    s = g['s']
    s.update({'exclude_other_sets': False}, preset=g['b'])
    c = s.add_preset('切り替える', copy_from='p1')
    old = hashes(rec(g, c))                                 # BeatLeader のセットとして作ったリスト（同じ DB にある）
    assert old and serve._other_songs(s.view('p1')) == old
    s.update({'source': 'both'}, preset=c)
    assert serve._other_songs(s.view('p1')) == set() == serve._other_songs(s.view(g['p2']))   # まだ BL＋SS として作っていない
    new = hashes(rec(g, c))
    assert new and serve._other_songs(s.view('p1')) == new == serve._other_songs(s.view(g['p2']))


def test_both_sets_avoid_each_other(g):
    s, b = g['s'], g['b']
    b2 = s.add_preset('両方2', copy_from=b)
    assert serve._group_ids('both') == [b, b2] and serve._group_ids('bl') == ['p1'] and serve._api_status({})['group'] == [b, b2]
    r = serve._api_recommend_rebuild({'preset': b, 'group': True})
    assert r['group'] == [b, b2] and r['summary']['ss']['gain'] > 0
    x, y = hashes(rec(g, b)), hashes(rec(g, b2))
    assert len(x) == len(y) == 5 and not x & y


def test_rebuild_all_makes_both_first(g, monkeypatch):
    s, b, p2 = g['s'], g['b'], g['p2']
    b1, s1 = s.add_preset('BL2', copy_from='p1'), s.add_preset('SS2', copy_from=p2)
    s.reorder_presets(['p1', b1, p2, s1, b])               # BL＋SS のタブが一番後ろでも先に作る
    order, real = [], serve._store_list
    monkeypatch.setattr(serve, '_store_list', lambda view, lst: order.append(view.preset) or real(view, lst))
    r = serve._rebuild_all()
    assert r == {'groups': {'bl': ['p1', b1], 'ss': [p2, s1]}, 'single': [b], 'practice': [], 'failed': []} and order[0] == b
    top = hashes(rec(g))
    for pair in (('p1', b1), (p2, s1)):                     # 組を交互に選ぶ時も、組の外の BL＋SS のセットの曲を最初から外す
        xs = [hashes(rec(g, p)) for p in pair]
        assert all(len(x) == 5 and not x & top for x in xs) and not xs[0] & xs[1]
        assert all(rec(g, p)['pending'] is None and rec(g, p)['filters']['otherOut'] >= 10 for p in pair)
    b2 = s.add_preset('両方2', copy_from=b)                 # 2つ以上なら、BL＋SS の組を交互に
    order.clear()
    r = serve._rebuild_all()
    assert list(r['groups']) == ['both', 'bl', 'ss'] and r['groups']['both'] == [b, b2] and set(order[:2]) == {b, b2} and r['single'] == []


def test_realm_switch_rebuilds_the_lists_that_use_scoresaber(w):
    assert serve._rebuild_all(('both', 'ss'))['single'] == [w['b'], w['p2']]


# ---- 出力の記録（両方の DB）・振り返り ----

def count(db, table):
    return db.q1('SELECT COUNT(*) AS n FROM %s' % table)['n']


def test_export_is_recorded_on_both_sides(w):
    st, sst, b = w['st'], w['sst'], w['b']
    lst = rec(w)
    out = json.loads(serve._api_export_file({'preset': b})['text'])
    d = out['playlistDescription']
    assert out['playlistTitle'].startswith('[BL+SS] ') and d.startswith('[BL+SS] ') and 'BL: 国内' in d and 'SS: 国内15位' in d
    for db, mine_id in ((st, w['bl'].self_id), (sst, w['fss'].self_id)):
        run = db.q1('SELECT * FROM recommendation_runs')
        got = {r['leaderboard_id']: r for r in db.q('SELECT * FROM recommendation_items WHERE run_id=?', (run['run_id'],))}
        assert run['preset'] == b and json.loads(run['settings'])['source'] == 'both' and count(db, 'exports') == 1
        for c, exported in [(c, 1) for c in lst['items']] + [(c, 0) for c in lst['runnersUp']]:
            x = c['ss'] if db is sst else {**c, 'id': c['leaderboard_id']}   # その取り先の ID・PP・増え・自己ベスト
            r = got.pop(x['id'])
            assert (r['est_acc'], r['est_pp'], r['gain'], r['rank_up'], r['exported']) == (c['est_acc'], x['est_pp'], x['gain'], x['rank_up'], exported)
            why = json.loads(r['reason'])
            mine = db.q1('SELECT acc, timeset FROM scores WHERE leaderboard_id=? AND player_id=?', (x['id'], mine_id)) or {'acc': None, 'timeset': None}
            assert why['clear'] == c['clear'] and why['bestAcc'] == x['best_acc'] == why['atExport']['bestAcc'] == mine['acc']
            assert why['atExport']['bestTime'] == mine['timeset'] and r['kind'] == ('unplayed' if mine['acc'] is None else 'played')
        assert not got
    # 同じリストをもう一度出しても、それぞれの DB で1回に数える
    serve._api_export_file({'preset': b})
    assert [(count(db, 'recommendation_runs'), count(db, 'exports')) for db in (st, sst)] == [(1, 2), (1, 2)]
    # BeatLeader・ScoreSaber のセットの出力は、今までどおり自分の取り先の DB だけ
    serve._api_export_file({'preset': 'p1'})
    assert [count(db, 'recommendation_runs') for db in (st, sst)] == [2, 1]


def test_export_goes_on_when_the_scoresaber_record_fails(w, monkeypatch):
    rec(w)
    real, logged = review.record_export, []

    def record(store, *a, **kw):
        if store is w['sst']:
            raise RuntimeError('locked')
        return real(store, *a, **kw)
    monkeypatch.setattr(review, 'record_export', record)
    monkeypatch.setattr(serve.log, 'exception', lambda msg, *a: logged.append(msg % a))
    assert serve._api_export_file({'preset': w['b']})['text']
    assert count(w['st'], 'exports') == 1 and count(w['sst'], 'exports') == 0
    assert logged == ['scoresaber export record of %s failed' % w['b']]


def test_home_shows_each_side(w):
    st, sst, s, b = w['st'], w['sst'], w['s'], w['b']
    lst = rec(w)
    c, sm = next(c for c in lst['items'] if c['kind'] == 'played'), lst['summary']
    serve._api_export_file({'preset': b})
    later = int(time.time()) + 60
    sides = {'bl': (st, w['bl'].self_id, c['leaderboard_id'], c['best_pp'] + 30, sm['gain']),
             'ss': (sst, w['fss'].self_id, c['ss']['id'], c['ss']['best_pp'] + 50, sm['ss']['gain'])}
    for db, pid, lid, pp, _ in sides.values():   # 1回のプレイで両方とも伸びた
        with db.tx():
            db.conn.execute('UPDATE scores SET acc=0.97, pp=?, timeset=? WHERE leaderboard_id=? AND player_id=?', (pp, later, lid, pid))
        review.update(db, pid, later)
    for db, pid, lid, pp, gain in sides.values():
        run = next(r for r in views.home(db, s)['review']['runs'] if r['preset'] == b)
        assert run['presetName'] == '両方' and run['source'] == 'both' and run['counts']['improved'] == 1 and run['expectedClear']
        it = next(x for x in run['items'] if x['status'] == 'improved')
        assert (it['id'], it['pp']) == (lid, pp) and run['gain'] > 0 and run['expected'] == pytest.approx(gain)
    # ScoreSaber のセットの出力は、今までどおり ScoreSaber の表示だけ
    serve._api_export_file({'preset': w['p2']})
    assert {r['preset']: r['source'] for r in views.home(sst, s)['review']['runs']} == {b: 'both', w['p2']: 'ss'}
    assert {r['preset'] for r in views.home(st, s)['review']['runs']} == {b}
