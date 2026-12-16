"""Check language packs (web/lang/<code>.json) for blnext. 言語パックを確かめる道具（訳の Pull Request の自動の確かめ・多言語の段 2・2026-12-13。
決まりは CONTRIBUTING.md、仕組みは docs/開発メモ/画面の共通.md の「表示言語と言語パック」の「訳の PR の受け付け（packcheck）」）。
NLM・ANP の tools/i18n/packcheck.py を blnext に合わせて写した。

訳す人が読むので、出す字は英語（後ろに日本語を添える）。落ちた時はファイル・キー・理由を 1 行ずつ。終わりの値は通れば 0・落ちれば 1・使い方の誤りは 2。

  python tools/i18n/packcheck.py web/lang/ko.json [...]          新しい言語として確かめる（訳した割合 NEW_MIN% 以上）
  python tools/i18n/packcheck.py --update web/lang/ko.json       もうある言語の更新として確かめる（割合を問わない）
  python tools/i18n/packcheck.py --base <ref> web/lang/ko.json   その ref に同じ名前のパックがあれば更新・無ければ新しい言語
  python tools/i18n/packcheck.py --changed <ref> [--base <ref>]
      その ref から HEAD までに変わったファイルが、訳の PR で変えてよい物（web/lang/<記号>.json・TRANSLATORS.md）だけかも見て、
      変わったパックを確かめる（GitHub Actions の .github/workflows/langpack.yml）。この時は、変わったファイルが HEAD の木で
      ふつうのファイル（mode 100644・100755）か（シンボリックリンク・サブモジュール・フォルダは中身を読まずに断る）・パックは作業フォルダでなく git の木から読む・
      TRANSLATORS.md は表の行を足す・直すだけか（check_translators・ref に無ければ見ない）も見る。web/lang/ の下のフォルダの物は変えさせない
  --src <フォルダ>  元の文（コードの日本語＝web/js・web/index.html と web/lang/en.json）を読むリポジトリ（既定はこの道具のあるリポジトリ）

見る事: アプリがパックを読む決まり（この道具のあるリポジトリの core/langpack.py の check_name・parse と上限の値＝アプリと同じ答え）で
アプリが捨てる値は、ここでは落とす（通したパックは parse が 1 つも捨てない）。ほかに: 同じキーが 2 回・lang.name・lang.author・lang.for が無い
（en.json は lang.for 不要）・穴 {name} の集まりが元の文（日本語か英語）と違う・元の文に無い URL・lang.* の URL・新しい言語で NEW_MIN% 未満・
ja.json（日本語はコードの文）・template.*・大文字小文字だけ違う記号。アプリに無いキーは注意だけ（en.json では落とす・en.json は全部のキーが要る）。
blnext には ja.json が無いので、日本語の元の文はコードから core/i18n_keys.py が拾う（アプリのひな形と同じ）。「全部」の数は en.json のキーの数
（アプリの言語パックの一覧の「訳した数／全部」と同じ）。
標準の部品だけ（GitHub の実行環境で pip を使わない）。GitHub の python3（3.12 ほど）で動くように、新しい書き方を使わない（読む core の 2 つも）。
"""
import argparse
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACK_DIR = 'web/lang'            # 同梱の訳の置き場（リポジトリの頭から）

if sys.platform == 'win32':
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding='utf-8')
        except Exception:   # noqa: BLE001
            pass


def _load(name, path):
    """名前を変えて読む（ほかの物とぶつけない・標準の部品だけ）"""
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


LP = _load('bln_packcheck_langpack', ROOT / 'core' / 'langpack.py')    # アプリがパックを読む決まり（取り込む先の物）
IK = _load('bln_packcheck_i18n_keys', ROOT / 'core' / 'i18n_keys.py')  # コードからキーと日本語を拾う・穴の決まり

# 受け付けの決まり（CONTRIBUTING.md と同じ数・tests/unit/test_packcheck.py が文書の数と同じかを見張る）
NEW_MIN = 80                     # 新しい言語は画面の文の NEW_MIN% 以上を訳してから（もうある言語の更新は割合を問わない）
ALLOWED_FILES = ('TRANSLATORS.md',)   # web/lang/<記号>.json のほかに、訳の PR で変えてよいファイル
URL_RE = re.compile(r'(?:https?://|www\.)[^\s"\'<>()（）「」『』、。，,]+', re.I)
WHY = {   # langpack.parse の捨てる訳 → (英語, 日本語)
    'key': ('invalid key (use the keys of the template as they are: letters, digits, ".", "_" and "-" only, up to %d characters)'
            % LP.MAX_KEY, 'キーの形が違う（ひな形のキーのまま）'),
    'type': ('the value must be a string ("...")', '値は文字列'),
    'lt': ('the character "<" cannot be used (the app drops such values); use ( ) or other brackets', '「<」は使えない（アプリが捨てる）'),
    'long': ('the value is longer than %d characters' % LP.MAX_VALUE, '値が %d 字より長い' % LP.MAX_VALUE),
    'char': ('control characters (other than line breaks and tabs) cannot be used', '改行・タブ以外の制御文字は使えない'),
}


def show(s, n=60):
    """外から来た字を 1 行で安全に出す（改行・制御の字は \\n 等に＝GitHub Actions の記録の命令にならない）"""
    s = json.dumps(str(s)[:n], ensure_ascii=False)      # 制御の字は JSON が \n 等にする・ほかの言語の字は読めるまま
    return ''.join(c if c.isprintable() else '\\u%04x' % ord(c) for c in s)   # 行の区切り（U+2028 等）・見えない字も


def code_of(name):
    """'ko.json' → 'ko'（langpack.check_name と同じ）か None"""
    return LP.check_name(name)


def urls(s):
    return [u.rstrip('.,;:!?') for u in URL_RE.findall(s)]


class Result:
    def __init__(self, name):
        self.name = name
        self.errors = []      # (キー, 英語, 日本語)
        self.notes = []
        self.translated = 0
        self.total = 0
        self.mode = None

    def err(self, key, en, ja):
        self.errors.append((key, en, ja))

    @property
    def ok(self):
        return not self.errors


def check_pack(name, raw, ja, en, mode='new', known=()):
    """パック 1 つ → Result。name＝ファイルの名前・raw＝バイト列・ja＝コードの日本語（キー → 文）・en＝同梱の英語（キー → 文・予約のキーを除く）・
    mode＝'new'（新しい言語）・'update'（もうある言語）・'en' は名前で決まる・known＝もうある言語の記号（大文字小文字だけ違う物を断る）"""
    r = Result(name)
    code = code_of(name)
    if name.lower().startswith('template.'):
        r.err(None, 'this is a template file: translate it, then rename it to <code>.json (e.g. ko.json)',
              'ひな形のファイル（訳したら <記号>.json に名前を変える）')
        return r
    if code is None:
        r.err(None, 'the file name must be <code>.json, where <code> uses only A-Z a-z 0-9 - _ (up to 32 characters), e.g. ko.json, zh-Hant.json',
              'ファイルの名前は <記号>.json（記号は英数字と - _ の 32 字まで）')
        return r
    if code.lower() == 'ja':
        r.err(None, 'Japanese is the language the app is developed in, and the Japanese text is written in the app\'s code by the author '
                    '(there is no web/lang/ja.json): do not add it (report mistakes in the Japanese text as an Issue)',
              '日本語は開発の元の言語で、日本語の文はコードの中（web/lang/ja.json は無い）。足さない（日本語の誤りは Issue へ）')
        return r
    same = [k for k in known if k.lower() == code.lower() and k != code]
    if same:
        r.err(None, 'a language with the code %s already exists (codes must not differ only in upper/lower case)' % show(same[0]),
              '大文字・小文字だけ違う記号の言語がもうある')
        return r
    r.mode = 'en' if code == 'en' else mode
    mb = LP.MAX_FILE // (1024 * 1024)
    if len(raw) > LP.MAX_FILE:
        r.err(None, 'the file is larger than %d MB' % mb, 'ファイルが %dMB より大きい' % mb)
        return r
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        r.err(None, 'the file is not UTF-8 text', 'UTF-8 の文字でない')
        return r
    dup = []

    def pairs(items):
        seen = {}
        for k, v in items:
            if k in seen:
                dup.append(k)
            seen[k] = v
        return seen

    try:
        d = json.loads(text, object_pairs_hook=pairs)
    except RecursionError:
        r.err(None, 'not valid JSON (nested too deeply)', 'JSON として読めない（入れ子が深すぎる）')
        return r
    except ValueError as e:
        r.err(None, 'not valid JSON (%s)' % show(e, 120), 'JSON として読めない')
        return r
    if not isinstance(d, dict):
        r.err(None, 'the file must be one JSON object {"key": "text", ...}', '中身は 1 つの JSON のオブジェクト')
        return r
    for k in sorted(set(dup)):
        if not k.startswith(LP.NOTE):
            r.err(k, 'the same key appears more than once (only the last one would be used)', '同じキーが 2 回以上ある')
    pk = LP.parse(raw)                                 # アプリと同じ読み方（捨てる値は全部落とす）
    if pk['error']:
        r.err(None, 'the app cannot read this file (%s)' % pk['error'], 'アプリが読めない')
        return r
    for k, why in pk['problems']:
        en_, ja_ = WHY.get(why, ('the app drops this value (%s)' % why, 'アプリが捨てる'))
        r.err(k, en_, ja_)
    vals, meta = pk['values'], pk['meta']
    need = ('lang.name', 'lang.author') if r.mode == 'en' else LP.RESERVED
    for k in need:
        if not meta.get(k):
            r.err(k, {'lang.name': 'missing: the name of the language, written in that language (e.g. "한국어")',
                      'lang.author': 'missing: the translator name(s) shown in the app (e.g. "Alice, Bob"); put links in TRANSLATORS.md',
                      'lang.for': 'missing: the app version you translated for (e.g. "v2.0.0")'}[k],
                  {'lang.name': '言語の名前が無い', 'lang.author': '作者が無い', 'lang.for': '合わせた版が無い'}[k])
    for k, v in meta.items():
        if urls(v):
            r.err(k, 'URLs cannot be used here (put your link in TRANSLATORS.md)', 'ここに URL は書けない（リンクは TRANSLATORS.md へ）')
    unknown = []
    for k, v in sorted(vals.items()):
        ref = en.get(k) or ''
        src = ja.get(k)
        if src is None and not ref:
            unknown.append(k)
            continue
        if src is None:
            src = ref
        got = IK.holes(v)
        if got != IK.holes(src) and not (ref and got == IK.holes(ref)):
            want = IK.holes(src)
            part = []
            miss, extra = sorted(want - got), sorted(got - want)
            if miss:
                part.append('missing ' + ' '.join('{%s}' % h for h in miss))
            if extra:
                part.append('unknown ' + ' '.join('{%s}' % h for h in extra))
            r.err(k, 'placeholders differ from the original: ' + ', '.join(part) + ' (keep every {name} as it is)',
                  '穴 {name} が元の文と違う')
        low = (src + '\n' + ref).lower()
        for u in urls(v):
            if u.lower() not in low:
                r.err(k, 'a URL that is not in the original text: %s' % show(u, 80), '元の文に無い URL')
    catalog = set(en)                                  # アプリの「全部」＝同梱の en.json のキー（core/langpack.py の catalog）
    r.total = len(catalog)
    r.translated = sum(1 for k in vals if k in catalog)
    if unknown:
        if r.mode == 'en':
            r.err(None, '%d key(s) not used by the app: ' % len(unknown) + ', '.join(show(k) for k in unknown[:10]),
                  'アプリに無いキー（en.json では不可）')
        else:
            r.notes.append('note: %d key(s) not used by the app are ignored: ' % len(unknown) + ', '.join(show(k) for k in unknown[:10])
                           + (' ...' if len(unknown) > 10 else '') + ' (アプリに無いキー・使われない)')
    if r.mode == 'en':
        required = catalog | {k for k, v in ja.items() if IK.JA_RE.search(v)}
        miss = sorted(k for k in required if not vals.get(k))
        if miss:
            r.err(None, '%d key(s) are not translated (web/lang/en.json needs every key): ' % len(miss) + ', '.join(show(k) for k in miss[:10]),
                  'en.json は全部のキーが要る')
    elif r.mode == 'new' and r.total and r.translated * 100 < NEW_MIN * r.total:
        r.err(None, 'a new language needs at least %d%% of the texts translated: now %d/%d (%d%%)'
              % (NEW_MIN, r.translated, r.total, r.translated * 100 // r.total), '新しい言語は %d%% 以上を訳してから' % NEW_MIN)
    return r


# ---- git ----

def git(*args, cwd=None):
    p = subprocess.run(['git', '-c', 'core.quotepath=false', *args], capture_output=True, cwd=cwd)
    return p.returncode, p.stdout


def in_ref(ref, path, cwd=None):
    return git('cat-file', '-e', '%s:%s' % (ref, path), cwd=cwd)[0] == 0


def codes_in(ref, cwd=None):
    rc, out = git('ls-tree', '--name-only', '-z', ref, '--', PACK_DIR + '/', cwd=cwd)
    if rc:
        return []
    return [c for c in (code_of(Path(p.decode('utf-8', 'replace')).name) for p in out.split(b'\0') if p) if c]


def changed(ref, cwd=None):
    """ref から HEAD までに変わったファイル → [(状態, 場所)]（場所はリポジトリの頭から）"""
    rc, out = git('diff', '--name-status', '--no-renames', '-z', ref, 'HEAD', cwd=cwd)
    if rc:
        raise SystemExit('git diff %s HEAD failed (git の差分が取れない)' % ref)
    parts = [p.decode('utf-8', 'replace') for p in out.split(b'\0')]
    return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2) if parts[i]]


def allowed(path):
    """訳の PR で変えてよいファイルか（web/lang/<記号>.json・TRANSLATORS.md。web/lang/ の下のフォルダの物は不可）"""
    if path in ALLOWED_FILES:
        return True
    p = path.split('/')
    return len(p) == 3 and '/'.join(p[:2]) == PACK_DIR and code_of(p[2]) is not None


REGULAR = ('100644', '100755')    # ふつうのファイル（git の blob）。120000＝シンボリックリンク・160000＝サブモジュール・040000＝フォルダは断る


def tree_entry(ref, path, cwd=None):
    """ref の木の中の path → (mode, 種類, sha) か None"""
    rc, out = git('--literal-pathspecs', 'ls-tree', '-z', ref, '--', path, cwd=cwd)
    if rc:
        return None
    for ent in out.split(b'\0'):
        meta, _, name = ent.partition(b'\t')
        if name.decode('utf-8', 'replace') == path:
            mode, typ, sha = meta.decode('ascii', 'replace').split()
            return mode, typ, sha
    return None


def blob(spec, cwd=None):
    """git の blob（'<sha>' か '<ref>:<場所>'）のバイト列か None"""
    rc, out = git('cat-file', 'blob', spec, cwd=cwd)
    return None if rc else out


# ---- TRANSLATORS.md（表の行を足す・直すだけ・持ち主は説明の文を読めない＝機械的に見る） ----

def _lines(text):
    lines = text.replace('\r\n', '\n').split('\n')     # 行の終わりの CRLF／LF の違いは見ない
    if lines and lines[-1] == '':
        lines.pop()                                    # 最後の改行の有る無しも
    return lines


def _cells(row):
    inner = row.strip()
    inner = inner[1:] if inner.startswith('|') else inner
    inner = inner[:-1] if inner.endswith('|') and not inner.endswith('\\|') else inner
    return [c.strip() for c in re.split(r'(?<!\\)\|', inner)]


def _shape(lines):
    """表の行（| で始まる行）の続きを 1 つの印にまとめた並び（表の外の行はそのまま）"""
    out = []
    for x in lines:
        if x.startswith('|'):
            if not out or out[-1] is not None:
                out.append(None)
        else:
            out.append(x)
    return out


def _code(row):
    c = _cells(row)
    return c[1].strip('`').strip() if len(c) > 1 else ''


def check_translators(old, new):
    """TRANSLATORS.md の直し（old＝取り込む先・new＝PR）→ [(英語, 日本語)]（空なら通る）"""
    errs = []
    a, b = _lines(old), _lines(new)
    sa, sb = _shape(a), _shape(b)
    if sa != sb:
        i = next((k for k, (x, y) in enumerate(zip(sa, sb)) if x != y), min(len(sa), len(sb)))
        near = sb[i] if i < len(sb) and sb[i] is not None else (sa[i] if i < len(sa) and sa[i] is not None else '')
        errs.append(('only table rows may be added or changed: keep the text outside the table exactly as it is'
                     + (' (near %s)' % show(near, 80) if near else ''),
                     '変えてよいのは表の行だけ（表の外の文は 1 字も変えない）'))
        return errs
    ta = [x for x in a if x.startswith('|')]
    tb = [x for x in b if x.startswith('|')]
    if not ta:
        return errs
    if tb[:2] != ta[:2]:
        errs.append(('the first two lines of the table (the header and |---|) must stay as they are', '表の頭の 2 行（見出しと |---|）は変えない'))
        return errs
    cols = len(_cells(ta[0]))
    seen = {}
    for n, row in enumerate(tb[2:], 1):
        if len(_cells(row)) != cols:
            errs.append(('table row %d must have %d columns like the header: %s' % (n, cols, show(row, 80)), '表の %d 行目の列の数が見出しと違う' % n))
        if '<' in row:
            errs.append(('table row %d: the character "<" cannot be used: %s' % (n, show(row, 80)), '表の %d 行目に「<」は使えない' % n))
        if '![' in row:
            errs.append(('table row %d: images cannot be used: %s' % (n, show(row, 80)), '表の %d 行目に画像は使えない' % n))
        c = _code(row)
        if c and c in seen:
            errs.append(('two rows for the same language code %s: add your name to the existing row instead' % show(c),
                         '同じ記号の行が 2 つある（もうある行に名前を足す）'))
        seen.setdefault(c, n)
    gone = sorted({_code(r) for r in ta[2:]} - set(seen) - {''})
    if gone:
        errs.append(('rows must not be removed: ' + ', '.join(show(c) for c in gone), '行を消さない'))
    return errs


def read_src(src):
    """元の文 (日本語, 英語)。日本語はコードから拾った {キー: 文}（core/i18n_keys.py）、英語は web/lang/en.json のアプリの読み方（langpack.parse）の値
    ＝空の値・予約のキー・注釈を除く"""
    src = Path(src)
    try:
        got = IK.collect(str(src / 'web'))
    except (OSError, ValueError) as e:
        raise SystemExit('cannot read the original texts: web/js (%s) (元の文が読めない)' % show(e, 120))
    ja = {k: v for k, v in got['keys'].items() if isinstance(v, str) and v}
    try:
        pk = LP.parse((src / PACK_DIR / 'en.json').read_bytes())
    except OSError:
        pk = {'error': 'unreadable'}
    if pk['error']:
        raise SystemExit('cannot read the original texts: %s/en.json (元の文が読めない)' % PACK_DIR)
    return ja, dict(pk['values'])


def main(argv=None):
    ap = argparse.ArgumentParser(description='Check blnext language packs (web/lang/<code>.json). 言語パックを確かめる')
    ap.add_argument('files', nargs='*', help='language pack files (web/lang/<code>.json)')
    ap.add_argument('--base', metavar='REF', help='git ref: if it has the same pack, check it as an update (no minimum)')
    ap.add_argument('--update', action='store_true', help='check as an update of an existing language (no minimum)')
    ap.add_argument('--changed', metavar='REF', help='git ref: also check that only web/lang/<code>.json and TRANSLATORS.md changed since REF')
    ap.add_argument('--src', metavar='DIR', help='repository to read the original texts (web/js, web/lang/en.json) from (default: this tool\'s repository)')
    a = ap.parse_args(argv)
    ja, en = read_src(Path(a.src) if a.src else ROOT)
    fails = 0
    files = list(a.files)
    blobs = {}    # --changed で見つけたパック → HEAD の木の blob（作業フォルダのファイルでなく git の木から読む）
    if a.changed:
        ch = changed(a.changed)
        print('Changed files since %s: %d (変わったファイル)' % (a.changed, len(ch)))
        for st, p in ch:
            print('  %s %s' % (st, show(p, 200)))
            if st.startswith('D'):
                fails += 1
                print('FAIL %s: deleting files is not accepted in a translation pull request (訳の PR でファイルを消さない)' % show(p, 200))
                continue
            if not allowed(p):
                fails += 1
                print('FAIL %s: a translation pull request may change only %s/<code>.json and TRANSLATORS.md '
                      '(see CONTRIBUTING.md) (訳の PR で変えてよいのは %s/<記号>.json と TRANSLATORS.md だけ)' % (show(p, 200), PACK_DIR, PACK_DIR))
                continue
            ent = tree_entry('HEAD', p)
            if ent is None or ent[0] not in REGULAR or ent[1] != 'blob':
                fails += 1         # 中身は読まない（リンクの先・サブモジュールを読んで通さない）
                print('FAIL %s: must be a regular file (not a symbolic link, submodule or folder) '
                      '(ふつうのファイルにする・シンボリックリンク・サブモジュール・フォルダは不可)' % show(p, 200))
                continue
            if p in ALLOWED_FILES:
                old = blob('%s:%s' % (a.changed, p))
                if old is None:
                    print('     %s: new file, the table check is skipped (取り込む先に無い＝表の確かめはしない)' % show(p, 200))
                    continue
                errs = check_translators(old.decode('utf-8', 'replace'), (blob(ent[2]) or b'').decode('utf-8', 'replace'))
                for e, j in errs:
                    print('FAIL %s: %s (%s)' % (show(p, 200), e, j))
                fails += len(errs)
                if not errs:
                    print('OK  %s: only table rows were added or changed (表の行だけを足した・直した)' % show(p, 200))
            elif p not in files:
                files.append(p)
                blobs[p] = ent[2]
    if not files and not a.changed:
        ap.print_usage()
        return 2
    known = codes_in(a.base) if a.base else []
    for f in files:
        path = Path(f)
        name = path.name
        try:
            raw = blob(blobs[f]) if f in blobs else path.read_bytes()
            if raw is None:
                raise OSError(f)
        except OSError:
            fails += 1
            print('FAIL %s: cannot read the file (読めない)' % show(f, 200))
            continue
        mode = 'update' if a.update else 'new'
        if a.base:
            mode = 'update' if in_ref(a.base, '%s/%s' % (PACK_DIR, name)) else 'new'
        r = check_pack(name, raw, ja, en, mode, known=known)
        label = {'new': 'new language', 'update': 'update', 'en': 'English'}.get(r.mode, '')
        for key, e, j in r.errors:
            print('FAIL %s: ' % show(name, 80) + ('%s: ' % show(key) if key else '') + '%s (%s)' % (e, j))
        for n in r.notes:
            print('     %s: %s' % (show(name, 80), n))
        pct = ' (%d%%)' % (r.translated * 100 // r.total) if r.total else ''
        print('%s%s [%s]: translated %d/%d%s' % ('OK  ' if r.ok else 'NG  ', show(name, 80), label, r.translated, r.total, pct)
              + ('' if r.ok else ', %d problem(s)' % len(r.errors)))
        fails += len(r.errors)
    if fails:
        print('\n%d problem(s). Fix them and push again; the check runs again automatically. '
              'Rules: CONTRIBUTING.md and docs/language-packs.en.md section 3. '
              '（%d 個の問題・直して push すると自動でもう一度確かめる）' % (fails, fails))
        return 1
    print('\nAll checks passed. (全部通った)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
