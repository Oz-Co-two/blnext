// ホーム画面: 上から、プロフィールのカードと今の国内順位・PP・目標までの差のタイル、前回からの変化、上下の人と国内のPPの分布、
// 前回のプレイリストの結果（docs/spec.md の「画面仕様」）。カード・タイル・上下の人には「前回の出力から」（一番新しい出力の
// 時点の取得と比べた）の差も出す。
// ScoreSaber のプレイヤーがある時は、一番上に BeatLeader / ScoreSaber の表示の切り替えを出す（設定の home_source に覚える。サーバーの
// home が選んだ方の DB で作る。ScoreSaber 対応の段階 3）。ScoreSaber の表示では BeatLeader にしか無い物（統計の公開の知らせ・挑戦の回数・
// 譜面の pass/acc/tech・「伸びなかった」）を出さない。BeatLeader だけの人のホームは今までと同じ（切り替えも印も出さない。足したのは
// 見出しの右の小さな「ScoreSaber も使う」のボタンだけ＝ssStartButton）。
// 切り替えとカードの取り先の名前には BeatLeader・ScoreSaber の公式のアイコン（アプリが各サイトから取ってためる。無ければ「BL」「SS」の文字の印）
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { h, fmt, songCover } from '../util.js';
import { toast } from '../main.js';
import * as refresh from '../refresh.js';
import * as setup from '../setup.js';
import * as sssetup from '../sssetup.js';
import * as stats from '../stats.js';
import { srcMark, SRC_NAMES } from '../presets.js';
import { foldable } from '../replays.js';

let SRC = 'bl';         // 表示している取り先（サーバーの home の source）
let SHOW_SRC = false;   // 取り先の名前を出すか（切り替えがある＝ScoreSaber を使っている時だけ。blnext の印・振り返りのタブ・ScoreSaber のリプレイのボタン）
let MARKS = false;      // 振り返りのタブに BL/SS の印を出すか（プレイリストの画面のタブと同じ条件。サーバーの marks）
const ICONS = {};       // 取り先 → 公式のアイコンの data: URL（serve.py の home/srcicons。来た物だけ・アプリを開いている間覚える）
const isSs = () => SRC === 'ss';

export async function render(main, ctx){
  if(!ctx.status.playerId){
    main.append(h('section', {class: 'card empty'},
      h('h2', {}, t('home.noPlayer', 'プレイヤーが未設定です')),
      h('p', {}, t('home.noPlayerHint', 'BeatLeader のプレイヤーを名前か ID で探して選んでください。')),
      h('div', {class: 'btnRow'}, h('button', {class: 'primary', onclick: () => setup.open(ctx.status)}, t('home.toSetup', 'はじめの準備')),
        h('button', {onclick: () => ctx.show('settings')}, t('home.toSettings', '設定へ')))));
    return;
  }
  const d = await api('home');
  SRC = d.ok && d.source === 'ss' ? 'ss' : 'bl';
  SHOW_SRC = !!(d.ok && d.canSwitch);
  MARKS = !!(d.ok && d.marks);
  if(!d.ok || !d.hasData){
    const ss = isSs();   // ScoreSaber の表示: プレイヤーを選んだが、まだ ScoreSaber から取得していない
    main.append(...[sourceSwitch(d, ctx), h('section', {class: 'card empty'},
      h('h2', {}, refresh.running() ? t('home.loading', 'データを取得しています…')
        : ss ? t('home.noDataSs', 'ScoreSaber のデータがまだありません') : t('home.noData', 'まだデータがありません')),
      h('p', {class: 'mute'}, refresh.running()
        ? (ss ? t('home.loadingHintSs', 'BeatLeader と一緒に ScoreSaber からも取得します。初回は比較対象のスコアも取るので、3〜5分ほどかかります。')
          : t('home.loadingHint', '初回は比較対象（最大50人）のスコアを取得するので、1分ほどかかります。'))
        : ss ? t('home.noDataHintSs', '「更新」を押すと、BeatLeader と一緒に ScoreSaber からも取得します。上の切り替えで BeatLeader の表示に戻せます。')
          : t('home.noDataHint', '「更新」を押すと BeatLeader から取得します。')),
      refresh.running() ? null : h('button', {class: 'primary', onclick: () => refresh.start()}, t('home.refresh', '更新')))].filter(Boolean));
    loadSrcIcons(main);
    return;
  }
  const me = d.me;
  main.append(...[   // null（警告が無い時）は DOM の append に渡すと "null" の文字になるので除く
    sourceSwitch(d, ctx),
    h('div', {class: 'pageHead'},
      h('h1', {}, tf('home.hello', '{name} さんの今', {name: me.name})),
      h('span', {class: 'mute when'}, d.dataAt ? tf('home.dataAt', '{t} 時点のデータ', {t: when(d.dataAt)}) : ''),
      ssStartButton(d, ctx)),
    // 統計の公開は BeatLeader の設定（ScoreSaber の表示には関係が無い）
    !isSs() && ctx.status.statsPrivate && ctx.status.statsNotice ? statsNotice(ctx) : null,
    d.ppCheck && !d.ppCheck.ok ? h('div', {class: 'warn'}, isSs()
      ? tf('home.ppMismatchSs', '保存しているスコアから計算した総PP（{calc}）が ScoreSaber の値（{api}）と合いません。PP の計算がずれている可能性があります。',
        {calc: fmt(d.ppCheck.calc, 2), api: fmt(d.ppCheck.api, 2)})
      : tf('home.ppMismatch', '保存しているスコアから計算した総PP（{calc}）が BeatLeader の値（{api}）と合いません。PP の計算がずれている可能性があります。',
        {calc: fmt(d.ppCheck.calc, 2), api: fmt(d.ppCheck.api, 2)})) : null,
    // 並びは 今の自分（カードとタイル）→ 前回からの変化 → 上下の人と分布 → 前回のプレイリストの結果（2026-12-12 の利用者の要望。
    // それまでは前回のプレイリストの結果が一番上＝2026-11-01 の要望）
    // プロフィールのカード（左）と数字のタイル（右に 2×2。狭い時はカードの下）
    h('div', {class: 'homeTop'}, profileCard(d), tiles(d)),
    changes(d),
    h('div', {class: 'grid2'}, neighbors(d), distribution(d)),
    d.review ? review(d.review) : null,
    h('div', {class: 'cta'}, h('button', {class: 'primary', onclick: () => ctx.show('recommend')}, t('home.toRec', 'プレイリストを見る'))),
  ].filter(Boolean));
  watchChg(main.querySelector('.chgGrid'));   // 前回からの変化の枠の高さ（描いた後に行の高さを測る）
  loadAvatar(main.querySelector('.profCard'));   // アバターは描いた後に別に読む（取りに行くと数秒かかることがある。待たない）
  loadSrcIcons(main);                           // 公式のアイコンも同じ（ScoreSaber を使う時だけ）
}

/** BeatLeader / ScoreSaber の表示の切り替え（ScoreSaber のプレイヤーがある時だけ。無ければ null）。選んだ方はサーバーの設定 home_source に
 *  覚える（次に開いた時も同じ表示）。見た目はセットのタブと同じ丸いボタン（印は公式のアイコンか「BL」「SS」の文字＝srcBadge と名前） */
function sourceSwitch(d, ctx){
  if(!d.ok || !d.canSwitch) return null;
  const opt = src => {
    const on = d.source === src, mark = srcBadge(src);
    return h('button', {class: 'presetTab' + (on ? ' on' : ''), role: 'tab', 'aria-selected': on ? 'true' : 'false', dataset: {source: src},
      onclick: async () => {
        if(on) return;
        const r = await api('settings/save', {changes: {home_source: src}});
        if(!r.ok){ toast(tf('home.srcErr', '切り替えられませんでした（{e}）', {e: r.error}), 'err'); return; }
        ctx.show('home');
      }}, mark, SRC_NAMES[src]);
  };
  return h('div', {class: 'presetTabs homeSrc', role: 'tablist'},
    h('span', {class: 'presetLbl mute small', title: t('home.srcTip', 'ホームに出すランキングを選びます。プレイリストのセットごとの取り先とは別です')},
      t('home.srcLbl', '表示')), opt('bl'), opt('ss'));
}

/** ScoreSaber の準備（web/js/sssetup.js）のボタン。見出しの右に小さく1つだけ（BeatLeader だけの人の画面に足す物なので控えめに）。
 *  出すのは、ScoreSaber のプレイヤーが無く「使わない」と答えていない時（'start'）と、準備の途中で閉じた時（'resume'）だけ（serve.py の _ss_start）。
 *  ScoreSaber を設定し終えたら出さない（代わりに上の切り替えが出る） */
function ssStartButton(d, ctx){
  if(!d.ssStart) return null;
  const resume = d.ssStart === 'resume';
  return h('button', {class: 'small ssStart', dataset: {state: d.ssStart},
    title: resume ? t('home.ssResumeTip', 'ScoreSaber の準備の続き（データの取得・ScoreSaber の3つのプレイリスト）')
      : t('home.ssStartTip', 'BeatLeader に加えて、ScoreSaber のデータでもプレイリストを作ります（ScoreSaber のプレイヤーを選ぶ → 取得 → 3つのプレイリスト）'),
    onclick: () => sssetup.open(ctx.status, resume)},
  resume ? t('home.ssResume', 'ScoreSaber の準備を続ける') : t('home.ssStart', 'ScoreSaber も使う'));
}

/** BeatLeader の統計が非公開の時の知らせ（web/js/stats.js）。公開を確かめたら取り直す。ここからはオフにできない（止めるのは設定だけ） */
function statsNotice(ctx){
  const el = h('div', {class: 'warn statsNotice'},
    h('div', {class: 'statsNoticeText'}, h('div', {}, t('home.statsPrivate', 'BeatLeader の統計が非公開のため、クリアの見込みとクールダウンが効いていません。')),
      h('div', {class: 'small'}, stats.offHint())),
    h('span', {class: 'btnRow'},
      h('button', {class: 'small statsHow', onclick: () => stats.dialog(async () => {
        ctx.status.statsPrivate = false;
        el.remove();
        refresh.start();
      })}, t('home.statsHow', '公開にする方法'))));
  return el;
}

/** 「前回の出力から」の比べる元（一番新しい出力の時点の取得）。出力が無い・出力の前に取得していなければ null */
const sinceExport = d => d.sinceExport && d.sinceExport.at ? d.sinceExport : null;

/** 「前回の出力から」の説明（いつの出力の、いつの取得と比べているか） */
function sinceTip(se){
  return tf('home.sinceExportTip', '前回の出力（{e}。どのセットでも一番新しい出力）の時点で一番新しい取得（{a}）の順位・PP と、今の差です。',
    {e: when(se.exportAt), a: when(se.at)});
}

// 時刻の表示。表示する要素には class "when" を付ける（画面の比較のテストが隠す。撮るたびに変わるため。tests/visual）
function when(ts){
  const x = new Date(ts * 1000);
  return x.toLocaleString('ja-JP', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'});
}

/** 変化の表示。good は「上がった＝良い」の時 true。色だけに頼らず矢印も付ける */
function delta(v, digits, good, unit = ''){
  if(v == null || !Number.isFinite(v) || Math.abs(v) < Math.pow(10, -digits) / 2) return h('span', {class: 'delta flat'}, '±0' + unit);
  const up = v > 0;
  return h('span', {class: 'delta ' + (up === good ? 'good' : 'bad')}, (up ? '▲ ' : '▼ ') + fmt(Math.abs(v), digits) + unit);
}

function tile(label, value, ...subs){
  return h('div', {class: 'tile'}, h('div', {class: 'tileLbl'}, label), h('div', {class: 'tileVal'}, value),
    subs.filter(Boolean).map(s => s.classList && s.classList.contains('tileSub') ? s : h('div', {class: 'tileSub'}, s)));
}

// プロフィールのカード。X などに貼るために、ここだけを切り取って1枚の画像にする（2026-12-12 の利用者の要望「BeatLeader のプロフィールの
// 窓のように、何ポイント増えたか・世界と国内で何位上がったかが、プラマイの数字で横に出てくるように。BLNext のロゴが見えるように。
// あまり横長にならない形で」）。上にアバターと名前、大きく PP と差、世界順位・国内順位と差、下に比べる元と blnext のロゴ。
// 差は「前回の出力から」だけ（タイルの2行目と同じ比べる元＝core/views.py の _at_export。利用者と決めた）。出力が無い・出力の前に
// 取得していなければ差は出さない（値だけ）。差は BeatLeader の窓と同じ「+14」「−3」（上がった＝プラス。0 は「±0」。色だけに頼らない）。
// 国は国のコードの札（絵文字の国旗は Windows の WebView2 では「JP」の文字になる。外の国旗の画像も使わない）。
// 取り先の名前は ScoreSaber を使う時だけ（BeatLeader だけの人の画面を変えない）。大きさは CSS の .profCard（横長にしない・狭い時も
// 引き伸ばさない）。アバターは描いた後に loadAvatar が読み、来るまで・無い時は名前の頭の1文字の丸
function profileCard(d){
  const me = d.me, se = sinceExport(d);
  const cc = (me.country || '').toUpperCase();
  const rank = v => v != null ? '#' + fmt(v) : '—';
  // 順位の差は「前の順位 − 今の順位」（上がった＝プラス）。比べる元の回にその値が無ければ「—」
  const rankDelta = (old, now) => se ? signed(old != null && now != null ? old - now : null, 0) : null;
  const row = (key, label, value, delta) => [h('span', {class: 'profLbl', dataset: {key}}, label), h('span', {class: 'profVal', dataset: {key}}, value),
    h('span', {class: 'profDelta', dataset: {key}}, delta)];
  return h('section', {class: 'card profCard', dataset: {source: SRC}},
    h('div', {class: 'profHead'},
      h('span', {class: 'profAvatar', 'aria-hidden': 'true'}, h('span', {class: 'profInitial'}, initial(me.name))),
      h('div', {class: 'profWho'},
        h('div', {class: 'profName', title: me.name}, me.name),
        SHOW_SRC ? h('div', {class: 'profSrc'}, srcBadge(SRC), h('span', {class: 'profSrcName'}, SRC_NAMES[SRC])) : null)),
    h('div', {class: 'profPp'},
      h('span', {class: 'profPpVal'}, fmt(me.pp, 2), h('small', {}, 'pp')),
      se ? signed(me.exportPp != null && me.pp != null ? me.pp - me.exportPp : null, 2, 'pp') : null),
    h('div', {class: 'profRanks'},
      row('world', t('home.profWorld', '世界'), rank(me.rank), rankDelta(me.exportRank, me.rank)),
      row('country', [t('home.profCountry', '国内'), cc ? h('span', {class: 'profCc', title: t('home.profCcTip', '国・地域のコード')}, cc) : null],
        rank(me.countryRank), rankDelta(me.exportCountryRank, me.countryRank))),
    h('div', {class: 'profFoot'},
      se ? h('span', {class: 'profSince', title: sinceTip(se)}, t('home.profSincePre', '前回の出力（'), h('span', {class: 'when'}, when(se.exportAt)),
        t('home.profSincePost', '）から'))
        : h('span', {class: 'profSince'}, t('home.profSinceNone', '差は、出力した後に更新すると出ます')),
      h('span', {class: 'profBrand'}, h('img', {src: '/icons/app.svg', alt: '', width: 16, height: 16}), 'blnext')));
}

/** 名前の頭の1文字（アバターが無い時の丸）。絵文字など2つの符号で1文字の物も分けない */
function initial(name){
  return (Array.from(String(name || '').trim())[0] || '?').toUpperCase();
}

/** プロフィールのカードの差（BeatLeader のプロフィールの窓と同じ「+14.39pp」「−3」。0 は「±0」・値が無ければ「—」）。上がった＝プラス＝緑 */
function signed(v, digits, unit = ''){
  if(v == null || !Number.isFinite(v)) return h('span', {class: 'delta flat'}, '—');
  if(Math.abs(v) < Math.pow(10, -digits) / 2) return h('span', {class: 'delta flat'}, '±0' + unit);
  return h('span', {class: 'delta ' + (v > 0 ? 'good' : 'bad')}, (v > 0 ? '+' : '−') + fmt(Math.abs(v), digits) + unit);
}

/** アバター（serve.py の home/avatar。アプリが BeatLeader・ScoreSaber から取ってきてためた画像の data: URL。画面の CSP は外の画像を
 *  読めない）。来たら名前の頭の1文字の丸の上に重ねる。答えが来る前に取り先を切り替えた・ほかの画面に移った時は使わない */
async function loadAvatar(card){
  if(!card) return;
  const src = SRC;
  const r = await api('home/avatar');
  if(!r.ok || !r.avatar || r.source !== src || SRC !== src || !card.isConnected) return;
  const box = card.querySelector('.profAvatar');
  const img = h('img', {alt: '', draggable: 'false', onload: () => box.classList.add('has'), onerror: () => img.remove()});
  img.src = r.avatar;
  box.append(img);
}

/** 取り先の印（ScoreSaber を使う時の、ホームの切り替えとプロフィールのカード。名前の文字の左に置く）。公式のアイコン（アプリが各サービスの
 *  サイトから取ってためた物＝ICONS。他社のロゴは配る物に入れない）があればそれ、無い・まだの時は「BL」「SS」の文字の印（presets.js の
 *  srcMark）。名前の文字が隣にあるので、色だけで分ける形にはならない（alt は空） */
function srcBadge(src){
  if(ICONS[src]){
    const img = h('img', {class: 'srcIcon', src: ICONS[src], alt: '', draggable: 'false', dataset: {src},
      onerror: () => { delete ICONS[src]; img.replaceWith(srcBadge(src)); }});
    return img;
  }
  const mark = srcMark(src);
  mark.removeAttribute('title');   // セットのタブ向けの説明（「〜のデータで作るセット」）なので外す
  mark.dataset.src = src;
  return mark;
}

/** 公式のアイコン（serve.py の home/srcicons）を読み、来た物で文字の印を置き換える。ホームを描いた後に別に呼ぶ（初めては取りに行くので
 *  数秒かかることがある。待たない）。ScoreSaber を使わない人は呼ばない。両方そろっていれば読み直さない（来なかった物は次に開いた時にまた
 *  聞く。サーバーは取れなかった URL をしばらく取りに行かない） */
async function loadSrcIcons(main){
  if(!SHOW_SRC || (ICONS.bl && ICONS.ss)) return;
  const r = await api('home/srcicons');
  if(!r.ok || !r.icons) return;
  for(const src of ['bl', 'ss']){
    const u = r.icons[src];
    if(typeof u === 'string' && u.startsWith('data:image/png;base64,')) ICONS[src] = u;
  }
  if(!main.isConnected) return;
  main.querySelectorAll('.homeSrc .srcMark[data-src], .profSrc .srcMark[data-src]').forEach(m => {
    if(ICONS[m.dataset.src]) m.replaceWith(srcBadge(m.dataset.src));
  });
}

// 国内順位・PP・世界順位のタイルは「先週から」（BeatLeader の先週の値）と「前回の出力から」の差（1週間に何回も遊ぶので、今回どう
// だったかが分かるように。2026-11-01 の利用者の要望）
function tiles(d){
  const me = d.me, tg = d.target, se = sinceExport(d);
  const lw = t('home.vsLastWeek', '先週から');
  const fromExport = (old, v) => se ? h('div', {class: 'tileSub sinceExp', title: sinceTip(se)},
    t('home.vsExport', '前回の出力から'), ' ', old != null ? v() : '—') : null;
  return h('div', {class: 'tiles'},
    tile(t('home.countryRank', '国内順位'), '#' + fmt(me.countryRank),
      h('span', {}, lw, ' ', me.lastWeekCountryRank ? delta(me.lastWeekCountryRank - me.countryRank, 0, true) : '—'),
      fromExport(me.exportCountryRank, () => delta(me.exportCountryRank - me.countryRank, 0, true))),
    tile(t('home.pp', 'PP'), fmt(me.pp, 2), h('span', {}, lw, ' ', me.lastWeekPp ? delta(me.pp - me.lastWeekPp, 2, true) : '—'),
      fromExport(me.exportPp, () => delta(me.pp - me.exportPp, 2, true))),
    tile(t('home.worldRank', '世界順位'), '#' + fmt(me.rank),
      h('span', {}, lw, ' ', me.lastWeekRank ? delta(me.lastWeekRank - me.rank, 0, true) : '—'),
      fromExport(me.exportRank, () => delta(me.exportRank - me.rank, 0, true))),
    tile(tf('home.toTarget', '目標 {rank}位まで', {rank: fmt(tg.rank)}),
      tg.gap == null ? '—' : (tg.gap > 0 ? '+' + fmt(tg.gap, 2) : t('home.reached', '到達')),
      tg.name ? h('span', {}, tf('home.targetWho', '{rank}位は {name}（{pp}）', {rank: fmt(tg.rank), name: tg.name, pp: fmt(tg.pp, 2)}))
        : t('home.targetUnknown', '目標の順位の人を取得していません')));
}

// 上下の人。右の2列は前回の出力（どのセットでも一番新しい出力）の時点からの国内順位と PP の変化（自分の行も。順位は上がって
// いなくても PP は増えている、が見えるように）。出力が無い・出力の前に取得していなければ2列は出さない
function neighbors(d){
  const se = sinceExport(d);
  const rows = d.neighbors.map(n => h('tr', {class: n.self ? 'me' : ''},
    h('td', {class: 'num'}, '#' + fmt(n.countryRank)),
    h('td', {class: 'name'}, n.name),
    h('td', {class: 'num'}, fmt(n.pp, 2)),
    h('td', {class: 'num'}, n.self ? '' : (n.diff > 0 ? '+' : '') + fmt(n.diff, 2)),
    se ? [h('td', {class: 'num'}, n.rankMove == null ? '—' : delta(n.rankMove, 0, true)),
      h('td', {class: 'num'}, n.ppMove == null ? '—' : delta(n.ppMove, 2, true))] : null));
  const th = (label, attrs = {}) => h('th', attrs, label);
  const fixed = [th(t('home.th.rank', '国内'), {class: 'num', rowspan: 2}), th(t('home.th.name', '名前'), {rowspan: 2}),
    th(t('home.th.pp', 'PP'), {class: 'num', rowspan: 2}), th(t('home.th.diff', '自分との差'), {class: 'num', rowspan: 2})];
  const head = se
    ? [h('tr', {}, fixed, th(t('home.th.sinceExport', '前回の出力から'), {class: 'grp', colspan: 2, title: sinceTip(se)})),
      h('tr', {}, th(t('home.th.rankMove', '順位'), {class: 'num'}), th(t('home.th.ppMove', 'PP'), {class: 'num'}))]
    : [h('tr', {}, fixed.map(x => { x.removeAttribute('rowspan'); return x; }))];
  return h('section', {class: 'card'},
    h('div', {class: 'cardHead'}, h('h2', {}, tf('home.neighbors', '上下 {n} 人', {n: (d.neighbors.length - 1) / 2 | 0})),
      se ? h('span', {class: 'mute small when', title: sinceTip(se)}, tf('home.sinceExport', '前回の出力 {t} から', {t: when(se.exportAt)}))
        : h('span', {class: 'mute small'}, t('home.sinceExportNone', '出力した後の更新から、前回の出力からの変化も出します'))),
    h('table', {class: 'list nbTable'}, h('thead', {}, head), h('tbody', {}, rows)));
}

// 国内のPPの分布（横軸 PP・縦軸 人数）。自分と目標順位の位置に線を引く。系列は1つなので凡例は無し（見出しが名前）
function distribution(d){
  const W = 560, H = 230, L = 34, R = 12, T = 30, B = 26;
  const pps = d.poolPp.filter(Number.isFinite);
  const card = h('section', {class: 'card chartCard'},
    h('div', {class: 'cardHead'}, h('h2', {}, t('home.dist', '周辺の PP の分布')),
      h('span', {class: 'mute small'}, tf('home.distN', '取得した {n} 人', {n: pps.length}))));
  if(pps.length < 5){ card.append(h('p', {class: 'mute'}, t('home.distFew', '人数が少ないので分布を出せません。'))); return card; }
  let lo = Math.min(...pps), hi = Math.max(...pps);
  const step = niceStep((hi - lo) / 24);
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step + (hi % step === 0 ? step : 0);
  const n = Math.max(1, Math.round((hi - lo) / step));
  const bins = new Array(n).fill(0);
  for(const p of pps) bins[Math.min(n - 1, Math.floor((p - lo) / step))]++;
  const maxC = Math.max(...bins);
  const yMax = niceCeil(maxC);
  const x = v => L + (v - lo) / (hi - lo) * (W - L - R);
  const y = c => H - B - c / yMax * (H - T - B);
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('class', 'chart');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', t('home.dist', '周辺の PP の分布'));
  const el = (tag, attrs, text) => {
    const e = document.createElementNS(NS, tag);
    for(const k in attrs) e.setAttribute(k, attrs[k]);
    if(text != null) e.textContent = text;
    svg.append(e);
    return e;
  };
  // 目盛り（縦: 人数、横: PP）。線は細く控えめに
  for(const c of [0, yMax / 2, yMax]){
    el('line', {x1: L, x2: W - R, y1: y(c), y2: y(c), class: 'grid'});
    el('text', {x: L - 6, y: y(c) + 4, class: 'tick', 'text-anchor': 'end'}, fmt(c));
  }
  const xt = niceStep((hi - lo) / 5);
  for(let v = Math.ceil(lo / xt) * xt; v <= hi; v += xt){
    el('text', {x: x(v), y: H - 8, class: 'tick', 'text-anchor': 'middle'}, fmt(v));
  }
  // 棒（太さは24pxまで・隣と2pxあける・上の角だけ丸める）
  const slot = (W - L - R) / n, bw = Math.min(24, slot - 2);
  const tip = h('div', {class: 'tip'});
  bins.forEach((c, i) => {
    const x0 = L + i * slot + (slot - bw) / 2;
    if(c > 0){
      const top = y(c), r = Math.min(4, (H - B - top) / 2, bw / 2);
      el('path', {class: 'bar', d: `M${x0},${H - B}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + bw - r}Q${x0 + bw},${top} ${x0 + bw},${top + r}V${H - B}Z`});
    }
    const hit = el('rect', {x: L + i * slot, y: T, width: slot, height: H - T - B, class: 'hit'});
    const a = lo + i * step;
    hit.addEventListener('mouseenter', () => {
      tip.textContent = tf('home.distTip', '{a}〜{b} PP：{c}人', {a: fmt(a), b: fmt(a + step), c});
      tip.style.left = (x(a + step / 2) / W * 100) + '%';
      tip.classList.add('on');
    });
    hit.addEventListener('mouseleave', () => tip.classList.remove('on'));
  });
  // 自分と目標の線（ラベルは文字の色、線の脇に名前と値）
  const mark = (v, cls, label) => {
    if(v == null || v < lo || v > hi) return;
    el('line', {x1: x(v), x2: x(v), y1: T - 6, y2: H - B, class: 'ref ' + cls});
    const anchor = x(v) > W - 120 ? 'end' : 'start';
    el('text', {x: x(v) + (anchor === 'end' ? -5 : 5), y: cls === 'me' ? T - 14 + 8 : T + 6, class: 'refLbl', 'text-anchor': anchor}, label);
  };
  mark(d.me.pp, 'me', tf('home.distMe', '自分 {pp}', {pp: fmt(d.me.pp)}));
  if(d.target.pp != null) mark(d.target.pp, 'target', tf('home.distTarget', '{rank}位 {pp}', {rank: d.target.rank, pp: fmt(d.target.pp)}));
  card.append(h('div', {class: 'chartWrap'}, svg, tip));
  return card;
}

function niceStep(raw){
  const p = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1e-9))));
  for(const m of [1, 2, 2.5, 5, 10]) if(raw <= m * p) return m * p;
  return 10 * p;
}
function niceCeil(v){
  if(v <= 4) return Math.max(2, Math.ceil(v / 2) * 2);
  const s = niceStep(v / 2);
  return Math.ceil(v / s) * s;
}

/** スクリーンショット用の小さな印（アイコンと「blnext」）。「自分が伸ばした曲」の列の見出しと「前回のプレイリストの結果」の見出しの右端に
 *  置き、その所だけを切り取って X などに載せた時に、何のアプリの画面か分かるようにする（2026-11-29 の利用者の要望）。控えめな色・大きさ（CSS の .brandMark） */
// ScoreSaber を使っている時（ホームの切り替えがある時）は、どちらの表示か分かるように取り先の名前も添える（BeatLeader だけの人は今までどおり）
const brand = () => h('span', {class: 'brandMark'}, h('img', {src: '/icons/app.svg', alt: '', width: 13, height: 13}), 'blnext',
  SHOW_SRC ? h('span', {class: 'brandSrc'}, '· ' + SRC_NAMES[SRC]) : null);

// 3列（伸ばした曲・抜いた人・抜かれた人）は、それぞれ高さに上限のある枠に入れ、長ければ枠の中でスクロールする（リウェイトの後に
// 抜かれた人が130人並んだ）。枠の高さは3列で一番長い列にそろえる（CSS の .chgGrid・.chgBox）。上限は「伸ばした曲が10曲入る高さ」で、
// 行の高さ（狭いと曲の行は2段・3段になる）から測って決める（fitChg）
// 伸ばした曲は、曲の PP の増えと総PP（重み付きの合計）の増えを並べる。曲の PP が大きく増えても、自分の上位の曲に入らなければ総PP は
// ほとんど増えない（2026-11-09 の利用者の要望。求め方は core/views.py の _improved_since＝振り返りの表の「総PP」と同じ）。
// 伸ばした曲には初クリアも入れ、プレイリストの曲（そのプレイの時点で、どれかのセットの一番新しい出力に入っていた曲）に印を付ける。
// 見出しには「プレイリスト n・ほか m」の内訳（2026-11-29 の利用者の要望「プレイリストとそれ以外で、伸びた曲全部を表示してほしい」）。
// 区分で2つの枠に分けず、1つの並びに印にしたのは、この列を1枚のスクリーンショットにして載せることがあるため。
// 並びは曲ごとの総PP の増えの大きい順（同じなら新しい順。2026-12-08 の利用者の要望「増えた有効 PP 順に」）で、core/views.py の
// _improved_since が決めた順のまま出す
function changes(d){
  // since は比べる時点があるか（無ければ「次の更新から」）、sub は見出しの下の日付（人の列だけ）
  const col = (key, title, since, count, items, render, {extra = [], mark = null, sub = null, note = null} = {}) => h('div', {class: 'chgCol', dataset: {key}},
    h('div', {class: 'chgHead'}, h('h3', {}, title, items.length ? [' ', h('span', {class: 'chgCount'}, count), ...extra] : null, mark), sub),
    h('div', {class: 'chgBox'}, items.length ? [note, h('ul', {class: 'chg'}, items.map(render))]
      : note || h('p', {class: 'mute small'}, since ? t('home.chgNone', 'ありません') : t('home.chgFirst', '次の更新から表示します'))));
  const totalGain = h('span', {class: 'chgGain', title: t('home.chgGainAllTip',
    '伸ばした曲（初めてクリアした曲も）を全部入れた時の総PP（重み付きの合計）の増え')},
    t('home.chgGainAll', '総PP'), ' ', delta(d.improvedGain, 2, true));
  const person = x => h('li', {}, h('span', {class: 'name'}, x.name), h('span', {class: 'num mute'}, '#' + fmt(x.countryRank)));
  const people = (key, title, items, note) => col(key, title, d.peopleSince, tf('home.chgCount', '{n}人', {n: items.length}), items, person,
    {sub: peopleSince(d), note});
  const grid = h('div', {class: 'chgGrid'},
    col('improved', t('home.improved', '自分が伸ばした曲'), d.prevAt, [tf('home.chgSongs', '{n}曲', {n: d.improved.length}), improvedSplit(d.improved)],
      d.improved, improvedSong, {extra: [' ', totalGain], mark: brand()}),
    people('passed', t('home.passed', '抜いた人'), d.passed),
    people('passedBy', t('home.passedBy', '抜かれた人'), d.passedBy, rankWhy(d.rankWhy, !d.passedBy.length)));
  chgWidth(grid, d.improvedWidth);
  return h('section', {class: 'card'},
    h('div', {class: 'cardHead'}, h('h2', {}, t('home.changes', '前回からの変化')),
      d.prevAt ? h('span', {class: 'mute small when'}, tf('home.improvedSince', '伸ばした曲は {t} から', {t: when(d.prevAt)})) : null),
    grid);
}

/** 抜いた人・抜かれた人の列の見出しに出す、数え始めた時（core/views.py の _people）。ふだんは「前回の出力から」＝カードの差と同じ期間で、書く時刻も
 *  カードと同じ出力の時刻。出力した後にまだ更新していない時などは、伸ばした曲と同じ時からで、その取得の時刻を書く（2026-12-24 の利用者の指摘） */
function peopleSince(d){
  const p = d.peopleSince, se = sinceExport(d);
  if(!p) return null;
  const tip = tf('home.peopleSpanTip', '{a} の更新の国内順位と、{b} の更新の国内順位を比べています。', {a: when(p.at), b: when(p.to)});
  return h('div', {class: 'chgSince mute small when',
    title: p.exportAt || (se && se.at < d.dataAt) ? tip : tip + '\n' + t('home.peopleWaitTip', '出力した後に更新すると、前回の出力から数えます。')},
  p.exportAt ? tf('home.peopleExport', '前回の出力（{t}）から', {t: when(p.exportAt)}) : tf('home.since', '{t} から', {t: when(p.at)}));
}

// 国内順位の動きの理由（core/views.py の _rank_why。2026-12-17 の利用者の要望「ずれがあるときだけ、抜かれた人の欄の中に」）。国内順位は自分の上下の
// ページだけを取るので、範囲の外で人が増えると、抜かれた人がいないのに下がり、減ると、抜かれたのに同じ順位のまま・抜いた人数より上がる（下がった時だけでなく、2 つの列の人数と順位の動きが合わなければいつも出す）。取得した範囲を順位の数字で示して短く出し（「範囲の外で動いた」のような
// 大ざっぱな文にしない）、細かい事（比べた更新・いなくなった人の名前・分からない事）は文に指を置くと出る。2 つの列と同じ期間の合計で、入った人も
// いなくなった人も出すので、抜かれた人 − 抜いた人 と文の数を足すとカードの順位の差になる。一覧に人がいれば一覧の上に置き、いなければ（empty）「ありません」の
// 代わりに出す（範囲の外で抜かれたかもしれないので「ありません」はうそになる＝利用者の指摘。「〜位の中にはいません」も、言い切れる w.none の時だけ）
const WHY_NAMES = 3;   // 1つの文に出す名前の数（残りは「ほか n人」。全員は文に指を置くと出る）

function rankWhy(w, empty){
  if(!w) return null;
  const v = {a: fmt(w.from), b: fmt(w.to), lo: fmt(w.lo), hi: fmt(w.hi)}, sep = t('ui.sep', '・'), lines = [];
  const names = rows => rows.map(x => tf('home.why.who', '{rank}位 {name}', {rank: fmt(x.countryRank), name: x.name}));
  const span = tf('home.why.span', '{a} の更新から {b} の更新までの、国内順位の動きです', {a: when(w.since), b: when(w.at)});
  const rest = w.rest && (w.out || w.inNew.length || w.inGone.length) ? t('home.why.restTip', '取得している間に順位が動いたため、人数を足しても順位の動きと合わない分があります（内訳は分かりません）') : '';
  const add = (text, ...tips) => lines.push({text, tip: [span, ...tips, rest].filter(Boolean).join('\n')});
  const who = rows => names(rows.slice(0, WHY_NAMES)).join(sep) + (rows.length > WHY_NAMES ? tf('home.why.more', ' ほか{n}人', {n: fmt(rows.length - WHY_NAMES)}) : '');
  const none = empty && w.none, same = w.from === w.to;
  // 「いなくなりました」の行が続く時は、だれの事か分かるように書く（「中にはいません」に続くと、同じ人の事に読める）
  if(none) lines.push({tip: null, text: w.out < 0 || w.inGone.length ? tf('home.why.noneBy', '{lo}〜{hi}位の中に、抜かれた人はいません', v)
    : tf('home.why.none', '{lo}〜{hi}位の中にはいません', v)});
  if(w.out > 0) add(tf('home.why.out', '{lo}位より上に {n}人入りました', {lo: v.lo, n: fmt(w.out)}));
  if(w.out < 0) add(tf('home.why.outGone', '{lo}位より上から {n}人いなくなりました', {lo: v.lo, n: fmt(-w.out)}));
  if(w.inNew.length) add(tf('home.why.inNew', '範囲の中に {n}人入りました（{who}）', {n: fmt(w.inNew.length), who: who(w.inNew)}),
    t('home.why.inNewTip', 'ランキングに戻ってきた人か、範囲の下から上がってきた人です（どちらかは分かりません）'),
    w.inNew.length > WHY_NAMES ? names(w.inNew).join(sep) : '');
  if(w.inGone.length) add(tf('home.why.inGone', '範囲の中から {n}人いなくなりました', {n: fmt(w.inGone.length)}),
    t('home.why.inGoneTip', 'ランキングからいなくなった人か、範囲の下へ下がった人です（どちらかは分かりません）'),
    tf('home.why.inGoneWho', '前の順位: {who}', {who: names(w.inGone).join(sep)}));
  const unknownTip = t('home.why.unknownTip', '1回で大きく動いた時や、取得している間に順位が動いた時は、内訳を分けられません');
  if(!lines.length && (!empty || w.to <= w.from)) add(same ? tf('home.why.unknownSame', '{a}位のまま。取得しているのは {lo}〜{hi}位なので、ほかの動きは分かりません', v)
    : tf('home.why.unknown', '{a}位 → {b}位。取得しているのは {lo}〜{hi}位なので、ほかの動きは分かりません', v), unknownTip);
  else{
    if(!lines.length) add(t('home.why.unknownWho', 'だれに抜かれたかは分かりません'), unknownTip);
    // 範囲は、none なら1行目に出ている。1行目が名前の文（inNew）なら、最後の行に分ける（続けると、その人の順位に見える）
    if(none) lines[1].text += same ? tf('home.why.moveSame', '（{a}位のまま）', v) : tf('home.why.move', '（{a}位 → {b}位）', v);
    else if(w.out || !w.inNew.length) lines[0].text += same ? tf('home.why.rangeSame', '（{a}位のまま。取得しているのは {lo}〜{hi}位）', v)
      : tf('home.why.range', '（{a}位 → {b}位。取得しているのは {lo}〜{hi}位）', v);
    else add(same ? tf('home.why.tailSame', '{a}位のまま。取得しているのは {lo}〜{hi}位', v) : tf('home.why.tail', '{a}位 → {b}位。取得しているのは {lo}〜{hi}位', v));
  }
  return h('div', {class: 'rankWhy'}, lines.map(x => h('p', {title: x.tip}, x.text)));
}

// 「自分が伸ばした曲」の列の幅（2026-12-13 の利用者の要望「点数を獲得した曲の一覧の横幅を、アプリ全体の横幅とは別に調整して固定できるように」。
// この列は切り取って X などに載せるので、形をそろえられるように）。列の右の端（抜いた人の列との間）のつまみを左右に引いて決め、
// 離した時に設定 home_improved_width に覚える（CSS の px＝文字の大きさで拡大する前の値。文字の大きさを変えても列の中の並び方が同じ）。
// ダブルクリックで「窓に合わせる」（0。今までの 3:1:1）に戻す。フォーカスして ←→ でも動かせる（Shift で大きく・Home／End で端まで）。
// 幅は .chgGrid の CSS 変数 --chgW と .fixedW で、窓が狭くて入らない時は入る幅まで縮める（抜いた人・抜かれた人に --chgRest を残す。
// base.css）。引く間は止める所（設定の範囲と、今の窓に入る幅）で止める。幅が変わると曲の並び（ul）の大きさが変わるので、
// 枠の高さは watchChg の ResizeObserver が測り直す
const CHG_STEP = 10, CHG_BIG_STEP = 50;

function chgWidth(grid, w){
  const colEl = grid.querySelector('.chgCol[data-key="improved"]');
  if(!colEl || !w) return;
  const setW = px => {
    if(px > 0){ grid.classList.add('fixedW'); grid.style.setProperty('--chgW', px + 'px'); }
    else { grid.classList.remove('fixedW'); grid.style.removeProperty('--chgW'); }
  };
  setW(w.value);
  const zoom = () => grid.getBoundingClientRect().width / grid.offsetWidth || 1;   // CSS zoom の倍率（画面の px ÷ CSS の px）
  const now = () => colEl.getBoundingClientRect().width / zoom();                  // 今の列の幅（CSS の px）
  // 止める所: 設定の範囲と、今の窓で抜いた人・抜かれた人の列に --chgRest を残せる幅（1列に縦に並ぶ時は 0＝本文の幅まで）
  const clamp = px => {
    const rest = parseFloat(getComputedStyle(grid).getPropertyValue('--chgRest')) || 0;
    return Math.round(Math.max(w.min, Math.min(w.max, grid.clientWidth - rest, px)));
  };
  let saved = w.value, cur = w.value, drag = null;   // 覚えている値・今の値（0＝窓に合わせる）・引いている間の状態
  const save = async () => {   // 離した時（キーは押すのをやめた時）に1回だけ。変わっていなければ送らない
    if(cur === saved) return;
    saved = cur;
    const r = await api('settings/save', {changes: {home_improved_width: cur}});
    if(!r.ok) toast(tf('home.chgWidthErr', '幅を覚えられませんでした（{e}）', {e: r.error}), 'err');
  };
  const show = px => { cur = px; setW(px); grip.setAttribute('aria-valuenow', String(Math.round(px || now()))); };
  const end = () => { if(!drag) return; drag = null; grid.classList.remove('resizing'); save(); };
  const KEYS = {ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity};
  const grip = h('div', {class: 'chgGrip', role: 'separator', tabindex: '0', 'aria-orientation': 'vertical',
    'aria-label': t('home.chgWidthLbl', '自分が伸ばした曲の列の幅'), 'aria-valuemin': String(w.min), 'aria-valuemax': String(w.max),
    title: t('home.chgWidthTip', '左右に引いて、この列の幅を決めます（次に開いた時も同じ幅）。ダブルクリックで窓に合わせます'),
    onpointerdown: e => {
      if(e.button !== 0) return;
      e.preventDefault();   // 引く間に文字を選ばない
      grip.setPointerCapture(e.pointerId);
      drag = {x: e.clientX, w: now(), z: zoom()};
      grid.classList.add('resizing');
    },
    onpointermove: e => { if(drag) show(clamp(drag.w + (e.clientX - drag.x) / drag.z)); },
    onpointerup: end,   // 動かさずに離した（ダブルクリックの1回目など）時は値が変わらないので保存しない
    onlostpointercapture: end,
    ondblclick: () => { show(0); save(); },
    onfocus: () => grip.setAttribute('aria-valuenow', String(Math.round(now()))),
    onkeydown: e => {
      if(!Object.hasOwn(KEYS, e.key)) return;
      e.preventDefault();
      show(clamp(now() + KEYS[e.key] * (e.shiftKey ? CHG_BIG_STEP : CHG_STEP)));
    },
    onkeyup: e => { if(Object.hasOwn(KEYS, e.key)) save(); }});   // 押し続けても、離した時に1回だけ保存する
  if(w.value) grip.setAttribute('aria-valuenow', String(w.value));   // 窓に合わせる時の値は描いた後に分かる（フォーカスした時に入れる）
  colEl.append(grip);
}

// 枠の高さの上限（.chgGrid の CSS 変数 --chgMax。横に並ぶ時は3列の枠がこれを使って高さがそろう。縦に並ぶ時は伸ばした曲の枠だけ）。
// 伸ばした曲の先頭10曲の行の高さの合計＋枠の内側の余白で、CHG_MIN より低くはしない（曲が少ない時は今までどおり 360px＝人15人ほど）。
// 10曲は 2026-12-08 の利用者の要望「10曲分ぐらい一度に見えるように」（それまでは 360px の決め打ちで、行が2段・3段になる狭い時は
// 4曲ほどしか見えなかった）。ウィンドウの高さでは頭打ちにしない（ページ全体が縦に長くなるのはよい）。
// 行の高さはウィンドウの幅・文字の大きさ（CSS zoom）・フォントの読み込みで変わるので、曲の並び（ul）の大きさの変化で測り直す。
// 測るのは次の描画の時（requestAnimationFrame）にして、ResizeObserver の中で形を変えない（「ResizeObserver loop」のエラーを出さない）
// 曲を押して開いた「自分のリプレイ」の行（replays.js）は、11曲以上の時は数えない＝開いても枠の高さは変わらず、枠の中がスクロールする。
// 10曲以下の時は、開いた行の分も入れる（全部が見えている枠に、開いた時だけスクロールバーが出て行の折り返しが変わらないように）。
// 開いた・閉じた時は描く前に測る（refitChg）
const CHG_ROWS = 10, CHG_MIN = 360;
let chgObs = null, chgFrame = 0;
const refitChg = () => { const g = document.querySelector('#main .chgGrid'); if(g) fitChg(g); };

function fitChg(grid){
  const box = grid.querySelector('.chgCol[data-key="improved"] > .chgBox');
  const all = box ? [...box.querySelectorAll(':scope > ul.chg > li')] : [], rows = all.slice(0, CHG_ROWS);
  if(!rows.length || !box.offsetHeight){ grid.style.removeProperty('--chgMax'); return; }
  // 行の位置は getBoundingClientRect（小数まで。拡大した後の画面の px）で測り、枠の倍率で CSS の px に戻す（max-height は CSS の px）
  const z = box.getBoundingClientRect().height / box.offsetHeight || 1;
  let span = (rows[rows.length - 1].getBoundingClientRect().bottom - rows[0].getBoundingClientRect().top) / z;
  if(all.length > CHG_ROWS) for(const li of rows){   // 開いた行の分（行の中の一番下の段。上の段との間も）を引く
    const el = li.querySelector(':scope > .replayLine');
    if(el) span -= el.getBoundingClientRect().height / z + (parseFloat(getComputedStyle(li).rowGap) || 0);
  }
  const s = getComputedStyle(box);
  const pad = ['paddingTop', 'paddingBottom', 'borderTopWidth', 'borderBottomWidth'].reduce((a, k) => a + (parseFloat(s[k]) || 0), 0);
  grid.style.setProperty('--chgMax', Math.max(CHG_MIN, Math.ceil(span + pad)) + 'px');
}

function watchChg(grid){
  if(chgObs) chgObs.disconnect();
  cancelAnimationFrame(chgFrame);
  chgObs = null;
  if(!grid) return;
  fitChg(grid);
  const ul = grid.querySelector('.chgCol[data-key="improved"] ul.chg');
  if(!ul || typeof ResizeObserver !== 'function') return;
  chgObs = new ResizeObserver(() => {
    cancelAnimationFrame(chgFrame);
    chgFrame = requestAnimationFrame(() => {
      if(grid.isConnected) fitChg(grid);
      else if(chgObs){ chgObs.disconnect(); chgObs = null; }   // ほかの画面に移った
    });
  });
  chgObs.observe(ul);
}

/** 伸ばした曲の数の内訳「（プレイリスト 3・ほか 2）」。どちらかが 0 なら「（すべてプレイリスト）」「（すべてプレイリストの外）」 */
function improvedSplit(items){
  const n = items.filter(x => x.lists && x.lists.length).length, other = items.length - n, first = items.filter(x => x.firstClear).length;
  const text = n && other ? tf('home.chgSplit', '（プレイリスト {n}・ほか {m}）', {n, m: other})
    : n ? t('home.chgSplitAll', '（すべてプレイリスト）') : t('home.chgSplitNone', '（すべてプレイリストの外）');
  const tip = t('home.chgSplitTip', 'プレイリスト＝そのプレイの時点で、どれかのセットの一番新しい出力（ゲームに入れたリスト）に入っていた曲。ほか＝それ以外の曲') +
    (first ? tf('home.chgSplitFirst', '。初めてクリアした曲（初クリア）{n}曲を含みます', {n: first}) : '');
  return h('span', {class: 'chgSplit', title: tip}, text);
}

/** 「プレイリスト」の印の説明（どのセットのリストか。消したセットは名前が無い） */
function listTip(lists){
  const names = lists.map(v => v.name || t('home.chgListGone', '消したセット')).join(t('ui.sep', '・'));
  return tf('home.chgListTip', 'プレイリストの曲（{names}）。このプレイの時点で、そのセットの一番新しい出力に入っていました', {names});
}

// 伸ばした曲の1行（2026-11-27 の利用者の要望「★の数とか情報を増やしてほしい」）: 1行目に★・曲名・難易度・モード（両手のほか）、
// 2行目に印（プレイリスト・初クリア）と精度（前 → 今）と増えた精度（初クリアは今の精度だけ）、3行目に伸ばした日時・FC かミスの数・
// モディファイア・前の自己ベストから何日（初クリアは無し）・挑戦の回数。
// 右端は曲の PP（今の値と増え）と総PP の増え。譜面の pass・acc・tech は★の上に指を置くと出す。値が無い所は書かない。
// どの行も項目の間でだけ折り返し、曲名は消えない幅を残す（2026-12-08 の利用者の要望「文字が重ならないように。狭くても縦に長くなってよいので
// 見られるように」）。右端の2つはどの幅でも行の右端にそろえ、狭い時は先に左の情報を折り返して行を増やす。左が★と曲名の 10em を
// 並べられないほど狭い時だけ、右端の2つを下の段に回して右寄せで1行に並べる（base.css の li.chgImp の flex-wrap。2026-12-12 の利用者の要望
// 「右に寄っている情報は常に右に。場所が足りなければ改行して行を増やす」）
// 行を押すと、その下に「自分のリプレイ」の行を開く（replays.js の foldable。2026-12-16。閉じている時の見た目は変えない＝切り取って載せる所なので）
const MODE_NAMES = {Standard: '両手', OneSaber: 'ワンセイバー'};
function improvedSong(x){
  // 項目の途中では折り返さない（「挑戦 3」と「回」が分かれた）。折り返すのは項目の間だけ
  const sep = xs => xs.filter(Boolean).map(v => v instanceof Node ? v : h('span', {}, v))
    .flatMap((v, i) => (v.classList.add('chgMI'), i ? [' · ', v] : [v]));
  const rating = [['pass', x.passRating], ['acc', x.accRating], ['tech', x.techRating]].filter(([, v]) => v != null)
    .map(([k, v]) => k + ' ' + fmt(v, 2)).join(' · ');
  const days = x.timeset && x.old_timeset ? Math.floor((x.timeset - x.old_timeset) / 86400) : null;
  const gainTip = t('home.chgGainTip', '重み付きの総PP に足された分（前回の時点の自己ベストの並びに、この曲の新しい自己ベストを入れた時の差）。' +
    '自分の上位の曲より PP の低い曲は、曲の PP が増えても総PP はほとんど増えません');
  const tags = [
    x.lists && x.lists.length ? h('span', {class: 'chgTag', title: listTip(x.lists)}, t('home.chgList', 'プレイリスト')) : null,
    x.firstClear ? h('span', {class: 'revTag firstClear', title: t('home.chgFirstClearTip', '前回の時点で自己ベストが無かった曲（初めてクリアした曲）')},
      t('home.rev.firstClear', '初クリア')) : null].filter(Boolean);
  // 精度の行は、狭い時に項目の間（印・精度・増え）だけで折り返す（「前 → 今」は1つの項目。印の後ろは <wbr>）
  const acc = x.firstClear ? [h('b', {}, fmt(100 * x.acc, 2), '%')]
    : [h('span', {class: 'chgAccV'}, fmt(100 * x.old_acc, 2), '% → ', h('b', {}, fmt(100 * x.acc, 2), '%')), ' ',
      delta(100 * (x.acc - x.old_acc), 2, true, '%')];
  const li = h('li', {class: 'withCover chgImp', dataset: {id: x.leaderboard_id, list: x.lists && x.lists.length ? '1' : '0',
    first: x.firstClear ? '1' : '0'}}, songCover(x.hash),
    h('div', {class: 'chgSong'},
      h('div', {class: 'chgName'},
        x.stars ? h('span', {class: 'chgStar', title: rating ? tf('home.chgRatingTip', '譜面の難しさ: {r}', {r: rating}) : null},
          '★' + fmt(x.stars, 2)) : null,
        h('span', {class: 'song', title: x.mapper ? tf('home.chgMapper', '{song}（マッパー: {mapper}）', {song: x.song || '', mapper: x.mapper}) : x.song},
          x.song || x.leaderboard_id),
        h('span', {class: 'mute'}, diffName(x.difficulty)),
        x.mode && x.mode !== 'Standard' ? h('span', {class: 'chgMode'}, t('mode.' + x.mode, MODE_NAMES[x.mode] || x.mode)) : null),
      h('div', {class: 'num chgAcc'}, tags.flatMap(v => [v, h('wbr')]), acc),
      h('div', {class: 'mute small chgMeta'}, sep([
        x.timeset ? h('span', {class: 'when'}, tf('home.chgAt', '{t} に更新', {t: when(x.timeset)})) : null,
        x.fc ? h('span', {class: 'chgFc'}, 'FC') : x.miss != null ? tf('home.chgMiss', 'ミス {n}', {n: x.miss}) : null,
        x.mods ? tf('home.chgMods', 'モディファイア {m}', {m: x.mods}) : null,
        // 日数は今日の日付で毎日変わるので class when（画面の比較が隠す。作り物のデータの「伸ばした日時」は今の時刻から決まる）
        days == null ? null : days >= 1 ? h('span', {class: 'when'}, tf('home.chgGap', '前の自己ベストから {n}日', {n: fmt(days)}))
          : t('home.chgSameDay', '前の自己ベストと同じ日'),
        x.playCount ? tf('home.chgPlays', '挑戦 {n} 回', {n: fmt(x.playCount)}) : null]))),
    h('span', {class: 'chgPp'},
      h('span', {class: 'chgSongPp', title: t('home.chgSongPpTip', 'この曲の今の PP と、その増え（今の式）')},
        h('span', {class: 'mute'}, t('home.chgSongPp', '曲のPP')), ' ', x.pp != null ? fmt(x.pp, 2) + ' ' : '',
        delta((x.pp || 0) - (x.old_pp || 0), 2, true)),
      h('span', {class: 'chgSongGain', title: gainTip},
        h('span', {class: 'mute'}, t('home.chgGain', '総PP')), ' ', delta(x.gain, 2, true))));
  return foldable(li, {source: SRC, id: x.leaderboard_id, ss: SHOW_SRC, changed: refitChg});
}

// 前回出力したプレイリストの結果（振り返り）。セットごとに一番新しい出力の分。セットが複数あれば小さなタブで切り替える
// （タブの並び＝おすすめの画面のセットの並び。最初に開くのは一番前のセット）。
// 表は曲ごとに「出した時の狙い」（推定精度・増える総PP の見込み）・前の自己ベスト・「今回の結果」（出力から今までの一番の精度・
// その PP・重み付きの総PP に足された分）。上の1行はこのリストで増えた総PP と出した時の見込み（core/review.py の _one）。
// 2026-11-01 に利用者が「出力の時・推定・今の自己ベスト・挑戦が何のことか分からない」と言ったので、何の数字かが分かる見出しにした。
// 初クリア（出力の時に自己ベストが無かった曲）は「伸びた」と分けて数える（初めてのクリアは推定より低く出やすく、総PP にもほとんど効かない。core/review.py）
const REVIEW = {improved: '伸びた', firstClear: '初クリア', played: '伸びなかった', notPlayed: 'まだ'};
const REVIEW_ORDER = ['improved', 'firstClear', 'played', 'notPlayed'];
// ScoreSaber の表示: ScoreSaber には自己ベストを超えなかったプレイの記録が無い（挑戦の記録・プレイ回数が無い）ので、「伸びなかった」は無く、
// 自己ベストを出さなかった曲は遊んだかが分からない（「まだ」と言わず「記録なし」）
const REVIEW_ORDER_SS = ['improved', 'firstClear', 'notPlayed'];
const revName = k => isSs() && k === 'notPlayed' ? t('home.rev.notPlayedSs', '記録なし') : t('home.rev.' + k, REVIEW[k]);
const revTip = k => isSs() && k === 'notPlayed'
  ? t('home.rev.notPlayedSsTip', 'ScoreSaber には自己ベストを超えなかったプレイの記録が無いので、遊んだかは分かりません') : null;
const SCORED = ['improved', 'firstClear'];   // 新しい自己ベストができた（総PP に効く）
let revSel = null;
const pct = v => v == null ? '—' : fmt(100 * v, 2) + '%';
const plus = (v, digits = 2) => '+' + fmt(Math.max(0, v), digits);   // 総PP の増え（0 より小さくならない）
/** 最後に伸ばした日（review.py の day。'YYYY-MM-DD'・この PC の 0 時区切り）→「今日」か「11/18」 */
function dayLabel(day){
  const d = new Date(), p = n => String(n).padStart(2, '0');
  if(day === `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`) return t('home.revToday', '今日');
  const [, m, dd] = day.split('-');
  return `${+m}/${+dd}`;
}

/** 推定と実際の差を結果ごとに「伸びた +0.30%（3曲）・初クリア −8.11%（4曲）…」。数えた曲が無ければ空 */
function errParts(e){
  if(!e) return '';
  return ['improved', 'firstClear', 'played'].filter(k => e[k] && e[k].n).map(k => tf('home.revErrPart', '{k} {v}（{n}曲）', {
    k: revName(k), v: (e[k].mean >= 0 ? '+' : '') + fmt(100 * e[k].mean, 2) + '%', n: e[k].n})).join(t('ui.sep', '・'));
}

function review(all){
  const run = all.runs.find(x => x.preset === revSel) || all.runs[0];
  const card = h('section', {class: 'card'});
  const draw = r => {
    revSel = r.preset;
    card.replaceChildren(...reviewBody(r, all).filter(Boolean));
  };
  const reviewBody = (r, all) => {
    const c = r.counts;
    const here = errParts(r.estError), past = errParts(all.estError);
    const err = [here ? tf('home.revErrRun', 'この回の推定との差（今回の精度 − 推定精度の平均）: {v}', {v: here}) : '',
      past ? tf('home.revErrAll', 'これまでの推定との差: {v}', {v: past}) : ''].filter(Boolean);
    return [
      h('div', {class: 'cardHead'}, h('h2', {}, t('home.review', '前回のプレイリストの結果')),
        h('span', {class: 'cardHeadR'},
          h('span', {class: 'mute small when'}, all.runs.length > 1 ? '' : r.presetName + ' · ',
            tf('home.revAt', '{t} に出力', {t: when(r.exportedAt)})),
          brand())),
      // タブの印（BL/SS）はプレイリストの画面のタブと同じ条件で出す（ScoreSaber を使う時だけ。この表示の取り先のセットだけが並ぶ）
      all.runs.length > 1 ? h('div', {class: 'presetTabs small revTabs'}, all.runs.map(x => h('button', {
        class: 'presetTab' + (x.preset === r.preset ? ' on' : ''), dataset: {preset: x.preset}, onclick: () => draw(x)},
        MARKS ? srcMark(x.source) : null, x.presetName))) : null,
      revSummary(r),
      h('div', {class: 'revCounts'},
        (isSs() ? REVIEW_ORDER_SS : REVIEW_ORDER).map(k => h('span', {class: 'revCount ' + k, title: revTip(k)},
          revName(k), ' ', h('b', {}, String(c[k] || 0)), t('home.revUnit', '曲')))),
      revTable(r),
      r.checked ? null : h('p', {class: 'mute small'}, t('home.revUnchecked', '出力の後にまだ更新していません。遊んだ後に「更新」を押すと結果が出ます。')),
      ...err.map(x => h('p', {class: 'mute small revErr'}, x)),
      c.firstClear ? h('p', {class: 'mute small'}, t('home.revFirst',
        '初クリアは初めてクリアした曲です。最初のクリアは推定より低く出やすいので、推定との差は「伸びた」と分けて出します。')) : null,
      c.played ? h('p', {class: 'mute small'}, t('home.revCool', '遊んだ曲は、伸びたかに関係なく、しばらくリストに入れません（クールダウン。間をあける日数・休ませる長さはプレイリストの画面の条件で決めます）。')) : null];
  };
  draw(run);
  return card;
}

/** 表の上の1行: このリスト（このセットのこの出力）で増えた総PP・出した時の見込み・遊んだ曲の数 */
function revSummary(r){
  // ScoreSaber の PP の計算が変わる前（PPv3 の前）の出力は、見込みが前の計算の PP なので出さない（review.py。今の結果と比べてしまうため）
  const exp = r.expected == null ? null : tf('home.revExp', '出した時の見込み {v}', {v: plus(r.expected)});
  return h('div', {class: 'revSum'},
    h('span', {class: 'revSumHead'}, t('home.revSumHead', 'このリスト')),
    h('span', {class: 'revSumGain', title: t('home.revSumGainTip',
      'このリストの曲で増えた総PP（重み付きの合計）。出力の時点の自己ベストの並びに、このリストの新しい自己ベストを全部入れた時の差です。')},
      t('home.revSumGain', '総PP'), ' ', h('b', {class: 'delta ' + (r.gain >= 0.005 ? 'good' : 'flat')}, plus(r.gain))),
    exp && h('span', {class: 'mute revSumExp', title: isSs() && r.source !== 'both'   // BL＋SS のセットの出力には、ScoreSaber の表示でもクリアの見込みがある
      ? t('home.revExpTipSs', '出した時に見込んだ増え。曲ごとの「総PP見込み」の合計です（ScoreSaber のセットにはクリアの見込みがありません）。')
      : r.expectedClear ? t('home.revExpTip', '出した時に見込んだ増え。プレイリストの画面のまとめと同じく、曲ごとの「クリアの見込み × 総PP見込み」の合計です。')
      : t('home.revExpTipOld', 'この出力はクリアの見込みを残す前の版なので、曲ごとの総PP見込みをそのまま足しています（プレイリストの画面のまとめは、クリアの見込みを掛けた値で、これより小さめ）。')},
      t('ui.lparen', '（'), exp, r.expectedClear || isSs() ? '' : t('home.revExpOld', '・クリアの見込みを掛けない合計'), t('ui.rparen', '）')),
    r.day ? h('span', {class: 'revSumDay', title: isSs() ? t('home.revSumDayTipSs',
      'そのうち、このリストの曲を最後に伸ばした日に増えた分。何日かに分けて伸ばした時、ScoreSaber のプロフィールの増え（その日の分）と比べるのはこちらです。')
      : t('home.revSumDayTip',
      'そのうち、このリストの曲を最後に伸ばした日に増えた分。何日かに分けて伸ばした時、BeatLeader のプロフィールの増え（その日の分）と比べるのはこちらです。')},
      t('home.revSumDayPre', 'うち'), ' ', h('span', {class: 'when'}, dayLabel(r.day)), t('home.revSumDayPost', 'の分'), ' ',
      h('b', {class: 'delta ' + (r.dayGain >= 0.005 ? 'good' : 'flat')}, plus(r.dayGain))) : null,
    h('span', {class: 'mute'}, isSs() ? tf('home.revPlayedSs', '自己ベストを出した {n} / {all}曲', {n: r.played, all: r.items.length})
      : tf('home.revPlayed', '遊んだ {n} / {all}曲', {n: r.played, all: r.items.length})));
}

// 「出した時の狙い」「今回の結果」は1つの列の中に値を並べる（見出しの2段目も同じ並び）。狭い時（@container main）は値を縦に積む
// （列の数を変えずに幅を詰める。base.css の .grpVals）。曲の行を押すと、その下に「自分のリプレイ」の行を開く（replays.js の foldable）
function revTable(r){
  const v = (cls, body, title) => h('span', {class: 'rvV ' + cls, title}, body);
  // 見出しの2段目は、上に小さい字の行（総PP の「今日の分」「出力から」。ほかは空＝高さだけ）を置き、見出しの字の行をそろえる
  // （2つの「総PP」の見出しだけ2行にすると、「今回の結果」が「出した時の狙い」より1行上にずれた）
  const hv = (cls, label, sub, title) => v(cls, [h('span', {class: 'sub'}, sub), label], title);
  const head = h('tr', {},
    h('th', {class: 'coverCell'}),
    h('th', {}, t('home.revTh.song', '曲・難易度')),
    h('th', {class: 'num', title: isSs() ? t('home.revTh.starsTipSs', '今の ScoreSaber の★') : t('home.revTh.starsTip', '今の BeatLeader の★')}, '★'),
    h('th', {}, t('home.revTh.status', '結果')),
    h('th', {class: 'grpCell'},
      h('div', {class: 'grpHead'}, t('home.revTh.aim', '出した時の狙い')),
      h('div', {class: 'grpVals'},
        hv('est', t('home.revTh.est', '推定精度'), null, t('home.revTh.estTip', '出した時の推定精度（次に遊んだ日に出せそうな精度）')),
        hv('exp', t('home.revTh.exp', '総PP見込み'), null, t('home.revTh.expTip',
          '出した時に見込んだ、この曲で増える総PP（プレイリストの画面の「総PP」と同じ値。自己ベストを超える見込みも入れた平均）')))),
    h('th', {class: 'num', title: t('home.revTh.beforeTip', '出力した時点の自己ベスト（— は未プレイ）')}, t('home.revTh.before', '前の自己ベスト')),
    h('th', {class: 'grpCell'},
      h('div', {class: 'grpHead', title: t('home.revTh.resultTip', '出力してから今までの一番（同じリストを何日かに分けて遊んだ時は全部の中で）')},
        t('home.revTh.result', '今回の結果')),
      h('div', {class: 'grpVals'},
        hv('acc', t('home.revTh.acc', '精度'), null, t('home.revTh.accTip', '伸びた・初クリアは新しい自己ベスト、伸びなかった曲は出力の後のクリアで一番よかった精度')),
        hv('pp', t('home.revTh.pp', '曲のPP'), null, t('home.revTh.ppTip', 'その精度の曲の PP（今の式）。伸びなかった曲は参考（薄い字）')),
        // 総PP は2つ: 最後に伸ばした日の分（BeatLeader のプロフィールの増えと比べる）と、出力からの合計（何日かに分けて伸ばした時は全部）。
        // 伸ばした曲が無い回は、その日の分の列を出さない（全部「—」になるだけで、狭い時に幅を取る）
        r.day ? hv('day', t('home.revTh.gain', '総PP'), [h('span', {class: 'when'}, dayLabel(r.day)), t('home.revTh.dayPost', 'の分')],
          t('home.revTh.dayTip', 'このリストの曲を最後に伸ばした日（0時で区切る）に足された分（その日の始めの自己ベストの並びに、その日の新しい自己ベストを入れた時の差）。ほかの日に伸ばした曲は —')) : null,
        hv('gain', t('home.revTh.gain', '総PP'), t('home.revTh.since', '出力から'), t('home.revTh.gainTip',
          '重み付きの総PP に足された分（出力の時点の自己ベストの並びに、この曲の新しい自己ベストを入れた時の差）。何日かに分けて伸ばした時は全部の日の合計')))));
  const gainCell = (g, x) => g != null ? h('span', {class: 'delta ' + (g >= 0.005 ? 'good' : 'flat')}, plus(g)) : x.acc != null ? '—' : '';
  const row = x => {
    const scored = SCORED.includes(x.status);
    const acc = x.acc != null ? pct(x.acc) : x.status === 'played'
      ? h('span', {class: 'mute', title: t('home.revNoClearTip', '遊んだがクリアの記録が無い（失敗・やり直し・途中でやめた）')}, t('home.revNoClear', 'クリアなし'))
      : '—';
    const tr = h('tr', {class: x.status === 'notPlayed' ? 'mute' : '', dataset: {id: x.id, status: x.status}},
      h('td', {class: 'coverCell'}, songCover(x.hash)),
      h('td', {class: 'name'}, x.song || '', ' ', h('span', {class: 'mute'}, diffName(x.difficulty))),
      h('td', {class: 'num'}, fmt(x.stars, 2)),
      h('td', {}, h('span', {class: 'revTag ' + x.status, title: revTip(x.status)}, revName(x.status))),
      h('td', {class: 'grpCell'}, h('div', {class: 'grpVals'},
        v('est', pct(x.est)),
        v('exp', x.expGain == null ? '—' : plus(x.expGain),
          x.clear != null ? tf('home.revClearTip', 'クリアの見込み {p}%', {p: fmt(100 * x.clear)}) : null))),
      h('td', {class: 'num'}, pct(x.before)),
      h('td', {class: 'grpCell'}, h('div', {class: 'grpVals'},
        v('acc', acc),
        v('pp' + (scored ? '' : ' ref'), x.pp != null ? fmt(x.pp, 1) : '',
          !scored && x.pp != null ? t('home.revPpRefTip', '参考: この精度の PP。自己ベストを超えていないので、総PP は増えません') : null),
        r.day ? v('day', gainCell(x.dayContrib, x)) : null,
        v('gain', gainCell(x.contrib, x)))));
    return foldable(tr, {source: SRC, id: x.id, ss: SHOW_SRC});
  };
  return h('table', {class: 'list revTable'}, h('thead', {}, head), h('tbody', {}, r.items.map(row)));
}

function diffName(s){
  return ({ExpertPlus: 'Expert+'})[s] || s || '';
}
