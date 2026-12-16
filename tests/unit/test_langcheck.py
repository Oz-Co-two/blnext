# 同梱の訳の確かめの道具（tools/i18n/langcheck.py。多言語の段 2・2026-12-13）: 本物の訳が通る（英語の見直しが残っていない）・落とす物を見つける・
# 英語の見直しの控え（--review・--mark-checked）・同梱になったほかの言語。作り物は一時のフォルダの web/（js・lang）に作る。
# NLM の tests/unit_py/test_langcheck.py を blnext に合わせた（blnext は ja.json が無く、日本語はコードの既定の文）
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _tool():
    spec = importlib.util.spec_from_file_location('bln_test_langcheck', ROOT / 'tools' / 'i18n' / 'langcheck.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


LC = _tool()
META = {'lang.name': 'English', 'lang.author': 'Tester'}


def _w(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1), encoding='utf-8')
    return p


def _root(tmp_path, js, en):
    """一時のリポジトリの形（web/js/a.js・web/lang/en.json）"""
    _w(tmp_path / 'web' / 'js' / 'a.js', "import { t } from './i18n.js';\n" + js)
    _w(tmp_path / 'web' / 'lang' / 'en.json', en)
    return tmp_path


def _has(bad, *words):
    return any(all(w in b for w in words) for b in bad)


def test_real_translations_pass():
    """本物の訳（web/lang/en.json）はアプリの決まりで読めて、キー・穴がそろい、英語の見直しが残っていない。
    日本語の文を直した・キーを足した時はここが落ちる＝python -X utf8 tools/i18n/langcheck.py --review → 英語を確かめて（直して）→ --mark-checked <キー>"""
    bad, _ = LC.check(ROOT)
    assert bad == []


def test_finds_problems(tmp_path):
    """落とす物: 英語が無い・空・使っていないキーの英語・穴の食い違い・英語に日本語・アプリが捨てる訳・同じキーが 2 回・名前と作者・足し算のキー・
    t() を通さない日本語・見直しが要る"""
    js = ("t('a.one', 'あ{n}'); t('a.two', 'い'); t('a.three', 'う'); t('a.lt', 'え'); t('a.jp', 'お');\n"
          "t('a.x.' + y, 'だめ'); const s = '画面に出る';\n")
    root = _root(tmp_path, js, '{"a.one": "A", "a.two": "", "a.lt": "<b>E</b>", "a.jp": "日本", "x.extra": "only en", "x.extra": "again"}')
    bad, _ = LC.check(root)
    for words, why in [(('英語の無い', "'a.three'"), '英語が無い'), (('英語の無い', "'a.two'"), '英語が空'),
                       (('使っていないキー', "'x.extra'"), '使っていないキー'), (('穴', "'a.one'"), '穴の食い違い'),
                       (('日本語の字があるキー', "'a.jp'"), '英語に日本語'), (('アプリが 1 個捨てる', 'lt'), '「<」の訳'),
                       (('同じキーが 2 回',), '2 回'), (('lang.name が無い',), '名前'), (('lang.author が無い',), '作者'),
                       (('DYNAMIC',), '足し算のキー'), (('t() を通さずに',), '漏れ'), (('見直しが要る',), '見直し')]:
        assert _has(bad, *words), (why, bad)
    assert LC.missing(root) == [('a.three', 'う'), ('a.two', 'い')]           # --missing の一覧（日本語つき）


def test_review_and_mark_checked(tmp_path, capsys):
    """英語の見直し: 控えが無い・日本語を直した・キーを足した時に挙げる。--mark-checked で控えを今の日本語に
    （英語の無いキー・コードに無いキーは断る・コードから消えたキーは控えからも消す）"""
    root = _root(tmp_path, "t('a', 'あ'); t('b', 'い');\n", dict(META, a='A', b='B'))
    assert [k for k, _, _ in LC.review(root)] == ['a', 'b']                 # 控えが無い＝全部
    assert LC.mark_checked(root) == 2
    assert LC.review(root) == [] and LC.check(root)[0] == []
    _root(tmp_path, "t('a', 'あ（直した）'); t('b', 'い'); t('c', 'う');\n", dict(META, a='A', b='B', c='C'))
    assert LC.review(root) == [('a', 'あ', 'あ（直した）'), ('c', None, 'う')]   # 直した文・足したキー（確かめた時の日本語・今の日本語）
    assert _has(LC.check(root)[0], '見直しが要る', "'a'", "'c'")
    assert LC.main(['--root', str(root), '--review']) == 0
    out = capsys.readouterr().out
    assert 'あ（直した）' in out and "'A'" in out
    assert LC.mark_checked(root, ['a']) == 1
    assert [k for k, _, _ in LC.review(root)] == ['c']
    for bad in (['zz'], ['lang.name']):
        with pytest.raises(SystemExit):
            LC.mark_checked(root, bad)
    _w(root / 'web' / 'lang' / 'en.json', dict(META, a='A', b='B', c=''))
    with pytest.raises(SystemExit):
        LC.mark_checked(root, ['c'])                                         # 英語の無いキー
    _root(tmp_path, "t('a', 'あ（直した）');\n", dict(META, a='A'))
    LC.mark_checked(root)
    assert sorted(json.loads((root / LC.CHECKED).read_text(encoding='utf-8'))) == ['a']   # コードに無いキーは控えから消す


def test_other_bundled_packs(tmp_path):
    """PR で入って同梱になったほかの言語: アプリが捨てる訳があれば落とす・穴が今の元の文と違うのは注意だけ（訳の中身は見ない）・
    同梱の ja.json は落とす・ひな形の名前は見ない"""
    root = _root(tmp_path, "t('a', 'あ{n}'); t('b', 'い');\n", dict(META, a='A{n}', b='B'))
    LC.mark_checked(root)
    lang = root / 'web' / 'lang'
    _w(lang / 'ko.json', {'lang.name': 'KO', 'a': '가', 'b': '나'})
    bad, notes = LC.check(root)
    assert bad == [] and _has(notes, 'ko.json', '穴', "'a'")
    _w(lang / 'ko.json', {'lang.name': 'KO', 'a': '<b>{n}</b>'})
    assert _has(LC.check(root)[0], 'ko.json', 'packcheck.py --update')
    (lang / 'ko.json').unlink()
    _w(lang / 'template.ko.json', '{broken')
    assert LC.check(root)[0] == []
    _w(lang / 'ja.json', {'a': 'あ{n}'})
    assert _has(LC.check(root)[0], 'ja.json')


def test_checked_record_is_not_bundled():
    """控え（tools/i18n/checked/en.json）は exe に入らない所（web/ の外）にあり、本物はコードのキーだけを持つ"""
    p = ROOT / LC.CHECKED
    assert p.is_file() and 'web' not in LC.CHECKED.parts
    done = json.loads(p.read_text(encoding='utf-8'))
    assert set(done) <= set(LC.code_texts(ROOT)[1])
