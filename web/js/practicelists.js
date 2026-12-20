// 課題曲リスト（自分で集めた曲から毎回作るプレイリスト。v2.1.0。docs/開発メモ/課題曲リスト.md）の小道具:
//  - プレイリストの画面のタブの並びの右に並べるタブと「＋ 課題曲リスト」（presets.js の tabs が呼ぶ。セットとは別の物なので、区切りと「課題」の印を付ける）
//  - 曲を押すと出る行の「課題曲に入れる」と、送り先を選ぶ小さな画面（プレイリスト・ホーム・似ている人の画面。replays.js が呼ぶ）。移す・写すも同じ画面
//  - アーカイブの小さな画面（presets.js の archiveDialog）に足す、課題曲リストの分
// リストの中身の画面は screens/practice.js。リストの並び・開いている番号は presets.js の P（practice・practiceArchived・openPractice）に持つ
import { api } from './api.js';
import { t, tf } from './i18n.js';
import { h } from './util.js';
import { toast } from './main.js';
import { P, sortTabs, deleteButton, md } from './presets.js';

const ERRORS = {
  'bad-name': '名前を1〜30文字で入れてください',
  'bad-value': 'その値は使えません',
  'too-many-lists': '課題曲リストはこれ以上作れません（10個まで）。使っていないリストをアーカイブするか消してください',
  'too-many-archived': 'アーカイブした課題曲リストは20個までです。要らないリストを消してからアーカイブしてください',
  'too-many-songs': '1つの課題曲リストに集められるのは500曲までです（難易度を決めるリストでは、同じ曲の違う難易度を別に数えます）',
  'no-list': 'その課題曲リストはもうありません',
  'no-song': 'その曲はもうリストにありません',
  'no-undo': '元に戻せませんでした。もう一度集めてください',
  'no-playlist': 'そのプレイリストは見つかりませんでした。一覧から選び直してください',
  'bad-playlist': 'そのプレイリストは読めませんでした',
  'no-import': '取り込みが終わっています。もう一度選び直してください',
};
export const errText = code => t('pr.err.' + code, ERRORS[code] || t('pr.err', '操作に失敗しました'));

/** 開いている課題曲リスト（P.practice の中の物。セットを開いていれば null） */
export const current = () => P.practice.find(x => x.id === P.openPractice) || null;

/** サーバーの応答（status・practice/*）から、タブに出す物を読み直す。開いていたリストが無くなっていれば（消した・しまった）、セットに戻る */
export function take(r){
  if(!r.practice) return;
  P.practice = r.practice;
  P.practiceArchived = r.practiceArchived || 0;
  if(!current()) P.openPractice = null;
}

let changed = () => {};
/** リストが増えた・減った時に呼ぶ関数を決める（プレイリストの画面が、タブの並びと右のボタンを描き直す） */
export function onChange(fn){ changed = fn; }

/** 課題曲リストの操作の応答を受け取る（take）。タブに出る物（リストの数・並び・名前・アーカイブの数）が変わったら知らせる */
export function apply(r){
  const key = () => JSON.stringify([P.practice.map(x => [x.id, x.name]), P.practiceArchived]);
  const before = key();
  take(r);
  if(key() !== before) changed();
}

// ---- タブ ----
/** 課題曲リストのタブと「＋ 課題曲リスト」。onPick() はタブを切り替えた後に呼ぶ（画面を読み直す）。並べ替えはセットのタブと同じ作法（presets.js の sortTabs） */
export function tabs(onPick){
  const box = h('span', {class: 'practiceTabs'});
  const sorting = sortTabs(box, 'practice', {ids: () => P.practice.map(x => String(x.id)), onOrder: (ids, focusId) => {
    P.practice = ids.map(id => P.practice.find(x => String(x.id) === id));
    fill();
    if(focusId){ const b = box.querySelector(`.presetTab[data-practice="${focusId}"]`); if(b) b.focus(); }
    orderQ = orderQ.then(() => api('practice/reorder', {ids: ids.map(Number)})).then(async r => {
      take(r.ok ? r : await api('status'));   // 保存できなければサーバーの並びに戻す
      if(!r.ok && box.isConnected) fill();
    });
  }});
  const pick = id => { P.openPractice = id; onPick(); };
  const tab = x => {
    const on = x.id === P.openPractice;
    return h('button', {class: 'presetTab' + (on ? ' on' : ''), role: 'tab', ...sorting(String(x.id)), 'aria-selected': on ? 'true' : 'false',
      title: t('pr.tabTip', '課題曲リスト: 自分で集めた曲の中から、毎回プレイリストを作ります') + (P.practice.length > 1 ? '\n' + t('pr.tabMove', 'ドラッグか Alt+←→ で並びを変えられます') : ''),
      onclick: () => { if(!on) pick(x.id); }}, h('span', {class: 'srcMark pr'}, t('pr.mark', '課題')), x.name);
  };
  const add = h('button', {class: 'presetTab add prNew', onclick: () => createDialog(pick),
    title: t('pr.addTip', '自分で集めた曲（練習したい曲・好きな曲など）の中から、毎回プレイリストを作るリストを足します')},
    t('ps.addMark', '＋ '), t('pr.add', '課題曲リスト'));
  const fill = () => box.replaceChildren(h('span', {class: 'tabSep', 'aria-hidden': 'true'}), ...P.practice.map(tab), add);
  fill();
  return box;
}
let orderQ = Promise.resolve();   // 並びの保存は送った順に1つずつ

// ---- 小さな画面 ----
/** 小さな画面を出す。body(close) は中身（の並び）。Esc・外を押すと閉じる。closed は閉じた時に呼ぶ */
export function dialog(cls, body, closed = null){
  const close = () => { back.remove(); document.removeEventListener('keydown', onEsc); if(closed) closed(); };
  const onEsc = e => { if(e.key === 'Escape') close(); };
  const back = h('div', {class: 'modalBack', onclick: e => { if(e.target === back) close(); }},
    h('div', {class: 'modal ' + cls, role: 'dialog', 'aria-modal': 'true'}, body(close)));
  document.body.append(back);
  document.addEventListener('keydown', onEsc);
  return back;
}

const nameInput = (onEnter, value = '') => h('input', {type: 'text', class: 'wide', maxlength: 30, value, 'data-i18n-ph': 'pr.namePh', placeholder: '例: 練習したい曲',
  onkeydown: e => { if(e.key === 'Enter') onEnter(); }});

/** 課題曲リストを作る小さな画面。作ったら onCreated(番号) */
function createDialog(onCreated){
  const msg = h('p', {class: 'err small', role: 'status'});
  dialog('narrow prNewDlg', close => {
    const name = nameInput(create);
    async function create(){
      const r = await api('practice/create', {name: name.value});
      if(!r.ok){ msg.textContent = errText(r.error); return; }
      take(r);
      close();
      onCreated(r.id);
    }
    setTimeout(() => name.focus());
    return [h('h2', {}, t('pr.newTitle', '課題曲リストを作る')),
      h('p', {class: 'small'}, t('pr.newWhat', '練習したい曲・好きな曲・得意なマッパーの曲などを自分で集めて、その中から毎回プレイリストを作ります。点を取るためのセットとは別の物です（課題曲で遊んだ日も、点を取るためのセットのクールダウンには数えます）。')),
      h('p', {class: 'small'}, t('pr.newDiffs', '集めるのは曲だけで、難易度はゲームの中で選びます（作った後に「条件」の「難易度」で変えられます）。')),
      h('label', {class: 'cond'}, h('span', {}, t('pr.name', 'リストの名前')), name), msg,
      h('div', {class: 'modalFoot'}, h('button', {onclick: close}, t('ps.cancel', 'やめる')), h('button', {class: 'primary', onclick: create}, t('ps.create', '作る')))];
  });
}

/** 曲を送る課題曲リストを選ぶ小さな画面。where は practice/where に送る物（曲）、acts は [{label, done, send(送り先)}]＝送り先ごとのボタン
 *  （send は API の応答。送り先は {to: 番号} か {name: 新しいリストの名前}）。もう入っているリストは押せない。難易度の名前は、難易度を決めるリストが
 *  ある時だけ出し、その時は、曲だけが入るリスト（whole）に印を付ける */
async function destDialog({title, where, acts}){
  const w = await api('practice/where', where);
  if(!w.ok){ toast(errText(w.error), 'err'); return; }
  const diff = ({ExpertPlus: 'Expert+'})[w.song.difficulty] || w.song.difficulty || '';
  const msg = h('p', {class: 'err small', role: 'status'}), byDiff = w.lists.some(x => !x.whole);
  dialog('narrow prDest', close => {
    const name = nameInput(() => go(acts[0], {name: name.value}));
    let busy = false;
    async function go(act, dest){
      if(busy) return;
      busy = true;
      const r = await act.send(dest);
      busy = false;
      if(!r.ok){ msg.textContent = errText(r.error); return; }
      close();
      toast(act.done(w.song.song || '', (r.sent || r).name), 'ok');
      apply(r);
    }
    const btn = (act, i, dest, off = false) => h('button', {class: 'small' + (i ? '' : ' primary'), disabled: off, onclick: () => go(act, dest())}, act.label);
    return [h('h2', {}, title),
      h('p', {class: 'prDestSong'}, h('b', {}, w.song.song || ''), byDiff && diff ? [' ', h('span', {class: 'mute'}, diff),
        w.song.mode !== 'Standard' ? h('span', {class: 'mute'}, ' ' + w.song.mode) : null] : null),
      w.lists.length ? h('ul', {class: 'prDests'}, w.lists.map(x => h('li', {class: x.has ? 'has' : '', dataset: {list: x.id}},
        h('span', {class: 'prDestName'}, x.name, ' ', h('span', {class: 'mute small'}, tf('pr.songs', '{n}曲', {n: x.songs}),
          byDiff && x.whole ? [t('ui.sep', '・'), t('pr.songOnly', '曲だけ')] : null)),
        x.has ? h('span', {class: 'okText small'}, '✓ ', t('pr.has', 'もう入っています')) : acts.map((a, i) => btn(a, i, () => ({to: x.id}))))))
        : h('p', {class: 'mute small'}, t('pr.noLists', '課題曲リスト（自分で集めた曲から毎回作るプレイリスト）がまだありません。名前を付けて作ると、この曲が入ります。')),
      h('div', {class: 'prDestNew'}, h('label', {class: 'cond'}, h('span', {}, w.lists.length ? t('pr.orNew', '新しいリストを作って入れる') : t('pr.name', 'リストの名前')), name),
        h('div', {class: 'prDestActs'}, acts.map((a, i) => btn({...a, label: a.labelNew}, i, () => ({name: name.value}))))),
      msg, h('div', {class: 'modalFoot'}, h('button', {onclick: close}, t('ps.cancel', 'やめる')))];
  });
}

/** 曲を押すと出る行に置く「課題曲に入れる」のボタン。source・id は曲のある取り先とその譜面の ID */
export function addButton({source, id}){
  return h('button', {class: 'small prAdd', title: t('pr.addSongTip', '課題曲リスト（自分で集めた曲から毎回作るプレイリスト）にこの曲を入れます'),
    onclick: () => destDialog({title: t('pr.addSong', '課題曲に入れる'), where: {source, id}, acts: [{label: t('pr.put', '入れる'), labelNew: t('pr.putNew', '作って入れる'),
      done: (song, name) => tf('pr.added', '「{song}」を課題曲リスト「{name}」に入れました。', {song, name}),
      send: dest => api('practice/songs/add', {...dest, songs: [{source, id}]})}]})}, t('pr.addSong', '課題曲に入れる'));
}

/** 課題曲リスト list の曲 song を、ほかの課題曲リストへ移す・写す。終わったら onDone(応答) */
export function sendDialog(list, song, onDone){
  const send = move => async dest => {
    const r = await api('practice/songs/send', {id: list, song, move, ...dest});
    if(r.ok) onDone(r);
    return r;
  };
  return destDialog({title: t('pr.send', 'ほかの課題曲リストへ'), where: {list, song}, acts: [
    {label: t('pr.move', '移す'), labelNew: t('pr.moveNew', '作って移す'), send: send(true), done: (s, name) => tf('pr.moved', '「{song}」を「{name}」へ移しました。', {song: s, name})},
    {label: t('pr.copy', '写す'), labelNew: t('pr.copyNew', '作って写す'), send: send(false), done: (s, name) => tf('pr.copied', '「{song}」を「{name}」にも入れました。', {song: s, name})}]});
}

// ---- アーカイブ ----
/** 課題曲リストをアーカイブする。返り値は API の応答 */
export async function archive(id){
  const r = await api('practice/archive', {id});
  if(r.ok) take(r);
  return r;
}

export const PICK_NAMES = {stale: 'しばらく遊んでいない順', gain: '伸びそうな順', mix: '半分ずつ'};
export const pickName = id => t('pr.pick.' + id, PICK_NAMES[id] || id);

/** アーカイブの小さな画面（presets.js）に足す「アーカイブした課題曲リスト」の欄。課題曲リストを使っていない人には出さない（null）。
 *  msg は失敗の理由を出す所、onRestored(名前) は戻した後（戻したリストを開いてある） */
export function archivedPart({msg, onRestored}){
  if(!P.practice.length && !P.practiceArchived) return null;
  const head = h('h3', {class: 'arHead'}), list = h('div', {class: 'arList prArchived'});
  const fill = rows => {
    head.textContent = tf('pr.arList', 'アーカイブした課題曲リスト（{n}）', {n: rows.length});
    list.replaceChildren(rows.length ? h('ul', {class: 'arItems'}, rows.map(row))
      : h('p', {class: 'mute small arEmpty'}, t('pr.arEmpty', 'アーカイブした課題曲リストはありません')));
  };
  const call = async (name, id, then) => {
    const r = await api(name, {id});
    if(!r.ok){ msg.textContent = errText(r.error); return; }
    msg.textContent = '';
    then(r);
  };
  const row = x => h('li', {class: 'arItem', dataset: {practice: x.id}},
    h('div', {class: 'arInfo'}, h('b', {class: 'arName'}, h('span', {class: 'srcMark pr'}, t('pr.mark', '課題')), x.name),
      h('div', {class: 'mute small'}, [tf('pr.arSongs', '集めた曲 {n}', {n: x.songs}), pickName(x.pick), tf('ps.arSize', '{n}曲', {n: x.size})].join(t('ui.sep', '・'))),
      h('div', {class: 'mute small'}, h('span', {class: 'when'}, tf('ps.arAt', '{t} にアーカイブ', {t: md(x.archivedAt)})))),
    h('div', {class: 'arActs'},
      h('button', {class: 'small primary arBack', onclick: () => call('practice/restore', x.id, r => { take(r); P.openPractice = x.id; onRestored(x.name); })}, t('ps.arBack', '戻す')),
      deleteButton('small danger arDel', t('ps.arDel', '消す'), () => call('practice/delete', x.id, r => { apply(r); fill(r.archived); }))));
  api('practice/archived').then(r => { if(r.ok) fill(r.archived); });
  return h('div', {}, head, list);
}
