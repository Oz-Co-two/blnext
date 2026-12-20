// 曲を押した時に出す「自分のリプレイ: [BeatLeader で見る] [ScoreSaber で見る]」の行（2026-12-16 の利用者の要望「曲をクリックしたら BL と SS の
// リプレイを開けるようなリンクを用意して欲しい」）。プレイリストの画面の開いた欄・ホームの「自分が伸ばした曲」と「前回のプレイリストの結果」・
// 似ている人の画面の共通曲の表で使う。見られるかは serve.py の replay/find が調べ（core/fetch/my_replay.py。要る時は相手の API に聞く）、
// 開くのは open/replay（どちらも、送るのは取り先と譜面の ID だけ。課題曲リストの曲は、代わりにリストと曲の番号＝ランク外の曲には手元に譜面の ID が無い。
// スコアの ID も URL も画面には来ない）。
//  - 取り先ごとに別々に聞き、分かった方から埋める（ScoreSaber の答えで BeatLeader のボタンを待たせない）
//  - ScoreSaber を使っていない人（ss が false）には ScoreSaber の分を作らない（字も通信も出さない）
//  - 聞くのは見えた行だけ・取り先ごとに同時に MAX_ASK 本まで（「全部開く」で何十曲も一度に聞かない。ブラウザの1つの相手への接続は6本まで
//    なので、待っている間にほかの操作の答えが遅れないようにも）
//  - 答えは覚えておき（ANSWERS）、画面の中で描き直しても聞き直さない・ちらつかない。画面を開くたびに忘れる（main.js の show が reset を呼ぶ。
//    取得の後・プレイヤーを替えた後も必ず通る。サーバーもためているので、開き直しても通信は増えない）。
//    確かめられなかった答えは、その曲を開き直した時（again）にもう一度聞く
//  - 行の最後に「課題曲に入れる」（practicelists.js。押すと送り先の課題曲リストを選ぶ）。課題曲リストの曲には出さない
import { api } from './api.js';
import { t } from './i18n.js';
import { h } from './util.js';
import { toast } from './main.js';
import { addButton } from './practicelists.js';

const MAX_ASK = 2;
const DRAG = 5;   // 押してから離すまでにこれより動いたら（画面の px）、行を押したのではない（文字を選んだ・引いた）
// 取り先ごとの文: ok＝ボタン・opened＝開いた知らせ・wait＝聞いている間・none＝自己ベストが無い・gone＝リプレイが残っていない（ScoreSaber だけ）・
// unknown＝確かめられなかった
const TEXT = {
  bl: {
    ok: () => t('rp.bl', 'BeatLeader で見る'),
    opened: () => t('rp.blOpened', 'ブラウザで BeatLeader の自分のリプレイを開きました'),
    wait: () => t('rp.blWait', 'BeatLeader を確かめています…'),
    none: () => t('rp.blNone', 'BeatLeader には自己ベストがありません'),
    unknown: () => t('rp.blUnknown', 'BeatLeader は確かめられませんでした'),
  },
  ss: {
    ok: () => t('rp.ss', 'ScoreSaber で見る'),
    opened: () => t('rp.ssOpened', 'ブラウザで ScoreSaber の自分のリプレイを開きました'),
    wait: () => t('rp.ssWait', 'ScoreSaber を確かめています…'),
    none: () => t('rp.ssNone', 'ScoreSaber には自己ベストがありません'),
    gone: () => t('rp.ssGone', 'ScoreSaber にはリプレイが残っていません'),
    unknown: () => t('rp.ssUnknown', 'ScoreSaber は確かめられませんでした'),
  },
};
const ERR = {
  'no-replay': 'この曲の自分のリプレイが見つかりませんでした。「更新」してからもう一度試してください。',
  'replay-unknown': '自分のリプレイがあるか確かめられませんでした。しばらくしてからもう一度試してください。',
  'open-failed': 'ブラウザを開けませんでした。',
};

const ANSWERS = new Map();      // 鍵 → {state, sure}（届いた答え）
const WAITING = new Map();      // 鍵 → その答えを待っている欄（.rpTo）の Set（順番を待っている・聞いている）
const SLOTS = new WeakMap();    // 欄（.rpTo）→ {song, to, key, changed}
const queue = {bl: [], ss: []}, busy = {bl: 0, ss: 0};
let gen = 0, io = null;
// 曲の指し方（サーバーに送る物）: 課題曲リストの曲は {list, song}、ほかは {source, id}
const songOf = o => o.list != null ? {list: o.list, song: o.song} : {source: o.source, id: o.id};
const keyOf = (song, to) => [to, ...Object.values(song)].join(' ');

/** 覚えた答えを全部忘れる（画面を開くたび。main.js の show） */
export function reset(){
  gen++;
  ANSWERS.clear();
  WAITING.clear();
  queue.bl = []; queue.ss = [];
  if(io) io.disconnect();
  io = null;
}

/** 曲を開いた時: 前に確かめられなかった答えだけを忘れる（もう一度聞く）。opt は replayLine と同じ曲の指し方 */
export function again(opt){
  for(const to of Object.keys(TEXT)){
    const key = keyOf(songOf(opt), to), a = ANSWERS.get(key);
    if(a && !a.sure) ANSWERS.delete(key);
  }
}

/** 「自分のリプレイ」の行。曲は、ある取り先（source＝'bl' / 'ss'）とその譜面の ID（id）。課題曲リストの曲は、代わりにリストの番号（list）と曲の番号
 *  （song）で、「課題曲に入れる」は出さない（移す・写すがある）。ss は ScoreSaber を使っているか。
 *  changed は、答えが届いて中身が変わった時に呼ぶ関数（行の高さを測っている所のため） */
export function replayLine({ss, changed = null, ...opt}){
  const song = songOf(opt);
  return h('div', {class: 'replayLine'}, h('span', {class: 'mute'}, t('rp.label', '自分のリプレイ') + ':'),
    (ss ? ['bl', 'ss'] : ['bl']).map(to => {
      const slot = h('span', {class: 'rpTo', dataset: {to}}), key = keyOf(song, to);
      SLOTS.set(slot, {song, to, key, changed});
      paint(slot);
      if(!ANSWERS.has(key)) watch(slot);
      return slot;
    }), song.list == null ? addButton(song) : null);
}

function paint(slot){
  const {song, to, key} = SLOTS.get(slot), x = TEXT[to], a = ANSWERS.get(key), state = a ? a.state : 'wait';
  slot.dataset.state = state;
  slot.replaceChildren(state === 'ok' ? h('button', {class: 'small', onclick: () => open(song, to)}, x.ok())
    : h('span', {class: 'mute', title: state === 'unknown' ? t('rp.unknownTip', '通信に失敗しました。曲を閉じて開き直すと、もう一度確かめます') : null}, x[state]()));
}

// 見えたら聞く
function watch(slot){
  io = io || new IntersectionObserver(es => es.forEach(e => {
    if(e.isIntersecting && io){ io.unobserve(e.target); ask(e.target); }
  }));
  io.observe(slot);
}

function ask(slot){
  const {to, key} = SLOTS.get(slot);
  if(ANSWERS.has(key)) paint(slot);          // 待っている間に、同じ曲の答えが届いていた
  else if(WAITING.has(key)) WAITING.get(key).add(slot);
  else { WAITING.set(key, new Set([slot])); queue[to].push(slot); pump(to); }
}

function pump(to){
  while(busy[to] < MAX_ASK && queue[to].length){
    const {song, key} = SLOTS.get(queue[to].shift()), mine = gen;
    if(![...WAITING.get(key)].some(s => s.isConnected)){ WAITING.delete(key); continue; }   // 順番が来る前に閉じた
    busy[to]++;
    api('replay/find', {...song, to}).then(r => {
      busy[to]--;
      if(mine === gen){
        const good = r.ok && typeof r.state === 'string' && Object.hasOwn(TEXT[to], r.state);
        ANSWERS.set(key, good ? {state: r.state, sure: r.sure === true} : {state: 'unknown', sure: false});
        const slots = [...WAITING.get(key)].filter(s => s.isConnected);
        WAITING.delete(key);
        for(const s of slots){ paint(s); const f = SLOTS.get(s).changed; if(f) f(); }
      }
      pump(to);
    });
  }
}

async function open(song, to){
  const r = await api('open/replay', {...song, to});
  if(r.ok) toast(TEXT[to].opened(), 'ok');
  else toast(t('rp.err.' + r.error, ERR[r.error] || t('rp.err', 'ページを開けませんでした')), 'err');
}

/** 曲の行（li か表の tr）を、押すとその下に「自分のリプレイ」の行を開き、もう一度押すと閉じるようにする（ホーム・似ている人の画面）。
 *  opt は replayLine と同じ（changed は開いた・閉じた時にも呼ぶ）。行の中のボタンなどを押した・文字を選んだ・引いた時は開閉しない。
 *  開いた行が枠や窓の下に隠れる時だけ、見える所まで少しスクロールする（見えていればスクロールの位置は動かさない） */
export function foldable(row, opt){
  row.classList.add('rpRow');
  row.title = t('rp.rowTip', '押すと、自分のリプレイを見るボタンを出します（もう一度押すと閉じます）');
  let at = null, line = null;
  const changed = () => { if(opt.changed) opt.changed(); };
  row.addEventListener('pointerdown', e => { at = [e.clientX, e.clientY]; });
  row.addEventListener('click', e => {
    const from = at;
    at = null;
    if(e.target.closest('button, a, input, .replayLine')) return;
    if(from && e.detail && Math.hypot(e.clientX - from[0], e.clientY - from[1]) > DRAG) return;
    const sel = getSelection();
    if(sel && !sel.isCollapsed && (row.contains(sel.anchorNode) || row.contains(sel.focusNode))) return;
    if(line){
      line.remove();
      line = null;
    } else {
      again(opt);
      line = replayLine(opt);
      if(row.tagName === 'TR') row.after(line = h('tr', {class: 'rpTr'}, h('td', {colspan: row.cells.length}, h('div', {class: 'rpCell'}, line))));
      else row.append(line);
    }
    row.classList.toggle('rpOpen', !!line);
    changed();
    if(line) line.scrollIntoView({block: 'nearest'});
  });
  return row;
}
