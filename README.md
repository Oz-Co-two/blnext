# blnext — BeatLeader 次回プレイリスト生成ツール

BeatLeader の公開データから「次に遊ぶと総PP（有効PP）が伸びそうな曲」を選んで、Beat Saber のプレイリストにする Windows 用のアプリです。

English: [README.en.md](README.en.md)

![プレイリストの画面](web/guide/rec.webp)

## できること

- **次に遊ぶ曲のおすすめ**: 曲ごとに、次に遊んだ日に出せそうな精度（推定精度）・増える総PP の見込み・その日にクリアできる見込みを出し、総PP が伸びやすい曲を選びます。推定には、自分の記録と、国内順位の近い人の記録を使います。
- **難しさ違いのセット**: 着実・標準・チャレンジングなど、条件の違うリストをいくつも持てます。★の範囲・曲数・難しさはセットごとに変えられます。しばらく使わないセットはアーカイブしておき、後で戻せます（しまっている間は、ほかのセットのリストに影響しません）。
- **課題曲リスト**: 練習したい曲・好きな曲・得意なマッパーの曲などを自分で集めておくと、その中から毎回プレイリストを作ります。曲は、ゲームに入っているプレイリスト・ゲームの中でお気に入りにした曲・ほかのセットのリスト・マッパーや曲名での検索から集めます（ランク外の曲も入れられます）。選び方は、しばらく遊んでいない順（遊んだ曲だけが入れ替わります）・伸びそうな順・半分ずつから、リストごとに選べます。点を取るためのセットとは別の物です（課題曲で遊んだ日も、点を取るためのセットのクールダウンには数えます）。
- **ゲームに入れる**: Beat Saber のフォルダに書き込む・BSManager のワンクリック・.bplist のファイルに保存、の 3 通り。
- **振り返り**: 遊んだ後に開くと、前回のリストの曲ごとの推定と結果、増えた総PP（最後に伸ばした日の分と、出力してからの合計）、伸ばした曲、抜いた人・抜かれた人を見られます。伸ばした曲は、初めてクリアした曲やプレイリストの外で遊んだ曲も全部並び、★・精度の伸び・ミスの数・曲の PP と総PP の増えなどを出します。見出しの右端に小さく「blnext」と出るので、切り取って SNS に載せても何のアプリの画面か分かります。ホームの一番上には、PP・世界順位・国内順位と前回の出力からの差をまとめたプロフィールのカードを出します。
- **自分のリプレイを見る**: 曲を押すと、その曲の自分のリプレイを BeatLeader・ScoreSaber（使う人だけ）のページで開くボタンが出ます（ブラウザで開きます。ScoreSaber はリプレイが残っている物だけ）。
- **手元の曲の再生**: Beat Saber のフォルダに入っている曲は、曲の画像の ▶ を押すと、アプリの中で再生できます（曲のダウンロードはしません）。
- **続けて同じ曲を出さない**: 遊んだ日を数えて、続けて遊んだ曲やクリアできない日が続いた曲をしばらく休ませます。
- **ScoreSaber も（使う人だけ）**: ホームの「ScoreSaber も使う」（ScoreSaber の準備）で ScoreSaber のプレイヤーを選ぶと、ScoreSaber のデータでも難しさ違いの 3 つのプレイリストまで作ります（新しい版にした時に一度だけ「ScoreSaber も使いますか？」と聞きます。初回の準備の最後からも続けられます）。セットごとに BeatLeader か ScoreSaber か、「BeatLeader＋ScoreSaber」（両方でランクの曲だけから、両方の総PP が増える曲を選びます）かを選び、ゲームの中のプレイリスト名の頭には「[BL]」「[SS]」「[BL+SS]」が付きます。ホームも BeatLeader と ScoreSaber の表示を切り替えられます。★・PP・順位は、ScoreSaber の今の順位（PPv3）の物です。ScoreSaber には挑戦の記録と acc / pass / tech の評価が無いので、ScoreSaber のセットではクリアの見込みなどは出ません（自己ベストの JD も、BeatLeader のリプレイからだけ読むので出ません）。
- **アプリの中から更新**: 新しい版があれば知らせ、そのまま更新できます。
- **日本語と英語**: 初めて起動した時は Windows の表示言語で決まり（日本語なら日本語・それ以外は英語）、設定の「画面」の「表示言語」で変えられます。ほかの言語は、言語パック（訳のファイル）を入れると選べます。

## 始め方

1. [Releases](https://github.com/Oz-Co-two/blnext/releases) から `blnext-<版>.zip` をダウンロードし、好きな場所に展開します（Program Files の中など、書き込めない場所は避けてください）。
2. `blnext.exe` を起動します。「Windows によって PC が保護されました」と出たら、「詳細情報」→「実行」を押してください（個人が作ったアプリで、コード署名をしていないためです）。
3. 「はじめに」の画面で、BeatLeader の表示名か ID を入れて自分を選びます（ログインは要りません）。1 分ほどでデータを取り、難しさ違いの 3 つのプレイリスト（10 曲ずつ）ができます。
4. ゲームに入れて遊び、遊んだ後にアプリを開いて結果を確かめます。

遊び方の流れと各画面の見方は、アプリの上の「使い方」にあります。

### 必要な物

- Windows 11（画面に Microsoft Edge WebView2 を使います。Windows 11 には入っています）
- ゲームの中でプレイリストを読むための Mod「PlaylistManager」
- BeatLeader のアカウントと、ランク曲のスコア（ScoreSaber も使う時は、ScoreSaber のランク曲のスコアも）

## BeatLeader の統計を公開にする（おすすめ）

BeatLeader の統計が非公開だと、失敗や途中でやめた挑戦の記録を読めないので、クリアの見込みと、続けて同じ曲を出さない働きが効きません。

1. [beatleader.com](https://beatleader.com/settings#scores) にログインし、右上の Settings を開いて、左の「Scores」を選ぶ
2. 「SCORE HISTORY」の「Public history (auto-synced)」をオンにする（左の Show history ではありません）
3. 画面の一番下の「Save」を押す

![BeatLeader の設定の画面](web/guide/bl-public-history.png)

無料で変えられ、過去の分も読めるようになります。オンにすると、挑戦の回数や失敗した記録、遊んだ日時をほかの人も見られるようになります。順位や PP は変わりません。いつでも戻せます。

## 通信とデータ

- 通信するのは BeatLeader（公開 API にプレイヤーの ID を送ります。自己ベストのリプレイの先頭も読みます）・ScoreSaber（ScoreSaber のプレイヤーを選んだ時だけ。公開 API にプレイヤーの ID を送ります）・BeatSaver（曲の画像と、課題曲リストにゲームのプレイリストを取り込む時に、手元に無い曲の名前と難易度。送るのは曲のハッシュだけ）・jsDelivr（ランク譜面の変化を確かめる公開のファイル）・GitHub（新しい版の確認と更新のダウンロード）だけです。あなたのデータをどこかへ送ることはしません。
- 曲を押した時は、その曲の自分のスコアとリプレイがあるかを、ScoreSaber（使う人だけ）と、手元に無い曲は BeatLeader にも 1 曲分だけ聞きます。課題曲リストにランク外の曲を入れている時は、データの更新の最後に、今回のプレイリストと、最後にゲームに入れた中身にあるランク外の曲の自分の記録も BeatLeader に聞きます。
- 課題曲リストで「ゲームのプレイリストから…」を押した時だけ、Beat Saber のフォルダの `Playlists` にあるプレイリストと、ゲームの中でお気に入りにした曲（ゲームのファイル PlayerData.dat の、お気に入りの所だけ）を読みます（読むだけで変えません）。成績など、ほかの記録は使いません。
- BeatLeader・ScoreSaber への問い合わせは、それぞれの回数の上限より十分少なくしています。前回の取得から 12 時間（設定で変えられます）たっていなければ、起動しても自動では取りません。
- 手元にある曲を再生できるように、Beat Saber のフォルダの曲（`CustomLevels`）と、Mod の SongCore が作る曲の表（`UserData/SongCore/SongHashData.dat`）を読みます（読むだけで変えず、外へ送りません。曲のダウンロードもしません）。
- 設定と取得したデータは、`blnext.exe` の隣の `config`・`data`・`logs`・`exports` に置きます。インストーラーはありません。消す時はフォルダごと消してください。

## 困った時・不具合の報告

- 設定 →「このアプリについて」→「不具合を報告」で、版と Windows の版を入れた [Issues](https://github.com/Oz-Co-two/blnext/issues) のページが開きます。
- 起動しない時は、ダウンロードした zip を右クリック →「プロパティ」→「許可する」にチェックしてから展開し直してください（インターネットから来たファイルの印で、部品を読み込めないことがあります）。
- 同じ所の「ログのフォルダを開く」で開くフォルダのファイルを添えてもらえると、原因を調べやすくなります。ログには BeatLeader・ScoreSaber に問い合わせた URL（あなたやほかの人のプレイヤー ID と、プレイヤーを探した時に入れた名前）と、失敗した時はアプリのフォルダの場所が入ることがあります。

## 訳

アプリの画面は、言語パック（JSON のファイル 1 つ）で訳せます。作り方は [言語パックの作り方](docs/language-packs.md)、訳を公式のアプリに入れる送り方は
[CONTRIBUTING.md](CONTRIBUTING.md)、訳に協力してくれた人は [TRANSLATORS.md](TRANSLATORS.md) にあります。

## 開発

Python 3.14 と pywebview（WebView2）。画面は HTML・CSS・素の ES Modules で、Node.js やビルドの道具は使いません。

```
py -3.14 -m venv .venv-build
.venv-build\Scripts\pip install pywebview numpy pyinstaller pytest pytest-cov pillow

.venv-build\Scripts\python.exe serve.py              # 画面をブラウザで開いて確かめる
.venv-build\Scripts\python.exe app.py                # デスクトップのアプリとして起動する
.venv-build\Scripts\python.exe tools\run_tests.py    # テスト（単体・画面の操作・画面の比較。ヘッドレスの Edge を使う）
```

- 仕様は [`docs/spec.md`](docs/spec.md)、実装の前に調べたことは [`docs/investigation.md`](docs/investigation.md)、テストの使い方は [`tests/README.md`](tests/README.md)、開発の約束は [`CLAUDE.md`](CLAUDE.md)（仕組みと経緯の詳しいメモは [`docs/開発メモ/`](docs/開発メモ/)）。
- 本体は `core/`（取得 → 保存 → 推定 → 出力）、ローカルサーバーは `serve.py`、画面は `web/`。
- PP の計算は BeatLeader の式（PPv4.1）の移植です（`core/estimate/ppcalc.py`）。ScoreSaber の式（PPv3）は `core/estimate/sspp.py`、ScoreSaber のデータは別の DB（`data/blnext-ss.db`）に置きます。

## ライセンス

[GNU General Public License v3](LICENSE)。保証はありません。使っている部品は [`THIRD_PARTY_NOTICES.txt`](THIRD_PARTY_NOTICES.txt) にあります。
アプリの骨組みは [NLM（Non-Linear Mapper Oz-Co2 版）](https://github.com/Oz-Co-two/nlm-oz-co2) から流用しました。

BeatLeader・ScoreSaber・Beat Saber の公式のアプリではありません。
