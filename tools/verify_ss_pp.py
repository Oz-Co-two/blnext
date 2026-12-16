"""core/estimate/sspp.py（ScoreSaber の PP の式）の検証: 取得済みの ScoreSaber の DB（data/blnext-ss.db）のスコアの PP（ScoreSaber の API の値）と、
アプリの式で精度と★から求めた PP を比べる（仕様書の BeatLeader と同じ目安: 95% のスコアで差 0.5PP 以内）。通信しない。

使い方: .venv-build/Scripts/python.exe -X utf8 tools/verify_ss_pp.py [--data <書き込み先>] [--tol 0.5] [--show 10]
  先に tools/refresh_cli.py --ss-player <ID> で ScoreSaber を取っておく。自分と比較対象の全部のスコア（ランクの譜面・PP のある物）を比べ、
  自分の総PP（PP の高い順に 0.965^i）もプロフィールの総PP と比べる。ScoreSaber の★は小数 2 桁に丸めて返るので、±0.2PP ほどの差は出る。
"""
import argparse, os, sqlite3, sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.estimate import sspp  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=ROOT)
    ap.add_argument('--tol', type=float, default=0.5)
    ap.add_argument('--show', type=int, default=10)
    a = ap.parse_args()
    path = os.path.join(os.path.abspath(a.data), 'data', 'blnext-ss.db')
    if not os.path.exists(path):
        sys.exit('ScoreSaber の DB がありません: %s' % path)
    c = sqlite3.connect('file:%s?mode=ro' % path.replace('\\', '/'), uri=True)
    c.row_factory = sqlite3.Row
    rows = c.execute('SELECT s.player_id, s.leaderboard_id, s.acc, s.pp, s.modifiers, l.stars, l.song_name, l.difficulty '
                     'FROM scores s JOIN leaderboards l USING(leaderboard_id) WHERE l.status=3 AND s.pp>0 AND s.acc IS NOT NULL').fetchall()
    if not rows:
        sys.exit('比べるスコアがありません')
    print('式: ★ × %s × 曲線（%d点）・重み %s（%s）' % (sspp.PP_PER_STAR, len(sspp.CURVE), sspp.WEIGHT_BASE, sspp.FORMULA))
    diffs = [(r['pp'] - sspp.pp(r['acc'], r['stars']), r) for r in rows]
    ab = sorted(abs(d) for d, _ in diffs)
    within = sum(1 for x in ab if x <= a.tol) / len(ab)
    print('スコア %d件（%d人）: 差の最大 %.3f・99%%点 %.3f・平均 %+.4f・%.1fPP 以内 %.2f%%' % (
        len(rows), len({r['player_id'] for r in rows}), ab[-1], ab[int(0.99 * (len(ab) - 1))],
        sum(d for d, _ in diffs) / len(diffs), a.tol, 100 * within))
    mods = Counter(r['modifiers'] or '' for r in rows)
    print('モディファイア:', ', '.join('%s %d' % (k or '(なし)', n) for k, n in mods.most_common(8)))
    bad = sorted((x for x in diffs if abs(x[0]) > a.tol), key=lambda x: -abs(x[0]))
    if bad:
        print('ずれた %d件（譜面 %d）の例:' % (len(bad), len({r['leaderboard_id'] for _, r in bad})))
        for d, r in bad[:a.show]:
            print('  %+8.2f  API %8.2f  ★%5.2f 精度 %.4f %-6s %s %s' % (d, r['pp'], r['stars'], r['acc'], r['modifiers'] or '', r['difficulty'],
                                                                     (r['song_name'] or '')[:30]))
    me = c.execute('SELECT player_id, pp FROM players WHERE is_self=1 ORDER BY seen_at DESC LIMIT 1').fetchone()
    if me:
        pps = sorted((r['pp'] for r in rows if r['player_id'] == me['player_id']), reverse=True)
        tot = sum(p * sspp.WEIGHT_BASE ** i for i, p in enumerate(pps))
        print('自分の総PP: 足し算 %.3f / プロフィール %.3f（差 %+.3f・%d曲）' % (tot, me['pp'] or 0, tot - (me['pp'] or 0), len(pps)))
    return 0 if within >= 0.95 else 1


if __name__ == '__main__':
    sys.exit(main())
