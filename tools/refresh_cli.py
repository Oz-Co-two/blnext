"""取得（core/fetch/refresh.py）をコマンドラインから動かす開発用の道具。進捗を表示し、終わったらホームの内容の要約を出す。

使い方: .venv-build/Scripts/python.exe -X utf8 tools/refresh_cli.py [--data <書き込み先>] [--player <ID>] [--ss-player <ID>]
  --data を省くとリポジトリ直下（アプリの開発中と同じ config/ data/）。--player を渡すとその書き込み先の設定に入れる。
  --ss-player を渡すと ScoreSaber のプレイヤー（設定の ss_player_id）に入れ、BeatLeader と並べて ScoreSaber も取る（data/blnext-ss.db）。
  進み具合の行の右（| の後）が ScoreSaber の分。
  ScoreSaber を取るのは設定に ss_player_id がある時だけ（アプリと同じ。--ss-player '' で外す）。
"""
import argparse, os, sys, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TABLES = ('players', 'leaderboards', 'scores', 'attempts', 'self_history', 'player_snapshots', 'score_history')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=ROOT)
    ap.add_argument('--player', default='')
    ap.add_argument('--ss-player', default=None)
    a = ap.parse_args()
    os.environ['BLN_DATA_DIR'] = os.path.abspath(a.data)
    import serve
    from core import views
    if a.player:
        serve.SETTINGS.update({'player_id': a.player})
    if a.ss_player is not None:
        serve.SETTINGS.update({'ss_player_id': a.ss_player})
    t0 = time.time()
    serve.REFRESHER.start()
    last = None
    while True:
        p = serve.REFRESHER.progress()
        x = p['ss']
        line = '%5.1fs %-12s %d/%d req=%d skip=%d%s' % (
            time.time() - t0, p['phase'] if p['blRunning'] else '-', p['done'], p['total'], p['requests'], p['skipped'],
            ' | %s %d/%d skip=%d' % (x['phase'], x['done'], x['total'], x['skipped']) if x else '')
        if line != last:
            print(line, flush=True)
            last = line
        if not p['running'] and p['finishedAt']:
            break
        time.sleep(0.5)
    print('error=%s cancelled=%s warnings=%s notices=%s' % (p['error'], p['cancelled'], p['warnings'], p['notices']))
    h = views.home(serve.STORE, serve.SETTINGS)
    if h.get('hasData'):
        me = h['me']
        print('国内 %s位 / 世界 %s位 / %.2fPP（計算し直した総PP %s）' % (me['countryRank'], me['rank'], me['pp'], h['ppCheck']['calc']))
        print('目標', h['target'])
        print('上下の人', len(h['neighbors']), '人 / 分布の人数', len(h['poolPp']), '/ 伸ばした曲', len(h['improved']),
              '/ 抜いた', len(h['passed']), '/ 抜かれた', len(h['passedBy']))
    st = serve.STORE
    for t in TABLES:
        print(t, st.q1('SELECT COUNT(*) AS n FROM %s' % t)['n'])
    if serve.SETTINGS.get('ss_player_id'):
        ss = serve._ss()[0]
        me = ss.q1('SELECT * FROM players WHERE player_id=? AND is_self=1', (serve.SETTINGS.get('ss_player_id'),))
        if me:
            print('ScoreSaber: 国内 %s位 / 世界 %s位 / %.2fPP' % (me['country_rank'], me['rank'], me['pp'] or 0))
        print('ScoreSaber の DB:', ', '.join('%s %d' % (t, ss.q1('SELECT COUNT(*) AS n FROM %s' % t)['n']) for t in TABLES))


if __name__ == '__main__':
    main()
