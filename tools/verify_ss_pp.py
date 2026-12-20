"""core/estimate/sspp.py（ScoreSaber の PP の式）の検証: 取得済みの ScoreSaber の DB（data/blnext-ss.db）のスコアの PP（ScoreSaber の API の値）と、
アプリの式で精度と★から求めた PP を比べる（仕様書の BeatLeader と同じ目安: 95% のスコアで差 0.5PP 以内）。通信しない。
合うはずの所（譜面の曲線を取ってある譜面か、どの譜面でも曲線が同じ精度・★＝sspp.exact。取得のたびの見張りと同じ）と、★の標準の曲線で求める所
（高い精度。譜面ごとに違うので、ずれるのが当たり前。精度ごとの差だけ出す）に分ける。合否は合うはずの所だけで決める。

使い方: .venv-build/Scripts/python.exe -X utf8 tools/verify_ss_pp.py [--data <書き込み先>] [--tol 0.5] [--show 10]
  枠を切り替えた後にまだ取り直していない人のスコアは、PP がアプリの式で求めた値（ss_refresh.py の _switch）なので比べない。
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
    rows = c.execute('SELECT s.player_id, s.leaderboard_id, s.acc, s.pp, s.modifiers, l.stars, l.song_name, l.difficulty, l.pp_curve '
                     'FROM scores s JOIN leaderboards l USING(leaderboard_id) JOIN players p USING(player_id) '
                     'WHERE l.status=3 AND s.pp>0 AND s.acc IS NOT NULL AND p.scores_fetched_at IS NOT NULL').fetchall()
    if not rows:
        sys.exit('比べるスコアがありません')
    realm = c.execute("SELECT value FROM meta WHERE key='realm'").fetchone()
    print('式: ★ × %s × 曲線・重み %s（%s）・データの枠 %s・譜面の曲線 %d' % (
        sspp.PP_PER_STAR, sspp.WEIGHT_BASE, sspp.FORMULA, realm[0] if realm else '前の枠（PPv3 の前）',
        sum(1 for r in c.execute('SELECT * FROM leaderboards WHERE pp_curve IS NOT NULL') if sspp.curve_of(r))))
    every = [(r['pp'] - sspp.pp_from_row(r['acc'], r), r) for r in rows]
    diffs = [x for x in every if sspp.exact(x[1]['acc'], x[1])]
    if not diffs:
        sys.exit('合うはずの所のスコアがありません')
    ab = sorted(abs(d) for d, _ in diffs)
    within = sum(1 for x in ab if x <= a.tol) / len(ab)
    print('スコア %d件（%d人）のうち合うはずの %d件: 差の最大 %.3f・99%%点 %.3f・平均 %+.4f・%.1fPP 以内 %.2f%%' % (
        len(rows), len({r['player_id'] for r in rows}), len(diffs), ab[-1], ab[int(0.99 * (len(ab) - 1))],
        sum(d for d, _ in diffs) / len(diffs), a.tol, 100 * within))
    for lo, hi in ((0, 0.95), (0.95, 0.96), (0.96, 0.97), (0.97, 0.98), (0.98, 0.99), (0.99, 1.01)):
        xs = sorted(abs(d) for d, r in every if lo < r['acc'] <= hi and not sspp.exact(r['acc'], r))
        if xs:
            print('  ★の標準の曲線で求める所 精度 %.0f〜%.0f%%: %d件・差の中央 %.2f・95%%点 %.2f・最大 %.2f' % (
                100 * lo, min(100, 100 * hi), len(xs), xs[len(xs) // 2], xs[int(0.95 * (len(xs) - 1))], xs[-1]))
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
