// 使い方（チュートリアル）。上の帯の「使い方」と、初回の準備の最後から開く。2026-11-09 に最初の公開（v1.0.0）に合わせて作った。
// 画面の画像（web/guide/*.webp）は作り物のデータの画面から tools/make_guide_images.py が作る（画面を変えたら作り直す）。
// 英語の画面で撮った画像は web/guide/en/（2026-12-13。多言語の段 2）。日本語でない画面（言語パックのほかの言語も）は英語の画像を出す。
// BeatLeader の設定の画像（web/guide/bl-public-history.png。利用者が撮った画面から切り出した物で、道具では作れない）は stats.js の howTo（統計の案内の小さな画面と同じ物）。
// BeatLeader のサイトの画面は英語なので、どの言語でも同じ物を出す。
// 文中のボタン・項目の名前は、実際の画面の文言と同じにする（変えたらここも直す）
import { t, langCode } from '../i18n.js';
import { h } from '../util.js';
import * as stats from '../stats.js';

const SECTIONS = [
  ['flow', '遊び方の流れ'],
  ['home', 'ホーム'],
  ['recommend', 'プレイリスト'],
  ['practice', '課題曲リスト'],
  ['stats', '統計を公開にする'],
  ['similar', '似ている人'],
  ['settings', '設定'],
  ['scoresaber', 'ScoreSaber も使う'],
  ['trouble', '困った時'],
];

// 画像の大きさ（CSS の px）。[[日本語の幅, 高さ], [英語の幅, 高さ]]。tools/make_guide_images.py が撮った大きさと比べて知らせ、
// tests/unit/test_guide_images.py が画像のファイルと比べる（画像を足したらここにも足す）
const IMGS = {
  'rec.webp': [[1156, 640], [1156, 640]],
  'home-card.webp': [[1100, 280], [1100, 280]],
  'home-changes.webp': [[1100, 263], [1100, 263]],
  'home-review.webp': [[1100, 520], [1100, 520]],
  'rec-open.webp': [[1122, 434], [1122, 434]],
  'practice.webp': [[1206, 715], [1206, 715]],
  'ss-home.webp': [[1100, 369], [1100, 369]],
};
const img = (name, alt) => {
  const en = langCode !== 'ja';
  const [w, hgt] = IMGS[name][en ? 1 : 0];
  return h('img', {class: 'guideImg', src: 'guide/' + (en ? 'en/' : '') + name, alt, width: w, height: hgt});
};
const p = (key, text) => h('p', {}, t('guide.' + key, text));
const li = (key, text) => h('li', {}, t('guide.' + key, text));
const term = (key, name, text) => h('li', {}, h('b', {}, t('guide.' + key + 'Name', name)), ' ', t('guide.' + key, text));

export async function render(main, ctx){
  const sec = (id, ...body) => h('section', {class: 'card guideCard', id: 'guide_' + id},
    h('h2', {}, t('guide.s.' + id, SECTIONS.find(s => s[0] === id)[1])), ...body);
  const go = name => h('button', {class: 'guideGo', onclick: () => ctx.show(name)}, t('guide.go.' + name, {
    home: 'ホームを開く', recommend: 'プレイリストを開く', similar: '似ている人を開く', settings: '設定を開く'}[name]));
  main.append(
    h('div', {class: 'pageHead guideHead'}, h('h1', {}, t('guide.title', '使い方'))),
    h('p', {class: 'mute guideLead'}, t('guide.lead',
      'blnext は、BeatLeader の公開データから「次に遊ぶと総PP（有効PP）が伸びそうな曲」を選んで、Beat Saber のプレイリストにするアプリです。' +
      'ここでは、遊び方の流れと各画面の見方を説明します。')),
    h('nav', {class: 'guideToc', 'aria-label': t('guide.tocLbl', '使い方の目次')},
      SECTIONS.map(([id, name]) => h('button', {dataset: {target: id},
        onclick: () => document.getElementById('guide_' + id).scrollIntoView({block: 'start'})}, t('guide.s.' + id, name)))),

    sec('flow',
      h('ol', {class: 'guideSteps'},
        li('flow1', 'アプリを開きます。前回の取得から時間がたっていれば（初めは 12 時間）、BeatLeader から自動で最新のデータを取ります。上の帯の「更新」でいつでも取り直せます。'),
        li('flow2', '「プレイリスト」でリストを確かめます。難しさ違いのセット（着実・標準・チャレンジングなど）ごとに曲が選ばれています。'),
        li('flow3', '「Beat Saber に書き込む」か「ワンクリックで入れる」（BSManager）でゲームに入れます。全部のセットをまとめて入れることもできます。ゲームを起動する前に入れるのが確実です。'),
        li('flow4', 'ゲームのプレイリスト（Mod の PlaylistManager が要ります）から遊びます。推定はモディファイア無しで遊ぶ前提です。'),
        li('flow5', '遊び終わったらアプリを開き（開いたままなら「更新」を押し）、ホームの「前回のプレイリストの結果」で、伸びた曲と増えた総PP を確かめます。'),
        li('flow6', '次のリストは、プレイリストの画面の「作り直す」で作ります。全部のセットをまとめて作り直す時は、セットのタブの並びの右の「全部のセットを作り直す」を押します（ゲームに入れるのは別の操作です）。リストは作った時のまま残すので、データが変わって作り直すと曲が変わる時は、画面で知らせます。')),
      img('rec.webp', t('guide.recAlt', 'プレイリストの画面')),
      p('flowNote', '遊んだ曲は、伸びたかどうかに関係なく、しばらくリストに入れません（クールダウン）。毎回少しずつ違う曲で遊べます。'),
      h('div', {class: 'btnRow'}, go('recommend'))),

    // 画面と同じ並び（上から カードとタイル → 前回からの変化 → 上下の人と分布 → 前回のプレイリストの結果）
    sec('home',
      img('home-card.webp', t('guide.homeCardAlt', 'ホームのプロフィールのカードと数字のタイル')),
      h('ul', {class: 'guideTerms'},
        term('homeCard', 'プロフィールのカード', '名前・PP・世界順位・国内順位と、前回の出力からの差（「+14.39pp」「+16」など。上がった時がプラス）。' +
          '数字のタイルの左（狭い時は上）にあります。' +
          '丸い画像は BeatLeader・ScoreSaber のプロフィールの画像です（アプリが取ってきてためます。取れない時は名前の頭の1文字）。'),
        term('homeTiles', '国内順位・PP', '「先週から」と「前回の出力から」の変化。上下の人の表と国内の PP の分布は、「前回からの変化」の下に出します。'),
        term('homeChanges', '前回からの変化', '伸ばした曲（★・精度の伸び・ミスの数・曲の PP と総PP の増えなど）・抜いた人・抜かれた人。' +
          '伸ばした曲には、初めてクリアした曲（「初クリア」）とプレイリストの外で遊んだ曲も出ます。プレイリストの曲には「プレイリスト」の印が付き、見出しに「プレイリスト 3・ほか 2」のように内訳が出ます。' +
          'この欄と「前回のプレイリストの結果」の見出しの右端に小さく「blnext」と出るので、切り取って SNS に載せても何のアプリの画面か分かります。' +
          '伸ばした曲の列の幅は、列の右の端のつまみを左右に引いて決められます（次に開いた時も同じ幅。窓が狭い時は入る幅まで縮めます）。ダブルクリックで窓に合わせます。' +
          '抜いた人・抜かれた人は、カードの差と同じ「前回の出力から」の分です（出力した後にまだ更新していない時は、伸ばした曲と同じ時からの分）。' +
          '抜いた人・抜かれた人の数だけでは国内順位の差と合わない時は（順位が同じ時・上がった時も）、「抜かれた人」の列に「1,201位より上に 2人入りました」のように理由を出します。'),
        term('homeReview', '前回のプレイリストの結果', '前にゲームに入れたリストの曲ごとに、出した時の狙い（推定精度・総PP の見込み）と、今回の結果（精度・曲の PP・総PP）を並べます。' +
          '総PP は、最後に伸ばした日の分（「今日の分」など）と、出力してからの合計の2つです。同じリストを何日かに分けて遊んだ時、BeatLeader のプロフィールの増えと比べるのはその日の分です。セットごとにタブで切り替えます。'),
        term('homeReplay', '曲を押すと', '「自分が伸ばした曲」と「前回のプレイリストの結果」の曲を押すと、「自分のリプレイ」の行が出ます（もう一度押すと閉じます）。' +
          '「BeatLeader で見る」を押すと、そのプレイをブラウザで見られます（ScoreSaber も使う時は「ScoreSaber で見る」も）。')),
      img('home-changes.webp', t('guide.homeChangesAlt', 'ホームの「前回からの変化」')),
      img('home-review.webp', t('guide.homeReviewAlt', 'ホームの「前回のプレイリストの結果」')),
      h('div', {class: 'guideNote'},
        h('b', {}, t('guide.ppName', '「曲のPP」と「総PP」の違い')),
        p('pp', '総PP は、自己ベストの PP を高い順に並べ、上から ×1・×0.965・×0.965² …と重みを掛けて足した値です（BeatLeader の順位はこれで決まります）。' +
          '自分の上位の曲より PP の低い曲は、更新して曲の PP が増えても、総PP はほとんど増えません。このアプリが見込むのも、総PP の増えです。')),
      h('div', {class: 'btnRow'}, go('home'))),

    sec('recommend',
      h('ul', {class: 'guideTerms'},
        term('recSets', 'セット', 'リストの条件ごとのまとまり（タブ）。初めは難しさ違いの 3 つ（着実・標準・チャレンジング）。ワンセイバー用などを足せます。タブはドラッグで並べ替えられます。しばらく使わないセットは「アーカイブ」でしまっておけます（しまっている間はほかのセットのリストに影響せず、後で戻せます）。'),
        term('recEst', '推定精度', '次に遊んだ日に出せそうな精度。自分の記録と、順位の近い人の記録から求めます。'),
        term('recGain', '総PP', 'この曲で増える総PP の見込み。次に遊んだ日の一番はぶれるので、自己ベストを超える見込みも入れた平均です。推定精度が自己ベストより低くても、超える見込みの分だけ増えます。'),
        term('recClear', 'クリア', 'その日のうちにクリアできる見込み（BeatLeader の統計を公開にすると出ます）。'),
        term('recTags', '印', '「挑戦」は、これまでクリアしてきた曲より難しいか、ノーツの多い曲。「前回なし」は、前にゲームに入れたリストに無かった曲。')),
      img('rec-open.webp', t('guide.recOpenAlt', 'プレイリストの画面で曲を開いた所')),
      h('ul', {class: 'guideTerms'},
        term('recOpen', '曲を押すと', '推定の内訳・譜面の特徴（NJS・ノーツの多さ・難しさ）・自己ベストの JD を見られます。' +
          '「自分のリプレイ」の「BeatLeader で見る」（ScoreSaber も使う時は「ScoreSaber で見る」も）で自分のプレイをブラウザで見たり、譜面のランキングのページを開いたりもできます。'),
        term('recPlay', '曲の画像の ▶', '押すと、その曲をアプリの中で再生します（画面の下に、一時停止・位置・音量の操作が出ます）。' +
          '出るのは、出力先の Beat Saber のフォルダを選んであって、ゲームに入っている曲だけです。課題曲リスト・ホーム・似ている人の画面の曲でも同じです。'),
        term('recActs', '曲の操作', '「今回は外す」（アプリを閉じるまで）・「入れ替える」（次点の曲と）・「固定（次回にも引き継ぐ）」・「今後出さない」。'),
        term('recCond', '条件', '「難しさ」・★の範囲（下限を 0 にすると、更新した時に総PP が増えやすい★を自動で決めます）・曲数・クールダウンなど。変えるとそのセットだけ作り直します（クールダウンの値は、「ほかのセットと同じ曲」を「入れない」にしたセットどうしで共通です）。'),
        term('recOrder', '並び', '見出しを押す・ドラッグで並べ替えると、その順でゲームに入ります。')),
      h('div', {class: 'btnRow'}, go('recommend'))),

    // 課題曲リスト（v2.1.0。screens/practice.js）。点を取るためのセットとは別の物なので、プレイリストの節とは分けて書く
    sec('practice',
      p('practice', '練習したい曲・好きな曲・得意なマッパーの曲などを自分で集めておくと、その中から毎回プレイリストを作ります。' +
        '点を取るためのセットとは別の物で、クールダウンや「今後出さない」は課題曲リストには効きません（課題曲で遊んだ日は、点を取るためのセットのクールダウンには数えます）。'),
      img('practice.webp', t('guide.practiceAlt', '課題曲リストの画面')),
      h('ul', {class: 'guideTerms'},
        term('prMake', '作り方', 'プレイリストの画面のタブの並びの「＋ 課題曲リスト」を押し、名前を付けて作ります。'),
        term('prCollect', '曲の集め方', '「ゲームのプレイリストから…」（ゲームの中でお気に入りにした曲も選べます。読むだけで、ゲームの方は変わりません）・「ほかのセットから入れる…」・' +
          '「マッパー・曲名で探す…」でまとめて入れます。1曲ずつ入れる時は、プレイリスト・ホーム・似ている人の画面で曲を押して「課題曲に入れる」を押します。'),
        term('prPick', '選び方', '「しばらく遊んでいない順」（初めの設定）は、遊んだ曲だけが入れ替わり、遊ばなかった曲は次にも残ります。「伸びそうな順」は、増える総PP の見込みが大きい曲から入れます。' +
          '「半分ずつ」は、その両方から入れます。📌 を押した曲は、毎回必ず入ります。遊んだ後に「作り直す」を押すと、次のプレイリストになります。'),
        term('prDiffs', '難易度', '初めの設定では、集めるのは曲だけで、難易度はゲームの中で選びます。難易度まで決めたい時は、「条件」の「難易度」で、リストごとに変えられます。'),
        term('prUnranked', 'ランク外の曲', '入れられますが、★・推定精度・総PP は出ません。自己ベストと最後に遊んだ日は、プレイリストに入っている曲だけ、「更新」の時に BeatLeader に聞いて出します。'),
        term('prExport', 'ゲームに入れる', 'セットと同じ「Beat Saber に書き込む」か「ワンクリックで入れる」で入れます。「全部のセットを作り直す」「全部のセットを書き込む」などには、課題曲リストも入ります。' +
          'ゲームの中のプレイリスト名の頭には「[MY]」が付きます。')),
      h('div', {class: 'btnRow'}, go('recommend'))),

    sec('stats',
      p('stats', 'BeatLeader の統計が非公開だと、失敗や途中でやめた挑戦の記録を読めないので、クリアの見込みと、続けて同じ曲を出さない働き（クールダウン）が効きません。公開にするのがおすすめです。'),
      ...stats.howTo(),
      h('p', {class: 'mute small'}, t('stats.effect', 'オンにすると、挑戦の回数や失敗した記録、遊んだ日時をほかの人も見られるようになります。順位や PP は変わりません。いつでも戻せます。')),
      h('div', {class: 'btnRow'}, stats.openButton())),

    sec('similar',
      p('similar', '自分と精度の傾向が似ている人の一覧です。未プレイの曲の推定精度は、似ている人のその曲の結果を使って求めます。共通の曲での差も見られます（共通の曲を押すと、「自分のリプレイ」の行が出ます）。'),
      h('div', {class: 'btnRow'}, go('similar'))),

    sec('settings',
      h('ul', {class: 'guideTerms'},
        term('setCommon', '全部のセットで共通', 'プレイヤー・Beat Saber のフォルダ・比較する人の範囲・自動で取る間隔など。'),
        term('setPreset', 'セットごと', 'リストの条件・計算の数値・プレイリストの名前と画像。'),
        term('setScale', '文字の大きさ', '上の帯のスライダーで変えられます。'),
        term('setLang', '表示言語', '日本語と English。「自動」は Windows の表示言語に合わせます。ほかの言語は［言語パック…］から言語パックをインストールすると選べます。'),
        term('setAbout', 'このアプリについて', '版・更新の確認・不具合の報告。')),
      h('div', {class: 'btnRow'}, go('settings'))),

    // ScoreSaber（2026-12-09。ScoreSaber 対応の段階 3）。BeatLeader が前提で、ScoreSaber は設定で足す（ScoreSaber だけの人は対象外）
    sec('scoresaber',
      p('ss', 'BeatLeader に加えて ScoreSaber のランキングも上げたい時は、ScoreSaber のデータでもプレイリストを作れます（BeatLeader のプレイヤーを選んでいることが前提です）。' +
        '★・PP・順位は、ScoreSaber の今の順位（PPv3）の物です。'),
      // 始め方は ScoreSaber の準備の小さな画面（2026-12-13。web/js/sssetup.js）の流れ
      h('ol', {class: 'guideSteps'},
        li('ssStep1', 'ホームの見出しの右の「ScoreSaber も使う」を押します（新しい版にして初めて起動した時に一度だけ出る「ScoreSaber も使いますか？」の「準備する」、' +
          '初回の準備の最後の「ScoreSaber も使う」、設定の「ScoreSaber のプレイヤー」の「ScoreSaber の準備を開く」からも同じ画面が開きます）。'),
        li('ssStep2', '「BeatLeader の自分から探す」か、ScoreSaber の名前か ID で「探す」を押し、自分の行の「この人です」を押します。'),
        li('ssStep3', 'データの取得を待ちます（BeatLeader と一緒に ScoreSaber からも取ります。初回は 3〜5 分ほど）。途中で閉じても、次に開いた時に続きから進みます。'),
        li('ssStep4', 'ScoreSaber のデータの難しさ違いの 3 つのプレイリスト（着実・標準・チャレンジング）ができるので、「Beat Saber に書き込む」か「ワンクリックで入れる」でゲームに入れます。' +
          'BeatLeader のセットと設定はそのままです。次からは上の帯の「更新」で、BeatLeader と一緒に ScoreSaber からも取ります。')),
      h('ul', {class: 'guideTerms'},
        term('ssPlayer', 'ScoreSaber のプレイヤー', '設定の「全部のセットで共通」の「基本」で選びます。「BeatLeader の自分から探す」を押すと、BeatLeader と同じ ID の人か、' +
          'いなければ BeatLeader の名前で ScoreSaber を探します。名前か ID を入れて「探す」こともできます。「この人にする」を押すとすぐ取得を始め、その後は上の帯の「更新」で、' +
          'BeatLeader と一緒に ScoreSaber からも取ります（初回は 3〜5 分ほど）。'),
        term('ssSource', 'データの取り先', 'セットごとに BeatLeader か ScoreSaber か、両方（下の「BeatLeader＋ScoreSaber のセット」）かを選びます（設定の「セットごと」の一番上・「＋ セットを足す」・「難しさ違いのセットを作る」の小さな画面）。' +
          '★の目盛りが違う（同じ譜面でも★の数字が違います）ので、BeatLeader の★と ScoreSaber の★の間で切り替えると、★の範囲を切り替えた先のデータで入れ直します。'),
        term('ssBoth', 'BeatLeader＋ScoreSaber のセット', '両方でランクの曲だけから、BeatLeader と ScoreSaber の両方の総PP が増える曲を選ぶセットです。「＋ セットを足す」の小さな画面か、設定の「データの取り先」で「BeatLeader＋ScoreSaber」を選びます（「難しさ違いのセットを作る」では選べません）。' +
          '1回遊んだプレイが両方に入るので推定精度は1つで、★・増える総PP・国内順位は BL と SS を並べて出します（★の範囲は BeatLeader の★で決めます）。' +
          '「比べる用のセットどうしで同じ曲を入れない」をオンにすると、このセットが先に曲を選び、BeatLeader のセットと ScoreSaber のセットは、その曲を入れません。'),
        term('ssMarks', '印', 'ScoreSaber を使っている時は、セットのタブの名前の前に「BL」「SS」「BL+SS」の印が付きます。ゲームの中のプレイリスト名の頭には、いつも「[BL]」「[SS]」「[BL+SS]」が付きます' +
          '（BeatLeader のプレイリストも、書き出すと頭に [BL] が付きます。課題曲リストの頭は「[MY]」です）。「比べる用のセットどうしで同じ曲を入れない」で同じ曲を外すのは、同じ取り先のセットどうしと、BL+SS のセットの曲だけです（クールダウンの設定は、オンのセット全部で共通になります）。'),
        term('ssNot', 'ScoreSaber で出ない物', 'ScoreSaber には挑戦の記録と acc / pass / tech の評価が無いので、ScoreSaber のセットでは、クリアの見込みと ' +
          'BeatLeader の評価を出さず、それを使う設定の項目も隠します。自己ベストの JD と RT も出ません（BeatLeader のリプレイからだけ読むため）。続けて同じ曲を出さない働き（クールダウン）は、BeatLeader で遊んだ日と ScoreSaber で自己ベストを出した日を合わせて数えます。'),
        term('ssReplay', 'ScoreSaber のリプレイ', '曲を押すと出る「自分のリプレイ」の「ScoreSaber で見る」を押すと、ScoreSaber のページで自分のリプレイを見られます。' +
          'ScoreSaber には古いスコアのリプレイが残っていないことが多く、その時は「ScoreSaber にはリプレイが残っていません」と出ます。'),
        term('ssHome', 'ホームの切り替え', 'ScoreSaber のプレイヤーがある時は、ホームの一番上の「表示」で BeatLeader と ScoreSaber を切り替えます（選んだ方を覚えます）。' +
          'ScoreSaber の表示では、ScoreSaber の順位・PP・上下の人・伸ばした曲と、ScoreSaber のセットの「前回のプレイリストの結果」を出します（BL+SS のセットの結果は、どちらの表示にも出ます）。' +
          'ScoreSaber には自己ベストを超えなかったプレイの記録が無いので、自己ベストを出さなかった曲は「記録なし」になります。目標は設定の「ScoreSaber の目標の国内順位」です。' +
          '「blnext」の印の横と、プロフィールのカードの名前の下に、どちらの表示かが出ます。' +
          '切り替えのボタンとカードには BeatLeader・ScoreSaber のアイコンも付きます（初めて要った時にアプリが各サイトから取ってきて、手元にためます。取れない時は「BL」「SS」の印です）。')),
      img('ss-home.webp', t('guide.ssHomeAlt', 'ホームの ScoreSaber の表示')),
      p('ssSimilar', '似ている人の画面も、BeatLeader のセットと ScoreSaber のセットで別のタブになります（ScoreSaber の比較対象の人と比べます）。'),
      h('div', {class: 'btnRow'}, go('settings'))),

    sec('trouble',
      h('ul', {class: 'guideTerms'},
        term('trTwice', 'もう一度開いた時', '開いている窓が前に出ます（同じフォルダの blnext は 1 つしか開けません）。'),
        term('trNoList', 'リストができない', 'ランク曲のスコアが無いと作れません。BeatLeader の Mod を入れて、ランク曲を何曲か遊んでから「更新」を押してください。'),
        term('trReport', '不具合の報告', '設定 →「このアプリについて」→「不具合を報告」で GitHub の Issues のページが開きます（GitHub のアカウントが要ります）。' +
          '「ログのフォルダを開く」で開くフォルダのファイルを添えてもらえると、原因を調べやすくなります。ログには BeatLeader・ScoreSaber に問い合わせた URL（あなたやほかの人のプレイヤー ID と、プレイヤーを探した時に入れた名前）と、失敗した時はこのアプリのフォルダの場所が入ることがあります。'),
        term('trData', 'データの場所', '設定と取得したデータは blnext.exe の隣の config・data・logs・exports にあります。消す時はフォルダごと消してください。')))
  );
}
