// 課題曲リストの曲をまとめて集める小さな画面（v2.1.0 の第2段階。docs/開発メモ/課題曲リスト.md）:
//  - importDialog: ゲームのプレイリストから取り込む。一覧 → 1つ選ぶ → 手元に無い曲を BeatSaver で調べる（進み具合・やめる）→ ★の範囲などの条件で絞った
//    結果を見て、曲ごとに印を外して入れる。絞るのも入れるのもサーバー（core/practice_collect.py）で、送るのは一覧と取り込みの番号・条件・外した曲の
//    番号だけ（場所・ファイル名・hash は送らない）。ゲームの中でお気に入りにした曲も、一覧の一番上の1つとして選べる（中から入れたい曲を選ぶ候補なので、
//    これだけは印が付いていない状態から始める）
//  - 難易度を決めないリスト（opt.whole）では、どちらも曲だけを入れる: 条件は★の範囲だけ（いつも空から始める）で、1曲に印1つ
//  - findDialog: 手元のランク譜面から、マッパー・曲名・アーティスト名で探す（通信しない）。入れる時に送るのは取り先と譜面の ID
// プレイリストのファイルの中の文字はほかの人が作った物なので、いつも文字として出す（h() の子の文字列）
import { api } from './api.js';
import { t, tf } from './i18n.js';
import { h, fmt, songCover } from './util.js';
import { diffName, starRange } from './listparts.js';
import { toast } from './main.js';
import { modeName } from './presets.js';
import { dialog, errText } from './practicelists.js';

const WHY = {stars: '★の範囲の外', mode: 'モードが違う', unranked: 'ランク外', nodiff: 'その難易度が無い', missing: 'BeatSaver に無い', unasked: '調べられなかった'};
const whyText = k => t('pi.why.' + k, WHY[k] || k);
const UNRANKED = {top: '一番上の難易度', spec: '指定された難易度を全部（無ければ一番上）', none: '入れない'};
const unrankedText = k => k in UNRANKED ? t('pi.un.' + k, UNRANKED[k]) : diffName(k);
const UNRANKED_ORDER = ['top', 'spec', 'ExpertPlus', 'Expert', 'Hard', 'Normal', 'Easy', 'none'];
const POLL = 400;   // ミリ秒。調べている間に進み具合を聞く間

// 前に入れた★の範囲とランク外の決め方（アプリを閉じるまで。次に開いた時の初めの値にする。「入れない」は覚えない）。難易度を決めるリストだけ
// （難易度を決めないリストは、いつも★の範囲なし＝全部の曲から始める。前の★の範囲が残っていて曲が入らない、ということが無いように）
const kept = {};

/** ★の範囲・モードの欄。get() は今の条件（サーバーが返した物）、modes は中にあるモード、change(変える項目) は変えた時。more は後ろに足す欄。
 *  whole は難易度を決めないリストか。条件を変えて結果を描き直す間も、この欄は作り直さない（続けて次の欄に入れられるように） */
function conditions(whole, get, modes, change, more = []){
  const text = key => get()[key] == null ? '' : String(get()[key]);
  const star = (key, label) => h('input', {type: 'number', class: 'num prStar', min: 0, max: 100, step: 0.1, value: text(key),
    'aria-label': label, dataset: {key}, onchange: e => {
      const v = e.target.value.trim() === '' ? null : Number(e.target.value);
      if(v !== null && !(v >= 0 && v <= 100)){ e.target.value = text(key); toast(errText('bad-value'), 'err'); return; }
      if(!whole) kept[key] = v;
      change({[key]: v});
    }});
  return h('div', {class: 'prConds'},
    // ★の範囲だけ枠で囲う（ほかの条件と同じ見た目だと、どこで★を指定するのか見つけにくかった）
    h('div', {class: 'prCond1 prStarCond'}, h('span', {class: 'prStarHead'}, t('pi.stars', '★の範囲')), star('starMin', t('pi.starMin', '★の下限')), h('span', {}, t('ui.range', '〜')),
      star('starMax', t('pi.starMax', '★の上限')), h('span', {class: 'mute'}, whole
        ? t('pi.starsHintSong', 'この範囲の難易度がある曲だけにします（空なら全部の曲）') : t('pi.starsHint', '範囲に入る難易度は全部入ります（空なら無し）'))),
    modes.length > 1 ? h('div', {class: 'prCond1', role: 'group', 'aria-label': t('pi.modes', 'モード')}, h('span', {}, t('pi.modes', 'モード')), modes.map(m => h('label', {class: 'chk'},
      h('input', {type: 'checkbox', checked: get().modes.includes(m), dataset: {mode: m},
        onchange: e => change({modes: modes.filter(x => x === m ? e.target.checked : get().modes.includes(x))})}), modeName(m)))) : null,
    ...more);
}

/** 難易度1つの印（モード・難易度・★。ScoreSaber の★・もう入っている物には印）。難易度を決めない曲（difficulty が空）は★の幅だけ */
function chip(p){
  return h('span', {class: 'prChip' + (p.has ? ' has' : ''), title: p.has ? t('pr.has', 'もう入っています') : null},
    p.has ? '✓ ' : '', p.difficulty ? [p.mode !== 'Standard' ? modeName(p.mode) + ' ' : '', diffName(p.difficulty), ' '] : '',
    p.stars == null ? h('span', {class: 'mute'}, t('pr.unranked', 'ランク外')) : h('span', {class: 'star'}, '★' + starRange(p)),
    p.source === 'ss' ? h('span', {class: 'srcMark ss'}, 'SS') : null);
}

const fresh = s => s.picks.filter(p => !p.has);   // 新しく入る難易度

/** 曲の一覧と印・入る数・入れるボタン。songs は [{hash, name, mapper, picks, why}]、on(i)・set(i, 印) は印、room はあと何譜面入るか、whole は難易度を
 *  決めないリストか（数は曲だけで出す）、put() は入れるボタン。返り値 {el: 一覧, bar: 印をまとめて付け外しするボタン, ok: 入れるボタン, note: 入る数の文} */
function chooser(songs, {on, set, room, whole, put}){
  const free = songs.map((s, i) => i).filter(i => fresh(songs[i]).length);
  const ok = h('button', {class: 'primary prPut', onclick: put}), note = h('div', {class: 'small prCount', role: 'status'});
  const all = h('button', {class: 'small prAllOn', onclick: () => {
    const v = !free.every(on);
    free.forEach(i => set(i, v));
    el.querySelectorAll('input:not(:disabled)').forEach(x => { x.checked = v; });
    count();
  }});
  function count(){
    const xs = free.filter(on), n = xs.reduce((a, i) => a + fresh(songs[i]).length, 0);
    const had = songs.reduce((a, s) => a + s.picks.filter(p => p.has).length, 0);
    const out = Object.keys(WHY).map(k => [k, songs.filter(s => s.why === k).length]).filter(x => x[1]);
    note.replaceChildren(h('b', {}, whole ? tf('pi.countSong', '{n}曲が入ります', {n}) : tf('pi.count', '{n}曲（{m}譜面）が入ります', {n: xs.length, m: n})),
      had ? ' · ' + (whole ? tf('pi.hadSong', 'もう入っている {n}曲', {n: had}) : tf('pi.had', 'もう入っている {n}譜面', {n: had})) : '',
      out.length ? ' · ' + tf('pi.out', '入らない {n}曲（{why}）', {n: out.reduce((a, x) => a + x[1], 0),
        why: out.map(([k, v]) => whyText(k) + ' ' + v).join(t('ui.sep', '・'))}) : '',
      n > room ? h('div', {class: 'err'}, errText('too-many-songs')) : '');
    ok.textContent = tf('pr.putN', '{n}曲を入れる', {n: xs.length});
    ok.disabled = !n || n > room;
    all.textContent = free.length && free.every(on) ? t('pr.noneOn', '全部の印を外す') : t('pr.allOn', '全部に印を付ける');
    all.disabled = !free.length;
  }
  const row = (s, i) => {
    const can = fresh(s).length > 0;
    return h('label', {class: 'prPickSong' + (can ? '' : ' has'), dataset: {i}},
      h('input', {type: 'checkbox', checked: can && on(i), disabled: !can, onchange: e => { set(i, e.target.checked); count(); }}), songCover(s.hash),
      h('span', {class: 'prPickName'}, h('span', {class: 'line1'}, s.name || s.hash), h('span', {class: 'mute small line1'}, s.mapper || '')),
      h('span', {class: 'prChips'}, s.why ? h('span', {class: 'mute small'}, whyText(s.why)) : s.picks.map(chip)));
  };
  const outs = songs.map((s, i) => i).filter(i => songs[i].why);   // 入らない曲は、入る曲の後ろにまとめる
  const el = h('div', {class: 'prPickList'}, songs.map((s, i) => s.why ? null : row(s, i)),
    outs.length ? h('div', {class: 'prOutHead'}, tf('pi.outHead', '入らない曲（{n}）', {n: outs.length})) : null, outs.map(i => row(songs[i], i)));
  count();
  return {el, bar: all, ok, note};
}

// ---- ゲームのプレイリストから取り込む ----
/** opt: id（入れる課題曲リスト）・whole（そのリストが難易度を決めないか）・pickDir(then)（Beat Saber のフォルダを選ぶ小さな画面）・done(応答)（入れた後） */
export async function importDialog(opt){
  const r = await api('practice/import/list');
  if(!r.ok){
    if(r.error === 'no-beat-saber-dir' || r.error === 'beat-saber-dir-missing') opt.pickDir(() => importDialog(opt));   // 選んだら続ける
    else toast(errText(r.error), 'err');
    return;
  }
  let job = null, timer = null, cond = null, seq = 0, close = null, open = true, shape = null;
  // 初めの印（お気に入りは全部なし・ほかは全部あり）から変えた曲の番号。条件を変えて範囲の外へ出た曲の分も覚えておく
  let flipped = new Set();
  const on = i => flipped.has(i) === !!job.fav;
  const titleOf = x => x.fav ? t('pi.fav', 'お気に入り') : x.title;
  const box = h('div', {class: 'prImpBox'});
  dialog('prImpDlg', c => { close = c; return [box]; }, () => {
    open = false;
    clearTimeout(timer);
    if(job && job.running) api('practice/import/cancel', {import: job.import});   // 閉じたら、調べるのもやめる
  });
  files(r);

  function files(r, msg = ''){
    job = null;
    const row = x => h('button', {class: 'prFile' + (x.own ? ' own' : '') + (x.fav ? ' fav' : ''), dataset: {no: x.no}, disabled: !x.songs, onclick: () => choose(x.no)},
      h('span', {class: 'prFileName'}, titleOf(x), x.fav ? h('span', {class: 'mute small'}, t('pi.favWhat', 'ゲームの中でお気に入りにした曲')) : null), x.folder ? h('span', {class: 'mute small prFileDir', title: t('pi.folder', 'Playlists の中のフォルダ')}, x.folder) : null,
      x.own ? h('span', {class: 'prevTag'}, t('pi.own', 'blnext が書いた物')) : null, h('span', {class: 'mute small'}, tf('pr.songs', '{n}曲', {n: x.songs})));
    box.replaceChildren(h('h2', {}, t('pi.title', 'ゲームのプレイリストから取り込む')),
      h('p', {class: 'small'}, t('pi.what', 'Beat Saber のフォルダの Playlists にあるプレイリストと、ゲームの中でお気に入りにした曲（ある時）です。取り込む物を選んでください（読むだけで、ゲームのプレイリストもお気に入りも変わりません）。')),
      h('div', {class: 'prFiles'}, r.playlists.length ? r.playlists.map(row) : h('p', {class: 'mute small'}, t('pi.none', 'Playlists にプレイリストがありません。'))),
      r.unread ? h('p', {class: 'mute small'}, tf('pi.unread', '読めなかったファイルが {n}個あります（壊れている・大きすぎる・プレイリストでない物）。', {n: r.unread})) : '',
      r.more ? h('p', {class: 'mute small'}, t('pi.more', '数が多すぎるので、全部は出していません。')) : '',
      h('p', {class: 'err small', role: 'status'}, msg),
      h('div', {class: 'modalFoot'}, h('button', {onclick: () => close()}, t('ps.cancel', 'やめる'))));
  }
  async function back(msg = ''){
    if(job && job.running) api('practice/import/cancel', {import: job.import});
    clearTimeout(timer);
    seq++;
    const r = await api('practice/import/list');
    if(!open) return;
    if(r.ok) files(r, msg);
    else { close(); toast(msg || errText(r.error), 'err'); }
  }

  async function choose(no){
    const r = await api('practice/import/open', {id: opt.id, playlist: no});
    if(!open){ if(r.ok && r.running) api('practice/import/cancel', {import: r.import}); return; }
    if(!r.ok){ back(errText(r.error)); return; }
    cond = opt.whole ? {} : {...kept};
    flipped = new Set();
    show(r);
  }
  // 調べている間は進み具合だけ、終わったら結果。進み具合は要素を作り直さない（押している途中の「やめる」が消えないように）
  function show(p){
    job = p;
    shape = null;
    if(!p.running){ preview(); return; }
    if(!box.querySelector('.prLook')) box.replaceChildren(head(), h('div', {class: 'prLook'}, h('span', {}), h('div', {class: 'stripBar'}, h('div', {class: 'stripFill'})),
      h('button', {class: 'small prStop', onclick: () => api('practice/import/cancel', {import: job.import})}, t('pi.stop', '調べるのをやめる'))), foot(null));
    box.querySelector('.prLook span').textContent = tf('pi.looking', '手元に無い曲を BeatSaver で調べています… {done} / {total}曲', {done: p.done, total: p.total});
    box.querySelector('.prLook .stripFill').style.width = (p.total ? Math.round(100 * p.done / p.total) : 0) + '%';
    timer = setTimeout(async () => {
      const r = await api('practice/import/progress', {import: p.import});
      if(!open || job !== p) return;
      if(r.ok) show(r);
      else back(errText(r.error));
    }, POLL);
  }
  const head = () => h('div', {class: 'prImpHead'}, h('h2', {}, tf('pi.from', '「{title}」から取り込む', {title: titleOf(job)})), h('span', {class: 'mute small'}, tf('pr.songs', '{n}曲', {n: job.songs})));
  const foot = ok => h('div', {class: 'modalFoot'}, h('button', {class: 'prBack', onclick: () => back()}, t('pi.back', '← ほかのプレイリスト')), h('span', {class: 'grow'}),
    h('button', {onclick: () => close()}, t('ps.cancel', 'やめる')), ok);

  async function preview(){
    const mine = ++seq, p = job;
    const r = await api('practice/import/preview', {import: p.import, cond});
    if(!open || mine !== seq) return;
    if(!r.ok){ back(errText(r.error)); return; }
    cond = r.cond;
    const c = chooser(r.songs, {on, set: (i, v) => { if(v === !p.fav) flipped.delete(i); else flipped.add(i); }, room: r.room, whole: opt.whole, put});
    const now = JSON.stringify([p.import, r.modes, r.spec, r.unranked]);
    if(shape !== now){   // 初めて・調べ直した後（条件の欄に出す物が変わった）
      shape = now;
      box.replaceChildren(head(),
        p.cut ? h('p', {class: 'mute small'}, tf('pi.cut', '曲が多いので、先頭の {n}曲だけを読みました。', {n: p.songs})) : '',
        p.skipped ? h('p', {class: 'mute small prSkipped'}, tf('pi.skipped', 'ゲームに初めから入っている曲など {n}曲は入れられません。', {n: p.skipped})) : '',
        p.left ? h('div', {class: 'warnText small prLeft'}, h('span', {}, p.error === 'cancelled' ? tf('pi.leftStop', '調べるのを途中でやめたので、情報の無い曲が {n}曲あります。', {n: p.left})
          : tf('pi.leftFail', 'BeatSaver に聞けなかった曲が {n}曲あります。', {n: p.left})), h('button', {class: 'small prRetry', onclick: retry}, t('pi.retry', 'もう一度調べる'))) : '',
        conditions(opt.whole, () => cond, r.modes, change, rules(r)), h('div', {class: 'prResult'}));
    }
    const res = box.querySelector('.prResult'), list = res.querySelector('.prPickList'), keep = list ? list.scrollTop : 0;
    res.replaceChildren(h('div', {class: 'prSetRow'}, c.note, c.bar), c.el, foot(c.ok));
    c.el.scrollTop = keep;

    async function put(){
      c.ok.disabled = true;
      const off = r.songs.map((s, i) => i).filter(i => !on(i));   // 印の無い曲は、今の条件で入らない物も全部
      const res = await api('practice/import/put', {import: p.import, cond, off});
      if(!res.ok){ c.ok.disabled = false; toast(errText(res.error), 'err'); return; }
      close();
      toast(opt.whole ? tf('pi.doneSong', '「{title}」から {n}曲を集めた曲に入れました。', {title: titleOf(p), n: res.added})
        : tf('pi.done', '「{title}」から {n}譜面を集めた曲に入れました。', {title: titleOf(p), n: res.added}), 'ok');
      await opt.done(res);
    }
  }
  const change = x => { cond = {...cond, ...x}; preview(); };
  // 難易度の指定のあるプレイリスト・ランク外の曲があるプレイリストだけに出す条件
  function rules(r){
    return [
      r.spec ? h('div', {class: 'prCond1'}, h('label', {class: 'chk'}, h('input', {type: 'checkbox', class: 'prSpecOnly', checked: cond.specOnly, onchange: e => change({specOnly: e.target.checked})}),
        t('pi.specOnly', 'プレイリストで指定された難易度だけ'))) : null,
      r.unranked ? h('label', {class: 'prCond1'}, h('span', {}, tf('pi.unranked', 'ランク外の曲（{n}曲）の難易度', {n: r.unranked})),
        h('select', {class: 'prUnranked', onchange: e => { const v = e.target.value; kept.unranked = v === 'none' ? undefined : v; change({unranked: v}); }},
          UNRANKED_ORDER.map(k => h('option', {value: k, selected: k === cond.unranked}, unrankedText(k)))),
        h('span', {class: 'mute'}, t('pi.unrankedHint', '無い難易度を選ぶと、その下で一番上になります'))) : null];
  }
  async function retry(){
    seq++;
    delete cond.modes;   // 中にあるモードが変わるので、選び直した所から
    const r = await api('practice/import/retry', {import: job.import});
    if(!open) return;
    if(r.ok) show(r);
    else back(errText(r.error));
  }
}

// ---- マッパー・曲名で探す ----
/** opt は importDialog と同じ（pickDir は使わない） */
export function findDialog(opt){
  let cond = opt.whole ? {} : {...kept}, on = new Set(), seq = 0, last = '', close = null, shape = null;
  const q = h('input', {type: 'text', class: 'prQuery', maxlength: 100, 'aria-label': t('pr.findBtn', 'マッパー・曲名で探す…'),
    placeholder: t('pi.findPh', 'マッパー・曲名・アーティスト名の一部'), onkeydown: e => { if(e.key === 'Enter') search(); }});
  const box = h('div', {class: 'prImpBox'});
  const foot = ok => h('div', {class: 'modalFoot'}, h('button', {onclick: () => close()}, t('ps.cancel', 'やめる')), ok);
  dialog('prImpDlg prFindDlg', c => {
    close = c;
    setTimeout(() => q.focus());
    return [h('h2', {}, t('pi.findTitle', 'マッパー・曲名で探す')),
      h('p', {class: 'small'}, t('pi.findWhat', '手元にあるランク譜面の一覧から探します（通信はしません）。空白で区切ると、全部の言葉を含む曲だけになります。')),
      h('div', {class: 'prFindRow'}, q, h('button', {class: 'primary prGo', onclick: () => search()}, t('pi.find', '探す'))), box];
  });
  box.append(foot(null));

  async function search(){
    if(q.value.trim() !== last){ last = q.value.trim(); on = new Set(); delete cond.modes; }   // 言葉を変えた: 印とモードの選びは初めに戻す
    const mine = ++seq;
    const r = await api('practice/find', {id: opt.id, q: last, cond});
    if(mine !== seq || !box.isConnected) return;
    if(!r.ok){ toast(errText(r.error), 'err'); return; }
    if(!last){ shape = null; box.replaceChildren(foot(null)); return; }
    cond = r.cond;
    const now = JSON.stringify([last, r.modes]);
    if(shape !== now){
      shape = now;
      box.replaceChildren(conditions(opt.whole, () => cond, r.modes, x => { cond = {...cond, ...x}; search(); }), h('div', {class: 'prResult'}));
    }
    const key = s => s.hash, c = chooser(r.songs, {on: i => on.has(key(r.songs[i])), set: (i, v) => { if(v) on.add(key(r.songs[i])); else on.delete(key(r.songs[i])); }, room: r.room, whole: opt.whole, put});
    const found = r.total ? tf('pi.found', '{n}曲見つかりました。', {n: r.total}) : t('pi.notFound', '見つかりませんでした。');
    box.querySelector('.prResult').replaceChildren(
      h('p', {class: 'small prFound', role: 'status'}, found, r.hidden ? ' ' + (opt.whole ? tf('pi.hiddenSong', '★の範囲の外の曲が {n}曲あります。', {n: r.hidden})
        : tf('pi.hidden', '★の範囲・モードの外の曲が {n}曲あります。', {n: r.hidden})) : '',
        r.total > r.songs.length ? ' ' + tf('pi.foundMore', '多いので、先頭の {n}曲だけを出しています。言葉を足して絞ってください。', {n: r.songs.length}) : ''),
      ...(r.songs.length ? [h('div', {class: 'prSetRow'}, c.note, c.bar), c.el] : []), foot(r.songs.length ? c.ok : null));

    async function put(){
      const songs = r.songs.filter(s => on.has(key(s))).flatMap(fresh).map(p => ({source: p.source, id: p.id}));
      c.ok.disabled = true;
      const res = await api('practice/songs/add', {to: opt.id, songs, find: true});
      if(!res.ok){ c.ok.disabled = false; toast(errText(res.error), 'err'); return; }
      close();
      toast(opt.whole ? tf('pr.addedN', '{n}曲を集めた曲に入れました。', {n: res.added}) : tf('pi.foundDone', '{n}譜面を集めた曲に入れました。', {n: res.added}), 'ok');
      await opt.done(res);
    }
  }
}
