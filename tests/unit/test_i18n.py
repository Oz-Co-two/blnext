# 画面の訳のキーと英語の訳（web/lang/en.json）がコードと合っているか（2026-12-13。多言語の段 1）。
# キーと日本語はコード（web/js・web/index.html）から core/i18n_keys.py が拾う。キーを足し算で作る所は i18n_keys.DYNAMIC の表で数える。
# ここは「キーと訳が対応している」を細かく見る。日本語の文が変わった時の英語の見直しは、段 2 の訳の確かめの道具（tools/i18n/langcheck.py・
# tests/unit/test_langcheck.py）が落とす。予約のキー（lang.name・lang.author）は訳の数に入れない
import json
import os

import pytest

from core import i18n_keys, langpack

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WEB = os.path.join(ROOT, 'web')
EN_PATH = os.path.join(WEB, 'lang', 'en.json')


@pytest.fixture(scope='module')
def got():
    return i18n_keys.collect(WEB)


@pytest.fixture(scope='module')
def en():
    with open(EN_PATH, encoding='utf-8') as f:
        return json.load(f)


def test_every_dynamic_key_is_in_the_table(got):
    """キーを足し算で作る t() は、全部 DYNAMIC の表にある（表に足さないと、その訳が en.json にあるかを確かめられない）"""
    assert got['unmatched'] == []


def test_same_key_same_japanese(got):
    """同じキーで違う日本語を使わない（違うならキーを分ける。訳は 1 つしか持てない）"""
    assert got['conflicts'] == []


def test_every_key_has_english(got, en):
    """使っているキー（日本語を含む物）には全部英語がある＝英語の画面に日本語が出ない"""
    missing = [k for k, ja in got['keys'].items() if ja and i18n_keys.JA_RE.search(ja) and not en.get(k)]
    assert missing == []


def test_no_unused_english(got, en):
    """コードで使っていないキーの訳を残さない（キーを消した・名前を変えた時は en.json からも消す）。予約のキーは一覧の名前と作者"""
    assert sorted(set(en) - set(got['keys']) - set(langpack.RESERVED)) == []
    assert en['lang.name'] == 'English' and en['lang.author']


def test_english_keeps_holes_and_rules(got, en):
    """英語は穴 {name} の集まりが日本語と同じ・日本語の字を含まない・言語パックの決まり（core/langpack.py の parse）で 1 つも捨てない"""
    bad = [k for k, v in en.items() if k in got['keys'] and i18n_keys.holes(v) != i18n_keys.holes(got['keys'][k])]
    assert bad == []
    assert [k for k, v in en.items() if i18n_keys.JA_RE.search(v)] == []
    with open(EN_PATH, 'rb') as f:
        pk = langpack.parse(f.read())
    assert pk['error'] is None and pk['problems'] == [] and len(pk['values']) + len(pk['meta']) == len(en)


def test_no_japanese_outside_t():
    """t() を通さずに画面に出す日本語の字が JS に無い（区切りの「・」・かっこも t('ui.sep') などを通す）"""
    assert i18n_keys.leaks(WEB) == []


def test_extractor_reads_dict_and_helpers(tmp_path):
    """拾い方: 文字のつなぎ・辞書（NAME['x']・NAME.x・文字の定数）・表の足し算のキー・h() の data-i18n-ph・表に無い足し算は unmatched"""
    js = tmp_path / 'js'
    js.mkdir()
    (js / 'bsdir.js').write_text(
        "import { t } from './i18n.js';\n"
        "const SOURCES = {steam: 'Steam', picked: '選んだ' + 'フォルダ'};\n"
        "const D = '説明' + 'です';\n"
        "const a = t('bs.a', 'あ' + 'い');\n"
        "const b = t('bs.src.' + c.source, SOURCES[c.source] || c.source);\n"
        "const c2 = t('bs.c', SOURCES['picked']); const d = t('bs.d', SOURCES.steam); const e = t('bs.e', D);\n"
        "const f = h('input', {'data-i18n-ph': 'bs.ph', placeholder: '探す'});\n"
        "const g = t('bs.x.' + y, 'だめ');\n"
        "const s = '画面に出る';\n", encoding='utf-8')
    (tmp_path / 'index.html').write_text('<button data-i18n="nav.a">ホーム</button><input data-i18n-t="nav.t" aria-label="大きさ">', encoding='utf-8')
    r = i18n_keys.collect(str(tmp_path))
    assert r['keys'] == {'bs.a': 'あい', 'bs.src.steam': 'Steam', 'bs.src.picked': '選んだフォルダ', 'bs.c': '選んだフォルダ',
                         'bs.d': 'Steam', 'bs.e': '説明です', 'bs.ph': '探す', 'nav.a': 'ホーム', 'nav.t': '大きさ'}
    assert len(r['unmatched']) == 1 and "'bs.x.' + y" in r['unmatched'][0]
    assert [x.split(': ', 1)[1] for x in i18n_keys.leaks(str(tmp_path))] == ['画面に出る']
