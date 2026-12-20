// プレイリストの画面の一覧の部品。点を取るためのセットの一覧（screens/recommend.js）と、課題曲リストの一覧（screens/practice.js）で同じ物を使う:
// 日時・精度・長さの書き方、曲名の下の譜面の特徴の行、見出しの行（押すと並べ替え）、行のドラッグでの並べ替え、キーの操作
import { t, tf } from './i18n.js';
import { h, fmt } from './util.js';

// ---- 書き方 ----
// 時刻の表示（月/日 時:分）と、日付＋何日前
export function when(sec){
  return new Date(sec * 1000).toLocaleString('ja-JP', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'});
}
export function daysAgo(sec){
  const d = Math.floor((Date.now() / 1000 - sec) / 86400);
  return d <= 0 ? t('rec.today', '今日') : tf('rec.daysAgo', '{n}日前', {n: d});
}
export function dateOnly(sec){
  return new Date(sec * 1000).toLocaleDateString('ja-JP', {year: 'numeric', month: 'numeric', day: 'numeric'});
}
export function dateDays(sec){ return tf('rec.dateDays', '{d}（{ago}）', {d: dateOnly(sec), ago: daysAgo(sec)}); }

export function pct(v, d = 2){ return v == null ? '—' : fmt(100 * v, d) + '%'; }
export function diffName(s){ return ({ExpertPlus: 'Expert+'})[s] || s || ''; }
/** ★の幅（難易度を決めない課題曲。stars＝一番上・starsMin＝一番下）。★が無ければ '—' */
export function starRange(x){
  if(x.stars == null) return '—';
  return x.starsMin != null && fmt(x.starsMin, 2) !== fmt(x.stars, 2) ? fmt(x.starsMin, 2) + t('ui.range', '〜') + fmt(x.stars, 2) : fmt(x.stars, 2);
}
export function mmss(sec){ return sec ? Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0') : '—'; }

// ---- 行の部品 ----
export const njsText = v => 'NJS ' + fmt(v, v % 1 ? 1 : 0);
/** 曲名の下の行: NJS・BPM・ノーツ数・1秒あたりのノーツ数・マッパー（「これは無理」を一覧で見分けられるように）。
 *  feat(key, 値, 文) は色を付ける値（njs・nps）の部品を作る関数（省くと色なし） */
export function featLine(c, feat = (key, v, text) => h('span', {}, text)){
  const xs = [
    c.njs != null ? feat('njs', c.njs, njsText(c.njs)) : null,
    c.bpm != null ? h('span', {}, 'BPM ' + fmt(c.bpm, 0)) : null,
    c.notes != null ? h('span', {}, tf('rec.notes', '{n}ノーツ', {n: fmt(c.notes)})) : null,
    c.nps != null ? feat('nps', c.nps, tf('rec.nps', '{v}/秒', {v: fmt(c.nps, 1)})) : null,
    c.mapper ? h('span', {}, c.mapper) : null,
  ].filter(Boolean);
  return xs.flatMap((x, i) => i ? [' · ', x] : [x]);
}

/** 見出しの行。cols は [{key, label, tip, num}]（label・tip は訳した物。key が無い列は押せない）。onSort(key, 今その列の順か) があれば
 *  見出しを押せる。marked は今の並びの列の key（向きの印を付ける）・dir は向き（1＝小さい順・-1＝大きい順） */
export function headRow(cols, {cls = '', marked = null, dir = 1, onSort = null} = {}){
  return h('div', {class: 'recRow head' + (cls ? ' ' + cls : '')}, cols.map(c => {
    if(!onSort || !c.key || !c.label) return h('span', {class: c.num ? 'num' : '', title: c.tip}, c.label);
    const on = marked === c.key;
    return h('button', {class: 'th' + (c.num ? ' num' : '') + (on ? ' on' : ''),
      title: (c.tip ? c.tip + '\n' : '') + t('rec.sortTip', '押すとこの列の順に並べ替えます（その順でプレイリストに書き出します。もう一度押すと逆の順）'),
      onclick: () => onSort(c.key, on)}, c.label, on ? h('span', {class: 'sortMark'}, dir > 0 ? '▲' : '▼') : null);
  }));
}

/** 値の並べ替え: xs を val(x) の順に（dir 1＝小さい順）。値の無い物は向きによらず最後。同じ値は今の並びのまま */
export function sortBy(xs, val, dir){
  return [...xs].sort((a, b) => {
    const x = val(a), y = val(b);
    if(x == null && y == null) return 0;
    if(x == null) return 1;
    if(y == null) return -1;
    return (x < y ? -1 : x > y ? 1 : 0) * dir;
  });
}

// ---- 並べ替え（ドラッグ・キー） ----
/** 一覧の行をドラッグで並べ替える（行の左の持ち手でつかむ。開いた欄のある行も、欄ごと動く）。指している行の上半分ならその前、
 *  下半分なら後ろに入れ、その位置に線を出す。行は .recItem[data-item]。ids() は今の並び（文字）、onOrder(ids) は並べ替えた後に呼ぶ。
 *  box は一覧の枠に付けるイベント、grip(id) は持ち手 */
export function dragRows({ids, onOrder}){
  let drag = null;   // 動かしている曲の ID
  const clear = () => document.querySelectorAll('#main .recItem:is(.dropBefore, .dropAfter)').forEach(x => x.classList.remove('dropBefore', 'dropAfter'));
  function at(e){
    const item = e.target instanceof Element ? e.target.closest('.recItem') : null;
    if(!item) return null;
    const r = item.getBoundingClientRect();
    return {item, after: e.clientY > r.top + r.height / 2};
  }
  function start(e, id){
    drag = id;
    const item = e.currentTarget.closest('.recItem');
    item.classList.add('dragging');
    if(e.dataTransfer){
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', id);
      e.dataTransfer.setDragImage(item, 24, 18);
    }
  }
  function over(e){
    const p = drag && at(e);
    if(!p) return;
    e.preventDefault();
    if(e.dataTransfer) e.dataTransfer.dropEffect = 'move';
    const cls = p.item.dataset.item === drag ? null : p.after ? 'dropAfter' : 'dropBefore';
    if(cls && p.item.classList.contains(cls)) return;
    clear();
    if(cls) p.item.classList.add(cls);
  }
  function drop(e){
    const id = drag, p = id && at(e);
    if(!p) return;
    e.preventDefault();
    end();
    const now = ids(), next = now.filter(x => x !== id);
    const i = next.indexOf(p.item.dataset.item);
    if(i < 0) return;   // 自分の上に落とした
    next.splice(i + (p.after ? 1 : 0), 0, id);
    if(next.join('\n') !== now.join('\n')) onOrder(next);
  }
  function end(){
    drag = null;
    clear();
    document.querySelectorAll('#main .recItem.dragging').forEach(x => x.classList.remove('dragging'));
  }
  return {
    box: {ondragenter: over, ondragover: over, ondrop: drop},
    grip: id => h('span', {class: 'grip', draggable: true, title: t('rec.gripTip', 'つかんで上下に動かすと並べ替えます（この順でプレイリストに書き出します）'),
      ondragstart: e => start(e, id), ondragend: end}, '⋮⋮'),
  };
}

/** 一覧のキーの操作: ↑↓ 選ぶ・Alt+↑↓ 選んだ曲を動かす・スペース・Delete・Enter。ids は見えている並び（＝書き出す順）、sel は選んでいる曲。
 *  select(id)・order(ids)・space(id)・remove(id)・open(id) を呼ぶ */
export function listKeys(e, {ids, sel, select, order, space, remove, open}){
  if(!ids.length) return;
  const i = ids.indexOf(sel);
  if((e.key === 'ArrowDown' || e.key === 'ArrowUp') && e.altKey){   // 選んだ曲を1つ上・下へ動かす（並びを保存する）
    e.preventDefault();
    const j = i + (e.key === 'ArrowDown' ? 1 : -1);
    if(i < 0 || j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    order(ids);
    showSelected();
  }else if(e.key === 'ArrowDown' || e.key === 'ArrowUp'){
    e.preventDefault();
    select(ids[i < 0 ? 0 : Math.max(0, Math.min(ids.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]);
    showSelected();
  }else if(e.key === ' ' && sel){
    e.preventDefault();
    space(sel);
  }else if((e.key === 'Delete' || e.key === 'Backspace') && sel){
    e.preventDefault();
    remove(sel);
  }else if(e.key === 'Enter' && sel) open(sel);
}
function showSelected(){ const el = document.querySelector('#main .recRow.sel'); if(el) el.scrollIntoView({block: 'nearest'}); }
