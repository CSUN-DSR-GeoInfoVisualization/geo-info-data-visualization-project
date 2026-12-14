"""v4.0-dev.34, PRODUCTION copy of ml/research/v4_dev34.py (frozen 2026-12-13, live model). v4.0-dev.34 (registry D.by, 2026-12-12): dev.33 with inner folds by YEAR (D.bv: date folds split a multi-day fire
across folds, so the "held-out" scores had seen the same fire and were over-sharp). Otherwise dev.33 unchanged.

D.bu: dev.32 more than doubled search-fold PR-AUC but its Brier skill went negative: (q / mean q)^a with a up to 2 stretches
the top of the scale and one constant only fixes the mean. dev.33 = sigmoid(c0 + c1 * log(dev.32 raw)), c0/c1 fitted on
OUT-OF-FOLD raw scores of every training row (same 3 date folds) at the real rate. Monotone, so every ranking measure
(AUROC, PR-AUC, top 1 %, pair-AUC) equals dev.32's exactly; only Brier and log loss can change. dev.32 notes follow.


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
from sklearn.linear_model import LogisticRegression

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
        fold = lambda d: d.acq_date.astype(str).str[:4].map(lambda s: zlib.crc32(s.encode()) % 3).values  # dev.34: by year
        dev_f, b_f = fold(dev), fold(b)
        y, grp = fires.large_start.values, fold(fires)
        # out-of-fold q AND out-of-fold dev.31 on the training fires (3 date folds), so the exponent is chosen on
        # held-out scores for both (fix 2026-12-12: the first D.bt run compared in-sample dev.31 with held-out q; a = 0 everywhere)
        # dev.33: every held-out training row is scored (not only fires), for the calibration below; the fires' scores
        # are the same numbers dev.32 computed, so the exponent is identical
        is_f = dev.fire.values == 1
        p_all, q_all = np.full(len(dev), np.nan), np.full(len(dev), np.nan)
        for g in np.unique(grp):
            tr = grp != g
            if y[tr].min() == y[tr].max():
                continue
            te = dev_f == g
            try:  # D.ca: a year fold can leave one 5-year block in a small window; dev.31's grouped calibration then
                inner = base.fit(dev[~te].copy(), b[b_f != g].copy())  # cannot fit -> that fold is skipped (>= 2 required below)
            except ValueError:
                continue
            p_all[te] = inner.predict(dev[te].copy())
            q_all[te] = _head().fit(_X(fires[tr], self.cols), y[tr]).predict_proba(_X(dev[te], self.cols))[:, 1]
        p_f, q_oof = p_all[is_f], q_all[is_f]
        dr = day_region(fires)
        ok = ~np.isnan(q_oof) & ~np.isnan(p_f)
        self.folds_used = sorted(int(g) for g in np.unique(grp[ok]))  # date folds with held-out scores
        if len(self.folds_used) < 2:
            raise ValueError(f"dev.34: only {len(self.folds_used)} held-out training block(s) usable for the exponent")
        mq = float(np.mean(q_oof[ok]))
        scores = {a: pair_auc(p_f[ok] * (q_oof[ok] / mq) ** a, y[ok], dr[ok]) for a in ALPHAS}
        self.alpha = float(max(scores, key=lambda a: (scores[a], -a)))  # ties -> smaller exponent (simpler)
        self.alpha_scores = {float(a): round(float(v), 4) for a, v in scores.items()}
        self.head = _head().fit(_X(fires, self.cols), y)
        self.mq = float(np.mean(self.head.predict_proba(_X(fires, self.cols))[:, 1]))
        # monotone calibration on out-of-fold raw scores (training fires + random spots at the real rate, as dev.31's level)
        raw = p_all * (q_all / mq) ** self.alpha
        w, yd = T._population_weights(dev), dev["large_start"].values
        pop = population_rows(dev["control_type"].fillna("").values) & ~np.isnan(raw)
        wr = real_rate_weights(yd[pop], w[pop], None)
        lr = LogisticRegression(C=1e6).fit(np.log(np.clip(raw[pop], 1e-12, None)).reshape(-1, 1), yd[pop], sample_weight=wr)
        self.c0, self.c1 = float(lr.intercept_[0]), float(lr.coef_[0, 0])
        assert self.c1 > 0, f"dev.34 calibration slope {self.c1} not positive: ranking would flip"

    def _raw(self, rows):
        q = self.head.predict_proba(_X(rows, self.cols))[:, 1]
        return self.base.predict(rows.copy()) * (q / self.mq) ** self.alpha

    def predict(self, rows):
        z = self.c0 + self.c1 * np.log(np.clip(self._raw(rows), 1e-12, None))
        return 1 / (1 + np.exp(-z))


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)
