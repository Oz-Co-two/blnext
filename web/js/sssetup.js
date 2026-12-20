// ScoreSaber の準備の小さな画面（2026-12-13。BeatLeader を使っている人が ScoreSaber も使い始める）: ① ScoreSaber のプレイヤーを選ぶ（BeatLeader の
// 自分から探す・名前か ID で探す）→ ② データの取得（「更新」と同じ取得で、BeatLeader と並べて ScoreSaber も。初回は3〜5分ほど）→ ③ ScoreSaber の
// 難しさ違いの3つのセット（着実・標準・チャレンジング）のリストができたので、ゲームに入れる。サーバー側は serve.py の ss/setup/start・ss/setup/lists。
// 途中で閉じても、次に開いた時に続きから（status.ssSetup。取得がうまくいった時も続きを出す＝afterRefresh）。見た目と部品は初回の準備（setup.js）と同じ。
// BeatLeader のセット・設定は変えない（出すのも ScoreSaber のセットだけ）。
// 入口: 起動した時に1回だけ聞く（ask。status.ssAsk）・ホームの見出しの右のボタン・初回の準備の最後の画面・設定の「ScoreSaber のプレイヤー」
import { api } from './api.js';
import { t, tf } from './i18n.js';
import { h } from './util.js';
import * as refresh from './refresh.js';
import { choose as chooseBsDir } from './bsdir.js';
import * as stats from './stats.js';
import { oneClick, report, setRows, starText } from './setup.js';
import { reload, show, toast } from './main.js';

const ERRORS = {
  offline: 'ScoreSaber につながりません。インターネットの接続を確かめてください。',
  'http-429': 'ScoreSaber から「アクセスが多すぎる」と言われました。少し時間をおいてください。',
  'ss-player-not-found': 'ScoreSaber にそのプレイヤーが見つかりません。選び直してください。',
  'no-player': 'BeatLeader のプレイヤーを先に選んでください。',
  'no-ss-player': 'ScoreSaber のプレイヤーを選んでください。',
  'no-ss-data': 'ScoreSaber のデータを取得できませんでした。もう一度試してください。',
  'bad-request': '名前は3文字以上（ID は数字）で入れてください。',
  internal: '取得の途中でエラーが起きました（logs/ に記録があります）。',
};
const errText = code => t('ssSetup.err.' + code, ERRORS[code] || tf('ssSetup.err.other', 'うまくいきませんでした（{code}）', {code}));
/** 取得の結果の、ScoreSaber の取得が失敗した警告（BeatLeader の結果は残る。core/fetch/refresh.py の _do_ss）。無ければ undefined */
const ssFailure = p => (p.warnings || []).find(w => w.code === 'ss' || w.code === 'ss-player-not-found');

let back = null, box = null, status = null;
let waiting = false;   // 取得の終わりを待っている
let listening = false;
let fetches = 0;       // 開いてから取得を始めた回数（データが無いと言われた時に、1回だけ自分で取り直す）
let changed = false;   // ScoreSaber のプレイヤー・セットを変えた（閉じた時に今の画面を描き直す）

export const isOpen = () => !!back;

/** 開く（st は main.js の status）。resume なら続きから（取得・リストの所。データがまだ無ければ取得から）、ほかはプレイヤーを選ぶ所から */
export function open(st, resume = st.ssSetup === 'lists'){
  if(back) return;
  status = st;
  fetches = 0;
  changed = false;
  box = h('div', {class: 'modal ssDlg', role: 'dialog', 'aria-modal': 'true'});
  back = h('div', {class: 'modalBack'}, box);
  document.body.append(back);
  if(!listening){ listening = true; refresh.onDone(onFetched); }
  if(resume) listsStep();
  else playerStep();
}

function close(){
  refresh.watch(null);
  waiting = false;
  if(back) back.remove();
  back = box = null;
  if(changed){ changed = false; reload(); }   // 今の画面（ホームの切り替え・設定の欄）を描き直す
}

/** 取得が終わった時（main.js）: 準備の途中で小さな画面を閉じていて、取得がうまくいったら（ScoreSaber も）、リストを作る所から続ける */
export function afterRefresh(p, st){
  if(back || st.setup || st.ssSetup !== 'lists' || p.error || p.cancelled || ssFailure(p)) return;
  open(st, true);
}

function steps(n){
  const names = [t('setup.step1', '1 プレイヤー'), t('setup.step2', '2 データの取得'), t('setup.step3', '3 プレイリスト')];
  return h('div', {class: 'setupSteps'}, names.map((x, i) => h('span', {class: i === n ? 'on' : ''}, x)));
}

// ---- 起動した時に1回だけ聞く（新しい版にした、BeatLeader だけを使っている人。serve.py の _ss_ask）----
/** 「ScoreSaber も使いますか？」。どの答えでも、もう聞かない（ss/offer）。ほかの小さな画面が出ていれば出さない（次の起動で聞く） */
export function ask(st){
  if(back || document.querySelector('.modalBack')) return;
  const dlg = h('div', {class: 'modal narrow ssAskDlg', role: 'dialog', 'aria-modal': 'true'});
  const bk = h('div', {class: 'modalBack'}, dlg);
  async function answer(a){
    dlg.querySelectorAll('button').forEach(b => { b.disabled = true; });
    const r = await api('ss/offer', {answer: a});
    bk.remove();
    st.ssAsk = false;
    if(!r.ok){ toast(errText(r.error), 'err'); return; }
    if(a === 'yes') open(st, false);
    else if(a === 'later') toast(t('ssSetup.laterToast', 'ホームの「ScoreSaber も使う」から、いつでも始められます。'), 'info');
    else {
      const b = document.querySelector('#main .ssStart');   // ホームのボタンも出さない
      if(b) b.remove();
      toast(t('ssSetup.noToast', '使う時は、設定の「ScoreSaber のプレイヤー」の「ScoreSaber の準備を開く」から始められます。'), 'info');
    }
  }
  dlg.append(
    h('h2', {}, t('ssSetup.askTitle', 'ScoreSaber も使いますか？')),
    h('p', {}, t('ssSetup.ask', 'blnext は ScoreSaber にも対応しました。BeatLeader に加えて ScoreSaber のランキングも上げたい時は、ScoreSaber のプレイヤーを選ぶだけで、ScoreSaber のデータの難しさ違いの3つのプレイリストまで作ります（初回の取得は3〜5分ほど）。BeatLeader のプレイリストと設定はそのままです。')),
    h('p', {class: 'mute small'}, t('ssSetup.askHint', '「あとで」の時はホームの「ScoreSaber も使う」から、「使わない」の時は設定の「ScoreSaber のプレイヤー」から、いつでも始められます（「使わない」ではホームのボタンも出しません）。この質問は1回だけです。')),
    h('div', {class: 'modalFoot'},
      h('button', {class: 'ssAskNo', onclick: () => answer('no')}, t('ssSetup.askNo', '使わない')),
      h('button', {class: 'ssAskLater', onclick: () => answer('later')}, t('ssSetup.askLater', 'あとで')),
      h('button', {class: 'primary ssAskYes', onclick: () => answer('yes')}, t('ssSetup.askYes', '準備する'))));
  document.body.append(bk);
}

// ---- ① ScoreSaber のプレイヤーを選ぶ ----
// 探すのは押した時だけ（設定の欄と同じ。ss/find は、BeatLeader の自分と同じ ID の人が ScoreSaber にいない時、BeatLeader の名前を ScoreSaber の検索に送る）
function playerStep(){
  const results = h('div', {class: 'results ssResults'});
  const msg = h('p', {class: 'err small'});
  const cur = h('div', {class: 'ssCurrent', hidden: true});
  const q = h('input', {type: 'text', id: 'ssSetupQuery', 'data-i18n-ph': 'ssSetup.queryPh', placeholder: 'ScoreSaber の表示名か ID',
    onkeydown: e => { if(e.key === 'Enter') find(query()); }});
  /** 入れた文字（プロフィールの URL をそのまま貼った時は、その ID） */
  const query = () => { const v = q.value.trim(), u = /scoresaber\.[a-z]+\/u\/(\d+)/i.exec(v); return u ? u[1] : v; };
  async function find(name){
    msg.textContent = '';
    if(name !== undefined && name.length < 2){ results.replaceChildren(h('p', {class: 'mute small'}, t('set.searchShort', '2文字以上入れてください'))); return; }
    if(name !== undefined && name.length > 40){ results.replaceChildren(h('p', {class: 'mute small'}, t('setup.tooLong', '長すぎます。表示名か ID を入れてください'))); return; }
    results.replaceChildren(h('p', {class: 'mute small'}, t('set.searching', '探しています…')));
    const r = await api('ss/find', name === undefined ? {} : {name});
    if(!back) return;
    if(!r.ok){ results.replaceChildren(); msg.textContent = errText(r.error); return; }
    if(!r.players.length){
      results.replaceChildren(h('p', {class: 'mute small'}, t('set.ssNone', '見つかりませんでした。ScoreSaber の表示名か ID で探してください')));
      return;
    }
    const lead = r.match === 'id' ? t('set.ssById', 'BeatLeader と同じ ID の人が ScoreSaber にいました')
      : r.match === 'name' ? t('set.ssByName', 'BeatLeader の名前で ScoreSaber を探しました。自分を選んでください') : null;
    results.replaceChildren(lead ? h('p', {class: 'mute small'}, lead) : '', ...r.players.map(p => h('div', {class: 'result'},
      h('span', {class: 'name'}, p.name),
      h('span', {class: 'mute'}, (p.country || '').toUpperCase()),
      h('span', {class: 'mute num'}, tf('set.resultRank', '世界 #{r}', {r: p.rank ?? '—'})),
      h('span', {class: 'mute num'}, (p.pp ?? 0).toLocaleString('ja-JP', {maximumFractionDigits: 2}) + ' PP'),
      h('button', {class: 'small primary', onclick: e => choose(p, e.currentTarget)}, t('setup.choose', 'この人です')))));
  }
  async function choose(p, btn){
    btn.disabled = true;
    msg.textContent = '';
    // 目標の国内順位も、その人の今の順位から入れる（設定の欄と同じ。ss/find の target）。今の人のまま進む時は入れない
    const r = await api('ss/setup/start', {id: p.id, ...(p.target ? {target: p.target} : {})});
    if(!back) return;
    if(!r.ok){ btn.disabled = false; msg.textContent = errText(r.error); return; }
    changed = true;
    Object.assign(status, {ssPlayerId: p.id, ssSetup: 'lists', ssAsk: false});
    if(r.fetched) listsStep();   // その人のデータはもう取ってある
    else fetchStep(p.name);
  }
  box.replaceChildren(
    h('h2', {}, t('ssSetup.title', 'ScoreSaber も使う')),
    steps(0),
    h('p', {}, t('ssSetup.intro', 'ScoreSaber のデータでも、難しさ違いの3つのプレイリスト（着実・標準・チャレンジング）を作ります。BeatLeader のプレイリストと設定はそのままです。まず、ScoreSaber のあなたを選んでください（ログインは要りません）。')),
    cur,
    h('div', {class: 'ctlRow'}, h('button', {class: 'primary ssFindMe', onclick: () => find(undefined)}, t('set.ssFindMe', 'BeatLeader の自分から探す'))),
    h('div', {class: 'setupSearch'}, q, h('button', {class: 'ssSearch', onclick: () => find(query())}, t('set.search', '探す'))),
    h('p', {class: 'mute small'}, t('ssSetup.queryHint', '「BeatLeader の自分から探す」は、BeatLeader と同じ ID の人か、いなければ BeatLeader の名前で ScoreSaber を探します。ID は、ScoreSaber のプロフィールの URL の最後の数字です（URL をそのまま貼ってもかまいません）。')),
    results, msg,
    h('div', {class: 'modalFoot'}, h('button', {class: 'ssLater', onclick: close}, t('setup.later', 'あとで'))));
  showCurrent(cur, choose);
}

/** もう ScoreSaber のプレイヤーを選んである時: その人のまま進むボタン（設定の値と名前は settings/get から。通信しない） */
async function showCurrent(cur, choose){
  const s = await api('settings/get');
  const id = s.ok ? s.values.ss_player_id : '';
  if(!id || !cur.isConnected) return;
  const name = (s.names && s.names.ss) || null;
  cur.hidden = false;
  cur.replaceChildren(
    h('span', {class: 'ssCurName'}, name ? tf('ssSetup.current', '今の ScoreSaber のプレイヤー: {name}（ID {id}）', {name, id})
      : tf('ssSetup.currentId', '今の ScoreSaber のプレイヤー: ID {id}', {id})),
    h('button', {class: 'small primary ssKeep', onclick: e => choose({id, name: name || ''}, e.currentTarget)}, t('ssSetup.keep', 'この人で進む')));
  const me = cur.parentNode && cur.parentNode.querySelector('.ssFindMe');
  if(me) me.classList.remove('primary');   // 押すのは「この人で進む」の方
}

// ---- ② データの取得（「更新」と同じ取得。BeatLeader と並べて ScoreSaber も）----
function fetchStep(name){
  const meter = refresh.meter(t('setup.starting', '始めています…'));
  box.replaceChildren(
    h('h2', {}, name ? tf('ssSetup.fetchTitle', '{name} さんの ScoreSaber のデータを取得しています', {name}) : t('ssSetup.fetchTitleResume', 'ScoreSaber のデータを取得しています')),
    steps(1),
    meter.el,
    h('p', {class: 'mute small'}, t('ssSetup.fetchHint', 'BeatLeader と一緒に、ScoreSaber の自分のスコアと、国内の順位が近い人（最大50人）のスコアを取得するので、初回は3〜5分ほどかかります。途中でアプリを閉じても、取得した分は残り、次に開いた時に続きから取得します。')),
    h('div', {class: 'modalFoot'}, h('button', {class: 'ssCancel', onclick: () => api('refresh/cancel')}, t('ref.cancel', 'やめる'))));
  refresh.watch(p => { if(p.running) meter.update(p); });
  waiting = true;
  fetches += 1;
  refresh.start();   // 取得中（起動した時の自動の取得など）なら、その終わりを待つ（ScoreSaber を取らずに終わっていれば、リストの所でもう1回取る）
}

async function onFetched(p){
  if(!back || !waiting) return;
  waiting = false;
  refresh.watch(null);
  const ss = ssFailure(p);
  if(p.error || p.cancelled || ss) failedStep(p, ss);
  else await listsStep();
}

function failedStep(p, ss){
  const code = ss ? (ss.code === 'ss-player-not-found' ? ss.code : String(ss.detail || '').startsWith('internal') ? 'internal' : ss.detail) : null;
  box.replaceChildren(
    h('h2', {}, p.cancelled ? t('setup.cancelled', '取得をやめました') : t('setup.failed', '取得できませんでした')),
    steps(1),
    h('p', {class: p.cancelled ? '' : 'err'}, p.cancelled ? t('setup.cancelledHint', '取得した分は残っています。もう一度始めると続きから取得します。')
      : ss ? errText(code) : refresh.errText(p.error)),
    h('div', {class: 'modalFoot'},
      h('button', {onclick: playerStep}, t('setup.reselect', 'プレイヤーを選び直す')),
      h('button', {onclick: close}, t('setup.laterResume', '閉じる（次に開いた時に続けます）')),
      h('button', {class: 'primary', onclick: () => fetchStep()}, t('setup.retry', 'もう一度'))));
}

// ---- ③ ScoreSaber のセットとリストができた・ゲームに入れる ----
async function listsStep(){
  box.replaceChildren(h('h2', {}, t('setup.making', 'プレイリストを作っています…')), steps(2),
    h('div', {class: 'stripBar setupBar indet'}, h('div', {class: 'stripFill', style: 'width:15%'})));
  const [r, oc] = await Promise.all([api('ss/setup/lists'), api('oneclick/info')]);
  if(!back) return;
  if(!r.ok && r.error === 'no-ss-data' && fetches < 2){ fetchStep(); return; }   // まだ取っていない（続きから・取得が先に始まっていた）
  if(!r.ok){
    box.replaceChildren(h('h2', {}, t('ssSetup.errTitle', 'うまくいきませんでした')), steps(2), h('p', {class: 'err'}, errText(r.error)),
      h('div', {class: 'modalFoot'},
        h('button', {onclick: close}, t('setup.laterResume', '閉じる（次に開いた時に続けます）')),
        h('button', {class: 'primary', onclick: () => (r.error === 'no-ss-player' ? playerStep() : fetchStep())}, t('setup.retry', 'もう一度'))));
    return;
  }
  changed = true;
  status.ssSetup = null;
  const sets = r.sets;
  if(!sets.some(s => s.songs)){   // ScoreSaber のランク曲のスコアがまだ無い人・セットが上限で作れなかった人
    box.replaceChildren(
      h('h2', {}, t('ssSetup.noLists', 'まだ ScoreSaber のプレイリストを作れません')), steps(2),
      h('p', {}, r.full && !sets.length ? fullText()
        : t('ssSetup.noListsHint', 'ScoreSaber にランク曲のスコアがまだ無いか、少なすぎます。ランク曲を遊んでから「更新」を押し、プレイリストの画面で ScoreSaber のセット（タブに SS の印）を開いてください。')),
      h('div', {class: 'modalFoot'}, h('button', {class: 'primary', onclick: () => finish('home')}, t('setup.toHome', 'ホームへ'))));
    return;
  }
  const made = r.made || [];
  const app = oc.ok ? oc.app : null;
  const rough = stats.roughText(sets.find(s => s.songs));
  const msg = h('p', {class: 'small', role: 'status'});
  const first = sets.find(s => made.includes(s.id)) || sets[0];
  const toHome = h('button', {class: 'ssToHome', onclick: async () => {
    const x = await api('settings/save', {changes: {home_source: 'ss'}});
    if(!x.ok){ msg.textContent = errText(x.error); return; }
    finish('home');
  }}, t('ssSetup.toHome', 'ホームで ScoreSaber を見る'));
  const toRec = h('button', {class: 'ssToRec', onclick: async () => { await api('presets/open', {id: first.id}); finish('recommend'); }}, t('setup.toRec', 'プレイリストを見る'));
  const write = h('button', {class: 'primary', onclick: () => writeAll(write)}, t('setup.write', 'Beat Saber に書き込む'));
  const click = app ? h('button', {class: 'primary', onclick: () => oneClick(click, app, msg, {source: 'ss'})},
    app === 'other' ? t('setup.oneclick', 'ワンクリックで入れる') : tf('setup.oneclickApp', '{app} で入れる', {app})) : null;
  async function writeAll(btn){   // 書き込むのは ScoreSaber のセットだけ（BeatLeader のセットの出力の記録・振り返りを変えない）
    const s = await api('settings/get');
    if(s.ok && !s.values.beat_saber_dir){ chooseBsDir(() => writeAll(btn)); return; }
    btn.disabled = true;
    const w = await api('export/all', {source: 'ss'});
    btn.disabled = false;
    report(w, msg, t('setup.written', '書き込みました。ゲームの中で足りない曲をダウンロードして遊んでください。'));
  }
  const note = r.full ? fullText()
    : !made.length ? t('ssSetup.had', 'ScoreSaber の着実・標準・チャレンジングのセットはもうあったので、新しくは作っていません（リストもそのままです）。') : null;
  box.replaceChildren(
    h('h2', {}, t('ssSetup.ready', 'ScoreSaber の準備ができました')), steps(2),
    h('p', {}, t('ssSetup.readyHint', 'ScoreSaber のデータで、難しさ違いのプレイリストを作りました。ゲームの中の名前の頭には [SS] が付きます（BeatLeader のプレイリストと設定はそのままです）。'),
      made.length && sets.some(starText) ? t('setup.starHint', '★の範囲は、あなたの最近の自己ベストの★から決めました。') : null),
    note ? h('p', {class: 'small ssNote'}, note) : '',   // replaceChildren は null を「null」の文字にするので ''
    setRows(sets),
    rough ? h('p', {class: 'mute small setupRough'}, rough) : '',
    h('p', {class: 'mute small'}, t('ssSetup.homeHint', 'ホームの一番上の「表示」で、BeatLeader と ScoreSaber の表示を切り替えられます。次からは上の「更新」で、BeatLeader と一緒に ScoreSaber からも取得します。')),
    msg,
    h('div', {class: 'modalFoot'}, toHome, toRec, write, click));
}

const fullText = () => t('ssSetup.full', 'セットが上限（10個）なので、足りないセットを作れませんでした。プレイリストの画面のタブの「アーカイブ」で使わないセットをしまってから、もう一度開くと作れます。');

async function finish(screen){
  changed = false;   // 移る画面を描くので、閉じた時に描き直さない
  close();
  await show(screen);
}
