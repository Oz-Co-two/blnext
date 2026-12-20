# 課題曲リストの画面のテスト（e2e・visual）で使う作り物: ゲームのプレイリストのファイルとお気に入り・そのランク外の曲を知っている BeatSaver・ランク外の曲のあるリスト・
# 難易度を決めない（曲だけの）リスト
import json
import os
import time

from fakebeatsaver import FakeBeatSaver
from fakebl import _hash


def favorites_data(*players, **more):
    """作り物の PlayerData.dat の中身。players は遊ぶ人ごとのお気に入り（曲の名前の並び）"""
    return {'version': '2.0.28', 'localPlayers': [{'playerId': 'p%d' % i, 'favoritesLevelIds': list(ids)} for i, ids in enumerate(players)], 'guestPlayers': [], **more}


def favorite_songs(a):
    """ゲームの中でお気に入りにした曲（作り物の PlayerData.dat。テストの後で消す）: ランクの曲3つ（1つは★の範囲の外）・ランク外の曲（BeatSaver に無い物も）・
    ゲームに初めから入っている曲2つ"""
    path = os.environ['BLN_PLAYER_DATA']
    level = lambda h: 'custom_level_' + h.upper()
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(favorites_data([level(_hash('LB005')), 'BeatSaber', level(_hash('LB020')), level(_hash('LB110')), level('%040x' % 1)],
                                 [level(_hash('LB020')), 'Escape', level('%040x' % 4) + ' WIP']), f)
    a.cleanup = getattr(a, 'cleanup', []) + [path]
    return path


def practice_files(a):
    """作り物のデータの Beat Saber のフォルダの Playlists に、ゲームのプレイリストを置く（テストの後で消す）: 全部の難易度を指定したランクの曲・ランク外の曲が
    多い物（指定なし・1つだけ指定・全部指定・BeatSaver に無い曲が混ざる。長い名前も）・下のフォルダの長い題名の物・blnext が書いた物・壊れた物。お気に入りも"""
    favorite_songs(a)
    d = os.path.join(a.serve.SETTINGS.get('beat_saber_dir'), 'Playlists')
    os.makedirs(os.path.join(d, 'フォルダの名前'), exist_ok=True)
    for f in os.listdir(d):   # ほかのテストが書き込んだプレイリスト
        if f.endswith('.bplist'):
            os.remove(os.path.join(d, f))
    spec = lambda *names: {'difficulties': [{'characteristic': 'Standard', 'name': n} for n in names]}
    every = spec('easy', 'normal', 'hard', 'expert', 'expertPlus')
    lb = lambda i: _hash('LB%03d' % i)
    long = 'とても長い曲の名前のテスト_ABCDEFGHIJKLMNOPQRSTUVWXYZ_ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    for name, pl in {
            'mapper.bplist': {'playlistTitle': 'あるマッパーの曲', 'songs': [{'hash': lb(i), **every} for i in range(12, 40)]},
            'mixed.bplist': {'playlistTitle': 'ランク外の曲が多い', 'songs': [
                {'hash': lb(3)}, {'hash': lb(20), **spec('expertPlus')}, {'hash': lb(110), **spec('expertPlus')}, {'hash': '%040x' % 1, 'songName': '指定の無いランク外の曲'},
                {'hash': '%040x' % 2, 'songName': '1つだけ指定したランク外の曲', **spec('expert')}, {'hash': '%040x' % 3, 'songName': long, 'levelAuthorName': 'とても長いマッパーの名前_' * 4, **every},
                {'hash': '%040x' % 4, 'songName': '<img src=x onerror="window.__xss=1">'}, {'hash': '%040x' % 5, 'songName': 'ワンセイバーだけの曲'}]},
            'フォルダの名前/long.bplist': {'playlistTitle': '<img src=x onerror="window.__xss=1"> ' + long, 'songs': [{'hash': lb(1)}]},
            'blnext-next.bplist': {'playlistTitle': '[BL] blnext 次回おすすめ', 'customData': {'syncURL': 'blnext://playlist/blnext-next.bplist'}, 'songs': [{'hash': lb(2)}]},
            'broken.json': None}.items():
        path = os.path.join(d, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(json.dumps(pl, ensure_ascii=False) if pl else '{broken')
        a.cleanup = getattr(a, 'cleanup', []) + [path]


def practice_saver():
    """practice_files のランク外の曲を知っている作り物の BeatSaver（4 番の曲は無い）"""
    f = FakeBeatSaver()
    f.add('%040x' % 1, '指定の無いランク外の曲')
    f.add('%040x' % 2, '1つだけ指定したランク外の曲', mapper='Mapper & Friends')
    f.add('%040x' % 3, 'とても長い曲の名前のテスト_ABCDEFGHIJKLMNOPQRSTUVWXYZ_ABCDEFGHIJKLMNOPQRSTUVWXYZ', mapper='とても長いマッパーの名前_' * 4)
    f.add('%040x' % 5, 'ワンセイバーだけの曲', diffs=[('OneSaber', 'Hard'), ('OneSaber', 'Expert')])
    return f


def unranked_list(a):
    """ランク外の曲とランクの曲のある課題曲リスト: ランク外は、記録を聞いてあって作った後に伸ばした曲・前の記録を知らないまま自己ベストを出した曲・
    遊んだ事の無い曲・まだ聞いていない曲"""
    p, me, t0 = a.serve.PRACTICE, a.serve.SETTINGS.get('player_id'), int(time.time()) - 5 * 86400
    info = lambda name: {'song_name': name, 'mapper': 'Mapper', 'duration': 182, 'notes': 812, 'nps': 4.6, 'njs': 16, 'bpm': 174}
    rec = lambda acc, at: {'score_id': 5, 'acc': acc, 'timeset': at, 'last_try_time': at, 'play_count': 4, 'modifiers': '', 'full_combo': 0, 'missed_notes': 3, 'bad_cuts': 1}
    k = [('%040x' % i, 'Standard' if i != 12 else 'OneSaber', 'ExpertPlus' if i % 2 else 'Hard') for i in range(10, 14)]
    lid = p.create('好きな曲', t0)
    p.save(lid, {'size': 6, 'diffs': 'one'}, t0)
    p.save_record(me, k[0], rec(0.8812, t0 - 40 * 86400), t0 - 5)
    p.save_record(me, k[2], None, t0 - 5)
    p.put(lid, {x: info(n) for x, n in zip(k, ('伸ばしたランク外の曲', '自己ベストを出したランク外の曲', 'まだ遊んでいないランク外の曲', 'まだ聞いていないランク外の曲'))}, 'x', t0)
    p.add(lid, [('bl', 'LB003'), ('bl', 'LB030')], now=t0)
    p.save_record(me, k[0], rec(0.9123, t0 + 86400), t0 + 2 * 86400)
    p.save_record(me, k[1], rec(0.8456, t0 + 86400), t0 + 2 * 86400)
    p.order(lid, None)
    return lid


def more_diffs(a):
    """作り物のランク譜面（1曲に Expert+ だけ）のうち4曲に、Expert・Hard とワンセイバーの譜面を足す（譜面の ID は XD で始まる。drop_diffs が消す）。LB008 の Hard に
    自己ベスト（Expert+ より後に遊んだ物）も"""
    st = a.serve.STORE
    cols = [r['name'] for r in st.q("SELECT name FROM pragma_table_info('leaderboards')")]
    with st.tx() as t:
        for lb in ('LB003', 'LB008', 'LB020', 'LB024'):
            for i, (mode, diff) in enumerate((('Standard', 'Expert'), ('Standard', 'Hard'), ('OneSaber', 'Expert'))):
                new = {'leaderboard_id': "'XD%d%s'" % (i, lb), 'mode': "'%s'" % mode, 'difficulty': "'%s'" % diff, 'stars': 'stars - %s' % (0.8 + 0.7 * i)}
                t.conn.execute('INSERT OR REPLACE INTO leaderboards(%s) SELECT %s FROM leaderboards WHERE leaderboard_id=?' % (
                    ', '.join(cols), ', '.join(new.get(c, c) for c in cols)), (lb,))
        t.conn.execute("INSERT OR REPLACE INTO scores(player_id, leaderboard_id, score_id, acc, timeset, last_try_time, modifiers, full_combo, missed_notes, bad_cuts) "
                       "VALUES(?, 'XD1LB008', 4321, 0.9712, ?, ?, '', 1, 0, 0)", (a.serve.SETTINGS.get('player_id'), int(time.time()) - 9 * 86400, int(time.time()) - 2 * 86400))


def drop_diffs(serve):
    """more_diffs で足した譜面とスコアを消す（テストの後始末）"""
    with serve.STORE.tx() as t:
        for table in ('leaderboards', 'scores'):
            t.conn.execute("DELETE FROM %s WHERE leaderboard_id LIKE 'XD%%'" % table)


def song_list(a):
    """難易度を決めない課題曲リスト: 難易度が2つ以上ある曲・1つだけの曲・ランク外の曲（記録のある物・聞いていない物）。1曲は作った後に伸ばし、1曲は必ず入れる"""
    more_diffs(a)
    p, me, t0 = a.serve.PRACTICE, a.serve.SETTINGS.get('player_id'), int(time.time()) - 5 * 86400
    for i, name in ((10, '記録のあるランク外の曲'), (11, '聞いていないランク外の曲')):
        with a.serve.STORE.tx() as t:
            t.conn.execute('INSERT OR REPLACE INTO beatsaver_maps(hash, fetched_at, payload) VALUES(?,?,?)', ('%040x' % i, t0, json.dumps(
                {'name': name, 'mapper': 'Mapper', 'bpm': 174, 'duration': 182, 'diffs': [{'mode': 'Standard', 'difficulty': d, 'notes': 500, 'nps': 4, 'njs': 16} for d in ('Expert', 'Hard')]})))
    rec = lambda acc, at: {'score_id': 5, 'acc': acc, 'timeset': at, 'last_try_time': at, 'play_count': 4, 'modifiers': '', 'full_combo': 0, 'missed_notes': 3, 'bad_cuts': 1}
    k = lambda d: ('%040x' % 10, 'Standard', d)
    p.save_record(me, k('Hard'), rec(0.9012, t0 - 40 * 86400), t0 - 5)
    p.save_record(me, k('Expert'), None, t0 - 5)
    lid = p.create('曲だけのリスト', t0)
    p.save(lid, {'size': 7, 'pick': 'mix'}, t0)
    p.add(lid, [('bl', x) for x in ('LB003', 'LB008', 'LB012', 'LB028', 'LB024')], now=t0)
    p.put(lid, {('%040x' % i, '', ''): {'song_name': n, 'mapper': 'Mapper', 'duration': 182, 'notes': None, 'nps': None, 'njs': None, 'bpm': 174}
                for i, n in ((10, '記録のあるランク外の曲'), (11, '聞いていないランク外の曲'))}, 'x', t0)
    p.always(lid, next(s['song'] for s in p.state(lid)['songs'] if s['name'] == 'Song LB028'), True, t0)
    p.save_record(me, k('Hard'), rec(0.9234, t0 + 86400), t0 + 2 * 86400)
    return lid
