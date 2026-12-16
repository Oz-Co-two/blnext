# serve.py の ScoreSaber の振り分け（セットの source で DB・Engine を選ぶ・保存したリスト・「今後出さない」・出力の記録・ss/find）。
# データは作り物の BeatLeader と ScoreSaber から取得して作る。serve の STORE・SS_STORE などをテストごとの物へ向け直す。ネットに出ない
import json
import time

import pytest

import serve
from core.estimate.engine import Engine
from core.fetch import http as bhttp, scoresaber as ss
from core.fetch.http import BLClient, Cancelled
from core.fetch.refresh import Refresher
from core.fetch.scoresaber import SSClient
from core.settings import Settings
from core.store.db import Store
from fakebl import FakeBL
from fakess import FakeSS


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(bhttp, 'GLOBAL_INTERVAL', 0)
    monkeypatch.setattr(bhttp, 'PLAYERS_INTERVAL', 0)
    monkeypatch.setattr(ss, 'INTERVAL', 0)

    def _sleep(self, s):
        if self.cancel_event.is_set():
            raise Cancelled()
    monkeypatch.setattr(BLClient, '_sleep', _sleep)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """BeatLeader と ScoreSaber のデータ・p1（BeatLeader）と p2（ScoreSaber）のセット"""
    bl, fss = FakeBL(), FakeSS()
    d = tmp_path / 'app'
    st = Store(str(d / 'data' / 'blnext.db'))
    sst = Store(str(d / 'data' / 'blnext-ss.db'), source='ss')
    s = Settings(str(d / 'config'))
    s.update({'player_id': bl.self_id, 'ss_player_id': fss.self_id, 'pool_above': 10, 'pool_below': 10, 'min_scores': 10,
              'min_overlap': 5, 'max_map_age_years': 0, 'challenge_max': 50})
    Refresher(st, s, lambda: BLClient('t', opener=bl), ss_store=sst, ss_client_factory=lambda: SSClient('t', opener=fss)).run_sync()
    p2 = s.add_preset('ScoreSaber', copy_from='p1')
    s.update({'source': 'ss'}, preset=p2)
    monkeypatch.setattr(serve, 'SETTINGS', s)
    monkeypatch.setattr(serve, 'STORE', st)
    monkeypatch.setattr(serve, 'ENGINE', Engine(st, s))
    monkeypatch.setattr(serve, 'SS_STORE', sst)
    monkeypatch.setattr(serve, 'SS_ENGINE', Engine(sst, s))
    monkeypatch.setattr(serve, 'SESSION', {})
    monkeypatch.setattr(serve, 'DATA_DIR', str(d))
    yield {'st': st, 'sst': sst, 's': s, 'p2': p2, 'bl': bl, 'fss': fss}
    st.close()
    sst.close()


def ids(rows):
    return [c['leaderboard_id'] for c in rows]


def test_lists_follow_the_source_of_the_set(env):
    st, sst, p2 = env['st'], env['sst'], env['p2']
    r1 = serve._api_recommend({'preset': 'p1'})
    r2 = serve._api_recommend({'preset': p2})
    assert r1['hasData'] and r2['hasData'] and r1['source'] == 'bl' and r2['source'] == 'ss'
    assert all(i.startswith('LB') for i in ids(r1['items'])) and r2['items'] and all(i.isdigit() for i in ids(r2['items']))
    # 保存したリストはそのセットの取り先の DB に入る
    assert st.q1('SELECT preset FROM rec_lists WHERE preset=?', (p2,)) is None
    assert sst.q1('SELECT preset FROM rec_lists WHERE preset=?', (p2,)) and st.q1("SELECT preset FROM rec_lists WHERE preset='p1'")
    # ScoreSaber のセットでは JD を読まない（ScoreSaber のリプレイのファイルは読まない）
    assert serve._api_recommend_replays({'preset': p2})['replayFailed'] == 0


def test_list_settings_ignore_the_other_player(env):
    v1, v2 = serve.SETTINGS.view('p1'), serve.SETTINGS.view(env['p2'])
    k1, k2 = set(json.loads(serve._list_settings(v1))), set(json.loads(serve._list_settings(v2)))
    assert 'ss_player_id' not in k1 and 'player_id' in k1
    assert 'player_id' not in k2 and 'ss_player_id' in k2
    before = serve._list_settings(v1)
    serve.SETTINGS.update({'ss_player_id': '1'})
    assert serve._list_settings(v1) == before   # BeatLeader のセットのリストは作り直さない


def test_never_mark_works_across_sources(env):
    st, sst, p2 = env['st'], env['sst'], env['p2']
    serve._api_recommend({'preset': p2})
    serve._api_recommend_action({'preset': 'p1', 'action': 'never', 'id': 'LB000'})   # LB000 と 5000 は同じ曲
    r2 = serve._api_recommend_rebuild({'preset': p2})
    assert '5000' not in ids(r2['items']) + ids(r2['runnersUp']) and r2['neverCount'] == 1
    res = serve._assembled(serve.SETTINGS.view(p2))[1]
    assert '5000' not in ids(res['items'])
    # ScoreSaber のセットから外すと、BeatLeader で付けた印も消える
    serve._api_recommend_action({'preset': p2, 'action': 'unnever', 'id': '5000'})
    assert st.q1("SELECT COUNT(*) AS n FROM user_marks WHERE mark='never'")['n'] == 0


def test_pin_goes_to_the_source_db(env):
    st, sst, p2 = env['st'], env['sst'], env['p2']
    r = serve._api_recommend_action({'preset': p2, 'action': 'pin', 'id': '5010'})
    assert sst.q1("SELECT preset FROM user_marks WHERE leaderboard_id='5010' AND mark='pin'")['preset'] == p2
    assert st.q1("SELECT COUNT(*) AS n FROM user_marks")['n'] == 0
    assert '5010' in ids(r['items'])
    with pytest.raises(serve.ApiError):   # BeatLeader の譜面の ID は ScoreSaber のセットには無い
        serve._api_recommend_action({'preset': p2, 'action': 'pin', 'id': 'LB001'})


def test_export_record_goes_to_the_source_db(env):
    st, sst, p2 = env['st'], env['sst'], env['p2']
    n = lambda s_: s_.q1('SELECT COUNT(*) AS n FROM recommendation_runs')['n']
    before = n(st)
    out = serve._api_export_file({'preset': p2})
    assert out['filename'] and n(sst) == 1 and n(st) == before


def test_similar_tabs_split_by_source(env):
    groups = serve._similar_groups('p1')
    assert len(groups) == 2 and [g['ids'] for g in groups] == [['p1'], [env['p2']]]
    r = serve._api_similar({'preset': env['p2']})
    assert r['hasData'] and all(p['id'].startswith('7') for p in r['players'])


def test_ss_find(env, monkeypatch):
    fss = FakeSS(self_id=env['bl'].self_id)   # Steam の人: BeatLeader と同じ ID
    monkeypatch.setattr(serve.ssapi, 'SSClient', lambda ua: SSClient(ua, opener=fss))
    r = serve._api_ss_find({})
    assert r['match'] == 'id' and [p['id'] for p in r['players']] == [env['bl'].self_id]
    fss2 = FakeSS()   # 違う ID: BeatLeader の名前（Player 15）で探す
    monkeypatch.setattr(serve.ssapi, 'SSClient', lambda ua: SSClient(ua, opener=fss2))
    r = serve._api_ss_find({})
    assert r['match'] == 'name' and [p['name'] for p in r['players']] == ['SS Player 15']
    r = serve._api_ss_find({'name': 'SS Player 3'})
    assert r['match'] == 'search' and r['players'][0]['name'] == 'SS Player 3'
    assert serve._api_ss_find({'name': '7004'})['players'][0]['id'] == '7004'
    with pytest.raises(serve.ApiError):
        serve._api_ss_find({'name': 'x'})


def test_ss_db_is_opened_only_when_used(tmp_path, monkeypatch):
    monkeypatch.setattr(serve, 'SS_STORE', None)
    monkeypatch.setattr(serve, 'SS_ENGINE', None)
    monkeypatch.setattr(serve, 'DATA_DIR', str(tmp_path))
    assert serve._ss_if_any() is None and not (tmp_path / 'data' / 'blnext-ss.db').exists()
    st, eng = serve._ss()
    try:
        assert st.source == 'ss' and eng.store is st and (tmp_path / 'data' / 'blnext-ss.db').exists()
        assert serve._ss_if_any() is st
    finally:
        st.close()


# ---- 段階 2（プレイリストの画面と書き出し） ----
def test_game_title_has_the_mark_once():
    from core import sources
    assert sources.game_title('次回おすすめ', 'bl') == '[BL] 次回おすすめ'
    assert sources.game_title('次回おすすめ', 'ss') == '[SS] 次回おすすめ'
    # 利用者が頭に同じ印を書いていても二重にしない（大文字・小文字と後ろの空白は問わない）
    assert sources.game_title('[SS]次回', 'ss') == '[SS] 次回' and sources.game_title(' [ss]  次回 ', 'ss') == '[SS] 次回'
    assert sources.game_title('[SS] 次回', 'bl') == '[BL] [SS] 次回'   # 違う印は名前の一部
    assert sources.game_title('', 'ss') == '[SS]' and sources.game_title('[BL]', 'bl') == '[BL]'


def test_presets_and_status_know_the_source(env):
    p2 = env['p2']
    assert [(p['id'], p['source']) for p in serve.SETTINGS.presets(brief=True)] == [('p1', 'bl'), (p2, 'ss')]
    st = serve._api_status({})
    assert st['ssPlayerId'] == env['fss'].self_id and [p['source'] for p in st['presets']] == ['bl', 'ss']
    serve.SETTINGS.archive_preset(p2, 1)
    assert serve._api_presets_archived({})['archived'][0]['source'] == 'ss'


def test_groups_are_per_source(env):
    s, p2 = env['s'], env['p2']
    b2 = s.add_preset('BL2', copy_from='p1')
    s2 = s.add_preset('SS2', copy_from=p2)
    for pid in ('p1', b2, p2, s2):
        s.update({'exclude_other_sets': True}, preset=pid)
    assert serve._group_ids('bl') == ['p1', b2] and serve._group_ids('ss') == [p2, s2]
    s.update({'active_preset': p2})
    assert serve._api_status({})['group'] == [p2, s2]   # 開いているセットの取り先の組
    # 組全部を交互に選び直す: ScoreSaber の組だけ（BeatLeader のセットのリストは作らない）
    r = serve._api_recommend_rebuild({'preset': p2, 'group': True})
    assert r['group'] == [p2, s2]
    assert env['st'].q1('SELECT COUNT(*) AS n FROM rec_lists')['n'] == 0
    a = set(ids(serve._api_recommend({'preset': p2})['items']))
    b = set(ids(serve._api_recommend({'preset': s2})['items']))
    assert a and b and not a & b
    # 組の重なりの確かめは同じ取り先のセットだけ（BeatLeader のリストの曲は ScoreSaber のセットから外さない）
    serve._api_recommend({'preset': 'p1'})
    assert serve._other_songs(s.view(p2)) == {c['hash'] for c in serve._saved_list(
        env['sst'].q1('SELECT payload FROM rec_lists WHERE preset=?', (s2,))['payload'])['items']}


def test_cooldown_counts_the_other_source(env, monkeypatch):
    """BeatLeader で遊んだ日が ScoreSaber のセットに・ScoreSaber で自己ベストを出した日が BeatLeader のセットに効く。作り直した
    リスト・交互に選んだリスト・「作り直すと変わる」の知らせ（pending）が同じ数え方。ScoreSaber を使っていない人では見ない"""
    st, sst, s, p2 = env['st'], env['sst'], env['s'], env['p2']
    now = int(time.time())
    played = lambda r: [c['leaderboard_id'] for c in r['items'] if c['kind'] == 'played']
    lid2, lid1 = played(serve._api_recommend({'preset': p2}))[0], played(serve._api_recommend({'preset': 'p1'}))[0]
    to_bl, to_ss = 'LB%03d' % (int(lid2) - 5000), str(5000 + int(lid1[2:]))
    assert to_bl != lid1
    with st.tx():
        st.conn.execute('INSERT INTO attempts(leaderboard_id, timeset, acc, end_type, modifiers) VALUES(?,?,?,?,?)',
                        (to_bl, now - 86400, 0.5, 2, ''))
    with sst.tx():
        sst.conn.execute('UPDATE scores SET timeset=? WHERE player_id=? AND leaderboard_id=?', (now - 86400, env['fss'].self_id, to_ss))
    for pid, lid in ((p2, lid2), ('p1', lid1)):
        r = serve._api_recommend({'preset': pid})
        assert lid in ids(r['items']) and lid in [x['id'] for x in r['pending']['out']]   # リストは作った時のまま・知らせる
        r = serve._api_recommend_rebuild({'preset': pid})
        assert lid not in ids(r['items']) and r['pending'] is None and r['filters']['cooldownBy']['gap'] >= 1
        assert serve._draft([s.view(pid)]) and serve._api_recommend({'preset': pid})['pending'] is None
    # 交互に選ぶ時も、もう片方の DB を読むのは1回だけ
    b2 = s.add_preset('BL2', copy_from='p1')
    n, real = [], serve.read_other_plays
    monkeypatch.setattr(serve, 'read_other_plays', lambda *a: n.append(1) or real(*a))
    made = serve._draft([s.view('p1'), s.view(b2)])
    assert len(n) == 1 and all(lid1 not in ids(x['list']['items']) for x in made.values())
    # ScoreSaber を使っていない人: DB のファイルが残っていても見ない
    s.update({'ss_player_id': ''})
    assert serve._other_plays(s.view('p1')) is None and len(n) == 1
    assert lid1 in ids(serve._api_recommend_rebuild({'preset': 'p1'})['items'])


def test_cooldown_is_shared_across_sources(env):
    """クールダウンの値は、「ほかのセットと同じ曲を入れない」がオンのセット全部（BeatLeader と ScoreSaber）で共通。画面に共通のセットを
    渡し（coolGroup）、ほかのセットの保存したリストも次に開いた時に新しい値で作り直す"""
    s, p2 = env['s'], env['p2']
    s.update({'replay_gap_days': 5}, preset='p1')
    serve._api_recommend({'preset': p2})
    assert serve._api_settings_get({'preset': 'p1'})['coolGroup'] == []
    assert serve._api_settings_save({'changes': {'exclude_other_sets': True}, 'preset': 'p1'})['coolGroup'] == []
    r = serve._api_settings_save({'changes': {'exclude_other_sets': True}, 'preset': p2})
    assert r['values']['replay_gap_days'] == 5   # 入った組の値
    group = [{'id': 'p1', 'name': 'スタンダード', 'source': 'bl'}, {'id': p2, 'name': 'ScoreSaber', 'source': 'ss'}]
    assert r['coolGroup'] == group == serve._api_settings_get({'preset': 'p1'})['coolGroup']
    made = lambda: json.loads(env['sst'].q1('SELECT settings FROM rec_lists WHERE preset=?', (p2,))['settings'])
    serve._api_recommend({'preset': p2})
    assert made()['replay_gap_days'] == 5
    serve._api_settings_save({'changes': {'replay_gap_days': 9}, 'preset': 'p1'})
    assert made()['replay_gap_days'] == 5
    serve._api_export_file({'preset': p2})       # 書き出す時も今の値で作り直した物
    assert made()['replay_gap_days'] == 9 and serve._api_recommend({'preset': p2})['pending'] is None
    assert serve._api_settings_reset({'keys': ['replay_gap_days'], 'preset': p2})['coolGroup'] == group
    assert s.values('p1')['replay_gap_days'] == 3
    # 開いているセット（preset を省いた時）
    s.update({'active_preset': p2})
    assert serve._api_settings_save({'changes': {'exclude_other_sets': False}})['coolGroup'] == []
    # 交互に選ぶ組は取り先ごとのまま
    assert serve._group_ids('bl') == ['p1'] and serve._group_ids('ss') == []
    spec = serve._api_settings_get({})['spec']
    assert spec['unplayed_rest_weeks']['cooldown'] is True and spec['playlist_size']['cooldown'] is False


def test_switch_source_refills_star_range(env):
    from core.estimate.assemble import auto_star_ranges
    s, p2 = env['s'], env['p2']
    serve.SETTINGS.update({'unplayed_pass_cap': 'p75', 'challenge_max': 0, 'min_clear': 80, 'acc_cap_margin': 0,   # 着実
                           'star_min': 0, 'star_max': 9.9}, preset='p1')
    r = serve._api_settings_save({'preset': 'p1', 'changes': {'source': 'ss'}})
    model, est = serve.SS_ENGINE.get(s.view('p1'))
    lo, hi = auto_star_ranges(est, model, ['Standard'])['steady']
    assert r['values']['source'] == 'ss' and (r['values']['star_min'], r['values']['star_max']) == (lo, hi) and hi < 9.9
    assert r['stars'] == {'min': lo, 'max': hi, 'level': 'steady', 'noData': False, 'kept': False}
    assert r['gameTitle'] == '[SS] 次回おすすめ'
    # 段階の分からないセット（カスタム）は 下限 0・上限 0
    s.update({'challenge_max': 3, 'star_min': 4, 'star_max': 5}, preset=p2)
    r = serve._api_settings_save({'preset': p2, 'changes': {'source': 'bl'}})
    assert (r['values']['star_min'], r['values']['star_max']) == (0, 0) and r['stars']['level'] is None
    # ★の範囲を入れていないセットは触らない・同じ取り先にしても何もしない
    r = serve._api_settings_save({'preset': p2, 'changes': {'source': 'ss'}})
    assert r['stars']['kept'] and (r['values']['star_min'], r['values']['star_max']) == (0, 0)
    assert serve._api_settings_save({'preset': p2, 'changes': {'source': 'ss'}})['stars'] is None


def test_scoresaber_needs_the_player(env):
    s = env['s']
    s.update({'ss_player_id': ''})
    with pytest.raises(serve.ApiError) as e:
        serve._api_settings_save({'preset': 'p1', 'changes': {'source': 'ss'}})
    assert e.value.code == 'no-ss-player' and s.values('p1')['source'] == 'bl'
    n = len(s.preset_ids())
    for call, body in ((serve._api_presets_add, {'name': 'x', 'source': 'ss'}),
                       (serve._api_presets_difficulty_set, {'copyFrom': 'p1', 'levels': ['steady'], 'source': 'ss'})):
        with pytest.raises(serve.ApiError) as e:
            call(body)
        assert e.value.code == 'no-ss-player'
    assert len(s.preset_ids()) == n   # 何も作らない
    with pytest.raises(serve.ApiError):
        serve._api_presets_add({'name': 'x', 'source': 'xx'})
    # 同じ本体でプレイヤーも入れるなら通る
    assert serve._api_settings_save({'preset': 'p1', 'changes': {'ss_player_id': '1', 'source': 'ss'}})['values']['source'] == 'ss'


def test_add_and_difficulty_sets_choose_the_source(env):
    s, p2 = env['s'], env['p2']
    r = serve._api_presets_add({'name': 'SS から', 'copyFrom': 'p1', 'source': 'ss'})
    assert s.values(r['id'])['source'] == 'ss'
    assert s.values(serve._api_presets_add({'name': '写す', 'copyFrom': p2})['id'])['source'] == 'ss'   # 省くと写すセットのまま
    # 難しさ違いのセット: ScoreSaber のセットを写すと ScoreSaber の組。BeatLeader を選ぶと BeatLeader の組
    r = serve._api_presets_difficulty_set({'copyFrom': p2, 'levels': ['steady', 'challenge'], 'size': 3})
    assert [s.values(p)['source'] for p in r['ids']] == ['ss', 'ss'] and r['group'] == r['ids']
    assert all(env['sst'].q1('SELECT 1 AS x FROM rec_lists WHERE preset=?', (p,)) for p in r['ids'])
    for p in r['ids']:
        s.delete_preset(p)
    s.update({'star_min': 4, 'star_max': 6}, preset=p2)
    r = serve._api_presets_difficulty_set({'copyFrom': p2, 'levels': ['steady', 'challenge'], 'size': 3, 'source': 'bl'})
    vals = [s.values(p) for p in r['ids']]
    assert [v['source'] for v in vals] == ['bl', 'bl'] and r['group'] == r['ids']
    from core.estimate.assemble import auto_star_ranges
    model, est = serve.ENGINE.get(s.view(r['ids'][0]))
    rg = auto_star_ranges(est, model, ['Standard'])   # 段階ごとに BeatLeader の★で入れ直した
    assert rg and [(v['star_min'], v['star_max']) for v in vals] == [rg['steady'], rg['challenge']] != [(4, 6), (4, 6)]


def test_export_titles_have_the_mark(env):
    s, p2 = env['s'], env['p2']
    a = json.loads(serve._api_export_file({'preset': 'p1'})['text'])
    b = json.loads(serve._api_export_file({'preset': p2})['text'])
    assert a['playlistTitle'] == '[BL] 次回おすすめ' and b['playlistTitle'] == '[SS] 次回おすすめ（ScoreSaber）'
    assert a['playlistDescription'].startswith('[BL] ') and b['playlistDescription'].startswith('[SS] ')
    s.update({'playlist_title': '[ss] 自分で付けた'}, preset=p2)
    assert json.loads(serve._api_export_file({'preset': p2})['text'])['playlistTitle'] == '[SS] 自分で付けた'
    assert serve._api_recommend({'preset': p2})['gameTitle'] == '[SS] 自分で付けた'
    assert serve._api_settings_get({'preset': p2})['gameTitle'] == '[SS] 自分で付けた'
    # 出力ファイル名の重なりは取り先をまたいでも確かめる
    with pytest.raises(serve.ApiError) as e:
        serve._api_settings_save({'preset': p2, 'changes': {'output_filename': s.values('p1')['output_filename']}})
    assert e.value.code == 'duplicate-filename'


def test_ss_items_have_no_jd(env):
    r = serve._api_recommend({'preset': env['p2']})
    played = [c for c in r['items'] + r['runnersUp'] if c['kind'] == 'played']
    assert played and all('jd_state' not in c and 'rt' not in c for c in played)
    r1 = serve._api_recommend({'preset': 'p1'})
    assert any('jd_state' in c for c in r1['items'] if c['kind'] == 'played')


def test_open_scoresaber_page(env, monkeypatch):
    opened = []
    monkeypatch.setattr(serve, 'open_browser', opened.append)
    serve._api_open_scoresaber({'id': '5003'})
    serve._api_open_scoresaber({'id': '5004', 'what': 'leaderboard'})
    assert opened == [ss.leaderboard_url('5003'), ss.leaderboard_url('5004')] == [
        'https://scoresaber.com/leaderboard/5003', 'https://scoresaber.com/leaderboard/5004']
    for body in ({'id': 'LB000'}, {'id': '5003', 'what': 'replay'}, {'id': 'https://example.com/'}, {'id': 5003}, {}):
        with pytest.raises(serve.ApiError):
            serve._api_open_scoresaber(body)
    assert len(opened) == 2


def test_difficulty_set_names_are_per_source(env):
    s, p2 = env['s'], env['p2']
    a = serve._api_presets_difficulty_set({'copyFrom': 'p1', 'levels': ['steady'], 'size': 3})['ids'][0]
    # 同じ名前（着実）でも取り先が違えば作れる。ファイル名は別（blnext-ss-<段階>）
    b = serve._api_presets_difficulty_set({'copyFrom': p2, 'levels': ['steady'], 'size': 3})['ids'][0]
    assert [(s.values(x)['source'], s.values(x)['output_filename']) for x in (a, b)] == [
        ('bl', 'blnext-steady.bplist'), ('ss', 'blnext-ss-steady.bplist')]
    assert [p['name'] for p in s.presets(brief=True) if p['id'] in (a, b)] == ['着実', '着実']
    for body in ({'copyFrom': p2, 'levels': ['steady']}, {'copyFrom': 'p1', 'levels': ['steady', 'standard'], 'source': 'ss'}):
        with pytest.raises(serve.ApiError) as e:
            serve._api_presets_difficulty_set(body)
        assert e.value.code == 'preset-exists' and e.value.extra['key'] == '着実'
    # 組は取り先ごと（BeatLeader の着実と ScoreSaber の着実は別の組）
    assert serve._group_ids('bl') == [a] and serve._group_ids('ss') == [b]


# ---- 段階 3（ホームの BL / SS の切り替え・設定の名前） ----
def refetch(env):
    """もう一度取得する（BeatLeader と並べて ScoreSaber も。作り物の値を変えた後に）"""
    Refresher(env['st'], env['s'], lambda: BLClient('t', opener=env['bl']), ss_store=env['sst'],
              ss_client_factory=lambda: SSClient('t', opener=env['fss'])).run_sync()


def test_home_switches_between_sources(env):
    s, sst = env['s'], env['sst']
    d = serve._api_home({})
    assert d['hasData'] and d['source'] == 'bl' and d['canSwitch'] is True and d['marks'] is True
    bl_name = d['me']['name']
    s.update({'home_source': 'ss', 'ss_target_country_rank': 10})
    d = serve._api_home({})
    me = sst.q1('SELECT * FROM players WHERE is_self=1')
    assert d['source'] == 'ss' and d['me']['name'] == me['name'] != bl_name and d['me']['countryRank'] == me['country_rank'] == 15
    assert d['target'] == {'rank': 10, 'name': 'SS Player 10', 'pp': 5900.0, 'gap': 50.0}   # ScoreSaber の目標の順位の人
    assert d['ppCheck']['api'] == me['pp'] and all(n['id'].startswith('7') for n in d['neighbors'])
    assert d['me']['accPp'] is None and d['review'] is None   # ScoreSaber に無い物は空・まだ出力していない
    # ScoreSaber のプレイヤーを外すと、home_source が ss のままでも BeatLeader の表示（切り替えも出さない）
    s.update({'ss_player_id': ''})
    d = serve._api_home({})
    assert d['source'] == 'bl' and d['canSwitch'] is False and d['me']['name'] == bl_name
    assert d['marks'] is True   # ScoreSaber のセットはまだある（プレイリストの画面のタブの印と同じ条件）


def test_bl_only_home_has_no_switch(env):
    s = env['s']
    s.delete_preset(env['p2'])
    s.update({'ss_player_id': '', 'home_source': 'ss'})
    d = serve._api_home({})
    assert d['source'] == 'bl' and d['canSwitch'] is False and d['marks'] is False


def test_home_ss_review_and_changes(env):
    s, st, sst, fss, p2 = env['s'], env['st'], env['sst'], env['fss'], env['p2']
    serve._api_export_file({'preset': p2})
    lid = next(r['leaderboard_id'] for r in sst.q("SELECT leaderboard_id FROM recommendation_items WHERE exported=1 AND kind='played'"))
    fss.my_scores[lid] = {**fss.my_scores[lid], 'acc': 0.99, 'time': int(time.time()) + 5}   # 出力した曲の自己ベストを伸ばした
    refetch(env)
    s.update({'home_source': 'ss'})
    d = serve._api_home({})
    rv = d['review']
    assert [(r['preset'], r['presetName'], r['source']) for r in rv['runs']] == [(p2, 'ScoreSaber', 'ss')]
    run = rv['runs'][0]
    assert run['counts']['improved'] == 1 and run['counts']['played'] == 0 and run['checked'] and run['gain'] > 0
    x = next(x for x in d['improved'] if x['leaderboard_id'] == lid)
    assert x['lists'] == [{'preset': p2, 'name': 'ScoreSaber'}] and x['gain'] > 0
    assert x['playCount'] is None and x['passRating'] is None and x['miss'] == 3   # 挑戦の回数・BeatLeader の評価は無い
    # BeatLeader の表示には ScoreSaber のセットの出力を出さない（BeatLeader の DB には無い）
    s.update({'home_source': 'bl'})
    assert serve._api_home({})['review'] is None or all(r['preset'] != p2 for r in serve._api_home({})['review']['runs'])


def test_review_shows_only_sets_of_the_source(env):
    # 取り先を切り替えたセットの、前の取り先の DB に残った出力は出さない（そのセットのタブは今の取り先の表示だけ）
    s, p2 = env['s'], env['p2']
    serve._api_export_file({'preset': 'p1'})
    assert [r['preset'] for r in serve._api_home({})['review']['runs']] == ['p1']
    s.update({'source': 'ss'}, preset='p1')
    assert serve._api_home({})['review'] is None
    s.update({'source': 'bl'}, preset='p1')
    assert serve._api_home({})['review']['runs'][0]['source'] == 'bl'


def test_ss_home_last_week_from_history(env):
    from core import views
    sst = env['sst']
    env['s'].update({'home_source': 'ss'})
    assert serve._api_home({})['me']['lastWeekPp'] is None   # 作り物の推移は昔の日だけ
    now = time.time()
    with sst.tx():
        for days, pp in ((8, 5800.5), (12, 5700.0), (3, 5840.0)):
            sst.upsert('self_history', {'date': views._day(now - days * 86400), 'pp': pp, 'rank': 200 + days, 'country_rank': None,
                                        'source': 'api'}, ['date'])
    me = serve._api_home({})['me']
    assert (me['lastWeekPp'], me['lastWeekRank'], me['lastWeekCountryRank']) == (5800.5, 208, None)   # 7〜10日前で一番新しい日


def test_settings_names_and_ss_target(env, monkeypatch):
    r = serve._api_settings_get({})
    assert r['names'] == {'bl': env['st'].q1('SELECT name FROM players WHERE is_self=1')['name'], 'ss': 'SS Player 15'}
    env['s'].update({'ss_player_id': '7001'})
    assert serve._api_settings_get({})['names']['ss'] == 'SS Player 1'   # 取得した比較対象の人なら名前が分かる
    env['s'].update({'ss_player_id': '123456'})
    assert serve._api_settings_get({})['names']['ss'] is None             # まだ取得していない人
    # ScoreSaber のプレイヤーの候補には、選んだ時に入れる目標の国内順位（初回の準備の BeatLeader と同じ決め方）
    fss = FakeSS()
    monkeypatch.setattr(serve.ssapi, 'SSClient', lambda ua: SSClient(ua, opener=fss))
    p = serve._api_ss_find({'name': 'SS Player 15'})['players'][0]
    assert p['countryRank'] == 15 and p['target'] == 10
