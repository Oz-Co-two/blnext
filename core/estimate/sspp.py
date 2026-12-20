# ScoreSaber の PP の計算（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。2026-12-20 に PPv3 の枠の式にした。
#   PP ＝ ★ × PP_PER_STAR × 曲線(精度)。総PP は PP の高い順に 0.965^i を掛けた合計（BeatLeader と同じ重み）。
#   精度は「モディファイアを掛けた点数 ÷ 最大の点数」（ScoreSaber の PP はこの精度で決まる。NF・NO などの減点も入る）。
#   推定（recommend.py）はモディファイア無しで遊ぶ前提なので、素の精度で読む。
# 曲線は譜面ごとに違う（PPv3 から）。使う物は2つ:
#   - 譜面の曲線: API から取って間引いた物（leaderboards の pp_curve。自分の高い精度の自己ベストがある譜面だけ取る＝ss_refresh.py の _fetch_curves）
#   - 標準の曲線: それが無い譜面。★の節 × 精度の節の表（sscurve.py。tools/make_ss_curve.py で作る）を、★と精度の両方で直線でつなぐ
#   精度 95% までは★12.8 くらいまで全部の譜面で同じ（SAME_ACC・SAME_STARS）で、その上は主に★で、残りは譜面で違う
# 出どころ（確かめた結果は docs/開発メモ/推定.md の「ScoreSaber の PP」。数字は作者の調べ「ScoreSaberのPPv3」）:
#   - 曲線: ScoreSaber の API `GET https://scoresaber.com/api/v2/realms/2/pp-curve?leaderboardId=<ID>` の curve。
#     同じ応答の positiveModifierCurve は positiveModifiers が true の譜面の物で、ランクの譜面は全部 false なので使わない。
#   - PP_PER_STAR: ScoreSaber の v1 API の譜面の maxPP（★ × この値。曲線の 95% の点が 1）と合う値。PPv3 でも同じ（本物のスコアで照合した。
#     tools/verify_ss_pp.py）。★は小数 2 桁に丸めて返るので、PP の差は ±0.2 ほど出る。
#   - 重み: ScoreSaber の API の realm の decayFactor（0.965）。
import bisect
import functools
import json
from typing import Callable

from .sscurve import ACCS, STARS, TABLE

FORMULA = 'ss-ppv3-1'   # 式の版（変えたら上げる）
PP_PER_STAR = 42.114296
WEIGHT_BASE = 0.965
SAME_ACC, SAME_STARS = 0.95, 12.8   # この精度・★までは、曲線がどの譜面でも同じ（式と API の PP を比べる時に使う。exact）
# 譜面の曲線を残す精度の節。API の曲線は 100〜1000 点（急に上がる所が細かい）なので、94% から上は 0.05% おきに間引く（元の曲線との差は、
# 95% より上の 99% より多くの所で 0.5PP 以内。確かめ方は tools/make_ss_curve.py）。節を変える時は、前に残した曲線を消す移行を db.py に
# 足す（数が合わない曲線は使わない＝_read が None だが、残っている間は取り直さない）
NODES = tuple(sorted(set(ACCS) | {round(0.94 + 0.0005 * i, 4) for i in range(121)}))


def _at(xs, ys, acc):
    """節 xs（小さい順。0〜1）の値 ys を直線でつないだ、精度 acc の倍率。範囲の外は端の値"""
    if acc is None or acc != acc or acc <= 0:
        return 0.0
    if acc >= 1:
        return ys[-1]
    i = bisect.bisect_right(xs, acc)
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    return y0 + (acc - x0) / (x1 - x0) * (y1 - y0)


@functools.lru_cache(maxsize=4096)   # ★は 0.01 刻みで 1500 通りほど
def standard(stars: float):
    """★ → 標準の曲線 (精度の節, 倍率)。表の★の節の間は直線・端の外は端の節"""
    s = min(max(stars, STARS[0]), STARS[-1])
    i = min(bisect.bisect_right(STARS, s), len(STARS) - 1)
    t = (s - STARS[i - 1]) / (STARS[i] - STARS[i - 1])
    return ACCS, tuple(a + t * (b - a) for a, b in zip(TABLE[i - 1], TABLE[i]))


def thin(points) -> str:
    """API の曲線 [(精度, 倍率)]（精度の小さい順）→ leaderboards の pp_curve に残す文字（NODES の倍率の並びの JSON）"""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return json.dumps([round(_at(xs, ys, a), 5) for a in NODES], separators=(',', ':'))


@functools.lru_cache(maxsize=4096)
def _read(text):
    try:
        ys = tuple(float(v) for v in json.loads(text))
    except (TypeError, ValueError):
        return None
    return (NODES, ys) if len(ys) == len(NODES) else None


def curve_of(lb):
    """leaderboards の1行 → その譜面の曲線 (精度の節, 倍率)。残していなければ None（曲線が無いと分かっている印 '[]' も）"""
    try:
        text = lb['pp_curve']
    except (KeyError, IndexError):   # API の応答から作った行・前の版の DB を読むだけの道具
        return None
    return _read(text) if text else None


def curve_value(acc: float, stars: float, curve=None) -> float:
    """精度（0〜1）→ 曲線の倍率。curve は curve_of（無ければ★の標準の曲線）"""
    return _at(*(curve or standard(stars)), acc)


def pp(acc: float, stars: float, curve=None) -> float:
    """その精度（モディファイアを掛けた後）と★の PP"""
    if not stars or stars <= 0:
        return 0.0
    return stars * PP_PER_STAR * curve_value(acc, stars, curve)


def pp_func(stars: float, curve=None) -> Callable[[float], float]:
    """★ → 「精度 → PP」の関数（recommend.py が ppcalc.pp_func_of_row の代わりに使う）"""
    k = (stars or 0.0) * PP_PER_STAR
    if k <= 0:
        return lambda acc: 0.0
    xs, ys = curve or standard(stars)

    def f(acc: float) -> float:
        return k * _at(xs, ys, acc) if 0 < acc <= 1 else 0.0
    return f


def pp_func_of_row(lb) -> Callable[[float], float]:
    """leaderboards の1行（ScoreSaber の DB）→ 「精度 → PP」の関数"""
    return pp_func(lb['stars'], curve_of(lb))


def pp_from_row(acc: float, lb) -> float:
    """leaderboards の1行（ScoreSaber の DB）と精度から PP（review.py の acc_pp）"""
    return pp(acc, lb['stars'], curve_of(lb))


def exact(acc: float, lb) -> bool:
    """その精度の PP を、式で ScoreSaber と同じ値にできるか: 譜面の曲線があるか、どの譜面でも曲線が同じ所（標準の曲線は、その外では譜面ごとにずれる）"""
    return curve_of(lb) is not None or (acc <= SAME_ACC and (lb['stars'] or 0) <= SAME_STARS)
