# 曲を押すと出る「自分のリプレイ: [BeatLeader で見る] [ScoreSaber で見る]」の行（web/js/replays.js。2026-12-16 の利用者の要望）。
# プレイリストの画面の開いた欄・ホームの伸ばした曲と振り返りの表・似ている人の共通曲の表の4か所で、出る・正しい先が開く・閉じる。
# 1曲を引く口は作り物の BeatLeader・ScoreSaber（_lib/fakereplays.py。LB0xx と 50xx は同じ曲・自分のスコアはどちらも最初の20曲）。本物のブラウザは開かない
import threading

import pytest

from conftest import fake_replays, many_improved, many_passed
from test_home_ui import GRIP, ROW_CHECK, ROWS_CHECK, grip_drag
from test_screens import ss_home, ss_player, ss_set

BOX = "document.querySelector('.chgCol[data-key=improved] > .chgBox')"
IMP = 'ul.chg li.chgImp'
REV = '.revTable tbody tr.rpRow'
SIM = '.simCmp tbody tr.rpRow'


@pytest.fixture
def rp(ui, monkeypatch):
    """作り物の口につなぎ、開いた URL（opened）・聞いた API（asked＝(取り先, 譜面, 見る先)）を覚える"""
    s = ui.serve
    ui.fbl, ui.fss = fake_replays(s, monkeypatch)
    ui.opened, ui.asked = [], []
    monkeypatch.setattr(s, 'open_browser', ui.opened.append)
    real = s.API['replay/find']
    monkeypatch.setitem(s.API, 'replay/find', lambda body: (ui.asked.append((body['source'], body['id'], body['to'])), real(body))[1])
    return ui


def line(ui, i=0):
    """i 番目の「自分のリプレイ」の行の [[見る先, 状態, 文], …]（答えが全部届いてから）"""
    q = "document.querySelectorAll('.replayLine')[%d]" % i
    ui.until(f"!!{q} && !{q}.querySelector('[data-state=wait]')", what='リプレイの答え')
    assert ui.js(q + '.innerText').startswith('自分のリプレイ:')
    return ui.js(f"[...{q}.querySelectorAll('.rpTo')].map(e=>[e.dataset.to, e.dataset.state, e.innerText])")


BL_OK, SS_OK = ['bl', 'ok', 'BeatLeader で見る'], ['ss', 'ok', 'ScoreSaber で見る']
SS_GONE, SS_NONE = ['ss', 'gone', 'ScoreSaber にはリプレイが残っていません'], ['ss', 'none', 'ScoreSaber には自己ベストがありません']


def press(ui, to, i=0):
    """i 番目の行の、見る先 to のボタンを押す → 開いた URL"""
    n = len(ui.opened)
    b = "document.querySelectorAll('.replayLine')[%d].querySelector('.rpTo[data-to=%s] button')" % (i, to)
    r = ui.js("(()=>{const b=%s; b.scrollIntoView({block:'center'}); const r=b.getBoundingClientRect(); return [r.left+r.width/2, r.top+r.height/2];})()" % b)
    ui.click(*r)
    name = {'bl': 'BeatLeader', 'ss': 'ScoreSaber'}[to]
    ui.until("document.querySelector('#toast').innerText==='ブラウザで %s の自分のリプレイを開きました'" % name, what='開いた知らせ')
    assert len(ui.opened) == n + 1
    return ui.opened[-1]


def bl_url(ui, lid):
    sid = ui.serve.STORE.q1('SELECT score_id FROM scores WHERE player_id=? AND leaderboard_id=?', (ui.self_id, lid))['score_id']
    return 'https://replay.beatleader.com/?scoreId=%d' % sid


def ss_url(bl_lid):
    """BeatLeader の譜面 LB0xx と同じ曲の、作り物の ScoreSaber のスコア（譜面の ID × 10）"""
    return 'https://watch.scoresaber.com/?scoreId=%d' % ((5000 + int(bl_lid[2:])) * 10)


def n_lines(ui):
    return ui.js("document.querySelectorAll('.replayLine').length")


def song(ui, rows, i=0):
    """rows の i 番目の曲の行を押す"""
    ui.click_sel(rows + ' :is(.song, td.name)', index=i)


# ---- 4か所 ----

def test_playlist_screen(rp):
    ui = rp
    ss_player(ui)
    ui.open('recommend')
    row = '.recList .recRow:has(.badge.played)'
    lid = ui.js(f"document.querySelector('{row}').dataset.id")
    ui.click_sel(row + ' .songName')
    assert line(ui)[0] == BL_OK and n_lines(ui) == 1
    assert press(ui, 'bl') == bl_url(ui, lid)
    assert ui.js("[...document.querySelectorAll('.mapInfo .btnRow button')].map(b=>b.innerText)") == ['BeatLeader でこの譜面のランキングを見る']
    if line(ui)[1] == SS_OK:
        assert press(ui, 'ss') == ss_url(lid)
    # 画面の中で描き直しても（固定・ほかの曲を開く）聞き直さず、すぐにボタンが出る
    asked = list(ui.asked)
    ui.click_sel(row + '.sel .acts button.icon')                # 固定
    ui.until("!!document.querySelector('.recRow.pinned')", what='固定')
    assert line(ui)[0] == BL_OK and ui.asked == asked
    ui.click_sel(row + '.sel .songName')                        # もう一度で閉じる
    assert n_lines(ui) == 0
    # 未プレイの曲: どちらにも自己ベストが無い
    ui.click_sel('.recList .recRow:has(.badge.unplayed) .songName')
    assert line(ui) == [['bl', 'none', 'BeatLeader には自己ベストがありません'], SS_NONE]


def test_scoresaber_set_shows_both(rp):
    ui = rp
    ss_set(ui)
    ui.open('recommend')
    row = '.recList .recRow:has(.badge.played)'
    lid = ui.js(f"document.querySelector('{row}').dataset.id")
    assert lid.startswith('5')
    ui.click_sel(row + ' .songName')
    assert line(ui)[0] == BL_OK
    assert press(ui, 'bl') == bl_url(ui, 'LB%03d' % (int(lid) - 5000))
    ui.click_sel('.reasons .ssLb')                              # ランキングのボタンは今までどおり
    ui.until("document.querySelector('#toast').innerText.includes('ScoreSaber のこの譜面のページを開きました')", what='開いた知らせ')
    assert ui.fbl.calls == []                                   # 手元の BeatLeader のスコアで分かるので聞かない


def test_home_improved_songs(rp):
    ui = rp
    ss_player(ui)
    ui.open('home')
    ids = ui.js("[...document.querySelectorAll('%s')].map(e=>e.dataset.id)" % IMP)
    li = "document.querySelector('%s')" % IMP
    assert ui.js(f"getComputedStyle({li}).cursor") == 'pointer' and '自分のリプレイ' in ui.js(li + '.title')
    song(ui, IMP)
    assert line(ui)[0] == BL_OK and ui.js(f"{li}.querySelector('.replayLine') !== null")
    assert press(ui, 'bl') == bl_url(ui, ids[0]) and n_lines(ui) == 1       # 中のボタンを押しても閉じない
    song(ui, IMP, 1)                                            # ほかの曲はそのまま、両方開ける
    assert n_lines(ui) == 2 and line(ui, 1) == [BL_OK, SS_NONE]  # 2曲目は初クリア（作り物の ScoreSaber にはスコアが無い曲）
    song(ui, IMP)
    assert n_lines(ui) == 1 and ui.js(f"{li}.querySelector('.replayLine') === null")
    assert ui.layout_issues() == []


def test_home_review_table(rp):
    ui = rp
    ss_player(ui)
    ui.open('home')
    widths = "JSON.stringify([...document.querySelectorAll('.revTable thead tr:last-child th')].map(e=>e.getBoundingClientRect().width))"
    ids = ui.js("[...document.querySelectorAll('%s')].map(e=>e.dataset.id)" % REV)
    before = ui.js(widths)
    i = ids.index('LB005')                                      # 作り物の ScoreSaber でリプレイが残っていない曲
    song(ui, REV, i)
    assert line(ui) == [BL_OK, SS_GONE]
    assert ui.js("document.querySelectorAll('%s')[%d].nextElementSibling.className" % (REV, i)) == 'rpTr'
    j = next(k for k, x in enumerate(ids) if k != i and int(x[2:]) < 20)
    song(ui, REV, j)
    n = 0 if j < i else 1
    assert line(ui, n) == [BL_OK, SS_OK]
    assert press(ui, 'ss', n) == ss_url(ids[j])
    assert ui.js(widths) == before                              # 足した行で列の幅が変わらない
    song(ui, REV, i)
    song(ui, REV, j)
    assert n_lines(ui) == 0 and ui.js("document.querySelectorAll('.revTable .rpTr').length") == 0
    assert ui.layout_issues() == []


def test_similar_shared_songs(rp):
    ui = rp
    ss_player(ui)
    ui.open('similar')
    ui.click_sel('table.list tbody tr', index=0)
    ui.until("!!document.querySelector('%s')" % SIM, what='共通曲')
    ids = ui.js("[...document.querySelectorAll('%s')].map(e=>e.dataset.id)" % SIM)
    i = next(k for k, x in enumerate(ids) if int(x[2:]) < 20 and x != 'LB005')
    song(ui, SIM, i)
    assert line(ui) == [BL_OK, SS_OK]
    assert press(ui, 'bl') == bl_url(ui, ids[i]) and press(ui, 'ss') == ss_url(ids[i])
    song(ui, SIM, i)
    assert n_lines(ui) == 0
    # ScoreSaber のセットのまとまりでは、譜面の ID が ScoreSaber の物
    ss_set(ui)
    ui.open('similar')
    ui.click_sel('table.list tbody tr', index=0)
    ui.until("!!document.querySelector('%s')" % SIM, what='共通曲')
    lid = ui.js("document.querySelector('%s').dataset.id" % SIM)
    assert lid.startswith('5')
    song(ui, SIM)
    line(ui)
    assert ('ss', lid, 'bl') in ui.asked and ('ss', lid, 'ss') in ui.asked


def test_scoresaber_home(rp):
    ui = rp
    ss_home(ui)
    ui.open('home')
    ids = ui.js("[...document.querySelectorAll('%s')].map(e=>e.dataset.id)" % IMP)
    assert set(ids) == {'5005', '5030'}
    song(ui, IMP, ids.index('5005'))
    assert line(ui) == [BL_OK, SS_GONE]
    song(ui, IMP, ids.index('5005'))
    song(ui, IMP, ids.index('5030'))                            # ScoreSaber でだけ遊んだ曲（BeatLeader の手元にスコアが無いので聞く）
    assert line(ui)[0][:2] == ['bl', 'none'] and len(ui.fbl.calls) == 1


# ---- ScoreSaber を使っていない人 ----

def test_beatleader_only(rp):
    ui = rp
    ui.open('recommend')
    ui.click_sel('.recList .recRow:has(.badge.played) .songName')
    assert line(ui) == [BL_OK]
    assert 'ScoreSaber' not in ui.js("document.getElementById('main').innerText")
    ui.open('home')
    song(ui, IMP)
    song(ui, REV)
    assert line(ui, 0) == line(ui, 1) == [BL_OK]
    ui.open('similar')
    ui.click_sel('table.list tbody tr', index=0)
    ui.until("!!document.querySelector('%s')" % SIM, what='共通曲')
    song(ui, SIM)
    assert line(ui) == [BL_OK]
    assert ui.fss.calls == [] and ui.fbl.calls == [] and all(to == 'bl' for _, _, to in ui.asked)


# ---- 届くのが遅い・失敗 ----

def test_beatleader_does_not_wait_for_scoresaber(rp, monkeypatch):
    ui = rp
    ss_player(ui)
    go = threading.Event()
    real = ui.serve.API['replay/find']
    monkeypatch.setitem(ui.serve.API, 'replay/find', lambda body: (body['to'] == 'ss' and go.wait(20), real(body))[1])
    ui.open('home')
    try:
        song(ui, REV)
        ui.until("document.querySelector('.replayLine .rpTo[data-to=bl]').dataset.state==='ok'", what='BeatLeader のボタン')
        ss = "document.querySelector('.replayLine .rpTo[data-to=ss]')"
        assert ui.js(ss + '.dataset.state') == 'wait' and ui.js(ss + '.textContent') == 'ScoreSaber を確かめています…'
        h = ui.js("document.querySelector('.replayLine').getBoundingClientRect().height")
    finally:
        go.set()
    line(ui)
    assert ui.js("document.querySelector('.replayLine').getBoundingClientRect().height") == h   # 埋まっても下がずれない


def test_failure_is_asked_again_when_reopened(rp):
    ui = rp
    ss_player(ui)
    ui.open('home')
    ids = ui.js("[...document.querySelectorAll('%s')].map(e=>e.dataset.id)" % IMP)
    i = ids.index(ui.info['first_clear'])                       # ScoreSaber の手元にスコアが無い曲
    from fakebl import _hash
    path = '/api/v2/players/%s/scores/hash/%s/SoloStandard/9' % (ui.ss_id, _hash(ids[i]))
    ui.fss.fail[path] = 1
    song(ui, IMP, i)
    assert line(ui)[1] == ['ss', 'unknown', 'ScoreSaber は確かめられませんでした']
    song(ui, IMP, i)
    song(ui, IMP, i)
    assert line(ui)[1] == SS_NONE
    n = len(ui.fss.calls)
    song(ui, IMP, i)
    song(ui, IMP, i)
    assert line(ui)[1] == SS_NONE and len(ui.fss.calls) == n    # 分かった答えは聞き直さない


def test_open_all_asks_only_what_is_seen(rp):
    ui = rp
    ss_player(ui)
    ui.open('recommend')
    ui.click_sel('button.openAll')
    ui.js("document.querySelector('.replayLine').scrollIntoView({block:'center'}); true")
    ui.until("!!document.querySelector('.rpTo[data-state=ok]')", what='見えた行')
    ui.wait(0.3)
    n = n_lines(ui)
    assert n >= 10 and len(ui.asked) < n                        # 15曲 × 2 のうち、見えた分だけ
    ui.js("document.querySelectorAll('.replayLine')[%d].scrollIntoView({block:'center'}); true" % (n - 1))
    line(ui, n - 1)


# ---- 開閉しない時・枠の高さとスクロール ----

def test_row_is_not_toggled_by_selecting_or_dragging(rp):
    ui = rp
    ui.open('home')
    p = ui.find(IMP + ' .chgAccV')
    mouse = lambda kind, x, y, **kw: ui.call('Input.dispatchMouseEvent', type=kind, x=x, y=y, button='left', **kw)
    mouse('mousePressed', p['x'] - 30, p['y'], buttons=1, clickCount=1)         # 精度の文字を選ぶ
    for dx in (-10, 10, 30):
        mouse('mouseMoved', p['x'] + dx, p['y'], buttons=1)
    mouse('mouseReleased', p['x'] + 30, p['y'], buttons=0, clickCount=1)
    ui.wait(0.1)
    assert ui.js('getSelection().toString().length') > 0 and n_lines(ui) == 0
    ui.js('getSelection().removeAllRanges(); true')
    assert ui.js("!!document.querySelector('%s')" % GRIP)
    grip_drag(ui, -60)                                                          # 列の幅のつまみ
    grip_drag(ui, 40)
    assert n_lines(ui) == 0
    song(ui, IMP)
    assert n_lines(ui) == 1
    # 開いた行の中（ボタンの外の字）を押しても閉じない
    ui.click_sel('.replayLine > .mute')
    assert n_lines(ui) == 1


def test_box_height_and_scroll_stay(rp, monkeypatch):
    # 伸ばした曲が11曲以上（枠の中がスクロールする）: 開いても枠の高さとスクロールの位置は変わらず、行も崩れない
    ui = rp
    ss_player(ui)
    many_passed(ui.serve, monkeypatch)
    many_improved(ui.serve, monkeypatch)
    for width, scale in ((1280, 100), (960, 100), (1100, 145)):
        ui.serve.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        ui.wait(0.2)
        state = "JSON.stringify([%s.getBoundingClientRect().height, %s.scrollTop, document.getElementById('main').scrollTop])" % (BOX, BOX)
        ui.js(f"{BOX}.scrollIntoView({{block:'start'}}); {BOX}.scrollTop = 25; true")
        ui.wait(0.1)
        before = ui.js(state)
        for i in (1, 2, 1):                                     # 開く・開く・閉じる（どれも枠の中で見えている行）
            p = ui.js("(()=>{const r=document.querySelectorAll('%s .song')[%d].getBoundingClientRect(); return [r.left+10, r.top+r.height/2];})()" % (IMP, i))
            ui.click(*p)
            ui.wait(0.25)
            assert ui.js(state) == before, (width, scale, i)
        line(ui)
        ui.wait(0.1)
        assert ui.js(state) == before, (width, scale)
        assert ui.js(ROW_CHECK)['bad'] == [] and ui.layout_issues() == [], (width, scale)
        assert ui.js(f"(()=>{{const l=document.querySelector('.replayLine').getBoundingClientRect(), s=document.querySelector('{IMP}:has(.replayLine) .chgSong').getBoundingClientRect();"
                     "return l.top>=s.bottom-1;})()")           # その行の一番下の段
        ui.js(f"{BOX}.scrollTop = 0; true")
        song(ui, IMP, 2)
        rows = ui.js(ROWS_CHECK)
        assert rows['tenth'] and rows['eleventh'], (width, scale, rows)          # 閉じれば元のとおり


def test_box_grows_without_scrollbar_when_few(rp, monkeypatch):
    # 10曲以下（全部が見えている）: 開いた分だけ枠が伸びて、枠の中にスクロールは出ない
    ui = rp
    ss_player(ui)
    many_improved(ui.serve, monkeypatch, n=9)
    ui.open('home')
    ui.wait(0.2)
    fits = f"{BOX}.scrollHeight <= {BOX}.clientHeight"
    assert ui.js(fits)
    for i in range(9):
        song(ui, IMP, i)
        assert ui.js(fits), i
    ui.wait(0.3)
    assert ui.js(fits) and n_lines(ui) == 9 and ui.layout_issues() == []


def test_line_hidden_below_the_box_is_scrolled_into_view(rp, monkeypatch):
    # 枠の一番下に見えている10曲目を開いた時だけ、開いた行が見える所まで枠の中がスクロールする
    ui = rp
    many_improved(ui.serve, monkeypatch)
    ui.open('home')
    ui.wait(0.2)
    ui.js(f"{BOX}.scrollIntoView({{block:'end'}}); true")
    p = ui.js("(()=>{const r=document.querySelectorAll('%s .song')[9].getBoundingClientRect(); return [r.left+10, r.top+r.height/2];})()" % IMP)
    ui.click(*p)
    ui.wait(0.3)
    assert ui.js(f"(()=>{{const l=document.querySelector('.replayLine').getBoundingClientRect(), b={BOX}.getBoundingClientRect(); return l.bottom<=b.bottom+1 && l.top>b.top;}})()")
