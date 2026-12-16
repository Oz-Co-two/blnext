# 表示言語と言語パックの画面（2026-12-13。設定の「表示言語」の選び・言語パックの小さな画面＝web/js/langpack.js・serve.py の lang/*）。
# 崩れと英語の画面の日本語は test_screens.py の STATES（settings-langPack）と test_english.py が見る
import json
import os

from core import langpack

from test_screens import lang_pack

NAV_HOME = "document.querySelector('#nav [data-screen=home]').textContent"


def choose(ui, value):
    ui.js("(()=>{const s=document.getElementById('set_lang'); s.value=%s; s.dispatchEvent(new Event('change')); return true;})()" % json.dumps(value))


def test_select_switches_language(ui):
    """設定の「表示言語」で English を選ぶと、読み込み直さずに画面が英語になり、日本語に戻せる。選びは 自動・日本語・English"""
    ui.open('settings')
    assert ui.js("[...document.querySelectorAll('#set_lang option')].map(o=>o.value)") == ['auto', 'ja', 'en']
    assert ui.js("document.getElementById('set_lang').value") == 'auto'
    assert ui.js("document.querySelector('#set_lang option[value=auto]').textContent") == '自動（日本語）'   # テストの OS の言語は日本語（BLN_OS_LANG）
    choose(ui, 'en')
    ui.until(NAV_HOME + "==='Home'", what='英語に切り替わる')
    ui.until("document.querySelector('.row[data-key=lang] .lbl')?.textContent==='Language'", what='設定の画面も英語')
    assert ui.serve.SETTINGS.raw_value('lang') == 'en'
    assert ui.js("document.documentElement.lang") == 'ja'   # 曲名の漢字の字形を変えない
    choose(ui, 'ja')
    ui.until(NAV_HOME + "==='ホーム'", what='日本語に戻る')
    assert ui.serve.SETTINGS.raw_value('lang') == 'ja'


def test_pack_in_folder_is_listed_and_used(ui):
    """パックのフォルダ（config/lang/）に置いたパックが選びに出て（訳した数／全部）、選ぶとその訳・足りない訳は英語・'<' を含む訳は捨てる"""
    lang_pack(ui)
    ui.open('settings')
    with open(os.path.join(ui.serve.LANGS.bundled_dir, 'en.json'), encoding='utf-8') as f:
        total = len(set(json.load(f)) - set(langpack.RESERVED))   # 予約のキー（lang.name・lang.author）は訳の数に入れない
    assert ui.js("document.querySelector('#set_lang option[value=ko]').textContent") == '한국어 (테스트)（2／%d）' % total
    choose(ui, 'ko')
    ui.until(NAV_HOME + "==='홈'", what='パックの言語に切り替わる')
    assert ui.js("document.querySelector('#nav [data-screen=recommend]').textContent") == 'Playlists'   # パックに無い訳は英語
    assert ui.js("document.querySelector('#nav [data-screen=guide]').textContent") == 'Guide'         # '<' を含む訳は捨てる
    os.remove(ui.cleanup[0])   # パックを消すと自動（日本語）に落ちる。設定の値は残す（パックを戻せばまた使う）
    ui.open('settings')
    ui.until(NAV_HOME + "==='ホーム'", what='自動に落ちる')
    assert ui.serve.SETTINGS.raw_value('lang') == 'ko'
    assert 'ko' in ui.js("document.querySelector('#set_lang option[value=ko]').textContent")


def test_pack_dialog(ui, monkeypatch):
    """言語パックの小さな画面: 一覧（言語の名前はパックの字のまま・data-i18n-skip）・ブラウザではインストールできない案内・
    フォルダを開く（決まった場所だけ）・ひな形を書き出す"""
    lang_pack(ui)
    opened = []
    monkeypatch.setattr(ui.serve.launch, 'start', lambda p: opened.append(p))
    ui.open('settings')
    ui.click_sel('#langPackBtn')
    ui.until("document.querySelectorAll('.lpDlg .lpList tr[data-code]').length===3")
    rows = ui.js("[...document.querySelectorAll('.lpDlg .lpList tr[data-code]')].map(r=>[r.dataset.code, r.querySelector('.lpName').textContent, "
                 "r.querySelector('.lpName').hasAttribute('data-i18n-skip'), r.classList.contains('on'), r.querySelector('.lpWhere').textContent])")
    assert [r[:4] for r in rows] == [['ja', '日本語', True, True], ['en', 'English', True, False], ['ko', '한국어 (테스트)', True, False]]
    assert rows[0][4] == '標準' and rows[1][4] == '同梱' and rows[2][4].startswith('入れた物') and '1 個を読み飛ばし' in rows[2][4]
    ui.click_sel('#lpInstall')   # ブラウザ（pywebview が無い）: exe 版でだけできる案内（native() の待ちの後）
    ui.until("(document.querySelector('.lpDlg .lpMsg')||{}).textContent?.includes('exe 版')", timeout=5)
    ui.click_sel('#lpOpen')
    ui.until("(document.querySelector('.lpDlg .lpMsg')||{}).textContent==='パックのフォルダを開きました'")
    assert opened == [ui.serve.LANGS.user_dir]
    ui.click_sel('#lpTpl')
    ui.until("(document.querySelector('.lpDlg .lpMsg')||{}).textContent?.includes('template.ja.json')")
    path = os.path.join(ui.serve.LANGS.user_dir, 'template.ja.json')
    ui.cleanup.append(path)
    with open(path, encoding='utf-8') as f:
        tpl = json.load(f)
    assert tpl['//nav.home'] == 'ja: ホーム ｜ en: Home' and tpl['nav.home'] == ''
    ui.key('Escape')
    ui.until("!document.querySelector('.lpDlg')")
