"""画面の訳のキーと日本語の既定の文を、コード（web/js・web/index.html）から拾う（多言語の段 1・2026-12-13）。
仕組みとはまりどころは docs/開発メモ/画面の共通.md の「表示言語と言語パック」。標準の部品だけ（画面・pywebview に依存しない）。

blnext は日本語をコードに直書きし（t('キー','日本語')・data-i18n の要素の中身）、訳は web/lang/en.json だけに置く（ja.json は無い）。
そのため「全部のキーと日本語」はコードから拾う。使う所:
  - テスト（tests/unit/test_i18n.py）: en.json がコードのキーとちょうど合うか（足りない・余る・穴 {name} の食い違い）
  - 言語パックのひな形（core/langpack.py の template）: キーごとの注釈に日本語を書く（exe では同梱の web/ から拾う）
  - 開発の道具: python -X utf8 -m core.i18n_keys [--json 出す先] [--leaks]（--leaks＝t() を通さずに画面に出そうな日本語の文字）
  - 訳の確かめ（段 2）: tools/i18n/langcheck.py（英語の見直し）・tools/i18n/packcheck.py（訳の PR の元の文。GitHub の python3 でも動くように新しい書き方を使わない）

拾い方:
  - t('キー', '既定の文')・tf('キー', '既定の文', {…})。キーと既定の文は文字（'a' + 'b' のつなぎも可）。
  - キーを足し算で作る所（t('ps.err.' + code, ERRORS[code] || code) など）は DYNAMIC の表で、同じファイルの辞書（const ERRORS = {…}）・
    並び・呼び出しから数える。表に無い足し算のキーは unmatched に入る（テストが落とす＝キーを足し算で作る所を足したら表にも足す）。
  - index.html の data-i18n（要素の中の字）・data-i18n-t（title）・data-i18n-ph（placeholder）。
JS を字句に分ける所は、別のアプリ（ANP）の tools/i18n/langcheck.py の tokens を写した（注釈・文字・正規表現・テンプレートを見分ける）。
"""
import html.parser
import json
import os
import re
import sys

JS_CALLS = ('t', 'tf')
SKIP_FILES = ('i18n.js',)        # 訳の仕組みそのもの（t(k, def) の k は変数）
JA_RE = re.compile(r'[぀-ヿ㐀-䶿一-鿿＀-￯　-〿]')   # かな・漢字・全角の記号
HOLE_RE = re.compile(r'\{([A-Za-z0-9_]+)\}')

# キーを足し算で作る所（ファイル名, 最初の引数の字（空白は 1 つに）, 数え方）。数え方:
#   ('dict', 辞書の名前, 頭, 後ろ, 並びの何番目)   辞書 {名前: 文 か [文, …]} の名前ごとに 頭+名前+後ろ（並びの値は何番目の文）
#   ('nested', 辞書の名前, 頭)                     {項目: {値: 文}} → 頭+項目+'.'+値
#   ('rows', 並びの名前…, 頭, キーの番目, 文の番目) [[id, 文, …], …] → 頭+id（文は番目の値）
#   ('fields', 並びの名前, キーの欄, 文の欄, 後ろ)  [{i18n: キー, label: 文, tip: 文}] → 欄のキー＋後ろ
#   ('calls', 関数の名前…, 頭, キーの番目, 文の番目, 後ろ)  同じファイルの helper('k', '文') の呼び出し → 頭+k+後ろ
#   ('inline', 頭)                                 その呼び出しの 2 つ目の引数の中の辞書 {名前: 文}[x] → 頭+名前
#   ('codes', 頭, [名前…])                         サーバーが返す失敗の種類など（文はその呼び出しの既定の文）
#   ('same',)                                     同じファイルのほかの規則が数える（同じキーをもう一度使う所）
DYNAMIC = [
    ('bsdir.js', "'bs.src.' + c.source", ('dict', 'SOURCES', 'bs.src.', '', 0)),
    ('bsdir.js', "'bs.err.' + r.error", ('codes', 'bs.err.', ['not-beat-saber', 'bad-request', 'network'])),
    ('cover.js', "'cv.err.' + code", ('dict', 'ERRORS', 'cv.err.', '', 0)),
    ('cover.js', "'cv.n.' + name", ('dict', 'NAMES', 'cv.n.', '', 0)),
    ('presets.js', "'ps.err.' + code", ('dict', 'ERRORS', 'ps.err.', '', 0)),
    ('presets.js', "'ps.lv.' + id", ('dict', 'LEVEL_TEXT', 'ps.lv.', '', 0)),
    ('presets.js', "'ps.cap.' + lv.values.unplayed_pass_cap", ('dict', 'CAP_TEXT', 'ps.cap.', '', 0)),
    ('presets.js', "'ps.lv.' + id + 'Desc'", ('dict', 'LEVEL_TEXT', 'ps.lv.', 'Desc', 1)),
    ('presets.js', "'ps.dsErr.' + r.error", ('dict', 'DS_ERRORS', 'ps.dsErr.', '', 0)),
    ('presets.js', "'ps.arErr.' + code", ('dict', 'ARCHIVE_ERRORS', 'ps.arErr.', '', 0)),
    ('presets.js', "'mode.' + m", ('dict', 'MODE_NAMES', 'mode.', '', 0)),
    ('refresh.js', "'ref.err.' + code", ('dict', 'ERRORS', 'ref.err.', '', 0)),
    ('refresh.js', "'ref.ph.' + p.phase", ('dict', 'PHASES', 'ref.ph.', '', 0)),
    ('scale.js', "'scale.' + v", ('inline', 'scale.')),
    ('setup.js', "'setup.err.' + code", ('dict', 'ERRORS', 'setup.err.', '', 0)),
    ('setup.js', "'setup.aim.' + s.level", ('dict', 'AIMS', 'setup.aim.', '', 0)),
    ('sssetup.js', "'ssSetup.err.' + code", ('dict', 'ERRORS', 'ssSetup.err.', '', 0)),
    ('update.js', "'upd.err.' + r.error", ('dict', 'ERR', 'upd.err.', '', 0)),
    ('guide.js', "'guide.' + key", ('calls', ('p', 'li', 'term'), 'guide.', 0, -1, '')),
    ('guide.js', "'guide.' + key + 'Name'", ('calls', ('term',), 'guide.', 0, 1, 'Name')),
    ('guide.js', "'guide.s.' + id", ('rows', ('SECTIONS',), 'guide.s.', 0, 1)),
    ('guide.js', "'guide.go.' + name", ('inline', 'guide.go.')),
    ('home.js', "'mode.' + x.mode", ('dict', 'MODE_NAMES', 'mode.', '', 0)),
    ('home.js', "'home.rev.' + k", ('dict', 'REVIEW', 'home.rev.', '', 0)),
    ('practicelists.js', "'pr.err.' + code", ('dict', 'ERRORS', 'pr.err.', '', 0)),
    ('practicelists.js', "'pr.pick.' + id", ('dict', 'PICK_NAMES', 'pr.pick.', '', 0)),
    ('practicecollect.js', "'pi.why.' + k", ('dict', 'WHY', 'pi.why.', '', 0)),
    ('practicecollect.js', "'pi.un.' + k", ('dict', 'UNRANKED', 'pi.un.', '', 0)),
    ('practice.js', "'pr.mark.' + x.mark", ('dict', 'MARKS', 'pr.mark.', '', 1)),
    ('practice.js', "'pr.markTip.' + x.mark", ('dict', 'MARKS', 'pr.markTip.', '', 2)),
    ('practice.js', "'pr.why.' + why", ('dict', 'WHY', 'pr.why.', '', 0)),
    ('practice.js', "'pr.whyTip.' + why", ('dict', 'WHY', 'pr.whyTip.', '', 1)),
    ('practice.js', "'pr.pickDesc.' + k", ('dict', 'PICK_DESC', 'pr.pickDesc.', '', 0)),
    ('practice.js', "'pr.diffs.' + k", ('dict', 'DIFFS', 'pr.diffs.', '', 0)),
    ('practice.js', "'pr.diffsDesc.' + k", ('dict', 'DIFFS', 'pr.diffsDesc.', '', 1)),
    ('recommend.js', "'rec.exErr.' + code", ('dict', 'EXPORT_ERR', 'rec.exErr.', '', 0)),
    ('recommend.js', "'rec.method.' + e.method", ('dict', 'METHOD', 'rec.method.', '', 0)),
    ('recommend.js', 'tipKey', ('rows', ('BADGE',), '', 2, 3)),
    ('recommend.js', 'key', ('rows', ('BADGE',), '', 0, 1)),
    ('recommend.js', 'c.i18n', ('fields', 'COLS', 'i18n', 'label', '')),
    ('recommend.js', "c.i18n + 'Tip'", ('fields', 'COLS', 'i18n', 'tip', 'Tip')),
    ('recommend.js', "'rec.group.' + g", ('dict', 'GROUP_NAMES', 'rec.group.', '', 0)),
    ('recommend.js', "'rec.tag.' + x", ('dict', 'STYLE_TAGS', 'rec.tag.', '', 0)),
    ('recommend.js', "'rec.feat.' + k", ('dict', 'FEAT_NAMES', 'rec.feat.', '', 0)),
    ('recommend.js', "'rec.openErr.' + r.error", ('dict', 'OPEN_ERR', 'rec.openErr.', '', 0)),
    ('recommend.js', "'rec.end.' + x.end", ('dict', 'END', 'rec.end.', '', 0)),
    ('recommend.js', "'rec.flag.' + f", ('dict', 'FLAGS', 'rec.flag.', '', 0)),
    ('recommend.js', "'mode.' + m", ('dict', 'MODE_NAMES', 'mode.', '', 0)),
    ('settings.js', "'set.err.' + code", ('dict', 'ERRORS', 'set.err.', '', 0)),
    ('settings.js', "'set.g.' + gid", ('rows', ('COMMON_GROUPS', 'PRESET_GROUPS'), 'set.g.', 0, 1)),
    ('settings.js', "'set.k.' + k", ('dict', 'LABELS', 'set.k.', '', 0)),
    ('settings.js', "'set.k.' + key", ('dict', 'LABELS', 'set.k.', '', 0)),
    ('settings.js', "'set.d.' + key", ('dict', 'DESCS', 'set.d.', '', 0)),
    ('settings.js', "'set.u.' + key", ('dict', 'UNITS', 'set.u.', '', 0)),
    ('settings.js', "'set.c.' + key + '.' + v", ('nested', 'CHOICES', 'set.c.')),
    ('settings.js', "'set.ssErr.' + r.error", ('dict', 'SS_FIND_ERR', 'set.ssErr.', '', 0)),
    ('replays.js', "'rp.err.' + r.error", ('dict', 'ERR', 'rp.err.', '', 0)),
    ('langpack.js', "'lp.err.' + code", ('dict', 'ERR', 'lp.err.', '', 0)),
]


# ---- JS を字句に分ける（ANP の tools/i18n/langcheck.py の tokens を写した） ----

PUNCT_BEFORE_REGEX = set('(,=:[!&|?{};+-*%~^<>') | {None}
KEYWORDS_BEFORE_REGEX = {'return', 'typeof', 'case', 'do', 'else', 'in', 'of', 'new', 'delete', 'void', 'throw', 'yield', 'await'}
ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', 'b': '\b', 'f': '\f', 'v': '\v', '0': '\0'}


def _string(s, i, q):
    """s[i] が引用符 q → (値, 終わりの次)"""
    out, i = [], i + 1
    while i < len(s):
        c = s[i]
        if c == '\\':
            n = s[i + 1]
            if n == 'u':
                if s[i + 2] == '{':
                    j = s.index('}', i)
                    out.append(chr(int(s[i + 3:j], 16)))
                    i = j + 1
                else:
                    out.append(chr(int(s[i + 2:i + 6], 16)))
                    i += 6
                continue
            if n == 'x':
                out.append(chr(int(s[i + 2:i + 4], 16)))
                i += 4
                continue
            if n in '\r\n':   # 行の続き
                i += 2 + (n == '\r' and s[i + 2:i + 3] == '\n')
                continue
            out.append(ESCAPES.get(n, n))
            i += 2
            continue
        if c == q:
            return ''.join(out), i + 1
        out.append(c)
        i += 1
    raise ValueError('閉じていない文字')


def tokens(s):
    """JS → [(種類, 値, 位置, 終わり)]。種類: 'str'（文字・${} の無いテンプレート）・'tpl'（${} のあるテンプレート。値は ${} の外の字をつないだ物）・
    'id'・'p'（記号）"""
    out = []
    i, n = 0, len(s)
    prev = None

    def regex_ok():
        if prev is None:
            return True
        k, v = prev
        return (k == 'p' and v in PUNCT_BEFORE_REGEX and v not in (')', ']', '}')) or (k == 'id' and v in KEYWORDS_BEFORE_REGEX)

    def template(i):
        """s[i] == '`' → (${} の外の字, ${} があったか, 終わりの次)"""
        out_, i, dyn = [], i + 1, False
        while i < n:
            c = s[i]
            if c == '\\':
                v, _ = _string('"' + s[i:i + 2] + '"', 0, '"') if s[i + 1] not in 'ux' else (s[i:i + 2], 0)
                out_.append(v)
                i += 2
                continue
            if c == '`':
                return ''.join(out_), dyn, i + 1
            if c == '$' and s[i + 1:i + 2] == '{':
                dyn = True
                out_.append('\x00')
                i = expr(i + 2)
                continue
            out_.append(c)
            i += 1
        raise ValueError('閉じていないテンプレート')

    def expr(i):
        """${ の中 → 対の } の次（中の字句も out に足す＝呼び出しも拾う）"""
        depth = 0
        while i < n:
            j, tok = step(i)
            if tok and tok[0] == 'p' and tok[1] == '{':
                depth += 1
            elif tok and tok[0] == 'p' and tok[1] == '}':
                if depth == 0:
                    return j
                depth -= 1
            i = j
        raise ValueError('閉じていない ${')

    def step(i):
        nonlocal prev
        c = s[i]
        if c in ' \t\r\n':
            return i + 1, None
        if s.startswith('//', i):
            j = s.find('\n', i)
            return (n if j < 0 else j), None
        if s.startswith('/*', i):
            j = s.find('*/', i + 2)
            return (n if j < 0 else j + 2), None
        if c in '\'"':
            v, j = _string(s, i, c)
            tok = ('str', v, i, j)
        elif c == '`':
            v, dyn, j = template(i)
            tok = ('tpl', v, i, j) if dyn else ('str', v, i, j)
        elif c == '/' and regex_ok():
            j, cls = i + 1, False
            while j < n:
                d = s[j]
                if d == '\\':
                    j += 2
                    continue
                if d == '[':
                    cls = True
                elif d == ']':
                    cls = False
                elif d == '/' and not cls:
                    break
                elif d == '\n':
                    raise ValueError(f'正規表現が読めない（{i}）')
                j += 1
            j += 1
            while j < n and (s[j].isalnum()):
                j += 1
            tok = ('p', 're', i, j)
        elif c.isalpha() or c in '_$':
            j = i
            while j < n and (s[j].isalnum() or s[j] in '_$'):
                j += 1
            tok = ('id', s[i:j], i, j)
        elif c.isdigit():
            j = i
            while j < n and (s[j].isalnum() or s[j] in '._'):
                j += 1
            tok = ('id', s[i:j], i, j)
        else:
            j = i + 1
            tok = ('p', c, i, j)
        out.append(tok)
        prev = (tok[0], tok[1])
        return j, tok

    while i < n:
        i, _ = step(i)
    return out


# ---- 字句の並びを読む ----

def _concat(toks, k):
    """toks[k] から 'a' + 'b' + … の文字のつなぎ → (値, 次の位置) か (None, k)"""
    if k >= len(toks) or toks[k][0] != 'str':
        return None, k
    v, k = toks[k][1], k + 1
    while k + 1 < len(toks) and toks[k][:2] == ('p', '+') and toks[k + 1][0] == 'str':
        v += toks[k + 1][1]
        k += 2
    return v, k


_OPEN = {'(': ')', '[': ']', '{': '}'}


def _arg_end(toks, k):
    """toks[k] から始まる 1 つの引数の終わり（深さ 0 の ',' か閉じかっこの位置）"""
    depth = 0
    while k < len(toks):
        t = toks[k]
        if t[0] == 'p':
            if t[1] in _OPEN:
                depth += 1
            elif t[1] in (')', ']', '}'):
                if depth == 0:
                    return k
                depth -= 1
            elif t[1] == ',' and depth == 0:
                return k
        k += 1
    return k


def _close(toks, k):
    """toks[k] の開きかっこの対の閉じの位置"""
    depth = 0
    for j in range(k, len(toks)):
        v = toks[j]
        if v[0] == 'p' and v[1] in _OPEN:
            depth += 1
        elif v[0] == 'p' and v[1] in (')', ']', '}'):
            depth -= 1
            if depth == 0:
                return j
    return len(toks)


def _value(toks, k, objs):
    """toks[k] の値（文字のつなぎ・並び・辞書・同じファイルの辞書の引き NAME['x']）→ (値, 次の位置)。読めない値は None"""
    v, j = _concat(toks, k)
    end = _arg_end(toks, k)
    if v is not None and j == end:
        return v, end
    t = toks[k] if k < len(toks) else None
    if t and t[:2] == ('p', '['):
        items, j = [], k + 1
        while j < len(toks) and toks[j][:2] != ('p', ']'):
            x, j = _value(toks, j, objs)
            items.append(x)
            if j < len(toks) and toks[j][:2] == ('p', ','):
                j += 1
        return items, j + 1
    if t and t[:2] == ('p', '{'):
        return _object(toks, k, objs)
    # NAME['x']・NAME.x（同じファイルの、前に読んだ辞書を引く）
    if t and t[0] == 'id' and isinstance(objs.get(t[1]), dict) and k + 2 < len(toks):
        d = objs[t[1]]
        if toks[k + 1][:2] == ('p', '[') and toks[k + 2][0] == 'str' and k + 3 < len(toks) and toks[k + 3][:2] == ('p', ']') and k + 4 == end:
            return d.get(toks[k + 2][1]), end
        if toks[k + 1][:2] == ('p', '.') and toks[k + 2][0] == 'id' and k + 3 == end:
            return d.get(toks[k + 2][1]), end
    if t and t[0] == 'id' and isinstance(objs.get(t[1]), str) and k + 1 == end:   # 文字の定数 const DESC = '…'
        return objs[t[1]], end
    return None, end


def _object(toks, k, objs):
    """toks[k] == '{' → ({名前: 値}, 閉じの次)。名前は識別子・文字・数"""
    out, j = {}, k + 1
    while j < len(toks) and toks[j][:2] != ('p', '}'):
        t = toks[j]
        if t[0] in ('id', 'str') and j + 1 < len(toks) and toks[j + 1][:2] == ('p', ':'):
            name = t[1]
            v, j = _value(toks, j + 2, objs)
            out[name] = v
        else:
            j = _arg_end(toks, j)   # ...spread・メソッドなどは読み飛ばす
        if j < len(toks) and toks[j][:2] == ('p', ','):
            j += 1
    return out, j + 1


def _objects(toks):
    """ファイルの const NAME = {…}・[…]・() => ({…})・'文字' + '文字' → {NAME: 値}（上から順に読む＝後の辞書は前の辞書を引ける）"""
    objs = {}
    for k, t in enumerate(toks):
        if t[0] != 'id' or t[1] not in ('const', 'let', 'var') or k + 3 >= len(toks):
            continue
        name, eq = toks[k + 1], toks[k + 2]
        if name[0] != 'id' or eq[:2] != ('p', '='):
            continue
        j = k + 3
        if toks[j][:2] == ('p', '(') and toks[j + 1][:2] == ('p', ')') and toks[j + 2][:2] == ('p', '=') and toks[j + 3][:2] == ('p', '>'):
            j += 4
            if toks[j][:2] == ('p', '('):
                j += 1
        if toks[j][:2] in (('p', '{'), ('p', '[')):
            v, _ = _value(toks, j, objs)
            if v is not None:
                objs[name[1]] = v
        elif toks[j][0] == 'str':
            v, e = _concat(toks, j)
            if e < len(toks) and toks[e][:2] == ('p', ';') or e == len(toks) or toks[e][0] == 'id':
                objs[name[1]] = v
    return objs


def _src(s, toks, a, b):
    """字句 a〜b（含まない）の元の字（空白は 1 つに）"""
    if a >= b:
        return ''
    return re.sub(r'\s+', ' ', s[toks[a][2]:toks[b - 1][3]]).strip()


def _calls(toks, names):
    """名前の呼び出し name(…) の位置（メソッド obj.t( と宣言 function t( は除く）"""
    for k, t in enumerate(toks):
        if t[0] != 'id' or t[1] not in names or k + 1 >= len(toks) or toks[k + 1][:2] != ('p', '('):
            continue
        if k and (toks[k - 1][:2] == ('p', '.') or (toks[k - 1][0] == 'id' and toks[k - 1][1] in ('function', 'const', 'let', 'var'))):
            continue
        yield k


def _args(toks, k):
    """呼び出し toks[k](…) の引数の範囲 [(始め, 終わり)]"""
    out, j = [], k + 2
    while j < len(toks) and toks[j][:2] != ('p', ')'):
        e = _arg_end(toks, j)
        out.append((j, e))
        j = e + 1 if e < len(toks) and toks[e][:2] == ('p', ',') else e
    return out


def js_file(path):
    """JS のファイル → (entries [(キー, 日本語, 行)], unmatched [行: 足し算のキーの字], used {字句の位置})"""
    s = open(path, encoding='utf-8').read()
    base = os.path.basename(path)
    toks = tokens(s)
    objs = _objects(toks)
    line = lambda pos: s.count('\n', 0, pos) + 1   # noqa: E731
    got, bad, used = [], [], set()
    rules = {src: how for f, src, how in DYNAMIC if f == base}
    done = set()
    for k in _calls(toks, JS_CALLS):
        args = _args(toks, k)
        if not args:
            continue
        (a0, e0) = args[0]
        key, j = _concat(toks, a0)
        if key is not None and j == e0 and len(args) >= 2:
            ja, j2 = _value(toks, args[1][0], objs)
            if isinstance(ja, str) and j2 == args[1][1]:
                got.append((key, ja, line(toks[k][2])))
                used.update(range(args[1][0], j2))
                continue
        src = _src(s, toks, a0, e0)
        how = rules.get(src)
        if how is None:
            bad.append('%s:%d: %s' % (base, line(toks[k][2]), src))
            continue
        if how[0] == 'inline' and len(args) >= 2:
            b0 = args[1][0]
            while b0 < len(toks) and toks[b0][:2] == ('p', '('):
                b0 += 1
            if toks[b0][:2] == ('p', '{'):
                d, _ = _object(toks, b0, objs)
                for name, v in d.items():
                    if isinstance(v, str):
                        got.append((how[1] + name, v, line(toks[k][2])))
            continue
        if how[0] == 'codes' and len(args) >= 2:
            ja, _ = _concat(toks, args[1][0])
            for c in how[2]:
                got.append((how[1] + c, ja, line(toks[k][2])))
            continue
        if (src, how) in done:
            continue
        done.add((src, how))
        got.extend(_enumerate(how, objs, toks, s, line, used))
    # h() の 'data-i18n-ph': 'キー'・'data-i18n-t': 'キー'（同じ {…} の placeholder・title が既定の文。util.js の h() が作った時に訳す）
    for k, t in enumerate(toks):
        attr = {'data-i18n-ph': 'placeholder', 'data-i18n-t': 'title'}.get(t[1]) if t[0] == 'str' else None
        if not attr or k + 2 >= len(toks) or toks[k + 1][:2] != ('p', ':') or toks[k + 2][0] != 'str':
            continue
        a = k
        depth = 0
        while a > 0:
            a -= 1
            v = toks[a]
            if v[0] == 'p' and v[1] in (')', ']', '}'):
                depth += 1
            elif v[0] == 'p' and v[1] in _OPEN:
                if depth == 0:
                    break
                depth -= 1
        e = _close(toks, a)
        j, ja = a + 1, None
        while j < e:
            v = toks[j]
            if v[0] in ('id', 'str') and v[1] == attr and toks[j + 1][:2] == ('p', ':'):
                ja, j2 = _concat(toks, j + 2)
                if ja is not None:
                    used.update(range(j + 2, j2))
                break
            j = _arg_end(toks, j) + 1
        if ja is None:
            bad.append('%s:%d: %s の既定の文（%s）が同じ {…} に無い' % (base, line(t[2]), t[1], attr))
        else:
            got.append((toks[k + 2][1], ja, line(t[2])))
    return got, bad, used


def _enumerate(how, objs, toks, s, line, used):
    kind = how[0]
    out = []
    if kind == 'dict':
        _, name, head, tail, idx = how
        for k, v in (objs.get(name) or {}).items():
            if isinstance(v, list):
                v = v[idx] if idx < len(v) else None
            if isinstance(v, str):
                out.append((head + k + tail, v, 0))
    elif kind == 'nested':
        _, name, head = how
        for k, d in (objs.get(name) or {}).items():
            if isinstance(d, dict):
                for v, text in d.items():
                    if isinstance(text, str):
                        out.append((head + k + '.' + v, text, 0))
    elif kind == 'rows':
        _, names, head, ki, ti = how
        for name in names:
            rows = objs.get(name) or []
            if isinstance(rows, dict):
                rows = list(rows.values())
            for r in rows:
                if isinstance(r, list) and len(r) > max(ki, ti) and isinstance(r[ki], str) and isinstance(r[ti], str):
                    out.append((head + r[ki], r[ti], 0))
    elif kind == 'fields':
        _, name, kf, tf_, tail = how
        for r in objs.get(name) or []:
            if isinstance(r, dict) and isinstance(r.get(kf), str) and isinstance(r.get(tf_), str):
                out.append((r[kf] + tail, r[tf_], 0))
    elif kind == 'calls':
        _, names, head, ki, ti, tail = how
        for k in _calls(toks, names):
            args = _args(toks, k)
            if len(args) <= max(ki, ti if ti >= 0 else 0):
                continue
            key, j = _concat(toks, args[ki][0])
            a, b = args[ti]
            ja, j2 = _concat(toks, a)
            if key is not None and j == args[ki][1] and ja is not None and j2 == b:
                out.append((head + key + tail, ja, line(toks[k][2])))
                used.update(range(a, j2))
    return out


# ---- HTML（ANP の _HtmlKeys を写した） ----

class _HtmlKeys(html.parser.HTMLParser):
    VOID = {'br', 'input', 'img', 'meta', 'link', 'hr', 'wbr', 'source', 'area', 'col', 'embed', 'param', 'track'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.got, self.bad = [], []
        self.open = []     # [(タグ, キー, [字], 子があったか, 行)]

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        line = self.getpos()[0]
        for cur in self.open:
            cur[3] = True
        if 'data-i18n-t' in a:
            self.got.append((a['data-i18n-t'], a.get('title') or a.get('aria-label') or '', line))
        if 'data-i18n-ph' in a:
            self.got.append((a['data-i18n-ph'], a.get('placeholder') or '', line))
        if tag in self.VOID:
            if 'data-i18n' in a:
                self.bad.append('index.html:%d: data-i18n は中に字を書く要素に付ける（%s）' % (line, tag))
            return
        self.open.append([tag, a.get('data-i18n'), [], False, line])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID and self.open:
            self.handle_endtag(tag)

    def handle_data(self, data):
        for cur in self.open:
            if cur[1]:
                cur[2].append(data)

    def handle_endtag(self, tag):
        while self.open:
            t, key, text, child, line = self.open.pop()
            if key:
                if child:
                    self.bad.append('index.html:%d: data-i18n（%s）の要素の中に別の要素がある' % (line, key))
                else:
                    self.got.append((key, re.sub(r'\s+', ' ', ''.join(text)).strip(), line))
            if t == tag:
                break


def html_file(path):
    p = _HtmlKeys()
    with open(path, encoding='utf-8') as f:
        p.feed(f.read())
    p.close()
    return p.got, p.bad


# ---- まとめ ----

def js_files(web_dir):
    out = []
    for d, _, fs in os.walk(os.path.join(web_dir, 'js')):
        for f in sorted(fs):
            if f.endswith('.js') and f not in SKIP_FILES:
                out.append(os.path.join(d, f))
    return sorted(out)


def collect(web_dir):
    """web/ → {'keys': {キー: 日本語}, 'unmatched': [足し算のキーで表に無い所], 'conflicts': [同じキーで違う日本語]}。
    同じキーを何か所で使っても 1 つ（違う日本語なら conflicts に入れ、最初の物を使う）"""
    keys, where, bad, conflicts = {}, {}, [], []

    def add(k, ja, at):
        if k in keys:
            if keys[k] != ja and ja is not None:
                conflicts.append('%s: %s ／ %s（%s・%s）' % (k, keys[k], ja, where[k], at))
            return
        keys[k] = ja
        where[k] = at
    for fp in js_files(web_dir):
        got, b, _ = js_file(fp)
        bad.extend(b)
        for k, ja, ln in got:
            add(k, ja, '%s:%d' % (os.path.basename(fp), ln))
    idx = os.path.join(web_dir, 'index.html')
    if os.path.isfile(idx):
        got, b = html_file(idx)
        bad.extend(b)
        for k, ja, ln in got:
            add(k, ja, 'index.html:%d' % ln)
    return {'keys': keys, 'unmatched': bad, 'conflicts': conflicts}


def leaks(web_dir):
    """t() を通さずに画面に出そうな日本語の文字（JS の文字の値で、かな・漢字を含み、t() の既定の文でも表の辞書の値でもない物）
    → ['ファイル:行: 字']。注釈は見ない。console・Error の文・正規表現も拾うので、全部が漏れとは限らない（目で見て判断する）"""
    out = []
    for fp in js_files(web_dir):
        s = open(fp, encoding='utf-8').read()
        toks = tokens(s)
        _, _, used = js_file(fp)
        objs_spans = set()
        base = os.path.basename(fp)
        dict_names = {how[1] for f, _, how in DYNAMIC if f == base and how[0] in ('dict', 'nested', 'fields')}
        dict_names |= {n for f, _, how in DYNAMIC if f == base and how[0] == 'rows' for n in how[1]}
        # 表の辞書・並びの中の字句は数えない
        for k, t in enumerate(toks):
            if t[0] == 'id' and t[1] in dict_names and k + 2 < len(toks) and toks[k + 1][:2] == ('p', '=') and k and toks[k - 1][1] in ('const', 'let', 'var'):
                j = k + 2
                while j < len(toks) and toks[j][:2] not in (('p', '{'), ('p', '[')):
                    j += 1
                objs_spans.update(range(j, _close(toks, j) + 1))
        # inline・codes の規則の呼び出しの中（2 つ目の引数）・既定の文に使う文字の定数（t('k', DESC) の const DESC = '…'）
        consts = set()
        for k in _calls(toks, JS_CALLS):
            args = _args(toks, k)
            if len(args) >= 2:
                objs_spans.update(range(args[1][0], args[1][1]))
                if args[1][1] == args[1][0] + 1 and toks[args[1][0]][0] == 'id':
                    consts.add(toks[args[1][0]][1])
        for k, t in enumerate(toks):
            if t[0] == 'id' and t[1] in consts and k and toks[k - 1][1] in ('const', 'let', 'var') and k + 2 < len(toks) and toks[k + 1][:2] == ('p', '='):
                objs_spans.update(range(k + 2, _concat(toks, k + 2)[1]))
        for k, t in enumerate(toks):
            if t[0] in ('str', 'tpl') and JA_RE.search(t[1] or '') and k not in used and k not in objs_spans:
                out.append('%s:%d: %s' % (os.path.relpath(fp, web_dir).replace('\\', '/'), s.count('\n', 0, t[2]) + 1,
                                          (t[1] or '').replace('\x00', '${…}').replace('\n', ' ')[:80]))
    return out


def holes(s):
    return set(HOLE_RE.findall(s or ''))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='画面の訳のキーと日本語をコードから拾う')
    ap.add_argument('--web', default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web'))
    ap.add_argument('--json', help='{キー: 日本語} を書き出す先')
    ap.add_argument('--leaks', action='store_true', help='t() を通さない日本語の文字の一覧')
    a = ap.parse_args(argv)
    r = collect(a.web)
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(r['keys'], f, ensure_ascii=False, indent=1)
    print('キー %d 個' % len(r['keys']))
    for x in r['unmatched']:
        print('表に無い足し算のキー:', x)
    for x in r['conflicts']:
        print('同じキーで違う日本語:', x)
    if a.leaks:
        for x in leaks(a.web):
            print('漏れ?', x)
    return 1 if r['unmatched'] else 0


if __name__ == '__main__':
    sys.exit(main())
