# 訳の PR の確かめ（tools/i18n/packcheck.py・CONTRIBUTING.md・.github/。多言語の段 2・2026-12-13）: アプリの読み方（core/langpack.py）と同じ答え＝
# 通したパックはアプリが 1 つも捨てない・決まりごとに 1 つずつ落ちる・新しい言語の割合の境目・--base の「更新」・--changed の変えてよいファイル
# （一時の git のリポジトリで）・TRANSLATORS.md の表・文書（日本語と English）のそろい・GitHub の設定ファイルの守り。
# 素材は en.json から作った作り物の言語 xx（他人の訳・実在の言語の訳は使わない）。NLM の tests/unit_py/test_packcheck.py を blnext に合わせた
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

from core import langpack as LP

ROOT = Path(__file__).resolve().parents[2]


def _tool():
    spec = importlib.util.spec_from_file_location('bln_test_packcheck', ROOT / 'tools' / 'i18n' / 'packcheck.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PC = _tool()
JA, EN = PC.read_src(ROOT)


def _doc(**over):
    """作り物の言語 xx のパック（全部のキーを「[xx] 英語」で＝穴は英語と同じ）。over のキーの __ は . に（None は消す）"""
    d = {'lang.name': 'XX', 'lang.author': 'Tester', 'lang.for': 'v2.0.0'}
    d.update({k: '[xx] ' + EN[k] for k in sorted(EN)})
    for k, v in over.items():
        k = k.replace('__', '.')
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    return d


def _raw(d):
    return json.dumps(d, ensure_ascii=False, indent=1).encode('utf-8')


def _check(raw, name='xx.json', mode='new', known=()):
    return PC.check_pack(name, raw, JA, EN, mode, known=known)


def _app_drops(raw):
    """アプリ（langpack.parse）が捨てる・読まない物があるか"""
    pk = LP.parse(raw)
    return bool(pk['error'] or pk['problems'])


def _src(k):
    return JA.get(k) or EN[k]


K_PLAIN = next(k for k in sorted(EN) if not PC.IK.holes(_src(k)) and not PC.urls(_src(k)) and not PC.urls(EN[k]))
K_HOLE = next(k for k in sorted(EN) if PC.IK.holes(_src(k)) and PC.IK.holes(_src(k)) == PC.IK.holes(EN[k]))


def _with(key, value):
    d = _doc()
    d[key] = value
    return _raw(d)


# ---- アプリと同じ決まり ----

def test_rules_come_from_app():
    """決まりはアプリの core/langpack.py を読んで使う（同じ物）・ファイルの名前の決まりもアプリの check_name と同じ答え・元の文はコードから拾う"""
    assert Path(PC.LP.__file__).resolve() == (ROOT / 'core' / 'langpack.py').resolve()
    assert Path(PC.IK.__file__).resolve() == (ROOT / 'core' / 'i18n_keys.py').resolve()
    for name in ['ko.json', 'zh-Hant.json', 'pt_BR.json', 'KO.JSON', 'template.ko.json', 'ko.txt', 'ko', '.json',
                 'a b.json', 'x' * 33 + '.json', 'x' * 32 + '.json', 'ko.json.json', 'é.json']:
        assert PC.code_of(name) == LP.check_name(name), name
    assert len(JA) >= 1000 and set(EN) <= set(JA)


def test_good_pack_passes_and_app_drops_nothing():
    """作り物の言語の全部を訳したパックは通り、アプリも 1 つも捨てない。「全部」はアプリの一覧と同じ（en.json のキーの数）"""
    raw = _raw(_doc())
    r = _check(raw)
    assert r.ok, r.errors
    assert (r.translated, r.total) == (len(EN), len(EN))
    assert not _app_drops(raw)


def test_repo_english_passes():
    """同梱の英語（web/lang/en.json）は全部のキーがそろって通る（en.json の直しの PR と同じ見方）"""
    r = _check((ROOT / 'web' / 'lang' / 'en.json').read_bytes(), name='en.json')
    assert r.mode == 'en' and r.ok, r.errors


def test_english_needs_every_key_and_no_extra():
    """en.json は全部のキーが要り、アプリに無いキーも不可・lang.for は要らない"""
    d = json.loads((ROOT / 'web' / 'lang' / 'en.json').read_text(encoding='utf-8'))
    d.pop(K_PLAIN)
    assert not _check(_raw(d), name='en.json').ok
    d = json.loads((ROOT / 'web' / 'lang' / 'en.json').read_text(encoding='utf-8'))
    d['no.such.key'] = 'x'
    assert not _check(_raw(d), name='en.json').ok


# 決まりごとに 1 つずつ落ちる（アプリも捨てる物は app=True）
CASES = [
    ('lt', lambda: _with(K_PLAIN, 'a <b> c'), True),
    ('long', lambda: _with(K_PLAIN, 'x' * (LP.MAX_VALUE + 1)), True),
    ('type', lambda: _with(K_PLAIN, 3), True),
    ('char', lambda: _with(K_PLAIN, 'a\x07b'), True),
    ('key-shape', lambda: _raw(dict(_doc(), **{'日本語のキー': 'x'})), True),
    ('key-control', lambda: _raw(dict(_doc(), **{'bad\x01key': 'x'})), True),
    ('key-long', lambda: _raw(dict(_doc(), **{'k' * (LP.MAX_KEY + 1): 'x'})), True),
    ('not-json', lambda: b'{"lang.name": "XX",', True),
    ('not-object', lambda: b'["x"]', True),
    ('not-utf8', lambda: '{"lang.name": "é"}'.encode('latin-1'), True),
    ('deep', lambda: b'[' * 100000, True),
    ('too-big', lambda: _raw(dict(_doc(), **{'//pad': 'x' * LP.MAX_FILE})), True),
    ('hole-missing', lambda: _with(K_HOLE, 'no hole'), False),
    ('hole-unknown', lambda: _with(K_HOLE, '[xx] ' + EN[K_HOLE] + ' {zzz}'), False),
    ('url', lambda: _with(K_PLAIN, 'see https://example.com/x'), False),
    ('www', lambda: _with(K_PLAIN, 'see www.example.com'), False),
    ('author-url', lambda: _raw(_doc(lang__author='Me https://example.com')), False),
    ('no-name', lambda: _raw(_doc(lang__name=None)), False),
    ('no-author', lambda: _raw(_doc(lang__author=None)), False),
    ('no-for', lambda: _raw(_doc(lang__for=None)), False),
    ('dup', lambda: _raw(_doc()).replace(b'"lang.name": "XX",', b'"lang.name": "XX", "lang.name": "YY",'), False),
]


@pytest.mark.parametrize('why,make,app', CASES, ids=[c[0] for c in CASES])
def test_each_rule_fails(why, make, app):
    """決まりごとに 1 つずつ落ちる（アプリが捨てる物と、アプリは読むが受け付けない物）。理由は 1 行で日本語も添える"""
    raw = make()
    r = _check(raw)
    assert not r.ok
    assert _app_drops(raw) == app
    for key, e, j in r.errors:
        assert '\n' not in e and j


def test_passing_means_app_drops_nothing():
    """通した物はアプリが 1 つも捨てない（アプリが捨てる物は必ず落とす）"""
    for raw in [make() for _, make, _ in CASES] + [_raw(_doc()), _with(K_PLAIN, '')]:
        if _check(raw).ok:
            assert not _app_drops(raw)
        if _app_drops(raw):
            assert not _check(raw).ok


def test_names_and_codes():
    """ja（日本語はコードの文）・template.*・形の違う名前は落ちる。大文字小文字だけ違う記号は、もうある言語があれば落ちる"""
    for name in ['ja.json', 'JA.json', 'template.ko.json', 'ko.txt', 'a b.json']:
        assert not _check(_raw(_doc()), name=name).ok, name
    assert not _check(_raw(_doc()), name='XX.json', known=['xx']).ok
    assert _check(_raw(_doc()), name='xx.json', known=['xx']).ok


def test_notes_and_allowances():
    """アプリに無いキーは注意だけ・元の文にある URL はよい・空の値は訳していない（数えない）"""
    r = _check(_raw(dict(_doc(), **{'no.such.key': 'x'})))
    assert r.ok and r.notes
    ku = next((k for k in sorted(EN) if PC.urls(EN[k])), None)
    if ku:
        assert _check(_with(ku, 'xx ' + EN[ku])).ok
    r = _check(_with(K_PLAIN, ''))
    assert r.ok and r.translated == len(EN) - 1


def test_new_language_minimum():
    """新しい言語は NEW_MIN% 以上（境目）・更新は割合を問わない"""
    keys = sorted(EN)
    need = -(-PC.NEW_MIN * len(keys) // 100)    # 切り上げ
    ok = _doc()
    for k in keys[need:]:
        ok[k] = ''
    assert _check(_raw(ok)).ok
    ng = dict(ok)
    ng[keys[need - 1]] = ''
    r = _check(_raw(ng))
    assert not r.ok and r.translated == need - 1
    assert _check(_raw(ng), mode='update').ok


# ---- git（--base・--changed） ----

TR = (ROOT / 'TRANSLATORS.md').read_text(encoding='utf-8').replace('\r\n', '\n')    # 今の TRANSLATORS.md
ROW_XX = '| XX | `xx` | Tester |\n'


def git(repo, *args, input=None):
    p = subprocess.run(['git', '-C', str(repo), '-c', 'core.quotepath=false', *args], capture_output=True, input=input, check=True)
    return p.stdout.decode('utf-8').strip()


def write(repo, rel, data):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))


def commit(repo, msg='c'):
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', msg)


def entry(repo, path, mode, sha):
    """木に mode を決めて置く（シンボリックリンク・サブモジュール・実行の権限のファイル）"""
    git(repo, 'update-index', '--add', '--cacheinfo', '%s,%s,%s' % (mode, sha, path))
    git(repo, 'commit', '-q', '-m', 'entry')


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / 'repo'
    r.mkdir()
    git(r, 'init', '-q', '-b', 'master')
    git(r, 'config', 'user.name', 'dev')
    git(r, 'config', 'user.email', 'dev@localhost')
    git(r, 'config', 'core.autocrlf', 'false')
    write(r, 'README.md', 'x\n')
    write(r, 'TRANSLATORS.md', TR)
    write(r, 'tools/i18n/checked/en.json', '{}\n')
    commit(r, 'a')
    monkeypatch.chdir(r)    # 道具の git は今のフォルダのリポジトリを見る（GitHub Actions と同じ）
    return r


def _main(capsys, *args):
    rc = PC.main(['--src', str(ROOT), *args])
    return rc, capsys.readouterr().out


def _low():
    d = _doc()
    for k in sorted(EN)[len(EN) // 2:]:
        d[k] = ''
    return _raw(d)


def test_base_decides_update(repo, capsys):
    """--base: その版に同じパックがあれば更新（割合を問わない）・無ければ新しい言語"""
    write(repo, 'web/lang/xx.json', _low())
    assert _main(capsys, '--base', 'HEAD', 'web/lang/xx.json')[0] == 1
    commit(repo, 'b')
    assert _main(capsys, '--base', 'HEAD', 'web/lang/xx.json')[0] == 0
    assert _main(capsys, '--update', 'web/lang/xx.json')[0] == 0
    assert _main(capsys, 'web/lang/xx.json')[0] == 1                      # 既定は新しい言語


def test_changed_only_allowed_files(repo, capsys):
    """--changed: 変えてよいのは web/lang/<記号>.json と TRANSLATORS.md だけ（web/lang/ の下のフォルダ・ほかのファイル・消すのは不可）・変わったパックも確かめる"""
    write(repo, 'web/lang/xx.json', _raw(_doc()))
    write(repo, 'TRANSLATORS.md', TR + ROW_XX)
    commit(repo, 'b')
    rc, out = _main(capsys, '--changed', 'HEAD~1', '--base', 'HEAD~1')
    assert rc == 0 and 'OK' in out, out
    for bad in ('README.md', 'tools/i18n/checked/en.json', 'web/lang/sub/xx.json', 'web/lang/template.xx.json',
                'core/langpack.py', '.github/workflows/langpack.yml', 'web/js/x.js'):
        write(repo, bad, 'y\n')
        commit(repo, 'c')
        rc, out = _main(capsys, '--changed', 'HEAD~1')
        assert rc == 1 and bad in out, (bad, out)
    git(repo, 'rm', '-q', 'README.md')
    commit(repo, 'd')
    assert _main(capsys, '--changed', 'HEAD~1')[0] == 1                   # 消すのは不可
    write(repo, 'web/lang/ko.json', b'["x"]')
    commit(repo, 'e')
    assert _main(capsys, '--changed', 'HEAD~1')[0] == 1                   # 変わったパックも確かめる


def test_changed_refuses_symlink_and_submodule(repo, capsys):
    """変わったファイルがシンボリックリンク・サブモジュールなら、中身を読まずに断る（作業フォルダに良いパックがあっても）"""
    write(repo, 'web/lang/xx.json', _raw(_doc()))                         # 作業フォルダには良いパック（リンクの先を読んだ時の代わり）
    target = git(repo, 'hash-object', '-w', '--stdin', input=b'../base/web/lang/en.json')
    entry(repo, 'web/lang/xx.json', '120000', target)
    rc, out = _main(capsys, '--changed', 'HEAD~1', '--base', 'HEAD~1')
    assert rc == 1 and 'regular file' in out and 'translated' not in out
    entry(repo, 'web/lang/yy.json', '160000', git(repo, 'rev-parse', 'HEAD'))
    rc, out = _main(capsys, '--changed', 'HEAD~1')
    assert rc == 1 and 'regular file' in out
    entry(repo, 'TRANSLATORS.md', '120000', target)
    assert _main(capsys, '--changed', 'HEAD~1')[0] == 1


def test_changed_reads_pack_from_git_tree(repo, capsys):
    """--changed のパックは作業フォルダでなく HEAD の木から読む（実行の権限 100755 のふつうのファイルはよい）"""
    good = git(repo, 'hash-object', '-w', '--stdin', input=_raw(_doc()))
    entry(repo, 'web/lang/xx.json', '100755', good)
    write(repo, 'web/lang/xx.json', b'["broken"]')                        # 作業フォルダの物は読まない
    rc, out = _main(capsys, '--changed', 'HEAD~1', '--base', 'HEAD~1')
    assert rc == 0, out


# TRANSLATORS.md: 表の行を足す・直すだけ
EN_ROW = next(x for x in TR.splitlines() if x.startswith('|') and '`en`' in x)
TR_OK = [
    ('add-row', lambda: TR + ROW_XX),
    ('add-name', lambda: TR.replace(EN_ROW, EN_ROW.rstrip(' |') + ', Alice |')),
    ('link', lambda: TR + '| XX | `xx` | [Alice](https://example.com/alice), Bob |\n'),
    ('crlf', lambda: (TR + ROW_XX).replace('\n', '\r\n')),
    ('no-final-newline', lambda: (TR + ROW_XX).rstrip('\n')),
    ('any-order', lambda: TR.replace(EN_ROW, ROW_XX.rstrip('\n') + '\n' + EN_ROW)),
]
TR_NG = [
    ('text', lambda: TR.replace('Pull Request で足してください', 'Pull Request で足してください。宣伝 https://example.com')),
    ('text-below', lambda: TR + ROW_XX + '\nsee https://example.com\n'),
    ('blank-in-table', lambda: TR + '\n' + ROW_XX),
    ('remove-row', lambda: TR.replace(EN_ROW + '\n', '')),
    ('columns', lambda: TR + '| XX | `xx` |\n'),
    ('lt', lambda: TR + '| XX | `xx` | <b>Alice</b> |\n'),
    ('image', lambda: TR + '| XX | `xx` | ![x](https://example.com/x.png) |\n'),
    ('dup-code', lambda: TR + '| English 2 | `en` | Alice |\n'),
    ('header', lambda: TR.replace('| 言語 Language |', '| Language |')),
]


def test_translators_rows():
    """TRANSLATORS.md: 表の行を足す・直すだけ通る（表の外の文・頭の 2 行・列の数・< と画像・行を消す・同じ記号の 2 行は落ちる）"""
    for why, make in TR_OK:
        assert PC.check_translators(TR, make()) == [], why
    for why, make in TR_NG:
        new = make()
        assert new != TR, why
        errs = PC.check_translators(TR, new)
        assert errs, why
        for e, j in errs:
            assert '\n' not in e and j


def test_translators_through_changed(repo, capsys):
    """--changed で TRANSLATORS.md の表の外を変えた PR は落ちる・取り込む先に無ければ見ない"""
    write(repo, 'TRANSLATORS.md', TR.replace('リンクは任意です。', 'リンクは任意です。宣伝'))
    commit(repo, 'b')
    rc, out = _main(capsys, '--changed', 'HEAD~1')
    assert rc == 1 and 'only table rows' in out, out
    git(repo, 'rm', '-q', 'TRANSLATORS.md')
    commit(repo, 'c')
    write(repo, 'TRANSLATORS.md', 'anything\n')
    commit(repo, 'd')
    assert _main(capsys, '--changed', 'HEAD~1')[0] == 0                   # 初めて足す PR は見ない


def test_output_is_safe_for_ci_logs():
    """外から来た字（キー）は 1 行で出す（改行で GitHub Actions の記録の命令を作らせない）"""
    assert not _check(_raw(dict(_doc(), **{'x\n::error::boom': 'v'}))).ok
    for bad in ('x\n::error::boom', 'x\r::error::boom', 'x ::error::boom', 'x\x85::error::boom'):
        s = PC.show(bad)
        assert all(c.isprintable() for c in s) and '\n' not in s and '\r' not in s, repr(bad)
    assert PC.show('한국어 訳') == '"한국어 訳"'


# ---- 文書と GitHub の設定 ----

def _split(md):
    """CONTRIBUTING.md → (日本語の節, English の節)"""
    ja, _, en = md.partition('\n# English')
    return ja, en


def _shape(text):
    heads = re.findall(r'^##+ ', text, re.M)
    bullets = re.findall(r'^\s*(?:-|\d+\.) ', text, re.M)
    return len(heads), len(bullets)


def test_contributing_ja_en_match():
    """CONTRIBUTING.md の日本語と English の節がそろっている（見出し・箇条書きの数・割合の数・変えてよいファイル・道具の名前・上限の数）"""
    ja, en = _split((ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8'))
    assert en
    assert _shape(ja) == _shape(en)
    for part in (ja, en):
        assert f'{PC.NEW_MIN}%' in part
        assert 'TRANSLATORS.md' in part and 'web/lang/<' in part and 'packcheck.py' in part
        assert f'{LP.MAX_VALUE}' in part and f'{LP.MAX_FILE // (1024 * 1024)}' in part and f'{LP.MAX_KEY}' in part
    tpl = (ROOT / '.github' / 'pull_request_template.md').read_text(encoding='utf-8')
    assert f'{PC.NEW_MIN}%' in tpl and 'CONTRIBUTING.md' in tpl and 'web/lang/<' in tpl


def test_docs_point_to_contributing():
    """訳す人向けの説明書（日英）と README（日英）から CONTRIBUTING.md・TRANSLATORS.md へ案内する・説明書の日英の見出しの数が同じ"""
    for f in ('docs/language-packs.md', 'docs/language-packs.en.md', 'README.md', 'README.en.md'):
        assert 'CONTRIBUTING.md' in (ROOT / f).read_text(encoding='utf-8'), f
    for f in ('README.md', 'README.en.md'):
        s = (ROOT / f).read_text(encoding='utf-8')
        assert 'TRANSLATORS.md' in s and 'language-packs' in s, f
    a, b = ((ROOT / f).read_text(encoding='utf-8') for f in ('docs/language-packs.md', 'docs/language-packs.en.md'))
    assert _shape(a)[0] == _shape(b)[0]
    for s in (a, b):
        assert f'{PC.NEW_MIN}%' in s and f'{LP.MAX_VALUE}' in s and f'{LP.MAX_KEY}' in s


def test_translators_lists_bundled_languages():
    """TRANSLATORS.md に同梱の言語の行（記号）があり、English の訳した人は web/lang/en.json の lang.author と同じ"""
    s = (ROOT / 'TRANSLATORS.md').read_text(encoding='utf-8')
    rows = [r for r in s.splitlines() if r.startswith('|') and '`' in r]
    codes = {re.search(r'`([^`]+)`', r).group(1): r for r in rows}
    assert 'ja' in codes
    for f in (ROOT / 'web' / 'lang').glob('*.json'):
        assert PC.code_of(f.name) in codes, f.name
    author = LP.parse((ROOT / 'web' / 'lang' / 'en.json').read_bytes())['meta']['lang.author']
    assert author in codes['en']


def test_workflow_is_locked_down():
    """GitHub Actions: pull_request だけ・読むだけの権限・外の Action を使わない・外から来た字を ${{ }} でシェルに埋め込まない・取り込む先の道具を使う・
    見るフォルダは同梱の訳の置き場"""
    s = (ROOT / '.github' / 'workflows' / 'langpack.yml').read_text(encoding='utf-8')
    s = '\n'.join(x for x in s.splitlines() if not x.lstrip().startswith('#'))    # 注釈の外だけ
    assert 'pull_request_target' not in s
    assert re.search(r'^\s+pull_request:', s, re.M)
    assert re.search(r'^permissions:\s*\n\s+contents: read\s*$', s, re.M)
    assert 'uses:' not in s and 'secrets.' not in s and '${{' not in s
    assert '../base/tools/i18n/packcheck.py --changed HEAD^1' in s
    assert f"'{PC.PACK_DIR}/**'" in s and "'TRANSLATORS.md'" in s
