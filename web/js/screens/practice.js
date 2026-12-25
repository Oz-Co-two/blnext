// 課題曲リスト（自分で集めた曲から毎回作るプレイリスト。v2.1.0）の中身。プレイリストの画面（recommend.js）で課題曲リストのタブを開いた時に、
// 枠・タブの並び・出力の欄（H。recommend.js の HOST）を借りて、左に「まとめ・今回のプレイリスト・集めた曲」、右に「選び方・曲数」を出す。
//  - 今回のプレイリストは作った時のまま（core/practice.py）。作り直すのは、選び方・曲数を変えた時と「作り直す」の時だけ。曲を入れた・外した時は
//    空いた所だけが足される。一覧の順＝書き出す順で、並べ替え方はセットの一覧と同じ（listparts.js）
//  - 画面から送るのは、リストと曲の番号・セットの id・曲の鍵（取り先と譜面の ID）・名前・曲数・選び方だけ
//  - ゲームのプレイリストからの取り込みと、マッパー・曲名で探す小さな画面は practicecollect.js
//  - 難易度を決めないリスト（D.list.diffs が 'song'。初めの値）では1曲を1行にし、★は手元で分かる難易度の幅、自己ベスト・推定・総PP は、どの難易度の
//    値かを下に添える（s.bestDiff・s.estDiff）。難易度を決めるリストでも、決めずに集めた曲は「難易度なし」の1行として同じ形で出る（s.whole）
//  - ランク外の曲（s.ranked が false）は、★・推定が無い。自己ベストと遊んだ日は、「更新」の時に BeatLeader に聞くまで分からない（s.unasked）
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { h, fmt, songCover } from '../util.js';
import { when, daysAgo, dateDays, pct, diffName, mmss, starRange, featLine, headRow, sortBy, dragRows, listKeys } from '../listparts.js';
import { toast } from '../main.js';
import { P, showMarks, srcText, mapSource, deleteButton, modeName } from '../presets.js';
import { apply, archive, dialog, errText, pickName, sendDialog } from '../practicelists.js';
import { findDialog, importDialog } from '../practicecollect.js';
import { coverButton } from '../cover.js';
import * as replays from '../replays.js';

let H = null, D = null;            // 借りている物（HOST）・開いているリストの中身（practice/get）
let sel = null, open = new Set();  // 選んでいる曲（今回のプレイリスト）・開いた行（'c'＝今回・'a'＝集めた曲 ＋ 曲の番号）
let sortKey = null, sortDir = 1;   // 今回のプレイリストを最後に見出しで並べ替えた列と向き
let allKey = 'added', allDir = 1;  // 集めた曲の並び（表示だけ。書き出す順には関係しない）
let orderQ = Promise.resolve(), orderSeq = 0;   // 並びの保存は送った順に1つずつ
let cover = null;                  // 開いているリストのプレイリストの画像 {id, url, name, el}（coverOf）

/** リスト id の中身と画像を読む（描くのは draw）。画像を読むのはここだけ（開くたびに1回）で、読めなければアプリのアイコンを出す。
 *  待つ間にほかのリストを開いていれば、遅れて届いた答えは捨てる */
export async function load(id){
  if(!D || D.list.id !== id){ sel = null; open.clear(); sortKey = null; allKey = 'added'; allDir = 1; }
  const [r, c] = await Promise.all([api('practice/get', {id}), api('cover/get', {list: id})]);
  if(P.openPractice !== id) return;
  D = r.ok ? r : null;
  cover = {id, url: c.ok ? c.dataUrl : null};
}

export function draw(host = H){
  H = host;
  if(!D){ H.frame(h('section', {class: 'card empty'}, h('p', {class: 'mute'}, errText('no-list'))), ''); return; }
  if(D.list.id !== P.openPractice) return;
  H.frame(D.songs.length ? [summary(), list(), collection()] : [summary(), guide()], conditions());
}

/** 読み直して描く（出力・全部いっぺんの操作の後）。待つ間にほかのタブ・画面へ移ったら描かない */
export async function reload(host = H){
  const id = P.openPractice, r = await api('practice/get', {id});
  if(r.ok && P.openPractice === id && host.shown()){ D = r; draw(host); }
}

/** 操作の応答（practice/get と同じ形）を受け取って描く */
function put(r){
  const here = P.openPractice === r.list.id && H.shown();
  if(here) D = r;
  apply(r);   // タブの名前・並び
  if(here) draw();
}
async function act(name, body){
  const r = await api(name, {id: D.list.id, ...body});
  if(r.ok) put(r);
  else { toast(errText(r.error), 'err'); await reload(); }
  return r.ok;
}

const whole = () => D.list.diffs === 'song';   // 難易度を決めない（曲だけの）リストか
/** 難易度の名前（両手でなければモードも）。x は {mode, difficulty} */
const diffText = x => diffName(x.difficulty) + (x.mode !== 'Standard' ? ' ' + modeName(x.mode) : '');
const byId = () => new Map(D.songs.map(s => [s.song, s]));
const ids = () => D.items.map(x => x.song);
const sep = xs => xs.filter(Boolean).flatMap((x, i) => i ? [' · ', x] : [x]);

// ---- まとめ（名前・いつ作ったか・出力） ----
// プレイリストの画像（押すと画像を選ぶ小さな画面。cover.js）。描き直すたびに作ると画像がちらつき、小さな画面を閉じた時の戻り先も無くなるので、
// 同じボタンを使い回す（名前を変えた時だけ作り直す）
function coverOf(L){
  if(!cover || cover.id !== L.id) cover = {id: L.id, url: null};
  const c = cover;
  if(!c.el || c.name !== L.name){
    c.name = L.name;
    c.el = coverButton({src: c.url || '/icons/app.png', list: L.id, name: L.name, big: true, onChange: url => { c.url = url; }});
  }
  return c.el;
}

function summary(){
  const L = D.list, by = byId(), len = D.items.reduce((a, x) => a + (by.get(x.song).duration || 0), 0);
  return h('section', {class: 'card recSum prSum'},
    h('div', {class: 'sumHead'},
      coverOf(L),
      h('div', {class: 'sumTitle'},
        h('div', {class: 'prNameRow'}, h('div', {class: 'plTitle', title: L.name}, L.name),
          h('button', {class: 'small linkBtn prRename', onclick: renameDialog}, t('pr.rename', '名前を変える'))),
        h('div', {class: 'mute small prGameTitle', title: L.gameTitle}, tf('pr.gameTitle', 'ゲームの中の名前: {v}', {v: L.gameTitle})),
        D.songs.length ? h('div', {class: 'mute small'}, tf('pr.counts', '{n}曲・合計 {len}（集めた曲 {m} の中から）', {n: D.items.length, len: mmss(len), m: D.songs.length})) : null,
        D.items.length ? [h('div', {class: 'mute small'}, h('span', {class: 'when'}, tf('pr.madeAt', '今回のプレイリストは {d} に作成', {d: when(L.madeAt)}))), exported()] : null),
      h('div', {class: 'sumMain prMain'},
        h('button', {class: 'prRebuild' + (L.changes ? ' primary' : ''), disabled: !D.songs.length, onclick: rebuild,
          title: t('pr.rebuildTip', '今のデータで、選び方の順に選び直します（手で並べた順は基本の並びに戻ります）')}, t('rec.rebuild', '作り直す')),
        L.changes ? h('div', {class: 'mute small prChanges'}, tf('pr.changes', '今のデータで作り直すと {n}曲入れ替わります', {n: L.changes})) : null)),
    H.outRow({api: {write: 'practice/export', oneclick: 'practice/export/oneclick', file: 'practice/export/file'}, body: {id: L.id}, id: L.id,
      none: !D.items.length, filename: L.filename, done: () => { reload(); H.warnStats(); }}));
}

// 前回の出力（ゲームに入っている物）と同じか
function exported(){
  const e = D.lastExport;
  if(!e) return h('div', {class: 'mute small'}, t('rec.notExported', 'まだ出力していません'));
  return e.changed ? h('div', {class: 'warnText small'}, H.exportedAt(e), tf('pr.expDiff', 'から {n}曲変わっています', {n: e.changed}))
    : h('div', {class: 'okText small'}, '✓ ', H.exportedAt(e), t('rec.expSame', 'と同じ曲です'));
}

async function rebuild(){
  const r = await H.run('one', 'practice/rebuild', {id: D.list.id});
  if(!r) return;
  if(!r.ok){ toast(errText(r.error), 'err'); return; }
  toast(t('pr.rebuilt', '今のデータで今回のプレイリストを作り直しました。'), 'ok');
  H.warnStats();
}

function renameDialog(){
  const L = D.list, msg = h('p', {class: 'err small', role: 'status'});
  dialog('narrow prRenameDlg', close => {
    const enter = {onkeydown: e => { if(e.key === 'Enter') save(); }};
    const name = h('input', {type: 'text', class: 'wide', maxlength: 30, value: L.name, ...enter});
    const title = h('input', {type: 'text', class: 'wide', maxlength: 60, value: L.title || '', placeholder: L.name, ...enter});
    async function save(){
      const r = await api('practice/save', {id: L.id, changes: {name: name.value, title: title.value}});
      if(!r.ok){ msg.textContent = errText(r.error); return; }
      close();
      put(r);
    }
    setTimeout(() => name.focus());
    return [h('h2', {}, t('pr.rename', '名前を変える')),
      h('label', {class: 'cond'}, h('span', {}, t('pr.name', 'リストの名前')), name),
      h('label', {class: 'cond'}, h('span', {}, t('pr.title', 'ゲームの中の名前（空ならリストの名前と同じ）')), title),
      h('p', {class: 'mute small'}, t('pr.titleNote', 'ゲームの中では、頭に [MY] が付きます（BeatLeader の [BL]・ScoreSaber の [SS] のプレイリストと見分けるため）。')), msg,
      h('div', {class: 'modalFoot'}, h('button', {onclick: close}, t('ps.cancel', 'やめる')), h('button', {class: 'primary', onclick: save}, t('pr.save', '変える')))];
  });
}

// ---- 今回のプレイリスト ----
const COL_FIRST = {name: 1, stars: -1, best: -1, last: 1, est: -1, gain: -1};   // 最初に見出しを押した時の向き（-1＝大きい順）
const cols = () => whole() ? [
  {key: 'name', label: t('pr.th.songOnly', '曲 / マッパー')},
  {key: 'stars', label: '★', num: true, tip: t('pr.th.starsSong', '手元で分かるランクの難易度の★の幅（BeatLeader でランクでない難易度は ScoreSaber の★）。並べ替えは一番上の★の順')},
  {key: 'best', label: t('rec.th.best', '自己ベスト'), num: true, tip: t('pr.th.bestSong', '一番最近遊んだ難易度の自己ベスト')},
  {key: 'last', label: t('pr.th.last', '最後に遊んだ'), num: true, tip: t('pr.th.lastSong',
    'どの難易度でも、最後に遊んだ日（BeatLeader の挑戦の記録と、BeatLeader・ScoreSaber の自己ベストの日の一番新しい物）。ScoreSaber だけでランクの難易度は、自己ベストを出した日しか分かりません。ランク外の曲は、最後の「更新」で BeatLeader に聞いた日です')},
  {key: 'est', label: t('rec.th.est', '推定精度'), num: true, tip: t('pr.th.estSong', '次に遊んだ日に出せそうな精度。その曲の中で一番伸びそうな難易度の値（一番左の BeatLeader のセットの計算の設定で求めた物）')},
  {key: 'gain', label: t('rec.th.gain', '総PP'), num: true, tip: t('pr.th.gainSong', 'その曲の中で一番伸びそうな難易度で増える総PP（有効PP）の見込み')},
  {key: null, label: ''},
] : [
  {key: 'name', label: t('rec.th.song', '曲・難易度 / マッパー')},
  {key: 'stars', label: '★', num: true, tip: t('pr.th.starsTip', 'BeatLeader の★。BeatLeader でランクでない曲は ScoreSaber の★（「SS」の印）。どちらでもランクでない曲は「—」')},
  {key: 'best', label: t('rec.th.best', '自己ベスト'), num: true},
  {key: 'last', label: t('pr.th.last', '最後に遊んだ'), num: true, tip: t('pr.th.lastTip',
    '最後に遊んだ日（BeatLeader の挑戦の記録と、BeatLeader・ScoreSaber の自己ベストの日の一番新しい物）。ScoreSaber だけでランクの曲は、自己ベストを出した日しか分かりません。ランク外の曲は、最後の「更新」で BeatLeader に聞いた日です')},
  {key: 'est', label: t('rec.th.est', '推定精度'), num: true, tip: t('pr.th.estTip', '次に遊んだ日に出せそうな精度（一番左の BeatLeader のセットの計算の設定で求めた物）')},
  {key: 'gain', label: t('rec.th.gain', '総PP'), num: true, tip: t('pr.th.gainTip', 'この曲で増える総PP（有効PP）の見込み')},
  {key: null, label: ''},
];
const val = key => s => key === 'name' ? (s.name || '').toLowerCase() : s[key];
const sorted = (key, dir) => { const by = byId(); return sortBy(ids(), i => val(key)(by.get(i)), dir); };

const DRAG = dragRows({ids: () => ids().map(String), onOrder: xs => setOrder(xs.map(Number))});

function list(){
  const by = byId(), L = D.list;
  const marked = sortKey && sorted(sortKey, sortDir).join() === ids().join() ? sortKey : null;
  return h('section', {class: 'card recList prNow', tabindex: '0', onkeydown: onKey, ...DRAG.box},
    h('div', {class: 'cardHead listHead'}, h('h2', {}, t('pr.now', '今回のプレイリスト')),
      h('span', {class: 'mute small'}, t('pr.keys', '↑↓ 選ぶ・Alt+↑↓ 動かす・スペース 毎回入れる・Delete 今回は外す・クリックで自分のリプレイ'))),
    D.items.length > 1 ? h('div', {class: 'orderBar'},
      h('button', {class: 'small orderReset', disabled: !L.manualOrder, onclick: () => setOrder(null),
        title: t('pr.orderResetTip', '選んだ順（毎回必ず入れる曲 → 伸びそうな曲 → しばらく遊んでいない曲）に戻します')}, t('rec.orderReset', '基本の並びに戻す')),
      h('span', {class: 'mute small'}, t('rec.orderHint',
        'この順でプレイリストに書き出します。見出しを押す・行の左の ⋮⋮ をドラッグする・Alt+↑↓ で並べ替えられます。'))) : null,
    headRow(cols(), {cls: 'prRow', marked, dir: sortDir, onSort: (key, on) => {
      sortDir = on ? -sortDir : COL_FIRST[key];
      sortKey = key;
      setOrder(sorted(sortKey, sortDir));
    }}),
    D.items.length ? D.items.map(x => row(by.get(x.song), x))
      : h('p', {class: 'mute'}, t('pr.nowEmpty', '今回のプレイリストに入る曲がありません。「今回は外す」にした曲は「作り直す」で戻せます。')));
}

/** 曲の1行。x があれば今回のプレイリストの行、無ければ集めた曲の行 */
function row(s, x = null){
  const key = (x ? 'c' : 'a') + s.song;
  const r = h('div', {class: 'recRow prRow' + (x && sel === s.song ? ' sel' : '') + (s.always ? ' pinned' : ''), dataset: {id: s.song},
    onclick: e => { if(e.target.closest('button')) return; if(x) sel = s.song; toggle(key, s); draw(); if(x) H.focusList(); }},
    h('span', {class: 'song'}, songCover(s.hash), h('span', {class: 'songText'},
      tagLine(s, x),
      h('span', {class: 'line1'}, h('span', {class: 'songName'}, s.name || s.hash), s.whole ? whole() ? null : [' ', h('span', {class: 'mute prNoDiff', title: noDiffNote()}, t('pr.noDiff', '難易度なし'))]
        : [' ', h('span', {class: 'mute'}, diffName(s.difficulty)), s.mode !== 'Standard' ? h('span', {class: 'mute'}, ' ' + s.mode) : null]),
      h('span', {class: 'line2 mute'}, featLine(s)))),
    h('span', {class: 'num two prStars', title: !s.ranked ? unrankedTip() : s.whole ? s.starList.map(x => `${diffText(x)} ★${fmt(x.stars, 2)}${x.source === 'ss' ? ' (SS)' : ''}`).join('\n') : null},
      starCell(s), s.source === 'ss' && s.stars != null
      ? h('span', {class: 'srcMark ss', title: t('pr.ssStars', 'ScoreSaber の★（BeatLeader ではランクの曲ではありません）')}, 'SS') : null),
    h('span', {class: 'num two', title: s.bestAt ? tf('rec.bestAtTip', '自己ベストは {d}', {d: dateDays(s.bestAt)}) : null},
      h('span', {}, pct(s.best)), ofDiff(s.bestDiff), s.bestAt ? h('span', {class: 'mute small when'}, daysAgo(s.bestAt)) : null),
    s.last ? h('span', {class: 'num', title: dateDays(s.last)}, h('span', {class: 'when'}, daysAgo(s.last)))
      : s.unasked ? h('span', {class: 'num mute', title: unaskedNote()}, '—')
        : h('span', {class: 'num mute', title: t('pr.neverTip', '遊んだ記録がありません')}, t('pr.never', 'まだ')),
    h('span', {class: 'num two strong'}, h('span', {}, pct(s.est)), ofDiff(s.estDiff)),
    h('span', {class: 'num two'}, h('span', {}, s.gain == null ? '—' : '+' + fmt(s.gain, 2)), ofDiff(s.estDiff)),
    h('span', {class: 'acts'},
      h('button', {class: 'icon' + (s.always ? ' on' : ''), title: s.always ? t('pr.unalways', '「毎回必ず入れる」をやめる') : t('pr.always', '毎回必ず入れる'),
        'aria-pressed': s.always ? 'true' : 'false', onclick: () => always(s)}, '📌'),
      x ? h('button', {class: 'icon', title: t('rec.remove', '今回は外す'), onclick: () => skip(s.song)}, '✕') : [
        h('button', {class: 'icon prSend', title: t('pr.sendTip', 'ほかの課題曲リストへ移す・写す'), onclick: () => sendDialog(D.list.id, s.song, put)}, '⇄'),
        h('button', {class: 'icon prDrop', title: t('pr.drop', '集めた曲から外す'), onclick: () => drop(s)}, '🗑')]));
  const body = open.has(key) ? [r, detail(s)] : [r];
  return x ? h('div', {class: 'recItem' + (body.length > 1 ? ' recGroup' : ''), dataset: {item: s.song}}, DRAG.grip(String(s.song)), ...body)
    : h('div', {class: body.length > 1 ? 'recGroup' : ''}, ...body);
}

// ★（難易度を決めない曲は幅。欄が狭いので2段にする）と、その値がどの難易度の物か
function starCell(s){
  const xs = starRange(s).split(t('ui.range', '〜'));
  return xs.map((x, i) => h('span', {}, x, i < xs.length - 1 ? t('ui.range', '〜') : ''));
}
const ofDiff = d => d ? h('span', {class: 'prDiff'}, diffText(d)) : null;
const noDiffNote = () => t('pr.noDiffNote', '「難易度なし」は、難易度を決めずに集めた曲です。プレイリストには曲だけが入り、難易度はゲームの中で選びます。難易度を決めるには、もう一度集めてください');

const unrankedTip = () => t('pr.unrankedTip', 'BeatLeader でも ScoreSaber でもランクの曲ではないので、★・推定精度・総PP は出ません');
const unaskedNote = () => t('pr.unaskedNote', '自己ベストと遊んだ日は、今回のプレイリストか最後に出力した中身に入っている曲だけ、「更新」の時に BeatLeader に聞きます');

// 曲名の上の行の印。ランク外の曲か・今回のプレイリスト: 作った後に遊んだか（伸びた・初クリア・遊んだ）と、入った訳（選び方が「しばらく遊んでいない順」だけなら全部同じ
// なので出さない。「毎回必ず入れる」は曲名の頭の 📌）。集めた曲: 今回のプレイリストに入っているか
const MARKS = {improved: ['improved', '伸びた', '作った後に自己ベストが伸びました'], firstClear: ['firstClear', '初クリア', '作った後に初めてクリアしました'],
  newBest: ['improved', '自己ベスト', '作った後に自己ベストを出しました（その前の記録が分からないので、どれだけ伸びたかは出せません）'],
  played: ['played', '遊んだ', '作った後に遊びましたが、自己ベストは伸びていません']};
const WHY = {gain: ['伸びそう', '増える総PP の見込みが大きいので入った曲'], stale: ['久しぶり', 'しばらく遊んでいないので入った曲'], fresh: ['未プレイ', 'まだ遊んでいないので入った曲']};
function tagLine(s, x){
  const xs = [];
  if(!x && ids().includes(s.song)) xs.push(h('span', {class: 'prevTag'}, t('pr.inNow', '今回')));
  if(x && x.mark) xs.push(h('span', {class: 'revTag ' + MARKS[x.mark][0], title: t('pr.markTip.' + x.mark, MARKS[x.mark][2])},
    t('pr.mark.' + x.mark, MARKS[x.mark][1]), x.diff != null ? ` +${fmt(100 * x.diff, 2)}%` : '', x.markDiff ? ' ' + diffText(x.markDiff) : ''));
  const why = x && x.why === 'stale' && !s.last ? (s.unasked ? null : 'fresh') : x && x.why;   // 遊んだ事があるか分からない曲は、未プレイと言わない
  if(WHY[why] && D.list.pick !== 'stale') xs.push(h('span', {class: 'prevTag', title: t('pr.whyTip.' + why, WHY[why][1])}, t('pr.why.' + why, WHY[why][0])));
  if(!s.ranked) xs.push(h('span', {class: 'prevTag unranked', title: unrankedTip()}, t('pr.unranked', 'ランク外')));
  return xs.length ? h('span', {class: 'tagLine'}, xs) : null;
}

function toggle(key, s){
  if(open.delete(key)) return;
  replays.again({list: D.list.id, song: s.song});   // 自分のリプレイを前に確かめられなかった時は、もう一度確かめる
  open.add(key);
}

// 開いた欄: 自己ベストの詳しい情報と「自分のリプレイ」の行
function detail(s){
  return h('div', {class: 'reasons'},
    s.best != null ? h('div', {}, h('span', {class: 'mute'}, t('rec.best', '自己ベスト') + ': '), sep([
      s.bestDiff ? diffText(s.bestDiff) : null, h('b', {}, pct(s.best)), s.bestAt ? h('span', {class: 'when'}, dateDays(s.bestAt)) : null,
      s.fc ? 'FC' : s.miss != null ? tf('rec.miss', 'ミス {n}', {n: s.miss}) : null,
      s.mods ? tf('rec.mods', 'モディファイア {m}', {m: s.mods}) : null,
      showMarks() ? ({bl: 'BeatLeader', ss: 'ScoreSaber'})[s.bestSource] : null])) : null,
    s.last ? h('div', {class: 'when'}, tf('pr.lastAt', '最後に遊んだのは {d}', {d: dateDays(s.last)})) : null,
    s.ranked ? null : h('div', {class: 'mute'}, unrankedTip()), s.unasked ? h('div', {class: 'mute'}, unaskedNote()) : null,
    replays.replayLine({list: D.list.id, song: s.song, ss: !!P.ss}));
}

// 並びを保存する（作り直さない）。next＝曲の番号の並び。null なら基本の並びに戻す。動かした時は先に画面を変えてから送る
async function setOrder(next){
  const id = D.list.id, seq = ++orderSeq;
  if(next){
    const by = new Map(D.items.map(x => [x.song, x]));
    D = {...D, items: next.map(i => by.get(i)), list: {...D.list, manualOrder: true}};
    draw(); H.focusList();
  }
  const r = await (orderQ = orderQ.then(() => api('practice/order', next ? {id, ids: next} : {id, default: true})));
  if(seq !== orderSeq || P.openPractice !== id || !H.shown()) return;   // 後から動かした・画面を変えた
  if(!r.ok){ toast(t('rec.orderFail', '並べ替えられませんでした'), 'err'); await reload(); return; }
  D = r;
  draw(); H.focusList();
}

async function always(s){
  if(await act('practice/songs/action', {song: s.song, action: s.always ? 'unalways' : 'always'})) H.focusList();
}
async function skip(song){
  const at = ids().indexOf(song);
  if(!await act('practice/songs/action', {song, action: 'skip'})) return;
  sel = ids()[Math.min(at, D.items.length - 1)] ?? null;   // 抜けた所の曲を選ぶ（続けて外せるように）
  draw(); H.focusList();
}
async function drop(s){
  const id = D.list.id;
  if(await act('practice/songs/action', {song: s.song, action: 'remove'}))
    toast(tf('pr.dropped', '「{song}」を集めた曲から外しました。', {song: s.name || ''}), 'ok', {label: t('pr.undo', '元に戻す'), run: () => undoDrop(id, s)});
}
// 外した曲を元に戻す（印・入れた順の場所・今回のプレイリストの場所もそのまま。core/practice.py の undo）
async function undoDrop(id, s){
  const r = await api('practice/songs/action', {id, song: s.song, action: 'undo'});
  if(!r.ok){ toast(errText(r.error), 'err'); return; }
  put(r);
  toast(tf('pr.undone', '「{song}」を元に戻しました。', {song: s.name || ''}), 'ok');
}

function onKey(e){
  listKeys(e, {ids: ids(), sel, order: setOrder,
    select: i => { sel = i; draw(); H.focusList(); },
    space: i => always(byId().get(i)),
    remove: skip,
    open: i => { toggle('c' + i, byId().get(i)); draw(); H.focusList(); }});
}

// ---- 集めた曲 ----
// 曲が多いと作るのに時間がかかる（500曲で約0.3秒）ので、中身が変わらない描き直し（今回のプレイリストの曲を選んだ・開いた・動かした時）では前の物を使い回す
let last = {el: null, songs: null, key: ''};
function collection(){
  const key = [allKey, allDir, ...ids().sort(), ...[...open].filter(k => k[0] === 'a')].join(' ');
  if(last.songs !== D.songs || last.key !== key) last = {el: allSongs(), songs: D.songs, key};
  return last.el;
}
function allSongs(){
  const order = {added: s => s.song, stars: s => s.stars, last: s => s.last || 0};   // 遊んだ記録の無い曲は、一番前（古い）に並べる
  const chip = (key, label, first) => h('button', {class: 'small prSort' + (allKey === key ? ' on' : ''), dataset: {sort: key}, 'aria-pressed': allKey === key ? 'true' : 'false',
    onclick: () => { allDir = allKey === key ? -allDir : first; allKey = key; draw(); }}, label, allKey === key ? (allDir > 0 ? ' ▲' : ' ▼') : '');
  const nSongs = new Set(D.songs.map(s => s.hash)).size;   // 同じ曲の違う難易度は1曲に数える
  return h('section', {class: 'card prAll'},
    h('div', {class: 'cardHead listHead'},
      h('div', {class: 'listTitle'}, h('h2', {}, t('pr.all', '集めた曲')), h('span', {class: 'mute small'}, nSongs < D.songs.length
        ? tf('pr.songsMaps', '{n}曲（{m}譜面）', {n: nSongs, m: D.songs.length}) : tf('pr.songs', '{n}曲', {n: nSongs}))),
      collectButtons('small')),
    h('div', {class: 'orderBar'}, h('span', {class: 'mute small'}, t('pr.sort', '並べ替え')),
      chip('added', t('pr.sortAdded', '入れた順'), 1), chip('stars', '★', -1), chip('last', t('pr.th.last', '最後に遊んだ'), 1)),
    headRow(cols(), {cls: 'prRow'}), sortBy(D.songs, order[allKey], allDir).map(s => row(s)));
}

// 曲をまとめて集めるボタン（practicecollect.js の小さな画面と、下の setsDialog）
function collectButtons(cls = ''){
  const id = D.list.id, opt = {id, whole: whole(), pickDir: H.pickDir, done: async r => { apply(r); if(P.openPractice === id && H.shown()) await reload(); }};
  const btn = (c, label, onclick) => h('button', {class: (cls + ' ' + c).trim(), onclick}, label);
  return h('div', {class: 'btnRow prCollect'},
    btn('prFromFile', t('pr.fromFile', 'ゲームのプレイリストから…'), () => importDialog(opt)),
    btn('prFromSets', t('pr.fromSets', 'ほかのセットから入れる…'), setsDialog),
    btn('prFind', t('pr.findBtn', 'マッパー・曲名で探す…'), () => findDialog(opt)));
}

// 曲が1つも無い時の案内
function guide(){
  return h('section', {class: 'card prGuide'}, h('h2', {}, t('pr.guideTitle', '曲を集めましょう')),
    h('p', {}, t('pr.guideWhat', 'ここに集めた曲の中から、毎回プレイリストを作ります。遊んだ曲は後ろへ回り、遊ばなかった曲は次にも残ります。集め方は4つあります。')),
    whole() ? h('p', {}, t('pr.guideDiffs', '集めるのは曲だけで、難易度はゲームの中で選びます。難易度まで決めたい時は、「条件」の「難易度」で変えられます。')) : null,
    h('ul', {},
      h('li', {}, t('pr.guideFile', 'ゲームに入っているプレイリストから、★の範囲などで絞ってまとめて入れる（ランク外の曲も入れられます）')),
      h('li', {}, t('pr.guideSets', '点を取るためのセットのリストから、曲を選んでまとめて入れる')),
      h('li', {}, t('pr.guideFind', '手元のランク譜面から、マッパー・曲名・アーティスト名で探して入れる')),
      h('li', {}, t('pr.guideSong', 'プレイリスト・ホーム・似ている人の画面で曲を押すと出る「課題曲に入れる」で、1曲ずつ入れる'))),
    collectButtons());
}

// ほかのセット（点を取るためのセット）の保存したリストから、曲に印を付けて入れる小さな画面
function setsDialog(){
  const id = D.list.id, msg = h('p', {class: 'err small', role: 'status'}), box = h('div', {class: 'prPickList'});
  const marks = showMarks();
  const pick = h('select', {id: 'prSet', onchange: () => fill()}, P.list.map(p => h('option', {value: p.id, selected: p.id === P.active},
    (marks ? `[${srcText(p.source)}] ` : '') + p.name)));
  let songs = [], on = new Set();
  const all = h('button', {class: 'small', onclick: () => {
    const free = songs.filter(s => !s.has);
    on = new Set(on.size < free.length ? free.map(s => s.id) : []);
    paint();
  }});
  const ok = h('button', {class: 'primary', onclick: put_});
  dialog('prSetsDlg', close => {
    ok._close = close;
    return [h('h2', {}, t('pr.setsTitle', 'ほかのセットから入れる')),
      h('p', {class: 'small'}, t('pr.setsWhat', '点を取るためのセットの今のリストから、課題曲リストに入れる曲に印を付けてください。元のセットのリストは変わりません。')),
      h('div', {class: 'prSetRow'}, h('label', {for: 'prSet'}, t('ps.label', 'セット')), pick, all), box, msg,
      h('div', {class: 'modalFoot'}, h('button', {onclick: close}, t('ps.cancel', 'やめる')), ok)];
  });
  fill();

  async function fill(){
    const preset = pick.value;
    const r = await api('practice/set-songs', {id, preset});
    if(preset !== pick.value) return;   // 待つ間に別のセットを選んだ
    songs = r.ok && r.songs ? r.songs : [];
    on = new Set();
    msg.textContent = r.ok ? '' : errText(r.error);
    paint(r.ok && !songs.length ? t('pr.setsNone', 'このセットにはまだリストがありません。先にそのセットのタブを開いてください。') : '');
  }
  function foot(){   // 印の数で変わるボタン
    const free = songs.filter(s => !s.has).length;
    all.textContent = free && on.size === free ? t('pr.noneOn', '全部の印を外す') : t('pr.allOn', '全部に印を付ける');
    all.disabled = !free;
    ok.textContent = tf('pr.putN', '{n}曲を入れる', {n: on.size});
    ok.disabled = !on.size;
  }
  function paint(note = ''){
    foot();
    box.replaceChildren(...(note ? [h('p', {class: 'mute small'}, note)] : songs.map(s => h('label', {class: 'prPickSong' + (s.has ? ' has' : ''), dataset: {id: s.id}},
      h('input', {type: 'checkbox', checked: on.has(s.id), disabled: s.has, onchange: e => { if(e.target.checked) on.add(s.id); else on.delete(s.id); foot(); }}),
      songCover(s.hash),
      h('span', {class: 'prPickName'}, h('span', {class: 'line1'}, s.song || s.id, s.difficulty ? [' ', h('span', {class: 'mute'}, diffName(s.difficulty)),
        s.mode !== 'Standard' ? h('span', {class: 'mute'}, ' ' + s.mode) : null] : null), h('span', {class: 'mute small line1'}, s.mapper || '')),
      h('span', {class: 'num'}, '★' + starRange(s)),
      s.has ? h('span', {class: 'okText small'}, '✓ ', t('pr.has', 'もう入っています')) : null))));
  }
  async function put_(){
    const source = mapSource((P.list.find(p => p.id === pick.value) || {}).source);   // 曲の譜面の ID の取り先（BL＋SS のセットは BeatLeader）
    ok.disabled = true;
    const r = await api('practice/songs/add', {to: id, preset: pick.value, songs: songs.filter(s => on.has(s.id)).map(s => ({source, id: s.id}))});
    if(!r.ok){ ok.disabled = false; msg.textContent = errText(r.error); return; }
    ok._close();
    toast(tf('pr.addedN', '{n}曲を集めた曲に入れました。', {n: r.added}), 'ok');
    apply(r);
    if(P.openPractice === id) await reload();
  }
}

// ---- 選び方・曲数（変えたら今回のプレイリストを作り直す）と、リストのアーカイブ・削除 ----
const PICK_DESC = {
  stale: '一度も遊んでいない曲、最後に遊んだ日が古い曲の順に入れます。遊んだ曲だけが入れ替わり、遊ばなかった曲は次にも残ります',
  gain: '増える総PP の見込みが大きい曲から入れます。見込みの無い曲は、足りない時に「しばらく遊んでいない順」で入れます',
  mix: '半分は伸びそうな曲、残りはしばらく遊んでいない曲にします',
};
const DIFFS = {
  song: ['決めない（曲だけ）', '難易度はゲームの中で選びます。1曲を1つに数え、どの難易度で遊んでも、その曲を遊んだことになります'],
  one: ['1曲に1つ', '難易度ごとに集めて、1曲から1つだけ入れます。どの難易度かは、選び方の順で先に来た物です。📌（毎回必ず入れる）を付けた難易度は、同じ曲で2つ以上あっても全部入ります'],
  all: ['同じ曲の違う難易度も', '難易度ごとに集めて、別の曲として数えます。同じ曲の違う難易度が一緒に入ることがあります'],
};
function conditions(){
  const L = D.list;
  const item = (key, label, ...body) => h('div', {class: 'condItem', dataset: {key}}, h('div', {class: 'condLbl'}, label), h('div', {class: 'condBody'}, ...body));
  const save = async changes => { if(await act('practice/save', {changes})) sel = null; };
  return h('aside', {class: 'card recCond prCond'}, h('h2', {}, t('rec.cond', '条件')),
    item('pick', t('pr.pickBy', '選び方'), h('div', {class: 'prPicks', role: 'radiogroup', 'aria-label': t('pr.pickBy', '選び方')}, Object.keys(PICK_DESC).map(k =>
      h('label', {class: 'chk prPick'}, h('input', {type: 'radio', name: 'prPick', value: k, checked: L.pick === k, onchange: () => save({pick: k})}),
        h('span', {}, pickName(k), h('span', {class: 'condHint'}, t('pr.pickDesc.' + k, PICK_DESC[k]))))))),
    item('size', t('set.k.playlist_size', '曲数'), h('span', {class: 'condCtl'},
      h('input', {type: 'number', id: 'prSize', class: 'num', min: 1, max: 50, step: 1, value: String(L.size), 'aria-label': t('set.k.playlist_size', '曲数'),
        onchange: e => save({size: Number(e.target.value)})}), h('span', {class: 'mute small'}, t('set.u.playlist_size', '曲'))),
      h('div', {class: 'condHint'}, t('pr.sizeHint', '📌（毎回必ず入れる）の曲が曲数より多い時は、その曲を全部入れます'))),
    item('diffs', t('pr.diffs', '難易度'), h('div', {class: 'prPicks', role: 'radiogroup', 'aria-label': t('pr.diffs', '難易度')}, Object.keys(DIFFS).map(k =>
      h('label', {class: 'chk prPick'}, h('input', {type: 'radio', name: 'prDiffs', value: k, checked: L.diffs === k, onchange: () => save({diffs: k})}),
        h('span', {}, t('pr.diffs.' + k, DIFFS[k][0]), h('span', {class: 'condHint'}, t('pr.diffsDesc.' + k, DIFFS[k][1])))))),
      !whole() && D.songs.some(s => s.whole) ? h('div', {class: 'condHint prNoDiffNote'}, noDiffNote()) : null),
    h('div', {class: 'condFoot'},
      L.skipped ? h('button', {class: 'small prUnskip', onclick: () => act('practice/songs/action', {action: 'unskip'})}, tf('rec.c.restore', '外した {n} 曲を戻す', {n: L.skipped})) : null,
      h('div', {}, t('pr.condNote', 'クールダウン・「今後出さない」・「ほかのセットと同じ曲」は、課題曲リストには効きません。課題曲リストも、点を取るためのセットのリストを変えません。')),
      h('div', {class: 'btnRow prActs'},
        h('button', {class: 'small prArchive', title: t('pr.archiveTip', '使わない間しまっておきます（集めた曲も残ります。タブの並びの「アーカイブ」から戻せます）'), onclick: putAway}, t('pr.archive', 'アーカイブする')),
        deleteButton('small danger prDelete', t('pr.delete', 'このリストを消す'), remove))));
}

async function putAway(){
  const {id, name} = D.list, r = await archive(id);
  if(!r.ok){ toast(errText(r.error), 'err'); return; }
  H.repick();
  toast(tf('ps.arPutDone', '「{name}」をアーカイブしました。タブの「アーカイブ」から戻せます', {name}), 'ok');
}
async function remove(){
  const {id, name} = D.list, r = await api('practice/delete', {id});
  if(!r.ok){ toast(errText(r.error), 'err'); return; }
  D = null;
  P.openPractice = null;
  apply(r);
  H.repick();
  toast(tf('pr.deleted', '課題曲リスト「{name}」を消しました。ゲームに書き込んだプレイリストは残っています。', {name}), 'ok');
}
