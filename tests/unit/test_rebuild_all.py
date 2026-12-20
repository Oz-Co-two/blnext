# 全部のセットを作り直す（serve.py の _rebuild_all・recommend/rebuild-all。2026-12-16）: 取り先ごとに組のセットが2つ以上あれば交互に選び直し（_draft）、
# 残りは1つずつ（個別の「作り直す」と同じ）。1つが作れなくても残りは続ける・アーカイブしたセットは変えない・出力はしない。
# 準備は test_serve_data.py（BeatLeader だけ）・test_draft.py・test_ss_serve.py（ScoreSaber も）の物を使う
import json

import serve
from core.settings import SettingsError
from test_draft import group, made_at, redraft, rebuild, saved, songs
from test_serve_data import act, built, call, data, ids, marks, server, sql   # noqa: F401（built・data・server は fixture）
from test_ss_serve import env, no_wait   # noqa: F401（fixture）


def rebuild_all(port, pid='p1'):
    r = call(port, 'recommend/rebuild-all', {'preset': pid})
    assert r['ok'], r
    return r


def off(name, **vals):
    """組に入らないセット（p1 を写した物）"""
    pid = serve.SETTINGS.add_preset(name, copy_from='p1')
    serve.SETTINGS.update(vals, preset=pid)
    return pid


def spoil(store=None):
    """保存したリストを全部、昔に作った・中身が逆順で1曲少ない物にする（作り直したかが分かるように）"""
    st = store or serve.STORE
    with st.tx():
        for r in st.conn.execute('SELECT preset, payload FROM rec_lists').fetchall():
            lst = json.loads(r['payload'])
            lst['items'] = lst['items'][:0:-1]
            st.conn.execute('UPDATE rec_lists SET made_at=1, payload=? WHERE preset=?', (json.dumps(lst, ensure_ascii=False), r['preset']))


def order(pid):
    return ids(saved(pid)['items'])


# ---- 作り方（今ある「組を交互に選び直す」・個別の「作り直す」と同じ結果） ----

def test_same_as_group_and_single_rebuilds(server, data):
    a, b = group(2, played_ratio=100, playlist_size=3)
    c = off('ワンセイバー', playlist_size=6, played_ratio=50)
    redraft(server, a)
    for pid in ('p1', c):
        assert rebuild(server, pid)['ok']
    want = {pid: order(pid) for pid in (a, b, 'p1', c)}
    assert not set(want[a]) & set(want[b]) and all(want.values())
    spoil()
    r = rebuild_all(server, b)
    assert r['groups'] == {'bl': [a, b]} and r['single'] == ['p1', c] and r['failed'] == []
    assert {pid: order(pid) for pid in want} == want and all(made_at(pid) > 1 for pid in want)
    # 応答は開いているセット（送ったセット）の recommend と同じ形
    assert r['hasData'] and r['preset'] == b and ids(r['items']) == want[b] and r['pending'] is None and not r['manualOrder']
    rec = call(server, 'recommend', {'preset': b})
    assert {k: v for k, v in r.items() if k not in ('groups', 'single', 'practice', 'failed')} == rec


def test_no_group_and_single_set(server, data):
    # セットが1つ
    sql('UPDATE rec_lists SET made_at=1')
    r = rebuild_all(server)
    assert (r['groups'], r['single'], r['failed']) == ({}, ['p1'], []) and made_at('p1') > 1
    # 組のセットが1つだけ（取り合う相手がいない）なら、そのセットも個別に作り直す
    a = group(1, playlist_size=4)[0]
    b = off('B', playlist_size=5)
    sql('UPDATE rec_lists SET made_at=1')
    r = rebuild_all(server)
    assert (r['groups'], r['single'], r['failed']) == ({}, ['p1', a, b], [])
    assert [len(saved(p)['items']) for p in ('p1', a, b)] == [15, 4, 5] and all(made_at(p) > 1 for p in ('p1', a, b))


def test_group_is_picked_easy_first(server, data):
    x = group(1, playlist_size=3)[0]   # どの段階でもないセットは後ろ
    ds = call(server, 'presets/difficulty-set', {'copyFrom': 'p1', 'levels': ['steady', 'challenge'], 'size': 3})
    sql('UPDATE rec_lists SET made_at=1')
    r = rebuild_all(server)
    assert r['groups'] == {'bl': ds['ids'] + [x]} and r['single'] == ['p1']
    assert len(set().union(*(songs(p) for p in r['groups']['bl']))) == 9   # 同じ曲は入らない


def test_marks_and_session_are_kept(server, data):
    """固定・今後出さない・今回は外す・入れ替えた曲は、個別の作り直しと同じに効く。手で並べた順は基本の並びに戻る"""
    a, b = group(2, played_ratio=100, playlist_size=4)
    redraft(server, a)
    r = call(server, 'recommend', {'preset': a})
    pin, gone, never, out = ids(r['items'])
    into = ids(r['runnersUp'])[-1]
    assert act(server, 'pin', pin, preset=a)['ok'] and act(server, 'remove', gone, preset=a)['ok'] and act(server, 'never', never, preset=a)['ok']
    assert act(server, 'swap', out, preset=a, **{'with': into})['ok']
    act(server, 'pin', ids(call(server, 'recommend', {'preset': 'p1'})['items'])[-1], preset='p1')
    for pid in (a, 'p1'):
        call(server, 'recommend/order', {'preset': pid, 'ids': order(pid)[::-1]})
        assert call(server, 'recommend', {'preset': pid})['manualOrder']
    before = marks()
    r = rebuild_all(server, a)
    assert marks() == before and r['removed'] == 2 and r['neverCount'] == 1
    assert {pin, into} <= songs(a) and not {gone, never, out} & songs(a) and never not in songs(b) | songs('p1')
    assert not {pin, into} & songs(b)
    assert [c['pick'] for c in saved(a)['items'] if c['leaderboard_id'] in (pin, into)].count('pin') == 1
    assert sum(c['pinned'] for c in saved('p1')['items']) == 1
    assert not any(call(server, 'recommend', {'preset': p})['manualOrder'] for p in (a, 'p1'))


def test_archived_sets_do_not_change(server, data):
    a, b, c = group(3, playlist_size=3)
    redraft(server, a)
    serve.SETTINGS.archive_preset(c, 1)
    spoil()
    before = serve.STORE.q1('SELECT * FROM rec_lists WHERE preset=?', (c,))
    r = rebuild_all(server)
    assert r['groups'] == {'bl': [a, b]} and r['single'] == ['p1'] and r['failed'] == []
    assert dict(serve.STORE.q1('SELECT * FROM rec_lists WHERE preset=?', (c,))) == dict(before)
    # 組の1つをしまって、組のセットが1つになった時は個別に
    serve.SETTINGS.archive_preset(b, 2)
    r = rebuild_all(server)
    assert r['groups'] == {} and r['single'] == ['p1', a]


def test_nothing_is_exported(server, data):
    group(2, playlist_size=3)
    count = lambda: [serve.STORE.q1('SELECT COUNT(*) AS n FROM %s' % t)['n'] for t in ('exports', 'recommendation_runs', 'recommendation_items')]
    before = count()
    out = data / 'FakeBeatSaber' / 'Playlists'
    files = sorted(p.name for p in out.glob('*'))
    rebuild_all(server)
    assert count() == before and sorted(p.name for p in out.glob('*')) == files and not (data / 'exports').exists()


# ---- 受け取る物・作れない時 ----

def test_only_the_open_set_is_taken_from_the_screen(server, data):
    a, b = group(2, playlist_size=3)
    assert call(server, 'recommend/rebuild-all', {'preset': 'p9'})['error'] == 'no-preset'
    assert call(server, 'recommend/rebuild-all', {'preset': ['p1']})['error'] == 'bad-request'
    # ほかの物は見ない（作り直すセットはサーバーが決める）。preset が無ければ開いているセット
    serve.SETTINGS.update({'active_preset': b})
    r = call(server, 'recommend/rebuild-all', {'groups': {'bl': ['p1']}, 'ids': [a], 'source': 'ss'})
    assert r['ok'] and r['preset'] == b and r['groups'] == {'bl': [a, b]} and r['single'] == ['p1']


def test_the_rest_goes_on_after_a_failure(server, data, monkeypatch):
    a, b = group(2, playlist_size=3)
    c, d = off('C', playlist_size=4), off('D', playlist_size=4)
    redraft(server, a)
    for pid in (c, d):
        rebuild(server, pid)
    real = serve._lists

    def lists(view, rebuild=False, keep_order=False):
        if view.preset == c:
            raise RuntimeError('boom')
        if view.preset == d:
            raise SettingsError('no-preset')   # 計算の間に消した
        return real(view, rebuild, keep_order)
    monkeypatch.setattr(serve, '_lists', lists)
    sql('UPDATE rec_lists SET made_at=1')
    r = rebuild_all(server)
    assert r['groups'] == {'bl': [a, b]} and r['single'] == ['p1'] and r['hasData']
    assert r['failed'] == [{'preset': c, 'name': 'C', 'source': 'bl', 'error': 'internal'}, {'preset': d, 'name': 'D', 'source': 'bl', 'error': 'no-preset'}]
    assert all(made_at(p) > 1 for p in (a, b, 'p1')) and made_at(c) == made_at(d) == 1
    # 開いているセットが作れなかった時も、ほかの結果は返す
    r = rebuild_all(server, c)
    assert r['hasData'] is False and r['preset'] == c and r['single'] == ['p1'] and [x['preset'] for x in r['failed']] == [c, d]
    # 組が作れない: 組のセットだけが作れず、残りは作る
    monkeypatch.setattr(serve, '_lists', real)
    monkeypatch.setattr(serve, '_draft', lambda views: 1 / 0)
    sql('UPDATE rec_lists SET made_at=1')
    r = rebuild_all(server)
    assert r['groups'] == {} and r['single'] == ['p1', c, d] and [(x['preset'], x['error']) for x in r['failed']] == [(a, 'internal'), (b, 'internal')]
    assert made_at(a) == made_at(b) == 1 and made_at(c) > 1


# ---- ScoreSaber（取り先ごと） ----

def ss_sets(env):
    """BeatLeader の組2つ（p1・b2）と組でない1つ（b3）、ScoreSaber の組2つ（p2・s2）と組でない1つ（s3）"""
    s, p2 = env['s'], env['p2']
    b2, b3 = s.add_preset('BL2', copy_from='p1'), s.add_preset('BL3', copy_from='p1')
    s2, s3 = s.add_preset('SS2', copy_from=p2), s.add_preset('SS3', copy_from=p2)
    for pid in ('p1', b2, p2, s2):
        s.update({'exclude_other_sets': True, 'playlist_size': 4}, preset=pid)
    return b2, b3, p2, s2, s3


def test_both_sources_have_groups(env):
    st, sst = env['st'], env['sst']
    b2, b3, p2, s2, s3 = ss_sets(env)
    lists = lambda: {**{r['preset']: order_of(r) for r in st.q('SELECT preset, payload FROM rec_lists')},
                     **{r['preset']: order_of(r) for r in sst.q('SELECT preset, payload FROM rec_lists')}}
    order_of = lambda r: ids(json.loads(r['payload'])['items'])
    # 今ある操作を1つずつした時の結果
    for body in ({'preset': 'p1', 'group': True}, {'preset': p2, 'group': True}, {'preset': b3}, {'preset': s3}):
        serve._api_recommend_rebuild(body)
    want = lists()
    assert set(want) == {'p1', b2, b3, p2, s2, s3} and all(want.values())
    spoil(st)
    spoil(sst)
    r = serve._api_recommend_rebuild_all({'preset': p2})
    assert r['groups'] == {'bl': ['p1', b2], 'ss': [p2, s2]} and r['single'] == [b3, s3] and r['failed'] == []
    assert r['hasData'] and r['source'] == 'ss' and r['preset'] == p2 and ids(r['items']) == want[p2]
    assert lists() == want
    # それぞれのリストはそのセットの取り先の DB に入る
    assert {x['preset'] for x in st.q('SELECT preset FROM rec_lists')} == {'p1', b2, b3}
    assert {x['preset'] for x in sst.q('SELECT preset FROM rec_lists')} == {p2, s2, s3}


def test_goes_on_without_scoresaber_data(env):
    sst = env['sst']
    b2, b3, p2, s2, s3 = ss_sets(env)
    with sst.tx():   # ScoreSaber のデータをまだ取っていない
        sst.conn.execute('DELETE FROM scores')
        sst.conn.execute("UPDATE meta SET value='1' WHERE key='last_run_at'")
    r = serve._api_recommend_rebuild_all({'preset': 'p1'})
    assert r['hasData'] and r['groups'] == {'bl': ['p1', b2]} and r['single'] == [b3]
    assert [(x['preset'], x['name'], x['source'], x['error']) for x in r['failed']] == [
        (p2, 'ScoreSaber', 'ss', 'no-data'), (s2, 'SS2', 'ss', 'no-data'), (s3, 'SS3', 'ss', 'no-data')]
    assert sst.q('SELECT preset FROM rec_lists') == []
    # 開いているのが ScoreSaber のセットでも、BeatLeader のセットは作り直す
    r = serve._api_recommend_rebuild_all({'preset': p2})
    assert r['hasData'] is False and r['source'] == 'ss' and r['groups'] == {'bl': ['p1', b2]}
    # ScoreSaber のプレイヤーを外した後
    env['s'].update({'ss_player_id': ''})
    r = serve._api_recommend_rebuild_all({'preset': 'p1'})
    assert {x['error'] for x in r['failed']} == {'no-ss-player'} and len(r['failed']) == 3 and r['single'] == [b3]
