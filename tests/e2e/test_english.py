# 英語の画面（表示言語 English）でも崩れない・日本語が残っていない（2026-12-13。多言語の段 1。NLM の tests/e2e_misc/english_ui_helpers.py の考え）。
# 全画面 × 幅と、test_screens.py の STATES（幅 960）・文字を最大にした時（全画面と LARGE_STATES）を英語で開き、崩れ（tools/cdp.py の LAYOUT_JS）と
# 画面に出た日本語（見えている字・title・placeholder・aria-label・選びの字）を確かめる。
# 日本語のうち、利用者のデータ（曲名・プレイヤー名・セットの名前など。作り物のデータに日本語の名前を混ぜてある）と、言語の名前（data-i18n-skip）は数えない。
# STATES の準備の中の日本語の文字（ボタンを字で探す・字が出るまで待つ）は、コードの日本語 → en.json の英語に置き換えて動かす（to_en）
import json
import re

import pytest

from conftest import OUT, SCREENS, WIDTHS
from fakebs import fake_installs
from test_screens import LARGE_STATES, STATES, check, many_fakes, setup_fakes

JA = re.compile(r'[぀-ヿ㐀-䶿一-鿿]')   # かな・漢字（全角の記号は数えない）

# 利用者のデータ（作り物のデータ・テストが差し替えた答えに入れた日本語の名前。DB と設定ファイルの物は data_strings が拾う）と、
# 訳さない物（更新内容の en が空の版は英語の画面でも日本語の更新内容＝update.js の notesOf）
DATA = ('とても長いプレイヤーの名前のテスト', 'とても長いプレイヤーの名前', 'とても長い曲の名前のテスト', 'ミドル', '短', 'テスト太郎', 'SS とても長いセットの名前',
        'その前の機能',
        # ゲームのプレイリストの題名・フォルダ・曲（_lib/practicedata.py）
        'あるマッパーの曲', 'ランク外の曲が多い', '次回おすすめ', 'フォルダの名前', '指定の無いランク外の曲', '1つだけ指定したランク外の曲', 'ワンセイバーだけの曲', 'とても長いマッパーの名前')

SCAN_JS = r"""(()=>{
  const JP=/[぀-ヿ㐀-䶿一-鿿]/;
  const out=[];
  const vis=el=>{ if(!el||!el.getClientRects||!el.getClientRects().length) return false;
    const cs=getComputedStyle(el); return cs.visibility!=='hidden'&&cs.display!=='none'&&+cs.opacity>0; };
  const skip=el=>!!(el&&el.closest&&el.closest('script,style,noscript,[data-i18n-skip]'));
  const pathOf=el=>{ const p=[]; for(let e=el;e&&e.nodeType===1&&p.length<4;e=e.parentElement) p.unshift(e.id?'#'+e.id:(e.tagName.toLowerCase()+(e.classList[0]?'.'+e.classList[0]:''))); return p.join('>'); };
  const add=(s,where)=>{ s=String(s||'').trim(); if(s&&JP.test(s)) out.push([s,where]); };
  const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  for(let n=w.nextNode();n;n=w.nextNode()){ const el=n.parentElement; if(!el||skip(el)||!vis(el)) continue; add(n.nodeValue,'字 '+pathOf(el)); }
  for(const el of document.body.querySelectorAll('[title],[placeholder],[aria-label],img[alt]')){ if(skip(el)||!vis(el)) continue;
    for(const a of ['title','placeholder','aria-label','alt']) if(el.hasAttribute(a)) add(el.getAttribute(a),a+' '+pathOf(el)); }
  for(const el of document.body.querySelectorAll('option')){ const s=el.closest('select'); if(s&&!skip(el)&&!skip(s)&&vis(s)) add(el.textContent,'option '+pathOf(s)); }
  if(document.title) add(document.title,'title');
  return out; })()"""


def _ja_en():
    """コードの日本語 → [英語…]（core/i18n_keys.py が拾ったキーと web/lang/en.json）"""
    from core import i18n_keys
    keys = i18n_keys.collect(str(OUT.parent / 'web'))['keys']
    en = json.loads((OUT.parent / 'web' / 'lang' / 'en.json').read_text(encoding='utf-8'))
    out = {}
    for k, ja in keys.items():
        if k in en and ja:
            out.setdefault(ja, []).append(en[k])
    return out


JA_EN = _ja_en()


def to_en(text):
    """準備の中の日本語の字 → 英語の候補（無ければそのまま）"""
    if not text or not JA.search(text):
        return [text]
    return list(dict.fromkeys(JA_EN.get(text, []))) or [text]


@pytest.fixture
def en(ui, monkeypatch):
    """表示言語を English にした画面（ui が次のテストの前に設定ファイルごと戻す）。準備の中の日本語の字を英語に置き換える"""
    ui.serve.SETTINGS.update({'lang': 'en'})
    real_find, real_until = ui.find, ui.until

    def find(selector, text=None, index=0):
        err = None
        for t in to_en(text):
            try:
                return real_find(selector, t, index)
            except Exception as e:   # 同じ日本語に英語が 2 つある時は順に試す
                err = e
        raise err

    def until(expr, timeout=10.0, what=''):
        expr = re.sub(r"'([^']*)'", lambda m: "'" + to_en(m.group(1))[0].replace("'", "\\'") + "'" if JA.search(m.group(1)) else m.group(0), expr)
        return real_until(expr, timeout, what)
    monkeypatch.setattr(ui, 'find', find)
    monkeypatch.setattr(ui, 'until', until)
    return ui


def data_strings(serve):
    """利用者のデータの日本語（DB の字の列・設定ファイルのセットの名前・プレイリスト名）＋ DATA。長い物から（短い名前が長い名前の一部を消さないように）"""
    out = set(DATA)
    for st in (serve.STORE, serve._ss_if_any()):
        if st is None:
            continue
        for (t,) in st.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            cols = [r[1] for r in st.conn.execute('PRAGMA table_info(%s)' % t).fetchall()]
            for c in cols:
                for (v,) in st.conn.execute('SELECT DISTINCT "%s" FROM "%s" WHERE typeof("%s")=\'text\'' % (c, t, c)).fetchall():
                    if JA.search(v) and len(v) < 200:
                        out.add(v)
    for p in serve.SETTINGS.presets() + serve.SETTINGS.presets(archived=True):
        out.update((p['name'], p['values']['playlist_title']))
    return sorted((s for s in out if s), key=len, reverse=True)


def japanese_left(app):
    """画面に出ている日本語のうち、利用者のデータを除いても日本語が残る物 [(字, どこ)]"""
    data = data_strings(app.serve)
    left = []
    for text, where in app.js(SCAN_JS) or []:
        rest = text
        for d in data:
            if d in rest:
                rest = rest.replace(d, '')
        if JA.search(rest):
            left.append((text, where))
    return left


def check_en(app, name):
    assert app.js('document.querySelector("#nav [data-screen=home]").textContent') == 'Home', '英語で開けていない'
    check(app, 'en_' + name)
    left = japanese_left(app)
    assert not left, '英語の画面に日本語が残っている:\n' + '\n'.join(f'{w}: {t[:120]}' for t, w in left[:30])


def prepare(app, screen, state, tmp_path, monkeypatch):
    if state == 'bsdir':
        fake_installs(app.serve, tmp_path, monkeypatch)
    many_fakes(app.serve, screen, state, monkeypatch)
    setup_fakes(app.serve, state, monkeypatch)


@pytest.mark.parametrize('width', WIDTHS)
@pytest.mark.parametrize('screen', SCREENS)
def test_english_screen(en, screen, width):
    en.resize(width)
    en.open(screen)
    check_en(en, f'{screen}_{width}')


@pytest.mark.parametrize('screen,state,prep', STATES, ids=[f'{s}-{n}' for s, n, _ in STATES])
def test_english_state(en, screen, state, prep, tmp_path, monkeypatch):
    prepare(en, screen, state, tmp_path, monkeypatch)
    en.resize(960)
    en.open(screen)
    prep(en)
    en.wait(0.2)
    check_en(en, f'{screen}_{state}_960')


@pytest.mark.parametrize('screen', SCREENS)
def test_english_large_text(en, screen):
    en.serve.SETTINGS.update({'ui_scale': 145})
    en.resize(960)
    en.open(screen)
    check_en(en, f'{screen}_x145_960')


@pytest.mark.parametrize('screen,state,prep', [s for s in STATES if f'{s[0]}-{s[1]}' in LARGE_STATES],
                         ids=[f'{s}-{n}' for s, n, _ in STATES if f'{s}-{n}' in LARGE_STATES])
def test_english_state_large_text(en, screen, state, prep, tmp_path, monkeypatch):
    prepare(en, screen, state, tmp_path, monkeypatch)
    en.serve.SETTINGS.update({'ui_scale': 145})
    en.resize(960)
    en.open(screen)
    prep(en)
    en.wait(0.2)
    check_en(en, f'{screen}_{state}_x145_960')
