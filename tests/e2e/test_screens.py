# 画面の崩れ（はみ出し・文字の切れ・重なり・null 等の表示）と JS のエラーを、全画面 × 幅で確かめる。撮った画像は test-out/screens/。
# 新しい画面・ダイアログ・開いた状態を足したら STATES に1つ足す。崩れの見つけ方は tools/cdp.py の LAYOUT_JS
import pytest

from conftest import OUT, SCREENS, WIDTHS, FakeRefresher, FakeUpdater, fake_players, fake_replays, many_improved, many_passed, since_export
from fakebeatsaver import fake_beatsaver
from fakesongs import first_songs, pause_at, press_play, put_songs
from fakebs import fake_installs
from fakerankwhy import ALL, fake_rank_why
from practicedata import practice_files, practice_saver, song_list, unranked_list

# 開いた後の状態（画面, 名前, 準備の JS / 関数）

def press_add(a):
    """「課題曲に入れる」を押す。隣の「自分のリプレイ」の答え（見えたら聞く）が届くと横に動くので、見える所に出して、届いてから押す"""
    a.until("(()=>{const b=document.querySelector('.prAdd'); if(b) b.scrollIntoView({block:'center'}); return !!b && !document.querySelector('.rpTo[data-state=wait]');})()",
            what='自分のリプレイの答え')
    a.click_sel('.prAdd')


STATES = [
    ('recommend', 'reason', lambda a: a.click_sel('.recList .recRow:not(.head) .songName', index=0)),
    ('recommend', 'sorted', lambda a: a.click_sel('.recRow.head .th', text='推定精度')),
    # 手で並べた（区分の見出しは出さず「基本の並びに戻す」を押せる）。理由を開いた行（持ち手が開いた欄の分まで伸びる）と、
    # ドラッグ中（つかんだ行は薄く、落とす位置に線）
    ('recommend', 'manual', lambda a: (manual_order(a), a.open('recommend'),
                                       a.click_sel('.recList .recRow:not(.head) .songName', index=1), drag_over(a))),
    ('recommend', 'openAll', lambda a: a.click_sel('button.openAll')),
    # 挑戦したがクリアしていない曲（未クリアの印）を開いた: 挑戦の回数と最後の挑戦
    ('recommend', 'tried', lambda a: (show_unplayed(a), a.click_sel('.recList .recRow:has(.badge.tried) .songName'))),
    # データが変わって、作り直すとリストが変わる時の知らせ（入る・外れる曲。長い曲名も）
    ('recommend', 'pending', lambda a: (make_pending(a), a.open('recommend'), a.until("!!document.querySelector('.pendBar')"))),
    # ★の範囲を入れた: 条件の欄に下限・上限と、範囲の外で外した曲の数・値を選ぶ参考（最近クリアした曲の★）
    ('recommend', 'starRange', lambda a: (star_range(a), a.open('recommend'),
                                          a.until("!!document.querySelector('.condItem[data-key=star_min] .condHint')"))),
    ('recommend', 'bsdir', lambda a: (a.click_sel('button', text='変える'), a.until("!!document.querySelector('.bsItem, .bsList p')"))),
    # 手元にある曲の音（player.js）: 画像の ▶ と、鳴らしている曲の操作の帯（長い曲名）・帯が出たまま小さな画面（▶ のある行）を開いて、下の知らせも出ている
    ('recommend', 'player', lambda a: (put_songs(a, first_songs(a)), a.open('recommend'), press_play(a, '#main'), pause_at(a, 20))),
    ('recommend', 'playerDialog', lambda a: (put_songs(a, first_songs(a)), practice_list(a), open_practice(a, 1), press_player_dialog(a))),
    ('similar', 'pick', lambda a: (a.click_sel('table.list tbody tr', index=0), a.until("document.querySelectorAll('.scrollBox tr').length>1"))),
    # セットが3つ（長い名前も）: おすすめのタブ・全部書き込むボタン、似ている人の画面（計算の設定が同じなのでタブは出ない）、
    # 設定のセットの部分、ホームの振り返りのタブ
    ('recommend', 'presets', lambda a: (add_presets(a), a.open('recommend'))),
    ('recommend', 'addPreset', lambda a: (a.click_sel('.presetTab.add'), a.until("!!document.querySelector('.modal')"))),
    # アーカイブの小さな画面（アーカイブしたセットが2つ。長い名前・最後の出力の日も）。タブの並びの「アーカイブ」に数
    ('recommend', 'archiveDialog', lambda a: (archive_presets(a), a.open('recommend'), a.click_sel('.presetArc'),
                                              a.until("document.querySelectorAll('.arDlg .arItem').length===2"))),
    ('similar', 'presets', lambda a: (add_presets(a), a.open('similar'))),
    # 似ている人の計算の設定が違うセットがある: まとまりのタブ（長い名前をつないで「…」で切ったタブも）
    ('similar', 'groups', lambda a: (sim_groups(a), a.open('similar'), a.until("document.querySelectorAll('.simGroups .presetTab').length===2"))),
    ('settings', 'presets', lambda a: (add_presets(a), a.open('settings'),
                                       a.js("document.getElementById('setPreset').scrollIntoView(); true"))),
    ('home', 'presets', lambda a: (a.serve._api_export({'preset': add_presets(a)}), a.open('home'))),
    # 抜かれた人が多い（25人。枠の中でスクロール）・抜いた人は9人。見出しの人数
    ('home', 'manyPassed', lambda a: a.open('home')),
    # 「抜かれた人」の欄の、国内順位の動きの理由（長い名前・全部の文）: 一覧に人がいない時（「ありません」の代わり）といる時（一覧の上）
    ('home', 'rankWhy', lambda a: (a.open('home'), a.until("document.querySelectorAll('.rankWhy > p').length===3"))),
    ('home', 'rankWhyList', lambda a: (a.open('home'), a.until("!!document.querySelector('.rankWhy + ul.chg')"))),
    # 伸ばした曲が12曲（長い曲名・モード・印・前 → 今の精度など。枠は10曲が入る高さ）・抜かれた人も多い。狭い時は曲の PP を下の段に
    ('home', 'manyImproved', lambda a: a.open('home')),
    # 上と同じ曲・人で、伸ばした曲の列の幅を決めた（400px。残りを抜いた人・抜かれた人で分ける。狭い時は入る幅まで縮める・1列でも 400px）
    ('home', 'chgWidth', lambda a: (a.serve.SETTINGS.update({'home_improved_width': 400}), a.open('home'),
                                    a.until("document.querySelector('.chgGrid').classList.contains('fixedW')"))),
    # 曲を押して「自分のリプレイ」の行を開いた（ScoreSaber も使う人。replays.js）: 伸ばした曲が12曲の1・2・12曲目（2曲目からは DB に無い曲
    # ＝確かめられなかった）・前回のプレイリストの結果の表の3行。プレイリストの画面（プレイ済み・未プレイ）と、似ている人の共通曲の表も
    ('home', 'replays', lambda a: (ss_player(a), a.open('home'), open_songs(a, 'ul.chg li.chgImp', [0, 1, 11]),
                                   open_songs(a, '.revTable tbody tr.rpRow', [0, 1, 2]), replays_ready(a, 6))),
    ('recommend', 'replays', lambda a: (ss_player(a), a.open('recommend'), a.click_sel('.recList .recRow:has(.badge.played) .songName'),
                                        a.click_sel('.recList .recRow:has(.badge.unplayed) .songName'), replays_ready(a, 2))),
    ('similar', 'replays', lambda a: (ss_player(a), a.open('similar'), a.click_sel('table.list tbody tr', index=0),
                                      a.until("!!document.querySelector('.simCmp tr.rpRow')"), open_songs(a, '.simCmp tr.rpRow', [0, 2]),
                                      replays_ready(a, 2))),
    # 前回の出力から（上下の人の表の2段の見出しと2列・タイルの2行目・プロフィールのカードの差）
    ('home', 'sinceExport', lambda a: (since_export(a.serve), a.open('home'))),
    # プロフィールのカードにアバターが来た（API の data: URL。setup_fakes が差し替える）
    ('home', 'avatar', lambda a: (since_export(a.serve), a.open('home'), a.until("!!document.querySelector('.profAvatar.has')"))),
    # セットのタブをドラッグしている所（つかんだタブは薄く、落とす位置に線）
    ('recommend', 'tabDrag', lambda a: (add_presets(a), a.open('recommend'), tab_drag_over(a))),
    # 難しさ: 難しさ違いのセットが3つ（着実を開く。スライダーに印・pass の上限・ほかのセットと同じ曲を外した数）、
    # カスタム（個別に変えた。pass の上限は95%点）、難しさ違いのセットを作る小さな画面、設定画面の難しさの行
    ('recommend', 'diffSets', lambda a: (add_diff_sets(a), a.open('recommend'))),
    ('recommend', 'custom', lambda a: (add_custom(a), a.open('recommend'))),
    ('recommend', 'diffDialog', lambda a: (a.click_sel('.diffSetBtn'), a.until("!!document.querySelector('.modal .dsLevel')"))),
    ('settings', 'diffSets', lambda a: (add_diff_sets(a), a.open('settings'),
                                        a.js("document.getElementById('grp_list').scrollIntoView(); true"))),
    # 組のセット（着実）で「組を交互に選び直す」を押した小さな画面（組全部か、このセットだけかを選ぶ）
    ('recommend', 'rebuildDialog', lambda a: (add_diff_sets(a), a.open('recommend'), a.click_sel('.groupBtn'),
                                              a.until("!!document.querySelector('.modal .rbChoice')"))),
    # タブの並びの右のボタンが全部出ている（難しさ違いのセットを作る・組を交互に選び直す・全部のセットを作り直す・書き込む・ワンクリックで入れる）と、
    # 「全部のセットを作り直す」を押して待っている間（ボタンの字が変わり、どれも押せない）
    ('recommend', 'allButtons', lambda a: (all_buttons(a), a.open('recommend'), a.until("document.querySelectorAll('.presetExtra button').length===5"))),
    ('recommend', 'rebuildingAll', lambda a: (all_buttons(a), a.open('recommend'), a.click_sel('.rebuildAll'),
                                              a.until("document.querySelectorAll('.presetExtra button:disabled').length===5"))),
    # プレイリストの画像を選ぶ小さな画面（まとめの欄の画像を押す。cover.js）。読み込んだ画像を使っている時（そのタイルにも印）と、
    # 設定画面の「画像を選ぶ…」から開いた時
    ('recommend', 'coverDialog', lambda a: (a.click_sel('.recSum .coverBtn'),
                                            a.until("document.querySelectorAll('.coverDlg .coverTile').length===12"))),
    ('recommend', 'coverCustom', lambda a: (custom_cover(a), a.open('recommend'), a.click_sel('.recSum .coverBtn'),
                                            a.until("!!document.querySelector('.coverDlg .coverCustom .coverTile.on')"))),
    ('settings', 'coverDialog', lambda a: (a.click_sel('.coverCtl .coverPick'),
                                           a.until("document.querySelectorAll('.coverDlg .coverTile').length===12"))),
    # 取得の途中の上の帯: BeatLeader と ScoreSaber を並べて取っている（2段）・BeatLeader だけ（1段）
    ('home', 'refreshBoth', lambda a: (a.click_sel('#refreshBtn'), a.until("document.querySelectorAll('#strip .refMeter.both .stripBar').length===2"))),
    ('home', 'refreshBl', lambda a: (a.click_sel('#refreshBtn'), a.until("document.getElementById('strip').innerText.includes('比較対象のスコア')"))),
    # 初回の準備の小さな画面: 見つかった人（長い名前）・取得の途中（比較対象の人数）・できた3つのリスト
    ('home', 'setupPlayer', lambda a: setup_player(a)),
    ('home', 'setupFetch', lambda a: (a.serve.SETTINGS.update({'player_id': a.self_id}), a.serve.STORE.set_meta('setup_pending', 1), a.open('home'),
                                      a.until("document.querySelector('.setupDlg').innerText.includes('比較対象のスコア')"))),
    ('home', 'setupReady', lambda a: (add_diff_sets(a), a.serve.STORE.set_meta('setup_pending', 1), a.open('home'),
                                      a.until("document.querySelectorAll('.setupSet').length>=3", timeout=20))),
    ('home', 'noPlayer', lambda a: (a.serve.SETTINGS.update({'player_id': ''}), a.open('home'), a.until("!!document.querySelector('.setupDlg')"),
                                    a.click_sel('.setupDlg button', text='あとで'), a.until("!document.querySelector('.setupDlg')"))),
    # 似ている人が足りない人: まとめの欄の「目安です」・★の一番上より上で外した数
    ('recommend', 'fewSimilar', lambda a: (few_similar(a), a.open('recommend'), a.until("!!document.querySelector('.recRough')"))),
    # 統計が非公開: ホームの知らせ・案内の小さな画面・初回の準備の案内・プレイリストを作った後の警告（作り直した知らせのトーストも出ている）
    ('recommend', 'statsWarn', lambda a: (a.serve.STORE.set_meta('stats_public', 0), make_pending(a), a.open('recommend'), a.click_sel('.pendBar > button'),
                                          a.until("!!document.querySelector('.statsDlg') && document.querySelector('#toast').classList.contains('show')"))),
    ('home', 'statsPrivate', lambda a: (a.serve.STORE.set_meta('stats_public', 0), a.open('home'), a.until("!!document.querySelector('.statsNotice')"))),
    ('home', 'statsDialog', lambda a: (a.serve.STORE.set_meta('stats_public', 0), a.open('home'), a.click_sel('.statsHow'),
                                       a.until("!!document.querySelector('.statsDlg')"))),
    ('home', 'setupStats', lambda a: setup_stats(a)),
    # 設定の一番下の全曲データの欄（警告つきの更新のボタン）
    ('settings', 'mapsCard', lambda a: (a.serve.STORE.set_meta('maps_fetched_at', 1760000000), a.serve.STORE.set_meta('maps_checked_at', 1760000000),
                                        a.serve.STORE.set_meta('song_details_as_of', 1760000000), a.open('settings'),
                                        a.js("document.getElementById('grp_maps').scrollIntoView(); true"))),
    # 新しい版の知らせ（長い見出しも）・ダウンロードの途中
    # 言語パックの小さな画面（設定の「表示言語」の［言語パック…］。一覧に日本語・English と、置いたパック（ko。訳が少しだけ・使えない訳つき））
    ('settings', 'langPack', lambda a: (lang_pack(a), a.open('settings'), a.click_sel('#langPackBtn'),
                                        a.until("document.querySelectorAll('.lpDlg .lpList tr[data-code]').length===3"))),
    ('settings', 'reportDialog', lambda a: (a.click_sel('#grp_about .reportIssue'), a.until("!!document.querySelector('.reportDlg')"))),
    ('settings', 'updatePrompt', lambda a: (a.click_sel('.updCheck'), a.until("!!document.querySelector('.updDlg .updNotes')"))),
    ('settings', 'updateRun', lambda a: (a.click_sel('.updCheck'), a.until("!!document.querySelector('.updDlg .updNotes')"),
                                         a.click_sel('.updDlg button', text='更新する'), a.until("!!document.querySelector('.updDlg .updBar')"))),
    # ScoreSaber（段階 2）: ScoreSaber のセットを開いた（BL と SS の印のタブ・[SS] の名前・BL だけの物が無い一覧）・プレイ済みの曲を開いた
    # （JD・BeatLeader の評価が無く、ScoreSaber のページのボタン）・ScoreSaber のプレイヤーを外した後の ScoreSaber のセット（タブと案内）・
    # 取り先を選べるセットを足す小さな画面・難しさ違いのセットを作る小さな画面
    ('recommend', 'ssSet', lambda a: (ss_set(a), a.open('recommend'), a.until("document.querySelectorAll('.presetTab .srcMark').length===2"))),
    ('recommend', 'ssReason', lambda a: (ss_set(a), a.open('recommend'), a.click_sel('.recList .recRow:has(.badge.played) .songName'),
                                         a.until("!!document.querySelector('.reasons .ssLb')"))),
    ('recommend', 'ssNoPlayer', lambda a: (ss_set(a), a.serve.SETTINGS.update({'ss_player_id': ''}), a.open('recommend'),
                                           a.until("!!document.querySelector('.card.empty') && !!document.querySelector('.presetTabs')"))),
    ('recommend', 'addPresetSs', lambda a: (ss_player(a), a.open('recommend'), a.click_sel('.presetTab.add'),
                                            a.until("!!document.querySelector('.modal .srcChoice')"))),
    ('recommend', 'diffDialogSs', lambda a: (ss_set(a), a.open('recommend'), a.click_sel('.diffSetBtn'),
                                             a.until("!!document.querySelector('.modal .srcChoice')"))),
    # BL＋SS のセット（v2.2.0）: 一覧（★・総PP・国内順位が BL と SS の2行・まとめも2つ）・プレイ済みの曲を開いた（ScoreSaber の分の説明・ランキングのボタンが2つ）・
    # ScoreSaber のプレイヤーを外した後の案内・設定（取り先の欄・[BL+SS] の名前・隠す項目は無い）・ホームの ScoreSaber の表示の振り返り（BL+SS の印のタブ）
    ('recommend', 'bothSet', lambda a: (both_set(a), a.open('recommend'), a.until("document.querySelectorAll('.sumBoth .sumSide').length===2"))),
    ('recommend', 'bothReason', lambda a: (both_set(a), a.open('recommend'), a.click_sel('.recList .recRow:has(.badge.played) .songName'),
                                           a.until("!!document.querySelector('.reasons .ssWhy') && !!document.querySelector('.reasons .ssLb')"))),
    ('recommend', 'bothNoPlayer', lambda a: (both_set(a), a.serve.SETTINGS.update({'ss_player_id': ''}), a.open('recommend'),
                                             a.until("!!document.querySelector('.card.empty') && !!document.querySelector('.presetTabs')"))),
    ('settings', 'bothSet', lambda a: (both_set(a), a.open('settings'), a.js("document.getElementById('setPreset').scrollIntoView(); true"))),
    ('home', 'bothSs', lambda a: (both_home(a), a.open('home'), a.until("!!document.querySelector('.revTabs .srcMark.both')"))),
    # 設定: ScoreSaber のプレイヤーを名前で探した（候補が10人）・ScoreSaber のセット（取り先の欄・隠した項目の説明・名前の [SS]）
    ('settings', 'ssPlayer', lambda a: ss_search(a)),
    ('settings', 'ssSet', lambda a: (ss_set(a), a.open('settings'), a.js("document.getElementById('setPreset').scrollIntoView(); true"))),
    # 似ている人の画面で ScoreSaber のセットを開いた（BL と SS で別のタブ・タブに BL/SS の印。PP の内訳の列は無い）
    ('similar', 'ssSet', lambda a: (ss_set(a), a.open('similar'), a.until("document.querySelectorAll('.simGroups .presetTab .srcMark').length===2"))),
    # ホーム（段階 3）: ScoreSaber の表示（上の切り替え・振り返りのタブに SS の印・伸ばした曲と抜いた人・目標の人・「· ScoreSaber」の印）、
    # ScoreSaber のプレイヤーがあって BeatLeader の表示、ScoreSaber のデータがまだ無い時の案内
    ('home', 'ssHome', lambda a: (ss_home(a), a.open('home'), a.until("!!document.querySelector('.homeSrc .presetTab.on[data-source=ss]')"))),
    ('home', 'ssBlView', lambda a: (ss_player(a), a.open('home'), a.until("!!document.querySelector('.homeSrc .presetTab.on[data-source=bl]')"))),
    # ScoreSaber の表示に公式のアイコンが来た（切り替えとプロフィールのカードの取り先の名前の左。API のふり＝setup_fakes。中身はアプリのアイコンの PNG）
    ('home', 'ssIcons', lambda a: (ss_home(a), a.open('home'), a.until("document.querySelectorAll('.srcIcon').length===3"))),
    ('home', 'ssNoData', lambda a: (a.serve.SETTINGS.update({'ss_player_id': '123456', 'home_source': 'ss'}), a.open('home'),
                                    a.until("!!document.querySelector('.homeSrc') && !!document.querySelector('.card.empty')"))),
    # ScoreSaber の準備（sssetup.js）: 起動した時に1回だけ聞く小さな画面・ホームのボタンから開いて BeatLeader の自分から探した（候補）・
    # 設定から開いた（今のプレイヤーのまま進むボタン）・取得の途中（ホームの「続ける」から）・3つのリストができた
    ('home', 'ssAsk', lambda a: (a.serve.STORE.set_meta('ss_offer', None), a.open('home'), a.until("!!document.querySelector('.ssAskDlg')"))),
    ('home', 'ssWizard', lambda a: (a.click_sel('#main .ssStart'), a.until("!!document.querySelector('.ssDlg')"), a.click_sel('.ssDlg .ssFindMe'),
                                    a.until("document.querySelectorAll('.ssDlg .result').length>0"))),
    ('settings', 'ssWizard', lambda a: (ss_player(a), a.open('settings'), a.click_sel('.ssBox .ssWizard'),
                                        a.until("!!document.querySelector('.ssDlg .ssCurrent:not([hidden])')"))),
    ('home', 'ssWizardFetch', lambda a: (ss_resume(a), a.until("document.querySelectorAll('.ssDlg .refMeter.both .stripBar').length===2"))),
    ('home', 'ssWizardReady', lambda a: (ss_resume(a), a.until("document.querySelectorAll('.ssDlg .setupSet').length===3", timeout=20))),
    # 課題曲リスト（practice.js）: 開いた所（伸びた・初クリアなどの印・毎回必ず入れる・今回は外した曲・手元に無い曲・長い名前と曲名。1曲を開いた）・
    # 曲が無い時の案内・「課題曲に入れる」の送り先（もう入っているリスト・長い名前のリスト・新しいリスト）・移す／写す・作る・名前を変える・
    # 画像を選ぶ（紫を選んである）・ほかのセットから入れる・アーカイブ（課題曲リストの分も）・タブのドラッグ
    ('recommend', 'practice', lambda a: (practice_list(a), open_practice(a), a.click_sel('.prNow .recRow:not(.head) .songName', index=1))),
    ('recommend', 'practiceEmpty', lambda a: (practice_list(a), open_practice(a, 1), a.until("!!document.querySelector('.prGuide')"))),
    ('recommend', 'practiceAdd', lambda a: (practice_list(a), a.open('recommend'), a.click_sel('.recList .recRow:not(.head) .songName', index=0),
                                            press_add(a), a.until("document.querySelectorAll('.prDest .prDests li').length===2"))),
    ('recommend', 'practiceSend', lambda a: (practice_list(a), open_practice(a), a.click_sel('.prAll .prSend', index=0), a.until("!!document.querySelector('.prDest .prDests li')"))),
    ('recommend', 'practiceNew', lambda a: (a.click_sel('.presetTab.prNew'), a.until("!!document.querySelector('.prNewDlg')"))),
    ('recommend', 'practiceRename', lambda a: (practice_list(a), open_practice(a), a.click_sel('.prRename'), a.until("!!document.querySelector('.prRenameDlg')"))),
    ('recommend', 'practiceCover', lambda a: (practice_list(a), a.serve._api_cover_preset({'list': a.practice[0], 'name': 'purple'}), open_practice(a), a.click_sel('.prSum .coverBtn'),
                                              a.until("!!document.querySelector('.coverDlg .coverTile.on[data-cover=purple]')"))),
    ('recommend', 'practiceSets', lambda a: (practice_list(a), open_practice(a), a.click_sel('.prFromSets'),
                                             a.until("document.querySelectorAll('.prSetsDlg .prPickSong').length>5"))),
    ('recommend', 'practiceArchive', lambda a: (practice_list(a), a.serve.PRACTICE.archive(a.practice[1]), open_practice(a), a.click_sel('.presetArc'),
                                                a.until("document.querySelectorAll('.arDlg .prArchived .arItem').length===1"))),
    ('recommend', 'practiceTabs', lambda a: (practice_list(a), add_presets(a), a.serve.PRACTICE.create('3つ目'), open_practice(a), a.until("document.querySelectorAll('.presetTab').length===8"))),
    # 曲を集める（practicecollect.js）: ゲームのプレイリストの一覧（お気に入り・長い題名・下のフォルダ・blnext が書いた物・読めない物）・BeatSaver で調べている途中・
    # お気に入りから選ぶ（1曲に印）・絞った結果（ランク・ランク外・入らない曲・もう入っている曲）・BeatSaver に聞けなかった時・探した結果。ランク外の曲のあるリスト（1曲ずつ開いた）
    ('recommend', 'practiceImport', lambda a: (practice_files(a), practice_list(a), open_practice(a), a.click_sel('.prFromFile'),
                                               a.until("document.querySelectorAll('.prFile').length===5 && !!document.querySelector('.prFile.fav')"))),
    ('recommend', 'practiceImportFav', lambda a: (practice_files(a), practice_list(a), open_import(a, 'お気に入り'), a.until("!!document.querySelector('.prPut')"),
                                                  a.click_sel('.prImpDlg .prPickSong', text='指定の無い'))),
    ('recommend', 'practiceImportRun', lambda a: (practice_files(a), practice_list(a), open_import(a, 'ランク外の曲が多い'), a.until("!!document.querySelector('.prLook')"))),
    ('recommend', 'practiceImportPick', lambda a: (practice_files(a), practice_list(a), open_import(a, 'ランク外の曲が多い'), a.until("!!document.querySelector('.prPut')"))),
    ('recommend', 'practiceImportFail', lambda a: (practice_files(a), practice_list(a), open_import(a, 'ランク外の曲が多い'), a.until("!!document.querySelector('.prLeft')"))),
    ('recommend', 'practiceFind', lambda a: (practice_list(a), open_practice(a), a.click_sel('.prFind'), a.until("!!document.querySelector('.prQuery')"),
                                             a.js("document.querySelector('.prQuery').value='song'; true"), a.click_sel('.prGo'),
                                             a.until("document.querySelectorAll('.prPickSong').length>10"))),
    ('recommend', 'practiceUnranked', lambda a: (unranked_list(a), open_practice(a), [a.click_sel('.prNow .recRow:not(.head) .songName', index=i) for i in (0, 3)])),
    # 難易度を決めない（曲だけの）リスト（初めの値。practice_list の物は難易度を決めるリスト）: 開いた所（★の幅・どの難易度の値か・1曲を開いた）・曲が無い時・
    # ほかのセットから・取り込む・探す・「課題曲に入れる」・難易度を決めるリストに変えて「難易度なし」の曲が出ている所
    ('recommend', 'songs', lambda a: (song_list(a), open_practice(a), a.click_sel('.prNow .recRow:not(.head) .songName', index=0))),
    ('recommend', 'songsEmpty', lambda a: (a.serve.PRACTICE.create('空のリスト'), open_practice(a), a.until("!!document.querySelector('.prGuide')"))),
    ('recommend', 'songsSets', lambda a: (song_list(a), open_practice(a), a.click_sel('.prFromSets'), a.until("document.querySelectorAll('.prSetsDlg .prPickSong').length>5"))),
    ('recommend', 'practiceImportSongs', lambda a: (practice_files(a), song_list(a), open_import(a, 'ランク外の曲が多い'), a.until("!!document.querySelector('.prPut')"))),
    ('recommend', 'songsFind', lambda a: (song_list(a), open_practice(a), a.click_sel('.prFind'), a.until("!!document.querySelector('.prQuery')"),
                                          a.js("document.querySelector('.prQuery').value='song'; true"), a.click_sel('.prGo'),
                                          a.until("document.querySelectorAll('.prPickSong').length>10"))),
    ('recommend', 'songsAdd', lambda a: (song_list(a), practice_list(a), a.open('recommend'), a.click_sel('.recList .recRow:not(.head) .songName', index=0),
                                         press_add(a), a.until("document.querySelectorAll('.prDest .prDests li').length===3"))),
    ('recommend', 'songsNoDiff', lambda a: (a.serve.PRACTICE.save(song_list(a), {'diffs': 'one'}), open_practice(a), a.until("!!document.querySelector('.prNoDiff')"))),
    ('home', 'practiceAdd', lambda a: (a.click_sel('ul.chg li.chgImp .song', index=0), press_add(a), a.until("!!document.querySelector('.prDest')"))),
]


def practice_list(a):
    """課題曲リストを2つ作る（1つ目に曲がいろいろ・2つ目は長い名前で空）。番号は a.practice。1つ目は、1回目の取得のころに作ったことにして、その後に
    伸ばした曲・初めてクリアした曲の印を出す。毎回必ず入れる曲・今回は外した曲・手元の譜面に無い曲（第2段階のランク外の曲と同じ形）も入れ、一度出力してある"""
    import json, time
    s, p = a.serve, a.serve.PRACTICE
    t0 = int(time.time()) - 5 * 86400
    a.practice = [p.create('練習したい曲', t0), p.create('とても長い名前の課題曲リストのテスト_ABCDEFGH', t0)]
    lid = a.practice[0]
    st = s.STORE
    improved = [r['leaderboard_id'] for r in st.q('SELECT leaderboard_id FROM score_history WHERE timeset>? ORDER BY timeset', (t0,))]
    others = ['LB003', 'LB005'] + [c['leaderboard_id'] for c in s._api_recommend({})['items']]   # 長い曲名・HTML のタグに見える曲名
    for x in a.practice:
        p.save(x, {'diffs': 'one'}, t0)
    p.save(lid, {'title': 'ゲームの中のとても長い名前_ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'size': 8, 'pick': 'mix'}, t0)
    p.add(lid, [('bl', x) for x in improved + others], now=t0)
    with st.tx():
        st.conn.execute("INSERT INTO practice_songs(list_id, hash, mode, difficulty, song_name, mapper) VALUES(?,?,'Standard','Expert','手元に無い曲','Mapper')", (lid, 'ab' * 20))
    songs = p.state(lid)['songs']
    num = {x['id']: x['song'] for x in songs}
    for x in improved + ['LB003']:
        p.always(lid, num[x], True, t0)
    p.skip(lid, next(x['song'] for x in p.state(lid)['items'] if x['why'] != 'always'), t0)
    row, _, rec = p.export(lid)
    p.record(lid, rec, 'write', 'x.bplist', t0)
    p.skip(lid, next(x['song'] for x in p.state(lid)['items'] if x['why'] != 'always'), t0)
    d = json.loads(st.q1('SELECT payload FROM practice_current WHERE list_id=?', (lid,))['payload'])
    for x in d['items']:   # 作った時の自己ベスト: 伸ばした曲は今より 1.23% 低い・初めてクリアした曲は無し（その時の DB はもう無いので書き換える）
        if x['song'] == num[improved[0]]:
            x['best'] = {'bl': [x['best']['bl'][0] - 0.0123, t0 - 1]}
        elif x['song'] in [num[i] for i in improved[1:]]:
            x['best'] = {}
    with st.tx():
        st.conn.execute('UPDATE practice_current SET payload=? WHERE list_id=?', (json.dumps(d), lid))
    return lid


def open_import(a, title):
    """課題曲リストの「ゲームのプレイリストから…」を開いて、題名のプレイリストを選ぶ"""
    open_practice(a)
    a.click_sel('.prFromFile')
    a.until("!!document.querySelector('.prFile')")
    a.click_sel('.prFile', text=title)


def open_practice(a, i=0):
    """プレイリストの画面で i 番目の課題曲リストのタブを開く"""
    a.open('recommend')
    a.click_sel('.practiceTabs .presetTab:not(.add)', index=i)
    a.until("!!document.querySelector('.prCond') && document.querySelectorAll('.practiceTabs .presetTab')[%d].classList.contains('on')" % i, what='課題曲リスト')


def press_player_dialog(a):
    """空の課題曲リストで「ほかのセットから入れる…」の小さな画面を開き、その中の曲を鳴らして、下の知らせも出す"""
    a.click_sel('.prFromSets')
    a.until("document.querySelectorAll('.prSetsDlg .playBtn').length>1")
    press_play(a, '.prSetsDlg')
    a.js("import('/js/main.js').then(m=>{m.toast('toast', 'err'); return 1;})")
    pause_at(a, 20)


def lang_pack(a):
    """利用者の言語パックのフォルダ（書き込み先の config/lang/）に作り物の言語パック ko.json を置く（訳は 2 つ・'<' を含む使えない訳が 1 つ）。
    テストの後で消す（ui の後始末は設定ファイルとDBだけなので、ここで消す物を app に覚えさせる）"""
    import json, os
    d = a.serve.LANGS.user_dir
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, 'ko.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'lang.name': '한국어 (테스트)', 'lang.author': 'Tester', 'lang.for': 'v2.0.0',
                   'nav.home': '홈', 'nav.settings': '설정', 'nav.guide': '<b>x</b>'}, f, ensure_ascii=False)
    a.cleanup = getattr(a, 'cleanup', []) + [path]


def open_songs(a, rows, nums):
    """曲の行（rows の nums 番目）を押して「自分のリプレイ」の行を開く"""
    for i in nums:
        a.click_sel(rows + ' :is(.song, td.name)', index=i)


def replays_ready(a, n):
    """「自分のリプレイ」の行が n 個あり、見えるようにすると全部の答えが届く（聞くのは見えた行だけなので、順に画面に入れる）"""
    assert a.js("document.querySelectorAll('.replayLine').length") == n
    for i in range(n):
        a.js("document.querySelectorAll('.replayLine')[%d].scrollIntoView({block:'center'}); true" % i)
        a.until("!document.querySelectorAll('.replayLine')[%d].querySelector('[data-state=wait]')" % i, what='リプレイの答え')


def ss_player(a):
    """ScoreSaber のプレイヤー（作り物のデータの ScoreSaber の自分）を入れる"""
    a.serve.SETTINGS.update({'ss_player_id': a.ss_id})


def ss_resume(a):
    """ScoreSaber の準備の途中（プレイヤーを選んだ）で開き直し、ホームの「ScoreSaber の準備を続ける」を押した所"""
    ss_player(a)
    a.serve.STORE.set_meta('ss_setup_pending', 1)
    a.open('home')
    a.click_sel('#main .ssStart[data-state=resume]')
    a.until("!!document.querySelector('.ssDlg')")


def ss_set(a):
    """ScoreSaber のプレイヤーを入れ、p1 を写した ScoreSaber のセット（名前「ScoreSaber」）を足して開く。返り値はその id"""
    ss_player(a)
    return a.serve._api_presets_add({'name': 'ScoreSaber', 'copyFrom': 'p1', 'source': 'ss'})['id']


def both_set(a):
    """ScoreSaber のプレイヤーを入れ、p1 を写した BL＋SS のセット（名前「両方」）を足して開く。返り値はその id"""
    ss_player(a)
    return a.serve._api_presets_add({'name': '両方', 'copyFrom': 'p1', 'source': 'both'})['id']


def both_home(a):
    """ScoreSaber のセットと BL＋SS のセットを出力し、ホームを ScoreSaber の表示にする"""
    ss_home(a)
    b = both_set(a)
    a.serve._api_export_file({'preset': b})
    return b


def ss_home(a):
    """ホームを ScoreSaber の表示にする: ScoreSaber のセットを2つ（長い名前も）足して出力し（振り返りのタブ。出力の後に取得していないので
    曲は「記録なし」）、目標の国内順位を作り物の ScoreSaber にいる順位（10位）にする"""
    sid = ss_set(a)
    sid2 = a.serve._api_presets_add({'name': 'SS とても長いセットの名前_ABCDEFGHIJKL', 'copyFrom': sid})['id']
    for p in (sid, sid2):
        a.serve._api_export_file({'preset': p})
    a.serve.SETTINGS.update({'home_source': 'ss', 'ss_target_country_rank': 10})


def fake_ss_find(serve, monkeypatch):
    """ss/find を作り物の ScoreSaber に向ける（ネットに出ない。待たない）"""
    from core.fetch import scoresaber as ssapi
    from core.fetch.scoresaber import SSClient
    from fakess import FakeSS
    fss = FakeSS()
    monkeypatch.setattr(ssapi, 'INTERVAL', 0)
    monkeypatch.setattr(serve.ssapi, 'SSClient', lambda ua: SSClient(ua, opener=fss))
    return fss


def ss_search(a):
    """設定の「ScoreSaber のプレイヤー」で「Player 1」を探した所（候補が10人）"""
    a.open('settings')
    a.js("(()=>{const q=document.querySelector('.ssBox input[placeholder]:not([inputmode])'); q.value='Player 1'; return true;})()")
    a.click_sel('.ssBox .ssSearch')
    a.until("document.querySelectorAll('.ssResults .result').length===10")
    a.js("document.querySelector('.row[data-key=ss_player_id]').scrollIntoView(); true")


def few_similar(a):
    """保存したリストを、似ている人が足りない人の物にする（DB を直接）"""
    import json
    lst = json.loads(a.serve.STORE.q1("SELECT payload FROM rec_lists WHERE preset='p1'")['payload'])
    lst.update(fewSimilar=True, noClear=True)
    lst['filters'].update(starTop=9.8, starTopOut=1234)
    with a.serve.STORE.tx():
        a.serve.STORE.conn.execute("UPDATE rec_lists SET payload=? WHERE preset='p1'", (json.dumps(lst, ensure_ascii=False),))


def setup_player(a):
    """まだプレイヤーを選んでいない状態で開き直し、名前で探した所（1人。とても長い名前）"""
    a.serve.SETTINGS.update({'player_id': ''})
    a.open('home')
    a.until("!!document.getElementById('setupQuery')")
    a.js("document.getElementById('setupQuery').value='テスト'; true")
    a.click_sel('.setupSearch button')
    a.until("!!document.querySelector('.setupDlg .result')")


def setup_stats(a):
    """初回の準備で、統計が非公開の人を選んだ所"""
    setup_player(a)
    a.click_sel('.setupDlg .result button')
    a.until("!!document.querySelector('.setupSkipStats')")


def many_fakes(serve, screen, state, monkeypatch):
    """ホームの「前回からの変化」の人・曲を多くする状態"""
    if state in ('manyPassed', 'manyImproved', 'chgWidth', 'rankWhyList') or (screen, state) == ('home', 'replays'):
        many_passed(serve, monkeypatch)
    if state in ('manyImproved', 'chgWidth') or (screen, state) == ('home', 'replays'):
        many_improved(serve, monkeypatch)
    if state in ('rankWhy', 'rankWhyList'):
        fake_rank_why(serve, monkeypatch, **ALL)


def setup_fakes(serve, state, monkeypatch):
    """初回の準備・更新の状態で使う、BeatLeader の検索・取得・更新のふり"""
    if state in ('replays', 'practiceUnranked'):
        fake_replays(serve, monkeypatch)
    if state.startswith('practiceImport'):
        f = fake_beatsaver(serve, monkeypatch, practice_saver())
        if state == 'practiceImportRun':   # 調べるのが長くかかるふり（撮って確かめる間は終わらない。最後は失敗＝次のテストの DB に答えを残さない）
            import time
            f.hook, f.fails = (lambda: time.sleep(4)), [404]
        if state == 'practiceImportFail':
            f.fails = ['offline'] * 3
    if state in ('allButtons', 'rebuildingAll'):   # ワンクリックを受けるアプリがあるふり（聞くだけ。渡さない）
        monkeypatch.setattr(serve.oneclick, 'handler_app', lambda: 'BSManager')
    if state == 'rebuildingAll':   # 全部のセットの作り直しが長くかかるふり（撮って確かめる間は終わらない）
        import time

        def slow(body):
            time.sleep(4)
            raise serve.ApiError('internal')
        monkeypatch.setitem(serve.API, 'recommend/rebuild-all', slow)
    if state == 'setupPlayer':
        fake_players(serve, monkeypatch, serve.SETTINGS.get('player_id'), 'とても長いプレイヤーの名前のテスト_' + 'ABCDEFGHIJ' * 4)
    if state == 'setupStats':
        fake_players(serve, monkeypatch, serve.SETTINGS.get('player_id'), public=False)
    if state == 'setupFetch':
        monkeypatch.setattr(serve, 'REFRESHER', FakeRefresher(total=1000))
        monkeypatch.setattr(serve, 'last_run_at', lambda pid: None)
    if state in ('ssPlayer', 'ssWizard'):
        fake_ss_find(serve, monkeypatch)
    if state in ('refreshBoth', 'refreshBl'):
        monkeypatch.setattr(serve, 'REFRESHER', FakeRefresher(total=1000, ss_total=1000 if state == 'refreshBoth' else 0))
    if state == 'ssWizardFetch':   # 取得の途中（BeatLeader と並べて取っている。ScoreSaber のデータはまだ無い扱い）
        monkeypatch.setattr(serve, 'REFRESHER', FakeRefresher(total=1000, ss_total=1000))
        monkeypatch.setattr(serve, 'ss_last_run_at', lambda pid: None)
    if state == 'avatar':   # アバターの API のふり（作り物のデータにアバターは無い。中身はアプリのアイコンの PNG）
        import base64, os
        with open(os.path.join(serve.WEB_DIR, 'icons', 'app.png'), 'rb') as f:
            url = 'data:image/png;base64,' + base64.b64encode(f.read()).decode('ascii')
        monkeypatch.setitem(serve.API, 'home/avatar', lambda body: {'source': 'bl', 'avatar': url})
    if state == 'ssIcons':   # 公式のアイコンの API のふり（他社のロゴはリポジトリに入れない。中身はアプリのアイコンの PNG）
        import base64, os
        with open(os.path.join(serve.WEB_DIR, 'icons', 'app.png'), 'rb') as f:
            url = 'data:image/png;base64,' + base64.b64encode(f.read()).decode('ascii')
        monkeypatch.setitem(serve.API, 'home/srcicons', lambda body: {'icons': {'bl': url, 'ss': url}})
    if state in ('updatePrompt', 'updateRun'):
        fake = FakeUpdater()
        fake.steps = 100000
        monkeypatch.setattr(serve, 'UPDATER', fake)


def custom_cover(a):
    """セット p1 の画像を、ファイルから読み込んだ画像（用意した色違いのどれとも違う PNG。64×64 の赤一色）にする"""
    import struct, zlib
    raw = b''.join(b'\x00' + b'\xff\x00\x00' * 64 for _ in range(64))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    a.serve.SETTINGS.set_cover('p1', b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 64, 64, 8, 2, 0, 0, 0))
                               + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''), 'png')


def add_diff_sets(a):
    """難しさ違いのセットを3つ（着実・標準・チャレンジング・5曲ずつ）作る。着実のセットが開く"""
    return a.serve._api_presets_difficulty_set({'copyFrom': 'p1', 'levels': ['steady', 'standard', 'challenge'], 'size': 5})['ids']


def all_buttons(a):
    """難しさ違いのセットを2つ（着実・チャレンジング）と、組でない長い名前のセットを作り、着実を開く（標準が無いので「難しさ違いのセットを作る」も出る。
    ワンクリックを受けるアプリは setup_fakes）"""
    ids = a.serve._api_presets_difficulty_set({'copyFrom': 'p1', 'levels': ['steady', 'challenge'], 'size': 5})['ids']
    a.serve.SETTINGS.add_preset('とても長いセットの名前_ABCDEFGHIJKLMNOP', copy_from='p1')
    a.serve.SETTINGS.update({'active_preset': ids[0]})


def add_custom(a):
    """どの段階とも合わないセット（未プレイの pass の上限は95%点・挑戦枠 1）を写して作って開く"""
    pid = a.serve.SETTINGS.add_preset('カスタムの例', copy_from='p1')
    a.serve.SETTINGS.update({'unplayed_pass_cap': 'p95', 'challenge_max': 1}, preset=pid)
    a.serve.SETTINGS.update({'active_preset': pid})
    return pid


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


def drag_over(a):
    """1曲目の持ち手をつかんで、3曲目の下半分の上にいる所（落とさない。JS でドラッグのイベントを送る）"""
    a.js("(()=>{const dt=new DataTransfer(), it=document.querySelectorAll('.recItem');"
         "it[0].querySelector('.grip').dispatchEvent(new DragEvent('dragstart',{bubbles:true,cancelable:true,dataTransfer:dt}));"
         "const r=it[2].getBoundingClientRect();"
         "it[2].dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:dt,clientX:r.left+50,clientY:r.bottom-3}));"
         "return true;})()")
    a.until("!!document.querySelector('.recItem.dropAfter') && !!document.querySelector('.recItem.dragging')", what='ドラッグ中')


def tab_drag_over(a):
    """最後のセットのタブをつかんで、最初のタブの左半分の上にいる所（落とさない。JS でドラッグのイベントを送る）"""
    a.js("(()=>{const dt=new DataTransfer(), t=document.querySelectorAll('.presetTabs .presetTab:not(.add)');"
         "t[t.length-1].dispatchEvent(new DragEvent('dragstart',{bubbles:true,cancelable:true,dataTransfer:dt}));"
         "const r=t[0].getBoundingClientRect();"
         "t[0].dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:dt,clientX:r.left+3,clientY:r.top+5}));"
         "return true;})()")
    a.until("!!document.querySelector('.presetTab.dropBefore') && !!document.querySelector('.presetTab.dragging')", what='タブのドラッグ中')


def show_unplayed(a):
    """未プレイの曲も出る条件（作り物のデータの初期の条件。前のテストが初期値に戻していることがある）で作り直して開く"""
    a.serve.SETTINGS.update({'max_map_age_years': 0, 'challenge_max': 50}, preset='p1')
    a.serve._api_recommend_rebuild({'preset': 'p1'})
    a.open('recommend')


def star_range(a):
    """セット p1 に★の範囲（★4〜★6。作り物のデータの★は 3.0〜10.9）を入れて作り直す"""
    a.serve.SETTINGS.update({'max_map_age_years': 0, 'challenge_max': 50, 'star_min': 4, 'star_max': 6}, preset='p1')
    a.serve._api_recommend_rebuild({'preset': 'p1'})


def add_presets(a):
    pid = a.serve.SETTINGS.add_preset('ワンセイバー', copy_from='p1')
    a.serve.SETTINGS.add_preset('とても長いセットの名前_ABCDEFGHIJKLMNOP', copy_from='p1')
    a.serve.SETTINGS.update({'active_preset': pid})
    return pid


def sim_groups(a):
    """似ている人の計算の設定が違うセット: 長い名前のセット2つは p1 を写したまま（p1 と1つのまとまり）、ワンセイバーだけ
    共通曲の最低数を変える（別のまとまり）。p1 が開く"""
    s = a.serve.SETTINGS
    s.add_preset('とても長いセットの名前_ABCDEFGHIJKLMNOP', copy_from='p1')
    s.add_preset('もう1つ長いセットの名前_QRSTUVWXYZ', copy_from='p1')
    s.update({'min_overlap': 6}, preset=s.add_preset('ワンセイバー', copy_from='p1'))


def archive_presets(a):
    """セットを2つ足して（長い名前も）、1つは出力してから両方アーカイブする（p1 が開く）"""
    pid = add_presets(a)
    a.serve._api_export({'preset': pid})
    for p in a.serve.SETTINGS.presets(brief=True)[1:]:
        a.serve._api_presets_archive({'id': p['id']})


def check(app, name):
    app.shot(OUT / 'screens' / f'{name}.png', full=True)
    issues = app.layout_issues()
    assert not issues, '崩れ:\n' + '\n'.join(f"[{i['kind']}] {i['where']} {i['text']}" for i in issues)
    assert app.js('window.__xss') is None, 'HTML のタグに見える名前のスクリプトが動いた'


@pytest.mark.parametrize('width', WIDTHS)
@pytest.mark.parametrize('screen', SCREENS)
def test_screen(ui, screen, width):
    ui.resize(width)
    ui.open(screen)
    check(ui, f'{screen}_{width}')


@pytest.mark.parametrize('width', (960, 1600))
@pytest.mark.parametrize('screen,state,prep', STATES, ids=[f'{s}-{n}' for s, n, _ in STATES])
def test_state(ui, screen, state, prep, width, tmp_path, monkeypatch):
    if state == 'bsdir':   # 自動で探す結果は作り物（このPCの本物に左右されない。共通コンテンツのつながり先の長い表示も確かめる）
        fake_installs(ui.serve, tmp_path, monkeypatch)
    many_fakes(ui.serve, screen, state, monkeypatch)
    setup_fakes(ui.serve, state, monkeypatch)
    ui.resize(width)
    ui.open(screen)
    prep(ui)
    ui.wait(0.2)
    check(ui, f'{screen}_{state}_{width}')


# 文字を最大（145%）にしても崩れない。960 はウィンドウが狭いので 133% に抑える（scale.js の MIN_W）
@pytest.mark.parametrize('width,zoom', ((960, '1.33'), (1280, '1.45')))
@pytest.mark.parametrize('screen', SCREENS)
def test_screen_large_text(ui, screen, width, zoom):
    ui.serve.SETTINGS.update({'ui_scale': 145})
    ui.resize(width)
    ui.open(screen)
    assert ui.js('document.documentElement.style.zoom') == zoom
    check(ui, f'{screen}_x145_{width}')


LARGE_STATES = ('recommend-songs', 'recommend-songsEmpty', 'recommend-songsSets', 'recommend-practiceImportSongs', 'recommend-songsFind', 'recommend-songsAdd', 'recommend-songsNoDiff',
                'recommend-practiceImport', 'recommend-practiceImportFav', 'recommend-practiceImportRun', 'recommend-practiceImportPick', 'recommend-practiceImportFail', 'recommend-practiceFind',
                'recommend-practiceUnranked', 'recommend-practice', 'recommend-practiceEmpty', 'recommend-practiceAdd', 'recommend-practiceSend', 'recommend-practiceRename', 'recommend-practiceCover', 'recommend-practiceSets',
                'recommend-practiceArchive', 'recommend-practiceTabs', 'settings-mapsCard', 'settings-langPack', 'recommend-fewSimilar', 'recommend-reason', 'recommend-manual', 'recommend-openAll','recommend-tried', 'recommend-pending', 'recommend-starRange', 'recommend-presets', 'recommend-addPreset', 'recommend-archiveDialog', 'recommend-bsdir', 'similar-pick', 'similar-groups', 'settings-presets',
                'home-presets', 'home-manyPassed', 'home-rankWhy', 'home-rankWhyList', 'home-manyImproved', 'home-replays', 'recommend-replays', 'similar-replays', 'home-chgWidth', 'home-sinceExport', 'home-avatar', 'recommend-tabDrag', 'recommend-diffSets', 'recommend-custom', 'recommend-diffDialog', 'settings-diffSets',
                'recommend-rebuildDialog', 'recommend-allButtons', 'recommend-rebuildingAll', 'recommend-coverCustom', 'settings-coverDialog', 'home-setupPlayer', 'home-setupFetch', 'home-setupReady', 'home-setupStats', 'home-statsPrivate', 'home-statsDialog', 'recommend-statsWarn',
                'settings-updatePrompt', 'settings-reportDialog', 'recommend-ssSet', 'recommend-ssReason', 'recommend-ssNoPlayer',
                'recommend-bothSet', 'recommend-bothReason', 'recommend-bothNoPlayer', 'settings-bothSet', 'home-bothSs', 'recommend-addPresetSs', 'recommend-diffDialogSs', 'settings-ssPlayer', 'settings-ssSet', 'similar-ssSet', 'home-ssHome',
                'home-ssNoData', 'home-ssIcons', 'home-ssAsk', 'home-ssWizard', 'settings-ssWizard', 'home-ssWizardFetch', 'home-ssWizardReady', 'home-refreshBoth',
                'recommend-player', 'recommend-playerDialog')


@pytest.mark.parametrize('screen,state,prep', [s for s in STATES if f'{s[0]}-{s[1]}' in LARGE_STATES],
                         ids=[f'{s}-{n}' for s, n, _ in STATES if f'{s}-{n}' in LARGE_STATES])
def test_state_large_text(ui, screen, state, prep, tmp_path, monkeypatch):
    if state == 'bsdir':
        fake_installs(ui.serve, tmp_path, monkeypatch)
    many_fakes(ui.serve, screen, state, monkeypatch)
    setup_fakes(ui.serve, state, monkeypatch)
    ui.serve.SETTINGS.update({'ui_scale': 145})
    ui.resize(960)
    ui.open(screen)
    prep(ui)
    ui.wait(0.2)
    check(ui, f'{screen}_{state}_x145_960')


def test_names_are_text(ui):
    """API から来た名前（HTML のタグに見える物も）は文字のまま出て、要素にならない"""
    ui.open('home')
    assert ui.js("[...document.querySelectorAll('#main td.name')].some(e=>e.textContent.includes('<img src=x'))")
    # 曲のカバー画像のほかの画像は、blnext の印のアイコン（スクリーンショット用。home.js の brand とプロフィールのカードのロゴ）だけ
    # （アバターは作り物のデータに無い。来た時は API の data: URL＝test_home_ui の test_profile_card_avatar）
    assert ui.js("[...document.querySelectorAll('#main img:not(.songCover)')].map(i=>i.closest('.brandMark,.profBrand') ? i.getAttribute('src') : 'x')") == [
        '/icons/app.svg'] * 3
    # 見えるまで読まない画像は、読む先が data-src にある
    assert ui.js("[...document.querySelectorAll('#main img.songCover')].every(i=>"
                 "/^[/]cover[/][0-9a-f]{40}[.]jpg$|^[/]icons[/]no-cover[.]svg$/.test("
                 "new URL(i.getAttribute('src')||i.dataset.src, location.href).pathname))")
