// 画面の小道具
import { applyEl } from './i18n.js';
import { mark } from './player.js';

/** innerHTML へ差し込む文字列は必ず通す（APIから来た曲名・プレイヤー名には記号やタグが入っていることがある）。
 *  文字だけなら textContent を使うのが一番安全 */
export function escHtml(s){
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}

export const $ = (sel, root = document) => root.querySelector(sel);

/** 要素を作る。attrs の on* は addEventListener（CSP で HTML 属性のハンドラは禁止）。children は文字列（textContent）か要素。
 *  'data-i18n-ph'・'data-i18n-t' を付けた時は、placeholder・title をその場で今の言語に訳す（i18n.js の applyEl） */
export function h(tag, attrs = {}, ...children){
  const el = document.createElement(tag);
  for(const [k, v] of Object.entries(attrs || {})){
    if(v == null || v === false) continue;
    if(k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if(k === 'class') el.className = v;
    else if(k === 'dataset') Object.assign(el.dataset, v);
    else if(k in el && typeof v !== 'string') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  if(attrs && (attrs['data-i18n-ph'] || attrs['data-i18n-t'])) applyEl(el);
  for(const c of children.flat()){
    if(c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** 数値の表示（桁区切り・小数の桁数） */
export function fmt(n, digits = 0){
  if(n == null || !Number.isFinite(+n)) return '—';
  return (+n).toLocaleString('ja-JP', {minimumFractionDigits: digits, maximumFractionDigits: digits});
}

/** 曲のカバー画像（serve.py の /cover/<hash>.jpg。アプリが BeatSaver の CDN から取ってきてためる。取れなければ代わりの絵が返る）。
 *  hash が 40桁の16進でなければ、代わりの絵をそのまま出す。大きさは CSS の .songCover（狭い時は小さくする）。
 *  読むのは見えた画像だけ（data-src に置いておき、見えたら src にする。COVER_MARGIN はウィンドウの端にだけ効き、本文や表の
 *  スクロールする箱の中では、箱に見えた時に読む）。loading="lazy" はブラウザが画面の数枚分先まで読むので、初めて開いた
 *  長い表（似ている人の共通曲など）で、見ない曲までアプリに BeatSaver へ取りに行かせていた。
 *  見張り（IntersectionObserver と見張りの一覧 coverWatched）は見えるまで画像を持ち続けるので、描き直しで外れた画像は、見張りが COVER_SWEEP より
 *  増えたら片付ける（覚えたままにしない）。片付けるのは「DOM に無く、見張りに入れてから COVER_KEEP_MS たった物」だけ。
 *  画面は表の行を全部作ってからまとめて入れる（作った時はまだ DOM に無い。間に await が挟まる作り方もありうる）ので、
 *  DOM に無いだけで片付けると、表を作っている途中で上限を超えた時に作ったばかりの画像まで外し、後で入れて見えても読まれず
 *  空の枠のままになった（2026-11-30。似ている人で共通曲の多い人を何人か選ぶと、次の表の上の方が空だった）。
 *  片付けの後は、残った数＋COVER_SWEEP を超えるまで次の片付けをしない（作ったばかりの画像が多くて片付けられない時に、
 *  作るたびに全部を見直さない）。
 *  返すのは画像を入れた枠（.coverBox）。手元（Beat Saber のフォルダ）にある曲には、枠の中に音を鳴らす ▶ が重なる（player.js の mark。作った時と
 *  見えた時に付け、手元の曲の一覧が変わった時は、出ている枠を player.js が直す） */
export const NO_COVER = '/icons/no-cover.svg';
const COVER_MARGIN = '150px';
const COVER_SWEEP = 500;
const COVER_KEEP_MS = 10000;
let coverIO = null;
let coverSweepAt = COVER_SWEEP;
const coverWatched = new Map();   // 見張りの画像 → 見張りに入れた時刻（performance.now）
function showCover(img){ coverWatched.delete(img); img.src = img.dataset.src; if(img.parentElement) mark(img.parentElement); }
function watchCover(img){
  if(typeof IntersectionObserver !== 'function'){ showCover(img); return; }
  coverIO = coverIO || new IntersectionObserver(es => es.forEach(e => {
    if(e.isIntersecting){ coverIO.unobserve(e.target); showCover(e.target); }
  }), {rootMargin: COVER_MARGIN});
  const now = performance.now();
  if(coverWatched.size > coverSweepAt){
    for(const [x, at] of coverWatched) if(!x.isConnected && now - at > COVER_KEEP_MS){ coverIO.unobserve(x); coverWatched.delete(x); }
    coverSweepAt = coverWatched.size + COVER_SWEEP;
  }
  coverWatched.set(img, now);
  coverIO.observe(img);
}
export function songCover(hash){
  const x = typeof hash === 'string' && /^[0-9a-f]{40}$/i.test(hash) ? hash.toLowerCase() : '';
  const url = x ? '/cover/' + x + '.jpg' : NO_COVER;
  const img = h('img', {class: 'songCover', decoding: 'async', width: 64, height: 64, alt: '', draggable: 'false', dataset: {src: url},
    onerror: () => { if(!img.src.endsWith(NO_COVER)) img.src = NO_COVER; }});   // サーバーに届かなかった時も代わりの絵に
  const box = h('span', {class: 'coverBox', dataset: {hash: x}}, img);
  if(url === NO_COVER) img.src = NO_COVER;
  else { watchCover(img); mark(box); }
  return box;
}
