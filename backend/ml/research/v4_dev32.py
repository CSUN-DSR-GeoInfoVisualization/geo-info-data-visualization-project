"""v4.0-dev.32 (registry D.bt, pre-registered 2026-12-12): dev.31 x a size head.

D.bs found FireScope's only top-ranked misses are small fires on extreme days, and that within a day the fires that grow
large are the remote, steep, fuel-rich ones (pair-AUC 0.64-0.65 per input). The size head is trained ONLY on fire rows to
separate large from small fires; the score becomes  p = dev.31 x (q / mean q)^a,  q = size-head probability, a chosen on
the training folds only (out-of-fold q) by within-day large-vs-small pair-AUC. The level constant is refitted exactly as
dev.31 fits its own. dev.31 itself is unchanged (frozen live artifact).
"""
import zlib

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

import ml.v4_dev31 as base
from ml import gates, train_ab as T
from ml.measure_audit import population_rows, real_rate_weights

ALPHAS = np.arange(0, 2.01, 0.25)


def _head():
    return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=40,
                                          l2_regularization=1.0, random_state=0)


def _X(rows, cols):
    rows = base.with_night(rows)  # dev.31's inputs include the overnight-thunder columns it adds at predict time
    return rows[cols].apply(pd.to_numeric, errors="coerce").values


def pair_auc(score, y, group):
    """Share of (large, small) pairs within the same group where the large fire scores higher (ties 0.5)."""
    w = n = 0.0
    for g in np.unique(group):
        m = group == g
        L, S = score[m & (y == 1)], score[m & (y == 0)]
        if len(L) and len(S):
            d = L[:, None] - S[None, :]
            w += (d > 0).sum() + 0.5 * (d == 0).sum(); n += d.size
    return w / n if n else np.nan


def day_region(rows):
    return (rows.acq_date.astype(str).str[:10] + "|" + gates.region_of(
        rows.lat.astype(float).values, pd.to_numeric(rows.elevation).fillna(0).values)).values


class Model:
    def __init__(self, dev, b):
        self.base = base.fit(dev, b)
        self.cols = self.base.cols
        fires = dev[dev.fire == 1]
        # inner folds by DATE (3 folds; a fire and its same-day controls stay together). Not by 5-year block: with the test
        # and audit blocks held out, dropping one more block leaves dev.31's grouped calibration a single group (it fails).
        fold = lambda d: d.acq_date.astype(str).str[:10].map(lambda s: zlib.crc32(s.encode()) % 3).values
        dev_f, b_f = fold(dev), fold(b)
        y, grp = fires.large_start.values, fold(fires)
        # out-of-fold q AND out-of-fold dev.31 on the training fires (3 date folds), so the exponent is chosen on
        # held-out scores for both (fix 2026-12-12: the first D.bt run compared in-sample dev.31 with held-out q; a = 0 everywhere)
        q_oof, p_f = np.full(len(fires), np.nan), np.full(len(fires), np.nan)
        for g in np.unique(grp):
            tr = grp != g
            if y[tr].min() == y[tr].max():
                continue
            inner = base.fit(dev[dev_f != g].copy(), b[b_f != g].copy())
            p_f[~tr] = inner.predict(fires[~tr].copy())
            q_oof[~tr] = _head().fit(_X(fires[tr], self.cols), y[tr]).predict_proba(_X(fires[~tr], self.cols))[:, 1]
        dr = day_region(fires)
        ok = ~np.isnan(q_oof) & ~np.isnan(p_f)
        self.folds_used = sorted(int(g) for g in np.unique(grp[ok]))  # date folds with held-out scores
        if len(self.folds_used) < 2:
            raise ValueError(f"dev.32: only {len(self.folds_used)} held-out training block(s) usable for the exponent")
        mq = float(np.mean(q_oof[ok]))
        scores = {a: pair_auc(p_f[ok] * (q_oof[ok] / mq) ** a, y[ok], dr[ok]) for a in ALPHAS}
        self.alpha = float(max(scores, key=lambda a: (scores[a], -a)))  # ties -> smaller exponent (simpler)
        self.alpha_scores = {float(a): round(float(v), 4) for a, v in scores.items()}
        self.head = _head().fit(_X(fires, self.cols), y)
        self.mq = float(np.mean(self.head.predict_proba(_X(fires, self.cols))[:, 1]))
        # level constant refitted exactly as dev.31 fits its own (training fires + random spots at the real rate)
        p = self._raw(dev)
        w, yd = T._population_weights(dev), dev["large_start"].values
        pop = population_rows(dev["control_type"].fillna("").values)
        wr = real_rate_weights(yd[pop], w[pop], None)
        self.k = float(np.average(yd[pop], weights=wr) / np.average(p[pop], weights=wr))

    def _raw(self, rows):
        q = self.head.predict_proba(_X(rows, self.cols))[:, 1]
        return self.base.predict(rows.copy()) * (q / self.mq) ** self.alpha

    def predict(self, rows):
        return np.clip(self._raw(rows) * self.k, 0, 1)


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)
