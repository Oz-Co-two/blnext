// 表示言語の選びと言語パックの小さな画面（2026-12-13。NLM の js/i18n/langpack-dialog.js を blnext の作りに合わせて写した。
// 仕組みは docs/開発メモ/画面の共通.md の「表示言語と言語パック」・サーバーは serve.py の lang/*・core/langpack.py）。
//  - 設定の画面の「表示言語」の欄: 選び（自動（Windows の表示言語）・日本語・English・入れたパック＝訳した数／全部）と［言語パック…］
//  - 小さな画面: 一覧（言語・記号・訳した数／全部・作者・合わせた版・場所・読み飛ばした訳の数）・インストール・パックのフォルダを開く・ひな形を書き出す
//  - インストールは exe 版のネイティブのダイアログ（app.py の pick_lang_pack）だけ。画面から場所・ファイルの中身は送らない
//    （ブラウザで開いている時は、パックのフォルダ＝書き込み先の config/lang/ に置いてもらう）
//  - 言語の名前・作者・版はパック（他人が作るファイル）由来＝h() の文字（textContent）だけで出し、data-i18n-skip を付ける
//    （その言語の字のまま出す。英語の画面の日本語の点検は見ない）
import { api, native } from './api.js';
import { t, tf, langCode, langInfo } from './i18n.js';
import { h } from './util.js';

const ERR = {   // サーバー・ダイアログの失敗の種類 → 日本語（訳は lp.err.<種類>）
  'bad-name': 'ファイルの名前は、言語を表す英数字の名前にしてください（例 ko.json・zh-Hant.json。使える字は英数字と - _）。ひな形は名前を変えてからインストールします',
  'too-big': 'ファイルが大きすぎます（4MB まで）',
  'not-json': '中身が JSON の形ではありません',
  'not-object': '言語パックの形ではありません（キーと訳を並べた JSON ではない）',
  empty: 'このアプリの訳が 1 つも入っていません',
  'write-failed': 'パックのフォルダに書き込めませんでした',
  'bad-code': 'その言語の記号は使えません',
  unreadable: 'ファイルを読めません',
  'open-failed': 'フォルダを開けませんでした',
  network: 'サーバーにつながりません',
};
const errText = code => ERR[code] ? t('lp.err.' + code, ERR[code]) : tf('lp.err.other', '言語パックを扱えませんでした（{e}）', {e: String(code || '').slice(0, 60)});
const skip = {'data-i18n-skip': ''};   // パック由来の字（その言語の字のまま）

let list = null;   // 最後に聞いた一覧（lang/dict・lang/status の答え）

async function status(){
  const r = await api('lang/status');
  if(r.ok) list = r;
  return list;
}
const cur = () => list || langInfo || {list: [], setting: 'auto', os: 'ja', lang: langCode};
const nameOf = code => { const it = (cur().list || []).find(x => x.code === code); return it ? it.name : code; };

/** 設定の画面の「表示言語」の欄の中身（選び＋［言語パック…］）。onSave(値, 要素) で設定 lang に書く（settings.js の save） */
export function langControl(id, val, onSave){
  const sel = h('select', {id, onchange: e => onSave(e.target.value, e.target)});
  const fill = () => {
    const st = cur();
    sel.replaceChildren(
      h('option', {value: 'auto', selected: val === 'auto', ...skip}, tf('lp.auto', '自動（{name}）', {name: nameOf(st.os)})),
      ...(st.list || []).map(it => h('option', {value: it.code, selected: it.code === val, ...skip},
        it.code === 'ja' || (it.bundled && !it.user && it.code === 'en') ? it.name : tf('lp.optN', '{name}（{n}／{total}）', {name: it.name, n: it.translated, total: it.total}))));
    // 選んだパックが無くなっていた（自動に落ちている）: 設定の値は残す（パックを戻せばまた使う）ので、選びにだけ足して見せる
    if(val !== 'auto' && !(st.list || []).some(it => it.code === val))
      sel.append(h('option', {value: val, selected: true, ...skip}, tf('lp.missing', '{code}（パックがありません・自動で表示しています）', {code: val})));
  };
  fill();
  const btn = h('button', {type: 'button', class: 'small', id: 'langPackBtn', onclick: () => openDialog(async () => { await status(); fill(); })},
    t('lp.button', '言語パック…'));
  return h('div', {class: 'langCtl'}, sel, btn);
}

/** 言語パックの小さな画面。onListChanged は一覧が変わった時（インストールした時）に呼ぶ */
export async function openDialog(onListChanged){
  let ask = null, note = null;
  const close = () => { back.remove(); document.removeEventListener('keydown', onEsc); };
  const onEsc = e => { if(e.key === 'Escape') close(); };
  const body = h('div', {class: 'lpBody'});
  const box = h('div', {class: 'modal lpDlg', role: 'dialog', 'aria-modal': 'true'},
    h('h2', {}, t('lp.title', '言語パック')),
    h('p', {class: 'mute small'}, t('lp.lead', '画面の言語を増やしたり、文を言い換えたりする訳のファイル（言語パック）です。設定の「自動」は Windows の表示言語に合わせます（日本語なら日本語・それ以外は English）。ほかの言語は、訳す人が作った言語パック（例 ko.json）をインストールすると選べます。足りない訳は英語で出ます。')),
    body,
    h('div', {class: 'modalFoot lpBtns'},
      h('button', {type: 'button', id: 'lpInstall', title: t('lp.installTip', 'この PC にある言語パック（.json）を選んでインストールします（同じ言語のパックは置き換えます）'), onclick: install},
        t('lp.install', '言語パックをインストール…')),
      h('button', {type: 'button', id: 'lpOpen', title: t('lp.openTip', 'インストールした言語パックとひな形を置くフォルダを開きます（ここに .json を置いても使えます）'), onclick: openDir},
        t('lp.open', 'パックのフォルダを開く')),
      h('button', {type: 'button', id: 'lpTpl', title: t('lp.tplTip', '訳す人に渡すファイル（訳す文ごとに日本語と英語の見本・今の言語の訳）をパックのフォルダに書き出します'), onclick: template},
        t('lp.tpl', 'ひな形を書き出す')),
      h('button', {type: 'button', id: 'lpClose', class: 'primary', onclick: close}, t('lp.close', '閉じる'))));
  const back = h('div', {class: 'modalBack', onclick: e => { if(e.target === back) close(); }}, box);
  document.body.append(back);
  document.addEventListener('keydown', onEsc);
  render();
  await status();
  render();

  function where(it){
    if(it.code === 'ja') return it.user ? t('lp.whereJaUser', '標準＋入れた物（言い換え）') : t('lp.whereBase', '標準');
    return it.bundled && it.user ? t('lp.whereBoth', '同梱＋入れた物（重ねて使う）') : it.bundled ? t('lp.whereBundled', '同梱') : t('lp.whereUser', '入れた物');
  }
  function render(){
    const st = cur();
    const rows = (st.list || []).map(it => h('tr', {class: it.code === st.lang ? 'on' : '', dataset: {code: it.code}},
      h('td', {class: 'lpName', ...skip}, it.name), h('td', {class: 'lpCode'}, it.code),
      h('td', {class: 'num'}, it.translated + ' / ' + it.total),
      h('td', {class: 'lpBy', ...skip}, it.author || ''), h('td', {class: 'lpFor', ...skip}, it.for || ''),
      h('td', {class: 'lpWhere'}, where(it),
        it.problems ? h('span', {class: 'err'}, ' ' + tf('lp.dropped', '使えない訳 {n} 個を読み飛ばし', {n: it.problems})) : null,
        it.error ? h('span', {class: 'err'}, ' ' + tf('lp.broken', '読めないファイルがあります（{why}）', {why: errText(it.error)})) : null)));
    body.replaceChildren(...[
      st.env ? h('p', {class: 'small err'}, tf('lp.env', '今は環境変数 BLN_LANG で「{name}」に決めています（設定の選びは効きません）', {name: nameOf(st.lang)})) : null,
      h('div', {class: 'lpListWrap'}, h('table', {class: 'lpList'},
        h('tr', {}, h('th', {}, t('lp.colName', '言語')), h('th', {}, t('lp.colCode', '記号')), h('th', {class: 'num'}, t('lp.colN', '訳した数／全部')),
          h('th', {}, t('lp.colBy', '作者')), h('th', {}, t('lp.colFor', '合わせた版')), h('th', {}, t('lp.colWhere', '場所'))),
        ...rows)),
      ask ? askBox() : null,
      note ? h('p', {class: 'small lpMsg' + (note.bad ? ' err' : '')}, note.text) : null].filter(Boolean));   // null は DOM に渡すと "null" の字になる
  }
  function askBox(){
    const a = ask;
    return h('div', {class: 'lpAsk'},
      h('p', {class: 'small'}, tf('lp.installed', '「{name}」（{code}）をインストールしました（訳した数 {n}／全部 {total}）。', {name: a.name, code: a.code, n: a.translated, total: a.total})),
      a.replaced ? h('p', {class: 'small'}, t('lp.replaced', '前の同じ言語のパックと置き換えました。')) : null,
      a.problems ? h('p', {class: 'small err'}, tf('lp.droppedN', '使えない訳 {n} 個は読み飛ばします（形が違う・使えない字を含む）。', {n: a.problems})) : null,
      a.code === langCode ? h('p', {class: 'small'}, t('lp.reapplied', '今の言語のパックなので、訳し直しました。'))
        : h('div', {class: 'btnRow'}, h('b', {class: 'small'}, t('lp.ask', 'この言語に切り替えますか？')),
          h('button', {type: 'button', id: 'lpAskNo', onclick: () => { ask = null; render(); }}, t('lp.no', '今はしない')),
          h('button', {type: 'button', id: 'lpAskYes', class: 'primary', onclick: () => { close(); choose(a.code); }}, t('lp.yes', '切り替える'))));
  }
  async function install(){
    note = null;
    const n = await native();
    if(!n || !n.pick_lang_pack){
      note = {bad: true, text: t('lp.exeOnly', 'インストールはアプリ（exe 版）のダイアログでだけできます。ブラウザで開いている時は、「パックのフォルダを開く」で開くフォルダに .json を置いてください')};
      render(); return;
    }
    const r = await n.pick_lang_pack();
    if(!r || r.error === 'cancelled') return;
    if(!r.ok){ note = {bad: true, text: errText(r.error)}; render(); return; }
    if(r.status) list = r.status;
    ask = r;
    if(onListChanged) await onListChanged();
    if(r.code === langCode) await choose(r.code, false);   // 今の言語のパックを入れ直した＝設定はそのままで訳し直す
    render();
  }
  async function openDir(){
    const r = await api('lang/open');
    note = r.ok ? {text: t('lp.opened', 'パックのフォルダを開きました')} : {bad: true, text: errText(r.error)};
    render();
  }
  async function template(){
    const r = await api('lang/template', {code: langCode});
    note = r.ok ? {text: tf('lp.tplDone', 'パックのフォルダに、ひな形 {name} を書き出しました（訳す文 {n} 個）。訳したら、名前を言語を表す名前（例 ko.json）に変えてからインストールします', {name: r.name, n: r.keys})}
      : {bad: true, text: errText(r.error)};
    render();
  }
}

/** 言語を切り替える（設定 lang に書いて、画面を訳し直す）。save=false なら設定は変えずに訳し直すだけ */
async function choose(code, save = true){
  if(save){
    const r = await api('settings/save', {changes: {lang: code}});
    if(!r.ok) return;
  }
  const { reload } = await import('./main.js');
  await reload();
}
