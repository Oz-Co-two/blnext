# BL＋SS のセット（両方でランクの譜面だけから作るセット）の推定（2026-12-20・v2.2.0。docs/spec.md の「BL＋SS のセット」）。
#  - 精度・クリアの見込み・確からしさ・精度の上限・印は BeatLeader の推定（engine.Engine）のまま。同じ譜面の1回のプレイが両方に入るので、取れる
#    精度は1つでよい。自己ベストを隠して当てる試しで、BeatLeader の推定は偏りがほぼ無く、ScoreSaber の推定は高めに出た（作者の調べ）。
#    クリアの見込み・pass／tech の評価も BeatLeader にしか無い
#  - PP と増える総PP だけを両方の式で求める。ScoreSaber の増えは、BeatLeader の推定と同じ幅（AccDist の中心・精度の上限）で、ScoreSaber の
#    自己ベストを超えた時の増えを平均する（recommend.expected_gain）
#  - 並び順の値は sqrt(BeatLeader の増え × ScoreSaber の増え) × 確からしさ × クリアの見込み。掛け算にしたのは、2つの総PP の目盛りの違いに
#    依らず、両方で稼げる曲が上に来るから（足すと、目盛りの大きい方だけで決まる。片方が 0 なら 0 で、自動では入らない＝assemble の nogain）
# 曲には ScoreSaber の分を ss: {id, stars, best_acc, best_pp, best_time, est_pp, gain, p_up, gain_up, rank_up} として持たせる。譜面の ID・★・
# 自己ベストなど、ほかの項目は BeatLeader の物
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field, replace

from . import recommend as R, sspp
from .engine import KEEP, data_key, est_key
from .. import sources


@dataclass
class Side:
    """BL＋SS のセットの ScoreSaber の側（model.Model の ss）。まとめの見込み（assemble.py）と出力の記録（serve.py）に使う"""
    player_id: str
    pp: float
    rank: int                                         # 国内順位
    others: object                                    # 同じ国の人の PP（recommend.others_pp）
    my_scores: dict = field(default_factory=dict)     # ScoreSaber の譜面の ID → 自分のスコアの行


def side_of(store, player_id):
    """ScoreSaber の DB から Side を作る。自分のデータがまだ無い（まだ取得していない・人を変えた・ランクのスコアが無い）なら None"""
    me = store.q1('SELECT * FROM players WHERE player_id=? AND is_self=1', (player_id,)) if player_id else None
    rows = store.q('SELECT * FROM scores WHERE player_id=?', (player_id,)) if me and me['country_rank'] else []
    if not rows:
        return None
    return Side(player_id, me['pp'] or 0.0, me['country_rank'], R.others_pp(store, player_id), {r['leaderboard_id']: r for r in rows})


def ss_part(c, lb, row, total, side):
    """1曲の ScoreSaber の分。c は BeatLeader の推定の曲、lb は ScoreSaber の同じ譜面の行、row は ScoreSaber の自分のスコアの行（無ければ None）、
    total は ScoreSaber の自分の総PP（recommend.Gain）。NF の自己ベストは無い物とみなす（recommend.estimate と同じ扱い）"""
    pp_at = sspp.pp_func_of_row(lb)
    cur = (row['pp'] or 0.0) if row else 0.0
    best = row['acc'] if row and 'NF' not in (row['modifiers'] or '') else None
    p_up, g = R.expected_gain(R.AccDist(c['center'], c['has_self']), best, lambda x: max(0.0, total.after(pp_at(x), cur) - total.total),
                              (c['acc_cap'] or {}).get('acc'))
    return {'id': lb['leaderboard_id'], 'stars': lb['stars'], 'best_acc': row['acc'] if row else None, 'best_pp': cur if row else None,
            'best_time': row['timeset'] if row else None, 'est_pp': pp_at(c['est_acc']), 'gain': g, 'p_up': p_up if best else None,
            'gain_up': g / p_up if g > 0 else 0.0, 'rank_up': R.rank_up(side.others, side.pp, g)}


def estimate(est, store, side, clear_factor):
    """BeatLeader の推定の並び est のうち ScoreSaber でもランクの曲に、ScoreSaber の分（ss）を足して並べ直す（store は ScoreSaber の DB）。
    est の曲は BeatLeader のセットと同じ物なので書き換えず、写した物を返す"""
    lbs = store.q('SELECT * FROM leaderboards WHERE status=3 AND stars>0')
    by = {}
    for lb in lbs:
        key = sources.song_key(lb['hash'], lb['mode'], lb['difficulty'])
        if key[0] and (key not in by or lb['leaderboard_id'] in side.my_scores):   # 同じ譜面が2つあれば、自分のスコアのある方
            by[key] = lb
    ranked = {lb['leaderboard_id'] for lb in lbs}
    total = R.Gain([r['pp'] for r in side.my_scores.values() if r['leaderboard_id'] in ranked])
    out = []
    for c in est:
        lb = by.get(sources.song_key(c['hash'], c['mode'], c['difficulty']))
        if lb is None:
            continue
        x = ss_part(c, lb, side.my_scores.get(lb['leaderboard_id']), total, side)
        out.append({**c, 'ss': x, 'score': math.sqrt(max(0.0, c['gain']) * max(0.0, x['gain'])) * c['confidence'] * R.clear_mul(c['clear'], clear_factor)})
    out.sort(key=lambda c: -c['score'])
    return out


class BothEngine:
    """BL＋SS のセットの推定をためておく（Engine と同じ形の get）。engine は BeatLeader の Engine、ss_store は ScoreSaber の DB を返す関数
    （使えなければ None: ScoreSaber を使っていない・前の枠のデータのまま）。どちらかのデータか、計算の設定・ScoreSaber のプレイヤーが変わった時だけ作り直す"""
    def __init__(self, engine, settings, ss_store):
        self.engine, self.settings, self.ss_store = engine, settings, ss_store
        self._lock = threading.Lock()
        self._kept = OrderedDict()   # est_key → (BeatLeader の model, 推定, ScoreSaber の DB と印, 結果)

    def get(self, settings=None):
        """(model, 推定の並び)。model は BeatLeader の model に ScoreSaber の側（ss）を付けた写し。どちらかのデータが無ければ (None, [])"""
        with self._lock:   # 印は鍵を取ってから読む（Engine.get と同じ。待っている間に取得が終わっても、新しいデータで1回だけ作る）
            view = settings or self.settings
            model, est = self.engine.get(view)
            store = self.ss_store()
            if model is None or store is None:
                return None, []
            s = view.values()
            pid = sources.player_of(s, sources.SS)
            mark = (store, data_key(store), pid)
            key = est_key(s)
            was = self._kept.get(key)
            if was is None or was[0] is not model or was[1] is not est or was[2] != mark:
                side = side_of(store, pid)
                got = (None, []) if side is None else (replace(model, ss=side), estimate(est, store, side, float(s['clear_factor'])))
                was = self._kept[key] = (model, est, mark, got)
            self._kept.move_to_end(key)
            while len(self._kept) > KEEP:
                self._kept.popitem(last=False)
            return was[3]
