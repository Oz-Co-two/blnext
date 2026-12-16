r"""公開版（GitHub に出す物）のコミットを、手元の public ブランチに作る。NLM と同じ分け方: NAS の master は全部の開発の履歴、
public ブランチは公開した版ごとに1コミットの積み重ね（GitHub の master には public を push する）。公開の検査もここで行う。

  .venv-build/Scripts/python.exe -X utf8 tools/make_public.py              検査が通れば「<版> 公開」のコミットとタグ <版> を public に作る
  .venv-build/Scripts/python.exe -X utf8 tools/make_public.py --check      作らずに、コミット済みの master から作る公開版の中身の検査だけ
  .venv-build/Scripts/python.exe -X utf8 tools/make_public.py --worktree   作業中のファイルの検査だけ（コミットの前に。いつもの単体テストも同じ検査を流す）
  --keep-dev <場所>   GitHub でマージされた変更と違っていても、開発の master の物で公開するファイル（取り込んだ上でわざと違えた物）

終了コード: 0＝通った（作った） / 1＝止めた（止める当たり・言葉の一覧が公開される形・許す一覧が壊れている・GitHub の取り込み忘れ・git の失敗） / 2＝引数の誤り。

- GitHub の上で訳の Pull Request をマージすると（CONTRIBUTING.md）、GitHub の master（手元では git fetch github の後の github/master）が手元の
  public より先に進む。その時は: ① 進んだ分で変わったファイルが、これから作る公開版の中身（＝開発の master から EXCLUDE を外した物）に入っているかを見て、
  入っていなければ止まる（取り込み忘れで訳を消さない・取り込んだ後に直した所は 3 方向の git merge-file で見る・わざと違えるファイルは --keep-dev）
  ② 新しい版のコミットの親を github/master にする（push が先へ進むだけになる）。github/master が public と食い違っている（どちらの先祖でもない）・
  もう GitHub に出した版を作り直そうとした時は止まる。--check も①を見る。git fetch github をしていない時の動きは前と同じ。ネットワークには触らない
  （fetch は人がする）。NLM・ANP の make_public.py と同じ（2026-12-13 の多言語の段 2 で写した。手順は docs/開発メモ/画面の共通.md の「訳の PR を取り込む」）。

- 中身は master のコミットの中身から EXCLUDE（notes/＝作者の調べ・プレイの記録、CLAUDE.local.md＝その場所と作者の数字）を外した物。
  作業中のフォルダ・ブランチ・index には触らない（別の index で組み立てる）。
- 版は web/js/version.js の APP_VERSION。public の先頭が同じ版の「公開」のコミットなら、作り直す（まだ push していない時だけ使うこと。
  push した後に同じ版を作り直すと、GitHub と食い違う）。
- push はしない（GitHub への公開は利用者の指示を得てから）。最後に送るコマンドを出す。
- 作者・コミッタは GitHub の noreply のアドレス（NLM の公開版と同じ）。公開の手順は CLAUDE.md の「配布の手順」。

公開の検査（--check・--worktree・作る時。中身の調べ方は同じ）:
- 見る物: --check と作る時は master から EXCLUDE を外した中身（外す物が入っていても止まる）。--worktree は作業中のファイル
  ＝git が管理している物と、まだ足していない .gitignore に無い物から EXCLUDE を外した物を、ディスクから読む。
- PC から読む値（止める）: この PC のユーザーのフォルダ（Users\<名前> の形でだけ）・PC の名前（4 字以上でありふれた語でない時）・
  NAS の場所（remote origin のホストと利用者名）・git のメールアドレス（noreply でない時）・設定のプレイヤー ID（config/ と blnext-app/config/）。
  値は動かした時に PC から読む（このファイルにも許す一覧にもテストにも書かない。どれも公開される）。全部のファイル（バイナリも）と
  ファイルの名前で、大文字小文字を区別せずに探す。
- 利用者の言葉（止める）: tools/public_words.local.txt（git の管理外。UTF-8・1 行 1 語・# で始まる行は説明）に書いた言葉。無ければ飛ばす。
  このファイルが git の管理に入っている・公開版の中身にある・.gitignore で外されていない時は、何も調べずに止まる（中身が公開されるため）。
- 形（テキストのファイルだけ）: 止める＝家の中の IP（ip。192.168.〜・10.〜・172.16〜31.〜。127.0.0.1 は当てない）・
  Users\<名前> と Users/<名前>（users。<名前>・%USERNAME% のような置き場と URL の中は当てない）・UNC（unc。\\<名前>\。
  コードの文字列の中の \\<名前>\\ は区切りなので当てない）・鍵らしい物（key。PEM の秘密鍵・GitHub・AWS・Slack・Anthropic・Google のキーの形）。
  見るだけ＝止めずに一覧に出す: ドライブから始まる場所（drive）・メールアドレスの形（email）。
- 許す一覧 tools/public_allow.json（git で管理＝公開される）: 形の当たりだけを消せる（PC から読む値・利用者の言葉は消せない）。
    {"allow": [{"path": "<ファイル。glob で ** と * が使える>", "kind": "ip|users|unc|key|drive|email",
                "text": "<当たった字にこの字が含まれる時だけ。省くとそのファイルのその種類を全部>", "why": "<なぜ公開してよいか>"}]}
  入れるのは、中身を読んで公開して困らないと言い切れる物だけ（テストの作り物の値・例として書いた物・見かけの当たり）。迷う物は入れない。
  path・kind・why の無い項目、値や言葉を消そうとした項目があれば止まる。許す一覧そのものは形の検査をしない（値と言葉は探す）。
- 結果には値を出さない: 種類の名前・ファイル・行だけ（ファイルの名前に値・言葉があれば [種類の名前] に置き換える）。
- make_release.py も、コマンドとして起動した時に --check を流す（止める当たりがあれば zip を作らない）。
- 見ない物: 画像に写った字・zip や exe の中・UTF-16 や cp932 のテキスト・git の履歴とコミットの説明・公開の後に足す物（リリースの添付・ノート）。
"""
import argparse, fnmatch, json, os, re, socket, subprocess, sys, tempfile
from pathlib import Path, PurePosixPath

if sys.platform == 'win32':
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding='utf-8')
        except Exception:
            pass

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE = ('notes', 'CLAUDE.local.md')
BRANCH = 'public'
SOURCE = 'master'
UPSTREAM = 'refs/remotes/github/master'   # GitHub の master（git fetch github で手元に来る）
AUTHOR = ('Oz-Co-two', '332386196+Oz-Co-two@users.noreply.github.com')
WORDS = 'tools/public_words.local.txt'   # 利用者の言葉の一覧（git の管理外・.gitignore 済み）
ALLOW = 'tools/public_allow.json'        # 形の当たりを理由付きで許す一覧（git で管理＝公開される）

# 形で探す物: 種類 → (画面の名前, 止めるか)。許す一覧で消せるのはこれだけ
SHAPES = {
    'ip': ('家の中の IP アドレス', True),
    'users': ('Users\\<名前> の場所', True),
    'unc': ('UNC の場所', True),
    'key': ('鍵らしい物', True),
    'drive': ('ドライブから始まる場所', False),
    'email': ('メールアドレスの形', False),
}
HOW_TO_FIX = ('直し方: 本当に公開して困る物は消す（もう公開した物は直さずに知らせる）。見かけの当たり（例・テストの作り物の値）は'
              f'理由を付けて {ALLOW} へ（PC から読む値・利用者の言葉は許せない）。全部の一覧は tools/make_public.py --worktree')
COMMON_HOSTS = {'localhost', 'desktop', 'laptop', 'computer', 'windows', 'server', 'home', 'user', 'admin', 'test', 'main',
                'master', 'local', 'public', 'default', 'mypc', 'my-pc', 'office', 'workstation'}
PLACEHOLDERS = {'username', 'user_name', 'user', 'yourname', 'your_name', 'you', 'name', 'public', 'default', 'all users',
                'ユーザー名', '名前', 'あなた', 'あなたの名前'}
NOT_TLD = {'png', 'jpg', 'jpeg', 'gif', 'svg', 'webp', 'ico', 'js', 'mjs', 'css', 'json', 'md', 'txt', 'py', 'html', 'woff',
           'woff2', 'ttf', 'otf', 'zip'}   # icon@2x.png のようなファイルの名前はメールではない
RX_IP = re.compile(r'(?<![\w.])(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|10\.\d{1,3})\.\d{1,3}\.\d{1,3}(?!\w|\.\d)', re.A)
RX_USERS = re.compile(r'(?<!\w)Users[\\/]+(<[^<>\r\n]{1,40}>|%\w+%|\$\{?[\w:]+\}?|[^\\/\s"\'`|*?<>:;,()\[\]{}]+)', re.I)
# UNC: 前の \ の数の半分が名前の後ろに続く物だけ（文書の \\<名前>\ と、コードの文字列の中で \ を 2 つずつ書いた形）
RX_UNC = re.compile(r'(?<![\\\w:.])(\\{2}|\\{4})([\w.$?-]+)(\\+)(?!\\)')
RX_KEY = re.compile(r'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----'
                    r'|(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,}|AKIA[0-9A-Z]{16}'
                    r'|xox[baprs]-[0-9A-Za-z-]{10,}|sk-ant-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35})(?![A-Za-z0-9_])')
RX_DRIVE = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z]:(?:\\{1,2}|/(?!/))[^\s"\'`<>|*?,;)\]（）、。]*')   # x:// は URL の形
RX_EMAIL_L = re.compile(r'[A-Za-z0-9][A-Za-z0-9._%+-]*\Z', re.A)   # @ の前（64 字まで）
RX_EMAIL_R = re.compile(r'(?:[A-Za-z0-9-]+\.)+([A-Za-z]{2,24})(?![\w-])', re.A)


class PublicError(Exception):
    pass


def git(repo, *args, env=None, input=None):
    # core.quotepath=false: 日本語のファイル名（notes/プレイ記録.md など）を引用符と ã… の形にせず、そのまま出させる
    p = subprocess.run(['git', '-C', str(repo), '-c', 'core.quotepath=false', *args], capture_output=True, text=True, encoding='utf-8',
                       env={**os.environ, **(env or {})}, input=input)
    if p.returncode != 0:
        raise PublicError('git %s: %s' % (' '.join(args[:3]), (p.stderr or p.stdout).strip()))
    return p.stdout.strip()


def git_bytes(repo, *args, input=None):
    """git の出力をバイト列のまま（ファイルの中身を読む時）"""
    p = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, input=input)
    if p.returncode != 0:
        raise PublicError('git %s: %s' % (' '.join(args[:3]), p.stderr.decode('utf-8', 'replace').strip()))
    return p.stdout


def ref(repo, name):
    """ref のコミット（無ければ None）"""
    p = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', '--quiet', name + '^{commit}'],
                       capture_output=True, text=True, encoding='utf-8')
    return p.stdout.strip() or None


def is_ancestor(repo, a, b):
    """a が b の先祖か（同じも含む）"""
    return subprocess.run(['git', '-C', str(repo), 'merge-base', '--is-ancestor', a, b], capture_output=True).returncode == 0


def _blob(repo, rev, path):
    """rev（コミットか tree）の中のファイルの blob（無ければ None）"""
    p = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', '--quiet', f'{rev}:{path}'], capture_output=True, text=True,
                       encoding='utf-8')
    return p.stdout.strip() or None


def _contains(repo, base_b, ours_b, theirs_b):
    """ours（これから作る公開版）が theirs（GitHub）の変更を含んでいるか。同じなら含む・違えば 3 方向に合わせて ours のままなら含む
    （取り込んだ後に開発の側で別の所を直したのはよい）"""
    if ours_b == theirs_b:
        return True
    if ours_b is None or theirs_b is None:
        return False
    with tempfile.TemporaryDirectory() as td:
        files = [Path(td) / n for n in ('ours', 'base', 'theirs')]
        for f, b in zip(files, (ours_b, base_b, theirs_b)):
            f.write_bytes(git_bytes(repo, 'cat-file', 'blob', b) if b else b'')
        p = subprocess.run(['git', 'merge-file', '-p', *map(str, files)], capture_output=True)
        return p.returncode == 0 and p.stdout == files[0].read_bytes()


def github_missing(repo, base, up, tree):
    """base から up（GitHub の master）までに変わったファイルのうち、tree（これから作る公開版）が含んでいない物 → [場所]"""
    out = git_bytes(repo, '-c', 'core.quotepath=false', 'diff', '--name-only', '--no-renames', '-z', base, up)
    paths = [s.decode('utf-8') for s in out.split(b'\0') if s]
    return [n for n in paths if not _contains(repo, _blob(repo, base, n), _blob(repo, tree, n), _blob(repo, up, n))]


def _onto_github(repo, version, tree, old, parent, up, keep_dev=(), check_only=False):
    """GitHub の master（up）が手元の public（old）より先に進んでいる時（訳の PR をマージした後）の新しい版の親＝up。
    食い違っている・この版をもう出している・GitHub の変更が公開版に入っていない（取り込み忘れ）時は止まる"""
    if not check_only and parent != old and is_ancestor(repo, old, up):
        raise PublicError(f'{version} はもう GitHub に出しています（{UPSTREAM} に入っている）。web/js/version.js の APP_VERSION を上げてから作ってください')
    if parent is None or not is_ancestor(repo, parent, up):
        raise PublicError(f'GitHub の master（{UPSTREAM} {up[:7]}）が手元の {BRANCH}（{old[:7]}）と食い違っています（どちらの先祖でもない）。'
                          f'GitHub の履歴と手元の {BRANCH} を確かめてください')
    miss = [n for n in github_missing(repo, parent, up, tree) if n not in keep_dev]
    if miss:
        short = UPSTREAM.split('/', 2)[-1]
        raise PublicError('GitHub でマージされた変更が、開発の master に入っていません（このまま作ると GitHub の中身が消えます）:\n  '
                          + '\n  '.join(miss)
                          + f'\n開発の {SOURCE} に取り込んでから作ってください（例 git checkout {short} -- <場所> → テスト → コミット・'
                            'docs/開発メモ/画面の共通.md「訳の PR を取り込む」）。取り込んだ上でわざと違えている物は --keep-dev <場所>')
    return up


def build_tree(repo, source=SOURCE, exclude=EXCLUDE):
    """source の中身から exclude を外した tree"""
    with tempfile.TemporaryDirectory() as td:
        env = {'GIT_INDEX_FILE': str(Path(td) / 'index')}
        git(repo, 'read-tree', source, env=env)
        git(repo, 'rm', '-r', '--cached', '--quiet', '--ignore-unmatch', '--', *exclude, env=env)
        return git(repo, 'write-tree', env=env)


def secrets(repo):
    """公開版に入っていてはいけない、この PC・作者に固有の文字の並び（名前, 値）"""
    name = Path.home().name   # C:\Users\<名前>。JSON などでは \\ で書かれていることもある
    out = [('この PC のユーザーのフォルダ', 'Users' + sep + name) for sep in ('\\', '/', '\\\\')]
    try:
        hosts = {os.environ.get('COMPUTERNAME') or '', socket.gethostname()}
    except OSError:
        hosts = {os.environ.get('COMPUTERNAME') or ''}
    out += [('この PC の名前', h) for h in sorted(hosts) if h.lower() not in COMMON_HOSTS]   # 4 字より短い物は下で外す
    origin = subprocess.run(['git', '-C', str(repo), 'remote', 'get-url', 'origin'], capture_output=True, text=True).stdout.strip()
    m = re.match(r'(?:\w+://)?(?:([^@/]+)@)?([^/:]+)', origin)
    if m and origin:
        if m.group(1):
            out.append(('NAS の利用者名', m.group(1)))
        out.append(('NAS の場所', m.group(2)))
    email = subprocess.run(['git', '-C', str(repo), 'config', 'user.email'], capture_output=True, text=True).stdout.strip()
    if email and not email.endswith('noreply.github.com'):
        out.append(('git のメールアドレス', email))
    for p in (Path(repo) / 'config' / 'settings.json', Path(repo) / 'blnext-app' / 'config' / 'settings.json'):
        try:
            pid = str(json.loads(p.read_text(encoding='utf-8')).get('player_id') or '')
        except (OSError, ValueError, AttributeError):
            continue
        if len(pid) >= 5:
            out.append(('設定のプレイヤー ID', pid))
    return [(k, v) for k, v in out if v and len(v) >= 4]


def load_words(repo):
    """利用者の言葉の一覧 → [(行, 言葉)]。ファイルが無ければ None（言葉の検査を飛ばす）"""
    p = Path(repo) / WORDS
    if not p.is_file():
        return None
    try:
        lines = p.read_text(encoding='utf-8-sig').splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise PublicError(f'{WORDS} が読めません（UTF-8 で保存し直す）: {type(e).__name__}')
    return [(i, w.strip()) for i, w in enumerate(lines, 1) if len(w.strip()) >= 2 and not w.strip().startswith('#')]


def words_guard(repo, tree=None):
    """利用者の言葉の一覧が公開される形なら理由（その時は何も調べずに止まる）"""
    head = f'利用者の言葉の一覧 {WORDS} '
    if git(repo, 'ls-files', '--cached', '--', WORDS):
        return head + f'が git の管理に入っています（git rm --cached {WORDS} で外す）。何も調べずに止めました'
    if tree and git(repo, 'ls-tree', '-r', '--name-only', tree, '--', WORDS):
        return head + 'が公開版の中身（コミット済みの master）に入っています。何も調べずに止めました'
    if (Path(repo) / WORDS).is_file() and subprocess.run(['git', '-C', str(repo), 'check-ignore', '-q', '--no-index', WORDS],
                                                         capture_output=True).returncode != 0:
        return head + 'が .gitignore で外されていません（git add で管理に入ってしまう）。何も調べずに止めました'
    return None


def load_allow(repo):
    """許す一覧の項目（無ければ []）。使えない項目があれば PublicError"""
    p = Path(repo) / ALLOW
    if not p.is_file():
        return []
    try:
        items = json.loads(p.read_text(encoding='utf-8')).get('allow', [])
    except (OSError, ValueError, AttributeError) as e:
        raise PublicError(f'{ALLOW} が読めません: {type(e).__name__}')
    for i, e in enumerate(items, 1):
        if not (isinstance(e, dict) and e.get('path') and e.get('kind') in SHAPES and str(e.get('why') or '').strip()):
            raise PublicError(f'{ALLOW} の allow の {i} 番目が使えません（path・why と、kind は {"・".join(SHAPES)} のどれか。'
                              'PC から読む値・利用者の言葉は許せない）')
    return items


def glob_match(pat, path):
    try:
        return PurePosixPath(path).full_match(pat)
    except AttributeError:   # Python 3.12 以前
        return fnmatch.fnmatch(path, pat.replace('**/', '*').replace('/**', '*'))


def _placeholder(name):
    """Users\\<名前> の名前が置き場・例の書き方（当てない）"""
    n = name.strip().lower()
    return not n or n[0] in '<%$*.…' or '…' in n or '...' in n or n in PLACEHOLDERS or set(n) <= set('x*_-')


def _in_url(text, s):
    """s の前の空白・引用符までに :// がある（URL の中の /users/…）"""
    i = s
    while i > 0 and s - i < 300 and text[i - 1] not in ' \t\r\n"\'`(<>=[':
        i -= 1
    return '://' in text[i:s]


def shape_hits(text):
    """テキストの形の当たり [(種類, 始めの位置, 当たった字)]"""
    out, paths = [], []
    for m in RX_IP.finditer(text):
        if all(int(x) <= 255 for x in m.group(0).split('.')):
            out.append(('ip', m.start(), m.group(0)))
    for m in RX_USERS.finditer(text):
        paths.append(m.span())   # 置き場の書き方の場所も、ドライブの場所に重ねて出さない
        if not _placeholder(m.group(1)) and not _in_url(text, m.start()):
            out.append(('users', m.start(), m.group(0)))
    if '\\\\' in text:
        for m in RX_UNC.finditer(text):
            name = m.group(2)
            if len(m.group(3)) * 2 == len(m.group(1)) and len(name) >= 2 and set(name) - set('?.'):   # \\?\ と \\.\ は場所の名前でない
                out.append(('unc', m.start(), m.group(0)))
    for m in RX_KEY.finditer(text):
        out.append(('key', m.start(), m.group(0)))
    for m in RX_DRIVE.finditer(text):
        if not any(s < m.end() and m.start() < e for s, e in paths):
            out.append(('drive', m.start(), m.group(0)))
    if '@' in text:
        for m in re.finditer('@', text):
            i = m.start()
            lm, rm = RX_EMAIL_L.search(text, max(0, i - 64), i), RX_EMAIL_R.match(text, i + 1)
            if not lm or not rm or rm.group(1).lower() in NOT_TLD:
                continue
            s = lm.start()
            if s > 0 and (text[s - 1].isalnum() or text[s - 1] in '._%+-'):
                continue
            out.append(('email', s, text[s:rm.end()]))
    return out


def _as_text(data):
    """UTF-8 のテキストなら文字列、バイナリなら None"""
    if b'\0' in data:
        return None
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return None


def scan(repo, files, extra=()):
    """files＝[(パス, 中身のバイト列)] の検査 → (止める, 見るだけ) の文の一覧。文には値を出さない（種類の名前・ファイル・行だけ）"""
    words = load_words(repo)
    needles = [*secrets(repo), *extra, *((f'利用者の言葉（一覧の {n} 行目）', w) for n, w in (words or []))]
    needles = [(label, v, v.encode('utf-8').lower()) for label, v in needles if v]
    allow = load_allow(repo)
    stops, views = {}, {}   # 文 → None（同じ文は 1 つにし、見つけた順に並べる）

    def shown(path):   # ファイルの名前に値・言葉があれば [種類の名前] に置き換える
        for label, v, _ in needles:
            path = re.sub(re.escape(v), lambda _m: f'[{label}]', path, flags=re.I)
        return path

    for path, data in files:
        where = shown(path)
        low_path = path.encode('utf-8', 'surrogateescape').lower()
        text, low = _as_text(data), data.lower()
        for label, _, b in needles:
            if b in low_path:
                stops[f'{label}がファイルの名前に入っている: {where}'] = None
            i = low.find(b)
            while i >= 0:
                line = data.count(b'\n', 0, i) + 1
                stops[f'{label}が入っている: ' + (f'{where}:{line}' if text is not None else f'{where}（バイナリ）')] = None
                i = low.find(b, i + 1)
        if text is None or path == ALLOW:   # 許す一覧は当たった字を書き写す所なので、形では探さない
            continue
        for kind, s, hit in shape_hits(text):
            if any(e['kind'] == kind and glob_match(e['path'], path) and (e.get('text') is None or e['text'] in hit) for e in allow):
                continue
            name, stop = SHAPES[kind]
            line = text.count('\n', 0, s) + 1
            if stop:
                stops[f'{name}が入っている: {where}:{line}'] = None
            else:
                views[f'{name}: {where}:{line}'] = None
    return list(stops), list(views)


def tree_files(repo, tree):
    """tree の中のファイル → [(パス, 中身のバイト列)]"""
    ents = []
    for rec in git_bytes(repo, 'ls-tree', '-r', '-z', tree).split(b'\0'):
        if rec:
            meta, path = rec.split(b'\t', 1)
            _, typ, oid = meta.split()
            if typ == b'blob':
                ents.append((path.decode('utf-8', 'surrogateescape'), oid))
    if not ents:
        return []
    out = git_bytes(repo, 'cat-file', '--batch', input=b''.join(oid + b'\n' for _, oid in ents))
    res, i = [], 0
    for path, _ in ents:   # 「<oid> blob <大きさ>\n<中身>\n」が並ぶ
        j = out.index(b'\n', i)
        size = int(out[i:j].split()[2])
        res.append((path, out[j + 1:j + 1 + size]))
        i = j + 1 + size + 1
    return res


def worktree_files(repo, exclude=EXCLUDE):
    """作業中のファイル（git が管理している物と、まだ足していない .gitignore に無い物。exclude は外す）→ [(パス, 中身)]"""
    names = {p.decode('utf-8', 'surrogateescape') for p in git_bytes(repo, 'ls-files', '-z', '-co', '--exclude-standard').split(b'\0') if p}
    res = []
    for n in sorted(names):
        f = Path(repo) / n
        if any(n == e or n.startswith(e + '/') for e in exclude) or not f.is_file():   # 消したが git にはまだある物は読めない
            continue
        res.append((n, f.read_bytes()))
    return res


def check_tree(repo, tree, exclude=EXCLUDE, extra=(), views=None):
    """公開版の tree の検査。止める問題の一覧（無ければ []）。views に list を渡すと見るだけの当たりを足す"""
    guard = words_guard(repo, tree)
    if guard:
        return [guard]
    bad = []
    names = git(repo, 'ls-tree', '-r', '--name-only', tree).splitlines()
    for n in names:
        if any(n == e or n.startswith(e + '/') for e in exclude):
            bad.append('外すはずの物が入っている: ' + n)
    stops, vs = scan(repo, tree_files(repo, tree), extra)
    if views is not None:
        views.extend(vs)
    return bad + stops


def check_worktree(repo=ROOT, exclude=EXCLUDE, extra=()):
    """作業中のファイルの検査 → (止める, 見るだけ) の文の一覧"""
    guard = words_guard(repo)
    if guard:
        return [guard], []
    return scan(repo, worktree_files(repo, exclude), extra)


def make(repo, version, check_only=False, extra=(), views=None, keep_dev=(), upstream=UPSTREAM):
    """public に「<版> 公開」のコミットとタグを作る。返り値は (コミット, 作ったか)。views に list を渡すと見るだけの当たりを足す。
    GitHub の master（upstream・手元にあれば）が public より先に進んでいれば、取り込み忘れを確かめてから、その上に作る（--check も確かめる）"""
    if not ref(repo, SOURCE):
        raise PublicError(f'{SOURCE} がありません')
    tree = build_tree(repo)
    bad = check_tree(repo, tree, extra=extra, views=views)
    if bad:
        raise PublicError('公開版に入れてはいけない物があります:\n  ' + '\n  '.join(bad) + '\n' + HOW_TO_FIX)
    msg = f'{version} 公開'
    old = ref(repo, BRANCH)
    parent = old
    if old and git(repo, 'log', '-1', '--format=%s', old) == msg:   # まだ push していない同じ版を作り直す
        parent = ref(repo, old + '^')
    up = ref(repo, upstream) if old else None
    if up and up != old and not is_ancestor(repo, up, old):          # GitHub が先に進んでいる（か食い違っている）時だけ
        parent = _onto_github(repo, version, tree, old, parent, up, keep_dev, check_only)
    if check_only:
        return None, False
    if parent and git(repo, 'rev-parse', parent + '^{tree}') == tree:
        raise PublicError(f'公開版の中身が前の公開（{BRANCH}）と同じです。版を上げてから作ってください')
    env = {'GIT_AUTHOR_NAME': AUTHOR[0], 'GIT_AUTHOR_EMAIL': AUTHOR[1], 'GIT_COMMITTER_NAME': AUTHOR[0], 'GIT_COMMITTER_EMAIL': AUTHOR[1]}
    args = ['commit-tree', tree, *(['-p', parent] if parent else []), '-F', '-']
    new = git(repo, *args, env=env, input=msg + '\n')
    git(repo, 'update-ref', 'refs/heads/' + BRANCH, new, *([old] if old else []))
    if ref(repo, 'refs/tags/' + version):
        git(repo, 'tag', '-d', version)
    git(repo, 'tag', '-a', version, new, '-m', version, env=env)
    return new, True


def _print_views(views):
    if views:
        print(f'見るだけの当たり（{len(views)} 件。止めない。公開して困らないか見て、見かけの物は {ALLOW} に理由を付けて足せる）:')
        for v in views:
            print('  ' + v)
    sys.stdout.flush()   # 後の「止めました」（標準エラー）より前に出す


def main(argv=None):
    ap = argparse.ArgumentParser(description='公開版を作る・公開の検査（使い方はこのファイルの頭）')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--check', action='store_true', help='作らずに、コミット済みの master から作る公開版の中身の検査だけ')
    g.add_argument('--worktree', action='store_true', help='作業中のファイルの検査だけ')
    ap.add_argument('--keep-dev', action='append', default=[], metavar='PATH',
                    help='GitHub でマージされた変更と違っていても、開発の master の物で公開するファイル（取り込んだ上でわざと違えた物）')
    a = ap.parse_args(argv)
    try:
        words = load_words(ROOT)
    except PublicError as e:
        print('止めました: ' + str(e), file=sys.stderr)
        return 1
    print('利用者の言葉の一覧: ' + (f'{len(words)} 語を探します' if words is not None else f'{WORDS} が無いので、言葉の検査は飛ばします'),
          flush=True)
    if a.worktree:
        try:
            bad, views = check_worktree(ROOT)
        except PublicError as e:
            print('止めました: ' + str(e), file=sys.stderr)
            return 1
        _print_views(views)
        if bad:
            print('止めました: 作業中のファイルに、公開してはいけない物があります:\n  ' + '\n  '.join(bad) + '\n' + HOW_TO_FIX, file=sys.stderr)
            return 1
        print(f'検査は通りました（作業中のファイル（{", ".join(EXCLUDE)} を外した物）に、止める当たりはありません）')
        return 0
    sys.path.insert(0, str(ROOT))
    from core.version import app_version
    ver = app_version(str(ROOT))
    if not re.fullmatch(r'v\d+\.\d+\.\d+', ver or ''):
        print(f'APP_VERSION（{ver!r}）が読めません', file=sys.stderr)
        return 1
    views = []
    try:
        new, made = make(ROOT, ver, check_only=a.check, views=views, keep_dev=tuple(a.keep_dev))
    except PublicError as e:
        _print_views(views)
        print('止めました: ' + str(e), file=sys.stderr)
        return 1
    _print_views(views)
    if not made:
        up, old = ref(ROOT, UPSTREAM), ref(ROOT, BRANCH)
        gh = ('github/master は手元に無い（git fetch github をしていない）' if not up
              else f'GitHub の master（{up[:7]}）は手元の {BRANCH} と同じか後ろ' if old and is_ancestor(ROOT, up, old)
              else f'先に進んだ GitHub の master（{up[:7]}）の変更は {SOURCE} に取り込み済み')
        print(f'検査は通りました（{SOURCE} から {", ".join(EXCLUDE)} を外した中身に、止める当たりはありません・{gh}）')
        return 0
    print(f'{BRANCH} に「{ver} 公開」（{new[:7]}）とタグ {ver} を作りました（{", ".join(EXCLUDE)} は外した・'
          f'親 {git(ROOT, "rev-parse", "--short", new + "^") if ref(ROOT, new + "^") else "なし"}）。')
    print('（GitHub で訳の Pull Request をマージした後は、先に git fetch github をしてから作ると、github/master の上に作り、'
          '取り込み忘れも確かめます＝docs/開発メモ/画面の共通.md「訳の PR を取り込む」）')
    print('GitHub に出す時（利用者の指示を得てから）:')
    print(f'  git push github {BRANCH}:master && git push github {ver}')
    print(f'  git push origin {BRANCH} {ver}   （NAS にも残す）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
