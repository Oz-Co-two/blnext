"""同梱の訳（web/lang/en.json ほか）の確かめと、英語の見直しの仕掛け（多言語の段 2・2026-12-13。仕組みは docs/開発メモ/画面の共通.md の
「表示言語と言語パック」の「訳の確かめ（langcheck）」）。NLM・ANP の tools/i18n/langcheck.py を blnext に合わせて写した。

blnext には ja.json が無い（日本語はコードの既定の文 t('キー', '日本語')）。キーと日本語は core/i18n_keys.py がコードから拾い、
パックを読む決まりは core/langpack.py の parse を使う（同梱の訳もアプリと同じ答えで確かめる）。標準の部品だけ。

落とす物（問題があれば終了コード 1。tests/unit/test_langcheck.py の test_real_translations_pass が毎回流す）:
  - コードの拾い方: キーを足し算で作る t() が i18n_keys.DYNAMIC の表に無い・同じキーで違う日本語
  - en.json をアプリ（langpack.parse）が読めない・1 つでも捨てる・同じキーが 2 回・lang.name・lang.author が無い（訳の PR の確かめと同じ決まり）
  - 日本語を含むキーに英語が無い・空（英語の画面に日本語が出る）・コードで使っていないキーの英語（キーを消した・名前を変えた）
  - 穴 {name} の集まりが日本語と英語で違う・英語に日本語の字
  - t() を通さずに画面に出す日本語の字（i18n_keys.leaks）
  - **英語の見直しが残っている**: 英語を確かめた時の日本語の控え（tools/i18n/checked/en.json）と今の日本語が違うキー（新しいキーも）。
    --review で一覧 → 英語を確かめて（直して）→ --mark-checked <キー>（言い回しだけの直しなら英語はそのままでよい）
  - 訳の PR で入って同梱になったほかの言語（web/lang/<記号>.json）をアプリが読めない・捨てる・同梱の ja.json（日本語はコードの文＝置かない）
知らせるだけ（注意）: ほかの言語の穴が今の元の文と違う（日本語・英語を直した後の古い訳＝訳す人の更新を待つ）

使い方（リポジトリの頭で。venv の python）:
  python -X utf8 tools/i18n/langcheck.py                          確かめる（問題・注意の一覧）
  python -X utf8 tools/i18n/langcheck.py --missing                英語の無いキー（日本語つき。en.json に足す物）
  python -X utf8 tools/i18n/langcheck.py --review                 英語の見直しが要るキー（確かめた時の日本語・今の日本語・今の英語）
  python -X utf8 tools/i18n/langcheck.py --mark-checked [キー ...]  英語を確かめた＝控えを今の日本語に（キーを書かなければ英語のある全部）
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core import i18n_keys as IK, langpack as LP   # noqa: E402

CHECKED = Path('tools') / 'i18n' / 'checked' / 'en.json'   # 英語を確かめた時の日本語の控え（キー → 日本語の文）。exe には入れない

if sys.platform == 'win32':
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding='utf-8')
        except Exception:   # noqa: BLE001
            pass


def read_pack(path):
    """パックのファイル → {'raw': {キー: 値}（注釈を除いて読めた物そのまま）, 'pk': langpack.parse の答え, 'dups': [2 回あるキー], 'error': 読めない訳か None}"""
    out = {'raw': {}, 'pk': None, 'dups': [], 'error': None}
    try:
        raw = Path(path).read_bytes()
    except OSError:
        out['error'] = '無い・読めない'
        return out
    out['pk'] = LP.parse(raw)
    if out['pk']['error']:
        out['error'] = out['pk']['error']
        return out
    dups = []

    def pairs(items):
        seen = {}
        for k, v in items:
            if k in seen and not k.startswith(LP.NOTE):
                dups.append(k)
            seen[k] = v
        return seen

    d = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=pairs)
    out['raw'] = {k: v for k, v in d.items() if isinstance(k, str) and not k.startswith(LP.NOTE)}
    out['dups'] = sorted(set(dups))
    return out


def code_texts(root=ROOT):
    """コードから拾ったキーと日本語 → (i18n_keys.collect の答え, {キー: 日本語})"""
    got = IK.collect(str(Path(root) / 'web'))
    return got, {k: v for k, v in got['keys'].items() if isinstance(v, str)}


def english(root=ROOT):
    """同梱の英語 {キー: 文}（予約のキー lang.* を除く。読めなければ空）"""
    p = read_pack(Path(root) / 'web' / 'lang' / 'en.json')
    return {k: v for k, v in p['raw'].items() if k not in LP.RESERVED and isinstance(v, str)}


def read_checked(root=ROOT):
    try:
        d = json.loads((Path(root) / CHECKED).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(d, dict) else {}


def _short(keys, n=8):
    keys = list(keys)
    return ', '.join(repr(k) if len(k) <= 50 else repr(k[:50] + '…') for k in keys[:n]) + (f' …ほか {len(keys) - n} 個' if len(keys) > n else '')


def review(root=ROOT, ja=None, en=None):
    """英語の見直しが要るキー → [(キー, 確かめた時の日本語か None, 今の日本語)]（英語のあるキーだけ。英語の無いキーは check が「英語が無い」で落とす）"""
    if ja is None:
        ja = code_texts(root)[1]
    if en is None:
        en = english(root)
    done = read_checked(root)
    return [(k, done.get(k), ja[k]) for k in sorted(ja) if en.get(k) and done.get(k) != ja[k]]


def missing(root=ROOT, ja=None, en=None):
    """英語の無いキー（日本語を含む物）→ [(キー, 日本語)]"""
    if ja is None:
        ja = code_texts(root)[1]
    if en is None:
        en = english(root)
    return [(k, v) for k, v in sorted(ja.items()) if v and IK.JA_RE.search(v) and not en.get(k)]


def check(root=ROOT):
    """→ (問題 [文], 注意 [文])"""
    root = Path(root)
    web = root / 'web'
    bad, notes = [], []
    got, ja = code_texts(root)
    if got['unmatched']:
        bad.append(f'キーを足し算で作る t() が core/i18n_keys.py の DYNAMIC の表に無い {len(got["unmatched"])} か所（表に足す）: '
                   + '・'.join(got['unmatched'][:5]))
    if got['conflicts']:
        bad.append(f'同じキーで違う日本語 {len(got["conflicts"])} 個（そろえるか、場面で文が違うならキーを分ける）: ' + '・'.join(got['conflicts'][:3]))
    p = read_pack(web / 'lang' / 'en.json')
    if p['error']:
        bad.append(f'web/lang/en.json をアプリが読めない（{p["error"]}）')
        return bad, notes
    probs = p['pk']['problems']
    if probs:
        bad.append(f'web/lang/en.json の訳をアプリが {len(probs)} 個捨てる（core/langpack.py の parse の決まり・'
                   + ', '.join(f'{k!r}＝{why}' for k, why in probs[:6]) + (' …' if len(probs) > 6 else '') + '）')
    if p['dups']:
        bad.append(f'web/lang/en.json に同じキーが 2 回: {_short(p["dups"])}')
    for k in ('lang.name', 'lang.author'):
        if not p['pk']['meta'].get(k):
            bad.append(f'web/lang/en.json に {k} が無い（訳の PR の確かめ tools/i18n/packcheck.py と同じ決まり）')
    en = {k: v for k, v in p['raw'].items() if k not in LP.RESERVED}
    miss = missing(root, ja, {k: v for k, v in en.items() if isinstance(v, str)})
    if miss:
        bad.append(f'英語の無い・空のキー {len(miss)} 個（英語の画面に日本語が出る。--missing で日本語つきの一覧）: {_short(k for k, _ in miss)}')
    extra = sorted(set(en) - set(ja))
    if extra:
        bad.append(f'コードで使っていないキーの英語 {len(extra)} 個（キーを消した・名前を変えた時は en.json からも消す）: {_short(extra)}')
    off = [k for k in sorted(set(ja) & set(en)) if isinstance(en[k], str) and en[k] and IK.holes(en[k]) != IK.holes(ja[k])]
    if off:
        bad.append(f'穴 {{name}} が日本語と英語で違うキー {len(off)} 個: {_short(off)}')
    jp = sorted(k for k, v in en.items() if isinstance(v, str) and IK.JA_RE.search(v))
    if jp:
        bad.append(f'英語に日本語の字があるキー {len(jp)} 個: {_short(jp)}')
    leaks = IK.leaks(str(web))
    if leaks:
        bad.append(f't() を通さずに画面に出す日本語の字 {len(leaks)} か所（区切り・かっこも t(\'ui.sep\') などを通す）: ' + '・'.join(leaks[:3]))
    for f in sorted((web / 'lang').glob('*.json')):    # PR で入って同梱になったほかの言語（訳の中身は見ない）
        c = LP.check_name(f.name)
        if not c or c == 'en':
            continue
        if c.lower() == 'ja':
            bad.append(f'web/lang/{f.name} がある（日本語はコードの文。同梱の ja.json は全員の日本語を置き換えてしまう）')
            continue
        o = read_pack(f)
        if o['error'] or o['pk']['problems'] or o['dups']:
            bad.append(f'web/lang/{f.name} をアプリが読めない・捨てる・同じキーが 2 回（{o["error"] or len(o["pk"]["problems"]) or _short(o["dups"], 3)}）'
                       '＝python -X utf8 tools/i18n/packcheck.py --update web/lang/' + f.name)
            continue
        stale = [k for k, v in o['pk']['values'].items()
                 if isinstance(ja.get(k), str) and IK.holes(v) not in (IK.holes(ja[k]), IK.holes(en.get(k) or ''))]
        if stale:
            notes.append(f'web/lang/{f.name} の穴が今の元の文と違うキー {len(stale)} 個（日本語・英語を直した後の古い訳＝訳す人の更新を待つ）: {_short(stale, 3)}')
    rv = review(root, ja, {k: v for k, v in en.items() if isinstance(v, str)})
    if rv:
        bad.append(f'英語の見直しが要るキー {len(rv)} 個（日本語が、英語を確かめた時と違う・新しいキー）: {_short(k for k, _, _ in rv)}。'
                   'python -X utf8 tools/i18n/langcheck.py --review で一覧 → 英語を確かめて（直して）→ --mark-checked <キー>')
    return bad, notes


def mark_checked(root=ROOT, keys=None):
    """英語を確かめた印（控えを今の日本語に）→ 印を付けた数。keys が空なら英語のある全部。コードに無い・英語の無いキーは控えから消す"""
    root = Path(root)
    ja = code_texts(root)[1]
    en = english(root)
    done = read_checked(root)
    targets = keys if keys else [k for k in ja if en.get(k)]
    for k in targets:
        if k not in ja:
            raise SystemExit(f'コードに無いキー: {k!r}')
        if not en.get(k):
            raise SystemExit(f'英語の無いキーは確かめられない（先に web/lang/en.json に足す）: {k!r}')
        done[k] = ja[k]
    done = {k: v for k, v in sorted(done.items()) if k in ja and en.get(k)}
    p = root / CHECKED
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(done, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')
    return len(targets)


def main(argv=None):
    ap = argparse.ArgumentParser(description='同梱の訳（web/lang/en.json）の確かめと英語の見直し（docs/開発メモ/画面の共通.md）')
    ap.add_argument('--missing', action='store_true', help='英語の無いキーの一覧（日本語つき）')
    ap.add_argument('--review', action='store_true', help='英語の見直しが要るキーの一覧')
    ap.add_argument('--mark-checked', nargs='*', metavar='KEY', help='英語を確かめた＝控えを今の日本語に（キーを書かなければ英語のある全部）')
    ap.add_argument('--root', default=str(ROOT), help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.mark_checked is not None:
        n = mark_checked(root, a.mark_checked)
        print(f'英語を確かめた印を付けた: {n} 個（{CHECKED.as_posix()}）')
        return 0
    if a.missing:
        miss = missing(root)
        for k, v in miss:
            print(f'{k}\t{v}')
        print(f'英語の無いキー {len(miss)} 個。web/lang/en.json に英語を足してから --mark-checked <キー>')
        return 0
    if a.review:
        en = english(root)
        rv = review(root)
        for k, old, new in rv:
            print(f'{k!r}\n  確かめた時の日本語: {old!r}\n  今の日本語        : {new!r}\n  今の英語          : {en.get(k)!r}')
        print(f'見直しが要るキー {len(rv)} 個。英語を確かめて（直して）から --mark-checked <キー>')
        return 0
    bad, notes = check(root)
    for s in bad:
        print('NG', s)
    for s in notes:
        print('注意', s)
    if not bad:
        print('OK（en.json はアプリの決まりで読めて、キー・穴・英語の見直しがそろっている）')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
