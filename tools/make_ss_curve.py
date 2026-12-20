"""ScoreSaber の PPv3 の標準の曲線の表（core/estimate/sscurve.py。★の節 × 精度の節）を、ScoreSaber の API の譜面ごとの曲線から作り直す。

使い方: .venv-build/Scripts/python.exe -X utf8 tools/make_ss_curve.py [--data <書き込み先>] [--cache <ファイル>] [--fetch N] [--write]
  --cache（省くと devdata/ss_curves.json。.gitignore 済み）に、取った曲線をためる。--fetch N で、まだ取っていない譜面を★の軸の上で等間隔に
  N 譜面まで選んで取る（ランク譜面は --data の data/blnext-ss.db から読む。通信はアプリと同じ SSClient＝間隔と同時2本を守る）。★が変わった譜面の
  曲線は捨てる。--write で表のファイルを書き換える（付けなければ確かめだけ）。
  確かめ: 使っていない譜面の曲線を、表・1つの曲線（全譜面の中央値）で当てた時の差（PP。10回に分けて）と、譜面の曲線を間引いた時（sspp.thin）の差。
  表を変えたら core/estimate/sspp.py の FORMULA を上げ、tools/verify_ss_pp.py で本物のスコアと照合する。
表の作り方: ★の節ごとに、★が近い NEAR 譜面の曲線の、精度の節ごとの中央値（譜面だけの段差は表に残さない。最小二乗・節の数を変えた物より良いか同じだった）。
"""
import argparse, json, os, sqlite3, sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.estimate import sspp  # noqa: E402
from core.fetch import scoresaber as ss  # noqa: E402
from core.fetch.http import MAX_CONCURRENCY, NetError  # noqa: E402

OUT = os.path.join(ROOT, 'core', 'estimate', 'sscurve.py')
STARS = (0.5, 2, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5, 10, 11, 12, 12.9, 13.5, 14, 14.5)   # 95% から下が変わり始める 12.9 も節に
# どの譜面の曲線にも入っている点（PPv3 の前の、全譜面で1つだった曲線の点と同じ）
ACCS = (0.0, 0.6, 0.65, 0.7, 0.75, 0.8, 0.825, 0.85, 0.875, 0.9, 0.91, 0.92, 0.93, 0.94, 0.95, 0.955, 0.96, 0.965, 0.97, 0.9725, 0.975, 0.9775,
        0.98, 0.9825, 0.985, 0.9875, 0.99, 0.99125, 0.9925, 0.99375, 0.995, 0.99625, 0.9975, 0.99825, 0.999, 0.9995, 1.0)
NEAR = 9
HEAD = '''# ScoreSaber の PPv3 の標準の曲線の表（core/estimate/sspp.py が読む）。tools/make_ss_curve.py が作る物なので、手で直さない。
# ScoreSaber の API の %d 譜面の曲線から作った。TABLE の1行が★の節（STARS）1つ分で、精度の節（ACCS）ごとの倍率
'''


def load(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def ranked_maps(data):
    path = os.path.join(os.path.abspath(data), 'data', 'blnext-ss.db')
    if not os.path.exists(path):
        sys.exit('ScoreSaber の DB がありません: %s' % path)
    c = sqlite3.connect('file:%s?mode=ro' % path.replace('\\', '/'), uri=True)
    return dict(c.execute('SELECT leaderboard_id, stars FROM leaderboards WHERE status=3 AND stars>0').fetchall())


def fetch(cache, maps, n):
    """★の軸の上で等間隔に n 譜面を選んで取る"""
    free = sorted((s, i) for i, s in maps.items() if i not in cache)
    if not free:
        return
    lo, hi = free[0][0], free[-1][0]
    picks = [free.pop(min(range(len(free)), key=lambda j: abs(free[j][0] - (lo + (hi - lo) * k / max(1, n - 1))))) for k in range(min(n, len(free)))]
    c = ss.SSClient('blnext-dev/0.0')

    def one(x):
        try:
            return x, ss.pp_curve(c, x[1])
        except NetError as e:
            print('取れない: %s %s' % (x[1], e.code))
            return x, None
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENCY) as ex:
        for (stars, lid), pts in ex.map(one, picks):
            if pts:
                cache[lid] = {'stars': stars, 'curve': pts}


def read(pts, accs):
    return np.interp(accs, [p[0] for p in pts], [p[1] for p in pts])


def table(stars, values):
    """★の並びと曲線（精度の節の値の行）→ 表"""
    return np.array([np.median(values[np.argsort(np.abs(stars - s), kind='stable')[:NEAR]], axis=0) for s in STARS])


def from_table(tb, stars, accs):
    rows = np.array([[np.interp(s, STARS, tb[:, k]) for k in range(len(ACCS))] for s in stars])
    return np.array([np.interp(accs, ACCS, r) for r in rows])


def check(stars, curves, values):
    """使っていない譜面での差（PP）"""
    accs = np.array([0.9, 0.94, 0.95, 0.955, 0.96, 0.965, 0.97, 0.975, 0.98, 0.985, 0.99, 0.995, 0.999, 1.0])
    true = np.array([read(p, accs) for p in curves])
    err = {'表': np.zeros_like(true), '1つの曲線': np.zeros_like(true)}
    for part in np.array_split(np.random.default_rng(1).permutation(len(stars)), 10):
        rest = np.setdiff1d(np.arange(len(stars)), part)
        one = np.interp(accs, ACCS, np.median(values[rest], axis=0))
        for k, guess in (('表', from_table(table(stars[rest], values[rest]), stars[part], accs)), ('1つの曲線', one)):
            err[k][part] = np.abs(guess - true[part]) * stars[part][:, None] * sspp.PP_PER_STAR
    print('使っていない譜面での PP の差の平均（精度ごと）')
    print('  %-8s' % '' + ''.join('%7.2f' % (100 * a) for a in accs))
    for k, e in err.items():
        print('  %-8s' % k + ''.join('%7.2f' % v for v in e.mean(axis=0)))


def check_thin(stars, curves):
    """譜面の曲線を間引いた時の差（PP）。元の点の所と、その間の細かい所"""
    worst, over, seen = 0.0, 0, 0
    for s, pts in zip(stars, curves):
        accs = np.union1d(np.linspace(0, 1, 10001), [p[0] for p in pts])
        e = np.abs(read(pts, accs) - np.interp(accs, sspp.NODES, json.loads(sspp.thin(pts)))) * s * sspp.PP_PER_STAR
        worst = max(worst, e.max())
        over += int((e[accs >= sspp.SAME_ACC] > 0.5).sum())
        seen += int((accs >= sspp.SAME_ACC).sum())
    print('譜面の曲線を %d 点に間引いた差: 最大 %.2fPP・95%%より上で 0.5PP を超える所 %.2f%%' % (len(sspp.NODES), worst, 100 * over / seen))


def write(tb, n):
    def lines(name, rows):
        return '%s = (\n%s)\n' % (name, ''.join('    %s\n' % r for r in rows))
    body = HEAD % n + lines('STARS', [', '.join('%g' % s for s in STARS) + ','])
    body += lines('ACCS', [', '.join('%g' % a for a in ACCS[i:i + 20]) + ',' for i in range(0, len(ACCS), 20)])
    body += lines('TABLE', ['(%s),   # ★%g' % (', '.join('%g' % round(float(v), 4) for v in r), s) for s, r in zip(STARS, tb)])
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(body)
    print('書いた: %s（%d 譜面から）' % (OUT, n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=ROOT)
    ap.add_argument('--cache', default=os.path.join(ROOT, 'devdata', 'ss_curves.json'))
    ap.add_argument('--fetch', type=int, default=0)
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    cache = load(a.cache)
    if a.fetch:
        maps = ranked_maps(a.data)
        cache = {k: v for k, v in cache.items() if abs(maps.get(k, -1) - v['stars']) < 0.001}
        fetch(cache, maps, a.fetch)
        os.makedirs(os.path.dirname(a.cache), exist_ok=True)
        with open(a.cache, 'w', encoding='utf-8') as f:
            json.dump(cache, f)
    if len(cache) < 2 * NEAR:
        sys.exit('曲線が足りません（%d 譜面）。--fetch で取ってください' % len(cache))
    got = sorted(cache.values(), key=lambda v: v['stars'])
    stars, curves = np.array([v['stars'] for v in got]), [v['curve'] for v in got]
    values = np.array([read(p, ACCS) for p in curves])
    print('%d 譜面（★%.2f〜%.2f）' % (len(got), stars[0], stars[-1]))
    check(stars, curves, values)
    check_thin(stars, curves)
    if a.write:
        write(table(stars, values), len(got))


if __name__ == '__main__':
    main()
