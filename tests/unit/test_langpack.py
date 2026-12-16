# 言語パックと表示言語の決め方（2026-12-13。core/langpack.py・設定の lang・serve.py の lang/*・app.py の pick_lang_pack・アプリが作る名前の言語）。
# NLM の tests/unit_py/test_langpack.py を blnext に合わせた。OS の言語はテストでは日本語（tests/conftest.py の BLN_OS_LANG）
import json
import os
import types

import pytest

import app
import serve
from core import langpack, settings as settings_mod
from core.langpack import LangError, LangPacks
from core.settings import Settings

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def pack(d, code, data, raw=None):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, code + '.json'), 'wb') as f:
        f.write(raw if raw is not None else json.dumps(data, ensure_ascii=False).encode('utf-8'))


@pytest.fixture
def lp(tmp_path):
    """同梱（web/lang の代わり。en.json に 3 キー）と書き込み先（tmp/data）の LangPacks"""
    b = tmp_path / 'bundled'
    pack(str(b), 'en', {'a.one': 'One', 'a.two': 'Two', 'a.three': 'Three {n}'})
    return LangPacks(str(b), str(tmp_path / 'data'))


# ---- パックを読む決まり ----

def test_parse_rules():
    raw = json.dumps({'//note': 'x', 'a.one': 'ok', 'a.empty': '', 'a.lt': '<b>', 'a.num': 3, 'bad key!': 'x', 'a.long': 'x' * 4001,
                      'a.ctl': 'a\x01b', 'a.nl': 'a\nb\tc', 'lang.name': '한국어', 'lang.author': 'me'}).encode('utf-8')
    pk = langpack.parse(raw)
    assert pk['error'] is None
    assert pk['values'] == {'a.one': 'ok', 'a.nl': 'a\nb\tc'}
    assert pk['meta'] == {'lang.name': '한국어', 'lang.author': 'me'}
    assert sorted(w for _, w in pk['problems']) == ['char', 'key', 'long', 'lt', 'type']
    assert langpack.parse(b'\xef\xbb\xbf{"a.b": "x"}')['values'] == {'a.b': 'x'}   # BOM つき
    assert langpack.parse(b'[1]')['error'] == 'not-object'
    assert langpack.parse(b'{')['error'] == 'not-json'
    assert langpack.parse(b'[' * 100000)['error'] == 'not-json'   # 深すぎる入れ子
    assert langpack.parse(b' ' * (langpack.MAX_FILE + 1))['error'] == 'too-big'


@pytest.mark.parametrize('name,code', [('ko.json', 'ko'), ('zh-Hant.json', 'zh-Hant'), ('EN.JSON', 'EN'), ('template.ko.json', None),
                                       ('ko.txt', None), ('../ko.json', None), ('a' * 33 + '.json', None), ('.json', None)])
def test_check_name(name, code):
    assert langpack.check_name(name) == code


# ---- 言語の決め方 ----

def test_os_lang(monkeypatch):
    monkeypatch.delenv('BLN_OS_LANG', raising=False)
    monkeypatch.setattr(langpack, '_ui_langid', lambda: 0x0411)   # 日本語
    assert langpack.os_lang() == 'ja'
    monkeypatch.setattr(langpack, '_ui_langid', lambda: 0x0409)   # 英語（米国）
    assert langpack.os_lang() == 'en'
    monkeypatch.setattr(langpack, '_ui_langid', lambda: 0x0412)   # 韓国語＝自動で選ぶのは ja・en だけ
    assert langpack.os_lang() == 'en'
    monkeypatch.setenv('BLN_OS_LANG', 'ja')
    assert langpack.os_lang() == 'ja'


def test_resolve(lp, monkeypatch):
    assert lp.resolve(None) == 'ja' and lp.resolve('auto') == 'ja'   # テストの OS は日本語
    monkeypatch.setenv('BLN_OS_LANG', 'en')
    assert lp.resolve('auto') == 'en'
    assert lp.resolve('ja') == 'ja' and lp.resolve('en') == 'en'
    assert lp.resolve('ko') == 'en'                  # パックが無い＝自動
    pack(lp.user_dir, 'ko', {'a.one': '하나'})
    assert lp.resolve('ko') == 'ko'
    assert lp.resolve('bad/code') == 'en'
    monkeypatch.setenv('BLN_LANG', 'ja')             # 確かめ用の環境変数は設定より先
    assert lp.resolve('ko') == 'ja'
    monkeypatch.setenv('BLN_LANG', 'auto')           # auto＝設定を見ずに OS
    assert lp.resolve('ko') == 'en'


def test_dict_layers(lp):
    """日本語は利用者の ja だけ・英語は同梱→利用者の en・ほかの言語は en の上に X（足りない訳は英語）"""
    assert lp.dict_for('ja') == {}
    pack(lp.user_dir, 'ja', {'a.one': 'いち（言い換え）'})
    pack(lp.user_dir, 'en', {'a.two': 'TWO'})
    pack(lp.user_dir, 'ko', {'a.one': '하나', 'zz.unknown': 'x'})
    assert lp.dict_for('ja') == {'a.one': 'いち（言い換え）'}
    assert lp.dict_for('en') == {'a.one': 'One', 'a.two': 'TWO', 'a.three': 'Three {n}'}
    assert lp.dict_for('ko') == {'a.one': '하나', 'a.two': 'TWO', 'a.three': 'Three {n}', 'zz.unknown': 'x'}


def test_listing(lp):
    pack(lp.user_dir, 'ko', {'lang.name': '한국어', 'lang.author': 'Kim', 'lang.for': 'v2.0.0', 'a.one': '하나', 'zz': 'x', 'a.lt': '<i>'})
    pack(lp.user_dir, 'aa', None, raw=b'{broken')
    lst = {x['code']: x for x in lp.listing()}
    assert [x['code'] for x in lp.listing()] == ['ja', 'en', 'aa', 'ko']
    assert lst['ja'] == {'code': 'ja', 'name': '日本語', 'author': None, 'for': None, 'translated': 3, 'total': 3, 'bundled': True,
                         'user': False, 'problems': 0, 'error': None}
    assert (lst['en']['name'], lst['en']['translated'], lst['en']['bundled'], lst['en']['user']) == ('English', 3, True, False)
    assert (lst['ko']['name'], lst['ko']['author'], lst['ko']['for'], lst['ko']['translated'], lst['ko']['problems'], lst['ko']['bundled']) == \
        ('한국어', 'Kim', 'v2.0.0', 1, 1, False)
    assert lst['aa']['error'] == 'not-json'
    st = lp.status('ko')
    assert (st['lang'], st['setting'], st['os'], st['total'], st['env']) == ('ko', 'ko', 'ja', 3, None)


# ---- 入れる・ひな形 ----

def test_install(lp):
    good = json.dumps({'lang.name': 'Français', 'a.one': 'Un', 'a.lt': '<b>'}).encode('utf-8')
    for name, raw, err in [('../fr.json', good, 'bad-name'), ('fr.txt', good, 'bad-name'), ('template.fr.json', good, 'bad-name'),
                           ('fr.json', b'{', 'not-json'), ('fr.json', b'"x"', 'not-object'), ('fr.json', b'{"zz.x": "y"}', 'empty'),
                           ('fr.json', b' ' * (langpack.MAX_FILE + 1), 'too-big')]:
        with pytest.raises(LangError) as e:
            lp.install(name, raw)
        assert e.value.code == err, name
    assert not os.path.exists(lp.user_dir) or os.listdir(lp.user_dir) == []
    r = lp.install('fr.json', good)
    assert r == {'code': 'fr', 'name': 'Français', 'translated': 1, 'total': 3, 'problems': 1, 'replaced': False}
    assert os.listdir(lp.user_dir) == ['fr.json']
    assert lp.install('FR.json', good)['code'] == 'fr'   # 大文字小文字だけ違う記号は今ある物の綴りに（置き換え）
    assert lp.install('fr.json', good)['replaced'] is True
    assert lp.install('EN.json', b'{"a.one": "ONE"}')['code'] == 'en'   # 同梱の英語の言い換え
    assert lp.dict_for('en')['a.one'] == 'ONE'


def test_template(lp, tmp_path):
    web = tmp_path / 'web'
    (web / 'js').mkdir(parents=True)
    (web / 'js' / 'a.js').write_text("import { t } from './i18n.js';\nt('a.one', 'いち'); t('a.two', 'に'); t('a.three', 'さん {n}');\n", encoding='utf-8')
    lp.web_dir = str(web)
    pack(lp.user_dir, 'ko', {'lang.name': '한국어', 'a.one': '하나'})
    r = lp.template('ko', 'v9.9.9')
    assert r == {'name': 'template.ko.json', 'keys': 3}
    with open(os.path.join(lp.user_dir, 'template.ko.json'), encoding='utf-8') as f:
        d = json.load(f)
    assert d['lang.name'] == '한국어' and d['lang.for'] == 'v9.9.9'
    assert d['//a.one'] == 'ja: いち ｜ en: One' and d['a.one'] == '하나' and d['a.two'] == ''
    assert langpack.check_name('template.ko.json') is None   # パックとしては読まない
    assert lp.template('ja')['keys'] == 3
    with pytest.raises(LangError):
        lp.template('../x')


def test_open_dir(lp):
    assert lp.open_dir() == lp.user_dir and os.path.isdir(lp.user_dir)
    assert lp.user_dir == os.path.join(os.path.dirname(lp.user_dir), 'lang') and lp.user_dir.endswith(os.path.join('config', 'lang'))


# ---- 設定の lang（前の版の設定ファイルは日本語のまま・新しく入れた人は自動） ----

def test_settings_lang_legacy_and_new(tmp_path):
    old = tmp_path / 'old'
    old.mkdir()
    (old / 'settings.json').write_text(json.dumps({'country': 'us'}), encoding='utf-8')   # 表示言語の前の版の設定ファイル
    s = Settings(str(old))
    assert s.get('lang') == 'ja' and s.raw_value('lang') == 'ja'
    s.update({'playlist_size': 9})
    assert json.loads((old / 'settings.json').read_text(encoding='utf-8'))['lang'] == 'ja'   # 次に書く時にファイルに残る
    new = Settings(str(tmp_path / 'new'))   # 設定ファイルが無い＝初めて起動した
    assert new.get('lang') == 'auto'
    new.update({'playlist_size': 9})
    assert json.loads((tmp_path / 'new' / 'settings.json').read_text(encoding='utf-8'))['lang'] == 'auto'   # 無い＝前の版、と分ける
    assert Settings(str(tmp_path / 'new')).get('lang') == 'auto'
    new.update({'lang': 'ko'})
    assert new.get('lang') == 'ko'
    new.reset(['lang'])
    assert json.loads((tmp_path / 'new' / 'settings.json').read_text(encoding='utf-8'))['lang'] == 'auto'
    for bad in ('../x', 'a' * 33, '', 3):
        with pytest.raises(settings_mod.SettingsError):
            new.update({'lang': bad})


@pytest.mark.parametrize('content,os_lang,want', [(None, 'ja', 'ja'), (None, 'en', 'en'), ({'country': 'us'}, 'en', 'ja'),
                                                  ({'lang': 'auto'}, 'en', 'en'), ({'lang': 'en'}, 'ja', 'en'), ({'lang': 'ko'}, 'ja', 'en'),
                                                  ({'lang': 'ja'}, 'en', 'ja'), ('{broken', 'en', 'en')])
def test_settings_lang_before_server(tmp_path, monkeypatch, content, os_lang, want):
    """サーバーを起こす前の知らせ（二重起動の窓）の言語: 設定ファイルだけで決める（core/single_instance.py の _lang）"""
    from core import single_instance
    monkeypatch.setenv('BLN_OS_LANG', os_lang)
    if content is not None:
        (tmp_path / 'config').mkdir()
        (tmp_path / 'config' / 'settings.json').write_text(content if isinstance(content, str) else json.dumps(content), encoding='utf-8')
    assert langpack.settings_lang(str(tmp_path)) == want
    assert single_instance._lang(str(tmp_path)) == want


# ---- アプリが作る名前（日本語なら今までのまま・ほかの言語は英語） ----

@pytest.fixture
def name_en(monkeypatch):
    monkeypatch.setattr(settings_mod, '_name_lang', [lambda: 'en'])


def test_made_names_follow_language(tmp_path, name_en):
    s = Settings(str(tmp_path))
    assert s.presets(brief=True)[0]['name'] == 'Standard'
    assert s.get('playlist_title') == 'Next picks'
    ids = s.add_difficulty_presets('p1', ['steady', 'standard', 'challenge'], 7)
    ps = {p['id']: p for p in s.presets()}
    assert [ps[i]['name'] for i in ids] == ['Steady', 'Balanced', 'Challenging']
    assert ps[ids[0]]['values']['playlist_title'] == 'Next: Steady'
    pid = s.add_preset('Mine')
    assert s.get('playlist_title', pid) == 'Next picks (Mine)'
    with pytest.raises(settings_mod.SettingsError) as e:
        s.add_difficulty_presets('p1', ['steady', 'challenge'], 7)
    assert e.value.key == 'Steady, Challenging'


def test_made_names_keep_japanese_sets(tmp_path, monkeypatch):
    """日本語で作った「着実」があれば、英語にしても Steady を重ねて作らない（作った名前はそのまま）"""
    s = Settings(str(tmp_path))
    ids = s.add_difficulty_presets('p1', ['steady'], 7)
    assert s.presets()[1]['name'] == '着実' and s.get('playlist_title', ids[0]) == '次回 着実'
    assert s.get('playlist_title') == '次回おすすめ'
    monkeypatch.setattr(settings_mod, '_name_lang', [lambda: 'en'])
    with pytest.raises(settings_mod.SettingsError) as e:
        s.add_difficulty_presets('p1', ['steady'], 7)
    assert e.value.key == '着実'
    assert s.get('playlist_title', ids[0]) == '次回 着実'   # 書いた名前は変えない
    assert s.presets(brief=True)[0]['name'] == 'スタンダード'   # 最初のセットの名前はファイルに入っている


# ---- サーバーの口 ----

@pytest.fixture
def srv(tmp_path, monkeypatch):
    """serve に一時の設定と言語パック（同梱は本物の web/lang）を使わせる"""
    s = Settings(str(tmp_path / 'config'))
    monkeypatch.setattr(serve, 'SETTINGS', s)
    monkeypatch.setattr(serve, 'LANGS', LangPacks(os.path.join(ROOT, 'web', 'lang'), str(tmp_path), os.path.join(ROOT, 'web')))
    return s


def test_api_lang_dict(srv):
    r = serve._api_lang_dict({})
    assert (r['lang'], r['setting'], r['dict']) == ('ja', 'auto', {})
    assert [x['code'] for x in r['list']] == ['ja', 'en'] and r['total'] > 1000
    srv.update({'lang': 'en'})
    r = serve._api_lang_dict({})
    assert r['lang'] == 'en' and r['dict']['nav.home'] == 'Home'
    assert serve._api_status({})['lang'] == 'en'
    assert serve._api_lang_status({})['lang'] == 'en' and 'dict' not in serve._api_lang_status({})


def test_api_lang_template_and_open(srv, monkeypatch, tmp_path):
    r = serve._api_lang_template({'code': 'ko'})
    assert r['name'] == 'template.ko.json' and r['keys'] > 1000
    with open(os.path.join(serve.LANGS.user_dir, 'template.ko.json'), encoding='utf-8') as f:
        d = json.load(f)
    assert d['//nav.home'] == 'ja: ホーム ｜ en: Home' and d['lang.for'] == serve.APP_VERSION
    with pytest.raises(serve.ApiError):
        serve._api_lang_template({'code': '../x'})
    opened = []
    monkeypatch.setattr(serve.launch, 'start', opened.append)
    assert serve._api_lang_open({'path': 'C:\\Windows'}) == {}   # 画面から来た物は見ない（決まった場所だけ）
    assert opened == [str(tmp_path / 'config' / 'lang')]


def test_lang_install_for_dialog(srv):
    r = serve.lang_install('ko.json', json.dumps({'lang.name': '한국어', 'nav.home': '홈'}).encode('utf-8'))
    assert r['ok'] and (r['code'], r['name'], r['translated']) == ('ko', '한국어', 1)
    assert [x['code'] for x in r['status']['list']] == ['ja', 'en', 'ko']
    assert serve.lang_install('x.txt', b'{}') == {'ok': False, 'error': 'bad-name'}


def test_english_made_texts(srv):
    """英語の時: 難しさ違いのセットの名前・プレイリストの説明文・不具合の報告・更新の知らせの言語"""
    from urllib.parse import parse_qs, urlsplit
    assert serve._difficulty_info()['levels'][0]['setName'] == '着実'
    assert serve.name_lang() == 'ja'
    srv.update({'lang': 'en'})
    assert serve.name_lang() == 'en'
    assert [x['setName'] for x in serve._difficulty_info()['levels']] == ['Steady', 'Balanced', 'Challenging']
    q = {k: v[0] for k, v in parse_qs(urlsplit(serve.issue_url()).query).items()}
    assert q['title'] == '[Bug] ' and '### What happened' in q['body'] and '(development)' in q['body']
    assert serve.EXPORT_DESC['en'] % ('[BL]', '2026-12-13', 500, 1.25, 480) == '[BL] Made 2026-12-13 / Country #500 / Est. +1.2PP → #480'
    srv.update({'lang': 'ko'})   # パックが無い＝自動（日本語）
    assert serve.name_lang() == 'ja'


# ---- app.py のネイティブのダイアログ ----

class FakeWebview:
    class FileDialog:
        FOLDER, OPEN, SAVE = 'folder', 'open', 'save'

    def __init__(self, answer):
        self.answer, self.calls = answer, []
        self.windows = [types.SimpleNamespace(create_file_dialog=self._dialog)]

    def _dialog(self, kind, **kw):
        self.calls.append((kind, kw))
        return self.answer


def test_pick_lang_pack(tmp_path):
    got = []

    def installer(name, raw):
        got.append((name, raw))
        return {'ok': True, 'code': 'ko'}
    s = Settings(str(tmp_path / 'config'))
    f = tmp_path / 'ko.json'
    f.write_bytes(b'{"nav.home": "x"}')
    wv = FakeWebview([str(f)])
    api = app._make_api(s, wv, lang_of=lambda: 'en', lang_installer=installer)
    assert api.pick_lang_pack() == {'ok': True, 'code': 'ko'}
    assert got == [('ko.json', b'{"nav.home": "x"}')]
    kind, kw = wv.calls[0]
    assert kind == 'open' and kw['file_types'] == ('blnext language pack (*.json)', 'All files (*.*)')
    assert app._make_api(s, FakeWebview(None), lang_installer=installer).pick_lang_pack() == {'ok': False, 'error': 'cancelled'}
    assert app._make_api(s, FakeWebview([str(tmp_path / 'none.json')]), lang_installer=installer).pick_lang_pack() == {'ok': False, 'error': 'unreadable'}
    assert app._make_api(s, FakeWebview([str(f)])).pick_lang_pack() == {'ok': False, 'error': 'bad-request'}
    big = tmp_path / 'big.json'
    big.write_bytes(b' ' * (langpack.MAX_FILE + 1))
    assert app._make_api(s, FakeWebview([str(big)]), lang_installer=installer).pick_lang_pack() == {'ok': False, 'error': 'too-big'}
