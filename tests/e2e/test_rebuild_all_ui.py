# 画面の操作: プレイリストの画面の「全部のセットを作り直す」（2026-12-16。recommend.js の rebuildAll・runRebuild・serve.py の _rebuild_all）。
# 出る条件・押すと全部のセットのリストを作り直す・結果の知らせ・作り直している間はほかの操作を押せない・待つ間に別のセットや画面へ移った時
import json
import threading

import pytest

from test_draft_ui import diff_sets, made_at, pending
from test_screens import ss_set
from test_stats_warn import nav, quiet, toast_has

BTN = "document.querySelector('.presetExtra .rebuildAll')"
TOAST = "document.querySelector('#toast').innerText"
TOOLS = "[...document.querySelectorAll('.presetExtra button')].map(b=>b.innerText)"
IDS = "[...document.querySelectorAll('.recList')[0].querySelectorAll('.recRow:not(.head)')].map(r=>r.dataset.id)"
ALL, WRITE, RUNNING = '全部のセットを作り直す', '全部のセットを書き込む', '作り直しています…'
IDLE = f"{BTN}?.innerText==='{ALL}' && !{BTN}.disabled"


def ids(ui, pid):
    """そのセットの保存したリストの曲の ID（ScoreSaber のセットは見ない）"""
    row = ui.serve.STORE.q1('SELECT payload FROM rec_lists WHERE preset=?', (pid,))
    return [c['leaderboard_id'] for c in json.loads(row['payload'])['items']]


def spoil(ui, *pids):
    """セットの保存したリストを、昔に作った・1曲だけの物にする（作り直すと変わる）"""
    for pid in pids:
        ui.serve._api_recommend({'preset': pid})   # まだ無ければ作る
        lst = json.loads(ui.serve.STORE.q1('SELECT payload FROM rec_lists WHERE preset=?', (pid,))['payload'])
        lst['items'] = lst['items'][:1]
        with ui.serve.STORE.tx():
            ui.serve.STORE.conn.execute('UPDATE rec_lists SET made_at=1, payload=? WHERE preset=?', (json.dumps(lst, ensure_ascii=False), pid))


class Gate:
    """API の答えを go() まで待たせる。before=True なら中身を動かす前に、False なら動かした後（答えだけが遅れる）に待つ"""

    def __init__(self, ui, mp, name, before=True):
        self.ev, self.calls, real = threading.Event(), 0, ui.serve.API[name]

        def run(body):
            self.calls += 1
            if before:
                self.ev.wait(20)
                return real(body)
            r = real(body)
            self.ev.wait(20)
            return r
        mp.setitem(ui.serve.API, name, run)

    def go(self):
        self.ev.set()


@pytest.fixture
def gate(ui, monkeypatch):
    """Gate を作る関数。テストが途中で落ちても、待たせた API を終わりに放す"""
    made = []

    def make(name, before=True):
        made.append(Gate(ui, monkeypatch, name, before))
        return made[-1]
    yield make
    for g in made:
        g.go()


# ---- 出る条件・作り直し・知らせ ----
def test_button_needs_two_sets_in_use(ui):
    s = ui.serve.SETTINGS
    ui.open('recommend')
    assert ui.js('!' + BTN)
    pid = s.add_preset('B', copy_from='p1')
    ui.open('recommend')
    tools = ui.js(TOOLS)
    assert tools.index(ALL) == tools.index(WRITE) - 1      # 「全部のセットを書き込む」のすぐ左
    s.archive_preset(pid, 1)                               # しまったセットは数えない
    ui.open('recommend')
    assert ui.js('!' + BTN)


def test_rebuilds_every_set(ui):
    s = ui.serve
    steady, hard = diff_sets(ui)
    other = s.SETTINGS.add_preset('やってみよう', copy_from='p1')
    spoil(ui, 'p1', steady, hard, other)
    n = s.STORE.q1('SELECT COUNT(*) AS n FROM exports')['n']
    ui.open('recommend')                                   # 開いているのは着実
    assert '組を交互に選び直す' in ui.js(TOOLS) and WRITE in ui.js(TOOLS)
    assert len(ui.js(IDS)) == 1 and ui.js("!!document.querySelector('.pendBar')")
    ui.click_sel('.presetExtra button', text=ALL)
    toast_has(ui, '個のセットを作り直しました')
    assert ui.js(TOAST) == '4個のセットを作り直しました（交互に選んだ: 着実・チャレンジング ／ 個別: スタンダード・やってみよう）。'
    assert ui.js("!document.querySelector('.modal')")      # 確認は出さない・統計の警告も（公開か分からない時は）出ない
    assert all(made_at(ui, p) > 1 for p in ('p1', steady, hard, other))
    assert [len(ids(ui, p)) for p in ('p1', steady, hard, other)] == [15, 5, 5, 15] and not set(ids(ui, steady)) & set(ids(ui, hard))
    # 画面は作り直した物になり、知らせの帯は消え、ボタンは元に戻る
    assert ui.js(IDS) == ids(ui, steady) and ui.js("!document.querySelector('.pendBar')") and ui.js(IDLE)
    assert ui.js("!document.querySelector('.recLayout').inert")
    assert s.STORE.q1('SELECT COUNT(*) AS n FROM exports')['n'] == n   # ゲームには書き込まない


def test_only_single_or_only_group_in_toast(ui):
    s = ui.serve.SETTINGS
    b = s.add_preset('B', copy_from='p1')
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    toast_has(ui, '2個のセットを作り直しました（個別: スタンダード・B）。')
    for pid in ('p1', b):
        s.update({'exclude_other_sets': True}, preset=pid)
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    toast_has(ui, '2個のセットを作り直しました（交互に選んだ: スタンダード・B）。')


def test_many_long_names_become_numbers(ui):
    diff_sets(ui)
    for i in range(4):
        ui.serve.SETTINGS.add_preset('とても長いセットの名前のテスト_%d_ABCDEFG' % i, copy_from='p1')
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    toast_has(ui, '7個のセットを作り直しました（交互に選んだ: 2個 ／ 個別: 5個）。')


# ---- ScoreSaber も使う時・作れなかったセット ----
def test_marks_and_sets_without_data(ui):
    s = ui.serve
    b = s.SETTINGS.add_preset('B', copy_from='p1')
    ss = ss_set(ui)
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    toast_has(ui, '3個のセットを作り直しました（個別: [BL] スタンダード・B [SS] ScoreSaber）。')
    # ScoreSaber のデータがまだ無い人: BeatLeader のセットは作り直し、作れなかったセットと理由を出す
    s.SETTINGS.update({'ss_player_id': '123456', 'active_preset': 'p1'})
    s.STORE.set_meta('stats_public', 0)
    spoil(ui, 'p1', b)
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    toast_has(ui, '2個のセットを作り直しました（個別: [BL] スタンダード・B）。 作れなかったセット: [SS] ScoreSaber（データがまだありません。', 'err')
    assert made_at(ui, 'p1') > 1 and made_at(ui, b) > 1 and ui.js(IDS) == ids(ui, 'p1') and ui.js(IDLE)
    quiet(ui)                                              # エラーを出す時は統計の警告を出さない
    # ScoreSaber のプレイヤーを外した
    s.SETTINGS.update({'ss_player_id': ''})
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    toast_has(ui, '作れなかったセット: [SS] ScoreSaber（ScoreSaber のプレイヤーがまだありません。', 'err')
    # 全部作れた時の警告は、ScoreSaber のセットを開いていても BeatLeader のセットがあれば出る（全部のセットの操作）
    s.SETTINGS.update({'ss_player_id': ui.ss_id, 'active_preset': ss})
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    ui.until("!!document.querySelector('.statsDlg')", what='統計の警告')


def test_failure_gives_the_buttons_back(ui, monkeypatch):
    ui.serve.SETTINGS.add_preset('B', copy_from='p1')
    ui.open('recommend')
    before = ui.js(IDS)

    def fail(body):
        raise ui.serve.ApiError('internal')
    with monkeypatch.context() as m:
        m.setitem(ui.serve.API, 'recommend/rebuild-all', fail)
        ui.click_sel('.rebuildAll')
        toast_has(ui, '操作に失敗しました', 'err')
    ui.until(IDLE, what='もう一度押せる')
    assert ui.js(IDS) == before
    ui.click_sel('.rebuildAll')
    toast_has(ui, '2個のセットを作り直しました')


# ---- 作り直している間 ----
def test_nothing_else_can_start_while_running(ui, gate, monkeypatch):
    monkeypatch.setattr(ui.serve.oneclick, 'handler_app', lambda: 'BSManager')   # 「全部のセットを BSManager で入れる」も出す（押さない）
    diff_sets(ui)
    g, one, act, write = gate('recommend/rebuild-all'), gate('recommend/rebuild'), gate('recommend/action'), gate('export')
    ui.open('recommend')
    tools = ui.js(TOOLS)
    assert len(tools) == 5
    ui.click_sel('.rebuildAll')
    ui.until(f"{BTN}.innerText==='{RUNNING}'", what='作り直しています')
    assert ui.js("[...document.querySelectorAll('.presetExtra button')].every(b=>b.disabled)") and ui.js("document.querySelector('.recLayout').inert")
    # もう一度押す・曲を外す・書き込む（場所を押しても何も起きない）
    ui.click_sel('.rebuildAll')
    ui.click_sel('.recList .recRow button.icon', index=1)
    ui.click_sel('.outBox button', text='Beat Saber に書き込む')
    ui.wait(0.3)
    assert (g.calls, one.calls, act.calls, write.calls) == (1, 0, 0, 0)
    g.go()
    toast_has(ui, '3個のセットを作り直しました')
    assert ui.js(TOOLS) == tools and ui.js("[...document.querySelectorAll('.presetExtra button')].every(b=>!b.disabled)")
    assert g.calls == 1


def test_one_set_rebuild_blocks_the_button_too(ui, gate):
    ui.serve.SETTINGS.add_preset('B', copy_from='p1')
    pending(ui, 'p1')
    g = gate('recommend/rebuild')
    ui.open('recommend')
    ui.click_sel('.pendBar > button', text='作り直す')
    ui.until(BTN + '.disabled', what='全部のセットを作り直すも押せない')
    assert ui.js(BTN + '.innerText') == ALL               # 字はそのまま（押したのは別の作り直し）
    g.go()
    toast_has(ui, '今のデータでリストを作り直しました')
    assert ui.js(IDLE)


def test_switching_to_another_set_while_running(ui, gate):
    s = ui.serve
    b = s.SETTINGS.add_preset('B', copy_from='p1')
    s.SETTINGS.update({'playlist_size': 7}, preset=b)
    spoil(ui, 'p1', b)
    g = gate('recommend/rebuild-all')
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    ui.until(f"{BTN}.innerText==='{RUNNING}'")
    ui.click_sel('.presetTab', text='B')
    ui.until("document.querySelector('.presetTab.on')?.innerText==='B' && !!document.querySelector('.recPage')", what='B を開く')
    assert len(ui.js(IDS)) == 1 and ui.js(BTN + '.disabled') and ui.js(BTN + '.innerText') == RUNNING   # 移っても途中のまま
    g.go()
    ui.until(f"{IDS}.length===7", what='B の作り直したリスト')
    toast_has(ui, '2個のセットを作り直しました')
    assert ui.js("document.querySelector('.presetTab.on').innerText") == 'B' and ui.js(IDS) == ids(ui, b) and ui.js(IDLE)


def test_leaving_the_screen_while_running(ui, gate):
    b = ui.serve.SETTINGS.add_preset('B', copy_from='p1')
    spoil(ui, 'p1', b)
    g, home = gate('recommend/rebuild-all'), gate('home')
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    ui.until(f"{BTN}.innerText==='{RUNNING}'")
    # ホームを描き終える前（body の data-screen はまだ recommend）に作り直しが終わっても、ホームの上にリストを描かない
    ui.click_sel('#nav button[data-screen="home"]')
    ui.until("!document.querySelector('.recPage')")
    assert ui.js("document.body.dataset.screen") == 'recommend'
    g.go()
    toast_has(ui, '2個のセットを作り直しました')           # 結果は知らせる
    assert ui.js("!document.querySelector('.recPage')")
    home.go()
    ui.until("document.body.dataset.screen==='home' && !document.body.dataset.busy", what='ホーム')
    ui.wait(0.2)
    assert ui.js("!document.querySelector('.recPage') && !!document.querySelector('.homeTop')")
    nav(ui, 'recommend')
    assert ui.js(IDS) == ids(ui, 'p1') and len(ids(ui, 'p1')) == 15 and ui.js(IDLE)


def test_finishing_while_the_screen_is_opening(ui, gate):
    b = ui.serve.SETTINGS.add_preset('B', copy_from='p1')
    spoil(ui, 'p1', b)
    g = gate('recommend/rebuild-all')
    ui.open('recommend')
    ui.click_sel('.rebuildAll')
    ui.until(f"{BTN}.innerText==='{RUNNING}'")
    nav(ui, 'home')
    # 開き直す: 前のリストを読んだ後・描く前に作り直しが終わる
    cover = gate('cover/get', before=False)
    ui.click_sel('#nav button[data-screen="recommend"]')
    for _ in range(100):
        if cover.calls:
            break
        ui.wait(0.05)
    ui.wait(0.3)
    g.go()
    toast_has(ui, '2個のセットを作り直しました')
    cover.go()
    ui.until("document.body.dataset.screen==='recommend' && !document.body.dataset.busy", what='プレイリストの画面')
    assert ui.js(IDS) == ids(ui, 'p1') and len(ids(ui, 'p1')) == 15 and ui.js(IDLE)
