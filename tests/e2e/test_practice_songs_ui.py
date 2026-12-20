# 画面の操作: 難易度を決めない（曲だけの）課題曲リスト（v2.1.0 の初めの値。web/js/screens/practice.js・practicecollect.js・practicelists.js の whole）。
# 一覧に出る値（どの難易度の物か）・条件のカードの「難易度」・集める4通り（難易度で聞かない・入らない、が無い）・書き出し・自分のリプレイ。
# 難易度を決めるリストの操作は test_practice_ui.py
import json
import os

from conftest import fake_replays
from fakebeatsaver import fake_beatsaver
from practicedata import more_diffs, practice_files, practice_saver, song_list
from test_practice_ui import ALL, COUNT, NOW, ROWS, P, simple, state, until_now
from test_screens import open_practice
from test_stats_warn import toast_has

DIFF_WORDS = ('Expert', 'Hard', 'Normal', 'Easy')
CELLS = ("Object.fromEntries([...document.querySelectorAll('.prAll .recRow:not(.head)')].map(r=>[r.querySelector('.songName').innerText,"
         " [...r.querySelectorAll(':scope > .num')].map(e=>e.innerText.split('\\n').filter(Boolean).join(' '))]))")
CHECKED = "document.querySelector('.prCond input[name=prDiffs]:checked').value"


def star(ui, key, v):
    ui.js("(()=>{const e=document.querySelector('.prStar[data-key=%s]'); e.value='%s'; e.dispatchEvent(new Event('change',{bubbles:true}));})(); true" % (key, v))


def no_diff_words(ui, sel):
    """sel の中に、難易度の名前・難易度を選ぶ欄が無い"""
    text = ui.js(f"document.querySelector({json.dumps(sel)}).innerText")
    assert not [w for w in DIFF_WORDS if w in text], text
    assert ui.js(f"document.querySelectorAll({json.dumps(sel + ' :is(.prSpecOnly, .prUnranked, input[data-mode])')}).length") == 0
    return text


def test_values_say_which_difficulty(ui):
    lid = song_list(ui)
    open_practice(ui)
    until_now(ui, lid)
    assert ui.js(CHECKED) == 'song'
    assert ui.js("[...document.querySelectorAll('.prNow .head .th')].map(b=>b.innerText.split('\\n')[0])")[0].startswith('曲 / マッパー')
    c = ui.js(CELLS)
    # ★は幅・自己ベストは一番最近遊んだ難易度・最後に遊んだ日はどの難易度でも・推定と総PP は一番伸びそうな難易度
    assert c['Song LB008'][0] == '1.60〜 3.80' and c['Song LB008'][1] == '97.12% Hard 9日前' and c['Song LB008'][2] == '2日前'
    assert c['Song LB008'][3].endswith('% Expert+') and c['Song LB008'][4].endswith(' Expert+')
    assert c['Song LB012'][0] == '4.20' and c['Song LB012'][1].split()[1] == 'Expert+'          # 難易度が1つだけの曲
    assert c['Song LB024'][1] == '—' and c['Song LB024'][2] == 'まだ'
    assert c['記録のあるランク外の曲'] == ['—', '92.34% Hard 4日前', '4日前', '—', '—'] and c['聞いていないランク外の曲'] == ['—'] * 5
    assert ui.js("[...document.querySelectorAll('.prAll .recRow:not(.head)')].find(r=>r.innerText.includes('Song LB008')).querySelector('.prStars').title").split('\n') == [
        'Expert+ ★3.80', 'Expert ★3.00', 'Hard ★2.30', 'Expert ワンセイバー ★1.60']
    names = ui.js("[...document.querySelectorAll('.prAll .line1')].map(e=>e.innerText)")
    assert not any(w in n for n in names for w in DIFF_WORDS) and ui.js("document.querySelectorAll('.prNoDiff').length") == 0
    mark = "[...document.querySelectorAll('.prNow .recRow:not(.head)')].find(r=>r.innerText.includes('記録のあるランク外の曲')).querySelector('.revTag').innerText"
    assert ui.js(mark) == '伸びた +2.22% Hard'
    # ★の見出し: 一番上の★の順に並べ替えられる
    ui.click_sel('.prNow .head .th', text='★')
    top = {s['song']: s['stars'] or 0 for s in state(ui, lid)['songs']}
    ui.until("document.querySelector('.prNow .head .th.on')?.innerText.startsWith('★')", what='★の順')
    tops = [top[i] for i in until_now(ui, lid)]
    assert tops == sorted(tops, reverse=True) and tops[0] > tops[1]


def test_create_collect_and_write(ui):
    """作る → 案内 → ほかのセットから入れる → 書き込む。どこにも難易度が出ない・ファイルに難易度が無い"""
    ui.open('recommend')
    ui.click_sel('.presetTab.prNew')
    ui.until("!!document.querySelector('.prNewDlg input')")
    assert '集めるのは曲だけで、難易度はゲームの中で選びます' in ui.js("document.querySelector('.prNewDlg').innerText")
    ui.js("document.querySelector('.prNewDlg input').value='曲だけ'; true")
    ui.click_sel('.prNewDlg button', text='作る')
    ui.until("!!document.querySelector('.prGuide')")
    assert '集めるのは曲だけで、難易度はゲームの中で選びます' in no_diff_words(ui, '.prGuide') and ui.js(CHECKED) == 'song'
    lid = P(ui).lists()[0]['id']
    ui.click_sel('.prFromSets')
    ui.until("document.querySelectorAll('.prPickSong').length===15")
    no_diff_words(ui, '.prSetsDlg')
    for i in (0, 2, 3):
        ui.click_sel('.prPickSong input', index=i)
    ui.click_sel('.prSetsDlg button', text='3曲を入れる')
    toast_has(ui, '3曲を集めた曲に入れました。')
    until_now(ui, lid)
    assert len(ui.js(NOW)) == 3 and '集めた曲 3 の中から' in ui.js("document.querySelector('.prSum').innerText")
    assert ui.js("document.querySelector('.prAll .listTitle').innerText").split() == ['集めた曲', '3曲']
    ui.click_sel('.prSum button', text='Beat Saber に書き込む')
    toast_has(ui, '3曲を書き込みました。')
    with open(os.path.join(ui.serve.SETTINGS.get('beat_saber_dir'), 'Playlists', 'blnext-my-%d.bplist' % lid), encoding='utf-8') as f:
        pl = json.load(f)
    assert len(pl['songs']) == 3 and not any('difficulties' in s for s in pl['songs'])
    ui.click_sel('.prFromSets')                                                    # もう入っている曲は押せない
    ui.until("document.querySelectorAll('.prPickSong.has').length===3")


def test_import_is_never_blocked_by_difficulty(ui, monkeypatch):
    """★の範囲は空から始まり、全部の曲が候補になる。難易度を決めるリストで入れた★の範囲は出てこない"""
    practice_files(ui)
    fake_beatsaver(ui.serve, monkeypatch, practice_saver())
    by_diff = simple(ui, 1, '難易度あり')
    lid = P(ui).create('曲だけ')
    open_practice(ui)
    ui.click_sel('.prAll .prFromFile')
    ui.until("!!document.querySelector('.prFile')")
    ui.click_sel('.prFile', text='ランク外の曲が多い')
    ui.until("!!document.querySelector('.prPut')")
    star(ui, 'starMax', 3.4)
    ui.until(f"{COUNT}.includes('★の範囲の外 2')", what='難易度ありのリストで★の上限を入れた')
    ui.key('Escape')
    open_practice(ui, 1)
    ui.click_sel('.prFromFile')
    ui.until("!!document.querySelector('.prFile')")
    ui.click_sel('.prFile', text='ランク外の曲が多い')
    ui.until("!!document.querySelector('.prPut')")
    assert ui.js("[...document.querySelectorAll('.prStar')].map(e=>e.value)") == ['', '']
    text = no_diff_words(ui, '.prImpDlg')
    assert 'この範囲の難易度がある曲だけにします（空なら全部の曲）' in text and '譜面' not in text
    r = ui.js(ROWS)
    assert r['Song LB110'] == [True, '★14.00'] and r['ワンセイバーだけの曲'] == [True, 'ランク外'] and r['指定の無いランク外の曲'] == [True, 'ランク外']
    assert all(v[0] for v in r.values()) and ui.js(COUNT) == '8曲が入ります'      # BeatSaver に無い曲も、名前が分かれば入る
    star(ui, 'starMin', 4)
    ui.until(f"{COUNT}.startsWith('2曲が入ります')", what='範囲に入る難易度のある曲だけ')
    assert '入らない 6曲（★の範囲の外 1・ランク外 5）' in ui.js(COUNT)
    star(ui, 'starMin', '')
    ui.until(f"{COUNT}==='8曲が入ります'")
    ui.click_sel('.prImpDlg .prPickSong', text='Song LB110')
    ui.click_sel('.prPut', text='7曲を入れる')
    toast_has(ui, '「ランク外の曲が多い」から 7曲を集めた曲に入れました。')
    ui.until(f"{ALL}.length===7 && !document.querySelector('.modal')", what='入った')
    assert {(r_['mode'], r_['difficulty']) for r_ in ui.serve.STORE.q('SELECT mode, difficulty FROM practice_songs WHERE list_id=?', (lid,))} == {('', '')}
    # もう一度開くと空から。入っている曲は押せない
    ui.click_sel('.prAll .prFromFile')
    ui.until("!!document.querySelector('.prFile')")
    ui.click_sel('.prFile', text='ランク外の曲が多い')
    ui.until("!!document.querySelector('.prPut')")
    assert ui.js("[...document.querySelectorAll('.prStar')].map(e=>e.value)") == ['', ''] and ui.js(COUNT) == '1曲が入ります · もう入っている 7曲' and ui.js(ROWS)['Song LB020'] == [None, '✓ ★5.00']
    ui.click_sel('.prImpDlg .prBack')                                              # お気に入りは印なしから
    ui.until("!!document.querySelector('.prFile.fav')")
    ui.click_sel('.prFile.fav')
    ui.until("document.querySelector('.prImpHead h2')?.innerText.includes('お気に入り') && !!document.querySelector('.prPut')")
    assert ui.js(COUNT).startswith('0曲が入ります') and ui.js("document.querySelector('.prPut').disabled")
    ui.key('Escape')
    assert len(state(ui, by_diff)['songs']) == 1


def test_find_songs(ui):
    more_diffs(ui)
    lid = P(ui).create('曲だけ')
    P(ui).add(lid, [('bl', 'LB020')])
    open_practice(ui)
    ui.click_sel('.prAll .prFind')
    ui.until("!!document.querySelector('.prQuery')")
    ui.js("document.querySelector('.prQuery').value='song lb02'; true")
    ui.click_sel('.prGo')
    ui.until("document.querySelectorAll('.prPickSong').length===10", what='探した結果')
    no_diff_words(ui, '.prFindDlg')
    r = ui.js(ROWS)
    assert r['Song LB020'] == [None, '✓ ★2.80〜5.00'] and r['Song LB024'] == [False, '★3.20〜5.40'] and r['Song LB021'] == [False, '★5.10']
    star(ui, 'starMax', 4)
    ui.until("document.querySelectorAll('.prPickSong').length===2", what='範囲に入る難易度のある曲')
    assert '★の範囲の外の曲が 8曲あります。' in ui.js("document.querySelector('.prFound').innerText")
    ui.click_sel('.prPickSong', text='Song LB024')
    ui.click_sel('.prPut', text='1曲を入れる')
    toast_has(ui, '1曲を集めた曲に入れました。')
    ui.until(f"{ALL}.length===2")
    assert [s['name'] for s in state(ui, lid)['songs']] == ['Song LB020', 'Song LB024']


def test_add_one_song_and_send(ui, monkeypatch):
    fake_replays(ui.serve, monkeypatch)
    a = P(ui).create('曲だけ')
    ui.open('recommend')
    ui.click_sel('.recList .recRow:not(.head) .songName', index=0)
    ui.click_sel('.prAdd')
    ui.until("!!document.querySelector('.prDest .prDests li')")
    no_diff_words(ui, '.prDest')                                                   # 曲だけのリストしか無ければ、難易度は出さない
    ui.click_sel('.prDests button', text='入れる')
    toast_has(ui, 'を課題曲リスト「曲だけ」に入れました。')
    assert [s['whole'] for s in state(ui, a)['songs']] == [True]
    c = simple(ui, 0, '難易度あり')
    ui.click_sel('.prAdd')                                                         # 難易度を決めるリストもある時は、難易度と、曲だけのリストの印を出す
    ui.until("document.querySelectorAll('.prDest .prDests li').length===2")
    assert 'Expert+' in ui.js("document.querySelector('.prDestSong').innerText")
    rows = ui.js("[...document.querySelectorAll('.prDests li')].map(e=>e.innerText.split('\\n').join(' '))")
    assert '曲だけ 1曲・曲だけ' in rows[0] and 'もう入っています' in rows[0] and '曲だけ' not in rows[1]
    ui.key('Escape')
    open_practice(ui)
    ui.click_sel('.prAll .prSend')
    ui.until("!!document.querySelector('.prDest .prDests li')")
    ui.click_sel('.prDests button', text='写す')
    toast_has(ui, 'にも入れました。')
    assert [(s['whole'], s['difficulty']) for s in state(ui, c)['songs']] == [(True, '')]


def test_switch_the_difficulty_setting(ui):
    """難易度ありで集めた曲のあるリストを「決めない」にして戻す"""
    more_diffs(ui)
    lid = P(ui).create('x')
    P(ui).save(lid, {'diffs': 'all'})
    P(ui).add(lid, [('bl', x) for x in ('LB008', 'XD0LB008', 'LB012')])
    open_practice(ui)
    assert ui.js(CHECKED) == 'all' and len(until_now(ui, lid)) == 3
    ui.click_sel('.prCond input[name=prDiffs][value=song]')
    ui.until(f"{NOW}.length===2 && {CHECKED}==='song'", what='1曲が1行')
    ui.click_sel('.prAll .acts button', index=0)                                   # 必ず入れる
    ui.until("document.querySelectorAll('.prNow .recRow.pinned').length===1")
    P(ui).add(lid, [('bl', 'LB020')])
    ui.click_sel('.prCond input[name=prDiffs][value=one]')
    ui.until(f"{CHECKED}==='one' && {ALL}.length===4", what='難易度つきの行に戻る')
    names = ui.js("[...document.querySelectorAll('.prAll .recRow:not(.head) .line1')].map(e=>e.innerText)")
    assert names == ['Song LB008 Expert+', 'Song LB008 Expert', 'Song LB012 Expert+', 'Song LB020 難易度なし']
    assert 'もう一度集めてください' in ui.js("document.querySelector('.prNoDiffNote').innerText")
    assert ui.js(CELLS)['Song LB020'][0] == '2.80〜 5.00'                           # 難易度なしの行は、★の幅など曲全体の値


def test_replay_opens_the_shown_difficulty(ui, monkeypatch):
    fbl, _ = fake_replays(ui.serve, monkeypatch)
    opened = []
    monkeypatch.setattr(ui.serve, 'open_browser', opened.append)
    song_list(ui)
    open_practice(ui)
    ui.click_sel('.prAll .recRow:not(.head) .songName', text='Song LB008')
    ui.until("document.querySelector('.prAll .rpTo[data-to=bl] button')?.innerText==='BeatLeader で見る'")
    assert 'Hard · 97.12%' in ui.js("document.querySelector('.prAll .reasons').innerText")
    ui.click_sel('.prAll .rpTo button')
    toast_has(ui, 'リプレイを開きました')
    assert opened == ['https://replay.beatleader.com/?scoreId=4321'] and fbl.calls == []   # Expert+ ではなく、出している自己ベスト（Hard）の物
