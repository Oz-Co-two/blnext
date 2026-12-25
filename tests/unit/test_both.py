# BL＋SS のセット（両方でランクの譜面だけから作るセット。v2.2.0）: 取り先の小道具（core/sources.py）・推定の合わせ方（core/estimate/both.py）・
# 組み立て（まとめ・どちらかの増えが 0 の曲）・serve.py の振り分け（置く DB・データ無し・★の範囲の入れ直し）・課題曲リストなどほかの画面。
# 組の避け方と作り直しの順・出力の記録・ホームの振り返りは test_both_lists.py。データは test_ss_serve.py の作り物（ScoreSaber の譜面 5000+i と
# BeatLeader の LB%03d が同じ曲。ScoreSaber は 40 譜面・BeatLeader はもっと多い）。ネットに出ない
import json
import math
import time

import numpy as np
import pytest

import serve
from core import sources
from core.estimate import both, recommend as R, sspp
from core.estimate.engine import Engine, model_key
from core.settings import SettingsError
from test_ss_serve import env, ids, no_wait   # noqa: F401（fixture）


def err(fn, body):
    with pytest.raises(serve.ApiError) as e:
        fn(body)
    return e.value.code


@pytest.fixture
def w(env):
    """env に BL＋SS のセット（b）を足した物。5曲・6割はプレイ済み。ScoreSaber の2譜面（5038・5039）はランクから外し（BeatLeader だけでランクの譜面）、
    クリアの見込みが出るように、半年ほど前の挑戦の記録（易しい譜面はクリア・難しい譜面は失敗）を入れる（クールダウンには効かない古さ）"""
    with env['sst'].tx():
        env['sst'].conn.execute("UPDATE leaderboards SET status=NULL WHERE leaderboard_id IN ('5038', '5039')")
    now = int(time.time())
    with env['st'].tx():
        for i in range(40):
            for day in (150, 190):
                env['st'].conn.execute('INSERT INTO attempts(leaderboard_id, timeset, acc, end_type, modifiers) VALUES(?,?,?,?,?)',
                                       ('LB%03d' % i, now - (day + i) * 86400, 0.9, 2 if i % 3 == 0 and i > 5 or i > 33 else 1, ''))
    b = serve._api_presets_add({'name': '両方', 'copyFrom': 'p1', 'source': 'both'})['id']
    env['s'].update({'playlist_size': 5, 'played_ratio': 60}, preset=b)
    return {**env, 'b': b}


def rec(w, pid=None):
    return serve._api_recommend({'preset': pid or w['b']})


# ---- 取り先の小道具 ----

def test_source_helpers():
    v = {'source': 'both', 'player_id': '1', 'ss_player_id': '2'}
    assert sources.of(v) == 'both' and sources.of({'source': 'x'}) == 'bl' and sources.SOURCES == ('bl', 'ss')
    assert set(sources.SET_SOURCES) == {'bl', 'ss', 'both'} and sources.SET_SOURCES[0] == 'both'   # 作る順（BL＋SS が先）
    assert [sources.db_of(x) for x in ('bl', 'ss', 'both')] == ['bl', 'ss', 'bl']
    assert sources.dbs_of('both') == ('bl', 'ss') and sources.dbs_of('ss') == ('ss',)
    assert sources.player_of(v) == '1' and sources.player_of(v, 'ss') == '2' and sources.other_of('both') == 'ss'
    assert sources.other_player_key('both') is None and sources.other_player_key('bl') == 'ss_player_id'


def test_game_title_of_both():
    t = sources.game_title
    assert t('次回', 'both') == '[BL+SS] 次回' and t('[bl+ss]次回', 'both') == '[BL+SS] 次回' and t('', 'both') == '[BL+SS]'
    # 違う取り先の印は名前の一部（頭が似ていても切り落とさない）
    assert t('[BL] 次回', 'both') == '[BL+SS] [BL] 次回' and t('[BL+SS] 次回', 'bl') == '[BL] [BL+SS] 次回'
    with pytest.raises(KeyError):   # 知らない取り先に、黙って [BL] を付けない
        t('次回', 'zz')


def test_model_is_shared_with_beatleader_sets():
    v = dict.fromkeys(('pool_above', 'pool_below', 'pool_max', 'min_scores', 'self_half_life_days', 'min_overlap', 'overlap_shrink', 'top_similar'), 1)

    def key(src):
        return model_key({**v, 'player_id': '1', 'ss_player_id': '2', 'source': src})
    assert key('both') == key('bl') != key('ss')


# ---- 推定の合わせ方（手で計算した値と比べる） ----

class FlatDist:
    """どの自己ベストも 25% の確率で超えず、超えた時は必ず精度 95% になる分布（増えの期待値を手で計算できる）"""
    made = []

    def __init__(self, est, has_self):
        FlatDist.made.append((est, has_self))

    def cdf(self, x):
        return 0.25

    def ppf(self, q):
        return 0.95


def test_ss_part_by_hand(monkeypatch):
    monkeypatch.setattr(R, 'AccDist', FlatDist)
    monkeypatch.setattr(sspp, 'pp_func_of_row', lambda lb: lambda acc: 8000 * (acc - 0.9))   # 95% で 400・92% で 160
    lb = {'leaderboard_id': '5001', 'stars': 7.5}
    total = R.Gain([300, 200])                                        # 総PP ＝ 300 + 0.965 × 200 = 493
    side = both.Side('2', 5000.0, 10, np.array([4990.0, 5100.0, 5147.0, 5148.0]))
    c = {'center': 0.93, 'has_self': True, 'est_acc': 0.92, 'acc_cap': None}
    row = {'acc': 0.9, 'pp': 200, 'modifiers': '', 'timeset': 5}
    FlatDist.made.clear()
    x = both.ss_part(c, lb, row, total, side)
    # 200 の曲が 400 になる: 400 + 0.965 × 300 = 689.5 → +196.5。超える見込み 75% を掛けて 147.375
    assert x['p_up'] == 0.75 and x['gain_up'] == pytest.approx(196.5) and x['gain'] == pytest.approx(147.375)
    assert x['est_pp'] == pytest.approx(160) and x['rank_up'] == 2    # 5000 → 5147.375 の間に2人（5148 は抜けない）
    assert (x['id'], x['stars'], x['best_acc'], x['best_pp'], x['best_time']) == ('5001', 7.5, 0.9, 200, 5)
    assert FlatDist.made == [(0.93, True)]                            # 幅は BeatLeader の推定の物（切る前の推定が中心・自分の結果がある曲）
    # ScoreSaber に自己ベストが無い: 必ず「超える」。400 + 0.965 × 300 + 0.965² × 200 − 493
    x = both.ss_part(c, lb, None, total, side)
    g = 400 + 0.965 * 300 + 0.965 ** 2 * 200 - 493
    assert x['p_up'] is None and x['gain'] == pytest.approx(g) and x['best_acc'] is None and x['best_pp'] is None
    # NF の自己ベストは無い物とみなす（PP は 0 なので足すだけ）
    x = both.ss_part(c, lb, {**row, 'pp': 0, 'modifiers': 'NF'}, total, side)
    assert x['p_up'] is None and x['gain'] == pytest.approx(g) and x['best_acc'] == 0.9
    # 精度の上限: BeatLeader の上限で切る（93% で 240PP: 300 + 0.965 × 240 − 493 = 38.6）。自己ベストが上限以上なら 0
    cap = {**c, 'acc_cap': {'acc': 0.93}}
    assert both.ss_part(cap, lb, row, total, side)['gain_up'] == pytest.approx(300 + 0.965 * 240 - 493)
    x = both.ss_part(cap, lb, {**row, 'acc': 0.94}, total, side)
    assert x['gain'] == 0 and x['p_up'] == 0 and x['rank_up'] == 0


def test_estimate_joins_and_sorts(w):
    s, view = w['s'], w['s'].view(w['b'])
    model, est = serve._engine(view).get(view)
    bl_model, bl = serve.ENGINE.get(view)
    before = json.dumps(bl, default=str)
    in_ss = {r['hash'] for r in w['sst'].q('SELECT hash FROM leaderboards WHERE status=3')}
    common = {c['leaderboard_id'] for c in bl if c['hash'] in in_ss}
    assert {c['leaderboard_id'] for c in est} == common and 0 < len(common) < len(bl)     # 両方でランクの譜面だけ
    by = {c['leaderboard_id']: c for c in bl}
    k = float(s.values(w['b'])['clear_factor'])
    assert k > 0 and any(c['clear'] not in (None, 1.0) for c in est)
    for c in est:
        b, x = by[c['leaderboard_id']], c['ss']
        assert x['id'] == str(5000 + int(c['leaderboard_id'][2:]))
        assert {a: v for a, v in c.items() if a not in ('ss', 'score')} == {a: v for a, v in b.items() if a != 'score'}   # ほかは BeatLeader の推定のまま
        mul = 1.0 if c['clear'] is None else 1 - k * (1 - c['clear'])
        assert c['score'] == pytest.approx(math.sqrt(c['gain'] * x['gain']) * c['confidence'] * mul)
    assert [c['score'] for c in est] == sorted((c['score'] for c in est), reverse=True)
    assert 'ss' not in bl[0] and json.dumps(serve.ENGINE.get(view)[1], default=str) == before   # BeatLeader のセットと共有する推定は書き換えない
    assert model.ss.player_id == w['fss'].self_id and model.ss.rank == 15 and bl_model.ss is None and model.my_scores is bl_model.my_scores


def test_old_pb_estimate_carries_over(w):
    # 1日だけクリアした昔の自己ベストの直し（recommend.py の R6）は BeatLeader の推定に入り、BL＋SS のセットでも同じ推定・幅の中心を使う。
    # ScoreSaber のセットは、挑戦の記録が無いので変わらない
    now = int(time.time())
    lid = 'LB009'                                    # 挑戦の記録は失敗だけ（クリアした日は自己ベストの日だけ）
    s, view, ss_view = w['s'], w['s'].view(w['b']), w['s'].view(w['p2'])
    ss_before = json.dumps(serve._engine(ss_view).get(ss_view)[1], default=str)
    old = {c['leaderboard_id']: c for c in serve._engine(view).get(view)[1]}[lid]
    assert 'old' not in old['flags']                 # 作り物の自己ベストは挑戦の記録の始まりより前
    with w['st'].tx():
        w['st'].conn.execute('UPDATE scores SET timeset=? WHERE leaderboard_id=? AND player_id=?', (now - 200 * 86400, lid, w['bl'].self_id))
    w['st'].set_meta('self_scores_synced_at', 1)     # データが変わった印
    c = {c['leaderboard_id']: c for c in serve._engine(view).get(view)[1]}[lid]
    b = {c['leaderboard_id']: c for c in serve.ENGINE.get(view)[1]}[lid]
    assert 'old' in c['flags'] and c['parts']['r6'] > 0 and 'r4' not in c['parts']
    assert c['est_acc'] == b['est_acc'] and c['center'] == b['center'] and c['parts'] == b['parts']
    assert c['ss']['est_pp'] == pytest.approx(sspp.pp(c['est_acc'], c['ss']['stars']))
    assert json.dumps(serve._engine(ss_view).get(ss_view)[1], default=str) == ss_before


def test_duplicated_map_uses_the_one_with_my_score(w):
    sst = w['sst']
    with sst.tx():   # 同じ譜面（hash・モード・難易度）の行が3つ: 自分のスコアのある 5001 を使う
        r = dict(sst.q1("SELECT * FROM leaderboards WHERE leaderboard_id='5001'"))
        for lid in ('4', '9999999'):
            q = {**r, 'leaderboard_id': lid, 'stars': 1.0}
            sst.conn.execute('INSERT INTO leaderboards(%s) VALUES(%s)' % (','.join(q), ','.join('?' * len(q))), tuple(q.values()))
    view = w['s'].view(w['b'])
    got = {c['leaderboard_id']: c['ss']['id'] for c in serve._engine(view).get(view)[1]}
    assert got['LB001'] == '5001'


def test_results_are_kept_until_the_data_changes(w, monkeypatch):
    view, eng, made = w['s'].view(w['b']), serve._both_engine(), []
    real = both.estimate
    monkeypatch.setattr(both, 'estimate', lambda *a: made.append(1) or real(*a))
    a = eng.get(view)
    assert eng.get(view) is a and eng.get(w['s'].view('p1'))[1] is a[1] and len(made) == 1   # 計算の設定が同じなら1回
    w['sst'].set_meta('last_run_at', 1)            # ScoreSaber のデータが変わった
    assert eng.get(view) is not a and len(made) == 2
    w['st'].set_meta('self_scores_synced_at', 1)   # BeatLeader のデータが変わった
    b = eng.get(view)
    assert len(made) == 3
    w['s'].update({'clear_factor': 0}, preset=w['b'])
    c = eng.get(view)
    assert len(made) == 4 and [x['score'] for x in c[1]] != [x['score'] for x in b[1]]
    w['s'].update({'ss_player_id': '7001'})        # 取得していない人に替えた
    assert eng.get(view) == (None, [])


# ---- 組み立て ----

def test_list_and_summary(w):
    r = rec(w)
    assert r['hasData'] and r['source'] == 'both' and r['gameTitle'].startswith('[BL+SS] ') and len(r['items']) == 5
    assert all(i.startswith('LB') for i in ids(r['items'])) and all(c['gain'] > 0 and c['ss']['gain'] > 0 for c in r['items'] + r['runnersUp'])

    def outlook(gain_of):
        return sum(gain_of(c) * (1.0 if c['clear'] is None else c['clear']) for c in r['items'])
    sm = r['summary']
    assert sm['gain'] == pytest.approx(outlook(lambda c: c['gain'])) and sm['ss']['gain'] == pytest.approx(outlook(lambda c: c['ss']['gain']))
    me = w['sst'].q1('SELECT pp, country_rank FROM players WHERE is_self=1')
    assert sm['ss']['rank'] == me['country_rank'] == 15 and sm['ss']['newPp'] == pytest.approx(me['pp'] + sm['ss']['gain'])
    over = w['sst'].q1('SELECT COUNT(*) AS n FROM players WHERE pp>? AND pp<=?', (me['pp'], me['pp'] + sm['ss']['gain']))['n']
    assert sm['ss']['passed'] == over > 0 and sm['ss']['newRank'] == 15 - over
    # 自己ベストの JD は BeatLeader のセットと同じく読める。BeatLeader・ScoreSaber のセットの中身は変わらない
    assert all('jd_state' in c for c in r['items'] if c['kind'] == 'played')
    assert 'ss' not in rec(w, 'p1')['summary'] and all(c['ss'] is None for c in rec(w, 'p1')['items'] + rec(w, w['p2'])['items'])


def test_no_gain_on_either_side_is_left_out(w):
    sst = w['sst']
    lid = next(c['leaderboard_id'] for c in rec(w)['items'] if c['kind'] == 'played')
    with sst.tx():   # ScoreSaber だけ、もう伸びない自己ベストがある
        sst.conn.execute('UPDATE scores SET acc=0.9999 WHERE leaderboard_id=? AND player_id=?', (str(5000 + int(lid[2:])), w['fss'].self_id))
        sst.conn.execute("UPDATE meta SET value='5' WHERE key='last_run_at'")
    r = serve._api_recommend_rebuild({'preset': w['b']})
    assert lid not in ids(r['items']) + ids(r['runnersUp'])
    assert next(c for c in serve.ENGINE.get(w['s'].view(w['b']))[1] if c['leaderboard_id'] == lid)['gain'] > 0
    r = serve._api_recommend_action({'preset': w['b'], 'action': 'pin', 'id': lid})   # 固定は入る
    c = next(c for c in r['items'] if c['leaderboard_id'] == lid)
    assert c['ss']['gain'] == 0 and c['gain'] > 0


def test_star_range_uses_beatleader_stars(w):
    with w['sst'].tx():   # ScoreSaber の★を、範囲とまったく違う所へ（作り物の★は BeatLeader と近い）
        w['sst'].conn.execute('UPDATE leaderboards SET stars=stars+5')
    view = w['s'].view(w['b'])
    xs = sorted(c['stars'] for c in serve._engine(view).get(view)[1])
    lo, hi = round(xs[8], 1), round(xs[25], 1)
    w['s'].update({'star_min': lo, 'star_max': hi}, preset=w['b'])
    r = rec(w)
    assert r['items'] and all(lo <= c['stars'] <= hi < c['ss']['stars'] for c in r['items'])


# ---- 置く場所・比べ方・データ無し ----

def test_everything_of_the_set_is_in_the_beatleader_db(w):
    st, sst, b = w['st'], w['sst'], w['b']
    top = rec(w)['items'][0]
    assert st.q1('SELECT 1 AS x FROM rec_lists WHERE preset=?', (b,)) and not sst.q1('SELECT 1 AS x FROM rec_lists WHERE preset=?', (b,))
    serve._api_recommend_action({'preset': b, 'action': 'pin', 'id': 'LB010'})
    assert st.q1("SELECT preset FROM user_marks WHERE leaderboard_id='LB010'")['preset'] == b and not sst.q('SELECT * FROM user_marks')
    assert err(serve._api_recommend_action, {'preset': b, 'action': 'pin', 'id': '5010'}) == 'bad-request'
    # ScoreSaber のセットで「今後出さない」にした曲も、保存したリストから抜け、作り直しても出ない
    rec(w, w['p2'])
    serve._api_recommend_action({'preset': w['p2'], 'action': 'never', 'id': top['ss']['id']})
    assert top['leaderboard_id'] not in ids(rec(w)['items']) + ids(serve._api_recommend_rebuild({'preset': b})['items'])


def test_list_settings_have_both_players(w):
    conf = json.loads(serve._list_settings(w['s'].view(w['b'])))
    assert conf['player_id'] and conf['ss_player_id'] and conf['source'] == 'both'


def test_pending_sees_the_scoresaber_gain(w):
    xs = rec(w)['items']
    changed = [{**xs[0], 'ss': {**xs[0]['ss'], 'gain': xs[0]['ss']['gain'] + 1}}] + xs[1:]
    assert serve._pending({'list': {'items': xs}}, {'items': xs}) is None
    assert serve._pending({'list': {'items': xs}}, {'items': changed})['same'] is True


def test_no_data(w, monkeypatch):
    b = w['b']
    rec(w)
    w['sst'].set_meta('realm', '1')   # 前の枠のデータのまま
    assert rec(w) == {'hasData': False, 'preset': b, 'source': 'both'}
    w['sst'].set_meta('realm', str(serve.ssapi.REALM))
    assert rec(w)['hasData']
    w['s'].update({'ss_player_id': '7001'})   # 選び直した直後（まだ取得していない人）
    assert rec(w)['hasData'] is False and serve._api_recommend_replays({'preset': b})['hasData'] is False
    assert err(serve._api_export_file, {'preset': b}) == 'nothing-to-export'
    w['s'].update({'ss_player_id': ''})       # ScoreSaber のプレイヤーを外した
    assert rec(w)['hasData'] is False and rec(w, 'p1')['hasData']
    assert [x['error'] for x in serve._rebuild_all()['failed'] if x['preset'] == b] == ['no-ss-player']
    monkeypatch.setattr(serve, '_ss_if_any', lambda: None)   # ScoreSaber の DB がまだ無い
    assert rec(w)['hasData'] is False


def test_warm_engine_makes_the_both_estimate(w):
    serve.warm_engine()
    assert len(serve._both_engine()._kept) == 1


def test_replaced_engine_is_followed(w, monkeypatch):
    a = serve._both_engine()
    assert serve._both_engine() is a
    monkeypatch.setattr(serve, 'ENGINE', Engine(w['st'], w['s']))
    assert serve._both_engine() is not a and serve._both_engine().engine is serve.ENGINE


# ---- 取り先を選ぶ・切り替える ----

def test_only_with_a_scoresaber_player(env):
    env['s'].update({'ss_player_id': ''})
    assert err(serve._api_settings_save, {'preset': 'p1', 'changes': {'source': 'both'}}) == 'no-ss-player'
    assert err(serve._api_presets_add, {'name': 'x', 'source': 'both'}) == 'no-ss-player'
    assert err(serve._api_settings_save, {'preset': 'p1', 'changes': {'source': 'xx'}}) == 'bad-value'
    r = serve._api_settings_save({'preset': 'p1', 'changes': {'source': 'both', 'ss_player_id': env['fss'].self_id}})   # 一緒に入れる時はよい
    assert r['values']['source'] == 'both' and r['gameTitle'].startswith('[BL+SS]')


def test_star_range_is_kept_between_beatleader_and_both(env):
    s = env['s']
    s.update({'star_min': 4.1, 'star_max': 6.2}, preset='p1')
    for src in ('both', 'bl'):   # どちらも BeatLeader の★
        r = serve._api_settings_save({'preset': 'p1', 'changes': {'source': src}})
        assert r['stars']['kept'] and (r['values']['star_min'], r['values']['star_max']) == (4.1, 6.2)
    b = serve._api_presets_add({'name': 'b', 'copyFrom': 'p1', 'source': 'both'})['id']
    assert s.values(b)['star_min'] == 4.1
    for a, to in (('both', 'ss'), ('ss', 'both')):   # ★の目盛りが変わる時は入れ直す
        s.update({'source': a, 'star_min': 4.1, 'star_max': 6.2}, preset=b)
        r = serve._api_settings_save({'preset': b, 'changes': {'source': to}})
        got = r['values']['star_min'], r['values']['star_max']
        assert not r['stars']['kept'] and got == (r['stars']['min'], r['stars']['max']) != (4.1, 6.2)


def test_no_difficulty_set_of_both(w):
    s = w['s']
    assert err(serve._api_presets_difficulty_set, {'copyFrom': 'p1', 'source': 'both'}) == 'bad-value'
    with pytest.raises(SettingsError):
        s.add_difficulty_presets('p1', source='both')
    n = len(s.presets())
    r = serve._api_presets_difficulty_set({'copyFrom': w['b']})   # BL＋SS のセットを写す時は BeatLeader
    assert len(s.presets()) == n + 2 and {s.values(i)['source'] for i in r['ids']} == {'bl'}
    assert {s.values(i)['output_filename'] for i in r['ids']} == {'blnext-steady.bplist', 'blnext-challenge.bplist'}


def test_set_that_uses_scoresaber(w):
    """ScoreSaber のセットが無くても、BL＋SS のセットがあれば印を出し、「ScoreSaber も使いますか？」と聞かない"""
    s = w['s']
    s.delete_preset(w['p2'])
    s.update({'ss_player_id': ''})
    assert serve._ss_used() and serve._src_marks(s.values()) and not serve._ss_ask(s.values())


# ---- ほかの画面・課題曲リスト ----

def test_other_screens_use_the_beatleader_side(w, monkeypatch):
    s, b = w['s'], w['b']
    assert [(x['source'], x['ids']) for x in serve._similar_groups(b)] == [('bl', ['p1', b]), ('ss', [w['p2']])]
    p = next(p for p in serve._api_similar({'preset': b})['players'] if p['overlap'])
    assert serve._api_similar_compare({'preset': b, 'id': p['id']})['source'] == 'bl'
    rec(w)
    lid = serve._api_practice_create({'name': '課題'})['id']
    got = serve._api_practice_set_songs({'id': lid, 'preset': b})
    assert got['source'] == 'bl' and len(got['songs']) == 5
    s.archive_preset(b, 1)
    a = serve._api_presets_archived({})['archived'][0]
    assert a['source'] == 'both' and a['songs'] == 5


def test_practice_estimate_prefers_the_beatleader_set(w):
    s, b = w['s'], w['b']
    s.reorder_presets([b, w['p2'], 'p1'])
    src, est = serve._practice_est()
    assert src == 'bl' and est is serve.ENGINE.get(s.view('p1'))[1]
    s.delete_preset('p1')   # BL＋SS のセットだけでも、BeatLeader のランクの全部の曲の推定を使う
    src, est = serve._practice_est()
    assert src == 'bl' and 'LB039' in {c['leaderboard_id'] for c in est} and 'ss' not in est[0]
