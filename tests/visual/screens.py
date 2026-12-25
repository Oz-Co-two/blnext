"""画面の比較で撮る画面の一覧。1つ＝ Shot(名前, 画面, 幅, 準備, 文字の大きさ, 全体を撮るか, 題名)。
新しい画面・小さな画面・開いた状態を足したら、ここに1つ足して `tools/run_tests.py visual -k <名前>` で一度流し、
test-out/visual/current/<名前>.png に目的の画面が写っているか見る（初回は基準を作るだけ）。
準備（prep）は (app, monkeypatch) を受ける。撮るたびに同じ絵になるよう、時刻や一時フォルダの場所が写らないようにする。"""
import shutil
from dataclasses import dataclass

import vislib
from fakebeatsaver import fake_beatsaver
from fakesongs import first_songs, pause_at, press_play, put_songs
from fakebs import fake_installs
from fakerankwhy import ABOVE, fake_rank_why
from fakereplays import fake_replays
from practicedata import practice_files, practice_saver, song_list, unranked_list

SCREENS = ('home', 'recommend', 'similar', 'settings', 'guide')
WIDTHS = (960, 1280, 1600)


@dataclass
class Shot:
    name: str
    screen: str
    width: int
    prep: object = None
    scale: int = 100       # 文字の大きさ（%）
    full: bool = True      # 縦に長い画面は全体を撮る（小さな画面を開いた状態は見えている所だけ）
    title: str = ''


def add_presets(a, _mp=None):
    """セットを足して（長い名前も）、足した1つ目を開く。返り値はその id"""
    pid = a.serve.SETTINGS.add_preset('ワンセイバー', copy_from='p1')
    a.serve.SETTINGS.add_preset('とても長いセットの名前_ABCDEFGHIJKLMNOP', copy_from='p1')
    a.serve.SETTINGS.update({'active_preset': pid})
    return pid


def open_songs(a, rows, n):
    """曲の行（rows の最初の n 行）を押して「自分のリプレイ」の行を開き、答えが届くまで待つ（聞くのは見えた行だけ＝押した時に見えている）"""
    for i in range(n):
        a.click_sel(rows + ' :is(.song, td.name)', index=i)
        a.until("!document.querySelector('.rpTo[data-state=wait]')")


def make_pending(a):
    """今のリストを保存してから、その上の3曲を「今後出さない」にする（DB を直接。作り直すと入れ替わる状態）"""
    r = a.serve._api_recommend({})
    with a.serve.STORE.tx():
        for c in r['items'][:3]:
            a.serve.STORE.conn.execute("INSERT INTO user_marks(leaderboard_id, mark, preset, updated_at) VALUES(?, 'never', '', 0)",
                                       (c['leaderboard_id'],))


def manual_order(a):
    """今のリストを基本の並びの逆に並べる（画面の「見出しで並べ替え・ドラッグ」と同じ API）"""
    r = a.serve._api_recommend({})
    a.serve._api_recommend_order({'ids': [c['leaderboard_id'] for c in r['items']][::-1]})


def practice_list(a, _mp=None, tab=True):
    """課題曲リストを2つ（長い名前の空のリストも）作り、1つ目に曲を入れて一部に「毎回必ず入れる」を付け、プレイリストの画面でそのタブを開く"""
    p = a.serve.PRACTICE
    with a.serve.STORE.tx() as t:   # リストの番号がファイル名に入るので、撮るたびに 1 から
        t.conn.execute("DELETE FROM sqlite_sequence WHERE name LIKE 'practice%'")
    lid = p.create('練習したい曲')
    p.save(p.create('とても長い名前の課題曲リストのテスト_ABCDEFGH'), {'diffs': 'one'})
    p.save(lid, {'size': 6, 'pick': 'mix', 'diffs': 'one'})
    p.add(lid, [('bl', 'LB%03d' % i) for i in (3, 5, 8, 12, 16, 20, 24, 28, 32)])
    p.always(lid, p.state(lid)['songs'][0]['song'], True)
    a.open('recommend')
    if tab:
        a.click_sel('.practiceTabs .presetTab', index=0)
        a.until("!!document.querySelector('.prNow .recItem')")


def collect(a, button, ready):
    """開いている課題曲リストの「集めた曲」の、曲をまとめて集めるボタンを押して待つ"""
    a.click_sel('.prCollect ' + button)
    a.until(ready)


def open_songs_only(a):
    """難易度を決めない課題曲リストを開く"""
    with a.serve.STORE.tx() as t:
        t.conn.execute("DELETE FROM sqlite_sequence WHERE name LIKE 'practice%'")
    song_list(a)
    a.open('recommend')
    a.click_sel('.practiceTabs .presetTab', index=0)
    a.until("!!document.querySelector('.prNow .recItem')")


def open_unranked(a):
    """ランク外の曲のある課題曲リストを開いて、1曲目を開く"""
    with a.serve.STORE.tx() as t:
        t.conn.execute("DELETE FROM sqlite_sequence WHERE name LIKE 'practice%'")
    unranked_list(a)
    a.open('recommend')
    a.click_sel('.practiceTabs .presetTab', index=0)
    a.click_sel('.prNow .recRow:not(.head) .songName', index=0)
    a.until("!!document.querySelector('.prNow .replayLine') && !document.querySelector('.rpTo[data-state=wait]')")


def archive_presets(a, _mp=None):
    """セットを2つ足して（長い名前も）、1つは出力してから両方アーカイブする（p1 が開く。アーカイブした時刻は決まった値＝写真が変わらないように）"""
    pid = add_presets(a)
    a.serve._api_export({'preset': pid})
    for i, p in enumerate(a.serve.SETTINGS.presets(brief=True)[1:]):
        a.serve.SETTINGS.archive_preset(p['id'], 1795000000 + i)


def add_diff_sets(a, _mp=None):
    """難しさ違いのセットを3つ（着実・標準・チャレンジング・5曲ずつ）作る。着実のセットが開く"""
    return a.serve._api_presets_difficulty_set({'copyFrom': 'p1', 'levels': ['steady', 'standard', 'challenge'], 'size': 5})['ids']


def sim_groups(a, _mp=None):
    """似ている人の計算の設定が違うセット: 長い名前のセット2つは p1 を写したまま（p1 と1つのまとまり）、ワンセイバーだけ
    共通曲の最低数を変える（別のまとまり）。p1 が開く"""
    s = a.serve.SETTINGS
    s.add_preset('とても長いセットの名前_ABCDEFGHIJKLMNOP', copy_from='p1')
    s.add_preset('もう1つ長いセットの名前_QRSTUVWXYZ', copy_from='p1')
    s.update({'min_overlap': 6}, preset=s.add_preset('ワンセイバー', copy_from='p1'))


def fake_updater(a, mp):
    """新しい版がある更新のふり"""
    import types
    mp.setattr(a.serve, 'UPDATER', types.SimpleNamespace(just_updated=None, check=lambda: {
        'current': 'v0.1.0', 'latest': 'v0.3.0', 'newer': True, 'size': 42 * 1048576, 'auto': 'ok',
        'notes': [{'version': 'v0.3.0', 'ja': ['新しい機能', '直したこと'], 'en': []}, {'version': 'v0.2.0', 'ja': ['その前の機能'], 'en': []}]}))


def add_custom(a, _mp=None):
    """どの段階とも合わないセット（未プレイの pass の上限は95%点・挑戦枠 1）を写して作って開く（p1 の値は変えない）"""
    pid = a.serve.SETTINGS.add_preset('カスタムの例', copy_from='p1')
    a.serve.SETTINGS.update({'unplayed_pass_cap': 'p95', 'challenge_max': 1}, preset=pid)
    a.serve.SETTINGS.update({'active_preset': pid})
    return pid


def bs_candidates(a, mp):
    """出力先の候補を作り物に（場所は毎回同じ所＝写真が変わらないように）"""
    base = vislib.OUT / '_bs'
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    fake_installs(a.serve, base, mp)


def ss_set(a, _mp=None):
    """ScoreSaber のプレイヤーを入れ、p1 を写した ScoreSaber のセット（名前「ScoreSaber」）を足して開く（BL と SS の印のタブ）"""
    a.serve.SETTINGS.update({'ss_player_id': a.ss_id})
    return a.serve._api_presets_add({'name': 'ScoreSaber', 'copyFrom': 'p1', 'source': 'ss'})['id']


def both_set(a, _mp=None):
    """ScoreSaber のプレイヤーを入れ、p1 を写した BL＋SS のセット（名前「両方」）を足して開く"""
    a.serve.SETTINGS.update({'ss_player_id': a.ss_id})
    return a.serve._api_presets_add({'name': '両方', 'copyFrom': 'p1', 'source': 'both'})['id']


def ss_home(a, _mp=None):
    """ホームを ScoreSaber の表示にする: ScoreSaber のセットを2つ（長い名前も）足して出力し（振り返りのタブ）、目標の国内順位を
    作り物の ScoreSaber にいる順位（10位）にする（tests/e2e/test_screens.py の ss_home と同じ）"""
    sid = ss_set(a)
    sid2 = a.serve._api_presets_add({'name': 'SS とても長いセットの名前_ABCDEFGHIJKL', 'copyFrom': sid})['id']
    for p in (sid, sid2):
        a.serve._api_export_file({'preset': p})
    a.serve.SETTINGS.update({'home_source': 'ss', 'ss_target_country_rank': 10})


def ss_search(a, mp):
    """設定の「ScoreSaber のプレイヤー」で「Player 1」を探した所（作り物の ScoreSaber。候補が10人）"""
    from core.fetch import scoresaber as ssapi
    from core.fetch.scoresaber import SSClient
    from fakess import FakeSS
    fss = FakeSS()
    mp.setattr(ssapi, 'INTERVAL', 0)
    mp.setattr(a.serve.ssapi, 'SSClient', lambda ua: SSClient(ua, opener=fss))
    a.js("(()=>{const q=document.querySelector('.ssBox input[placeholder]:not([inputmode])'); q.value='Player 1'; return true;})()")
    a.click_sel('.ssBox .ssSearch')
    a.until("document.querySelectorAll('.ssResults .result').length===10")
    a.js("document.querySelector('.row[data-key=ss_player_id]').scrollIntoView(); true")


def fake_ss_find(a, mp):
    """ScoreSaber の検索を作り物の ScoreSaber に向ける（ネットに出ない）"""
    from core.fetch import scoresaber as ssapi
    from core.fetch.scoresaber import SSClient
    from fakess import FakeSS
    fss = FakeSS()
    mp.setattr(ssapi, 'INTERVAL', 0)
    mp.setattr(a.serve.ssapi, 'SSClient', lambda ua: SSClient(ua, opener=fss))


def ss_wizard(a, mp):
    """ホームの「ScoreSaber も使う」から ScoreSaber の準備を開き、「BeatLeader の自分から探す」を押した所（候補が1人）"""
    fake_ss_find(a, mp)
    a.open('home')
    a.click_sel('#main .ssStart')
    a.until("!!document.querySelector('.ssDlg')")
    a.click_sel('.ssDlg .ssFindMe')
    a.until("document.querySelectorAll('.ssDlg .result').length>0")


def ss_fetching(a, mp):
    """ScoreSaber の準備の途中で「続ける」を押し、まだ取っていないので取得している所（BeatLeader と ScoreSaber の進み具合）"""
    refreshing(a, mp)
    mp.setattr(a.serve, 'ss_last_run_at', lambda pid: None)
    a.serve.SETTINGS.update({'ss_player_id': a.ss_id, 'ss_target_country_rank': 10})
    a.serve.STORE.set_meta('ss_setup_pending', 1)
    a.open('home')
    a.click_sel('#main .ssStart[data-state=resume]')
    a.until("document.querySelectorAll('.ssDlg .refMeter.both .stripBar').length===2")


def ss_ready(a, _mp=None):
    """ScoreSaber の準備の途中（作り物の ScoreSaber の自分を選んだ。データは取得済み）で「続ける」を押し、3つのリストができた所"""
    a.serve.SETTINGS.update({'ss_player_id': a.ss_id, 'ss_target_country_rank': 10})
    a.serve.STORE.set_meta('ss_setup_pending', 1)
    a.open('home')
    a.click_sel('#main .ssStart[data-state=resume]')
    a.until("document.querySelectorAll('.ssDlg .setupSet').length===3", timeout=20)


def refreshing(a, mp, ss=True):
    """取得の途中（いつも同じ進み具合。ss は ScoreSaber も並べて取っているか）"""
    import types
    p = {'running': True, 'blRunning': True, 'phase': 'pool', 'done': 12, 'total': 50, 'error': None, 'warnings': [], 'cancelled': False,
         'ss': {'phase': 'ssMaps', 'done': 40, 'total': 63, 'skipped': 0} if ss else None}
    mp.setattr(a.serve, 'REFRESHER', types.SimpleNamespace(start=lambda: p, progress=lambda: p, cancel=lambda: p))


TITLES = {'home': 'ホーム', 'recommend': 'プレイリスト', 'similar': '似ている人', 'settings': '設定', 'guide': '使い方'}

SHOTS = [Shot(f'{s}_{w}', s, w, title=f'{TITLES[s]}（幅{w}）') for s in SCREENS for w in WIDTHS] + [
    Shot('recommend_reason_1280', 'recommend', 1280, title='プレイリスト: 理由を開いた',
         prep=lambda a, mp: a.click_sel('.recList .recRow:not(.head) .songName', index=0)),
    Shot('recommend_sorted_1280', 'recommend', 1280, title='プレイリスト: 推定精度で並べ替え',
         prep=lambda a, mp: a.click_sel('.recRow.head .th', text='推定精度')),
    Shot('recommend_manual_1280', 'recommend', 1280, title='プレイリスト: 手で並べた（区分の見出しなし・「基本の並びに戻す」を押せる）',
         prep=lambda a, mp: (manual_order(a), a.open('recommend'))),
    Shot('recommend_openAll_1280', 'recommend', 1280, full=False, title='プレイリスト: 全部開いた（自己ベストの JD・RT）',
         prep=lambda a, mp: a.click_sel('button.openAll')),
    Shot('recommend_tried_1280', 'recommend', 1280, full=False, title='プレイリスト: 未クリアの曲を開いた（挑戦の回数と最後の挑戦）',
         prep=lambda a, mp: a.click_sel('.recList .recRow:has(.badge.tried) .songName')),
    Shot('recommend_pending_1280', 'recommend', 1280, full=False, title='プレイリスト: 作り直すと変わる時の知らせ',
         prep=lambda a, mp: (make_pending(a), a.open('recommend'), a.until("!!document.querySelector('.pendBar')"))),
    Shot('recommend_presets_1280', 'recommend', 1280, title='プレイリスト: セットが3つ',
         prep=lambda a, mp: (add_presets(a), a.open('recommend'))),
    Shot('recommend_addPreset_1280', 'recommend', 1280, full=False, title='プレイリスト: セットを足す小さな画面',
         prep=lambda a, mp: (a.click_sel('.presetTab.add'), a.until("!!document.querySelector('.modal')"))),
    Shot('recommend_archiveDialog_1280', 'recommend', 1280, full=False, title='プレイリスト: アーカイブの小さな画面（しまったセットが2つ）',
         prep=lambda a, mp: (archive_presets(a), a.open('recommend'), a.click_sel('.presetArc'),
                             a.until("document.querySelectorAll('.arDlg .arItem').length===2"))),
    Shot('recommend_bsdir_1280', 'recommend', 1280, full=False, title='プレイリスト: 出力先を選ぶ小さな画面',
         prep=lambda a, mp: (bs_candidates(a, mp), a.click_sel('button', text='変える'),
                             a.until("document.querySelectorAll('.bsItem').length===2"))),
    Shot('similar_pick_1280', 'similar', 1280, title='似ている人: 人を選んだ',
         prep=lambda a, mp: (a.click_sel('table.list tbody tr', index=0), a.until("document.querySelectorAll('.scrollBox tr').length>1"))),
    # 曲を押して「自分のリプレイ」の行を開いた（ScoreSaber も使う人。ボタン・残っていない・自己ベストが無い）
    Shot('home_replays_1280', 'home', 1280, title='ホーム: 曲を押して「自分のリプレイ」の行を開いた',
         prep=lambda a, mp: (fake_replays(a.serve, mp), a.serve.SETTINGS.update({'ss_player_id': a.ss_id}), a.open('home'),
                             open_songs(a, 'ul.chg li.chgImp', 2), open_songs(a, '.revTable tbody tr.rpRow', 3))),
    Shot('similar_replays_1280', 'similar', 1280, title='似ている人: 共通曲を押して「自分のリプレイ」の行を開いた',
         prep=lambda a, mp: (fake_replays(a.serve, mp), a.serve.SETTINGS.update({'ss_player_id': a.ss_id}), a.open('similar'),
                             a.click_sel('table.list tbody tr', index=0), a.until("!!document.querySelector('.simCmp tr.rpRow')"),
                             open_songs(a, '.simCmp tr.rpRow', 2))),
    Shot('similar_groups_1280', 'similar', 1280, title='似ている人: 計算の設定が違うセットがある（同じ設定のセットをまとめたタブ）',
         prep=lambda a, mp: (sim_groups(a), a.open('similar'), a.until("document.querySelectorAll('.simGroups .presetTab').length===2"))),
    Shot('settings_presets_1280', 'settings', 1280, title='設定: セットが3つ',
         prep=lambda a, mp: (add_presets(a), a.open('settings'))),
    Shot('home_presets_1280', 'home', 1280, title='ホーム: 振り返りがセットごと',
         prep=lambda a, mp: (a.serve._api_export({'preset': add_presets(a)}), a.open('home'))),
    Shot('home_rankWhy_1280', 'home', 1280, title='ホーム: 「抜かれた人」の欄の、国内順位の動きの理由',
         prep=lambda a, mp: (fake_rank_why(a.serve, mp, **ABOVE), a.open('home'))),
    Shot('recommend_diffSets_1280', 'recommend', 1280, title='プレイリスト: 難しさ違いのセットが3つ（着実を開いた）',
         prep=lambda a, mp: (add_diff_sets(a), a.open('recommend'))),
    Shot('recommend_custom_1280', 'recommend', 1280, title='プレイリスト: 難しさがカスタム（pass の上限は95%点）',
         prep=lambda a, mp: (add_custom(a), a.open('recommend'))),
    Shot('recommend_diffDialog_1280', 'recommend', 1280, full=False, title='プレイリスト: 難しさ違いのセットを作る小さな画面',
         prep=lambda a, mp: (a.click_sel('.diffSetBtn'), a.until("!!document.querySelector('.modal .dsLevel')"))),
    Shot('settings_diffSets_1280', 'settings', 1280, title='設定: 難しさ違いのセットが3つ（難しさの行）',
         prep=lambda a, mp: (add_diff_sets(a), a.open('settings'))),
    Shot('recommend_rebuildDialog_1280', 'recommend', 1280, full=False, title='プレイリスト: 組のセットを作り直す小さな画面（組全部か、このセットだけか）',
         prep=lambda a, mp: (add_diff_sets(a), a.open('recommend'), a.click_sel('.groupBtn'),
                             a.until("!!document.querySelector('.modal .rbChoice')"))),
    Shot('recommend_coverDialog_1280', 'recommend', 1280, full=False, title='プレイリスト: プレイリストの画像を選ぶ小さな画面（青を選んだ）',
         prep=lambda a, mp: (a.serve._api_cover_preset({'preset': 'p1', 'name': 'blue'}), a.open('recommend'),
                             a.click_sel('.recSum .coverBtn'),
                             a.until("document.querySelectorAll('.coverDlg .coverTile.on[data-cover=blue]').length===1"
                                     " && [...document.querySelectorAll('.coverDlg img')].every(i=>i.complete&&i.naturalWidth>0)"))),
    Shot('home_setupPlayer_1280', 'home', 1280, full=False, title='初回の準備: プレイヤーを選ぶ',
         prep=lambda a, mp: (a.serve.SETTINGS.update({'player_id': ''}), a.open('home'), a.until("!!document.getElementById('setupQuery')"))),
    Shot('home_setupReady_1280', 'home', 1280, full=False, title='初回の準備: 3つのリストができた',
         prep=lambda a, mp: (add_diff_sets(a), a.serve.STORE.set_meta('setup_pending', 1), a.open('home'),
                             a.until("document.querySelectorAll('.setupSet').length>=3", timeout=20))),
    Shot('home_statsPrivate_1280', 'home', 1280, full=False, title='ホーム: 統計が非公開の知らせ',
         prep=lambda a, mp: (a.serve.STORE.set_meta('stats_public', 0), a.open('home'), a.until("!!document.querySelector('.statsNotice')"))),
    Shot('home_statsDialog_1280', 'home', 1280, full=False, title='統計を公開にする案内',
         prep=lambda a, mp: (a.serve.STORE.set_meta('stats_public', 0), a.open('home'), a.click_sel('.statsHow'), a.until("!!document.querySelector('.statsDlg')"))),
    Shot('settings_updatePrompt_1280', 'settings', 1280, full=False, title='新しい版の知らせ',
         prep=lambda a, mp: (fake_updater(a, mp), a.click_sel('.updCheck'), a.until("!!document.querySelector('.updDlg .updNotes')"))),
    # ScoreSaber（段階 2）
    Shot('recommend_ssSet_1280', 'recommend', 1280, title='プレイリスト: ScoreSaber のセット（BL・SS の印のタブ・[SS] の名前）',
         prep=lambda a, mp: (ss_set(a), a.open('recommend'), a.until("document.querySelectorAll('.presetTab .srcMark').length===2"))),
    Shot('recommend_ssReason_1280', 'recommend', 1280, full=False, title='プレイリスト: ScoreSaber のセットの曲を開いた（JD・BL の評価なし・ScoreSaber のページ）',
         prep=lambda a, mp: (ss_set(a), a.open('recommend'), a.click_sel('.recList .recRow:has(.badge.played) .songName'),
                             a.until("!!document.querySelector('.reasons .ssLb')"))),
    Shot('recommend_bothSet_1280', 'recommend', 1280, title='プレイリスト: BL＋SS のセット（★・総PP・国内順位とまとめが BL と SS の2つ）',
         prep=lambda a, mp: (both_set(a), a.open('recommend'), a.until("document.querySelectorAll('.sumBoth .sumSide').length===2"))),
    Shot('recommend_bothReason_1280', 'recommend', 1280, full=False, title='プレイリスト: BL＋SS のセットの曲を開いた（ScoreSaber の分の説明）',
         prep=lambda a, mp: (both_set(a), a.open('recommend'), a.click_sel('.recList .recRow:has(.badge.played) .songName'),
                             a.until("!!document.querySelector('.reasons .ssWhy')"))),
    Shot('settings_bothSet_1280', 'settings', 1280, title='設定: BL＋SS のセット（取り先の欄の3つ目・[BL+SS] の名前）',
         prep=lambda a, mp: (both_set(a), a.open('settings'))),
    Shot('recommend_addPresetSs_1280', 'recommend', 1280, full=False, title='プレイリスト: セットを足す小さな画面（データの取り先を選べる）',
         prep=lambda a, mp: (a.serve.SETTINGS.update({'ss_player_id': a.ss_id}), a.open('recommend'), a.click_sel('.presetTab.add'),
                             a.until("!!document.querySelector('.modal .srcChoice')"))),
    Shot('settings_ssPlayer_1280', 'settings', 1280, full=False, title='設定: ScoreSaber のプレイヤーを名前で探した',
         prep=lambda a, mp: ss_search(a, mp)),
    Shot('settings_ssSet_1280', 'settings', 1280, title='設定: ScoreSaber のセット（取り先の欄・隠した項目・[SS] の名前）',
         prep=lambda a, mp: (ss_set(a), a.open('settings'))),
    # ScoreSaber（段階 3）
    Shot('home_ss_1280', 'home', 1280, title='ホーム: ScoreSaber の表示（上の切り替え・SS の印の振り返りのタブ・伸ばした曲と抜いた人）',
         prep=lambda a, mp: (ss_home(a), a.open('home'), a.until("!!document.querySelector('.homeSrc .presetTab.on[data-source=ss]')"))),
    Shot('home_ssBlView_1280', 'home', 1280, full=False, title='ホーム: ScoreSaber のプレイヤーがある人の BeatLeader の表示（上の切り替え・「· BeatLeader」）',
         prep=lambda a, mp: (a.serve.SETTINGS.update({'ss_player_id': a.ss_id}), a.open('home'),
                             a.until("!!document.querySelector('.homeSrc .presetTab.on[data-source=bl]')"))),
    Shot('similar_ssSet_1280', 'similar', 1280, title='似ている人: ScoreSaber のセット（BL・SS の印のタブ・PP の内訳の列なし）',
         prep=lambda a, mp: (ss_set(a), a.open('similar'), a.until("document.querySelectorAll('.simGroups .presetTab .srcMark').length===2"))),
    # ScoreSaber の準備（sssetup.js）
    Shot('home_ssAsk_1280', 'home', 1280, full=False, title='ScoreSaber の準備: 起動した時に1回だけ聞く「ScoreSaber も使いますか？」',
         prep=lambda a, mp: (a.serve.STORE.set_meta('ss_offer', None), a.open('home'), a.until("!!document.querySelector('.ssAskDlg')"))),
    Shot('home_ssWizard_1280', 'home', 1280, full=False, title='ScoreSaber の準備: ScoreSaber のプレイヤーを選ぶ（BeatLeader の自分から探した）',
         prep=ss_wizard),
    Shot('home_ssReady_1280', 'home', 1280, full=False, title='ScoreSaber の準備: ScoreSaber の3つのリストができた',
         prep=ss_ready),
    # 取得の途中: 上の帯（BeatLeader だけ・ScoreSaber も並べて取っている）と ScoreSaber の準備の進み具合
    Shot('home_refreshBl_1280', 'home', 1280, full=False, title='取得の途中の上の帯（BeatLeader だけ）',
         prep=lambda a, mp: (refreshing(a, mp, ss=False), a.click_sel('#refreshBtn'), a.until("!!document.querySelector('#strip.on .refMeter')"))),
    Shot('home_refreshBoth_1280', 'home', 1280, full=False, title='取得の途中の上の帯（BeatLeader と ScoreSaber）',
         prep=lambda a, mp: (refreshing(a, mp), a.click_sel('#refreshBtn'), a.until("!!document.querySelector('#strip.on .refMeter.both')"))),
    # 手元にある曲の音（v2.1.0）: 画像の ▶ と、曲を鳴らす下の操作の帯（止めて位置を決めた所）
    Shot('recommend_player_1280', 'recommend', 1280, full=False, title='プレイリスト: 手元にある曲の ▶ と、鳴らしている曲の操作の帯',
         prep=lambda a, mp: (put_songs(a, first_songs(a)), a.open('recommend'), press_play(a, '#main'), pause_at(a, 20))),
    Shot('home_ssFetch_1280', 'home', 1280, full=False, title='ScoreSaber の準備: 取得の途中（BeatLeader と ScoreSaber の進み具合）',
         prep=ss_fetching),
    # 課題曲リスト（v2.1.0）: 開いた所（1曲を開いて「自分のリプレイ」の行）・曲を押して「課題曲に入れる」を開いた所
    Shot('recommend_practice_1280', 'recommend', 1280, title='プレイリスト: 課題曲リスト（今回のプレイリスト・集めた曲・選び方）',
         prep=lambda a, mp: (fake_replays(a.serve, mp), practice_list(a), a.click_sel('.prNow .recRow:not(.head) .songName', index=1),
                             a.until("!!document.querySelector('.prNow .replayLine') && !document.querySelector('.rpTo[data-state=wait]')"))),
    Shot('recommend_practiceAdd_1280', 'recommend', 1280, full=False, title='プレイリスト: 「課題曲に入れる」の送り先を選ぶ小さな画面',
         prep=lambda a, mp: (practice_list(a, tab=False), a.click_sel('.recList .recRow:not(.head) .songName', index=0), a.click_sel('.prAdd'),
                             a.until("document.querySelectorAll('.prDest .prDests li').length===2"))),
    # 曲を集める小さな画面（ゲームのプレイリストの一覧・絞った結果・探した結果）と、ランク外の曲のあるリスト
    Shot('recommend_practiceImport_1280', 'recommend', 1280, full=False, title='課題曲リスト: ゲームのプレイリストの一覧',
         prep=lambda a, mp: (practice_files(a), practice_list(a), collect(a, '.prFromFile', "document.querySelectorAll('.prFile').length===5"))),
    Shot('recommend_practiceImportPick_1280', 'recommend', 1280, full=False, title='課題曲リスト: ゲームのプレイリストから取り込む曲を絞った（ランク外の曲も）',
         prep=lambda a, mp: (practice_files(a), fake_beatsaver(a.serve, mp, practice_saver()), practice_list(a),
                             collect(a, '.prFromFile', "!!document.querySelector('.prFile')"), a.click_sel('.prFile', text='ランク外の曲が多い'),
                             a.until("!!document.querySelector('.prPut')"))),
    Shot('recommend_practiceFind_1280', 'recommend', 1280, full=False, title='課題曲リスト: マッパー・曲名で探した',
         prep=lambda a, mp: (practice_list(a), collect(a, '.prFind', "!!document.querySelector('.prQuery')"),
                             a.js("document.querySelector('.prQuery').value='song lb01'; true"), a.click_sel('.prGo'),
                             a.until("document.querySelectorAll('.prPickSong').length>5"))),
    Shot('recommend_practiceUnranked_1280', 'recommend', 1280, title='課題曲リスト: ランク外の曲（聞いた記録・作った後に伸ばした印）',
         prep=lambda a, mp: (fake_replays(a.serve, mp), open_unranked(a))),
    # 難易度を決めない（曲だけの）リスト: 開いた所・取り込む曲を絞る所
    Shot('recommend_practiceSongs_1280', 'recommend', 1280, title='課題曲リスト: 難易度を決めない（曲だけの）リスト',
         prep=lambda a, mp: (fake_replays(a.serve, mp), open_songs_only(a), a.click_sel('.prNow .recRow:not(.head) .songName', index=0),
                             a.until("!!document.querySelector('.prNow .replayLine') && !document.querySelector('.rpTo[data-state=wait]')"))),
    Shot('recommend_practiceSongsImport_1280', 'recommend', 1280, full=False, title='課題曲リスト: 難易度を決めないリストに、ゲームのプレイリストから取り込む曲を絞った',
         prep=lambda a, mp: (practice_files(a), fake_beatsaver(a.serve, mp, practice_saver()), open_songs_only(a),
                             collect(a, '.prFromFile', "!!document.querySelector('.prFile')"), a.click_sel('.prFile', text='ランク外の曲が多い'),
                             a.until("!!document.querySelector('.prPut')"))),
    # 表示言語（2026-12-13）: 言語パックの小さな画面（置いたパック ko＝訳が少しと使えない訳）と、英語の画面
    Shot('settings_langPack_1280', 'settings', 1280, full=False, title='設定: 言語パックの小さな画面（日本語・English・置いたパック）',
         prep=lambda a, mp: (lang_pack(a), a.open('settings'), a.click_sel('#langPackBtn'),
                             a.until("document.querySelectorAll('.lpDlg .lpList tr[data-code]').length===3"))),
] + [Shot(f'{s}_en_1280', s, 1280, title=f'{TITLES[s]}（英語・幅1280）', prep=lambda a, mp, s=s: (a.serve.SETTINGS.update({'lang': 'en'}), a.open(s)))
     for s in ('home', 'recommend', 'settings')] + [Shot(f'{s}_x145_960', s, 960, scale=145, title=f'{TITLES[s]}（文字 最大・幅960）') for s in SCREENS]


def lang_pack(a):
    """利用者の言語パックのフォルダ（書き込み先の config/lang/）に作り物の言語パック ko.json を置く（訳は 2 つ・使えない訳が 1 つ。
    撮る前の reset が消す）"""
    import json, os
    d = a.serve.LANGS.user_dir
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'ko.json'), 'w', encoding='utf-8') as f:
        json.dump({'lang.name': '한국어 (테스트)', 'lang.author': 'Tester', 'lang.for': 'v2.0.0',
                   'nav.home': '홈', 'nav.settings': '설정', 'nav.guide': '<b>x</b>'}, f, ensure_ascii=False)
