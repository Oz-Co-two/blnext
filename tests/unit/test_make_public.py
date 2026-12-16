# 公開版を作る道具（tools/make_public.py）。一時的な git のリポジトリで、外す物（notes/・CLAUDE.local.md）・個人の情報の検査・
# public の積み重ね方（版ごとに1コミット・同じ版は作り直す）を確かめる。後半は公開の検査（形・利用者の言葉の一覧・許す一覧・
# 作業中のファイル・結果に値を出さない）と、本物のリポジトリの作業中のファイルの検査（いつも回る）。
# ここに書く値は作り物だけ（形の当たりは tools/public_allow.json で許してある 10.0.0.5・someone・server・example.com だけを使い、
# 鍵の形はその場で組み立てる）。本物の値・言葉はここに書かない
import json, subprocess, sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import make_public as mp  # noqa: E402


def run(repo, *args):
    return subprocess.run(['git', '-C', str(repo), '-c', 'core.quotepath=false', *args], capture_output=True, text=True, encoding='utf-8', check=True).stdout.strip()


def commit(repo, files, msg='c'):
    for name, text in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')
    run(repo, 'add', '-A')
    run(repo, 'commit', '-q', '-m', msg)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / 'repo'
    r.mkdir()
    run(r, 'init', '-q', '-b', 'master')
    run(r, 'config', 'user.name', 'dev')
    run(r, 'config', 'user.email', 'dev@example.com')
    commit(r, {'app.py': 'print(1)\n', 'notes/プレイ記録.md': '作者の記録\n', 'CLAUDE.local.md': 'ローカル\n', 'CLAUDE.md': '公開\n'})
    monkeypatch.setattr(mp, 'secrets', lambda repo: [('テストの秘密', 'SECRET-123')])
    return r


def files(repo, rev):
    return sorted(run(repo, 'ls-tree', '-r', '--name-only', rev).splitlines())


def test_public_leaves_out_notes_and_local(repo):
    new, made = mp.make(repo, 'v1.0.0')
    assert made and files(repo, 'public') == ['CLAUDE.md', 'app.py']
    assert files(repo, 'master') == ['CLAUDE.local.md', 'CLAUDE.md', 'app.py', 'notes/プレイ記録.md']   # master は変えない
    assert run(repo, 'log', '-1', '--format=%s|%an|%ae', 'public') == 'v1.0.0 公開|%s|%s' % mp.AUTHOR
    assert run(repo, 'rev-parse', 'v1.0.0^{commit}') == new and run(repo, 'cat-file', '-t', 'v1.0.0') == 'tag'   # 注釈付きのタグ
    assert run(repo, 'rev-list', '--count', 'public') == '1'          # 開発の履歴を持たない
    assert run(repo, 'status', '--porcelain') == ''                    # 作業中のフォルダ・index は触らない


def test_versions_stack_and_same_version_is_redone(repo):
    first, _ = mp.make(repo, 'v1.0.0')
    commit(repo, {'app.py': 'print(2)\n'})
    again, _ = mp.make(repo, 'v1.0.0')                     # まだ push していない同じ版は作り直す（積まない）
    assert run(repo, 'rev-list', '--count', 'public') == '1' and again != first
    assert run(repo, 'rev-parse', 'v1.0.0^{commit}') == again
    commit(repo, {'app.py': 'print(3)\n', 'notes/x.md': 'x\n'})
    nxt, _ = mp.make(repo, 'v1.0.1')
    assert run(repo, 'rev-list', '--count', 'public') == '2' and run(repo, 'rev-parse', nxt + '^') == again
    assert files(repo, 'public') == ['CLAUDE.md', 'app.py']


def test_same_content_is_refused(repo):
    mp.make(repo, 'v1.0.0')
    commit(repo, {'notes/y.md': 'メモだけ足した\n'})        # 公開版の中身は変わらない
    with pytest.raises(mp.PublicError, match='同じです'):
        mp.make(repo, 'v1.0.1')


def test_personal_info_stops(repo):
    commit(repo, {'core/x.py': '# 場所は secret-123 の下\n'})
    with pytest.raises(mp.PublicError) as e:
        mp.make(repo, 'v1.0.0')
    assert 'テストの秘密が入っている: core/x.py' in str(e.value)
    assert mp.ref(repo, 'public') is None                   # 何も作らない
    commit(repo, {'core/x.py': '# 直した\n', 'notes/z.md': 'SECRET-123 はメモの中なら良い\n'})
    mp.make(repo, 'v1.0.0')


def test_check_only_makes_nothing(repo):
    assert mp.make(repo, 'v1.0.0', check_only=True) == (None, False)
    assert mp.ref(repo, 'public') is None


def test_secrets_read_from_this_pc(tmp_path, monkeypatch):
    # 調べる値はこの PC から読む: ユーザーのフォルダ・remote origin のホストと利用者名・メールアドレス・設定のプレイヤー ID
    r = tmp_path / 'r'
    r.mkdir()
    run(r, 'init', '-q', '-b', 'master')
    run(r, 'remote', 'add', 'origin', 'ssh://someone@10.0.0.5/vol/git/x.git')
    run(r, 'config', 'user.email', 'me@example.com')
    (r / 'config').mkdir()
    (r / 'config' / 'settings.json').write_text('{"player_id": "76561190000000000"}', encoding='utf-8')
    monkeypatch.setattr(mp.Path, 'home', staticmethod(lambda: Path('C:/Users/someone')))
    values = dict((v, k) for k, v in mp.secrets(r))
    assert values['Users\\someone'] == values['Users/someone'] == 'この PC のユーザーのフォルダ'
    assert values['someone'] == 'NAS の利用者名' and values['10.0.0.5'] == 'NAS の場所'
    assert values['me@example.com'] == 'git のメールアドレス' and values['76561190000000000'] == '設定のプレイヤー ID'


def test_check_finds_left_files(repo):
    # 外すはずの物（日本語の名前も）が入っていれば見つける
    bad = mp.check_tree(repo, run(repo, 'rev-parse', 'master^{tree}'))
    assert '外すはずの物が入っている: notes/プレイ記録.md' in bad and '外すはずの物が入っている: CLAUDE.local.md' in bad


# ---- GitHub で訳の PR をマージした後（github/master が手元の public より先に進んでいる。多言語の段 2・2026-12-13。NLM の test_make_public.py から） ----

TR1 = '| Language | Code |\n|---|---|\n| English | `en` |\n'
TR2 = TR1 + '| XX | `xx` |\n'


def github_merge(repo, files, msg='Merge pull request #1'):
    """GitHub で PR をマージした事にする: public の先頭の上にコミットを作り、refs/remotes/github/master に置く（手元の master・public は動かさない）"""
    wt = repo.parent / ('gh-%d' % len(run(repo, 'worktree', 'list').splitlines()))
    run(repo, 'worktree', 'add', '-q', '--detach', str(wt), run(repo, 'rev-parse', mp.BRANCH))
    commit(wt, files, msg)
    c = run(wt, 'rev-parse', 'HEAD')
    run(repo, 'update-ref', mp.UPSTREAM, c)
    run(repo, 'worktree', 'remove', '--force', str(wt))
    return c


def parent(repo, c):
    return run(repo, 'rev-parse', c + '^')


@pytest.fixture
def pub(repo):
    """最初の公開（v1.0.0）を作った後のリポジトリ（TRANSLATORS.md と web/lang/en.json がある）"""
    commit(repo, {'TRANSLATORS.md': TR1, 'web/lang/en.json': '{"a": "A"}\n'})
    mp.make(repo, 'v1.0.0')
    return repo


def test_no_github_ref_same_as_before(pub):
    # GitHub の ref が無い・public と同じ・public より後ろ: 前と同じ（親は手元の public・まだ push していない同じ版は作り直す）
    old = run(pub, 'rev-parse', mp.BRANCH)
    commit(pub, {'app.py': 'print(2)\n'})
    new, made = mp.make(pub, 'v1.0.1')
    assert made and parent(pub, new) == old
    run(pub, 'update-ref', mp.UPSTREAM, old)                  # GitHub は 1 つ前（まだ push していない）
    commit(pub, {'app.py': 'print(3)\n'})
    new2, _ = mp.make(pub, 'v1.0.1')                          # まだ push していない同じ版を作り直す＝親は前の公開
    assert parent(pub, new2) == old
    run(pub, 'update-ref', mp.UPSTREAM, new2)                 # GitHub と同じ
    commit(pub, {'app.py': 'print(4)\n'})
    new3, _ = mp.make(pub, 'v1.0.2')
    assert parent(pub, new3) == new2


def test_github_ahead_not_imported_stops(pub):
    # GitHub でマージした訳が開発の master に無い（取り込み忘れ）は止まって場所を出す（検査だけでも）
    github_merge(pub, {'web/lang/xx.json': '{"a": "X"}\n', 'TRANSLATORS.md': TR2})
    commit(pub, {'app.py': 'print(2)\n'})
    for kw in ({}, {'check_only': True}):
        with pytest.raises(mp.PublicError) as e:
            mp.make(pub, 'v1.0.1', **kw)
        assert 'web/lang/xx.json' in str(e.value) and 'TRANSLATORS.md' in str(e.value)


def test_github_ahead_imported_builds_on_github(pub):
    # 取り込んでいれば GitHub の master の上に作る（push は先へ進むだけ）。notes/ などは外したまま
    up = github_merge(pub, {'web/lang/xx.json': '{"a": "X"}\n', 'TRANSLATORS.md': TR2})
    commit(pub, {'web/lang/xx.json': '{"a": "X"}\n', 'TRANSLATORS.md': TR2, 'app.py': 'print(2)\n', 'notes/n.md': 'メモ\n'})
    old = run(pub, 'rev-parse', mp.BRANCH)
    assert mp.make(pub, 'v1.0.1', check_only=True) == (None, False)
    new, made = mp.make(pub, 'v1.0.1')
    assert made and parent(pub, new) == up and mp.is_ancestor(pub, old, new)
    assert files(pub, new) == ['CLAUDE.md', 'TRANSLATORS.md', 'app.py', 'web/lang/en.json', 'web/lang/xx.json']


def test_imported_then_edited_elsewhere_is_ok(pub):
    # 取り込んだ後に開発の側で別の所を直した（3 方向で GitHub の変更を含む）ならよい
    up = github_merge(pub, {'TRANSLATORS.md': TR2})
    commit(pub, {'TRANSLATORS.md': '# Translators\n\n' + TR2})
    new, _ = mp.make(pub, 'v1.0.1')
    assert parent(pub, new) == up


def test_conflicting_edit_needs_keep_dev(pub):
    # GitHub で足した行を開発の側で書き換えた物は止まる・--keep-dev で開発の物を使う
    up = github_merge(pub, {'TRANSLATORS.md': TR1 + '| XX | `xx` |  |\n'})
    commit(pub, {'TRANSLATORS.md': TR1 + '| XX | `xx` | v1.0.1 |\n'})
    with pytest.raises(mp.PublicError):
        mp.make(pub, 'v1.0.1')
    new, _ = mp.make(pub, 'v1.0.1', keep_dev=('TRANSLATORS.md',))
    assert parent(pub, new) == up


def test_diverged_stops(pub):
    # GitHub の master が手元の public と関係の無い履歴なら止まる
    other = run(pub, 'commit-tree', run(pub, 'rev-parse', 'master^{tree}'), '-m', 'elsewhere')
    run(pub, 'update-ref', mp.UPSTREAM, other)
    commit(pub, {'app.py': 'print(2)\n'})
    with pytest.raises(mp.PublicError, match='食い違って'):
        mp.make(pub, 'v1.0.1')


def test_same_version_already_on_github_stops(pub):
    # 出した版の上で GitHub が進んだのに版を上げていない（同じ版を作り直すと GitHub と食い違う）は止まる
    github_merge(pub, {'web/lang/xx.json': '{"a": "X"}\n'})
    commit(pub, {'web/lang/xx.json': '{"a": "X"}\n'})
    with pytest.raises(mp.PublicError, match='もう GitHub に出しています'):
        mp.make(pub, 'v1.0.0')


def test_unpushed_version_rebuilt_after_fetch(pub):
    # 先に作った版の push が弾かれ（GitHub が進んでいた）、fetch して作り直す時は GitHub の上に作る
    commit(pub, {'app.py': 'print(2)\n'})
    mp.make(pub, 'v1.0.1')                                    # まだ push していない
    made = run(pub, 'rev-parse', mp.BRANCH)
    run(pub, 'update-ref', 'refs/heads/' + mp.BRANCH, parent(pub, made))
    up = github_merge(pub, {'web/lang/xx.json': '{"a": "X"}\n'})
    run(pub, 'update-ref', 'refs/heads/' + mp.BRANCH, made)
    commit(pub, {'web/lang/xx.json': '{"a": "X"}\n'})
    new, _ = mp.make(pub, 'v1.0.1')
    assert parent(pub, new) == up


def test_real_repo_ships_translation_files():
    # 訳の受け付けの文書・ワークフロー・道具は公開版に入る（EXCLUDE に掛からない・.gitignore で外れていない）
    root = Path(__file__).resolve().parents[2]
    names = {n for n, _ in mp.worktree_files(root)}
    for n in ('CONTRIBUTING.md', 'TRANSLATORS.md', '.github/workflows/langpack.yml', '.github/pull_request_template.md',
              'docs/language-packs.md', 'docs/language-packs.en.md', 'README.en.md', 'CHANGELOG.en.md',
              'tools/i18n/langcheck.py', 'tools/i18n/packcheck.py', 'tools/i18n/checked/en.json'):
        assert n in names, n


# ---- 公開の検査（形・利用者の言葉の一覧・許す一覧・作業中のファイル） ----

IGNORE_WORDS = {'.gitignore': '/' + mp.WORDS + '\n'}


def write(repo, files):
    for name, data in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data, encoding='utf-8')


def test_shapes_stop_and_view(repo):
    # 形で探す: 止める＝家の中の IP・Users\<名前>・UNC・鍵らしい物、見るだけ＝ドライブから始まる場所・メールの形（テキストのファイルだけ）
    ips = ['%d.%d.%d.%d' % t for t in ((10, 1, 2, 3), (192, 168, 0, 10), (172, 16, 0, 1), (172, 31, 255, 255))]
    key = 'gh' + 'p_' + 'Ab12' * 9                      # 鍵の形はその場で組み立てる（このファイルに形そのものを書かない）
    pem = '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----'
    write(repo, {
        'a.py': '\n'.join('# ' + ip for ip in ips) + '\n',
        'b.md': 'C:/Users/someone/x\nUsers\\<名前>\\x と %USERPROFILE% と C:\\Users\\%USERNAME%\\x\n\\\\server\\share\n',
        'c.txt': key + '\n' + pem + '\n',
        'd.txt': '127.0.0.1 と 172.32.0.1 と 1.10.0.0.5 と v10.0.19045 と https://example.com/users/someone と \\\\?\\x\n'
                 'D:/Games/x と me@example.com と icon@2x.png と %s://host\n',
    })
    bad, views = mp.check_worktree(repo)
    assert bad == [*('家の中の IP アドレスが入っている: a.py:%d' % n for n in (1, 2, 3, 4)),
                   'Users\\<名前> の場所が入っている: b.md:1', 'UNC の場所が入っている: b.md:3',
                   '鍵らしい物が入っている: c.txt:1', '鍵らしい物が入っている: c.txt:2']
    assert views == ['ドライブから始まる場所: d.txt:2', 'メールアドレスの形: d.txt:2']   # d.txt の 1 行目（置き場・URL・127.0.0.1 など）は当たらない


def test_code_string_separators_are_not_unc(repo):
    # コードの文字列の中の「\ 2 つ・名前・\ 2 つ」はただの区切り（'\\Playlists\\'）。\ を 2 つずつ書いた UNC（'\\\\server\\x'）は当てる
    write(repo, {'a.js': "const p = dir + '\\\\Playlists\\\\';\n", 'b.py': "p = '\\\\\\\\server\\\\x'\n"})
    assert mp.check_worktree(repo) == (['UNC の場所が入っている: b.py:1'], [])


def test_allow_list_clears_shapes_only(repo):
    # 許す一覧で消せるのは形の当たりだけ（text はその字を含む当たりだけ）。PC から読む値・利用者の言葉は消せない
    write(repo, {'t/x.py': '# 10.0.0.50 と SECRET-123\n# 10.0.0.5\n# Users/someone\n'})
    allow = [{'path': 't/*.py', 'kind': 'ip', 'text': '10.0.0.50', 'why': 'テストの作り物'},
             {'path': '**', 'kind': 'users', 'why': 'テストの作り物'}]
    write(repo, {mp.ALLOW: json.dumps({'allow': allow}, ensure_ascii=False)})
    assert mp.check_worktree(repo) == (['テストの秘密が入っている: t/x.py:1', '家の中の IP アドレスが入っている: t/x.py:2'], [])
    for bad in ({'path': '**', 'kind': 'テストの秘密', 'why': 'x'}, {'path': '**', 'kind': 'word', 'why': 'x'},
                {'path': '**', 'kind': 'ip'}, {'kind': 'ip', 'why': 'x'}):   # 値・言葉を消そうとした・why や path の無い項目は止まる
        write(repo, {mp.ALLOW: json.dumps({'allow': [bad]}, ensure_ascii=False)})
        with pytest.raises(mp.PublicError, match='使えません'):
            mp.check_worktree(repo)
    write(repo, {mp.ALLOW: '{壊れている'})
    with pytest.raises(mp.PublicError, match='読めません'):
        mp.make(repo, 'v1.0.0', check_only=True)


def test_words_list(repo):
    # 利用者の言葉の一覧（git の管理外）に書いた言葉を、大文字小文字を区別せずに探す。# で始まる行は説明。一覧が無ければ飛ばす
    write(repo, {'core/y.py': '# owlname\nx = 1\n# 梟商店の kestrel\n'})
    assert mp.check_worktree(repo) == ([], [])
    write(repo, {**IGNORE_WORDS, mp.WORDS: '# 探す言葉（この行は探さない: kestrel）\nOwlName\n梟商店\n'})
    want = ['利用者の言葉（一覧の 2 行目）が入っている: core/y.py:1', '利用者の言葉（一覧の 3 行目）が入っている: core/y.py:3']
    assert mp.check_worktree(repo) == (want, [])
    run(repo, 'add', '-A')
    run(repo, 'commit', '-q', '-m', 'c')
    assert run(repo, 'ls-files', mp.WORDS) == ''        # 一覧は .gitignore で外れている
    with pytest.raises(mp.PublicError) as e:
        mp.make(repo, 'v1.0.0')
    assert want[0] in str(e.value) and mp.ref(repo, 'public') is None


def test_words_list_in_git_stops_before_checking(repo):
    # 一覧が公開される形（.gitignore に無い・git の管理に入っている・master に入っている）なら、何も調べずに止まる
    write(repo, {mp.WORDS: 'OwlName\n', 'x.txt': 'OwlName と 10.0.0.5\n'})
    bad, views = mp.check_worktree(repo)
    assert len(bad) == 1 and '.gitignore で外されていません' in bad[0] and views == []
    run(repo, 'add', '-f', mp.WORDS)
    bad, _ = mp.check_worktree(repo)
    assert len(bad) == 1 and 'git の管理に入っています' in bad[0]
    run(repo, 'commit', '-q', '-m', 'words')
    with pytest.raises(mp.PublicError, match='git の管理に入っています'):
        mp.make(repo, 'v1.0.0')
    run(repo, 'rm', '-q', '--cached', mp.WORDS)
    write(repo, IGNORE_WORDS)
    with pytest.raises(mp.PublicError, match='公開版の中身'):   # index から外しても、コミット済みの master にあれば止まる
        mp.make(repo, 'v1.0.0', check_only=True)
    assert mp.ref(repo, 'public') is None


def test_worktree_reads_files_on_disk(repo):
    # 作業中のファイル: 管理している物（直した中身）と、まだ足していない物を見る。.gitignore の物と EXCLUDE は見ない
    write(repo, {'app.py': 'print("secret-123")\n', 'new.py': 'SECRET-123\n', '.gitignore': 'out/\n', 'out/log.txt': 'SECRET-123\n',
                 'notes/m.md': 'SECRET-123\n', 'CLAUDE.local.md': 'SECRET-123\n'})
    assert mp.check_worktree(repo) == (['テストの秘密が入っている: app.py:1', 'テストの秘密が入っている: new.py:1'], [])
    assert mp.make(repo, 'v1.0.0', check_only=True) == (None, False)   # コミット済みの master はまだ入っていない


def test_binary_files_are_checked_for_values_only(repo):
    # バイナリ（画像・フォントなど）は値と言葉だけを探す（形は探さない）
    write(repo, {'img.png': b'\x89PNG\0\0 10.0.0.5 Users/someone SECRET-123 \0', 'ok.png': b'\x89PNG\0 10.0.0.5 \0'})
    assert mp.check_worktree(repo) == (['テストの秘密が入っている: img.png（バイナリ）'], [])


def test_make_stops_on_shapes_and_lists_views(repo):
    commit(repo, {'web/x.js': "const p = 'D:/Games/x';\n", 'core/n.py': '# 10.0.0.5\n'})
    views = []
    with pytest.raises(mp.PublicError, match=r'家の中の IP アドレスが入っている: core/n\.py:1'):
        mp.make(repo, 'v1.0.0', views=views)
    assert views == ['ドライブから始まる場所: web/x.js:1'] and mp.ref(repo, 'public') is None


def test_results_do_not_show_values(repo, monkeypatch, capsys):
    # 結果（画面・例外の文）には値を出さない: 種類の名前・ファイル・行だけ。ファイルの名前に値・言葉があれば [種類の名前] に置き換える
    monkeypatch.setattr(mp, 'secrets', lambda repo: [('テストの秘密', 'Secret-123'), ('この PC の名前', 'OWLBOX-77')])
    write(repo, {**IGNORE_WORDS, mp.WORDS: 'OwlName\n', 'docs/secret-123の場所.md': 'owlbox-77\n', 'owlname/x.py': 'OWLNAME\n',
                 'z.md': '10.0.0.5\n'})
    bad, views = mp.check_worktree(repo)
    assert 'テストの秘密がファイルの名前に入っている: docs/[テストの秘密]の場所.md' in bad
    assert 'この PC の名前が入っている: docs/[テストの秘密]の場所.md:1' in bad
    assert '利用者の言葉（一覧の 1 行目）がファイルの名前に入っている: [利用者の言葉（一覧の 1 行目）]/x.py' in bad
    monkeypatch.setattr(mp, 'ROOT', repo)
    assert mp.main(['--worktree']) == 1
    out = capsys.readouterr()
    shown = '\n'.join([*bad, *views, out.out, out.err])
    assert '家の中の IP アドレスが入っている: z.md:1' in shown
    for v in ('secret-123', 'owlbox-77', 'owlname', '10.0.0.5'):
        assert v not in shown.lower()


def test_pc_name_is_read_from_this_pc(tmp_path, monkeypatch):
    # PC の名前も PC から読んで探す（4 字以上でありふれた語でない時だけ）
    r = tmp_path / 'r'
    r.mkdir()
    run(r, 'init', '-q', '-b', 'master')
    monkeypatch.setenv('COMPUTERNAME', 'OWLBOX-77')
    monkeypatch.setattr(mp.socket, 'gethostname', lambda: 'owlbox-77')
    assert ('この PC の名前', 'OWLBOX-77') in mp.secrets(r)
    monkeypatch.setenv('COMPUTERNAME', 'DESKTOP')
    monkeypatch.setattr(mp.socket, 'gethostname', lambda: 'abc')
    assert not [v for k, v in mp.secrets(r) if k == 'この PC の名前']


def test_real_worktree_has_nothing_to_stop():
    # いつも回る: 本物のリポジトリの作業中のファイル（まだ足していない物も）に、止める当たりが無い（値はこの PC から読む。結果に値は出ない）
    bad, _ = mp.check_worktree(mp.ROOT)
    assert not bad, ('公開される作業中のファイルに、止める当たりがあります:\n  ' + '\n  '.join(bad) + '\n'
                     '直し方: 本当に公開して困る物は消す。見かけの当たり（例・テストの作り物の値）は、中身を読んで理由を付けて '
                     'tools/public_allow.json へ（PC から読む値・利用者の言葉は許せない）。全部の一覧（見るだけの当たりも）は '
                     '.venv-build/Scripts/python.exe -X utf8 tools/make_public.py --worktree')
