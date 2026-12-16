# ScoreSaber の PP の計算（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。
#   PP ＝ ★ × PP_PER_STAR × 曲線(精度)。曲線は区切りの点の間を直線でつなぐ。総PP は PP の高い順に 0.965^i を掛けた合計（BeatLeader と同じ重み）。
#   精度は「モディファイアを掛けた点数 ÷ 最大の点数」（ScoreSaber の PP はこの精度で決まる。NF・NO などの減点も入る）。
#   推定（recommend.py）はモディファイア無しで遊ぶ前提なので、素の精度で読む。
# 出どころ（確かめた結果は docs/開発メモ/推定.md の「ScoreSaber の PP」）:
#   - 曲線: ScoreSaber の API `GET https://scoresaber.com/api/v2/realms/1/pp-curve` の curve（2026-12-09 に取った値をそのまま写した）。
#     同じ応答の positiveModifierCurve は positiveModifiers が true の譜面の物で、ランクの譜面は全部 false なので使わない。
#   - PP_PER_STAR: ScoreSaber の v1 API の譜面の maxPP（★ × この値。曲線の 95% の点が 1）と合う値。BeatLeader の
#     beatleader-website・MapMaven も同じ値。scoresaber-reloaded の 42.117208413 とは 0.007% 違うが、ScoreSaber の★は小数 2 桁に
#     丸めて返るので、どちらでも PP の差は ±0.2 の中（本物のスコアで照合した。tools/verify_ss_pp.py・docs/開発メモ/推定.md）。
#   - 重み: ScoreSaber の API の realm の decayFactor（0.965）。
import bisect
from typing import Callable

FORMULA = 'ss-curve-v3'   # 式の版（変えたら上げる。取得の「式と合わない」の知らせの印）
PP_PER_STAR = 42.114296
WEIGHT_BASE = 0.965
CURVE = (   # (精度, 倍率)。精度の小さい順
    (0.0, 0.0), (0.6, 0.18223233667439062), (0.65, 0.5866010012767576), (0.7, 0.6125565959114954),
    (0.75, 0.6451808210101443), (0.8, 0.6872268862950283), (0.825, 0.7150465663454271), (0.85, 0.7462290664143185),
    (0.875, 0.7816934560296046), (0.9, 0.825756123560842), (0.91, 0.8488375988124467), (0.92, 0.8728710341448851),
    (0.93, 0.9039994071865736), (0.94, 0.9417362980580238), (0.95, 1.0), (0.955, 1.0388633331418984),
    (0.96, 1.0871883573850478), (0.965, 1.1552120359501035), (0.97, 1.2485807759957321), (0.9725, 1.3090333065057616),
    (0.975, 1.3807102743105126), (0.9775, 1.4664726399289512), (0.98, 1.5702410055532239), (0.9825, 1.697536248647543),
    (0.985, 1.8563887693647105), (0.9875, 2.058947159052738), (0.99, 2.324506282149922), (0.99125, 2.4902905794106913),
    (0.9925, 2.685667856592722), (0.99375, 2.9190155639254955), (0.995, 3.2022017597337955), (0.99625, 3.5526145337555373),
    (0.9975, 3.996793606763322), (0.99825, 4.325027383589547), (0.999, 4.715470646416203), (0.9995, 5.019543595874787),
    (1.0, 5.367394282890631),
)
_XS = [x for x, _ in CURVE]


def curve_value(acc: float) -> float:
    """精度（0〜1）→ 曲線の倍率。範囲の外は端の値"""
    if acc is None or acc != acc or acc <= 0:
        return 0.0
    if acc >= 1:
        return CURVE[-1][1]
    i = bisect.bisect_right(_XS, acc)
    (x0, y0), (x1, y1) = CURVE[i - 1], CURVE[i]
    return y0 + (acc - x0) / (x1 - x0) * (y1 - y0)


def pp(acc: float, stars: float) -> float:
    """その精度（モディファイアを掛けた後）と★の PP"""
    if not stars or stars <= 0:
        return 0.0
    return stars * PP_PER_STAR * curve_value(acc)


def pp_func(stars: float) -> Callable[[float], float]:
    """★ → 「精度 → PP」の関数（recommend.py が ppcalc.pp_func_of_row の代わりに使う）"""
    k = (stars or 0.0) * PP_PER_STAR

    def f(acc: float) -> float:
        return k * curve_value(acc) if k > 0 and 0 < acc <= 1 else 0.0
    return f


def pp_func_of_row(lb) -> Callable[[float], float]:
    """leaderboards の1行（ScoreSaber の DB）→ 「精度 → PP」の関数"""
    return pp_func(lb['stars'])


def pp_from_row(acc: float, lb) -> float:
    """leaderboards の1行（ScoreSaber の DB）と精度から PP（review.py の acc_pp）"""
    return pp(acc, lb['stars'])
