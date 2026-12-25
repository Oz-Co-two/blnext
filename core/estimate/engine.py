# 推定の結果をためておく。曲線・残差・類似度と曲ごとの推定は、データか計算の設定が変わった時だけ作り直す
# （条件の変更では組み立て＝assemble.py だけをやり直す。仕様書「条件を変えてからの再計算は1秒以内」）。
# 計算の設定はセットごとに違ってよいので、設定の値の組ごとにためておく（同じ値のセット同士は同じ結果を使う）
import threading, time
from collections import OrderedDict

from . import model as M, recommend as R
from .. import sources

# source（データの取り先。ScoreSaber 対応）も入れる: 取り先が違うセットは別の DB・別の人なので、似ている人の画面のタブも分かれる。
# player_id は取り先のプレイヤー（ScoreSaber のセットは ss_player_id の値。model_key）。BL＋SS のセットは BeatLeader のデータで推定するので、
# 計算の設定が同じ BeatLeader のセットと同じ鍵になる（sources.db_of）
MODEL_KEYS = ('player_id', 'pool_above', 'pool_below', 'pool_max', 'min_scores', 'self_half_life_days', 'min_overlap', 'overlap_shrink',
              'top_similar', 'source')
EST_KEYS = ('min_similar_on_map', 'self_weight', 'similar_prior', 'fc_gap_factor', 'stall_play_count', 'stall_days',
            'beyond_star_factor', 'clear_factor', 'unplayed_pass_drop', 'unplayed_tech_drop', 'acc_cap_margin')
KEEP = 6   # ためておく組の数（セットの数より少し多めに。古い物から捨てる）


def _key_str(v):
    """鍵の中の1つの値。1 と 1.0 は同じにする（設定は 3.0 を 3 と読むが、初期値に 1.0 と書いた項目があると文字が違ってしまう）"""
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def model_key(values):
    """曲線・残差・似ている人（model.build）に効く設定の値の組（values は1つのセットから見た全項目の値）。Engine はこの組ごとに
    model をためて、同じ組のセットどうしで共有する。似ている人の画面のタブも、この組でセットをまとめる（serve.py の _similar_groups）"""
    v = {**values, 'player_id': sources.player_of(values), 'source': sources.db_of(sources.of(values))}
    return tuple(_key_str(v[k]) for k in MODEL_KEYS)


def est_key(values):
    """曲ごとの推定（recommend.estimate）に効く設定の値の組（model_key も入る）"""
    return model_key(values) + tuple(_key_str(values[k]) for k in EST_KEYS)


def data_key(store):
    """その DB のデータの印（変わったら推定を作り直す。core/estimate/both.py も使う）"""
    return store.meta('last_run_at'), store.meta('ranking_at'), store.meta('self_scores_synced_at')


class Engine:
    """store の取り先（store.source）のデータで推定する。ScoreSaber は別の Engine（serve.py の SS_ENGINE）で、セットの source で選ぶ"""
    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self._lock = threading.Lock()
        self._models = OrderedDict()   # mkey → model（None＝データが無い）
        self._ests = OrderedDict()     # ekey → 推定の並び
        self._dk = None

    @staticmethod
    def _put(cache, key, value):
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > KEEP:
            cache.popitem(last=False)

    def get(self, settings=None):
        """(model, 推定の並び)。settings はセットから見た設定（Settings.view）。省略時は画面で開いているセット。データが無ければ (None, [])"""
        with self._lock:
            # データの印と設定の値は鍵を取ってから読む。前に読むと、ほかの呼び出し（取得の後に先に作る serve.warm_engine など）の
            # 計算を待っている間に取得が終わった時、その呼び出しが新しいデータで作った結果を、待つ前の古い印で全部捨てて作り直した
            s = (settings or self.settings).values()
            dk = data_key(self.store)
            mkey = model_key(s)
            ekey = est_key(s)
            if dk != self._dk:   # データが変わったら全部作り直す
                self._models.clear()
                self._ests.clear()
                self._dk = dk
            if mkey not in self._models:
                model = M.build(self.store, settings or self.settings, int(time.time()))
                if model is not None:
                    M.save_similarities(self.store, model)
                self._put(self._models, mkey, model)
                for k in [k for k in self._ests if k[:len(mkey)] == mkey]:   # 前の model で求めた推定は捨てる
                    del self._ests[k]
            model = self._models[mkey]
            self._models.move_to_end(mkey)
            if model is None:
                return None, []
            if ekey not in self._ests:
                self._put(self._ests, ekey, R.estimate(self.store, model, settings or self.settings, model.built_at))
            est = self._ests[ekey]
            self._ests.move_to_end(ekey)
            return model, est
