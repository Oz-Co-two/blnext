# blnext（BeatLeader 次回プレイリスト生成ツール）— 開発メモ

BeatLeader の国内順位を上げるため、「次のプレイ日にやると点が稼げる曲」を選んで Beat Saber のプレイリスト（.bplist）に出す
デスクトップアプリ（ScoreSaber にも対応）。**仕様は `docs/spec.md`**（目的・画面・計算・設定・進め方）、実装前に調べた事実は `docs/investigation.md`。
アプリ名は `blnext`。

このファイルには、**コードを読むだけでは分からない・再発見に時間がかかる知識**だけを書く（仕様の書き写しはしない）。
公開予定のリポジトリなので、PC 内のパス・NAS の場所・プレイヤーIDなど環境や個人に固有の情報は書かない。
**根拠のメモ・作者のプレイの数字や曲名・ほかの人のデータの細かい数字は `CLAUDE.local.md` と `notes/` に書く**（どちらも作者の手元だけ・GitHub の公開版には入らない。
`CLAUDE.local.md` はこのファイルのすぐ後に自動で読まれ、根拠のメモの場所の表がある）。ここと `docs/開発メモ/` には結論と理由だけを残す。

## このファイルの書き方（太らせない）

このファイルは毎回全部が読み込まれるので、小さく保つ（分けた経緯は各開発メモの頭）。
- **ここに書く物**: 方針・モジュールの地図（1 モジュール・1 話題を 1〜3 行）・守る決まり（〜したら〜も・〜しない・〜を通す）・よく使うコマンド・どこに何が書いてあるか。
- **ここに書かない物**: 経緯（前は〜だった・〜で直した）・日付・測った数値・試して見送った物・仕組みの細かい説明。それは `docs/開発メモ/<領域>.md` に足す
  （テストの事は `tests/README.md`。作者やほかの人の数字・曲名は、上のとおり公開版に入らない所へ）。
- 直しを入れた時: 守る決まりが増えたら、下の「構成」のその項目に「決まり:」を 1 行足す（段落を足さない）。
  同じ決まりを 2 つの節に書かない。分けた時の大きさ（25486 字。Python の `len` で数える）より増やさない（増えたら重なりをまとめるか開発メモへ移す）。
- **コードを直す前に、その領域の開発メモを読む**（どこにあるかは下の「文書の案内」）。
- **このファイル・`docs/開発メモ/`・`.claude/rules/` は公開されるので、環境や個人に固有の情報は書かない**（いつものテストが公開の検査 `tools/make_public.py --worktree` を流す）。

## 文書の案内

- 利用者向け: `README.md`（`.en.md`）・`CHANGELOG.md`（`.en.md`）・`はじめにお読みください.txt`（後半が English）・アプリの中の「使い方」（`web/js/screens/guide.js`）。
  訳す人向け: `CONTRIBUTING.md`・`TRANSLATORS.md`・`docs/language-packs*.md`。
- `docs/spec.md`（仕様）・`docs/investigation.md`（調べた事実: API・ワンクリック・PP の式など）・`tests/README.md`（テストの使い方）。
- **領域ごとの開発メモ `docs/開発メモ/`**（仕組み・経緯・数値・はまりどころ）。ファイルは下の「構成」の各節の頭、何が書いてあるかは各ファイルの頭の「書いてある事」と
  下の項目の「メモにある事」。
- `.claude/rules/` — 該当のファイルに触った時に「どの開発メモを読むか」を出す案内（パスで絞った規則・中身は案内だけ）。
  全部の領域にまたがるファイル（`serve.py`・`app.py`・`web/js/main.js`・`web/index.html`・`core/fsutil.py`）は `入口と配線.md`、テストは `テスト.md` にまとめてある。
  開発メモのファイルを足した・名前を変えた・項目の頭の字を変えた・モジュールを足した時は、ここの `paths` と案内も直す。

## 全体構成

- 骨組みは NLM（Non-Linear Mapper Oz-Co2版、https://github.com/Oz-Co-two/nlm-oz-co2 ・GPLv3）から流用した。そのためライセンスは GPLv3。
  流用元の考え方・はまりどころは NLM の CLAUDE.md にある（pywebview・WebView2・自動更新など）。
- `app.py` — pywebview の起動。`serve.py` を空きポートでスレッド起動し、合言葉付きの URL を WebView2 で開く。ネイティブのダイアログ（`_make_api`）・窓の位置と大きさを覚える。
- `serve.py` — 画面（`web/`）の静的ファイルと、ローカル専用の API（**POST `/__api/<名前>`、本体も応答も JSON**）。`@api('名前')` で足す。
  失敗は `{ok:false, error:<種類>}` で返し、文言は画面が訳す。
- `core/` — 画面にも pywebview にも依存しない本体。取得(fetch) → 保存(store) → 推定(estimate) → 出力(output) の4層（仕様書）。
  推定は後でコマンドライン版・Web版でもそのまま使えるように、ここから画面の都合を持ち込まない。
- ScoreSaber 対応（`core/sources.py`）— BeatLeader が前提で ScoreSaber を足す。データは別の DB（`data/blnext-ss.db`・`Store(source='ss')`）、取り先はセットごと（設定 `source`）。
  設計は `docs/spec.md`、守る決まりは下の「構成」の、どちらも「ScoreSaber 対応」。
- `core/fsutil.py`（`write_atomic`）— 書き終えてから置き換える（読み手が書きかけを見ない）。設定・プレイリスト・画像などの書き込みが使う。
- `web/` — 画面。HTML・CSS・素の ES Modules（Node/npm・ビルドツールは使わない）。入口は `web/index.html` → `js/boot.js`（合言葉）→ `js/main.js`。
  上の帯は「ホーム・プレイリスト・似ている人・設定・使い方」。**「プレイリスト」の画面は、コード（`recommend`）とこのファイルでは「おすすめの画面」**
  （画面の文では「プレイリストの画面」）。
- 書き込み先（`config/` `data/` `logs/` `exports/`）は exe の隣。開発中はリポジトリ直下にできる（.gitignore 済み）。

## 開発の手順

- 開発用 venv は `.venv-build/`（Python 3.14。`py -3.14 -m venv .venv-build` → `pip install pywebview numpy pyinstaller pytest pytest-cov pillow`）。
- **テスト**: `.venv-build/Scripts/python.exe tools/run_tests.py`（unit・e2e・visual を組に分けて同時に流す。
  詳しくは `tests/README.md`）。見た目が基準と変わると「要確認」（失敗ではない）。意図した変化なら `tools/run_tests.py visual --accept`。
  画面に時刻を出す所を足したら class `when` を付ける（画面の比較が隠す）。
  **読む量（トークン）を減らす約束**: 画面に出る要約だけを見る。失敗した時だけ `test-out/last.txt` を読む。画面の崩れは画像を見ずに
  `tools/cdp.py check`（文字だけ）で確かめ、見た目そのものを確かめたい時だけ `test-out/screens/` の画像を1枚ずつ見る。
  コミットの前に全部を流す。新しい機能にはテストを足す。新しい画面・状態は `tests/e2e/test_screens.py` の `STATES` に足す。
- 画面の確認: `.venv-build/Scripts/python.exe serve.py`（合言葉付きの URL がブラウザで開く。`--no-browser`・`--port=`）。自動なら `tools/cdp.py`（`check`・`shot`・`eval`）。
- **ビルドと配置**: `.venv-build/Scripts/python.exe tools/build_and_deploy.py`（ビルド → exe を `--selftest` で窓を出さずに起動して確かめる →
  古い exe を退避 → `blnext-app/` の exe と `_internal/` だけを差し替え。`--test` で先に unit を流す・`--skip-build`）。
  **PyInstaller はビルドのたびに `dist/blnext/` を丸ごと消す**ので、そこの exe を普段使いしない（隣の data/ config/ も消える）。使う用は `blnext-app/blnext.exe`。
  `core/` の中に .py を足しても spec は直さなくてよい（パッケージごと取り込む）。**`core/` の外に .py を足したら spec の hiddenimports に足す**。
- アイコンの絵（`web/icons/app.svg`）を変えたら `tools/make_icons.py` で `app.ico`（exe）と `app.png`（プレイリストの画像）を作り直す。

## 構成（領域ごと）

下の各節は「何をするか・守る決まり・開発メモに何が書いてあるか」だけ。仕組み・経緯・数値は各節の頭に書いた開発メモにある。

### 起動とサーバーの守り
→ 詳しくは `docs/開発メモ/起動とサーバーの守り.md`（窓の位置も）

- `core/single_instance.py` — 二重起動の防止。同じ書き込み先の blnext が動いていたら、その窓を前に出して終わる。
  - 決まり: 調べるのは画面を出す普通の起動だけ（`--selftest`・`--apply-update` は調べない）。
  - 決まり: テストで「動いている」を確かめる時は、別のスレッドか子のプロセスに印を持たせる（同じスレッドなら重ねて取れる）。
  - メモにある事: 書き込み先ごとのミューテックス・前の窓（`data/instance.json`）・前の版を待つ・管理者として実行した版。
- `core/output/bsfind.py`・`web/js/bsdir.js` — Beat Saber のフォルダを探す・選ぶ（`bsfind.resolve`）。
  - 決まり: 場所の設定（`DIALOG_ONLY`）は、`app.py` のネイティブのダイアログか、Python が Beat Saber.exe を確かめた候補（`bs/find`→`bs/use`）からだけ入れる。
  - 決まり: 画面（JS）から場所やパスを渡す口を作らない（画面は候補の番号だけ送る）。
- ローカルサーバーの守り（serve.py・`web/js/boot.js`・`web/js/api.js`）— Host の確認・POST は `X-BLN-Request: 1` 必須・起動ごとの合言葉 `X-BLN-Token`（`boot.js` が自動で付ける）。
  - 決まり: 合言葉なしで返すのは `PUBLIC_FILES`/`PUBLIC_DIRS`・ワンクリックのプレイリスト・曲のカバー画像（`/cover/<hash>.jpg`。`Sec-Fetch-Site` も確かめ、画面からは hash だけ）だけ。どれも Host は確かめる。
  - 決まり: 画面がヘッダーを付けられない読み込み（`<script src>`・`<link>`・`<img>`）用の物を新しいフォルダに置いたら `PUBLIC_DIRS` に足す。
- `web/js/cover.js` — プレイリストの画像を選ぶ小さな画面。
  - 決まり: プレイリストの画像（`config/covers/`）は公開のフォルダに置かず、API が data: URL で返す。
  - 決まり: 画面から送るのは、画像は切り抜いて縮めた中身だけ（Python が PNG/JPEG の印と大きさを確かめる）、用意した色違い（`web/icons/covers/`）は名前だけ（`cover/preset`。serve.py が `COVER_PRESETS` の名前か確かめる）。
  - 決まり: 色違いの名前は `COVER_PRESETS` と `tools/make_icons.py` の `COVER_COLORS` の 2 か所（変える時は両方・絵も作り直す）。
- 接続の使い回し（serve.py）— HTTP/1.1 の keep-alive で接続を使い回す。
  - 決まり: 応答には必ず Content-Length を付け、本体を読みきれなかった時は接続を閉じる（`_drain`）。HTTP/1.0 に戻さない（画面のテストでソケットが尽きる）。
- `core/launch.py` — 外のプログラムを起動する口。`start`＝URL・ファイルを開く、`spawn`＝更新の exe（差し替え役・起動し直し）を切り離して起動。
  - 決まり: 外のプログラム（ブラウザ・BSManager など）は必ず `launch.start`、更新の exe は `launch.spawn` で起動する（`webbrowser.open`・`os.startfile`・`subprocess` を直に使わない。自動更新が止まる）。
- 画面の安全（`util.js` の `h()`・`escHtml()`）— CSP でインラインの `<script>` と HTML 属性のハンドラを禁止している。
  - 決まり: イベントは `addEventListener` で付ける（`h()` は `on*` をそうする）。
  - 決まり: API から来た曲名・プレイヤー名を `innerHTML` に入れる時は必ず `escHtml()` を通す（文字だけなら `textContent`）。

### 画面の共通
→ 詳しくは `docs/開発メモ/画面の共通.md`

- `web/js/screens/guide.js` — 使い方の画面。画像は `web/guide/`。
  - 決まり: 文中のボタン・項目の名前は実際の画面の文言と同じにする（画面の文言を変えたら、ここ・`はじめにお読みください.txt`・README を日英とも直す）。
  - 決まり: 見た目を変えたら `tools/make_guide_images.py` で日英の画像（`web/guide/`・`en/`）を撮り直す（`bl-public-history.png` は手で撮った物）。
  - メモにある事: 道具が止まる時・ScoreSaber の画像の撮り方・BeatLeader の設定の画像・`web/guide` は `PUBLIC_DIRS`。
- `web/js/scale.js` — 文字の大きさ（設定の `ui_scale`・上の帯のスライダー）。画面全体を CSS `zoom` で拡大する。
  - 決まり: 狭い時のレイアウトは `@container main`・`@container topbar` で書き、`@media` は使わない（ウィンドウの幅を見るので拡大に合わない）。
  - メモにある事: 狭いウィンドウでの倍率（`MIN_W`）・最大の倍率で全画面を確かめるテスト（`test_screen_large_text`）。
- `web/css/base.css` — テーマの色は `:root` の `--accent`・`--on-accent`・`--accent-text`・`--accent-soft` だけで決める。
  - 決まり: 色を直接書かない。緑のボタンの文字は白でなく `--on-accent`。
- `web/fonts/` — 内蔵フォント（M PLUS Rounded 1c。`gasp` 表を version 1 に書き換えてある）。
  - 決まり: フォントを差し替えたら `tools/fix_font_gasp.py` を流す（version 0 のままだと字がギザギザに見える）。
- 表示言語（`web/js/i18n.js`・言語パックは `core/langpack.py`）— JS は `t('キー','日本語')`、HTML は `data-i18n`。
  - 決まり: 日本語はコードに直書き、訳は `web/lang/en.json` と言語パックだけ（ja.json は無い）。キーは en.json にも・足し算のキーは `core/i18n_keys.py` の `DYNAMIC` にも足す。
  - 決まり: 日本語の文を直した・キーを足したら `tools/i18n/langcheck.py --review` で英語を確かめ `--mark-checked`（しないとテストが落ちる）。
  - 決まり: 画面の字は「・」・かっこも `t()` を通す。パックを入れる口は `pick_lang_pack`（`app.py`）と `config/lang/` だけ（画面から受けない）。
- 不具合の報告（serve.py の `issue_url`・`open/logs`）— 設定の「このアプリについて」から、GitHub の Issues の新規作成のページを開く。
  - 決まり: 本文にプレイヤーの ID・名前・PC の中の場所を入れない（`tests/unit/test_bug_report.py` が確かめる）。ログは自動で送らない（「ログのフォルダを開く」で利用者が見て添える）。
  - 決まり: Issues のテンプレートを足すなら `config.yml` で `blank_issues_enabled: false` にしない（本文の引数が効かなくなるおそれ）。

### 設定とセット
→ 詳しくは `docs/開発メモ/設定とセット.md`

- `core/settings.py`（`Settings`・`SPEC`）— 設定の読み書き。キーが無い＝初期値で、ファイルには変えた項目だけが残る。
  - 決まり: 項目を足したら `SPEC`（初期値・種類・範囲）、セットごとなら `PRESET_KEYS`、設定画面（`web/js/screens/settings.js` の `COMMON_GROUPS`/`PRESET_GROUPS`・`LABELS`・`DESCS`）にも足す。`DESCS` の数値の項目は大きく・小さくした時を書く（画面のテストが確かめる）。
  - 決まり: 項目をなくす時は `REMOVED_KEYS` に足し（知らないキーは残す決まりなので、足さないと残り続ける）、e2e の `CHANGED_KEYS`・visual の `RESET_KEYS` からも消す（無いキーを戻すと `bad-request`）。
  - 決まり: 隠すだけの項目は `REMOVED_KEYS` に足さない（利用者の値を消さない）。`COMMON_GROUPS` から外し、`SPEC` は残す。
  - メモにある事: 範囲外・壊れた値・隠した項目（訳・戻す時）・画面の状態を覚える項目（`active_preset`・`home_source`）。
- 設定のセット（`Settings.view`・`PresetView`・画面は `web/js/presets.js`）— リストの条件・計算の数値・プレイリスト名・ファイル名・画像をセットごとに持つ（`PRESET_KEYS`・設定ファイルの `presets`）。
  - 決まり: 推定・組み立て・出力には `Settings.view(セットのid)` を渡す（id なしの `Settings.values()` は開いているセット＝`active_preset` の値）。
  - 決まり: 画面からはセットの id だけを受け取る（API の本体の `preset`）。消したセットの id は使い回さない（`preset_seq`）。
  - 決まり: `presets` の並び＝タブの並び。組を交互に選ぶ順（`_group_ids`）は難しさの順で、並びとは別。
  - 決まり: 先頭のセットが `p1` とは限らない（テストの後始末は「p1 のほかを消す」。アーカイブも片付ける）。
  - 決まり: クールダウンの値（`COOLDOWN_KEYS`）は `exclude_other_sets` がオンのセット全部（BL と SS をまたぐ）で同じ。値を書く口を足したら `_share_cooldown` を通す。
  - メモにある事: 昔の形（項目が直下）の読み方・並びに付いてくる物。
- セットのアーカイブ（`Settings.archive_preset`・`restore_preset`）— セットに `archived` を付けてしまっておき、後で戻す。
  - 決まり: `Settings.presets()`・`preset_ids()`・`view()`・`update()`・`_pick` は言わなければアーカイブを数えない。セットを数える所を足す時は、アーカイブを入れるかを決める（入れるなら `archived=True` も読む）。
  - 決まり: 出力ファイル名の重なりの確かめ（`_check_unique`）はアーカイブとも比べる（戻した時に上書きし合わない）。
  - 決まり: しまう時に保存したリスト・固定・値・画像・ゲームの Playlists に書いたファイルを消さない（忘れるのは `SESSION` だけ）。
  - メモにある事: 自動で外れる所・戻した時の動き・上限・使っているセットが 0 になる設定ファイル。
- 似ている人の画面のタブ（`_similar_groups`・`web/js/screens/similar.js` の `groupTabs`）— 似ている人の計算の設定が同じセットを 1 つのタブにまとめる。
  - 決まり: まとめるのは `engine.model_key` で、項目を書き写さない（`MODEL_KEYS` に足せば、まとめ方も付いてくる）。
  - メモにある事: タブを出す時・押した時に開くセット。
- 難しさ（`DIFFICULTY`・`difficulty_of`）— 難しさのスライダーは、セットのいくつかの項目を `settings/save` でまとめて変えるだけ。
  - 決まり: 段階で変える項目は `DIFFICULTY` に足す。段階は設定に持たず今の値から決める（`difficulty_of` と `presets.js` の `levelOf` の 2 か所＝変える時は両方）。
  - 決まり: 組を交互に選ぶ（`_draft`）のは `presets/difficulty-set`・`recommend/rebuild`（`group: true`）・`rebuild-all` だけ。
  - メモにある事: `acc_cap_margin` を持たない前からのセット・`exclude_other_sets`・スネークの順。

### 初回の準備
→ 詳しくは `docs/開発メモ/初回の準備.md`

- `web/js/setup.js`（`setup/start`・`setup/lists`）— プレイヤーがいない時の小さな画面（選ぶ → 取得 → 難しさ違いの 3 つのセットのリスト。途中で閉じても続きから）。
  - 決まり: 3 つのセットは設定の初期値にせず（前の版からの人のセットが変わる）、`Settings.make_initial_sets` が手付かずの最初のセットを置き換える。
  - 決まり: ★の範囲は初回の準備・SS の準備で作ったセットにだけ自動で入れる（`_auto_stars`）。自分で入れた・段階を変えたセットには入れない。
  - 決まり: 画面のテストのデータでは `make_initial_sets` は何もしない（e2e は差し替え・本物は `tests/unit/test_setup.py`）。SS の質問は答えた扱い。
  - メモにある事: 国と目標の国内順位（`initial_target`）・★の範囲の自動の訳・比較対象の国。
- `web/js/sssetup.js`（`ss/setup/*`・`ss/offer`）— ScoreSaber の準備（入口: 起動時の質問・ホーム・初回の準備の最後・設定）。
  - 決まり: 聞くのは 1 回だけ（`meta.ss_offer`）。BL のセット・設定・出力は変えない（出すのも SS のセットだけ）。
- `web/js/stats.js` — BeatLeader の統計（`showStatsPublic`）を公開にしてもらう案内（初回の準備・ホーム・作る／出す操作の後の警告）。
  - 決まり: 認証情報は預からない。PC の中の記録の取り込みは作らない（利用者が決めた）。
  - 決まり: 警告（`stats.warnPrivate`←`recommend.js` の `warnStats`）は作る／出す操作の成功の後に毎回出し、操作は止めない（自動の作り直し・一覧の操作・開いただけ・準備の画面・エラーでは出さない）。
  - 決まり: 止めるのは設定 `stats_notice` だけ（オフにするボタンを置かない＝利用者の指示。`stats.offHint` の項目名は `LABELS` と同じ）。警告は毎回 `status` を聞き、設定画面は変えたら `ctx.status.statsNotice` も直す。
  - 決まり: 公開の印は `/player/{id}?stats=true` で読む（`stats=false` は公開の人にも false）。
  - 決まり: `Refresher` は非公開と分かれば 401 を待たず、公開に変わったら挑戦の記録と自分のスコアを全部取り直す（`attempts_private`）。
  - メモにある事: 非公開だと効かない物・公開にした時に読める物・案内を出す所。

### 取得と保存
→ 詳しくは `docs/開発メモ/取得と保存.md`

- `core/fetch/refresh.py`（`Refresher`）— 取得を別のスレッドで行い、1 人分・1 段階ごとに保存する（途中でやめても残る）。
  - 決まり: BL・SS への要求の数・間隔・同時の数は変えない。ランク譜面 → 自分のスコア → 比較対象の順も変えない（リウェイトを見分ける順が変わる）。
  - 決まり: 振り返りの `review.update` は自分のスコアの後のままにする。全曲データのスレッド（`_SongDetailsPrefetch`）はデータベースに触らない。
  - 決まり: 自分のスコアの差分は「最近挑戦した順」（`sortBy=lastTryTime`）で取る（`time_from` は投稿日時でしか絞れない）。
  - 決まり: 取得の回は `player_snapshots.run_at`（秒）で区別する。
  - メモにある事: 起動時に自動で始める条件（`should_auto_refresh`）・全曲データを並べて取る訳・アテンプトと履歴を前に移した訳・差分更新。
- `core/fetch/song_details.py`（`refresh._update_maps`）— 全曲データ（kinsi55 の `songDetails2_v3.gz`）の★を手元と比べ、変わった時だけ `/maps` を取る。
  - 決まり: 全曲データを `/maps` の代わりにしない（PP の計算に要るレーティング・`leaderboard_id` などが無い。初回は必ず `/maps`）。
  - 決まり: 違いは「前に取り直した時と同じ違いか」（`signature`・`meta.maps_diff_sig`）で比べる（違いはいつも 0 にならない）。
  - メモにある事: リウェイト（`REWEIGHT_*`）・取り直す間隔・`maps/refetch` の警告・`fetch_song_details` は使っていない・通信量。
- 比較対象の選び方（`model.pick_pool`・`refresh._fetch_pool`）— `pool_above`・`pool_below` の範囲から `ranked_play_count` の多い順に `pool_max` 人を選ぶ。
  - 決まり: 取得の `_fetch_pool` と推定の `model.build` で同じ `model.pick_pool` を使う。
  - 決まり: `ranked_play_count` が `min_scores`（全部のセットの一番小さい値）より少ない人の accgraph は取らない（余裕は持たせない・分からない（None）人は取る）。
  - 決まり: 前に取った人のスコアが足りなくなったら、取らずに `scores_fetched_at` を空に戻す（古いスコアを使わない）。
  - 決まり: 自分のスコアが `min_overlap` より少ない人でも比較対象は取る（取らないと `pop_slope` が無くなる）。
  - メモにある事: スコアの多い順にした訳・`min_scores` を下げた時・世界ランクの上下の人にしても当たりは良くならなかった。
- 挑戦の記録（`clear.ATTEMPT_DAYS`・`refresh._fetch_attempts`）— 取るのも推定が読むのも直近 1 年分（`recommend.estimate`・`clear.clear_history`）。
  - 決まり: DB の古い行は消さない（振り返り・`play_report`・調査に使う）。自己ベストは 1 年で絞らず全部取る（総PP に要る）。
- 比較対象のスコア（accgraph）— 1 人 1 回で全部取る。
  - 決まり: 自分のスコアの★も accgraph の値（モディファイアで補正済み）にそろえる。
- BeatLeader へのアクセス（`core/fetch/http.py` の `BLClient`・API の呼び出しは `core/fetch/beatleader.py`）— 通信の回数と名乗り方の約束。
  - 決まり: 回数の上限は API 全体で 10 秒に 50 回、`/players` は 10 秒に 10 回。上限ちょうどにしない（SS も）。User-Agent にアプリ名と版を入れる。
  - 決まり: テストは保存しておいた応答を使い、ネットに出ない。
- `core/store/db.py` — データベースの形と移行。
  - 決まり: DB の形を変える時は `MIGRATIONS` の最後に足す（今ある物は書き換えない）。

### 推定
→ 詳しくは `docs/開発メモ/推定.md`

- `core/estimate/engine.py`（`Engine`）— `model.build`・`recommend.estimate` の結果をため、データか計算の設定が変わった時だけ作り直す。
  - 決まり: 計算に使う設定を足したら `MODEL_KEYS` か `EST_KEYS` に足す（足さないと結果が変わらない）。組み立ての設定（曲数・比率・フィルタ等）は入れない。
  - 決まり: `Engine.get` はデータの印を鍵を取ってから読む（先回りと 2 回計算しない）。
- 裏で先に作る（serve.py の `warm_engine`・`start_warm`）— 起動した時と取得が終わった時に、全部のセットの推定を裏で先に作る。
  - 決まり: テストのサーバー・selftest では始めない。組み立て（`assemble`）は先に作らない。
  - 決まり: `sys.setswitchinterval` を 1ms 以上にしない（Windows で画面の答えが遅れる）。
  - 決まり: 裏で CPU を使う処理を足したら、画面の答えが遅れないかを HTTP を通して測る（同じスレッドからでは見えない）。
- `core/estimate/model.py`（`model.build`）・`curve.py` — 自分と比較対象の人の曲線・残差・似ている人・モードごとの★の換算（`star_scales`）・精度の上限（`AccCeiling`）。
  - 決まり: 曲線・残差はモディファイアで補正した★（accgraph の値）、推定は譜面の素の★で出す。NF のスコアは曲線に使わない。
  - 決まり: 自分の曲線を★で読む所を足したら `eff_stars` を通す。★の範囲の条件・PP は素の★のまま、比較対象の人は換算しない。
  - 決まり: 精度の上限は同じモードの曲だけで求める（★を換算して全モードをまとめない）。
  - 決まり: 確からしさの下限（`recommend.CONF_FLOOR`）は似ている人が足りない人（`Model.few_similar`）だけに、守り（`AccCeiling.overall`・`assemble` の `starTop`）と組で効かせる（下限だけだと易しい曲が入る）。
  - メモにある事: 似ている人が足りない人・全部 NA の人・精度の上限（`acc_cap_margin`・窓を広げる）。
- `core/estimate/recommend.py`（`estimate`）— 曲ごとの推定精度・PP・総PPの増加量（`Gain`）・確からしさ・推定の幅（`AccDist`・`expected_gain`）。
  - 決まり: R4（`R4_PB_WEIGHT`）は直しの一番最後（精度の上限・clip の前）に置き、設定にはしない。
  - 決まり: 推定の幅は精度の差でなくミスの割合の比 z で持つ。上限で切る前の推定を中心にし、上限より上は上限で取れたとみなす（`expected_gain` の `cap`）。
  - 決まり: 並び順の値・`nogain`・上がる国内順位は期待値の `gain`（`p_up` × `gain_up`）から求める。
  - 決まり: 自分の結果がある曲の確からしさは 1 のまま（伸び悩みだけ半分。似ている人の数で下げない）。
  - 決まり: 同じ譜面で何度も PP を求める所は `ppcalc.pp_func_of_row` を使う。
  - 決まり: 印（`flags`）の画面の文は `recommend.js` の `FLAGS`。その文の数は `CLEAR_DAY_*`・`R4_PB_WEIGHT` と同じにする（変える時は両方）。
  - 決まり: 曲の項目を足したら serve.py の `_ITEM_KEYS` に足す（足さないと画面に届かない）。保存したリストだけに持つ物（内訳 `parts`）は `_KEEP_KEYS`。
  - 決まり: 古い版で作った保存したリストの曲は `parts`・`gain_up` が無いことがあるので、読む側で扱う（保存したリストは作った時のまま）。
  - メモにある事: 推定の直し R1〜R5（印・内訳 `parts`）・仕様書の式から足した物・まとめ・出力の記録の reason に残す値。
- `core/estimate/clear.py` — クリアできるか（★の範囲より上の下げ・その日のうちにクリアできる見込み `clear_factor`・挑戦枠 `clear.beyond`・`map_range`）。
  - 決まり: クリアの見込みは並び順の値に掛け、曲の増える総PP の表示には掛けない。
  - 決まり: 挑戦枠（`challenge_max`）は固定も数えるが、固定は必ず入れる。
  - 決まり: 未クリア（自己ベストが無く挑戦の記録がある曲）も推定の kind は `'unplayed'` のまま（画面で分ける）。
  - 決まり: 失敗した日が少ない人（`clear.HARD_MIN_SHARE`）は、やり直し・やめただけの日をクリアできなかった日に数えない。
  - 決まり: NF で遊ぶ人も失敗が見えない扱いのまま（利用者と決めた仕様。`clear_history` は NF の挑戦を外す）。変えるならメモに書いた形から。
- `core/estimate/ppcalc.py` — BeatLeader の PP の計算式（PPv4.1）の移植。照合は `tools/verify_pp.py`。
  - 決まり: 式は wiki の `ppv41-formula.js` と `BeatLeader/RatingAPI` で探す。beatleader-server の `rebalanced-pp` ブランチは更新されないので見ない（モディファイアの扱いはその `ReplayUtils` のまま合っている）。
  - 決まり: 上流の調整が来たら、定数と表を合わせて `UPSTREAM_COMMIT` を変え、`tools/verify_pp.py` で照合する。変えると次の取得で譜面・自分・比較対象を全部取り直す。
  - メモにある事: PPv4.1 で変わった物・確かめた結果・リウェイトと式のずれの知らせ・作り物の PP（`pp_scale`）。

### 組み立てとおすすめの画面
→ 詳しくは `docs/開発メモ/組み立てとおすすめの画面.md`

- `core/estimate/assemble.py` — 推定の結果から、セットの条件に合わせて曲を選ぶ（条件の変更はここだけをやり直す）。
  - 決まり: ★の範囲の下限の 0 は自動（`auto_star_min`・`filters.starMinAuto`）。「下限なし」の意味に戻さない（利用者が決めた）。
  - 決まり: 初回の準備は着実だけ下限を自動にし、標準・チャレンジングには下限を入れる（3 つとも自動にしない）。
  - 決まり: クールダウン（`cooldown_ids`）は出力でなく遊んだ日（0時区切り＝`clear.day_key`）で、譜面ごと・BL と SS を合わせて数え、伸びたかは問わない（利用者と決めた）。`assemble` を呼ぶ所を足したら `other_plays` も渡す。
  - 決まり: `nogain` は 0 以下だけを外す（スコアの多い人の未プレイの枠も減らさない・利用者が決めた）。
  - メモにある事: 下限の自動の決め方・クールダウン・根拠の数字の場所。
- おすすめのリスト（DB の `rec_lists`・serve.py の「おすすめ」）— 画面に出すのも出力するのも保存したリスト。無い時・リストに効く設定の変更・画面の操作・「作り直す」の時だけ作り直す。
  - 決まり: データを取り直しても保存したリストを変えない（今のデータで変わる時は応答の `pending` で知らせる）。
  - 決まり: リストに効かない設定を足したら `_NOT_LIST_KEYS` に足す（足さないと変えるたびに作り直される）。
  - 決まり: 画面のテストは、テストごとに `rec_lists` を今のデータで保存し直し、テストで出力した記録も消す（e2e・visual の conftest の `base_rows`。単体は test_serve_data の `data`）。
  - メモにある事: 作り直す時・リストが無い時（`_seed_list`）・「今後出さない」をほかのセットからも抜く・画面の名前。
- `core/estimate/order.py` — 一覧の基本の並び（`default_order`）と、操作の後も手で並べた順を保つ並び（`merge_order`）。一覧の順（`items` の順）＝書き出す順。
  - 決まり: 区分の判定は `order.group_of` と `recommend.js` の `groupOf` の 2 か所にある（変える時は両方）。
- `web/js/screens/recommend.js` — おすすめの画面。一覧の曲名の欄は 印の行（`tagLine`）・曲名の行・譜面の特徴の行。
  - 決まり: 印を足す時は `tagLine` に入れる（曲名の後ろに続けると長い曲名で切れる）。
  - メモにある事: 譜面の特徴の色（`clear.map_range`）・推定に使う特徴。
- 外す・固定・今後出さない — 「外す」「次点と入れ替える」はセットごと・アプリを閉じるまで（serve.py の `SESSION[セットのid]`）、「固定」「今後出さない」は DB の `user_marks`。
  - 決まり: 固定は `preset` 列でセットごとに持つ（フィルタより優先して入るため）。今後出さないは全セット共通（`preset=''`）・曲の鍵（`sources.song_key`）で BL と SS の両方に効かせる。
- `core/fetch/replay.py` — 自己ベストのリプレイの先頭だけを読んで JD を取る（`replay_info`。RT は `replay.rt_ms`）。
  - メモにある事: 読む時と範囲（`recommend/replays`）・作った時のプレイの JD を出す訳。
- `core/fetch/cover.py` — 曲のカバー画像を BeatSaver の CDN から取り、`data/song_covers/` にためる（画面は `util.js` の `songCover`）。
  - 決まり: ためる前に JPEG/PNG の印と大きさを確かめる。一度ためた画像は二度と取りに行かない。
  - 決まり: CDN へのアクセスを増やさない（同時に取る数・`MIN_INTERVAL`・取れなかった hash を覚える・つながらない時に止める、を外さない）。
  - 決まり: 画面は見えた画像だけを読む（`data-src`→IntersectionObserver で `src`）。`loading="lazy"` にしない（見ない曲まで取りに行く）。
  - 決まり: 画面のテストで画像を待つ時は、`data-src` を `src` にしてから読み終えるのを待つ（visual の `settle`・e2e）。
  - メモにある事: URL を hash から決める・予備の CDN・長い Cache-Control（`Handler.end_headers`）。
- BL・SS のページ — 譜面のランキング（API `open/beatleader`・`open/scoresaber`）・曲を押すと出る自分のリプレイ（`web/js/replays.js`・`open/replay`・見られるかは `core/fetch/my_replay.py`）。
  - 決まり: 画面からは取り先・譜面の ID・種類だけを受け取り、URL は `core/fetch/` の `beatleader.py`・`scoresaber.py` が組み立てる（任意の URL を開く口を作らない）。
  - 決まり: SS のリプレイは後から消えるので、あるかを DB に残さず、出す時に聞く。
  - 決まり: 画面の答えのために API に聞く時は、取得とは別の口（`BLClient`・`SSClient` の `quick=True`）を使う。
  - 決まり: テストでは `serve.open_browser` を差し替える（本物のブラウザが開く）。

### 出力とホーム
→ 詳しくは `docs/開発メモ/出力とホーム.md`

- `core/output/bplist.py` — Beat Saber のプレイリスト（.bplist）を作って書き出す。
- `core/output/oneclick.py` — ワンクリック（`bsplaylist://` のリンクを開き、BSManager などがローカルサーバーから読みに来る）と、一時的に配る棚（`Shelf`）。
  - 決まり: プレイリストに `customData.syncURL` の印を入れる（BSManager に同じファイルを上書きさせる）。
  - 決まり: 全部のセットをまとめて渡す時は、前の分が読まれてから次を渡す（`Shelf.wait_fetched`。取りこぼすおそれ）。
  - 決まり: テストで本物の `launch` を呼ばない（BSManager が起動する）。渡すテストは読みに来るふりの `launch` にする。
- `core/review.py` — 出力の記録（`record_export`）と、次の取得での振り返り（`update`。伸びた／初クリア／伸びなかった／まだ）・ホームの「前回のプレイリストの結果」（`last`）。
  - 決まり: 出力の 3 通り（書き込む／ワンクリック／ファイルに保存）は、どれも `review.record_export` で記録する。
  - 決まり: 初クリア（`firstClear`）は「伸びた」と分けて数え、推定との差も分ける。
  - 決まり: 寄与・総PP の求め方（`fixer`・`pp_at`・`total`・`gain`）はここで決め、ホームと `tools/play_report.py` で共通に使う（曲の PP も `fixer` で今の式に）。
  - 決まり: 「前回のプレイリストの結果」の総PP は「最後に伸ばした日の分」と「出力から」の 2 つを出す（利用者と決めた）。
  - メモにある事: 同じリストをもう一度出した時・出した時の見込み（reason の `clear`）・その日の分の求め方（`dayGain`・`dayContrib`）。
- `core/views.py` — ホームに出す内容（「前回からの変化」`_changes`・伸ばした曲 `_improved_since`・プレイリストの曲の印 `_in_lists`・「前回の出力から」`_at_export`）。
  - 決まり: 伸ばした曲にはリストの外の曲と初クリアも出す。初クリアはプレイが比べる回より後（`timeset > t`）の物だけ。NF も自己ベストに数える（`review.py` とそろえる）。
  - 決まり: プレイリストの曲の印は、プレイの時点の各セットの一番新しい出力で決め、アーカイブ・消したセットの出力も数える。
  - 決まり: FC・ミス・モディファイアは、`scores.timeset` が伸ばした時と同じ時だけ出す。
  - 決まり: 画面のテストで「前回の出力から」を出すには `since_export` を使う。
- `web/js/screens/home.js` — ホームの画面（欄の並びは開発メモ）。
  - 決まり: 伸ばした曲の列は区分で枠を分けず 1 つの並び（並べるのは `views._improved_since`）にし、この列と「前回のプレイリストの結果」の見出しに `brand` を出す（切り取って載せるため）。
  - 決まり: 3 列（伸ばした曲・抜いた人・抜かれた人）はたたまず、高さの上限（`fitChg`）のある枠の中でスクロールする（利用者の要望）。
  - 決まり: カード（`profileCard`）の差は「前回の出力から」だけ・国旗は絵文字にしない（WebView2 で出ない）。アバター（`home/avatar`）と BL・SS のアイコン（`home/srcicons`）は data: URL で渡す（公開の口・CSP を広げない）。
  - 決まり: 他社のロゴは配る物・リポジトリに入れず、アプリが取ってためる（`core/fetch/site_icon.py`）。

### 更新と配布
→ 詳しくは `docs/開発メモ/更新と配布.md`（配布の手順の細かい事も）

- `core/app_update.py`・`web/js/update.js` — 最新リリースの `update.json` を読み、zip を照合・展開して、新しい版の exe（`--apply-update`）に `REPLACE_ITEMS` だけ差し替えさせる。
  - 決まり: 版をまたぐ約束＝`REPO` の場所・`update.json` の形式・`--apply-update` の引数・zip の最上位 `blnext/`・`EXE_NAME` を変えない（旧版が新しい版の exe を呼ぶ）。
  - 決まり: `update.json` の形式を変えるなら `FORMAT` を上げる（旧版は手動の案内になる）。
  - 決まり: アプリ名にかかわる名前（`REPO`・`APP_NAME`・`EXE_NAME`・`ZIP_TOP`・spec の name・`bplist` の印）は変えない（最初の公開の前だけ変えてよかった）。
  - 決まり: 差し替えは名前の変更で退避する（外のアプリが `_internal` の DLL をつかんでいても通すため）。
  - 決まり: 「更新しない」の版は設定 `update_skip` に持つ（WebView2 の localStorage はポートごと）。
  - 決まり: `BLN_NO_NET=1` では https の配布元へ出ない（テストの偽の配布元は http://127.0.0.1）。
  - メモにある事: アプリ内の更新の流れ・起動時の確認の条件・手動の確認・NLM から変えた所。
- 版と更新履歴（定義元は `web/js/version.js` の `APP_VERSION`。Python 側は `core/version.py` が読む）。
  - 決まり: 版は公開したらすぐ次の番号に上げ、その番号で開発する（`web/js/version.js` を上げ、`CHANGELOG.md`・`CHANGELOG.en.md` の先頭に空の「## 次の版」の見出し＝例 `## v1.1.2` を足す）。
  - 決まり: `version.js` の `APP_VERSION = '…'` の行の形を変えない（旧版も更新の zip の版をこの形で読む）。
  - 決まり: 利用者に関係する改修をしたら、その時に「## 次の版」の下に日英で 1 行ずつ足す（空・英語の抜けは `make_release.py` が止める。普段のテストは通る）。
- 配布の手順 — 版と更新履歴 → テスト → `build_and_deploy` → master にコミットして `origin` へ push →（GitHub への公開を頼まれた時だけ）`run_tests.py release` →
  `make_release` → `git fetch github` → `make_public` → `github` と `origin` へ push → `gh release create`（zip と update.json を添付）→ `verify_release_update`。
  - 決まり: GitHub への push・リリース作成は、利用者の明示の指示を得てから行う。
- `tools/make_public.py` — master から `notes/`・`CLAUDE.local.md` を外した公開版を、手元の `public` ブランチ（版ごとに 1 コミット）とタグに作る（公開の検査もする・push しない）。
  - 決まり: push の前に master を直したら、もう一度流して同じ版を作り直す（push の後は版を上げる）。
  - 決まり: コードのコメント・テストの説明にも、作者の曲名・プレイの数字・notes/ の場所を書かない（作者の調べ「題名」と書く）。
  - 決まり: 公開の検査で探す値そのもの（ユーザー名・PC の名前・NAS の場所・メール・名字など）を、道具・許す一覧・テスト・文書に書かない（値は動かした時に PC から読む。PC から読めない言葉は git の管理外の `tools/public_words.local.txt` へ）。
  - 決まり: 許す一覧 `tools/public_allow.json` に入れるのは、中身を読んで公開して困らないと言い切れる形の当たりだけ・理由つき（迷う物は入れずに利用者に聞く）。
  - 決まり: 既に公開した物に当たりが出たら、直す前に利用者に知らせる（過去の公開は書き換えない）。
  - コマンド: `.venv-build/Scripts/python.exe -X utf8 tools/make_public.py --check`（作らずにコミット済みの master を検査）・`--worktree`（作業中のファイル。いつもの単体テストも流す）。
  - メモにある事: 公開の検査で探す物・見ない物と「公開の前の確認」（手で見る物）。使い方・許す一覧の書き方は道具の頭の説明。
- exe の隣に写す文書（`はじめにお読みください.txt`・`LICENSE`・`THIRD_PARTY_NOTICES.txt`）— spec がビルドの最後に写す。
  - 決まり: 足す時は `REPLACE_ITEMS` にも足す。部品の版を上げたら `THIRD_PARTY_NOTICES.txt` の版も直す。
- `tests/release/` — 公開の直前だけの特別なテスト（アプリの中の更新の失敗の時の分岐）。普段の全部のテストには入らない（`run_tests.py` の `ON_DEMAND`）。
  - 決まり: 公開の手順の最初に流し、1 件でも落ちたら公開しないで直す（`make_release.py` も最初に流して止まる）。
  - 決まり: 更新の処理を変えたら、ここにもテストを足す。

### 開発の道具
→ 詳しくは `docs/開発メモ/開発の道具.md`

- `tools/check_players.py` — ほかの人で初回の準備を通し、3 つのリストに印を付けた報告を作る。
  - コマンド: `.venv-build/Scripts/python.exe -X utf8 tools/check_players.py run` — 人を選んで取得し、報告まで作る。
  - 決まり: 報告は「まとめ」と印だけを読み、曲の表は印の付いた人だけ開く（読む量を減らす）。
  - 決まり: `devdata/player_check/` は外に出さない（ほかの人の ID・名前・曲が入る）。
  - 決まり: serve の `_lists`・`ENGINE`・`Model` の項目を変えたら `tests/unit/test_check_players.py` が落ちないか見る。
- `tools/estimate_csv.py` — 推定を CSV で目で確かめる（`--data <書き込み先>`）。
- `tools/play_report.py` — 遊んだ後の振り返りを Markdown の表にする（`--session`・`--since`。寄与の求め方は「出力とホーム」の `core/review.py` と共通）。
  - コマンド: `.venv-build/Scripts/python.exe -X utf8 tools/play_report.py --data <書き込み先> [--run <出力の回>]` — 出力の回の振り返りを作る。
- `tools/refresh_cli.py` — 開発中に本物のデータを作業用フォルダへ取得する（画面は `BLN_DATA_DIR` で同じデータを見る）。
  - コマンド: `.venv-build/Scripts/python.exe -X utf8 tools/refresh_cli.py --data <作業用フォルダ> --player <ID>` — 取得する（`--ss-player <ID>` で ScoreSaber も）。

### ScoreSaber 対応
→ 詳しくは `docs/開発メモ/` の各ファイルの「ScoreSaber」の項目（一番下）

- `core/fetch/scoresaber.py`（API・`SSClient`）・`core/fetch/ss_refresh.py`（取得）・`core/estimate/sspp.py`（PP の式）・`tools/verify_ss_pp.py`（式の照合）。
  - 決まり: ScoreSaber は BeatLeader と並べて取る（別スレッド・BL の DB に書かない）。失敗は警告にして BL の結果を残す。
  - 決まり: serve.py のセットごとの物（推定・保存したリスト・固定・出力の記録）は `_store(view)`・`_engine(view)` を通す（`STORE`・`ENGINE` を直に使うのは全体の物だけ）。
  - 決まり: PP の式は DB の取り先で選ぶ（`store.source`・`sources.source_of_conn`）。BeatLeader にしか無いデータを使う直しは「無ければ何もしない」形を保つ。
  - 決まり: 書き出す名前の印は `sources.game_title` だけで付け（画面の名前も同じ物）、BeatLeader にしか無いデータを使う設定の項目を足したら `presets.js` の `SS_HIDDEN` にも足す。
  - 決まり: BL/SS の印（タブ・振り返りのタブ・似ている人の画面のタブ）・ホームの BL/SS の切り替え・`brand` の取り先の名前・SS のリプレイは ScoreSaber を使う時だけ出す（BeatLeader だけの人の画面を変えない）。
  - 決まり: ホームは `views.home(store, settings)` の形のまま、取り先を `store.source` で決める。「前回のプレイリストの結果」はその表示の取り先のセットの出力だけ。
  - メモにある事: API v2 のはまりどころ・差分・★の目盛りの違い・効かない直し・ホームの SS の表示（`home_source`）。

## 約束事

- **個人の情報をリポジトリに入れない**: 調べるために取った BeatLeader の応答（他のプレイヤーのID・名前が入る）は `devdata/`（.gitignore 済み）に置く。
  テストの素材は作り物のデータにする。
