// 起動時の自動更新（取得）の進捗の帯。取得は serve.py → core/fetch/refresh.py が別のスレッドで行い、ここは0.5秒ごとに様子を聞くだけ
import { api } from './api.js';
import { t, tf } from './i18n.js';
import { $, h } from './util.js';

const PHASES = {
  self: '自分の情報', ranking: '国内ランキング', mapsCheck: 'ランク譜面の変化の確認', maps: 'ランク譜面の一覧', selfScores: '自分のスコア',
  attempts: '挑戦の記録', history: '順位の推移', pool: '比較対象のスコア', practice: '課題曲リストのランク外の曲の記録',
  // ScoreSaber（設定に ScoreSaber のプレイヤーがある時だけ、BeatLeader と並べて取る。core/fetch/ss_refresh.py）
  ssSelf: 'ScoreSaber の自分の情報', ssRanking: 'ScoreSaber の国内ランキング', ssHistory: 'ScoreSaber の順位の推移',
  ssMapsCheck: 'ScoreSaber のランク譜面の変化の確認', ssMaps: 'ScoreSaber のランク譜面の一覧', ssSelfScores: 'ScoreSaber の自分のスコア',
  ssFill: 'ScoreSaber の新しいランク譜面のスコア', ssPool: 'ScoreSaber の比較対象のスコア', ssCurves: 'ScoreSaber の PP の曲線',
  ssLists: 'ScoreSaber のセットの作り直し',   // 取得の後の、枠の切り替え（PPv3）の仕上げ（serve.py の ss_realm_followup）
};
const ERRORS = {
  offline: 'BeatLeader につながりません。前回までのデータで表示しています。',
  'no-player': 'プレイヤーIDが未設定です。',
  'player-not-found': 'BeatLeader にこのプレイヤーIDが見つかりません。設定を確かめてください。',
  'http-429': 'BeatLeader から「アクセスが多すぎる」と言われました。少し時間をおいてから更新してください。',
  internal: '取得の途中でエラーが起きました（logs/ に記録があります）。',
};
export const errText = code => t('ref.err.' + code, ERRORS[code] || tf('ref.err.other', '取得に失敗しました（{code}）', {code}));

let timer = null;
const listeners = new Set();
let watcher = null;
export let last = null;

/** 取得が終わった時に呼ぶ関数を足す（画面の描き直し） */
export function onDone(fn){ listeners.add(fn); }
/** 進み具合を聞くたびに呼ぶ関数（初回の準備の小さな画面。setup.js。null で外す） */
export function watch(fn){ watcher = fn; }
/** 今の段階の文（「比較対象のスコア 200人中3人」など）。p は進み具合の BeatLeader の分か ScoreSaber の分（進み具合の ss） */
function phaseText(p){
  const phase = t('ref.ph.' + p.phase, PHASES[p.phase] || p.phase || '…');
  if(!p.total) return phase;
  return phase + ' ' + (p.phase === 'pool' || p.phase === 'ssPool'
    ? tf('ref.countPeople', '{total}人中{done}人', {done: p.done, total: p.total})
    : tf('ref.count', '{done} / {total}', {done: p.done, total: p.total}));
}

/** 進み具合の字と棒（上の帯と、準備の小さな画面 setup.js・sssetup.js）。BeatLeader と ScoreSaber を並べて取っている間は2組、片方だけなら
 *  その1組。update(p) で今の値にする（要素は作り直さない）。返す el は .refMeter（2組の時は class both も） */
export function meter(first = ''){
  const el = h('div', {class: 'refMeter'});
  const row = () => {
    const fill = h('div', {class: 'stripFill', style: 'width:15%'});
    return {lbl: h('span', {class: 'stripLbl'}), fill, bar: h('div', {class: 'stripBar indet'}, fill)};
  };
  const bl = row(), ss = row();
  bl.lbl.textContent = first;
  el.append(bl.lbl, bl.bar);
  const set = (r, x, text) => {
    r.lbl.textContent = text;
    r.bar.classList.toggle('indet', !x.total);
    r.fill.style.width = x.total ? Math.round(100 * x.done / x.total) + '%' : '15%';
    return [r.lbl, r.bar];
  };
  let shown = 'bl';
  return {el, update(p){
    const both = !!p.ss && p.blRunning !== false;
    const now = both ? 'both' : p.ss ? 'ss' : 'bl';
    const parts = [
      ...(now === 'ss' ? [] : set(bl, p, both ? tf('ref.blPart', 'BeatLeader の{what}', {what: phaseText(p)}) : phaseText(p))),
      ...(p.ss ? set(ss, p.ss, phaseText(p.ss)) : [])];
    if(now === shown) return;
    shown = now;
    el.classList.toggle('both', both);
    el.replaceChildren(...parts);
  }};
}

export async function start(){
  const r = await api('refresh/start');
  if(!r.ok) return;
  show(r.progress);
  poll();
}

async function poll(){
  clearTimeout(timer);
  const r = await api('refresh/progress');
  if(!r.ok){ timer = setTimeout(poll, 2000); return; }
  last = r.progress;
  show(r.progress);
  if(r.progress.running){ timer = setTimeout(poll, 500); return; }
  for(const fn of listeners){ try{ await fn(r.progress); }catch(e){ console.error(e); } }
}

let strip = null;   // 帯の中身。取得の間は作り直さない（0.5秒ごとに作り直すと、押している途中の「やめる」が消えて押せないことがある）
function show(p){
  const el = $('#strip');
  const btn = $('#refreshBtn');
  if(btn) btn.disabled = !!p.running;
  if(watcher) watcher(p);
  if(!p.running){ el.classList.remove('on'); el.replaceChildren(); strip = null; return; }
  if(!strip){
    strip = {head: h('span', {class: 'stripLbl stripHead'}), meter: meter(),
      cancel: h('button', {class: 'small', onclick: () => api('refresh/cancel')})};
    el.replaceChildren(strip.head, strip.meter.el, strip.cancel);
  }
  strip.head.textContent = t('ref.updating', '更新中') + ' — ';
  strip.cancel.textContent = t('ref.cancel', 'やめる');
  strip.meter.update(p);
  el.classList.add('on');
}

/** 取得中か（最後に聞いた時点） */
export const running = () => !!(last && last.running);
