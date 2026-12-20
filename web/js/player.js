// 手元（Beat Saber のフォルダ）にある曲の音を鳴らす（v2.1.0。2026-12-16 の利用者の要望「手元に曲があるヤツは音楽を再生できるようにできないか」。
// docs/開発メモ/組み立てとおすすめの画面.md の「手元にある曲の音」）。曲の画像（util.js の songCover）に、手元にある曲だけ ▶ を重ね、押すと画面の下に操作の帯を出して鳴らす。
//  - どの曲が手元にあるかは serve.py の songs/local（hash の一覧）。画面を開くたびに聞く（check。main.js の show）が、一覧が来るのは変わった時だけ。
//    行を描くたびには聞かない（覚えた一覧 have で決める）。調べ終わるまでは ▶ が出ないだけで、画面は待たせない
//  - 鳴らすのは <audio>。合言葉のヘッダーを付けられないので、song/play に hash を送って、その時だけの番号の URL をもらう
//  - 1曲ずつ。画面を切り替えても鳴り続ける（帯は本文 #main の外）。終わったら止まる（次の曲へは進まない）
//  - 鳴らし始めるのはゲームの試聴と同じ所。音の大きさは設定 play_volume に覚える
import { api } from './api.js';
import { t, tf } from './i18n.js';
import { $, h } from './util.js';
import { toast } from './main.js';

const POLL = 1500;   // まだ調べている時に、もう一度聞くまで（ms）
let have = new Set(), gen = null;      // 手元にある曲の hash と、その一覧の番号
let asking = false, timer = null;
let el = null, audio = null, ui = null;   // 操作の帯と、その中の部品（初めて鳴らす時に作り、使い回す）
let now = null;        // 帯に出ている曲 {hash, name, start}
let turn = 0;          // 曲を押すたびに増える番号（答えを待つ間に別の曲を押した・閉じた時、前の答えを使わない）
let holding = false;   // 位置のつまみを動かしている間（鳴っている位置で上書きしない）

/** 手元にある曲をサーバーに確かめ、出ている画像の ▶ を直す（画面を開くたび） */
export async function check(){
  paintBar();   // 言語を切り替えた時
  if(asking) return;
  asking = true;
  clearTimeout(timer);
  const r = await api('songs/local', {gen});
  asking = false;
  if(!r.ok) return;
  if(Array.isArray(r.hashes)){
    gen = r.gen;
    have = new Set(r.hashes);
    document.querySelectorAll('.coverBox').forEach(mark);
  }
  if(r.running) timer = setTimeout(check, POLL);
}

/** 曲の画像の枠（util.js の songCover）に、手元にある曲なら ▶ を付ける（無くなっていれば外す） */
export function mark(box){
  const b = box.querySelector('.playBtn');
  if(!have.has(box.dataset.hash)){ if(b) b.remove(); box.classList.remove('playing'); return; }
  // 行・見出しを押した時の動き（欄が開く・取り込みの印が変わる）や、一覧のキーの操作（スペースで固定など）と混ざらないようにする
  if(!b) box.append(h('button', {type: 'button', class: 'playBtn', onclick: e => { e.preventDefault(); e.stopPropagation(); press(box.dataset.hash); },
    onkeydown: e => { if(e.key === ' ' || e.key === 'Enter') e.stopPropagation(); }}, h('span', {class: 'playIco'})));
  paint(box);
}

const sounding = () => !!now && !audio.paused;
const label = (b, text) => { b.title = text; b.setAttribute('aria-label', text); };
function paint(box){
  const b = box.querySelector('.playBtn'), mine = !!now && now.hash === box.dataset.hash, on = mine && sounding();
  box.classList.toggle('playing', mine);
  b.classList.toggle('on', on);
  label(b, on ? t('play.pause', '一時停止') : t('play.song', 'この曲を再生する'));
}
function paintAll(){
  document.querySelectorAll('.coverBox:has(.playBtn)').forEach(paint);
  paintBar();
}

// ---- 鳴らす・止める ----
async function press(hash){
  if(now && now.hash === hash){ toggle(); return; }
  const mine = ++turn, r = await api('song/play', {hash});
  if(mine !== turn) return;
  if(!r.ok){ failed(r.error); return; }
  if(!el) build(r.volume);
  if(!el.isConnected){ $('#main').after(el); document.body.classList.add('hasPlayer'); }
  now = {hash, name: r.name || hash, start: r.start};
  audio.src = r.url;
  audio.currentTime = r.start;   // まだ読み込んでいないので、鳴らし始める位置になる
  go();
  paintAll();
}
// 鳴らせない時の知らせは、音の error の出来事で出す（ここで断られるのは、読み込む間に曲を替えた・閉じた時など）
const go = () => audio.play().catch(() => paintAll());
const toggle = () => audio.paused ? go() : audio.pause();

function failed(code){
  toast(code === 'no-local-song' ? t('play.gone', 'この曲は Beat Saber のフォルダに見つかりませんでした（消したか、名前が変わったようです）。')
    : t('play.bad', 'この曲の音のファイルを再生できませんでした。'), 'err');
  check();
}

function close(){
  turn++;
  now = null;
  audio.pause();
  audio.removeAttribute('src');
  audio.load();   // 読み込みもやめる
  el.remove();
  document.body.classList.remove('hasPlayer');
  paintAll();
}

// ---- 下の操作の帯 ----
const mmss = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
const length = () => Number.isFinite(audio.duration) ? audio.duration : 0;

function build(volume){
  audio = h('audio', {preload: 'auto', onplay: paintAll, onpause: paintAll, onended: paintAll, ontimeupdate: tick, onseeked: tick, ondurationchange: tick,
    onloadedmetadata: () => { if(now && now.start >= length() - 1) audio.currentTime = 0; },   // 試聴の始まりが曲の外
    onerror: () => { if(now){ close(); failed('bad'); } }});
  audio.volume = volume / 100;
  ui = {
    toggle: h('button', {type: 'button', class: 'plToggle', onclick: toggle}, h('span', {class: 'playIco'})),
    name: h('span', {class: 'plName'}),
    at: h('span', {class: 'num plAt'}), len: h('span', {class: 'num plLen mute'}),
    pos: h('input', {type: 'range', class: 'plPos', min: 0, step: 1, oninput: () => { holding = true; showAt(+ui.pos.value); },
      onchange: () => { holding = false; audio.currentTime = +ui.pos.value; tick(); },
      // 動かして元の位置に戻して離した時は change が来ない
      onpointerup: () => setTimeout(() => { holding = false; })}),
    volLbl: h('span', {class: 'small mute'}),
    vol: h('input', {type: 'range', class: 'plVol', min: 0, max: 100, step: 5, value: String(volume), oninput: () => { audio.volume = ui.vol.value / 100; },
      onchange: () => { api('settings/save', {changes: {play_volume: +ui.vol.value}}); }}),
    close: h('button', {type: 'button', class: 'icon plClose', onclick: close}, '✕'),
  };
  el = h('section', {id: 'player'}, audio, ui.toggle, ui.name, ui.at, ui.pos, ui.len, h('label', {class: 'plVolBox'}, ui.volLbl, ui.vol), ui.close);
}

function paintBar(){
  if(!now) return;
  el.setAttribute('aria-label', t('play.bar', '曲の再生'));
  ui.toggle.classList.toggle('on', sounding());
  label(ui.toggle, sounding() ? t('play.pause', '一時停止') : t('play.go', '再生'));
  ui.name.textContent = ui.name.title = now.name;
  ui.volLbl.textContent = t('play.vol', '音量');
  ui.pos.setAttribute('aria-label', t('play.pos', '再生する位置'));
  label(ui.close, t('play.close', '再生をやめて閉じる'));
  tick();
}

// 鳴っている位置（時刻と位置のつまみ）
function tick(){
  if(!now) return;
  const len = length();
  ui.pos.disabled = !len;
  ui.pos.max = String(Math.floor(len));
  ui.len.textContent = len ? mmss(len) : '–:––';
  if(!holding){ ui.pos.value = String(Math.floor(audio.currentTime)); showAt(audio.currentTime); }
}
function showAt(sec){
  ui.at.textContent = mmss(sec);
  ui.pos.setAttribute('aria-valuetext', tf('play.posAt', '{len} のうち {at}', {at: mmss(sec), len: mmss(length())}));
}
