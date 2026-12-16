"""言語パック（画面の言語・2026-12-13）。訳の重ね方・言語の決め方・パックを読む決まりと守り・一覧・インストール・ひな形。
NLM（Non-Linear Mapper Oz-Co2版）の langpack.py を blnext に合わせて写した。仕組みとはまりどころは docs/開発メモ/画面の共通.md の
「表示言語と言語パック」。標準の部品だけ（画面・pywebview に依存しない）。

- 日本語はコードに直書き（画面の t('キー', '日本語')）。同梱の訳はアプリの中の web/lang/（en.json＝英語。exe は _internal/web/lang）。
  ja.json は無い（NLM と違う所）。利用者の場所へは写さない（読む時に重ねるだけ）。
- 利用者のパック: 書き込み先の config/lang/（user_dir。exe の隣の config/ の中＝自動更新で消えない・開発中は .gitignore 済みの config/）。
  言語の記号＝ファイルの名前（ko.json → ko）。ひな形 template.<記号>.json は点が 2 つ＝パックとしては読まない。
- 重ね方（上が勝つ）: 選んだ言語 X の利用者のパック → 同梱の X →（X が日本語でなければ）利用者の en → 同梱の en →
  コードの日本語の既定の文。日本語の時は 利用者の ja だけ（日本語の言い換え。英語へは落ちない）。
- 言語の決め方: 環境変数 BLN_LANG（確かめ用・'auto'＝設定を見ずに OS）→ 設定 lang（'auto'＝自動）→ OS の表示言語
  （Windows の GetUserDefaultUILanguage の主言語が日本語 0x11 なら ja・ほかは en。テストは BLN_OS_LANG で差し替える）。
  自動で選ぶのは ja・en だけ。選んだパックが無くなっていたら自動に落ちる（設定は書き換えない＝パックを戻せばまた使う）。
- 守り（外から入れるファイル）: 文字だけ。JSON でない・頭がオブジェクトでない・大きすぎる（MAX_FILE）ファイルは読まない。値は文字列だけ・
  '<' を含む値（画面は訳を innerHTML にも入れることがある）・長すぎる値（MAX_VALUE）・制御文字を含む値・形の違うキーは捨てる（捨てた数を一覧に出す）。
  '//' で始まるキーは注釈・空の値は「訳していない」。予約のキー lang.name（一覧に出す名前）・lang.author・lang.for（合わせた版）は訳の数に入れない。
- キーの形: blnext のキーは英数字と . _ - だけ（KEY_RE。NLM の m: キーのような日本語のキーは無い）。
- 訳の PR の確かめ（tools/i18n/packcheck.py）と同梱の訳の確かめ（tools/i18n/langcheck.py）も、このファイルの parse・check_name・
  上限の値を読んで使う（決まりはここの 1 か所）。GitHub の実行環境の python3（3.12 ほど）でも読めるように、新しい書き方を使わない。
"""
import json
import os
import re
import threading

ENV_LANG = 'BLN_LANG'          # 確かめ用: 設定より先に使う言語（'auto'＝設定を見ずに OS で決める）
ENV_OS = 'BLN_OS_LANG'         # テスト用: OS の表示言語の判定を差し替える（'ja'・'en' だけ）
AUTO, JA, EN = 'auto', 'ja', 'en'
BUILTIN_NAMES = {JA: '日本語', EN: 'English'}   # 同梱の言語の一覧の名前（その言語の字で書く。パックの lang.name があればそちら）
CODE_RE = re.compile(r'[A-Za-z0-9_-]{1,32}')    # 言語の記号＝ファイルの名前（.json の前）
MAX_KEY = 120                                   # キーの長さの上限（訳の PR の確かめ tools/i18n/packcheck.py・説明書も同じ数）
KEY_RE = re.compile(r'[A-Za-z0-9._-]{1,%d}' % MAX_KEY)   # 訳のキーの形
RESERVED = ('lang.name', 'lang.author', 'lang.for')
NOTE = '//'                    # 注釈のキーの頭
MAX_FILE = 4 * 1024 * 1024     # パック 1 つの大きさの上限（ひな形の注釈を入れても足りる）
MAX_VALUE = 4000               # 1 つの値の長さの上限
META_SHOW = 100                # 一覧に出す名前・作者・版の長さ（それより長い分は切る）
_VALUE_BAD = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]')   # 値: 改行・タブ以外の制御文字・壊れた字
USER_SUB = ('config', 'lang')  # 書き込み先の中の利用者のパックの置き場
TEMPLATE = 'template.{code}.json'


class LangError(Exception):
    """画面へ種類で返す失敗（JS が訳す）: bad-name・bad-code・too-big・not-json・not-object・empty・write-failed"""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


# ---- パックを読む決まり ----

def check_name(name):
    """'ko.json' → 'ko'（言語の記号）か None（形が違う＝読まない・入れない。ひな形 template.ko.json も None）"""
    s = str(name or '')
    if not s.lower().endswith('.json'):
        return None
    code = s[:-5]
    return code if CODE_RE.fullmatch(code) else None


def key_ok(k):
    return isinstance(k, str) and bool(KEY_RE.fullmatch(k))


def parse(raw):
    """パックのバイト列 → {'values': {キー: 文}, 'meta': {予約のキー: 文}, 'problems': [(キー, 訳)], 'error': 読めない訳か None}。
    problems の訳: key（キーの形）・type（文字列でない）・lt（'<' を含む）・long（長すぎる）・char（制御文字・壊れた字）"""
    out = {'values': {}, 'meta': {}, 'problems': [], 'error': None}
    if len(raw) > MAX_FILE:
        out['error'] = 'too-big'
        return out
    try:
        d = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError, RecursionError):
        out['error'] = 'not-json'
        return out
    if not isinstance(d, dict):
        out['error'] = 'not-object'
        return out
    for k, v in d.items():
        if isinstance(k, str) and k.startswith(NOTE):
            continue                                    # 注釈
        if not key_ok(k):
            out['problems'].append((str(k)[:60], 'key'))
        elif not isinstance(v, str):
            out['problems'].append((k, 'type'))
        elif v == '':
            continue                                    # 訳していない
        elif '<' in v:
            out['problems'].append((k, 'lt'))           # 画面は訳を innerHTML にも入れる（正しい訳に '<' は要らない）
        elif len(v) > MAX_VALUE:
            out['problems'].append((k, 'long'))
        elif _VALUE_BAD.search(v):
            out['problems'].append((k, 'char'))
        elif k in RESERVED:
            out['meta'][k] = v
        else:
            out['values'][k] = v
    return out


# ---- 言語を決める ----

def _ui_langid():
    """OS の表示言語（Windows の LANGID）か None（テストは差し替える）"""
    try:
        import ctypes
        return int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
    except (AttributeError, OSError, ValueError, ImportError):
        return None


def os_lang():
    """OS の表示言語で決める言語（日本語なら ja・ほかは en）。環境変数 BLN_OS_LANG（ja・en）があればそれ（テストを日本語に固定する）"""
    v = os.environ.get(ENV_OS)
    if v in (JA, EN):
        return v
    lid = _ui_langid()
    if lid is None:
        import locale
        loc = (locale.getlocale()[0] or os.environ.get('LANG') or '').lower()
        return JA if loc.startswith(('ja', 'japanese')) else EN
    return JA if (lid & 0x3FF) == 0x11 else EN


def norm_setting(v):
    """設定の値（lang）→ 記号か 'auto'（無い・形が違う＝自動）"""
    return v if isinstance(v, str) and v != AUTO and CODE_RE.fullmatch(v) else AUTO


def user_dir(data_dir):
    """利用者のパックの置き場（書き込み先の config/lang/）"""
    return os.path.join(data_dir, *USER_SUB)


def settings_lang(data_dir):
    """設定ファイルだけから決める ja か en（サーバーを起こす前の知らせ＝二重起動の窓など。パックがあるかは見ない＝ほかの言語は en）。
    設定ファイルが無い・自動なら OS、前の版の設定ファイル（lang が無い）は日本語（core/settings.py の LEGACY_LANG と同じ）"""
    env = os.environ.get(ENV_LANG) or ''
    if env and env != AUTO and CODE_RE.fullmatch(env):
        return JA if env == JA else EN
    try:
        with open(os.path.join(data_dir, 'config', 'settings.json'), encoding='utf-8') as f:
            d = json.load(f)
        v = d.get('lang', JA) if isinstance(d, dict) else AUTO
    except (OSError, ValueError):
        v = AUTO
    if env == AUTO or norm_setting(v) == AUTO:
        return os_lang()
    return JA if v == JA else EN


_EMPTY = {'values': {}, 'meta': {}, 'problems': [], 'error': 'unreadable'}


class LangPacks:
    """同梱と利用者のパックを読んで重ねる（serve.py の LANGS）。bundled_dir＝web/lang・data_dir＝書き込み先・web_dir＝web/（ひな形の日本語を拾う）"""

    def __init__(self, bundled_dir, data_dir, web_dir=None):
        self.bundled_dir = bundled_dir
        self.user_dir = user_dir(data_dir)
        self.web_dir = web_dir
        self._lock = threading.Lock()
        self._cache = {}        # 場所 → ((更新時刻, 大きさ), parse の答え)

    # ---- 読む ----
    def _read(self, path):
        try:
            st = os.stat(path)
        except OSError:
            return None
        sig = (st.st_mtime_ns, st.st_size)
        with self._lock:
            got = self._cache.get(path)
            if got and got[0] == sig:
                return got[1]
        if st.st_size > MAX_FILE:
            pk = {'values': {}, 'meta': {}, 'problems': [], 'error': 'too-big'}
        else:
            try:
                with open(path, 'rb') as f:
                    pk = parse(f.read())
            except OSError:
                pk = dict(_EMPTY)
        with self._lock:
            self._cache[path] = (sig, pk)
        return pk

    @staticmethod
    def _scan(d):
        """フォルダの中のパック {記号: 場所}（形の違う名前・ひな形は読まない）"""
        out = {}
        try:
            with os.scandir(d) as it:
                for e in it:
                    code = check_name(e.name)
                    if code and e.is_file():
                        out[code] = e.path
        except OSError:
            pass
        return out

    def bundled(self):
        return self._scan(self.bundled_dir)

    def user(self):
        return self._scan(self.user_dir)

    def catalog(self):
        """訳すキーの全部（同梱の en.json のキー。tests/unit/test_i18n.py が en.json とコードのキーをそろえている）"""
        pk = self._read(os.path.join(self.bundled_dir, EN + '.json'))
        return set(pk['values']) if pk else set()

    def _own(self, code, with_bundled=True):
        """その言語だけの層（下から上へ）[(どこ, parse の答え)]"""
        out = []
        b = self.bundled().get(code)
        if b and with_bundled:
            out.append(('bundled', self._read(b) or _EMPTY))
        u = self.user().get(code)
        if u:
            out.append(('user', self._read(u) or _EMPTY))
        return out

    def available(self, code):
        """選べる言語か（日本語・同梱のパック・利用者のパック）"""
        return code == JA or code in self.bundled() or code in self.user()

    def resolve(self, setting=None):
        """今の言語の記号（環境変数 BLN_LANG → 設定 → OS）"""
        env = os.environ.get(ENV_LANG) or ''
        if env and env != AUTO and CODE_RE.fullmatch(env) and self.available(env):
            return env
        s = AUTO if env == AUTO else norm_setting(setting)
        if s != AUTO and self.available(s):
            return s
        return os_lang()

    def dict_for(self, code):
        """その言語で引く辞書（重ねた後）。日本語は利用者の ja だけ・ほかは 英語（同梱→利用者）→ X（同梱→利用者）の順に上へ"""
        d = {}
        for c in ([JA] if code == JA else [EN] if code == EN else [EN, code]):
            for _, pk in self._own(c):
                d.update(pk['values'])
        return d

    # ---- 一覧 ----
    def listing(self):
        """選べる言語 [{code, name, author, for, translated, total, bundled, user, problems, error}]（日本語・English・ほかは記号の順）"""
        cat = self.catalog()
        total = len(cat)
        b, u = self.bundled(), self.user()
        rest = sorted((set(b) | set(u)) - {JA, EN}, key=lambda c: (c.lower(), c))
        out = []
        for code in [JA, EN] + rest:
            if code == EN and code not in b and code not in u:
                continue
            vals, meta, probs, err = {}, {}, 0, None
            layers = self._own(code)
            for _, pk in layers:
                vals.update(pk['values'])
                meta.update(pk['meta'])
                probs += len(pk['problems'])
                err = err or pk['error']

            def cut(s):
                return s[:META_SHOW] if isinstance(s, str) and s else None
            out.append({'code': code, 'name': cut(meta.get('lang.name')) or BUILTIN_NAMES.get(code) or code,
                        'author': cut(meta.get('lang.author')), 'for': cut(meta.get('lang.for')),
                        'translated': total if code == JA else sum(1 for k in vals if k in cat), 'total': total,
                        'bundled': code == JA or code in b, 'user': any(w == 'user' for w, _ in layers),
                        'problems': probs, 'error': err})
        return out

    def status(self, setting=None):
        """今の言語・設定・環境変数・OS の言語・一覧"""
        lst = self.listing()
        return {'lang': self.resolve(setting), 'setting': norm_setting(setting), 'env': os.environ.get(ENV_LANG) or None,
                'os': os_lang(), 'list': lst, 'total': lst[0]['total'] if lst else 0, 'maxFile': MAX_FILE}

    def dict_reply(self, setting=None):
        """serve.py の lang/dict の答え（画面の起動と言語を切り替えた時の loadLang）"""
        st = self.status(setting)
        st['dict'] = self.dict_for(st['lang'])
        return st

    # ---- 入れる・ひな形・フォルダ ----
    def install(self, name, raw):
        """パックのファイル（名前と中身のバイト列）を利用者の置き場へ入れる（parse と同じ決まりで確かめてから・同じ記号は置き換える）。
        書くファイルの名前は記号から作る（画面から場所は受け取らない）→ {code, name, translated, total, problems, replaced}"""
        code = check_name(name if isinstance(name, str) and len(name) <= 200 else '')
        if code is None:
            raise LangError('bad-name')
        if len(raw) > MAX_FILE:
            raise LangError('too-big')
        pk = parse(raw)
        if pk['error']:
            raise LangError(pk['error'])
        cat = self.catalog()
        n = sum(1 for k in pk['values'] if k in cat)
        if not n and not pk['meta']:
            raise LangError('empty')
        # 大文字小文字だけ違う記号は、今ある物の綴りにそろえる（Windows では同じファイル＝別の言語にしない）
        u = self.user()
        same = next((c for c in list(self.bundled()) + list(u) + [JA] if c.lower() == code.lower()), None)
        code = same or code
        try:
            os.makedirs(self.user_dir, exist_ok=True)
            dst = os.path.join(self.user_dir, code + '.json')
            replaced = code in u
            with open(dst + '.tmp', 'wb') as f:
                f.write(raw)
            os.replace(dst + '.tmp', dst)
        except OSError:
            raise LangError('write-failed')
        name = pk['meta'].get('lang.name') or BUILTIN_NAMES.get(code) or code
        return {'code': code, 'name': name[:META_SHOW], 'translated': n, 'total': len(cat),
                'problems': len(pk['problems']), 'replaced': replaced}

    def japanese(self):
        """{キー: 日本語}（コードから拾う＝core/i18n_keys.py。拾えなければ空）"""
        if not self.web_dir:
            return {}
        try:
            from . import i18n_keys
            return {k: v for k, v in i18n_keys.collect(self.web_dir)['keys'].items() if isinstance(v, str)}
        except Exception:   # 拾えない時もひな形は書く（注釈の日本語が空になるだけ）
            return {}

    def template(self, code, version=''):
        """訳す人に渡すひな形（パックと同じ形の 1 つの JSON）を利用者の置き場に書く → {name, keys}。
        キーごとに直前に注釈の行 "//<キー>": "ja: <日本語> ｜ en: <英語>"、値はその言語の今の訳か空（日本語は利用者の ja.json の訳だけ＝ふつうは空）。
        名前は template.<記号>.json（点が 2 つ＝パックとしては読まない・訳したら <記号>.json に変えればそのまま入れられる）"""
        if not isinstance(code, str) or not CODE_RE.fullmatch(code):
            raise LangError('bad-code')
        cat = sorted(self.catalog())
        ja = self.japanese()
        en = self.dict_for(EN)
        vals, meta = {}, {}
        for _, pk in self._own(code, with_bundled=code != JA):
            vals.update(pk['values'])
            meta.update(pk['meta'])
        doc = {
            '//about': 'blnext language pack template / 言語パックのひな形',
            '//howto': ('Fill in the empty values in your language, rename this file to <code>.json (e.g. ko.json) and install it from '
                        '"Settings" > "Language" > "Language packs…" (or put it in this folder). Lines starting with // are notes. '
                        'Do not use the "<" character. Keep {name} placeholders as they are. Keys are never shown. ／ '
                        '空の値を訳して、名前を <記号>.json（例 ko.json）に変え、設定の「表示言語」の［言語パック…］からインストールします'
                        '（このフォルダに置いても使えます）。// で始まる行は注釈。「<」は使えません。{name} の穴はそのまま残します。キーは画面に出ません。'),
            'lang.name': meta.get('lang.name', BUILTIN_NAMES[EN] if code == EN else ''),
            'lang.author': meta.get('lang.author', ''),
            'lang.for': version,
        }
        for k in cat:
            doc[NOTE + k] = 'ja: %s ｜ en: %s' % (ja.get(k, ''), en.get(k, ''))
            doc[k] = vals.get(k, '')
        fname = TEMPLATE.format(code=code)
        try:
            os.makedirs(self.user_dir, exist_ok=True)
            dst = os.path.join(self.user_dir, fname)
            with open(dst + '.tmp', 'w', encoding='utf-8') as f:
                f.write(json.dumps(doc, ensure_ascii=False, indent=1) + '\n')
            os.replace(dst + '.tmp', dst)
        except OSError:
            raise LangError('write-failed')
        return {'name': fname, 'keys': len(cat)}

    def open_dir(self):
        """パックのフォルダ（無ければ作る）の場所"""
        try:
            os.makedirs(self.user_dir, exist_ok=True)
        except OSError:
            raise LangError('write-failed')
        return self.user_dir
