# 使い方の画面の画像（web/guide/*.webp と、英語の画面で撮った web/guide/en/*.webp。多言語の段 2・2026-12-13）: guide.js の IMGS にある画像が
# 日本語と英語の両方にあり、縦横の比が IMGS の大きさと同じ（tools/make_guide_images.py は 1.5 倍で保存する）。README の画像も（日英）。
# 道具では作れない画像（bl-public-history.png＝BeatLeader のサイトの画面・英語）は、どの言語でも同じ物を出す（stats.js）
import importlib.util
import re
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]


def _tool():
    spec = importlib.util.spec_from_file_location('bln_test_guide_images', ROOT / 'tools' / 'make_guide_images.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


MG = _tool()
JS = (ROOT / 'web' / 'js' / 'screens' / 'guide.js').read_text(encoding='utf-8')


def test_every_image_exists_in_both_languages():
    want = MG.sizes(JS)
    used = set(re.findall(r"img\('([\w.-]+\.webp)'", JS))
    assert used and used == set(want)                       # guide.js で使う画像は全部 IMGS にある（無いと画面が壊れる）
    assert set(want) == {name for name, *_ in MG.SHOTS}      # 道具が撮る画像と同じ
    for name, by_lang in want.items():
        for lang, (w, h) in by_lang.items():
            p = MG.OUT_LANG[lang] / name
            assert p.is_file(), p
            pw, ph = Image.open(p).size                       # 1.5 倍で保存した大きさ（CSS の px の端数の分だけずれてよい）
            assert abs(pw - w * MG.KEEP) <= 3 and abs(ph - h * MG.KEEP) <= 3, (lang, name, (pw, ph), (w, h))


def test_hand_made_image_is_language_free():
    """道具で作れない BeatLeader の設定の画像は 1 つ（英語のサイトの画面）＝英語の画面でも同じ物"""
    assert (ROOT / 'web' / 'guide' / 'bl-public-history.png').is_file()
    assert not (ROOT / 'web' / 'guide' / 'en' / 'bl-public-history.png').exists()
    assert "src: 'guide/bl-public-history.png'" in (ROOT / 'web' / 'js' / 'stats.js').read_text(encoding='utf-8')


def test_readme_images_exist():
    for f in ('README.md', 'README.en.md'):
        for src in re.findall(r'!\[[^\]]*\]\(([^)]+)\)', (ROOT / f).read_text(encoding='utf-8')):
            assert (ROOT / src).is_file(), (f, src)
    assert 'web/guide/en/' in (ROOT / 'README.en.md').read_text(encoding='utf-8')
