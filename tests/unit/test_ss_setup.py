# ScoreSaber の準備（serve.py の ss/offer・ss/setup/start・ss/setup/lists、status の ssAsk・ssSetup、home の ssStart、export/all の source、
# core/settings.py の add_difficulty_presets の copy_from=None）。データは作り物（test_serve_data の data＝fixture_data。ScoreSaber の DB も作ってあるが
# ss_player_id は入っていない＝BeatLeader だけの人）。本物の取得を通す流れは作り物の BeatLeader・ScoreSaber から取る。ネットに出ない
import json

import pytest

import serve
from core.estimate.engine import Engine
from core.fetch import http as bhttp, scoresaber as ssapi
from core.fetch.http import BLClient
from core.fetch.refresh import Refresher
from core.fetch.scoresaber import SSClient
from core import settings as settings_mod
from core.settings import MAX_PRESETS, PRESET_KEYS, Settings
from core.store.db import Store
from fakebl import FakeBL
from fakess import FakeSS
from test_serve_data import built, data   # noqa: F401（fixture）

LEVEL_NAMES = ['着実', '標準', 'チャレンジング']


@pytest.fixture
def ss(data, monkeypatch):
    """作り物のデータ（BeatLeader だけの人。ScoreSaber の DB は取得済み）。ScoreSaber の DB は使う時に開く（serve._ss）ので、開いた物は閉じて戻す。
    返り値は作り物の ScoreSaber の自分の ID"""
    monkeypatch.setattr(serve, 'SS_STORE', None)
    monkeypatch.setattr(serve, 'SS_ENGINE', None)
    serve.STORE.set_meta('ss_offer', None)   # 作り物のデータは「もう聞いた」にしてある（画面のテスト用）。ここでは聞く前から
    sid = serve._ss()[0].meta('last_run_player')
    yield sid
    if serve.SS_STORE is not None:
        serve.SS_STORE.close()


def status():
    return serve._api_status({})


def bl_presets():
    """BeatLeader のセット（id・名前・画像・セットごとの値）"""
    return [(p['id'], p['name'], p['cover'], {k: p['values'][k] for k in PRESET_KEYS}) for p in serve.SETTINGS.presets() if p['values']['source'] == 'bl']


def ss_presets():
    return [p for p in serve.SETTINGS.presets() if p['values']['source'] == 'ss']


def test_add_difficulty_presets_from_initial_values(tmp_path):
    # 写すセットなし（copy_from=None）: 値を変えた p1 を写さず、初期値に段階の値・曲数・取り先だけを入れる
    s = Settings(str(tmp_path))
    s.update({'playlist_size': 3, 'modes': ['OneSaber'], 'min_overlap': 7})
    ids = s.add_difficulty_presets(None, ['steady', 'standard', 'challenge'], 10, 'ss')
    ps = [p for p in s.presets() if p['id'] in ids]
    assert [p['name'] for p in ps] == LEVEL_NAMES
    assert all(p['values']['source'] == 'ss' and p['values']['playlist_size'] == 10 and p['values']['modes'] == ['Standard']
               and p['values']['min_overlap'] == 30 and p['values']['exclude_other_sets'] for p in ps)
    assert [p['values']['output_filename'] for p in ps] == ['blnext-ss-steady.bplist', 'blnext-ss-standard.bplist', 'blnext-ss-challenge.bplist']
    assert s.values('p1')['playlist_size'] == 3   # 元のセットはそのまま
    # 取り先を省くと BeatLeader
    assert s.values(s.add_difficulty_presets(None, ['steady'], 5)[0])['source'] == 'bl'


def test_ask_once_only_for_bl_users(ss):
    assert status()['ssAsk'] is True                             # BeatLeader だけの人で、まだ聞いていない
    assert serve._api_home({})['ssStart'] == 'start'
    for answer, button in (('later', 'start'), ('yes', 'start'), ('no', None)):
        serve.STORE.set_meta('ss_offer', None)
        assert serve._api_ss_offer({'answer': answer}) == {}
        assert status()['ssAsk'] is False                        # どの答えでも、もう聞かない
        assert serve._api_home({})['ssStart'] == button          # 「使わない」はホームのボタンも出さない
    with pytest.raises(serve.ApiError) as e:
        serve._api_ss_offer({'answer': 'maybe'})
    assert e.value.code == 'bad-request'


@pytest.mark.parametrize('case', ['ss-player', 'ss-set', 'archived-ss-set', 'setup-pending', 'no-player'])
def test_not_asked(ss, case):
    s = serve.SETTINGS
    if case == 'ss-player':
        s.update({'ss_player_id': ss})
    elif case in ('ss-set', 'archived-ss-set'):   # プレイヤーを外しただけの人（ScoreSaber のセットが残っている）
        pid = s.add_preset('ScoreSaber', copy_from='p1')
        s.update({'source': 'ss'}, preset=pid)
        if case == 'archived-ss-set':
            s.archive_preset(pid, 1)
    elif case == 'setup-pending':
        serve.STORE.set_meta('setup_pending', 1)
    else:
        s.update({'player_id': ''})
    assert status()['ssAsk'] is False


def test_bl_setup_marks_asked(ss, monkeypatch):
    # 初回の準備をする人には、起動した時に聞かない（最後の画面で案内する）。ホームのボタンは出る
    me = serve.SETTINGS.get('player_id')
    serve.SETTINGS.update({'player_id': ''})
    monkeypatch.setattr(serve, '_player_by_id', lambda pid: [{'player_id': me, 'name': 'X', 'country': 'jp', 'country_rank': 5, 'stats_public': True}])
    serve._api_setup_start({'id': me})
    assert serve.STORE.meta('ss_offer') == 'first'
    serve.STORE.set_meta('setup_pending', None)
    assert status()['ssAsk'] is False and serve._api_home({})['ssStart'] == 'start'


def test_ss_setup_flow(ss):
    s, st = serve.SETTINGS, serve.STORE
    bl_before = bl_presets()
    bl_list = st.q1("SELECT made_at, payload FROM rec_lists WHERE preset='p1'")
    active = s.active_preset()
    r = serve._api_ss_setup_start({'id': ss, 'target': 10})
    assert r == {'fetched': True}                                # 作り物の ScoreSaber の自分はもう取ってある
    assert s.get('ss_player_id') == ss and s.get('ss_target_country_rank') == 10
    assert status()['ssSetup'] == 'lists' and status()['ssAsk'] is False and st.meta('ss_offer') == 'yes'
    assert serve._api_home({})['ssStart'] == 'resume'
    r = serve._api_ss_setup_lists({})
    made = ss_presets()
    assert [p['id'] for p in made] == r['made'] and [p['name'] for p in made] == LEVEL_NAMES and not r['full']
    assert [x['id'] for x in r['sets']] == r['made'] and all(x['source'] == 'ss' for x in r['sets'])
    assert [x['level'] for x in r['sets']] == ['steady', 'standard', 'challenge'] and all(x['songs'] > 0 for x in r['sets'])
    assert all(p['values']['playlist_size'] == 10 and p['values']['exclude_other_sets'] for p in made)
    assert [p['values']['output_filename'] for p in made] == ['blnext-ss-steady.bplist', 'blnext-ss-standard.bplist', 'blnext-ss-challenge.bplist']
    assert [bool(p['cover']) for p in made] == [True, False, True]   # 着実＝青・標準＝アプリのアイコン・チャレンジング＝赤（初回の準備と同じ）
    assert all(x['starMax'] > 0 for x in r['sets'])               # ★の範囲は ScoreSaber の自己ベストの★から
    # 3つのリスト（ScoreSaber の DB）に同じ曲は入らない（組を交互に選ぶ）
    sst = serve._ss()[0]
    lists = [json.loads(sst.q1('SELECT payload FROM rec_lists WHERE preset=?', (p['id'],))['payload']) for p in made]
    hashes = [c['hash'] for lst in lists for c in lst['items']]
    assert len(hashes) == len(set(hashes)) and [len(x['items']) for x in lists] == [x['songs'] for x in r['sets']]
    # BeatLeader のセット・リスト・開いているセットは変えない
    assert bl_presets() == bl_before
    assert st.q1("SELECT made_at, payload FROM rec_lists WHERE preset='p1'") == bl_list
    assert s.active_preset() == active
    assert status()['ssSetup'] is None and serve._api_home({})['ssStart'] is None


def test_ss_setup_makes_only_missing_sets(ss):
    s = serve.SETTINGS
    s.update({'ss_player_id': ss})
    serve._api_presets_difficulty_set({'copyFrom': 'p1', 'levels': ['steady'], 'size': 5, 'source': 'ss'})
    s.add_preset('ScoreSaber', copy_from='p1')   # 段階の名前でない ScoreSaber のセットは数えない（下で取り先を変える）
    s.update({'source': 'ss'}, preset=s.preset_ids()[-1])
    serve._api_ss_setup_start({'id': ss})
    r = serve._api_ss_setup_lists({})
    assert [p['name'] for p in ss_presets()] == ['着実', 'ScoreSaber', '標準', 'チャレンジング']
    assert len(r['made']) == 2 and [x['name'] for x in r['sets']] == ['着実', 'ScoreSaber', '標準', 'チャレンジング']
    steady = ss_presets()[0]
    assert steady['values']['playlist_size'] == 5                 # 前からあるセットはそのまま
    # もう一度: 何も作らず、前からあるリストも作り直さない
    sst = serve._ss()[0]
    made_at = {p['id']: sst.q1('SELECT made_at FROM rec_lists WHERE preset=?', (p['id'],))['made_at'] for p in ss_presets()}
    serve._api_ss_setup_start({'id': ss})
    r = serve._api_ss_setup_lists({})
    assert r['made'] == [] and not r['full'] and len(ss_presets()) == 4
    assert {p['id']: sst.q1('SELECT made_at FROM rec_lists WHERE preset=?', (p['id'],))['made_at'] for p in ss_presets()} == made_at


def test_ss_set_names_follow_the_display_language(ss, monkeypatch):
    # 作るセットの名前・プレイリスト名は作る時の表示言語（settings.names()。英語なら Steady / Balanced / Challenging）。
    # 「もうある」はどちらの言語の名前でも見る（日本語で作った「着実」があれば Steady は作らない）
    s = serve.SETTINGS
    s.update({'ss_player_id': ss})
    serve._api_presets_difficulty_set({'copyFrom': 'p1', 'levels': ['steady'], 'size': 5, 'source': 'ss'})   # 日本語で作った「着実」
    monkeypatch.setattr(settings_mod, '_name_lang', [lambda: 'en'])
    serve._api_ss_setup_start({'id': ss})
    r = serve._api_ss_setup_lists({})
    assert [p['name'] for p in ss_presets()] == ['着実', 'Balanced', 'Challenging'] and len(r['made']) == 2
    assert [p['values']['playlist_title'] for p in ss_presets()][1:] == ['Next: Balanced', 'Next: Challenging']
    assert [p['values']['output_filename'] for p in ss_presets()][1:] == ['blnext-ss-standard.bplist', 'blnext-ss-challenge.bplist']


def test_ss_setup_when_presets_are_full(ss):
    s = serve.SETTINGS
    for i in range(MAX_PRESETS - 1):
        s.add_preset('セット%d' % i, copy_from='p1')
    serve._api_ss_setup_start({'id': ss})
    r = serve._api_ss_setup_lists({})
    assert r == {'sets': [], 'made': [], 'full': True} and not ss_presets()
    assert status()['ssSetup'] is None   # 終わりにする（セットは、アーカイブしてから準備をもう一度開くと作れる）


def test_ss_setup_errors(ss):
    def code(fn, body):
        with pytest.raises(serve.ApiError) as e:
            fn(body)
        return e.value.code
    assert code(serve._api_ss_setup_lists, {}) == 'no-ss-player'
    for bad in (None, 7015, '', '12a', '１２'):
        assert code(serve._api_ss_setup_start, {'id': bad}) == 'bad-request'
    assert code(serve._api_ss_setup_start, {'id': ss, 'target': 0}) == 'bad-value'
    assert serve.SETTINGS.get('ss_player_id') == ''              # だめな時は何も変えない
    assert serve._api_ss_setup_start({'id': '123'}) == {'fetched': False}   # まだ取っていない人
    assert code(serve._api_ss_setup_lists, {}) == 'no-ss-data' and not ss_presets()
    serve.SETTINGS.update({'player_id': ''})
    assert code(serve._api_ss_setup_start, {'id': ss}) == 'no-player'   # ScoreSaber だけの人は対象外


def test_export_all_by_source(ss):
    st = serve.STORE
    serve._api_ss_setup_start({'id': ss})
    ids = serve._api_ss_setup_lists({})['made']
    n = st.q1('SELECT COUNT(*) AS n FROM exports')['n']
    r = serve._api_export_all({'source': 'ss'})
    assert [x['preset'] for x in r['results']] == ids and all(x['ok'] for x in r['results'])
    assert st.q1('SELECT COUNT(*) AS n FROM exports')['n'] == n   # BeatLeader のセットは出さない（出力の記録・振り返りが変わらない）
    assert serve._ss()[0].q1('SELECT COUNT(*) AS n FROM exports')['n'] == 3
    assert [x['preset'] for x in serve._api_export_all({})['results']] == ['p1'] + ids   # 省けば全部
    with pytest.raises(serve.ApiError) as e:
        serve._api_export_all({'source': 'xx'})
    assert e.value.code == 'bad-request'


def test_ss_setup_with_real_fetch(tmp_path, monkeypatch):
    """まだ ScoreSaber を取っていない人: 選ぶ → 「更新」と同じ取得（BeatLeader と並べて ScoreSaber も。ss_player_id はその時に読む）→ 3つのセット"""
    monkeypatch.setattr(bhttp, 'GLOBAL_INTERVAL', 0)
    monkeypatch.setattr(bhttp, 'PLAYERS_INTERVAL', 0)
    monkeypatch.setattr(ssapi, 'INTERVAL', 0)
    bl, fss = FakeBL(), FakeSS()
    d = tmp_path / 'app'
    st = Store(str(d / 'data' / 'blnext.db'))
    s = Settings(str(d / 'config'))
    s.update({'player_id': bl.self_id, 'pool_above': 10, 'pool_below': 10})
    for k, v in (('SETTINGS', s), ('STORE', st), ('ENGINE', Engine(st, s)), ('SS_STORE', None), ('SS_ENGINE', None), ('SESSION', {}),
                 ('DATA_DIR', str(d))):
        monkeypatch.setattr(serve, k, v)
    ref = Refresher(st, s, lambda: BLClient('t', opener=bl), ss_store=lambda: serve._ss()[0], ss_client_factory=lambda: SSClient('t', opener=fss))
    try:
        assert not ref.run_sync()['error'] and serve._ss_if_any() is None   # BeatLeader だけ（ScoreSaber の DB は作らない）
        assert serve._api_ss_setup_start({'id': fss.self_id}) == {'fetched': False}
        p = ref.run_sync()
        assert not p['error'] and not [w for w in p['warnings'] if w['code'].startswith('ss')]
        r = serve._api_ss_setup_lists({})
        assert [x['name'] for x in r['sets']] == LEVEL_NAMES and len(r['made']) == 3
        assert [x['name'] for x in serve.SETTINGS.presets(brief=True)] == ['スタンダード', *LEVEL_NAMES]
    finally:
        st.close()
        if serve.SS_STORE is not None:
            serve.SS_STORE.close()
