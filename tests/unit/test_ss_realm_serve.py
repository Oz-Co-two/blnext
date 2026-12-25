# ScoreSaber の枠を切り替えた後（前の枠 → PPv3。serve.py の ss_realm_followup・_after_ss_switch・_ss_switch_due、core/settings.py の move_star_ranges）:
# ★の範囲の入れ直し（自動で入れた範囲のまま・利用者が決めた範囲・範囲なし・アーカイブ。1回だけ）・リストの作り直し（BeatLeader には触らない）・知らせ・途中で落ちた時の
# 続き・起動時の自動の取得。切り替えそのものは test_ss_realm.py。作り物の BeatLeader と ScoreSaber で、ネットに出ない
import json
import threading
import time

import pytest

import serve
from core.estimate.assemble import auto_star_ranges
from core.estimate.engine import Engine
from core.fetch import scoresaber as ss, ss_refresh
from core.fetch.http import BLClient
from core.fetch.refresh import Refresher
from core.fetch.scoresaber import SSClient
from core.settings import DIFFICULTY, Settings, SettingsError
from core.store.db import Store
from fakebl import FakeBL
from fakess import FakeSS
from test_ss_realm import old_frame
from test_ss_serve import no_wait   # noqa: F401（fixture）


@pytest.fixture
def env(tmp_path, monkeypatch):
    """BeatLeader のデータと、前の枠の ScoreSaber のデータ。セット: p1（BeatLeader）・着実（自動で入れた★の範囲のまま）と標準（段階は標準だが範囲は自分で
    決めた）の ScoreSaber の組・カスタム（範囲あり）・範囲なし・しまった標準（自動の範囲から少しだけずれている）と、しまったカスタム。
    どのセットにも保存したリストがある"""
    bl, fss = FakeBL(), FakeSS(n_maps=60)
    d = tmp_path / 'app'
    st = Store(str(d / 'data' / 'blnext.db'))
    sst = Store(str(d / 'data' / 'blnext-ss.db'), source='ss')
    s = Settings(str(d / 'config'))
    s.update({'player_id': bl.self_id, 'ss_player_id': fss.self_id, 'pool_above': 10, 'pool_below': 10, 'min_scores': 10, 'min_overlap': 5,
              'max_map_age_years': 0, 'challenge_max': 3, 'exclude_other_sets': False, 'playlist_size': 5, 'star_min': 4, 'star_max': 7})
    for k, v in (('SETTINGS', s), ('STORE', st), ('ENGINE', Engine(st, s)), ('SS_STORE', sst), ('SS_ENGINE', Engine(sst, s)), ('SESSION', {}),
                 ('DATA_DIR', str(d))):
        monkeypatch.setattr(serve, k, v)
    r = Refresher(st, s, lambda: BLClient('t', opener=bl), ss_store=sst, ss_client_factory=lambda: SSClient('t', opener=fss),
                  before_finish=lambda x: serve._after_ss_switch(x))
    monkeypatch.setattr(serve, 'REFRESHER', r)
    old_frame(r, sst, monkeypatch)
    sst.set_meta('realm_note', None)

    def add(name, archived=False, **vals):
        pid = s.add_preset(name, copy_from='p1')
        s.update({'source': 'ss', **vals}, preset=pid)
        serve._lists(s.view(pid), rebuild=True)
        if archived:
            s.archive_preset(pid, 1)
        return pid
    tmp = add('範囲を調べる')
    model, est = serve.SS_ENGINE.get(s.view(tmp))
    auto = auto_star_ranges(est, model, ['Standard'])           # 前の★で求めた、段階ごとの範囲
    s.delete_preset(tmp)
    (lo, hi), top = auto['standard'], auto['steady'][1]
    e = {'steady': add('着実', **DIFFICULTY['steady'], exclude_other_sets=True, star_min=0, star_max=top),
         'standard': add('標準', **DIFFICULTY['standard'], exclude_other_sets=True, star_min=3.5, star_max=6),
         'custom': add('カスタム', star_min=4.5, star_max=6),
         'none': add('範囲なし', star_min=0, star_max=0),
         'arc': add('しまった標準', archived=True, **DIFFICULTY['standard'], star_min=round(lo + 0.2, 1), star_max=round(hi + 0.3, 1)),
         'arc2': add('しまったカスタム', archived=True, star_min=0, star_max=6)}
    serve._lists(s.view('p1'), rebuild=True)
    yield {**e, 'st': st, 'sst': sst, 's': s, 'bl': bl, 'fss': fss, 'r': r}
    st.close()
    sst.close()


SS_SETS = ('steady', 'standard', 'custom', 'none')


def ranges(env):
    ps = env['s'].presets() + env['s'].presets(archived=True)
    by = {p['id']: (p['values']['star_min'], p['values']['star_max']) for p in ps}
    return {k: by[env[k]] for k in SS_SETS + ('arc', 'arc2')}


def lists(st):
    return {r['preset']: (r['made_at'], r['settings'], r['payload']) for r in st.q('SELECT * FROM rec_lists')}


def stars_in(env, key):
    row = env['sst'].q1('SELECT payload FROM rec_lists WHERE preset=?', (env[key],))
    return [c['stars'] for c in json.loads(row['payload'])['items']]


def notices(p):
    return [x['code'] for x in p['notices']]


def expected(env):
    """入れ直した後の範囲（自動で入れた範囲のままのセットは自己ベストの★から・自分で決めた範囲のセットは前の★と新しい★の対応から）"""
    s, fss = env['s'], env['fss']
    model, est = serve.SS_ENGINE.get(s.view(env['steady']))
    auto = auto_star_ranges(est, model, ['Standard'])
    table = ss_refresh.star_table([(fss.old_stars(lb), v) for lb, v, _ in fss.maps])
    new = lambda x: round(ss_refresh.new_star(table, x), 1)
    return {'steady': auto['steady'], 'standard': (new(3.5), new(6)), 'custom': (new(4.5), new(6)), 'none': (0, 0), 'arc': auto['standard'],
            'arc2': (0, new(6))}


def test_ranges_and_lists_are_remade_once(env):
    s, st, sst, fss = env['s'], env['st'], env['sst'], env['fss']
    was, bl_values, bl_lists = ranges(env), s.values('p1'), lists(st)
    p = env['r'].run_sync()
    assert p['error'] is None and p['warnings'] == [] and notices(p) == ['ss-ppv3']
    got = ranges(env)
    assert got == expected(env), got['none'] == was['none']
    assert {k for k in got if got[k] == was[k]} == {'none'}, (was, got)
    assert got['custom'][0] == pytest.approx((4.5 - 1.5) / 0.7, abs=0.06) and got['custom'][1] == pytest.approx((6 - 1.5) / 0.7, abs=0.06)   # 作り物の★の対応
    # BeatLeader のセットの値・リストは変わらない
    assert s.values('p1') == bl_values and lists(st) == bl_lists
    # 使っているセットのリストは新しい★と範囲で作り直した物（組は交互に＝「全部のセットを作り直す」と同じ）
    for k in SS_SETS:
        lo, hi = got[k]
        xs = stars_in(env, k)
        assert xs and all((not lo or x >= lo) and (not hi or x <= hi) for x in xs) and set(xs) <= {v for _, v, _ in fss.maps}
        d = serve._api_recommend({'preset': env[k]})
        assert d['pending'] is None and [c['stars'] for c in d['items']] == xs
    now = lists(sst)
    songs = {k: {c['hash'] for c in json.loads(now[env[k]][2])['items']} for k in ('steady', 'standard')}
    assert not songs['steady'] & songs['standard']
    serve._rebuild_all(('ss',))
    assert {k: v[2] for k, v in lists(sst).items()} == {k: v[2] for k, v in now.items()}
    # しまったセットのリストは作り直さないが、戻した時に前の★のまま出ない
    assert now[env['arc']][1] is None
    s.restore_preset(env['arc'])
    d = serve._api_recommend({'preset': env['arc']})
    assert all(c['stars'] in {v for _, v, _ in fss.maps} for c in d['items'])
    s.archive_preset(env['arc'], 2)
    # もう一度取っても、範囲も知らせも無い
    assert sst.meta('realm_todo') is None and sst.meta('realm_note') is None
    s.update({'star_min': 1.1, 'star_max': 2.2}, preset=env['custom'])
    p = env['r'].run_sync()
    assert notices(p) == [] and ranges(env) == {**got, 'custom': (1.1, 2.2)}


def test_which_ranges_are_still_automatic(env):
    # 自動で入れた範囲のままのセットだけ、段階の範囲で入れ直す。段階は同じでも、利用者が広げた・動かした範囲は訳して残す
    s = env['s']
    x = ss_refresh.SSRefresh(None, env['sst'], None, s)
    x.pid = env['fss'].self_id
    auto = lambda: set(x._auto_sets(s.presets() + s.presets(archived=True), int(time.time()))) - {'p1'}
    assert auto() == {env['steady'], env['arc']}
    top = s.values(env['steady'])['star_max']
    for v, ok in (({'star_max': round(top + 0.3, 1)}, True), ({'star_max': round(top + 0.4, 1)}, False), ({'star_max': top, 'star_min': 1}, False),
                  ({'star_min': 0}, True), ({'challenge_max': 9}, False)):   # 最後は段階を変えた（カスタム）
        s.update(v, preset=env['steady'])
        assert (env['steady'] in auto()) == ok, v
    env['sst'].conn.execute('DELETE FROM scores WHERE player_id=?', (x.pid,))
    assert auto() == set()                                      # 自己ベストが無い（段階の範囲を求められない）


def test_done_before_the_screen_is_told(env, monkeypatch):
    # 画面は取得が終わったと知ると描き直す: 入れ直しは、その前に済んでいる（段階も出す）
    seen, real = [], serve._rebuild_all

    def rebuild(only=None):
        p = env['r'].progress()
        seen.append((only, p['running'], p['ss'] and p['ss']['phase'], ranges(env)['custom']))
        return real(only)
    monkeypatch.setattr(serve, '_rebuild_all', rebuild)
    p = env['r'].run_sync()
    assert seen == [(('both', 'ss'), True, 'ssLists', ranges(env)['custom'])] and not p['running'] and p['ss'] is None


@pytest.mark.parametrize('where', ['before-settings', 'before-lists'])
def test_interrupted_followup_is_finished_once(env, monkeypatch, where):
    # ★の範囲・リストの入れ直しの途中で落ちた: 続きは次の起動・取得・リストを開いた時に。もう変えた範囲をもう一度は変えない
    def boom(*a, **kw):
        raise RuntimeError('down')
    was = ranges(env)
    with monkeypatch.context() as m:
        m.setattr(*((env['s'], 'move_star_ranges') if where == 'before-settings' else (serve, '_rebuild_all')), boom)
        p = env['r'].run_sync()
    assert p['error'] is None and notices(p) == [] and 'plan' in env['sst'].meta_json('realm_todo')
    done = ranges(env)
    assert done == (was if where == 'before-settings' else expected(env))
    assert not serve._ss_switch_due(env['s'].values())         # データは取り終えているので、取り直さない
    monkeypatch.setattr(serve, 'warm_engine', lambda: None)
    serve.start_warm().join(60)                                 # 次の起動
    assert ranges(env) == expected(env) and env['sst'].meta('realm_todo') is None
    assert all(c['stars'] in {v for _, v, _ in env['fss'].maps} for c in serve._api_recommend({'preset': env['custom']})['items'])
    assert notices(env['r'].run_sync()) == ['ss-ppv3'] and notices(env['r'].run_sync()) == []   # 知らせは次の取得の後に1回


def test_opening_a_list_finishes_the_followup(env, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(serve, '_rebuild_all', lambda only=None: 1 / 0)
        env['r'].run_sync()
    assert env['sst'].meta('realm_todo')
    d = serve._api_recommend({'preset': env['steady']})
    assert env['sst'].meta('realm_todo') is None and d['pending'] is None and ranges(env) == expected(env)


def test_stopped_fetch_waits_for_the_next_one(env, monkeypatch):
    # 切り替えの後の取り直しの途中でやめた: まだ範囲もリストも入れ直さず、次に起動した時は間隔に関係なく取る
    was = ranges(env)
    with monkeypatch.context() as m:
        m.setattr(ss_refresh.SSRefresh, '_fetch_pool', lambda self, *a: (env['r'].cancel(), self.c.get('/x')))
        p = env['r'].run_sync()
    assert p['cancelled'] and notices(p) == [] and ranges(env) == was and env['sst'].meta('realm') == '2'
    v = env['s'].values()
    env['st'].set_meta('last_run_at', int(serve.time.time()))
    monkeypatch.delenv('BLN_NO_NET', raising=False)
    assert serve._ss_switch_due(v) and serve.should_auto_refresh(v)
    env['s'].update({'star_min': 2, 'star_max': 3.3}, preset=env['custom'])   # その間に利用者が変えたセット（新しい★で決めた物）は変えない
    p = env['r'].run_sync()
    assert notices(p) == ['ss-ppv3'] and ranges(env) == {**expected(env), 'custom': (2, 3.3)}
    assert not serve.should_auto_refresh(env['s'].values())


def test_notice_waits_for_a_good_fetch(env):
    # BeatLeader が失敗した回（その知らせが出る）: ScoreSaber の入れ直しは済ませ、知らせは次にうまくいった時に
    fetch = env['r']._fetch_self_scores
    env['r']._fetch_self_scores = lambda *a, **kw: 1 / 0
    p = env['r'].run_sync()
    assert p['error'] == 'internal' and notices(p) == [] and ranges(env) == expected(env)
    env['r']._fetch_self_scores = fetch
    assert notices(env['r'].run_sync()) == ['ss-ppv3']


def test_auto_refresh_for_old_data(env, monkeypatch):
    # 前の枠のデータのまま: 前回の取得から間が短くても自動で取る。ScoreSaber を使っていなければ・ネットに出ない設定なら取らない
    env['st'].set_meta('last_run_at', int(serve.time.time()))
    v = env['s'].values()
    assert not serve.should_auto_refresh(v)                     # BLN_NO_NET=1（テスト）
    monkeypatch.delenv('BLN_NO_NET', raising=False)
    assert serve.should_auto_refresh(v) and not serve.should_auto_refresh({**v, 'ss_player_id': ''})
    env['r'].run_sync()
    assert not serve.should_auto_refresh(env['s'].values())


def test_old_data_is_not_ready_for_the_setup(env):
    # ScoreSaber の準備: 前の枠のデータは「もう取ってある」に数えない（取得を飛ばして、前の★でセットを作らない）
    sid = env['fss'].self_id
    assert serve.ss_last_run_at(sid) is None and serve._api_ss_setup_start({'id': sid}) == {'fetched': False}
    with pytest.raises(serve.ApiError) as e:
        serve._api_ss_setup_lists({})
    assert e.value.code == 'no-ss-data'
    env['r'].run_sync()
    assert serve.ss_last_run_at(sid) and serve._api_ss_setup_start({'id': sid}) == {'fetched': True}


def test_list_opens_even_if_the_followup_fails(env, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(env['s'], 'move_star_ranges', lambda c: 1 / 0)
        env['r'].run_sync()
        d = serve._api_recommend({'preset': env['custom']})
    assert d['hasData'] and env['sst'].meta('realm_todo')


def test_new_people_have_nothing_to_switch(tmp_path, monkeypatch, env):
    # 初めて ScoreSaber を取る人: 範囲も変えず、知らせも無い
    sst = Store(str(tmp_path / 'fresh' / 'ss.db'), source='ss')
    monkeypatch.setattr(serve, 'SS_STORE', sst)
    monkeypatch.setattr(serve, 'SS_ENGINE', Engine(sst, env['s']))
    was = ranges(env)
    env['r'].ss_store = sst
    p = env['r'].run_sync()
    assert notices(p) == [] and ranges(env) == was and sst.meta('realm') == '2' and sst.meta('realm_at') is None
    sst.close()


def test_followup_runs_only_once_at_a_time(env, monkeypatch):
    # 取得の終わりとリストを開く操作が重なっても、入れ直しは1回
    calls, real = [], serve._rebuild_all
    with monkeypatch.context() as m:
        m.setattr(serve, '_rebuild_all', lambda only=None: 1 / 0)
        env['r'].run_sync()
    monkeypatch.setattr(serve, '_rebuild_all', lambda only=None: (calls.append(only), real(only))[1])
    ths = [threading.Thread(target=serve.ss_realm_followup) for _ in range(4)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(60)
    assert calls == [('both', 'ss')]


def test_range_keeps_its_order_after_rounding(env, monkeypatch):
    # 対応表で訳すと下限と上限が同じになる狭い範囲: 下限 < 上限を保つ。★の上限（設定の一番上）は超えない
    s = env['s']
    v = {'stars': [[1, 1], [2, 2], [3, 2.01], [4, 2.02], [15, 14]], 'sets': {env['custom']: [3, 4], env['none']: [0, 15]},
         'auto': [env['custom']]}                               # 自動の範囲のままでも、データが足りなければ対応表で訳す
    s.update({'star_min': 3, 'star_max': 4}, preset=env['custom'])
    s.update({'star_min': 0, 'star_max': 15}, preset=env['none'])
    monkeypatch.setattr(serve, 'auto_star_ranges', lambda *a, **kw: None)
    got = serve._realm_ranges(v)
    assert got == {env['custom']: [1.9, 2.0], env['none']: [0, 14.0]}
    v['stars'][-1] = [14, 14.5]
    assert serve._realm_ranges(v)[env['none']] == [0, 15]


def test_move_star_ranges(env):
    s, custom, arc = env['s'], env['custom'], env['arc2']
    s.move_star_ranges({custom: ((4.5, 6), (4.1, 6.2)), arc: ((0, 6), (0, 6.2)), 'p1': ((1, 2), (3, 4)), 'p99': ((0, 1), (0, 2))})
    assert ranges(env)['custom'] == (4.1, 6.2) and ranges(env)['arc2'] == (0, 6.2) and s.values('p1')['star_max'] == 7
    s.move_star_ranges({custom: ((4.5, 6), (1, 2))})            # もう変わっている
    assert ranges(env)['custom'] == (4.1, 6.2)
    with pytest.raises(SettingsError):
        s.move_star_ranges({custom: ((4.1, 6.2), (9, 2))})
    assert ss.REALM == 2
