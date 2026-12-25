# BL＋SS のセット（v2.2.0。両方でランクの譜面だけから作るセット）の画面: 取り先の3つ目（設定・セットを足す小さな画面。難しさ違いのセットでは選べない）・
# タブと名前の印・一覧とまとめの BL / SS の2つの数字・開いた欄・書き込みと両方の DB の記録・データが無い時の案内・全部のセットを作り直す知らせ・
# ホームの振り返り・課題曲リストへ入れる時の取り先。データは作り物（test_ss_ui.py と同じ）。崩れは test_screens.py の STATES（bothSet など）
import json, os

from test_screens import both_set, ss_player, ss_set
from test_ss_ui import MARKS, SRC
from test_stats_warn import click_write, toast_has

LINES = "[...document.querySelector('.recList .recRow[data-id=\"%s\"]').querySelectorAll('.srcLine')].map(x=>x.innerText.replace(/\\s+/g,''))"
CHOICES = "[...document.querySelectorAll('%s input[type=radio]')].map(x=>[x.value, x.checked, x.disabled])"


def test_settings_choice(ui):
    s = ui.serve
    ui.open('settings')   # ScoreSaber のプレイヤーがまだ無い: ScoreSaber を使う2つは選べない
    assert ui.js(CHOICES % '.srcBox') == [['bl', True, False], ['ss', False, True], ['both', False, True]]
    assert not ui.js("document.querySelector('.row[data-key=exclude_other_sets]').innerText.includes('先に曲を選び')")
    ss_player(ui)
    s.SETTINGS.update({'star_min': 3, 'star_max': 6}, preset='p1')
    ui.open('settings')
    assert 'BeatLeader＋ScoreSaber（両方でランクの曲だけ）' in ui.js("document.querySelector('.srcBox').innerText")
    ui.click_sel('.srcBox input[value=both]')
    toast_has(ui, 'BeatLeader＋ScoreSaber に切り替えました。')
    ui.until(MARKS + ".join()==='BL+SS'", what='タブの印')
    v = s.SETTINGS.values('p1')
    assert v['source'] == 'both' and (v['star_min'], v['star_max']) == (3, 6)   # 同じ BeatLeader の★なので、★の範囲はそのまま
    assert ui.js("document.getElementById('titleMark').innerText") == 'ゲームの中の名前: [BL+SS] 次回おすすめ（頭に「[BL+SS]」を必ず付けます）'
    # 推定は BeatLeader の物なので、隠す項目は無い。「同じ曲を入れない」の説明に、先に選ぶ事を足す
    assert ui.js("!!document.querySelector('.row[data-key=min_clear]') && !document.querySelector('.ssHidden')")
    assert ui.js("document.querySelector('.row[data-key=exclude_other_sets]').innerText.includes('先に曲を選び')")
    # ScoreSaber のプレイヤーを外す時は、BL＋SS のセットも数えて確かめる
    ui.click_sel('.ssBox .ssOff')
    assert 'ScoreSaber を使うセットが 1 個あります' in ui.js("document.querySelector('.ssBox .ssOff').innerText")


def test_add_dialog_and_difficulty_dialog(ui):
    s = ui.serve
    ss_player(ui)
    ui.open('recommend')
    ui.click_sel('.presetTab.add')
    ui.until("!!document.querySelector('.modal .srcChoice')", what='取り先の欄')
    ui.js("document.querySelector('.modal input[type=text]').value='両方で稼ぐ'; true")
    ui.click_sel('.srcChoice input[value=both]')
    ui.click_sel('.modal .modalFoot button', text='作る')
    ui.until(MARKS + ".join()==='BL,BL+SS' && !!document.querySelector('.sumBoth')", what='BL＋SS のセットの一覧')
    p = next(p for p in s.SETTINGS.presets(brief=True) if p['name'] == '両方で稼ぐ')
    assert p['source'] == 'both' and s.SETTINGS.active_preset() == p['id']
    # 難しさ違いのセットでは選べず、BeatLeader を選んである
    ui.click_sel('.diffSetBtn')
    ui.until("!!document.querySelector('.modal .srcChoice')", what='難しさ違いのセットの小さな画面')
    assert ui.js(CHOICES % '.srcChoice') == [['bl', True, False], ['ss', False, False]]
    ui.click_sel('.modal .modalFoot button', text='作る')
    ui.until("!document.querySelector('.modal') && document.querySelectorAll('.presetTab .srcMark').length===4", what='作り終わる')
    assert [p['source'] for p in s.SETTINGS.presets(brief=True)] == ['bl', 'both', 'bl', 'bl']


def test_list_summary_and_opened_song(ui, monkeypatch):
    s = ui.serve
    pid = both_set(ui)
    opened = []
    monkeypatch.setattr(s, 'open_browser', opened.append)
    ui.open('recommend')
    r = s._api_recommend({'preset': pid})
    c = next(c for c in r['items'] if c['kind'] == 'played')
    x, sm = c['ss'], r['summary']
    assert ui.js(MARKS) == ['BL', 'BL+SS'] and ui.js("document.querySelector('.plTitle').innerText") == '[BL+SS] 次回おすすめ（両方）'
    # 一覧: ★・総PP・国内順位が、BL と SS の2行
    rank = lambda n: '+%d位' % n if n else '—'
    assert ui.js(LINES % c['leaderboard_id']) == ['BL%.2f' % c['stars'], 'SS%.2f' % x['stars'], 'BL+%.2f' % c['gain'], 'SS+%.2f' % x['gain'],
                                                  'BL' + rank(c['rank_up']), 'SS' + rank(x['rank_up'])]
    # まとめ: 両方の見込みと国内順位の動き
    sides = ui.js("[...document.querySelectorAll('.sumBoth .sumSide')].map(x=>x.innerText.replace(/\\s+/g,''))")
    for text, mark, y in zip(sides, ('BL', 'SS'), (sm, sm['ss'])):
        assert text.startswith('%s+%.2fPP' % (mark, y['gain'])) and '国内#%d→#%d' % (y['rank'], y['newRank']) in text
    assert 'BeatLeader の★で見ます' in ui.js("document.querySelector('.condItem[data-key=star_min]').innerText")
    # 開いた欄: BeatLeader の説明（JD・評価も）の後に ScoreSaber の分。ランキングのボタンは両方（それぞれの譜面の ID）
    ui.click_sel('.recList .recRow[data-id="%s"] .songName' % c['leaderboard_id'])
    ui.until("!!document.querySelector('.reasons .ssWhy')", what='ScoreSaber の分')
    text = ui.js("document.querySelector('.reasons').innerText")
    why = ui.js("document.querySelector('.reasons .ssWhy').innerText")
    assert 'BeatLeader の評価' in text and 'JD' in text and '自分のリプレイ' in text
    assert 'ScoreSaber では★%.2f' % x['stars'] in why and '平均すると +%.2f' % x['gain'] in why
    ui.click_sel('.reasons .blLb')
    toast_has(ui, 'BeatLeader のこの譜面のページを開きました')
    ui.click_sel('.reasons .ssLb')
    toast_has(ui, 'ScoreSaber のこの譜面のページを開きました')
    assert opened == [s.bl.leaderboard_url(c['leaderboard_id']), s.ssapi.leaderboard_url(x['id'])]
    # BeatLeader のセットの一覧は今までどおり（2行にしない）
    ui.click_sel('.presetTab', text='スタンダード')
    ui.until("(document.querySelector('.presetTab.on')?.innerText || '').includes('スタンダード') && !!document.querySelector('.recList')", what='BeatLeader のセット')
    assert not ui.js("!!document.querySelector('.srcLine, .sumBoth, .sumMain .srcMark')")


def test_write_is_recorded_on_both_sides(ui):
    s = ui.serve
    pid = both_set(ui)
    ui.open('recommend')
    click_write(ui)
    toast_has(ui, '曲を書き込みました')
    with open(os.path.join(s.SETTINGS.get('beat_saber_dir'), 'Playlists', s.SETTINGS.values(pid)['output_filename']), encoding='utf-8') as f:
        d = json.load(f)
    assert d['playlistTitle'] == '[BL+SS] 次回おすすめ（両方）' and 'BL: 国内' in d['playlistDescription'] and 'SS: 国内' in d['playlistDescription']
    assert [st.q1('SELECT COUNT(*) AS n FROM recommendation_runs WHERE preset=?', (pid,))['n'] for st in (s.STORE, s._ss_if_any())] == [1, 1]
    # ホーム: どちらの表示の振り返りにも出て、見込みはその取り先の物
    sm = s._api_recommend({'preset': pid})['summary']
    for src, want in (('bl', sm['gain']), ('ss', sm['ss']['gain'])):
        s.SETTINGS.update({'home_source': src})
        ui.open('home')
        if ui.js("!!document.querySelector('.revTabs')"):
            ui.click_sel('.revTabs .presetTab', text='両方')
            ui.until("!!document.querySelector('.revTabs .presetTab.on .srcMark.both')", what='BL+SS の印のタブ')
        assert '+%.2f' % want in ui.js("document.querySelector('.revSumExp').innerText")
        assert 'クリアの見込み × 総PP見込み' in ui.js("document.querySelector('.revSumExp').title")   # ScoreSaber の表示でも、クリアの見込みを掛けた合計


def test_no_data_messages(ui):
    s = ui.serve
    both_set(ui)
    s.SETTINGS.update({'ss_player_id': ''})
    ui.open('recommend')
    ui.until("!!document.querySelector('.card.empty')", what='案内')
    text = ui.js("document.querySelector('.card.empty').innerText")
    assert 'まだ BeatLeader＋ScoreSaber のリストを作れません' in text and '「ScoreSaber のプレイヤー」を選んでください' in text
    s.SETTINGS.update({'ss_player_id': '123456'})   # 選んだが、まだ取得していない
    ui.open('recommend')
    ui.until("!!document.querySelector('.card.empty')", what='案内')
    assert '上の「更新」で両方のデータを取得してください' in ui.js("document.querySelector('.card.empty').innerText")
    ui.click_sel('.presetTab', text='スタンダード')
    ui.until("!!document.querySelector('.recList')", what='BeatLeader のセット')


def test_rebuild_all_names_the_set(ui):
    ss_set(ui)
    both_set(ui)
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    toast_has(ui, '3個のセットを作り直しました（個別: [BL+SS] 両方 [BL] スタンダード [SS] ScoreSaber）。')


def test_songs_go_to_a_practice_list(ui):
    """BL＋SS のセットのリストから課題曲リストへ入れる（曲の取り先は BeatLeader）"""
    s = ui.serve
    pid = both_set(ui)
    n = len(s._api_recommend({'preset': pid})['items'])
    lid = s._api_practice_create({'name': '課題'})['id']
    ui.open('recommend')
    ui.click_sel('.presetTab', text='課題')
    ui.until("!!document.querySelector('.prGuide')", what='課題曲リスト')
    ui.click_sel('.prGuide button', text='ほかのセットから入れる')
    ui.until("document.querySelectorAll('.prPickSong').length>0", what='セットの曲')
    assert '[BL+SS] 両方' in ui.js("document.getElementById('prSet').innerText")
    ui.click_sel('.prSetsDlg button', text='全部に印を付ける')
    ui.click_sel('.prSetsDlg .primary')
    toast_has(ui, '%d曲を集めた曲に入れました' % n)
    assert len(s._api_practice_get({'id': lid})['songs']) == n
