// 表示言語（NLM と同じ仕組み・言語パックは 2026-12-13。docs/開発メモ/画面の共通.md の「表示言語と言語パック」）。
//  - JS の文言は t('キー','日本語')／差し込み穴つきは tf('キー','{n}人',{n})。日本語はコードに直書きし、訳は web/lang/en.json（と言語パック）だけに置く
//  - HTML は data-i18n（文字）/ data-i18n-t（title。aria-label を持つ要素は aria-label）/ data-i18n-ph（placeholder）。日本語は要素の中身がそのまま既定値。
//    JS の h() で作る要素に data-i18n-t・data-i18n-ph を付けた時は、h() が作った時に訳す（applyEl）
//  - 辞書はサーバーが重ねて渡す（serve.py の lang/dict・core/langpack.py）: 言語は設定 lang（自動＝Windows の表示言語）で決まり、
//    言語パックの足りない訳は英語、それも無ければ日本語（コードの既定の文）
//  - 訳文に '<' があれば捨てて既定文にする（訳文も innerHTML に入ることがあるため。サーバーでも捨てている＝二重）
//  - 一度だけ組み立てる画面に文言を入れる時は data-i18n を付ける（付けないと言語を切り替えても前の言語のまま残る）
//  - 新しくキーを足したら web/lang/en.json にも足す（tests/unit/test_i18n.py が確かめる）。キーを足し算で作る所は core/i18n_keys.py の DYNAMIC にも
import { api } from './api.js';

let LANG = {};
export let langCode = 'ja';
/** 言語の一覧・設定・OS の言語（設定の画面の選びと言語パックの小さな画面が使う。lang/dict の答え） */
export let langInfo = null;

export function t(k, def){ return Object.prototype.hasOwnProperty.call(LANG, k) ? LANG[k] : def; }

export function tf(k, def, vars){
  let s = t(k, def);
  if(vars) for(const v in vars) s = s.split('{' + v + '}').join(String(vars[v]));
  return s;
}

/** 今の設定の言語の辞書をサーバーから読み、画面の data-i18n 系を訳し直す。読めない時は日本語（コードの既定の文）のまま */
export async function loadLang(){
  const r = await api('lang/dict');
  LANG = {};
  if(r && r.ok && r.dict && typeof r.dict === 'object'){
    langCode = String(r.lang || 'ja');
    langInfo = r;
    for(const k in r.dict){ if(typeof r.dict[k] === 'string' && !r.dict[k].includes('<')) LANG[k] = r.dict[k]; }
  }else{
    langCode = 'ja';
  }
  // <html lang> は ja のまま（英語の画面でも、曲名・プレイヤー名の漢字を日本語の字形で出す。NLM と同じ）
  applyI18n(document);
  return langCode;
}

const ORIG = new WeakMap();   // 日本語の既定値（言語を行き来しても元へ戻せるように）
const pick = (el, attr, get, set) => {
  let o = ORIG.get(el); if(!o){ o = {}; ORIG.set(el, o); }
  if(!(attr in o)) o[attr] = get();
  set(t(el.dataset[attr], o[attr]));
};
const APPLY = [
  ['i18n', el => el.textContent, (el, v) => { el.textContent = v; }],
  ['i18nT', el => el.hasAttribute('aria-label') ? el.getAttribute('aria-label') : el.title, (el, v) => { if(el.hasAttribute('aria-label')) el.setAttribute('aria-label', v); else el.title = v; }],
  ['i18nPh', el => el.placeholder, (el, v) => { el.placeholder = v; }],
];

/** 1 つの要素の data-i18n 系を訳す（h() が作った時に呼ぶ） */
export function applyEl(el){
  for(const [attr, get, set] of APPLY) if(el.dataset[attr]) pick(el, attr, () => get(el), v => set(el, v));
}

export function applyI18n(root){
  for(const [attr, get, set] of APPLY){
    const sel = '[data-' + attr.replace(/[A-Z]/g, c => '-' + c.toLowerCase()) + ']';   // i18nT → [data-i18n-t]
    root.querySelectorAll(sel).forEach(el => pick(el, attr, () => get(el), v => set(el, v)));
  }
}
