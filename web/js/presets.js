// セット（設定のパターン。例: スタンダード用・ワンセイバー用）の小道具。おすすめ画面・設定画面・似ている人の画面で共通に使う。
//  - 今開いているセットはサーバーの設定（active_preset）に覚える＝画面を移っても、次に起動しても同じセットを開く
//  - 上に並べるタブと、セットを足す小さな画面（似ている人の画面のタブは、計算の設定が同じセットをまとめた別の物＝similar.js の groupTabs）
//  - 難しさのスライダー（セットの中の項目をまとめて変える）と、難しさ違いのセットを一度に作る小さな画面
//  - 組のセット（ほかのセットと同じ曲を入れないセットどうし）で「作り直す」時に、組全部を交互に選び直すかを選ぶ小さな画面
//  - アーカイブ（使わないセットをしまっておき、後で戻す。serve.py の presets/archive・presets/restore）の小さな画面
//  - データの取り先（BeatLeader / ScoreSaber / BL＋SS＝両方でランクの曲だけ。セットごとの設定 source）の印と選ぶ欄（2026-12-09。ScoreSaber 対応の段階 2）
//  - 課題曲リスト（セットとは別の物。practicelists.js）のタブは、プレイリストの画面の時だけ右に続けて並べる
import { api } from './api.js';
import { t, tf } from './i18n.js';
import { h } from './util.js';
import { toast } from './main.js';
import * as pl from './practicelists.js';

// diff: 難しさの段階 {levels: [{id, values, setName}], setSize}（core/settings.py の DIFFICULTY。status・settings/get が返す）
// group: 組のセット（「ほかのセットと同じ曲を入れない」がオンのセットどうし）の id。交互に選ぶ順＝易しい順（serve.py の _group_ids）
// archived: アーカイブしたセットの数（タブの並びの「アーカイブ」のボタン）
// ss: ScoreSaber のプレイヤーの ID（空＝ScoreSaber を使わない。タブの印・セットを足す時の取り先の欄）
// group は開いているセットの取り先の組（ScoreSaber のセットは ScoreSaber のセットどうし。serve.py の _group_ids）
// practice: 課題曲リスト [{id, name, songs}]（タブの並び）・practiceArchived: アーカイブした課題曲リストの数・openPractice: プレイリストの画面で
// 開いている課題曲リストの番号（null＝セットを開いている。アプリを閉じるまで覚える。active はそのまま＝ほかの画面は最後に開いたセットを使う）
export const P = {list: [], active: null, diff: {levels: [], setSize: 5}, group: [], archived: 0, ss: '', practice: [], practiceArchived: 0, openPractice: null};

const ERRORS = {
  'bad-name': '名前を1〜30文字で入れてください',
  'too-many-presets': 'セットはこれ以上作れません（10個まで）',
  'last-preset': '最後のセットは消せません',
  'no-preset': 'そのセットはもうありません',
  'too-many-archived': 'アーカイブは20個までです。要らないセットを消してからアーカイブしてください',
  'no-ss-player': 'ScoreSaber のプレイヤーがまだありません。設定の「ScoreSaber のプレイヤー」で選んでから使えます',
};
export const presetErr = code => t('ps.err.' + code, ERRORS[code] || code);

/** サーバーからセットの並びと開いているセットを読み直す */
export async function load(){
  const r = await api('status');
  if(r.ok){
    P.list = r.presets || []; P.active = r.activePreset; if(r.difficulty) P.diff = r.difficulty; P.group = r.group || []; P.archived = r.archivedCount || 0;
    P.ss = r.ssPlayerId || '';
    pl.take(r);
  }
  return P;
}

// ---- データの取り先（BeatLeader / ScoreSaber / BL＋SS） ----
export const SRC_NAMES = {bl: 'BeatLeader', ss: 'ScoreSaber'};
/** 取り先の名前。BL＋SS（'both'）は両方の名前 */
export const srcName = src => src === 'both' ? t('ps.srcBoth', 'BeatLeader＋ScoreSaber') : SRC_NAMES[src] || SRC_NAMES.bl;
/** タブ・アーカイブの一覧に取り先の印を出すか。ScoreSaber を使う時（プレイヤーがある・ScoreSaber を使うセットがある）だけ
 *  （BeatLeader だけの人には全部のタブに同じ「BL」が並ぶだけなので出さない） */
export const showMarks = () => !!P.ss || P.list.some(p => p.source === 'ss' || p.source === 'both');
const SRC_TEXT = {bl: 'BL', ss: 'SS', both: 'BL+SS'};
/** 取り先の印の文字（「BL」「SS」「BL+SS」。ゲームの中の名前の印・知らせ・選ぶ欄の頭では [] で囲む） */
export const srcText = src => SRC_TEXT[src] || 'BL';
/** セットの曲の譜面の ID がどちらの取り先の物か（BL＋SS のセットは BeatLeader。serve.py の sources.db_of と同じ） */
export const mapSource = src => src === 'ss' ? 'ss' : 'bl';
/** 取り先の小さな印（「BL」「SS」「BL+SS」の文字。色だけで分けない） */
export function srcMark(src){
  const tip = {ss: () => t('ps.srcSsTip', 'ScoreSaber のデータで作るセット'), both: () => t('ps.srcBothTip', 'BeatLeader と ScoreSaber の両方でランクの曲から、両方の総PP が増える曲を選ぶセット')}[src]
    || (() => t('ps.srcBlTip', 'BeatLeader のデータで作るセット'));
  return h('span', {class: 'srcMark ' + (SRC_TEXT[src] ? src : 'bl'), title: tip()}, srcText(src));
}
/** 取り先を選ぶ欄の1つ（丸いボタン・印・名前）。attrs は input に付ける物 */
export const srcOption = (v, attrs) => h('label', {class: 'chk srcOpt'}, h('input', {type: 'radio', value: v, ...attrs}), srcMark(v),
  h('span', {}, v === 'both' ? t('ps.srcBothOpt', 'BeatLeader＋ScoreSaber（両方でランクの曲だけ）') : srcName(v)));
/** ScoreSaber のセットでは効かないので、設定画面・条件の欄に出さない項目（BeatLeader にしか無いデータ＝挑戦の記録・pass／tech の評価・
 *  FC の精度・プレイ回数を使う物。docs/spec.md の「ScoreSaber 対応」の「推定（段階 1）」）。値は消さない（BeatLeader に戻すと効く）。
 *  クールダウンは BeatLeader の挑戦の記録も合わせて数える（assemble.read_other_plays）ので、初プレイの項目も ScoreSaber で効く */
export const SS_HIDDEN = new Set(['unplayed_pass_cap', 'min_clear', 'clear_factor',
  'fc_gap_factor', 'stall_play_count', 'stall_days', 'unplayed_pass_drop', 'unplayed_tech_drop']);

/** セットを足す・難しさ違いのセットを作る小さな画面の「データの取り先」の欄（ScoreSaber のプレイヤーがある時だけ出す。無ければ null）。
 *  both: BL＋SS も選べるか（難しさ違いのセットでは選べない＝今あるセットに1つ足す使い方だけ）。
 *  value() は選んだ取り先（欄が無ければ undefined＝写すセットの取り先のまま） */
function sourceChoice(initial, {onChange = null, both = false} = {}){
  if(!P.ss) return {el: null, value: () => undefined};
  const name = 'src' + Math.random().toString(36).slice(2), srcs = both ? ['bl', 'ss', 'both'] : ['bl', 'ss'];
  const on = srcs.includes(initial) ? initial : 'bl';
  const opt = v => srcOption(v, {name, checked: v === on, onchange: () => onChange && onChange(v)});
  const el = h('div', {class: 'cond srcChoice'}, h('span', {}, t('ps.src', 'データの取り先')),
    h('div', {class: 'srcOpts', role: 'radiogroup'}, srcs.map(opt)),
    h('div', {class: 'mute small'}, t('ps.srcNote', '★の目盛りが違うので、写すセットと違う取り先にすると★の範囲をその取り先のデータで入れ直します。'),
      both ? t('ps.srcNoteBoth', 'BeatLeader＋ScoreSaber は BeatLeader の★を使います。') : null));
  return {el, value: () => { const x = el.querySelector('input:checked'); return x ? x.value : undefined; }};
}

/** セットを変える操作の応答（serve.py の _presets_state）で読み直す */
function take(r){
  P.list = r.presets; P.active = r.activePreset; P.group = r.group || P.group; P.archived = r.archivedCount || 0;
  document.querySelectorAll('.presetArc').forEach(b => b.replaceWith(archiveTab(b._onPick)));
}

export const current = () => P.list.find(p => p.id === P.active) || P.list[0] || null;

/** セットを開く（覚える） */
export async function open(id){
  const r = await api('presets/open', {id});
  if(r.ok){ P.active = r.activePreset; P.openPractice = null; }
  return r.ok;
}

/** タブをドラッグか Alt+←→（Alt+↑↓ も。おすすめの一覧の曲と同じ作法）で並べ替えられるようにする。box はタブの入れ物、attr はタブの
 *  data- の名前、ids() は今の並び（文字）、onOrder(ids, フォーカスを戻すタブの id か null) は並べ替えた後に呼ぶ。返り値はタブに付ける物 */
export function sortTabs(box, attr, {ids, onOrder}){
  const sel = `.presetTab[data-${attr}]`;
  let drag = null;   // ドラッグで動かしているタブ
  const at = e => {   // 指しているタブと、その右半分か
    const b = e.target instanceof Element ? e.target.closest(sel) : null;
    if(!b) return null;
    const r = b.getBoundingClientRect();
    return {b, after: e.clientX > r.left + r.width / 2};
  };
  const clear = () => box.querySelectorAll('.dropBefore, .dropAfter').forEach(x => x.classList.remove('dropBefore', 'dropAfter'));
  const end = () => {
    drag = null;
    clear();
    box.querySelectorAll('.presetTab.dragging').forEach(x => x.classList.remove('dragging'));
  };
  const put = (next, focusId) => { if(next.join('\n') !== ids().join('\n')) onOrder(next, focusId); };
  box.addEventListener('dragover', e => {
    const p = drag && at(e);
    if(!p) return;
    e.preventDefault();
    if(e.dataTransfer) e.dataTransfer.dropEffect = 'move';
    clear();
    if(p.b.dataset[attr] !== drag) p.b.classList.add(p.after ? 'dropAfter' : 'dropBefore');
  });
  box.addEventListener('drop', e => {
    const id = drag, p = id && at(e);
    if(!p) return;
    e.preventDefault();
    end();
    const next = ids().filter(x => x !== id), i = next.indexOf(p.b.dataset[attr]);
    if(i < 0) return;   // 自分の上に落とした
    next.splice(i + (p.after ? 1 : 0), 0, id);
    put(next, null);
  });
  box.addEventListener('keydown', e => {
    const id = e.target instanceof Element && e.target.dataset ? e.target.dataset[attr] : null;
    const dir = {ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1}[e.key];
    if(!e.altKey || !dir || !id || ids().length < 2) return;
    e.preventDefault();   // Alt+← はブラウザの「戻る」でもある
    const next = ids(), i = next.indexOf(id), j = i + dir;
    if(i < 0 || j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]];
    put(next, id);
  });
  return id => ({dataset: {[attr]: id}, draggable: ids().length > 1 ? 'true' : null,
    ondragstart: e => {
      drag = id;
      e.currentTarget.classList.add('dragging');
      if(e.dataTransfer){ e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', id); }
    },
    ondragend: end});
}

/** セットのタブ。onPick(id) で切り替え、「＋」でセットを足す（足したら onPick(新しい id)）。extra は右端に置く物。
 *  add=false なら「＋」と「アーカイブ」を出さない（アーカイブでセットを戻した・しまった時も onPick(開くセットの id)）。
 *  practice=true（プレイリストの画面）なら、右に課題曲リストのタブを続ける（practicelists.js。開いた時も onPick()）。
 *  タブは並べ替えられる（sortTabs。presets/order。設定の presets の並び＝
 *  タブの並び・ホームの振り返りのタブの並び・全部のセットを書き込む順）。並べ替えはその場で描き直し、保存は後から送った順に届ける */
export function tabs(onPick, extra = null, add = true, practice = false){
  const bar = h('div', {class: 'presetTabs', role: 'tablist'});
  const isOn = p => p.id === P.active && !(practice && P.openPractice != null);
  const extraBox = extra ? h('span', {class: 'presetExtra'}, extra) : null;
  const addBtn = add ? h('button', {class: 'presetTab add', title: t('ps.addTip', 'セットを足す（例: ワンセイバー用・曲数を変えた版）'),
    onclick: () => addDialog(onPick)}, t('ps.addMark', '＋ '), t('ps.add', 'セットを足す')) : null;
  const sorting = sortTabs(bar, 'preset', {ids: () => P.list.map(x => x.id), onOrder: reorder});
  const tab = p => h('button', {class: 'presetTab' + (isOn(p) ? ' on' : ''), role: 'tab', ...sorting(p.id), 'aria-selected': isOn(p) ? 'true' : 'false',
    title: P.list.length > 1 ? t('ps.tabTip', 'ドラッグか Alt+←→ で並びを変えられます（ホームの振り返りのタブもこの並びになります）') : null,
    onclick: async () => { if(isOn(p)) return; await open(p.id); onPick(p.id); }}, showMarks() ? srcMark(p.source) : null, p.name);
  const right = practice ? pl.tabs(onPick) : null;
  // null（「＋」・右端の物が無い時）は replaceChildren に渡すと "null" の文字になるので除く
  const fill = () => bar.replaceChildren(...[h('span', {class: 'presetLbl mute small'}, t('ps.label', 'セット')), ...P.list.map(tab), addBtn,
    add ? archiveTab(onPick) : null, right, extraBox].filter(Boolean));

  function reorder(ids, focusId){
    P.list = ids.map(id => P.list.find(x => x.id === id));
    fill();
    if(focusId){ const b = bar.querySelector(`.presetTab[data-preset="${focusId}"]`); if(b) b.focus(); }
    orderQ = orderQ.then(() => api('presets/order', {ids})).then(r => {
      if(!r.ok) return load().then(() => { if(bar.isConnected) fill(); });   // 保存できなければサーバーの並びに戻す
    });
  }
  fill();
  return bar;
}
let orderQ = Promise.resolve();   // セットの並びの保存は送った順に1つずつ（続けて動かした時に、前の応答で戻らないように）

/** セットを足す小さな画面。今のセットを写すか、初期値から作るかを選べる */
export function addDialog(onCreated){
  const close = () => { back.remove(); document.removeEventListener('keydown', onEsc); };
  const onEsc = e => { if(e.key === 'Escape') close(); };
  const cur = current();
  const name = h('input', {type: 'text', class: 'wide', maxlength: 30, 'data-i18n-ph': 'ps.namePh', placeholder: '例: ワンセイバー',
    onkeydown: e => { if(e.key === 'Enter') create(); }});
  const copy = h('input', {type: 'checkbox', checked: true});
  const src = sourceChoice(cur ? cur.source : 'bl', {both: true});
  const msg = h('p', {class: 'err small'});
  const box = h('div', {class: 'modal narrow', role: 'dialog', 'aria-modal': 'true'},
    h('h2', {}, t('ps.addTitle', 'セットを足す')),
    h('p', {class: 'mute small'}, t('ps.addWhat',
      'セットごとに、リストの条件・計算の数値・プレイリスト名・画像を変えて、別のプレイリストを作れます（例: ワンセイバー用・曲数を変えた版）。')),
    h('label', {class: 'cond'}, h('span', {}, t('ps.name', 'セットの名前')), name),
    cur ? h('label', {class: 'chk'}, copy, tf('ps.copyFrom', '「{name}」の設定を写して作る（オフなら初期値から）', {name: cur.name})) : null,
    src.el,
    msg,
    h('div', {class: 'modalFoot'}, h('button', {onclick: close}, t('ps.cancel', 'やめる')),
      h('button', {class: 'primary', onclick: create}, t('ps.create', '作る'))));
  const back = h('div', {class: 'modalBack', onclick: e => { if(e.target === back) close(); }}, box);
  document.body.append(back);
  document.addEventListener('keydown', onEsc);
  name.focus();

  async function create(){
    const r = await api('presets/add', {name: name.value, copyFrom: cur && copy.checked ? cur.id : null, source: src.value()});
    if(!r.ok){ msg.textContent = presetErr(r.error); return; }
    P.list = r.presets; P.active = r.id; P.openPractice = null;
    close();
    onCreated && onCreated(r.id);
  }
}

// ---- 難しさ（セットの中の「未プレイ曲の pass の上限」と「挑戦枠」をまとめて変える） ----
// 段階の値はサーバーから受け取る（P.diff）。名前と「何が変わるか・期待できること」の文はここ（訳は lang/en.json）
const LEVEL_TEXT = {
  steady: ['着実', 'クリアしやすい曲が中心です。遊ぶたびに自己ベストを伸ばしやすくなります（着実に登っている感）。代わりに、増える総PP の見込みは小さめです'],
  standard: ['標準', '取れる PP とクリアの見込みのつり合いで選びます。あなたがクリアしてきた曲より難しい曲も少しだけ入ります'],
  challenge: ['チャレンジング', '難しい曲・ノーツの多い曲が増えます。クリアできない曲も出やすくなりますが、取れた時の伸びと達成感は大きくなります'],
};
const CAP_TEXT = {none: '上限なし', p95: 'クリアしてきた曲の95%点まで', p75: 'クリアしてきた曲の75%点まで'};
export const levelName = id => t('ps.lv.' + id, (LEVEL_TEXT[id] || [id])[0]);
// ss: ScoreSaber のセット（pass の上限・クリアの見込みの下限は効かないので書かない＝SS_HIDDEN）
const levelWhat = (lv, ss = false) => (ss ? tf('ps.lv.valsSs', '挑戦枠: {n} 曲まで', {n: lv.values.challenge_max})
  : tf('ps.lv.vals', '未プレイ曲の pass: {cap}・挑戦枠: {n} 曲まで', {
    cap: t('ps.cap.' + lv.values.unplayed_pass_cap, CAP_TEXT[lv.values.unplayed_pass_cap] || lv.values.unplayed_pass_cap),
    n: lv.values.challenge_max})
    + (lv.values.min_clear ? tf('ps.lv.minClear', '・クリアの見込み {p}% 以上', {p: lv.values.min_clear}) : ''))
  + tf('ps.lv.capMargin', '・精度の上限: 近い★の自分の一番{m}', {m: lv.values.acc_cap_margin ? tf('ps.lv.capPlus', '＋{m}%', {m: lv.values.acc_cap_margin}) : t('ps.lv.capUpTo', 'まで')});
const levelGood = id => t('ps.lv.' + id + 'Desc', (LEVEL_TEXT[id] || ['', ''])[1]);

/** 今の値が合う段階の id（どれとも合わなければ null＝カスタム。core/settings.py の difficulty_of と同じ決め方） */
export function levelOf(values){
  const lv = values && P.diff.levels.find(l => Object.entries(l.values).every(([k, v]) => values[k] === v));
  return lv ? lv.id : null;
}

let refocus = false;   // キーで動かした時は、描き直した後のスライダーへ戻す

/** 難しさのスライダー（左から 着実・標準・チャレンジング。押せる点を3つ並べた形）。押すとその段階の項目を settings/save で
 *  まとめて保存し、onSaved(新しい値) を呼ぶ（呼ぶ側が描き直す）。だめなら onError(エラーの種類)。
 *  今の値がどの段階とも合わない時（個別に変えた時）は、どの点にも印を付けず「カスタム」と出す */
export function difficultyControl(values, {preset, onSaved, onError, id = null}){
  const levels = P.diff.levels, cur = levelOf(values), idx = levels.findIndex(l => l.id === cur);
  const ss = !!values && values.source === 'ss';
  let busy = false;
  const pick = async lv => {
    if(busy || lv.id === cur) return;
    busy = true;
    const r = await api('settings/save', {changes: lv.values, preset});
    busy = false;
    if(r.ok) onSaved(r.values); else if(onError) onError(r.error);
  };
  const onkeydown = e => {
    if(e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    const i = idx < 0 ? 1 : Math.max(0, Math.min(levels.length - 1, idx + (e.key === 'ArrowRight' ? 1 : -1)));
    refocus = true;
    pick(levels[i]);
  };
  const stops = levels.map((lv, i) => h('button', {type: 'button', role: 'radio', dataset: {level: lv.id},
    class: 'diffStop s' + i + (i === idx ? ' on' : i < idx ? ' past' : ''), 'aria-checked': i === idx ? 'true' : 'false',
    title: tf('ps.lv.tip', '{good}（{what}）', {good: levelGood(lv.id), what: levelWhat(lv, ss)}), onclick: () => pick(lv)},
    h('span', {class: 'diffKnob'}, h('span', {class: 'diffDot'})), h('span', {class: 'diffName'}, levelName(lv.id))));
  const slider = h('div', {class: 'diffSlider' + (idx < 0 ? ' custom' : ''), role: 'radiogroup', id,
    'aria-label': t('ps.diff', '難しさ'), onkeydown},
    h('span', {class: 'diffRail'}, h('span', {class: 'diffFill f' + Math.max(0, idx)})), stops);
  const now = idx < 0
    ? h('div', {class: 'diffNow custom'}, h('b', {}, t('ps.lv.custom', 'カスタム（個別に変えています）')),
      h('div', {class: 'diffVals'}, ss ? t('ps.lv.customHintSs', '段階を選ぶと、挑戦枠・精度の上限の余裕をまとめて変えます')
        : t('ps.lv.customHint', '段階を選ぶと、未プレイ曲の pass の上限・挑戦枠・クリアの見込みの下限をまとめて変えます')))
    : h('div', {class: 'diffNow'}, h('b', {}, levelName(cur)), t('ps.lv.colon', '：'), levelGood(cur), h('div', {class: 'diffVals'}, levelWhat(levels[idx], ss)));
  const box = h('div', {class: 'diffCtl'}, slider, now);
  if(refocus){
    refocus = false;
    requestAnimationFrame(() => { const b = box.querySelector('.diffStop.on') || box.querySelector('.diffStop'); if(b && b.isConnected) b.focus(); });
  }
  return box;
}

/** 同じ取り先（src）に、その名前のセットがもうあるか（難しさ違いのセット。取り先が違えば同じ名前で作れる＝タブの印で見分ける） */
const nameTaken = (name, src) => P.list.some(p => p.name === name && (p.source || 'bl') === src);

/** 難しさ違いのセットを一度に作るボタン（押すと、作る段階と曲数を選ぶ小さな画面）。選べる取り先のどれにも、どの段階も同じ名前の
 *  セットが既にあれば出さない（ScoreSaber のプレイヤーが無ければ、選べるのは今のセットの取り先だけ） */
export function difficultySetButton(onCreated){
  const names = P.diff.levels.map(l => l.setName);
  const srcs = P.ss ? ['bl', 'ss'] : [mapSource((current() || {}).source)];
  if(!names.length || srcs.every(src => names.every(n => nameTaken(n, src)))) return null;
  return h('button', {class: 'small diffSetBtn', onclick: () => difficultySetDialog(onCreated),
    title: t('ps.dsTip', '今のセットを写して、難しさだけを変えたセットを作ります（遊び比べる用）')}, t('ps.dsBtn', '難しさ違いのセットを作る'));
}

const DS_ERRORS = {
  'preset-exists': '同じ名前のセット（{names}）がもうあります。作り直す時は、先にそのセットを消すか名前を変えてください',
  'too-many-presets': 'セットは10個までです。選んだ数だけ足すと超えるので、使っていないセットを消してから作ってください',
  'bad-levels': '作る段階を1つ以上選んでください',
  'bad-value': '曲数は 1〜50 曲です',
  'no-ss-player': ERRORS['no-ss-player'],
};

/** 難しさ違いのセットを作る小さな画面。作る段階（作る取り先に同じ名前のセットがある段階は選べない）と曲数と取り先（ScoreSaber の
 *  プレイヤーがある時）を選び、今のセットを写して作る。初期値はサーバーの setDefault・setSize（着実とチャレンジング・7曲）。
 *  作ったら onCreated(最初に作ったセットの id) */
export function difficultySetDialog(onCreated){
  const close = () => { back.remove(); document.removeEventListener('keydown', onEsc); };
  const onEsc = e => { if(e.key === 'Escape') close(); };
  const cur = current();
  const src = sourceChoice(cur ? cur.source : 'bl', {onChange: () => fillLevels()});   // BL＋SS のセットを写す時は、初めは BeatLeader
  const msg = h('p', {class: 'err small'});
  const levelsBox = h('div', {class: 'dsLevels'});
  let checks = [];
  /** 段階の欄（選んだ取り先で、同じ名前のセットがある段階は選べない。説明も取り先の物） */
  function fillLevels(){
    const to = src.value() || mapSource(cur && cur.source);
    checks = P.diff.levels.map(lv => {
      const exists = nameTaken(lv.setName, to);
      const cb = h('input', {type: 'checkbox', value: lv.id, disabled: exists, checked: !exists && P.diff.setDefault.includes(lv.id)});
      return h('label', {class: 'chk dsLevel' + (exists ? ' mute' : ''), dataset: {level: lv.id}}, cb,
        h('span', {}, h('b', {}, levelName(lv.id)), ' ', h('span', {class: 'mute'}, levelWhat(lv, to === 'ss')),
          exists ? h('span', {class: 'mute'}, t('ps.dsExists', '（同じ名前のセットがもうあります）')) : null));
    });
    levelsBox.replaceChildren(h('div', {class: 'mute small'}, t('ps.dsLevels', '作る段階')), ...checks);
  }
  fillLevels();
  const size = h('input', {type: 'number', class: 'num', id: 'dsSize', min: 1, max: 50, step: 1, value: String(P.diff.setSize)});
  const ok = h('button', {class: 'primary', onclick: create}, t('ps.create', '作る'));
  const box = h('div', {class: 'modal narrow', role: 'dialog', 'aria-modal': 'true'},
    h('h2', {}, t('ps.dsTitle', '難しさ違いのセットを作る')),
    h('p', {class: 'small'}, tf('ps.dsWhat', '「{name}」の設定を写して、難しさだけを変えたセットを作ります。', {name: cur ? cur.name : ''})),
    levelsBox,
    h('label', {class: 'cond dsSize', for: 'dsSize'}, h('span', {}, t('ps.dsSize', '1つのセットの曲数')),
      h('span', {class: 'condCtl'}, size, h('span', {class: 'mute small'}, t('set.u.playlist_size', '曲')))),
    src.el,
    h('ul', {class: 'small dsList'},
      h('li', {}, P.ss ? t('ps.ds1Src', 'セットどうしで同じ曲（別の難易度も）は入れません（易しい方のセットから1曲ずつ交互に選びます。同じ取り先のセットどうしだけ。これがオンの BL+SS のセットがあれば、その曲も入れません）')
        : t('ps.ds1', 'セットどうしで同じ曲（別の難易度も）は入れません（易しい方のセットから1曲ずつ交互に選びます）')),
      h('li', {}, t('ps.ds2', 'プレイリスト名とファイル名はセットごとに別にします（例: 次回 着実・blnext-steady.bplist）')),
      h('li', {}, t('ps.ds3', '「全部のセットを書き込む」でまとめてゲームに入れ、遊んだ後にホームの振り返りでセットごとの結果を比べられます'))),
    msg,
    h('div', {class: 'modalFoot'}, h('button', {onclick: close}, t('ps.cancel', 'やめる')), ok));
  const back = h('div', {class: 'modalBack', onclick: e => { if(e.target === back) close(); }}, box);
  document.body.append(back);
  document.addEventListener('keydown', onEsc);
  ok.focus();

  async function create(){
    const levels = checks.map(c => c.querySelector('input')).filter(c => c.checked).map(c => c.value);
    if(!levels.length){ msg.textContent = t('ps.dsErr.bad-levels', DS_ERRORS['bad-levels']); return; }
    const n = Number(size.value);
    ok.disabled = true;
    const r = await api('presets/difficulty-set', {copyFrom: cur ? cur.id : null, levels, size: size.value === '' ? size.value : n,
      source: src.value()});
    ok.disabled = false;
    if(!r.ok){
      msg.textContent = DS_ERRORS[r.error] ? tf('ps.dsErr.' + r.error, DS_ERRORS[r.error], {names: r.key || ''}) : presetErr(r.error);
      return;
    }
    P.list = r.presets; P.active = r.activePreset; P.group = r.group || P.group; P.openPractice = null;
    close();
    onCreated && onCreated(r.activePreset, r.ids.length);
  }
}

// ---- 組のセット（「ほかのセットと同じ曲を入れない」がオンのセットどうし。難しさ違いのセットを遊び比べる時） ----
// 組全部を作り直す時は、易しいセットから1曲ずつ交互に選ぶ（A → B → B → A → A …。serve.py の _draft）

/** 開いているセットが組のセットか（このセットがオンで、ほかにもオンのセットがある）。on は開いているセットの今の値 */
export const inGroup = on => !!on && P.group.some(id => id !== P.active);

/** クールダウンの項目の近くに出す「〜がオンのセット（名前・名前）で共通」（ほかにも共通のセットがある時だけ。無ければ null）。
 *  group はクールダウンの値が共通のセット（settings/get・save・reset の coolGroup。上の組 P.group と違い、BeatLeader と ScoreSaber をまたぐ。
 *  core/settings.py の COOLDOWN_KEYS）、label はその画面での exclude_other_sets の項目の名前 */
export function coolShared(group, label){
  if(!group || group.length < 2) return null;
  const mixed = group.some(p => p.source !== group[0].source);   // 取り先が違えば同じ名前のセットがあってよいので、タブと同じ印を付ける
  return h('div', {class: 'condHint coolShared'}, tf('ps.coolShared', '「{label}」がオンのセット（', {label}),
    group.flatMap((p, i) => [i ? t('ui.sep', '・') : '', mixed ? srcMark(p.source) : '', p.name]), t('ps.coolShared2', '）で共通'));
}

/** 組のセットの名前（選ぶ順）。開いているセットが P.group に無ければ（オンにした直後）最後に足す */
function groupNames(){
  const ids = P.group.includes(P.active) ? P.group : [...P.group, P.active];
  return ids.map(id => (P.list.find(p => p.id === id) || {}).name).filter(Boolean);
}

/** 組のセットで「作り直す」を押した時の小さな画面。「組のセット全部を交互に選び直す」か「このセットだけ作り直す」かを選ぶ。
 *  onPick(true＝組全部 / false＝このセットだけ)。やめた時は呼ばない */
export function rebuildDialog(onPick){
  const close = () => { back.remove(); document.removeEventListener('keydown', onEsc); };
  const onEsc = e => { if(e.key === 'Escape') close(); };
  const cur = current();
  const choice = (group, title, desc) => h('button', {class: 'rbChoice' + (group ? ' primary' : ''), dataset: {group: group ? 'all' : 'one'},
    onclick: () => { close(); onPick(group); }}, h('b', {}, title), h('span', {class: 'small'}, desc));
  const all = choice(true, t('ps.rbAll', '組のセット全部を交互に選び直す'),
    t('ps.rbAllDesc', '易しいセットから1曲ずつ交互に選びます（A → B → B → A → A … の順にして、先に選ぶ側が有利にならないようにします）。ほかのセットのリストも変わります'));
  const box = h('div', {class: 'modal narrow', role: 'dialog', 'aria-modal': 'true'},
    h('h2', {}, t('ps.rbTitle', 'リストを作り直す')),
    h('p', {class: 'small'}, tf('ps.rbWhat', '「{name}」は、ほかのセットと同じ曲を入れない組のセットです（組: {names}）。', {
      name: cur ? cur.name : '', names: groupNames().join(t('ui.sep', '・'))})),
    h('div', {class: 'rbChoices'}, all,
      choice(false, t('ps.rbOne', 'このセットだけ作り直す'),
        t('ps.rbOneDesc', 'ほかのセットのリストはそのままにして、そこに無い曲から選びます'))),
    h('div', {class: 'modalFoot'}, h('button', {onclick: close}, t('ps.cancel', 'やめる'))));
  const back = h('div', {class: 'modalBack', onclick: e => { if(e.target === back) close(); }}, box);
  document.body.append(back);
  document.addEventListener('keydown', onEsc);
  all.focus();
}

// ---- アーカイブ（使わないセットをしまっておき、後で戻す。2026-11-27 の利用者の要望） ----
// アーカイブしたセットは、タブ・全部のセットを書き込む・組のセット・ホームの振り返りに出ず、ほかのセットのリストに影響しない（serve.py）。
// 条件・画像・作ったリスト・固定した曲は残り、戻すとタブの一番後ろに出て開く。ゲームに書き込んだプレイリストのファイルには触らない。
// 課題曲リストもここでしまう・戻す（practicelists.js の archivedPart。課題曲リストを使っていない人には出さない）
const ARCHIVE_ERRORS = {
  'last-preset': 'ほかに使っているセットが無いので、アーカイブできません（セットは1つ以上要ります）',
  'too-many-presets': 'セットが10個あるので戻せません。使っていないセットをアーカイブするか消してから戻してください',
};
const archiveErr = code => ARCHIVE_ERRORS[code] ? t('ps.arErr.' + code, ARCHIVE_ERRORS[code]) : presetErr(code);

/** タブの並びの「アーカイブ」のボタン（アーカイブしたセットと課題曲リストの数も）。押すとアーカイブの小さな画面 */
function archiveTab(onPick){
  const b = h('button', {class: 'presetArc', onclick: () => archiveDialog(onPick),
    title: t('ps.arTip', '使わないセットをしまっておき、後で戻せます（しまっている間は、ほかのセットのリストに影響しません）')},
    t('ps.archive', 'アーカイブ'), P.archived + P.practiceArchived ? h('span', {class: 'archN'}, String(P.archived + P.practiceArchived)) : null);
  b._onPick = onPick;   // 数が変わった時に作り直す（take）
  return b;
}

/** id のセットをアーカイブする。返り値は API の応答（ok なら P を読み直してある） */
export async function archive(id){
  const r = await api('presets/archive', {id});
  if(r.ok) take(r);
  return r;
}
export { archiveErr };

/** アーカイブの小さな画面。上に「今開いているセット（課題曲リストを開いている時はそのリスト）をアーカイブする」、下にアーカイブしたセット
 *  （新しい順）の「戻す」「消す」。しまった・戻した時は閉じて onPick(開くセットの id)。消した時は画面に残る */
export function archiveDialog(onPick){
  const close = () => { back.remove(); document.removeEventListener('keydown', onEsc); };
  const onEsc = e => { if(e.key === 'Escape') close(); };
  const msg = h('p', {class: 'err small', role: 'status'});
  const listBox = h('div', {class: 'arList'}, h('p', {class: 'mute small'}, t('ps.arLoading', '読み込んでいます…')));
  const head = h('h3', {class: 'arHead'});
  const restored = name => toast(tf('ps.arBackDone', '「{name}」を戻しました', {name}), 'ok');
  const pr = pl.current(), cur = pr || current();
  const lone = !pr && P.list.length <= 1;
  const putBtn = h('button', {class: 'primary arPut', disabled: lone || !cur, onclick: async () => {
    putBtn.disabled = true;
    const r = await (pr ? pl.archive(pr.id) : archive(cur.id));
    if(!r.ok){ putBtn.disabled = false; msg.textContent = pr ? pl.errText(r.error) : archiveErr(r.error); return; }
    close();
    onPick && onPick(P.active);
    toast(tf('ps.arPutDone', '「{name}」をアーカイブしました。タブの「アーカイブ」から戻せます', {name: cur.name}), 'ok');
  }}, tf('ps.arPut', '「{name}」をアーカイブする', {name: cur ? cur.name : ''}));
  const closeBtn = h('button', {class: 'arClose', onclick: close}, t('ps.close', '閉じる'));
  const box = h('div', {class: 'modal arDlg', role: 'dialog', 'aria-modal': 'true'},
    h('h2', {}, t('ps.arTitle', 'アーカイブ')),
    h('p', {class: 'small'}, t('ps.arWhat', '使わないセットをしまっておき、後で戻せます。しまっている間は、タブ・「全部のセットを書き込む」・組のセット（ほかのセットと同じ曲を入れない）・ホームの振り返りに出ず、ほかのセットのリストに影響しません。')),
    h('p', {class: 'mute small'}, t('ps.arKeep', '条件・画像・作ったリスト・固定した曲はそのまま残ります。「戻す」とタブの一番後ろに出ます（作った時のリストのままで、今のデータで作り直すと変わる時は知らせが出ます）。ゲームに書き込んだプレイリストはそのまま残るので、要らなければゲームか BSManager で消してください。')),
    h('div', {class: 'arNow'}, putBtn,
      lone ? h('span', {class: 'mute small'}, t('ps.arLone', 'ほかに使っているセットが無いので、アーカイブできません')) : null),
    head, listBox, pl.archivedPart({msg, onRestored: name => { close(); onPick && onPick(P.active); restored(name); }}), msg,
    h('div', {class: 'modalFoot'}, closeBtn));
  const back = h('div', {class: 'modalBack', onclick: e => { if(e.target === back) close(); }}, box);
  document.body.append(back);
  document.addEventListener('keydown', onEsc);
  (lone ? closeBtn : putBtn).focus();
  load_();

  async function load_(){
    const r = await api('presets/archived');
    if(!r.ok){ msg.textContent = archiveErr(r.error); return; }
    fillList(r.archived);
  }
  function fillList(items){
    head.textContent = tf('ps.arList', 'アーカイブしたセット（{n}）', {n: items.length});
    listBox.replaceChildren(items.length ? h('ul', {class: 'arItems'}, items.map(row))
      : h('p', {class: 'mute small arEmpty'}, t('ps.arEmpty', 'アーカイブしたセットはありません')));
  }
  function row(x){
    const facts = [x.level ? levelName(x.level) : t('ps.lv.customShort', 'カスタム'),
      x.modes.map(modeName).join(t('ui.sep', '・')),
      tf('ps.arSize', '{n}曲', {n: x.playlistSize})];
    if(x.starMin || x.starMax) facts.push('★' + (x.starMin ? x.starMin : t('ps.arAuto', '自動')) + t('ui.range', '〜') + (x.starMax || ''));
    const del = deleteButton('small danger arDel', t('ps.arDel', '消す'), async () => {
      const r = await api('presets/delete', {id: x.id});
      if(!r.ok){ msg.textContent = archiveErr(r.error); return; }
      take(r);
      msg.textContent = '';
      fillList(r.archived);
    });
    const back_ = h('button', {class: 'small primary arBack', onclick: async () => {
      const r = await api('presets/restore', {id: x.id});
      if(!r.ok){ msg.textContent = archiveErr(r.error); return; }
      take(r);
      P.openPractice = null;   // 戻したセットを開く
      close();
      onPick && onPick(P.active);
      restored(x.name);
    }}, t('ps.arBack', '戻す'));
    return h('li', {class: 'arItem', dataset: {preset: x.id}},
      h('div', {class: 'arInfo'},
        h('b', {class: 'arName'}, showMarks() || x.source !== 'bl' ? srcMark(x.source) : null, x.name),
        h('div', {class: 'mute small'}, facts.join(t('ui.sep', '・'))),
        h('div', {class: 'mute small'}, h('span', {class: 'when'}, tf('ps.arAt', '{t} にアーカイブ', {t: md(x.archivedAt)})),
          x.lastExport ? [t('ui.slash', ' ／ '), h('span', {class: 'when'}, tf('ps.arExp', '最後の出力 {t}', {t: md(x.lastExport)}))] : null)),
      h('div', {class: 'arActs'}, back_, del));
  }
}

/** 2回押して消すボタン（間違えて消さないように。設定画面の「このセットを消す」と同じ）。onDelete は2回目に押した時に呼ぶ */
export function deleteButton(cls, label, onDelete){
  let armed = null;
  const b = h('button', {class: cls, onclick: async () => {
    if(!armed){
      b.textContent = t('ps.arDelConfirm', 'もう一度押すと消します');
      armed = setTimeout(() => { armed = null; b.textContent = label; }, 4000);
      return;
    }
    clearTimeout(armed); armed = null;
    await onDelete();
  }}, label);
  return b;
}

const MODE_NAMES = {Standard: '両手', OneSaber: 'ワンセイバー'};
/** モードの名前（両手・ワンセイバー。ほかは BeatLeader の名前のまま） */
export const modeName = m => t('mode.' + m, MODE_NAMES[m] || m);
export const md = sec => new Date(sec * 1000).toLocaleDateString('ja-JP', {year: 'numeric', month: 'numeric', day: 'numeric'});
