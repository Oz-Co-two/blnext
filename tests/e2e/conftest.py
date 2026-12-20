# 画面のテストの共通部品。ヘッドレスの Edge を1つ起動して使い回し（tools/cdp.py の App）、テストごとに状態を戻す。
# データは tests/_lib/fixture_data.py の作り物（ネットに出ない）。BLN_JS_COVERAGE=1 なら JS のカバレッジも測って test-out/coverage/ へ
import os, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from cdp import App, SCREENS, WIDTHS   # noqa: E402
from fakereplays import fake_replays   # noqa: E402,F401（画面のテストが使う）
from practicedata import drop_diffs   # noqa: E402

OUT = ROOT / 'test-out'
CHANGED_KEYS = ['playlist_size', 'played_ratio', 'neighbor_display', 'lang', 'modes', 'active_preset', 'ui_scale', 'star_min', 'star_max', 'stats_notice',
                'fetch_song_details', 'playerdata_path', 'auto_refresh_hours', 'ss_player_id', 'source', 'home_source', 'ss_target_country_rank',
                'home_improved_width', 'play_volume']


def many_passed(serve, monkeypatch, n_by=25, n_passed=9):
    """ホームの「前回からの変化」の抜かれた人を n_by 人（#101〜。長い名前も）、抜いた人を n_passed 人にする（作り物のデータでは少ないので）"""
    real = serve.views.home

    def home(store, settings):
        d = real(store, settings)
        d['passedBy'] = [{'name': 'とても長いプレイヤーの名前_%02d' % i if i % 5 == 0 else 'Player_%02d' % i, 'countryRank': 101 + i, 'pp': 0}
                         for i in range(n_by)]
        d['passed'] = [{'name': 'Passed_%02d' % i, 'countryRank': 201 + i, 'pp': 0} for i in range(n_passed)]
        return d
    monkeypatch.setattr(serve.views, 'home', home)


def many_improved(serve, monkeypatch, n=12):
    """ホームの「自分が伸ばした曲」を n 曲にする（作り物のデータは2曲なので）。足す曲には長い値を混ぜる: プレイリストの印＋
    初クリア・プレイリストの印＋前 → 今＋増えの精度・長い曲名（日本語・英語）・モード（ワンセイバー）・モディファイア・大きな PP・
    多いミスと挑戦の回数。並びは views._improved_since と同じ総PP の増えの大きい順（長い値の曲が上に来る増えにしてある）。
    カバー画像は無し（代わりの絵）"""
    import time
    real = serve.views.home
    lst = [{'preset': 'p1', 'name': 'スタンダード'}]

    def item(i, **kw):
        now = int(time.time())
        x = {'leaderboard_id': 'many%d' % i, 'hash': None, 'song': 'Song Many %d' % i, 'mapper': 'Mapper', 'difficulty': 'Expert',
             'mode': 'Standard', 'stars': 7.59, 'passRating': 5.12, 'accRating': 9.23, 'techRating': 4.34, 'ranked': True,
             'firstClear': False, 'lists': [], 'acc': 0.9305, 'old_acc': 0.9069, 'pp': 264.05, 'old_pp': 233.74, 'gain': 1.68,
             'timeset': now - 3600 * i, 'old_timeset': now - 86400 * 102, 'fc': None, 'miss': 2, 'mods': None, 'playCount': 47}
        x.update(kw)
        if x['firstClear']:
            x.update(old_acc=None, old_pp=None, old_timeset=None)
        return x
    extra = [
        item(1, song='とても長い曲の名前のテスト_ABCDEFGHIJKLMNOPQRSTUVWXYZ', difficulty='ExpertPlus', mode='OneSaber', stars=12.34,
             firstClear=True, lists=lst, acc=0.8272, pp=612.34, gain=12.34, miss=123, playCount=1234),
        item(2, song='Another Very Long English Song Title For The Width Test', lists=lst, acc=0.9905, old_acc=0.9869, pp=712.34, old_pp=700.12,
             gain=10.5, fc=True, miss=None, mods='FS,GN,DA', playCount=147),
        item(3, lists=lst, firstClear=True, acc=0.9266, pp=273.23, gain=4.36, miss=3, playCount=1),
        item(4, song='短', difficulty='Easy', mode='OneSaber', lists=lst, mods='SS,NF', gain=3.1),
        item(5, song='OniiChan Test High Tech', difficulty='Normal', acc=0.9405, old_acc=0.9374, pp=273.61, old_pp=267.95, gain=1.92, fc=True, miss=None),
        item(6, song='ミドル', difficulty='Hard', lists=lst, gain=1.75),
        item(7, song='Song Seven', difficulty='ExpertPlus', gain=1.7),
    ] + [item(i, lists=lst if i % 2 else [], mode='OneSaber' if i % 3 == 0 else 'Standard', mods='FS' if i % 4 == 0 else None,
              gain=round(1.6 - 0.1 * (i - 8), 2)) for i in range(8, 8 + max(0, n))]

    def home(store, settings):
        d = real(store, settings)
        d['improved'] = sorted(extra[:max(0, n - len(d['improved']))] + d['improved'], key=lambda x: -round(x['gain'], 9))
        return d
    monkeypatch.setattr(serve.views, 'home', home)


def since_export(serve):
    """一番新しい出力を、作り物のデータの1回目の取得の時刻にする（ホームの上下の人の表とタイルに「前回の出力から」が出る。2回目の
    取得で自分の PP と1人の PP が変わっている）。作り物のデータの出力は1回目の取得より前なので、そのままでは比べる元が無い。
    足した出力の記録は ui の後始末で消える。返り値は比べる元の取得の時刻"""
    st = serve.STORE
    first = st.q1('SELECT MIN(run_at) AS t FROM player_snapshots')['t']
    with st.tx():
        st.conn.execute("INSERT INTO exports(run_id, exported_at, path, method) VALUES(1, ?, 'x', 'write')", (first,))
    return first


class FakeRefresher:
    """取得のふり。進み具合を聞かれるたびに1つ進む（最初の2回は件数の分からない段階）。total まで行くと終わる。
    ss_total を渡すと ScoreSaber も並べて取るふり（3回目から。ss_total まで。長い方が終わるまで動いている＝progress() の blRunning・ss）"""

    def __init__(self, total=1000, error=None, ss_total=0):
        self.total, self.error, self.ss_total = total, error, ss_total
        self.started = self.done = 0
        self.running = self.cancelled = False

    def start(self):
        self.started += 1
        self.running, self.cancelled, self.done = True, False, 0
        return self.progress()

    def cancel(self):
        self.running, self.cancelled = False, True
        return self.progress()

    def progress(self):
        if self.running:
            self.done += 1
            self.running = self.done < max(self.total, self.ss_total)
        known = self.done > 2
        ss = {'phase': 'ssPool', 'done': self.done, 'total': self.ss_total, 'skipped': 0}
        return {'running': self.running, 'blRunning': self.running and self.done < self.total,
                'phase': 'pool' if known else 'self', 'done': min(self.done, self.total) if known else 0,
                'total': self.total if known else 0, 'error': None if self.running or self.cancelled else self.error,
                'warnings': [], 'cancelled': self.cancelled, 'ss': ss if self.running and known and self.done < self.ss_total else None}


def fake_players(serve, monkeypatch, pid, name='テスト太郎', public=None):
    """BeatLeader の検索と ID での引きのふり（ネットに出ない）。「テスト」で探すと pid の人が1人だけ見つかる。ほかの ID は 404"""
    from core.fetch.http import NetError
    row = {'player_id': pid, 'name': name, 'country': 'jp', 'pp': 12345.678, 'rank': 1234, 'country_rank': 56, 'avatar': '', 'stats_public': public}

    def player(client, p):
        if p != pid:
            raise NetError('http-404')
        return row
    monkeypatch.setattr(serve.bl, 'search_players', lambda client, q: [row] if q == 'テスト' else [])
    monkeypatch.setattr(serve.bl, 'player', player)
    return row


class FakeUpdater:
    """アプリの更新のふり（core/app_update.py の Updater の口）。ダウンロードは進み具合を聞かれるたびに進み、steps 回で final になる"""
    just_updated = None

    def __init__(self):
        self.newer, self.auto, self.check_error, self.apply_error = True, 'ok', None, None
        self.steps, self.final = 3, {'state': 'ready'}
        self.checked = self.started = self.n = 0
        self.applied, self.cancelled = [], False

    def check(self):
        self.checked += 1
        if self.check_error:
            from core.app_update import UpdateError
            raise UpdateError(self.check_error)
        return {'current': 'v0.1.0', 'latest': 'v0.3.0' if self.newer else 'v0.1.0', 'newer': self.newer, 'size': 12 * 1048576, 'auto': self.auto,
                'notes': [{'version': 'v0.3.0', 'ja': ['新しい機能', '外から来た文字 <img src=x onerror="window.__xss=1">', 'とても長い見出し' * 12],
                           'en': ['New feature', 'Text from outside <img src=x onerror="window.__xss=1">', 'A very long heading ' * 12]},
                          {'version': 'v0.2.0', 'ja': ['その前の機能'], 'en': []}] if self.newer else []}   # en が空の版は英語の画面でも ja

    def start_download(self):
        self.started += 1
        self.n, self.cancelled = 0, False
        return self.progress()

    def progress(self):
        self.n += 1
        if self.cancelled:
            return {'state': 'cancel'}
        if self.n > self.steps:
            return dict(self.final)
        return {'state': 'download', 'version': 'v0.3.0', 'done': self.n * 1048576, 'total': 12 * 1048576}

    def cancel(self):
        self.cancelled = True
        return self.progress()

    def apply(self, lang):
        if self.apply_error:
            from core.app_update import UpdateError
            raise UpdateError(self.apply_error)
        self.applied.append(lang)
        return {}


def remove_practice_covers(serve):
    """課題曲リストの画像のファイル（config/covers/my-<番号>.…）を消す（リストは表ごと空にするので、ファイルだけ残る）"""
    d = serve.SETTINGS.cover_dir
    for n in (os.listdir(d) if os.path.isdir(d) else []):
        if n.startswith('my-'):
            os.remove(os.path.join(d, n))


@pytest.fixture(scope='session')
def app():
    a = App(width=1280, height=900, js_coverage=os.environ.get('BLN_JS_COVERAGE') == '1')
    a.start()
    a.self_id = a.serve.SETTINGS.get('player_id')
    a.ss_id = a.info['ss_id']   # 作り物の ScoreSaber の自分（設定には入っていない。ScoreSaber のセットを見るテストが入れる）
    # 作り物のデータを作った直後の設定ファイル。ui がテストごとにこれへ戻す（CHANGED_KEYS の外の項目・p1 の難しさやクールダウンを
    # 画面で変えたままのテストがあっても、次のテストに残さない。2026-11-09 に分けて流すようにした時、前のテストの戻し忘れに
    # 頼っていたテストが組によって落ちた）
    a.base_settings = open(a.serve.SETTINGS.path, encoding='utf-8').read()
    st = a.serve.STORE   # 作り物のデータを作った直後の出力の記録（テストで出力した分は ui が消す）
    a.base_rows = {'run': st.q1('SELECT COALESCE(MAX(run_id),0) AS n FROM recommendation_runs')['n'],
                   'export': st.q1('SELECT COALESCE(MAX(rowid),0) AS n FROM exports')['n']}
    yield a
    a.close()
    if a.js_coverage:
        a.save_coverage(OUT / 'coverage' / 'js_e2e.json')


@pytest.fixture
def ui(app):
    """テストごとに、足したセット（並べ替えた順も。p1 のほかを消す）・変えた設定・セットの名前と画像・固定・今後出さない・外した曲・
    保存したおすすめのリスト・テストで出力した記録（ホームの振り返りと「前回の出力から」が前のテストの出力に左右されないように）を
    戻し、幅を 1280 にする"""
    s = app.serve
    for p in s.SETTINGS.presets(brief=True, archived=True):   # アーカイブしたセット（p1 なら戻す）
        if p['id'] == 'p1':
            s.SETTINGS.restore_preset('p1')
        else:
            s.SETTINGS.delete_preset(p['id'])
    for pid in [p for p in s.SETTINGS.preset_ids() if p != 'p1']:
        s.SETTINGS.delete_preset(pid)
    s.SETTINGS.reset(CHANGED_KEYS, preset='p1')
    s.SETTINGS.update({'player_id': app.self_id, 'country': 'jp'})   # 初回の準備のテストがプレイヤーを消すことがある
    s.STORE.set_meta('setup_pending', None)
    s.STORE.set_meta('setup_sets', None)
    s.STORE.set_meta('stats_public', None)
    s.STORE.set_meta('ss_offer', 'later')          # 作り物のデータと同じ（「ScoreSaber も使いますか？」は答えた）
    s.STORE.set_meta('ss_setup_pending', None)     # ScoreSaber の準備の途中でない
    s.SETTINGS.rename_preset('p1', 'スタンダード')
    s.SETTINGS.set_cover('p1', None, 'png')
    remove_practice_covers(s)
    drop_diffs(s)
    with open(s.SETTINGS.path, 'w', encoding='utf-8') as f:   # 上で戻しきれない項目も、始めた時の設定ファイルのとおりに
        f.write(app.base_settings)
    with s.STORE.tx():
        s.STORE.conn.execute('DELETE FROM user_marks')
        s.STORE.conn.execute('DELETE FROM rec_lists')
        s.STORE.conn.execute('DELETE FROM exports WHERE rowid>?', (app.base_rows['export'],))
        for t in ('recommendation_items', 'reviews', 'recommendation_runs'):
            s.STORE.conn.execute('DELETE FROM %s WHERE run_id>?' % t, (app.base_rows['run'],))
        for t in ('practice_lists', 'practice_songs', 'practice_current', 'practice_exports', 'practice_scores', 'beatsaver_maps'):   # 課題曲リスト（作り物のデータには無い）
            s.STORE.conn.execute('DELETE FROM %s' % t)
    sst = s._ss_if_any()   # ScoreSaber の DB（作り物のデータが作ってある）のセットごとの物も消す（作った時は何も無い）
    if sst is not None:
        with sst.tx():
            for t in ('user_marks', 'rec_lists', 'exports', 'recommendation_items', 'reviews', 'recommendation_runs'):
                sst.conn.execute('DELETE FROM %s' % t)
    s.SESSION.clear()
    s._api_recommend_rebuild({'preset': 'p1'})   # 今のデータのリストを保存（無いと前回の出力の曲で作る＝serve._seed_list）
    for path in getattr(app, 'cleanup', []):   # テストが置いたファイル（言語パックなど。test_screens.py の lang_pack）
        try:
            os.remove(path)
        except OSError:
            pass
    app.cleanup = []
    app.resize(1280, 900)
    app._events.clear()
    yield app
    errs = app.errors()
    assert not errs, 'ページのエラー:\n' + '\n'.join(errs)
