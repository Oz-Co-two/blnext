# 画面の操作: 課題曲リスト（v2.1.0。web/js/screens/practice.js・practicelists.js・serve.py の practice/*）。作る → 集める → 作り直す → 書き出す・
# 4か所からの「課題曲に入れる」・タブ・並べ替え・アーカイブ・全部いっぺんの操作・使わない人の画面は変わらない・ゲームのプレイリストからの取り込み・
# 探す・外した曲を元に戻す・ランク外の曲・プレイリストの画像
import json
import os
import threading
import time
from pathlib import Path

import pytest

from conftest import fake_replays
from core import playlist_files
from fakebeatsaver import fake_beatsaver
from fakebs import fake_installs
from practicedata import practice_files, practice_saver, unranked_list
from test_cover_ui import DLG, ICONS, ON, TILES, data_url, enter, open_dialog, png
from test_preset_order_ui import alt_key
from test_rebuild_all_ui import Gate
from test_screens import open_import, open_practice, open_songs, practice_list
from test_stats_warn import nav, toast_has

TABS = "[...document.querySelectorAll('.practiceTabs .presetTab:not(.add)')].map(b=>b.innerText)"
NOW = "[...document.querySelectorAll('.prNow .recRow:not(.head)')].map(r=>+r.dataset.id)"
ALL = "[...document.querySelectorAll('.prAll .recRow:not(.head)')].map(r=>+r.dataset.id)"
TOOLS = "[...document.querySelectorAll('.presetExtra button')].map(b=>b.innerText)"
NAMES = "[...document.querySelectorAll('.prNow .recRow:not(.head) .songName')].map(e=>e.innerText)"


def P(ui):
    return ui.serve.PRACTICE


def state(ui, lid):
    return P(ui).state(lid)


def now(ui, lid):
    return [x['song'] for x in state(ui, lid)['items']]


def until_now(ui, lid, want=None):
    """画面の今回のプレイリストが、保存してある物（want があればそれ）と同じになるまで待つ"""
    end = time.time() + 10
    while time.time() < end:
        saved = now(ui, lid)
        if ui.js(NOW) == saved and (want is None or saved == want):
            return saved
        ui.wait(0.05)
    raise AssertionError((ui.js(NOW), now(ui, lid), want))


def simple(ui, n=12, name='練習したい曲', diffs='one', **changes):
    """作り物のデータの曲 LB000〜 を入れた課題曲リスト（LB000〜019 は自己ベストがあり、番号が小さいほど古い）。難易度は「1曲に1つ」
    （難易度を決めないリスト＝初めの値の画面のテストは test_practice_songs_ui.py）"""
    lid = P(ui).create(name)
    P(ui).save(lid, {'diffs': diffs, **changes})
    if n:
        P(ui).add(lid, [('bl', 'LB%03d' % i) for i in range(n)])
    return lid


# ---- 使わない人・作る ----

def test_unused_screen_is_unchanged(ui, monkeypatch):
    monkeypatch.setattr(ui.serve.oneclick, 'handler_app', lambda: 'BSManager')
    ui.open('recommend')
    assert ui.js("[...document.querySelectorAll('.presetTabs button')].map(b=>b.innerText)") == ['スタンダード', '＋ セットを足す', 'アーカイブ', '＋ 課題曲リスト'] + ui.js(TOOLS)
    assert ui.js(TOOLS) == ['難しさ違いのセットを作る']       # 全部の… は、セットが1つで課題曲リストも無ければ出さない
    ui.click_sel('.presetArc')
    ui.until("!!document.querySelector('.arDlg .arEmpty')")
    assert ui.js("document.querySelectorAll('.arDlg .prArchived').length") == 0
    ui.open('settings')                                      # 設定・似ている人の画面のタブには並べない
    P(ui).create('A')
    ui.open('settings')
    assert ui.js("document.querySelectorAll('.practiceTabs').length") == 0


def test_create_collect_rebuild_write(ui, monkeypatch):
    s = ui.serve
    monkeypatch.setattr(s.oneclick, 'handler_app', lambda: 'BSManager')
    links = []
    monkeypatch.setattr(s.oneclick, 'launch', links.append)
    ui.open('recommend')
    ui.click_sel('.presetTab.prNew')
    ui.until("!!document.querySelector('.prNewDlg input')")
    ui.click_sel('.prNewDlg button', text='作る')            # 名前が空
    ui.until("document.querySelector('.prNewDlg .err').innerText.includes('1〜30文字')")
    ui.js("document.querySelector('.prNewDlg input').value='練習したい曲'; true")
    ui.click_sel('.prNewDlg button', text='作る')
    ui.until("!!document.querySelector('.prGuide')", what='集め方の案内')
    assert ui.js(TABS) == ['課題練習したい曲'] and ui.js("document.querySelector('.practiceTabs .presetTab').classList.contains('on')")
    assert ui.js("document.querySelectorAll('.presetTab.on').length") == 1        # セットのタブは選んでいない見た目になる
    assert ui.js(TOOLS) == ['全部のセットを作り直す', '全部のセットを書き込む', '全部のセットを BSManager で入れる']
    assert ui.js("[...document.querySelectorAll('.outRow button:not(.linkBtn)')].every(b=>b.disabled)")   # 曲が無いので出せない
    lid = P(ui).lists()[0]['id']
    assert ui.js("document.querySelector('.prCond input[name=prDiffs]:checked').value") == 'song'   # 初めは難易度を決めない
    ui.click_sel('.prCond input[name=prDiffs][value=one]')
    ui.until("document.querySelector('.prCond input[name=prDiffs]:checked').value==='one' && !document.querySelector('.prGuide').innerText.includes('難易度はゲームの中で')", what='1曲に1つ')
    assert P(ui).get(lid)['diffs'] == 'one'
    # ほかのセットから入れる: 2曲に印 → 入れる
    ui.click_sel('.prFromSets')
    ui.until("document.querySelectorAll('.prPickSong').length===15")
    assert ui.js("[...document.querySelectorAll('.prSetsDlg button')].at(-1).disabled")
    for i in (0, 2):
        ui.click_sel('.prPickSong input', index=i)
    picked = ui.js("[...document.querySelectorAll('.prPickSong')].filter(e=>e.querySelector('input').checked).map(e=>e.dataset.id)")
    ui.click_sel('.prSetsDlg button', text='2曲を入れる')
    toast_has(ui, '2曲を集めた曲に入れました。')
    until_now(ui, lid)
    assert {x['id'] for x in state(ui, lid)['songs']} == set(picked) and len(ui.js(NOW)) == 2 and len(ui.js(ALL)) == 2
    # もう一度開くと、入っている曲は押せない。残り全部に印
    ui.click_sel('.prFromSets')
    ui.until("document.querySelectorAll('.prPickSong.has').length===2")
    assert ui.js("[...document.querySelectorAll('.prPickSong.has')].every(e=>e.querySelector('input').disabled && e.innerText.includes('もう入っています'))")
    ui.click_sel('.prSetsDlg button', text='全部に印を付ける')
    ui.click_sel('.prSetsDlg button', text='13曲を入れる')
    ui.until(f"{ALL}.length===15", what='15曲')
    assert len(ui.js(NOW)) == 10
    # 曲数・選び方を変えると作り直す
    ui.js("(()=>{const e=document.querySelector('#prSize'); e.value='4'; e.dispatchEvent(new Event('change',{bubbles:true}));})(); true")
    ui.until(f"{NOW}.length===4", what='4曲')
    ui.click_sel('.prPick input[value=gain]')
    ui.until("document.querySelectorAll('.prNow .tagLine').length===4", what='伸びそうの印')
    assert P(ui).get(lid)['pick'] == 'gain' and P(ui).get(lid)['size'] == 4
    until_now(ui, lid)
    ui.js("(()=>{const e=document.querySelector('#prSize'); e.value='99'; e.dispatchEvent(new Event('change',{bubbles:true}));})(); true")
    toast_has(ui, 'その値は使えません', 'err')
    ui.until("document.querySelector('#prSize').value==='4'", what='元の値に戻る')
    # 作り直す
    with s.STORE.tx():
        s.STORE.conn.execute('UPDATE practice_current SET made_at=1')
    ui.click_sel('.prRebuild')
    toast_has(ui, '今のデータで今回のプレイリストを作り直しました。')
    assert state(ui, lid)['list']['madeAt'] > 1
    # 書き込む・ワンクリック・ファイルに保存
    assert 'まだ出力していません' in ui.js("document.querySelector('.prSum').innerText")
    ui.click_sel('.prSum button', text='Beat Saber に書き込む')
    toast_has(ui, '4曲を書き込みました。')
    ui.until("document.querySelector('.prSum').innerText.includes('と同じ曲です')", what='前回の出力')
    path = os.path.join(s.SETTINGS.get('beat_saber_dir'), 'Playlists', 'blnext-my-%d.bplist' % lid)
    with open(path, encoding='utf-8') as f:
        pl = json.load(f)
    assert pl['playlistTitle'] == '[MY] 練習したい曲' and [x['songName'] for x in pl['songs']] == ui.js(NAMES)
    ui.click_sel('.prSum button', text='BSManager で入れる')
    toast_has(ui, 'BSManager を起動しました（4曲）。')
    assert len(links) == 1 and links[0].endswith('/blnext-my-%d.bplist' % lid)
    ui.js("window.__saved=[]; window.pywebview={api:{save_playlist:p=>{window.__saved.push(p); return Promise.resolve({ok:true, path:'C:\\\\x\\\\a.bplist'});}}}; true")
    ui.click_sel('.prSum button', text='ファイルに保存…')
    toast_has(ui, 'a.bplist に保存しました')
    assert ui.js('window.__saved') == [lid]                  # exe 版の「名前を付けて保存」には番号を渡す
    assert s.STORE.q1('SELECT COUNT(*) AS n FROM practice_exports')['n'] == 2
    # ホームへ行って戻っても、同じ課題曲リストを開いている
    nav(ui, 'home')
    nav(ui, 'recommend')
    assert ui.js(NOW) == now(ui, lid) and ui.js("!!document.querySelector('.prCond')")


# ---- 今回のプレイリストと集めた曲の操作 ----

def test_current_playlist_actions(ui):
    lid = simple(ui, size=5)
    open_practice(ui)
    a = until_now(ui, lid)
    assert len(a) == 5
    ui.click_sel('.prNow .acts button', index=3)             # 2曲目の「今回は外す」（1行に 📌・✕）
    ui.until(f"!{NOW}.includes({a[1]}) && {NOW}.length===5", what='外れて、次の曲が入る')
    b = until_now(ui, lid)
    assert b[:4] == [a[0], *a[2:]] and b[4] not in a
    assert '外した 1 曲を戻す' in ui.js("document.querySelector('.prCond').innerText")
    ui.click_sel('.prUnskip')
    assert until_now(ui, lid, a) == a and ui.js("document.querySelectorAll('.prUnskip').length") == 0
    last = next(x['song'] for x in state(ui, lid)['songs'][::-1] if x['song'] not in a)
    ui.click_sel('.prAll .recRow[data-id="%d"] .acts button' % last)   # 集めた曲の表で「毎回必ず入れる」
    c = until_now(ui, lid, [last, *a[:4]])
    assert ui.js("document.querySelectorAll('.prNow .recRow.pinned').length") == 1
    # 見出し・Alt+↓・ドラッグ（listparts.js）で並べ替え、基本の並びに戻す
    ui.click_sel('.prNow .recRow.head .th', text='推定精度')
    by = {s['song']: s for s in state(ui, lid)['songs']}
    d = until_now(ui, lid, sorted(c, key=lambda i: -by[i]['est']))
    assert ui.js("document.querySelector('.prNow .th.on').innerText").startswith('推定精度')
    ui.click_sel('.prNow .recRow:not(.head) .songName', index=0)   # 選ぶ（開く）
    ui.until("!!document.querySelector('.prNow .reasons .replayLine')")
    alt_key(ui, 'ArrowDown')
    until_now(ui, lid, [d[1], d[0], *d[2:]])
    ui.js("(()=>{const dt=new DataTransfer(), it=document.querySelectorAll('.prNow .recItem'), ev=(e,t,o={})=>e.dispatchEvent(new DragEvent(t,{bubbles:true,cancelable:true,dataTransfer:dt,...o}));"
          "ev(it[4].querySelector('.grip'),'dragstart'); const r=it[0].getBoundingClientRect(), p={clientX:r.left+50,clientY:r.top+3};"
          "ev(it[0],'dragover',p); ev(it[0],'drop',p); return true;})()")
    until_now(ui, lid, [d[4], d[1], d[0], d[2], d[3]])
    ui.click_sel('.prNow .orderReset')
    until_now(ui, lid, c)
    # キー: Delete で外す・スペースで毎回入れる（押した行を選んだまま、続けてキーで動かせる）
    ui.click_sel('.prNow .recRow:not(.head) .songName', index=1)
    ui.key('Delete')
    e = until_now(ui, lid, [c[0], *c[2:], a[4]])
    assert ui.js("+document.querySelector('.prNow .recRow.sel').dataset.id") == e[1]   # 抜けた所の曲が選ばれる
    ui.key(' ')
    ui.until("document.querySelectorAll('.prNow .recRow.pinned').length===2", what='スペースで毎回必ず入れる')
    assert next(x for x in state(ui, lid)['songs'] if x['song'] == e[1])['always']


def test_collection_actions(ui):
    lid = simple(ui, 6, size=2)
    to = simple(ui, 0, '二軍')
    open_practice(ui)
    a = ui.js(ALL)
    assert a == [s['song'] for s in state(ui, lid)['songs']] and ui.js("document.querySelectorAll('.prAll .prevTag').length") == 2   # 今回に入っている曲の印
    ui.click_sel('.prSort[data-sort=stars]')                 # 並べ替え: ★の高い順 → もう一度で低い順（表示だけ）
    by = {s['song']: s for s in state(ui, lid)['songs']}
    assert ui.js(ALL) == sorted(a, key=lambda i: -by[i]['stars'])
    ui.click_sel('.prSort[data-sort=stars]')
    assert ui.js(ALL) == sorted(a, key=lambda i: by[i]['stars'])
    ui.click_sel('.prSort[data-sort=last]')
    assert ui.js(ALL) == sorted(a, key=lambda i: by[i]['last'])
    ui.click_sel('.prSort[data-sort=added]')
    ui.click_sel('.prAll .prSend', index=5)                  # 写す・移す
    ui.until("!!document.querySelector('.prDest .prDests li')")
    ui.click_sel('.prDests button', text='写す')
    toast_has(ui, 'にも入れました。')
    assert len(ui.js(ALL)) == 6 and len(state(ui, to)['songs']) == 1
    ui.click_sel('.prAll .prSend', index=5)
    ui.until("document.querySelector('.prDest .prDests li')?.innerText.includes('もう入っています')")
    assert ui.js("document.querySelectorAll('.prDests button').length") == 0
    ui.js("document.querySelector('.prDestNew input').value='三軍'; true")
    ui.click_sel('.prDestNew button', text='作って移す')
    toast_has(ui, 'を「三軍」へ移しました。')
    ui.until(f"{ALL}.length===5 && {TABS}.length===3", what='移した・タブが増えた')
    assert ui.js(TABS) == ['課題練習したい曲', '課題二軍', '課題三軍']
    ui.click_sel('.prAll .prDrop', index=0)
    toast_has(ui, 'を集めた曲から外しました。')
    ui.until(f"{ALL}.length===4")
    until_now(ui, lid)


def test_marks_after_playing(ui):
    """作った後に伸ばした・初めてクリアした曲の印と、作り直すと入れ替わる数"""
    lid = practice_list(ui)
    P(ui).save(lid, {'title': ''})
    open_practice(ui)
    tags = ui.js("[...document.querySelectorAll('.prNow .revTag')].map(e=>e.innerText)")
    assert tags == ['伸びた +1.23%', '初クリア']
    assert '[MY] 練習したい曲' in ui.js("document.querySelector('.prGameTitle').innerText")
    ui.click_sel('.prRename')
    ui.until("!!document.querySelector('.prRenameDlg input')")
    ui.js("(()=>{const x=document.querySelectorAll('.prRenameDlg input'); x[0].value='苦手'; x[1].value='苦手つぶし';})(); true")
    ui.click_sel('.prRenameDlg button', text='変える')
    ui.until("document.querySelector('.prSum .plTitle').innerText==='苦手'")
    assert '[MY] 苦手つぶし' in ui.js("document.querySelector('.prGameTitle').innerText") and ui.js(TABS)[0] == '課題苦手'


# ---- 4か所からの「課題曲に入れる」 ----

def add_here(ui, index=0):
    """見えている「課題曲に入れる」を押して、小さな画面が出るまで待つ"""
    ui.click_sel('.prAdd', index=index)
    ui.until("!!document.querySelector('.prDest')", what='送り先を選ぶ小さな画面')


def test_add_from_playlist_screen(ui, monkeypatch):
    fake_replays(ui.serve, monkeypatch)
    ui.open('recommend')
    ui.click_sel('.recList .recRow:not(.head) .songName', index=0)
    song = ui.js("document.querySelector('.recList .recRow.sel').dataset.id")
    add_here(ui)                                             # 課題曲リストがまだ無い人: 名前を付けて作ると入る
    assert ui.js("document.querySelectorAll('.prDests').length") == 0 and 'まだありません' in ui.js("document.querySelector('.prDest').innerText")
    ui.js("document.querySelector('.prDestNew input').value='練習したい曲'; true")
    ui.click_sel('.prDestNew button', text='作って入れる')
    toast_has(ui, 'を課題曲リスト「練習したい曲」に入れました。')
    lid = P(ui).lists()[0]['id']
    h = ui.serve.STORE.q1('SELECT hash FROM leaderboards WHERE leaderboard_id=?', (song,))['hash']
    assert [(x['hash'], x['whole']) for x in state(ui, lid)['songs']] == [(h, True)]   # 新しく作ったリストは、難易度を決めない（曲だけ）
    ui.until(f"{TABS}.length===1 && {TOOLS}.includes('全部のセットを書き込む')", what='タブと右のボタン')
    assert ui.js("!!document.querySelector('.recRow.sel')") and ui.js("!!document.querySelector('.reasons .replayLine')")   # 開いた欄はそのまま
    add_here(ui)                                             # もう入っているリストは押せない
    assert 'もう入っています' in ui.js("document.querySelector('.prDests li').innerText") and ui.js("document.querySelectorAll('.prDests button').length") == 0
    ui.click_sel('.prDest button', text='やめる')
    ui.click_sel('.recList .recRow:not(.head) .songName', index=1)
    add_here(ui, 1)
    ui.click_sel('.prDests button', text='入れる')
    toast_has(ui, 'を課題曲リスト「練習したい曲」に入れました。')
    assert len(state(ui, lid)['songs']) == 2


def test_add_from_home_and_similar(ui, monkeypatch):
    fake_replays(ui.serve, monkeypatch)
    lid = simple(ui, 0)
    ui.open('home')
    open_songs(ui, 'ul.chg li.chgImp', [0])
    imp = ui.js("document.querySelector('ul.chg li.chgImp').dataset.id")
    add_here(ui)
    ui.click_sel('.prDests button', text='入れる')
    toast_has(ui, 'に入れました。')
    assert ui.js("document.querySelectorAll('ul.chg li.chgImp .replayLine').length") == 1   # ボタンを押しても行は閉じない
    open_songs(ui, 'ul.chg li.chgImp', [0])
    i = next(i for i, x in enumerate(ui.js("[...document.querySelectorAll('.revTable tbody tr.rpRow')].map(e=>e.dataset.id)")) if x != imp)
    open_songs(ui, '.revTable tbody tr.rpRow', [i])
    rev = ui.js("document.querySelectorAll('.revTable tbody tr.rpRow')[%d].dataset.id" % i)
    add_here(ui)
    ui.click_sel('.prDests button', text='入れる')
    toast_has(ui, 'に入れました。')
    ui.open('similar')
    ui.click_sel('table.list tbody tr', index=0)
    ui.until("document.querySelectorAll('.simCmp tr.rpRow').length>2")
    sims = ui.js("[...document.querySelectorAll('.simCmp tr.rpRow')].map(e=>e.dataset.id)")
    j = next(j for j, x in enumerate(sims) if x not in (imp, rev))
    open_songs(ui, '.simCmp tr.rpRow', [j])
    add_here(ui)
    ui.click_sel('.prDests button', text='入れる')
    toast_has(ui, 'に入れました。')
    assert [x['id'] for x in state(ui, lid)['songs']] == [imp, rev, sims[j]]
    # 課題曲リストの画面の行には「課題曲に入れる」を出さない（移す・写すがある）
    open_practice(ui)
    ui.click_sel('.prNow .recRow:not(.head) .songName', index=0)
    ui.until("!!document.querySelector('.prNow .replayLine')")
    assert ui.js("document.querySelectorAll('#main .prAdd').length") == 0


# ---- タブ・アーカイブ ----

def test_tabs_switch_and_reorder(ui):
    a, b = simple(ui, 3, 'A'), simple(ui, 4, 'B')
    ui.open('recommend')
    ui.click_sel('.practiceTabs .presetTab', text='B')
    ui.until(f"{ALL}.length===4")
    ui.click_sel('.practiceTabs .presetTab', text='A')
    ui.until(f"{ALL}.length===3")
    alt_key(ui, 'ArrowRight')                                # 押したタブ（描き直した後はフォーカスが無いので、置いてから）
    ui.js("document.querySelector('.practiceTabs .presetTab.on').focus(); true")
    alt_key(ui, 'ArrowRight')
    ui.until(f"JSON.stringify({TABS})===JSON.stringify(['課題B','課題A'])", what='並べ替え')
    end = time.time() + 5
    while time.time() < end and [x['id'] for x in P(ui).lists()] != [b, a]:
        ui.wait(0.05)
    assert [x['id'] for x in P(ui).lists()] == [b, a]
    ui.click_sel('.presetTab', text='スタンダード')          # セットのタブに戻る（開いているセットは同じ）
    ui.until("!!document.querySelector('.recList:not(.prNow)') && !document.querySelector('.prCond')", what='セットの画面')
    assert ui.js("document.querySelector('.presetTab.on').innerText") == 'スタンダード'
    # セットを足した時・ほかの画面でセットを開いた時は、セットが開く
    ui.click_sel('.practiceTabs .presetTab', text='A')
    ui.until("!!document.querySelector('.prCond')")
    ui.click_sel('.presetTab.add', text='＋ セットを足す')
    ui.js("document.querySelector('.modal input[type=text]').value='C'; true")
    ui.click_sel('.modal button', text='作る')
    ui.until("document.querySelector('.presetTab.on')?.innerText==='C' && !document.querySelector('.prCond')", what='足したセット')


def test_archive_restore_delete(ui):
    a, b = simple(ui, 3, 'A'), simple(ui, 4, 'B')
    open_practice(ui)
    ui.click_sel('.prArchive')
    toast_has(ui, '「A」をアーカイブしました。')
    ui.until("!!document.querySelector('.recPage') && !document.querySelector('.prCond')", what='セットに戻る')
    assert ui.js(TABS) == ['課題B'] and ui.js("document.querySelector('.presetArc .archN').innerText") == '1'
    ui.click_sel('.presetArc')
    ui.until("document.querySelectorAll('.prArchived .arItem').length===1")
    ui.click_sel('.prArchived .arBack')                      # 戻すと開く
    toast_has(ui, '「A」を戻しました')
    ui.until(f"document.querySelector('.practiceTabs .presetTab.on')?.innerText.includes('A') && {ALL}.length===3", what='戻したリスト')
    ui.click_sel('.presetArc')                               # 課題曲リストを開いている時は、上のボタンでそのリストをしまえる
    ui.until("!!document.querySelector('.arDlg .arPut')")
    ui.click_sel('.arDlg button', text='「A」をアーカイブする')
    ui.until("!document.querySelector('.prCond') && !!document.querySelector('.recPage')")
    ui.click_sel('.presetArc')
    ui.until("document.querySelectorAll('.prArchived .arItem').length===1")
    ui.click_sel('.prArchived .arDel')                       # 2回押して消す
    ui.click_sel('.prArchived .arDel')
    ui.until("document.querySelectorAll('.prArchived .arItem').length===0")
    assert P(ui).lists(True) == [] and ui.js("document.querySelectorAll('.presetArc .archN').length") == 0
    ui.click_sel('.arClose')
    ui.click_sel('.practiceTabs .presetTab', text='B')
    ui.until("!!document.querySelector('.prDelete')")
    ui.click_sel('.prDelete')
    assert P(ui).lists()
    ui.click_sel('.prDelete')
    toast_has(ui, '課題曲リスト「B」を消しました。')
    ui.until(f"{TABS}.length===0 && !!document.querySelector('.recPage') && !document.querySelector('.prCond')", what='セットの画面')
    assert P(ui).lists() == [] and ui.js(TOOLS) == ['難しさ違いのセットを作る']


# ---- 全部いっぺんの操作 ----

def test_all_at_once(ui, monkeypatch):
    s = ui.serve
    monkeypatch.setattr(s.oneclick, 'handler_app', lambda: 'BSManager')
    monkeypatch.setattr(s.SHELF, 'wait_fetched', lambda token, timeout: True)
    links = []
    monkeypatch.setattr(s.oneclick, 'launch', links.append)
    a = simple(ui, 4, 'A')
    simple(ui, 0, '空')
    with s.STORE.tx():
        s.STORE.conn.execute('UPDATE practice_current SET made_at=1')
    ui.open('recommend')
    assert '課題曲リスト' in ui.js("document.querySelector('.rebuildAll').title")
    ui.click_sel('.rebuildAll')
    toast_has(ui, '1個のセットを作り直しました（個別: スタンダード）。 課題曲リスト 1個も作り直しました。')
    assert state(ui, a)['list']['madeAt'] > 1
    ui.click_sel('.presetExtra button', text='全部のセットを書き込む')
    toast_has(ui, '1個のセットと課題曲リスト 1個のプレイリストを書き込みました。')
    ui.click_sel('.presetExtra button', text='全部のセットを BSManager で入れる')
    toast_has(ui, '1個のセットと課題曲リスト 1個のプレイリストを BSManager に渡しました。')
    assert len(links) == 2
    # 課題曲リストを開いている時も同じ。作れなかったリストは名前を出す
    open_practice(ui)
    monkeypatch.setattr(s.PRACTICE, 'rebuild', lambda x: (_ for _ in ()).throw(s.practice.PracticeError('no-list')))
    ui.click_sel('.rebuildAll')
    toast_has(ui, '1個のセットを作り直しました（個別: スタンダード）。 作れなかった課題曲リスト: A。', 'err')
    assert ui.js("!!document.querySelector('.prCond')") and ui.js(NOW) == now(ui, a)


def test_rebuild_blocks_other_operations(ui, monkeypatch):
    lid = simple(ui, 4, 'A')
    g = Gate(ui, monkeypatch, 'practice/rebuild')
    try:
        open_practice(ui)
        ui.click_sel('.prRebuild')
        ui.until("document.querySelector('.recLayout').inert && [...document.querySelectorAll('.presetExtra button')].every(b=>b.disabled)", what='ほかは押せない')
        ui.click_sel('.presetTab', text='スタンダード')      # 待つ間にセットへ移る
        ui.until("!!document.querySelector('.recPage') && !document.querySelector('.prCond')")
    finally:
        g.go()
    toast_has(ui, '今のデータで今回のプレイリストを作り直しました。')
    ui.until("!document.querySelector('.recLayout').inert && !document.querySelector('.prCond')", what='セットの画面のまま')
    assert g.calls == 1 and len(now(ui, lid)) == 4


@pytest.mark.parametrize('lang', ('ja', 'en'))
def test_names_are_text(ui, lang):
    """曲名・リストの名前の HTML のタグは文字のまま"""
    ui.serve.SETTINGS.update({'lang': lang})
    lid = simple(ui, 8, '<img src=x onerror=1>')
    P(ui).save(lid, {'title': '<b>x</b>'})
    open_practice(ui)
    ui.click_sel('.prAll .prSend', index=0)
    ui.until("!!document.querySelector('.prDest')")
    assert ui.js("document.querySelectorAll('#main img:not(.songCover):not(.coverThumb), .modal img, #main .plTitle *').length") == 0
    assert ui.js('window.__xss') is None and ui.js("document.querySelector('.prSum .plTitle').textContent") == '<img src=x onerror=1>'


# ---- 曲を集める（practicecollect.js。第2段階） ----

ROWS = ("Object.fromEntries([...document.querySelectorAll('.prImpDlg .prPickSong')].map(e=>[e.querySelector('.line1').innerText,"
        " [e.querySelector('input').disabled ? null : e.querySelector('input').checked, [...e.querySelectorAll('.prChip')].map(c=>c.innerText.trim()).join('/') || e.querySelector('.prChips').innerText]]))")
COUNT = "document.querySelector('.prCount').innerText"


def files(ui, monkeypatch):
    """作り物のゲームのプレイリストと BeatSaver（_lib/practicedata.py の物）"""
    practice_files(ui)
    return fake_beatsaver(ui.serve, monkeypatch, practice_saver())


def test_import_flow(ui, monkeypatch):
    fake = files(ui, monkeypatch)
    lid = simple(ui, 0)
    open_practice(ui)
    ui.click_sel('.prGuide .prFromFile')                     # 曲が無い時の案内のボタンから
    ui.until("document.querySelectorAll('.prFile').length===5")
    assert ui.js("[...document.querySelectorAll('.prFileName')].map(e=>e.innerText)")[2:] == ['あるマッパーの曲', 'ランク外の曲が多い', '[BL] blnext 次回おすすめ']
    assert 'blnext が書いた物' in ui.js("[...document.querySelectorAll('.prFile')].at(-1).innerText") and '読めなかったファイルが 1個' in ui.js("document.querySelector('.prImpDlg').innerText")
    assert ui.js("document.querySelector('.prFileDir').innerText") == 'フォルダの名前' and fake.calls == []
    # 指定の無い曲・ランク外の曲も、初めの値のまま入れられる
    ui.click_sel('.prFile', text='ランク外の曲が多い')
    ui.until("!!document.querySelector('.prPut')", what='絞った結果')
    assert len(fake.calls) == 1 and len(fake.calls[0]) == 5
    r = ui.js(ROWS)
    assert r['指定の無いランク外の曲'] == [True, 'Expert+ ランク外'] and r['1つだけ指定したランク外の曲'] == [True, 'Expert ランク外']
    assert r['Song LB020'] == [True, 'Expert+ ★5.00'] and r['Song LB110'] == [None, '★の範囲の外'] and r['ワンセイバーだけの曲'] == [None, 'モードが違う']
    assert r['<img src=x onerror="window.__xss=1">'] == [None, 'BeatSaver に無い']
    assert ui.js(COUNT).startswith('5曲（5譜面）が入ります') and '入らない 3曲（★の範囲の外 1・モードが違う 1・BeatSaver に無い 1）' in ui.js(COUNT)
    assert ui.js("document.querySelector('.prStar[data-key=starMax]').value") == '5'   # 自分がクリアしてきた★の一番上
    # 条件を変える
    ui.js("(()=>{const e=document.querySelector('.prStar[data-key=starMax]'); e.focus(); e.value=''; e.dispatchEvent(new Event('change',{bubbles:true}));})(); true")
    ui.until(f"{COUNT}.startsWith('6曲')", what='★の上限なし')
    assert ui.js("document.activeElement.dataset.key") == 'starMax'                     # 続けて次の欄に入れられる（欄を作り直さない）
    ui.click_sel('.prCond1 input[data-mode=OneSaber]')
    ui.until(f"{COUNT}.startsWith('7曲')", what='ワンセイバーも')
    ui.js("(()=>{const e=document.querySelector('.prUnranked'); e.value='Hard'; e.dispatchEvent(new Event('change',{bubbles:true}));})(); true")
    ui.until("[...document.querySelectorAll('.prChip')].some(e=>e.innerText.includes('ワンセイバー Hard'))", what='Hard')
    assert ui.js(ROWS)['指定の無いランク外の曲'][1] == 'Hard ランク外' and ui.js(ROWS)['1つだけ指定したランク外の曲'] == [None, 'その難易度が無い']
    ui.click_sel('.prSpecOnly')
    ui.until(f"{COUNT}.startsWith('7曲（7譜面）')", what='指定された難易度だけ、を外す')
    # 曲ごとに外して入れる
    ui.click_sel('.prImpDlg .prAllOn', text='全部の印を外す')
    assert ui.js("document.querySelector('.prPut').disabled")
    ui.click_sel('.prImpDlg .prAllOn', text='全部に印を付ける')
    ui.click_sel('.prImpDlg .prPickSong', text='Song LB020')
    ui.click_sel('.prPut', text='6曲を入れる')
    toast_has(ui, '「ランク外の曲が多い」から 6譜面を集めた曲に入れました。')
    ui.until(f"{ALL}.length===6 && !document.querySelector('.modal')", what='入った')
    names = {s['name'] for s in state(ui, lid)['songs']}
    assert 'Song LB020' not in names and 'ワンセイバーだけの曲' in names and 'Song LB110' in names
    until_now(ui, lid)
    assert ui.js("document.querySelectorAll('.prNow .prevTag.unranked').length") == 4
    # もう一度開くと、入っている分が分かる。調べた曲は BeatSaver に聞き直さない。前に入れた条件が初めの値になる
    ui.click_sel('.prAll .prFromFile')
    ui.until("!!document.querySelector('.prFile')")
    ui.click_sel('.prFile', text='ランク外の曲が多い')
    ui.until("!!document.querySelector('.prPut')")
    assert len(fake.calls) == 1 and ui.js("[document.querySelector('.prStar[data-key=starMax]').value, document.querySelector('.prUnranked').value]") == ['', 'Hard']
    assert ui.js(ROWS)['指定の無いランク外の曲'] == [None, '✓ Hard ランク外'] and 'もう入っている' in ui.js(COUNT)
    ui.click_sel('.prImpDlg .prBack')                        # 一覧に戻る・閉じる
    ui.until("document.querySelectorAll('.prFile').length===5")
    ui.key('Escape')
    ui.until("!document.querySelector('.modal')")


def test_import_lookup_stop_and_retry(ui, monkeypatch):
    fake = files(ui, monkeypatch)
    import threading
    gate = threading.Event()
    fake.hook = lambda: gate.wait(10)
    simple(ui, 1)
    open_import(ui, 'ランク外の曲が多い')
    ui.until("document.querySelector('.prLook')?.innerText.includes('BeatSaver で調べています… 0 / 5曲')", what='進み具合')
    ui.click_sel('.prStop')
    fake.fails = [404]                                       # 途中の要求は失敗して終わる
    gate.set()
    ui.until("!!document.querySelector('.prLeft')", what='途中でやめた')
    r = ui.js(ROWS)                                          # 難易度の指定がある曲は、プレイリストの情報だけで入る
    assert r['1つだけ指定したランク外の曲'] == [True, 'Expert ランク外'] and r['指定の無いランク外の曲'] == [None, '調べられなかった']
    ui.click_sel('.prRetry')
    ui.until("!document.querySelector('.prLeft') && !!document.querySelector('.prPut')", what='調べ直した')
    assert ui.js(ROWS)['指定の無いランク外の曲'][0] is True
    # 調べている途中で閉じたら、調べるのもやめる
    with ui.serve.STORE.tx() as t:
        t.conn.execute('DELETE FROM beatsaver_maps')
    gate.clear()
    ui.key('Escape')
    open_import(ui, 'ランク外の曲が多い')
    ui.until("!!document.querySelector('.prLook')")
    ui.key('Escape')
    ui.until("!document.querySelector('.modal')")
    end = time.time() + 5
    while time.time() < end and not ui.serve.COLLECT._job['cancel'].is_set():
        ui.wait(0.05)
    assert ui.serve.COLLECT._job['cancel'].is_set()
    fake.fails = [404]
    gate.set()


def test_import_picks_from_favorites(ui, monkeypatch):
    """ゲームの中でお気に入りにした曲は、中から選ぶ候補: 一覧の一番上に出て、印の無い状態から始まり、印を付けた曲だけが入る"""
    fake = files(ui, monkeypatch)
    before = Path(os.environ['BLN_PLAYER_DATA']).read_bytes()
    lid = simple(ui, 0)
    open_practice(ui)
    ui.click_sel('.prFromFile')
    ui.until("document.querySelectorAll('.prFile').length===5")
    assert ui.js("document.querySelector('.prFile').innerText").split('\n')[0].startswith('お気に入り') and ui.js("document.querySelectorAll('.prFile.fav').length") == 1
    assert ui.js("document.querySelector('.prFile.fav').innerText").endswith('5曲') and 'PlayerData' not in ui.js("document.querySelector('.modal').innerText")
    ui.click_sel('.prFile.fav')
    ui.until("!!document.querySelector('.prPut')", what='絞った結果')
    assert ui.js("document.querySelector('.prImpHead h2').innerText") == '「お気に入り」から取り込む' and fake.calls == [['%040x' % 1, '%040x' % 4]]
    assert ui.js("document.querySelector('.prSkipped').innerText") == 'ゲームに初めから入っている曲など 2曲は入れられません。'
    star = lambda key, v: ui.js("(()=>{const e=document.querySelector('.prStar[data-key=%s]'); e.value='%s'; e.dispatchEvent(new Event('change',{bubbles:true}));})(); true" % (key, v))
    r = ui.js(ROWS)
    assert [v[0] for v in r.values()].count(False) == 3 and True not in [v[0] for v in r.values()]   # 入れられる3曲は、どれも印なし
    assert r['Song LB020'] == [False, 'Expert+ ★5.00'] and r['指定の無いランク外の曲'] == [False, 'Expert+ ランク外'] and r['Song LB110'] == [None, '★の範囲の外']
    assert ui.js(COUNT).startswith('0曲（0譜面）が入ります') and ui.js("document.querySelector('.prPut').disabled")
    # 2曲に印 → 条件を変えて範囲の外へ出しても、戻せば印は残る。条件を変えて入ってきた曲は印なし
    ui.click_sel('.prImpDlg .prPickSong', text='Song LB020')
    ui.click_sel('.prImpDlg .prPickSong', text='指定の無いランク外の曲')
    ui.until(f"{COUNT}.startsWith('2曲（2譜面）')", what='2曲に印')
    star('starMax', 4)
    ui.until(f"{COUNT}.startsWith('1曲（1譜面）')", what='Song LB020 が範囲の外へ')
    star('starMax', '')
    ui.until(f"{ROWS}['Song LB110'][0]===false", what='Song LB110 が入ってきた')
    r = ui.js(ROWS)
    assert r['Song LB020'][0] is True and r['指定の無いランク外の曲'][0] is True and [v[0] for v in r.values()].count(False) == 2
    ui.click_sel('.prPut', text='2曲を入れる')
    toast_has(ui, '「お気に入り」から 2譜面を集めた曲に入れました。')
    ui.until(f"{ALL}.length===2 && !document.querySelector('.modal')", what='入った')
    assert {s['name'] for s in state(ui, lid)['songs']} == {'Song LB020', '指定の無いランク外の曲'}     # 印の無い曲は入らない
    assert Path(os.environ['BLN_PLAYER_DATA']).read_bytes() == before
    # 「全部に印を付ける」なら全部入る（もう入っている曲は押せない）
    ui.click_sel('.prAll .prFromFile')
    ui.until("!!document.querySelector('.prFile.fav')")
    ui.click_sel('.prFile.fav')
    ui.until("!!document.querySelector('.prPut')")
    assert ui.js(ROWS)['Song LB020'] == [None, '✓ Expert+ ★5.00'] and ui.js(COUNT).startswith('0曲')
    ui.click_sel('.prImpDlg .prAllOn', text='全部に印を付ける')
    ui.click_sel('.prPut', text='2曲を入れる')
    ui.until(f"{ALL}.length===4 && !document.querySelector('.modal')", what='残りも入った')
    # お気に入りを開いた後でも、ほかのプレイリストは全部に印が付いた状態から
    ui.click_sel('.prAll .prFromFile')
    ui.until("!!document.querySelector('.prFile.fav')")
    ui.click_sel('.prFile.fav')
    ui.until("!!document.querySelector('.prPut')")
    ui.click_sel('.prImpDlg .prBack')
    ui.until("!!document.querySelector('.prFile')")
    ui.click_sel('.prFile', text='あるマッパーの曲')
    ui.until("document.querySelector('.prImpHead h2')?.innerText.includes('あるマッパーの曲') && !!document.querySelector('.prPut')")
    assert False not in [v[0] for v in ui.js(ROWS).values()] and not ui.js(COUNT).startswith('0曲') and not ui.js("!!document.querySelector('.prSkipped')")


def test_import_without_favorites(ui, monkeypatch):
    """お気に入りに入れられる曲が無ければ、一覧に出さない。お気に入りだけの時（Playlists が空）は、それだけが出る"""
    files(ui, monkeypatch)
    fav = Path(os.environ['BLN_PLAYER_DATA'])
    data = fav.read_bytes()
    fav.write_text('{"localPlayers": [{"favoritesLevelIds": ["BeatSaber"]}]}', encoding='utf-8')
    simple(ui, 1)
    open_practice(ui)
    ui.click_sel('.prFromFile')
    ui.until("document.querySelectorAll('.prFile').length===4")
    assert not ui.js("!!document.querySelector('.prFile.fav')")
    ui.key('Escape')
    fav.write_bytes(data)
    monkeypatch.setattr(playlist_files, 'scan', lambda root: ([], 0, False))
    ui.click_sel('.prFromFile')
    ui.until("document.querySelectorAll('.prFile').length===1 && !!document.querySelector('.prFile.fav')")
    assert 'プレイリストがありません' not in ui.js("document.querySelector('.modal').innerText")
    ui.key('Escape')


def test_import_without_the_folder(ui, tmp_path, monkeypatch):
    """Beat Saber のフォルダが未設定なら、フォルダを選ぶ小さな画面を出し、選んだら一覧へ続ける"""
    inst, _, _ = fake_installs(ui.serve, tmp_path, monkeypatch)
    (tmp_path / 'BSManager' / 'SharedContent' / 'Playlists' / 'p.bplist').write_text('{"playlistTitle": "共通の中", "songs": [{"hash": "%s"}]}' % ('a' * 40), encoding='utf-8')
    ui.serve.SETTINGS.update({'beat_saber_dir': ''}, trusted=True)
    simple(ui, 1)
    open_practice(ui)
    ui.click_sel('.prFromFile')
    ui.until("document.querySelectorAll('.bsItem').length===2", what='フォルダを選ぶ小さな画面')
    ui.click_sel('.bsItem button', index=0)
    ui.until("document.querySelector('.prFileName')?.innerText==='共通の中'", what='プレイリストの一覧')
    assert ui.serve.SETTINGS.get('beat_saber_dir') == str(inst)


def test_find_flow(ui):
    lid = simple(ui, 2)
    open_practice(ui)
    ui.click_sel('.prAll .prFind')
    ui.until("!!document.querySelector('.prQuery')")
    put = lambda q: ui.js("(()=>{const e=document.querySelector('.prQuery'); e.value=%s; e.focus();})(); true" % json.dumps(q))
    put('song lb00')
    ui.key('Enter')
    ui.until("document.querySelectorAll('.prPickSong').length===8", what='探した結果')      # LB003・LB005 は別の名前
    r = ui.js(ROWS)
    assert r['Song LB000'] == [None, '✓ Expert+ ★3.00'] and r['Song LB002'] == [False, 'Expert+ ★3.20'] and ui.js("document.querySelector('.prPut').disabled")
    ui.click_sel('.prPickSong', text='Song LB002')
    ui.until("document.querySelector('.prPut').innerText==='1曲を入れる'")
    ui.js("(()=>{const e=document.querySelector('.prStar[data-key=starMax]'); e.value='3.45'; e.dispatchEvent(new Event('change',{bubbles:true}));})(); true")
    ui.until("document.querySelectorAll('.prPickSong').length===4", what='★の範囲')
    assert 'の外の曲が 4曲' in ui.js("document.querySelector('.prFound').innerText") and ui.js(ROWS)['Song LB002'][0] is True   # 付けた印は残る
    ui.click_sel('.prFindDlg .prAllOn')
    ui.click_sel('.prPut', text='2曲を入れる')
    toast_has(ui, '2譜面を集めた曲に入れました。')
    ui.until(f"{ALL}.length===4")
    assert [s['id'] for s in state(ui, lid)['songs']][2:] == ['LB002', 'LB004']
    ui.click_sel('.prAll .prFind')
    ui.until("!!document.querySelector('.prQuery')")
    put('<b>nothing</b>')
    ui.click_sel('.prGo')
    ui.until("document.querySelector('.prFound')?.innerText.includes('見つかりませんでした')")


def test_undo_removing(ui):
    lid = simple(ui, 6, size=3)
    open_practice(ui)
    before = state(ui, lid)
    ui.click_sel('.prAll .prDrop', index=0)
    toast_has(ui, 'を集めた曲から外しました。')
    ui.until(f"{ALL}.length===5")
    ui.click_sel('#toast button', text='元に戻す')
    toast_has(ui, 'を元に戻しました。')
    ui.until(f"{ALL}.length===6")
    until_now(ui, lid)
    assert state(ui, lid) == before and ui.js("document.querySelectorAll('#toast button').length") == 0
    # ほかの画面へ移ってから押しても戻る
    ui.click_sel('.prAll .prDrop', index=1)
    toast_has(ui, 'を集めた曲から外しました。')
    ui.click_sel('.presetTab', text='スタンダード')
    ui.until("!document.querySelector('.prCond')")
    ui.click_sel('#toast button', text='元に戻す')
    toast_has(ui, 'を元に戻しました。')
    assert state(ui, lid) == before and not ui.js("!!document.querySelector('.prCond')")


def test_one_difficulty_option(ui):
    lid = simple(ui, 2)
    P(ui).put(lid, {(state(ui, lid)['songs'][0]['hash'], 'Standard', 'Hard'): dict.fromkeys(('song_name', 'mapper', 'duration', 'notes', 'nps', 'njs', 'bpm'))}, 'x')
    P(ui).rebuild(lid)
    open_practice(ui)
    assert len(until_now(ui, lid)) == 2 and ui.js("document.querySelector('.prCond input[name=prDiffs]:checked').value") == 'one'
    ui.click_sel('.prCond input[name=prDiffs][value=all]')
    ui.until(f"{NOW}.length===3", what='同じ曲の違う難易度も')
    assert ui.js("document.querySelector('.prAll .listTitle').innerText").split() == ['集めた曲', '2曲（3譜面）']
    assert P(ui).get(lid)['diffs'] == 'all'


def test_unranked_songs_and_replay(ui, monkeypatch):
    s = ui.serve
    fbl, _ = fake_replays(s, monkeypatch)
    opened = []
    monkeypatch.setattr(s, 'open_browser', opened.append)
    lid = unranked_list(ui)
    open_practice(ui)
    until_now(ui, lid)
    tags = ui.js("Object.fromEntries([...document.querySelectorAll('.prNow .recRow:not(.head)')].map(r=>[r.querySelector('.songName').innerText, r.querySelector('.tagLine')?.innerText.split('\\n').join(' ') || '']))")
    assert tags['伸ばしたランク外の曲'] == '伸びた +3.11% ランク外' and tags['自己ベストを出したランク外の曲'] == '自己ベスト ランク外' and tags['Song LB030'] == ''
    cells = ui.js("Object.fromEntries([...document.querySelectorAll('.prNow .recRow:not(.head)')].map(r=>[r.querySelector('.songName').innerText, [...r.querySelectorAll(':scope > .num')].map(e=>e.innerText.split('\\n')[0])]))")
    assert cells['伸ばしたランク外の曲'] == ['—', '91.23%', '4日前', '—', '—'] and cells['まだ遊んでいないランク外の曲'] == ['—', '—', 'まだ', '—', '—']
    assert cells['まだ聞いていないランク外の曲'] == ['—'] * 5
    # 自分のリプレイ: 聞いた記録がある曲は BeatLeader に聞かない・まだ聞いていない曲は聞く
    names = ui.js(NAMES)
    ui.click_sel('.prNow .recRow:not(.head) .songName', index=names.index('伸ばしたランク外の曲'))
    ui.until("document.querySelector('.prNow .rpTo')?.dataset.state==='ok'")
    ui.click_sel('.prNow .rpTo button')
    toast_has(ui, 'BeatLeader の自分のリプレイを開きました')
    assert opened == ['https://replay.beatleader.com/?scoreId=5'] and fbl.calls == []
    ui.click_sel('.prNow .recRow:not(.head) .songName', index=names.index('まだ聞いていないランク外の曲'))
    ui.until("document.querySelectorAll('.prNow .rpTo').length===2 && !document.querySelector('.prNow .rpTo[data-state=wait]')")
    assert len(fbl.calls) == 1 and '「更新」の時に BeatLeader に聞きます' in ui.js("document.querySelector('.prNow').innerText")


# ---- プレイリストの画像（cover.js。セットと同じ小さな画面） ----

IMG = "document.querySelector('.prSum .coverBtn img').src"
APP = data_url(ICONS / 'app.png')


def color(name):
    return data_url(ICONS / 'covers' / (name + '.png'))


def pick(ui, name):
    ui.click_sel(f'.coverDlg .coverTile[data-cover="{name}"]')
    ui.until(f"JSON.stringify({ON})==={json.dumps(json.dumps([name]))}", what=name + 'に印')


def close_dialog(ui):
    ui.key('Escape')
    ui.until(f"!{DLG}", what='閉じる')


def test_cover_pick_and_keep(ui, monkeypatch):
    lid = simple(ui, 8, '練習したい曲', size=5)
    real, calls = ui.serve.API['cover/get'], []
    monkeypatch.setitem(ui.serve.API, 'cover/get', lambda body: (calls.append(body), real(body))[1])
    open_practice(ui)
    assert ui.js(IMG) == APP and ui.js("document.querySelector('.prSum .coverBtn').title") == '画像を変える'
    open_dialog(ui, '.prSum .coverBtn')
    text = ui.js(f"{DLG}.innerText")
    assert '「練習したい曲」の課題曲リストの画像です。' in text and 'セット' not in text
    assert ui.js(ON) == ['app'] and ui.js("document.activeElement.dataset.cover") == 'app'
    pick(ui, 'blue')
    ui.until(f"{IMG}==={color('blue')!r}", what='まとめの欄の画像が青')
    assert Path(P(ui).cover_path(lid)).read_bytes() == (ICONS / 'covers' / 'blue.png').read_bytes()
    assert ui.serve.SETTINGS.cover_path('p1') is None                         # セットの画像は変わらない
    close_dialog(ui)
    assert ui.js("document.activeElement.classList.contains('coverBtn')")     # 押した画像へ戻る
    # 操作のたびに描き直しても、同じ画像のまま（作り直さない・取り直さない）
    n = len(calls)
    ui.js("window.__cover=document.querySelector('.prSum .coverBtn'); true")
    same = f"document.querySelector('.prSum .coverBtn')===window.__cover && {IMG}==={color('blue')!r}"
    order = now(ui, lid)
    ui.click_sel('.prNow .recRow:not(.head) .songName', index=0)
    alt_key(ui, 'ArrowDown')
    until_now(ui, lid, [order[1], order[0], *order[2:]])
    assert ui.js(same)
    ui.click_sel('.prNow .acts button', index=1)                              # 今回は外す
    until_now(ui, lid)
    ui.click_sel('.prRebuild')
    toast_has(ui, '今のデータで今回のプレイリストを作り直しました。')
    until_now(ui, lid)
    assert ui.js(same) and len(calls) == n
    # 名前を変えると、小さな画面の名前も変わる（画像はそのまま）。キーボードでも開ける
    ui.click_sel('.prRename')
    ui.js("document.querySelector('.prRenameDlg input').value='一軍'; true")
    ui.click_sel('.prRenameDlg button', text='変える')
    ui.until("document.querySelector('.prSum .plTitle').innerText==='一軍'", what='新しい名前')
    assert ui.js(IMG) == color('blue') and len(calls) == n
    ui.js("document.querySelector('.prSum .coverBtn').focus(); true")
    enter(ui)
    ui.until(f"{TILES}.length===12", what='Enter で開く')
    assert '「一軍」の課題曲リスト' in ui.js(f"{DLG}.innerText") and ui.js(ON) == ['blue']
    close_dialog(ui)
    # 画面を開き直しても残る。アプリのアイコンに戻せる
    open_practice(ui)
    assert ui.js(IMG) == color('blue')
    open_dialog(ui, '.prSum .coverBtn')
    pick(ui, 'app')
    ui.until(f"{IMG}==={APP!r}", what='アプリのアイコン')
    assert P(ui).cover_path(lid) is None


def test_cover_from_file_goes_into_the_game(ui, tmp_path):
    lid = simple(ui, 3)
    f = tmp_path / 'wide.png'
    f.write_bytes(png(900, 600))
    open_practice(ui)
    open_dialog(ui, '.prSum .coverBtn')
    obj = ui.call('Runtime.evaluate', expression="document.querySelector('.coverDlg input[type=file]')")['result']['objectId']
    ui.call('DOM.setFileInputFiles', files=[str(f)], objectId=obj)
    ui.until(f"JSON.stringify({ON})==='[\"custom\"]'", what='読み込んだ画像に印')
    want = data_url(P(ui).cover_path(lid))
    assert want != APP and ui.js(IMG) == want
    close_dialog(ui)
    ui.click_sel('.prSum button', text='Beat Saber に書き込む')
    toast_has(ui, '3曲を書き込みました。')
    with open(os.path.join(ui.serve.SETTINGS.get('beat_saber_dir'), 'Playlists', 'blnext-my-%d.bplist' % lid), encoding='utf-8') as g:
        assert json.load(g)['image'] == want
    ui.until("document.querySelector('.prSum').innerText.includes('と同じ曲です')", what='書き込んだ後の描き直し')
    assert ui.js(IMG) == want


def test_cover_of_each_list(ui, monkeypatch):
    a, b = simple(ui, 3, 'A'), simple(ui, 4, 'B')
    ui.serve._api_cover_preset({'list': a, 'name': 'red'})
    open_practice(ui)
    assert ui.js(IMG) == color('red')
    tab = lambda name, n: (ui.click_sel('.practiceTabs .presetTab', text=name), ui.until(f"{ALL}.length==={n}", what=name))
    tab('B', 4)
    assert ui.js(IMG) == APP                                                  # 前のリストの画像は残らない
    open_dialog(ui, '.prSum .coverBtn')
    pick(ui, 'orange')
    close_dialog(ui)
    tab('A', 3)
    assert ui.js(IMG) == color('red')
    # A の画像の答え（1回目）が遅れている間に、ほかの画面へ移って戻り、B を開く: 後から届いても B の画像と操作はそのまま
    tab('B', 4)
    ev, done = threading.Event(), threading.Event()
    real, calls = ui.serve.API['cover/get'], []

    def slow(body):
        calls.append(body['list'])
        r = real(body)
        if len(calls) == 1:
            ev.wait(20)
            done.set()
        return r
    monkeypatch.setitem(ui.serve.API, 'cover/get', slow)
    try:
        ui.click_sel('.practiceTabs .presetTab', text='A')
        end = time.time() + 5
        while not calls and time.time() < end:
            ui.wait(0.02)
        nav(ui, 'home')
        nav(ui, 'recommend')
        ui.until(f"{ALL}.length===3", what='A')
        tab('B', 4)
    finally:
        ev.set()
    assert done.wait(5)
    ui.wait(0.3)
    assert calls == [a, a, b] and ui.js(IMG) == color('orange') and ui.js("document.querySelector('.prSum .plTitle').innerText") == 'B'
    before = ui.js(NOW)
    ui.click_sel('.prNow .acts button', index=1)
    until_now(ui, b, before[1:])   # 先頭の曲が抜けた形になるまで（押す前も画面と保存は同じなので、形も渡す）
    assert ui.js(IMG) == color('orange')


def test_list_opens_without_the_cover(ui, monkeypatch):
    """画像の答えが失敗しても、リストの画面は出る（画像はアプリのアイコン）"""
    simple(ui, 3)

    def fail(body):
        raise ui.serve.ApiError('internal')
    monkeypatch.setitem(ui.serve.API, 'cover/get', fail)
    open_practice(ui)
    assert len(ui.js(NOW)) == 3 and ui.js(IMG).endswith('/icons/app.png')
    ui.click_sel('.prSum .coverBtn')
    ui.until(f"{DLG}?.querySelector('.coverMsg').innerText==='操作に失敗しました'", what='失敗の知らせ')
    close_dialog(ui)
