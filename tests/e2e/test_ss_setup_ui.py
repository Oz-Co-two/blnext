# ScoreSaber の準備の小さな画面（web/js/sssetup.js）と3つの入口: 起動した時に1回だけ聞く・ホームの見出しの右のボタン・初回の準備の最後の画面・
# 設定の「ScoreSaber のプレイヤー」。ScoreSaber の検索は作り物の ScoreSaber、取得はふり（ネットに出ない）。作り物のデータの ScoreSaber の DB は
# 取得済み（自分＝app.ss_id）なので、取得の所を通すテストは ss_last_run_at を「取得のふりが終わるまでは無い」に差し替える
import json

import pytest

from conftest import FakeRefresher
from test_screens import fake_ss_find, ss_player
from test_setup_ui import choose as choose_bl, fresh   # noqa: F401（fresh は fixture）

DLG = "document.querySelector('.ssDlg')"
TEXT = "(" + DLG + "?.innerText||'')"
ASK = "!!document.querySelector('.ssAskDlg')"
START = "#main .pageHead .ssStart"
READY = TEXT + ".includes('ScoreSaber の準備ができました')"
LEVELS = ['着実', '標準', 'チャレンジング']


@pytest.fixture
def wiz(ui, monkeypatch):
    """ScoreSaber の検索を作り物に、取得をふりにする。ScoreSaber のデータは、取得のふりが最後まで終わるまでは無い扱い"""
    s = ui.serve
    fake = FakeRefresher(total=3)
    monkeypatch.setattr(s, 'REFRESHER', fake)
    fake_ss_find(s, monkeypatch)
    real = s.ss_last_run_at
    monkeypatch.setattr(s, 'ss_last_run_at', lambda pid: real(pid) if fake.started and not fake.running and not fake.cancelled else None)
    return fake


def ss_names(ui):
    return [p['name'] for p in ui.serve.SETTINGS.presets(brief=True) if p['source'] == 'ss']


def pick_me(ui):
    """① で「BeatLeader の自分から探す」（BeatLeader の名前で ScoreSaber を探す）→ 作り物の ScoreSaber の自分を ID で探して選ぶ"""
    ui.click_sel('.ssDlg .ssFindMe')
    ui.until("document.querySelectorAll('.ssDlg .result').length>0", what='BeatLeader の自分から探した候補')
    assert 'BeatLeader の名前で ScoreSaber を探しました' in ui.js(TEXT)
    ui.js("document.getElementById('ssSetupQuery').value='https://scoresaber.com/u/%s?page=2'; true" % ui.ss_id)   # URL をそのまま貼った
    ui.click_sel('.ssDlg .ssSearch')
    ui.until("document.querySelectorAll('.ssDlg .result').length===1 && " + TEXT + ".includes('SS Player 15')", what='ID で探した人')
    ui.click_sel('.ssDlg .result button', text='この人です')


def test_ss_wizard_from_home(ui, wiz):
    s = ui.serve
    bl_presets = s.SETTINGS.presets()
    ui.open('home')
    assert not ui.js(ASK)                                    # 作り物のデータはもう答えた（あとで）
    assert ui.js("document.querySelector('%s').textContent" % START) == 'ScoreSaber も使う'
    ui.click_sel(START)
    ui.until("!!" + DLG, what='ScoreSaber の準備')
    assert 'ScoreSaber も使う' in ui.js(TEXT) and ui.js("document.querySelector('.ssDlg .ssCurrent').hidden") is True
    pick_me(ui)
    ui.until(READY, timeout=20, what='3つのリストができた')
    assert wiz.started == 1                                  # 選ぶと取得（BeatLeader と並べて ScoreSaber も）を始める
    assert s.SETTINGS.get('ss_player_id') == ui.ss_id and s.SETTINGS.get('ss_target_country_rank') == 10   # 14位の上の切りのよい順位
    assert ss_names(ui) == LEVELS and s.STORE.meta('ss_setup_pending') is None
    rows = ui.js("[...document.querySelectorAll('.ssDlg .setupSet .sn')].map(e=>e.textContent)")
    assert [x.split('★')[0] for x in rows] == LEVELS
    assert '[SS]' in ui.js(TEXT) and 'BeatLeader のプレイリストと設定はそのままです' in ui.js(TEXT)
    assert ui.layout_issues() == []
    assert [p for p in s.SETTINGS.presets() if p['values']['source'] == 'bl'][0]['values']['playlist_size'] == bl_presets[0]['values']['playlist_size']
    # 「プレイリストを見る」: ScoreSaber の着実を開く
    ui.click_sel('.ssDlg .ssToRec')
    ui.until("!" + DLG + " && document.body.dataset.screen==='recommend' && !document.body.dataset.busy", what='おすすめへ')
    assert ui.js("document.querySelector('.presetTab.on').textContent") == 'SS着実'
    # ホーム: 切り替えが出て、ボタンは出ない
    ui.open('home')
    assert ui.js("!!document.querySelector('.homeSrc')") and not ui.js("!!document.querySelector('%s')" % START)


def test_ss_wizard_to_home_and_write(ui, wiz):
    s = ui.serve
    ui.open('home')
    ui.click_sel(START)
    ui.until("!!" + DLG)
    pick_me(ui)
    ui.until(READY, timeout=20, what='3つのリストができた')
    n_bl = s.STORE.q1('SELECT COUNT(*) AS n FROM exports')['n']
    ui.click_sel('.ssDlg button', text='Beat Saber に書き込む')
    ui.until(TEXT + ".includes('書き込みました')", timeout=15, what='書き込んだ知らせ')
    import os
    pl = s.SETTINGS.get('beat_saber_dir') + '/Playlists/'
    assert all(os.path.isfile(pl + 'blnext-ss-%s.bplist' % x) for x in ('steady', 'standard', 'challenge'))
    with open(pl + 'blnext-ss-steady.bplist', encoding='utf-8') as f:
        assert json.load(f)['playlistTitle'] == '[SS] 次回 着実'
    assert s.STORE.q1('SELECT COUNT(*) AS n FROM exports')['n'] == n_bl   # BeatLeader のセットは書き込まない
    # 「ホームで ScoreSaber を見る」: ホームを ScoreSaber の表示に
    ui.click_sel('.ssDlg .ssToHome')
    ui.until("!" + DLG + " && !!document.querySelector('.homeSrc .presetTab.on[data-source=ss]')", what='ScoreSaber の表示')
    assert s.SETTINGS.get('home_source') == 'ss'


def test_ss_wizard_close_and_continue(ui, wiz):
    s = ui.serve
    wiz.total = wiz.ss_total = 1000
    ui.open('home')
    ui.click_sel(START)
    ui.until("!!" + DLG)
    pick_me(ui)
    ui.until("document.querySelectorAll('.ssDlg .refMeter.both .stripBar').length===2", what='両方の取得の進み具合')
    assert all(x in ui.js(TEXT) for x in ('BeatLeader と一緒に', 'BeatLeader の比較対象のスコア 1000人中', 'ScoreSaber の比較対象のスコア 1000人中'))
    wiz.total = 3                                            # BeatLeader が先に終わった: ScoreSaber の分だけになる
    ui.until("document.querySelectorAll('.ssDlg .refMeter:not(.both) .stripBar').length===1", what='片方だけの進み具合')
    assert 'ScoreSaber の比較対象のスコア' in ui.js(TEXT) and 'BeatLeader の比較対象のスコア' not in ui.js(TEXT)
    ui.click_sel('.ssDlg .ssCancel', text='やめる')
    ui.until(TEXT + ".includes('取得をやめました')", what='やめた知らせ')
    assert ui.js("document.querySelector('#toast').className") == ''   # 小さな画面が出すので、下の知らせは出さない
    ui.click_sel('.ssDlg button', text='閉じる（次に開いた時に続けます）')
    ui.until("!" + DLG + " && !!document.querySelector('.homeSrc')", what='閉じて描き直す（切り替えが出る）')
    assert s.STORE.meta('ss_setup_pending') == '1' and ss_names(ui) == []
    # 開き直しても勝手には開かない。見出しの右のボタンが「続ける」になる
    ui.open('home')
    ui.wait(0.3)
    assert not ui.js("!!" + DLG)
    assert ui.js("document.querySelector('%s').textContent" % START) == 'ScoreSaber の準備を続ける'
    wiz.total = wiz.ss_total = 3
    ui.click_sel(START)
    ui.until(READY, timeout=20, what='続きから（まだ取っていないので取得してからリスト）')
    assert wiz.started == 2 and ss_names(ui) == LEVELS


def test_refresh_after_closing_continues(ui, wiz):
    # 準備を閉じた後に、上の「更新」で取り終えたら、リストを作る所から続ける
    wiz.total = 1000
    ui.open('home')
    ui.click_sel(START)
    ui.until("!!" + DLG)
    pick_me(ui)
    ui.until(TEXT + ".includes('比較対象のスコア')", what='取得の進み具合')
    ui.click_sel('.ssDlg .ssCancel', text='やめる')
    ui.until(TEXT + ".includes('取得をやめました')", what='やめた知らせ')
    ui.click_sel('.ssDlg button', text='閉じる（次に開いた時に続けます）')
    ui.until("!" + DLG)
    wiz.total = 3
    ui.click_sel('#refreshBtn')
    ui.until(READY, timeout=20, what='続ける')
    assert ss_names(ui) == LEVELS


def test_ss_fetch_failure(ui, wiz, monkeypatch):
    # ScoreSaber の取得だけ失敗（BeatLeader の結果は残る）: 小さな画面が ScoreSaber の失敗を出し、もう一度で進む
    real = wiz.progress

    def progress():
        p = real()
        if not p['running'] and wiz.started == 1:
            p['warnings'] = [{'code': 'ss', 'detail': 'offline'}]
        return p
    monkeypatch.setattr(wiz, 'progress', progress)
    ui.open('home')
    ui.click_sel(START)
    ui.until("!!" + DLG)
    pick_me(ui)
    ui.until(TEXT + ".includes('取得できませんでした')", what='失敗の知らせ')
    assert 'ScoreSaber につながりません' in ui.js(TEXT)
    ui.click_sel('.ssDlg button', text='もう一度')
    ui.until(READY, timeout=20, what='もう一度で進む')


def test_ask_once(ui, wiz):
    s = ui.serve
    for answer, label in (('later', 'あとで'), ('no', '使わない')):
        s.STORE.set_meta('ss_offer', None)
        ui.open('home')
        ui.until(ASK, what='起動した時に聞く')
        assert 'ScoreSaber も使いますか' in ui.js("document.querySelector('.ssAskDlg').innerText")
        assert ui.layout_issues() == []
        ui.click_sel('.ssAskDlg button', text=label)
        ui.until("!" + ASK, what='閉じる')
        assert s.STORE.meta('ss_offer') == answer
        assert ui.js("!!document.querySelector('%s')" % START) == (answer == 'later')   # 「使わない」はホームのボタンも消す
        ui.open('home')                                       # 二度と聞かない
        ui.wait(0.3)
        assert not ui.js(ASK)
        assert ui.js("!!document.querySelector('%s')" % START) == (answer == 'later')
    s.STORE.set_meta('ss_offer', None)
    ui.open('home')
    ui.until(ASK)
    ui.click_sel('.ssAskDlg button', text='準備する')
    ui.until("!" + ASK + " && !!" + DLG, what='準備の小さな画面')
    assert s.STORE.meta('ss_offer') == 'yes'
    # 「使わない」と答えた人も、設定の「ScoreSaber のプレイヤー」から始められる
    s.STORE.set_meta('ss_offer', 'no')
    ui.open('settings')
    ui.click_sel('.ssBox .ssWizard')
    ui.until("!!" + DLG, what='設定から開く')


@pytest.mark.parametrize('case', ['ss-player', 'ss-set'])
def test_not_asked(ui, case):
    s = ui.serve
    s.STORE.set_meta('ss_offer', None)
    if case == 'ss-player':
        ss_player(ui)
    else:   # プレイヤーを外しただけの人（ScoreSaber のセットが残っている）
        pid = s.SETTINGS.add_preset('ScoreSaber', copy_from='p1')
        s.SETTINGS.update({'source': 'ss'}, preset=pid)
    ui.open('home')
    ui.wait(0.4)
    assert not ui.js(ASK)


def test_bl_setup_continues_to_ss(ui, fresh, monkeypatch):
    # まっさらから: 初回の準備の最後に「ScoreSaber も使う」→ そのまま ScoreSaber の準備へ。起動した時には聞かない
    ui.serve.STORE.set_meta('ss_offer', None)
    fake_ss_find(ui.serve, monkeypatch)
    ui.open('home')
    ui.until("!!document.querySelector('.setupDlg')", what='初回の準備')
    assert not ui.js(ASK)
    choose_bl(ui)
    ui.until("(document.querySelector('.setupDlg')?.innerText||'').includes('準備ができました')", timeout=20, what='3つのリストができた')
    assert ui.serve.STORE.meta('ss_offer') == 'first'
    assert 'ScoreSaber のデータでも3つのプレイリスト' in ui.js("document.querySelector('.setupSsOffer').innerText")
    assert ui.layout_issues() == []
    ui.click_sel('.setupDlg .setupSs', text='ScoreSaber も使う')
    ui.until("!document.querySelector('.setupDlg') && !!" + DLG + " && !!document.getElementById('ssSetupQuery')", what='ScoreSaber の準備の①')
    ui.click_sel('.ssDlg .ssLater', text='あとで')
    ui.until("!" + DLG)
    ui.open('home')                                          # 初回の準備をした人には、起動した時にも聞かない（ボタンは出る）
    ui.wait(0.3)
    assert not ui.js(ASK) and ui.js("!!document.querySelector('%s')" % START)


def test_bl_setup_has_no_ss_offer_when_ss_is_used(ui, fresh):
    ss_player(ui)
    ui.open('home')
    ui.until("!!document.querySelector('.setupDlg')")
    choose_bl(ui)
    ui.until("(document.querySelector('.setupDlg')?.innerText||'').includes('準備ができました')", timeout=20)
    assert not ui.js("!!document.querySelector('.setupSsOffer')")
    assert 'null' not in ui.js("document.querySelector('.setupDlg').innerText")


def test_settings_opens_wizard_for_current_player(ui):
    # もう ScoreSaber のプレイヤーがある人: 今の人のまま進める（取得済みなら取得を飛ばす）。足りないセット（標準・チャレンジング）だけ作る
    s = ui.serve
    ss_player(ui)
    s._api_presets_difficulty_set({'copyFrom': 'p1', 'levels': ['steady'], 'size': 5, 'source': 'ss'})
    s.SETTINGS.update({'active_preset': 'p1'})
    ui.open('settings')
    ui.click_sel('.ssBox .ssWizard', text='ScoreSaber の準備を開く')
    ui.until("!!" + DLG + " && !document.querySelector('.ssDlg .ssCurrent').hidden", what='今のプレイヤー')
    assert 'SS Player 15' in ui.js("document.querySelector('.ssDlg .ssCurrent').innerText")
    ui.click_sel('.ssDlg .ssKeep', text='この人で進む')
    ui.until(READY, timeout=20, what='リストができた')
    assert ss_names(ui) == LEVELS
    assert s.SETTINGS.values(s.SETTINGS.preset_ids()[1])['playlist_size'] == 5   # 前からあるセットはそのまま
    assert s.SETTINGS.active_preset() == 'p1'                                    # 開いているセットは変えない
    # もう一度: 何も作らない
    ui.open('settings')
    ui.click_sel('.ssBox .ssWizard')
    ui.until("!!" + DLG + " && !document.querySelector('.ssDlg .ssCurrent').hidden")
    ui.click_sel('.ssDlg .ssKeep')
    ui.until(READY, timeout=20)
    assert 'もうあったので、新しくは作っていません' in ui.js(TEXT) and ss_names(ui) == LEVELS


def test_ss_wizard_large_text(ui, wiz):
    ui.serve.SETTINGS.update({'ui_scale': 145})
    ui.resize(960)
    ui.open('home')
    ui.click_sel(START)
    ui.until("!!" + DLG)
    pick_me(ui)
    ui.until(READY, timeout=20)
    assert ui.layout_issues() == []
