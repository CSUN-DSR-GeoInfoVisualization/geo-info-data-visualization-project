"""v4.0 autoresearch CANDIDATE: the ONE file the loop edits (Karpathy's train.py role).

Must provide fit(dev_train, growth_train) -> object with .predict(rows) -> probability of a large-fire start.
Everything below is fair game: which inputs, which model part each goes in, the lightning part, settings.
Rules: inputs must be known by 06:00 on the scored day (lesson 21) and come from >= 2 sources; no labels from
the rows being predicted; simpler beats equal.

v4.0-dev.1 (baseline) = the live v3.18 recipe + fuel type (F1):
  main part: case-crossover (place, day, growth) on INPUTS minus DROP, mapped to the v3.7 recipe's probability
  level and averaged 50/50 with it; lightning part: monotone HistGB on large lightning-caused starts;
  P = 1 - (1 - P_main)(1 - P_lightning), then a level constant fitted on the training rows.
"""
import os

os.environ.setdefault("V317", "1")  # lightning part includes the dry-thunder inputs (set before ml.v314 is imported)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import train_ab as T, v39  # noqa: E402
from ml.v314 import light_model, LIGHT  # noqa: E402
from ml.measure_audit import population_rows, real_rate_weights  # noqa: E402

DROP = ("road_m", "air_temp_encoded", "temp_anom", "vpd_max_event")  # v3.10 road + v3.16 heat family
EXTRA = [("years_since_fire", 0), ("rh_max_overnight", -1), ("wet_pct", 0), ("tree_stress", 0),
         ("grass_share", 0), ("shrub_share", 0)]  # v3.9 four + F1 fuel type
PARTS = {"years_since_fire": ("place", "growth"), "rh_max_overnight": ("place", "day", "growth"),
         "wet_pct": ("place", "growth"), "tree_stress": ("place", "growth"),
         "grass_share": ("place", "day", "growth"), "shrub_share": ("place", "day", "growth")}  # dev.8 (= dev.6 re-run clean)
GROWTH_W = 1.5  # dev.11: weight of log(growth) in the case-crossover score (v3.9 used 1): top-rank precision (PR-AUC ties vs BI, Fosberg)
BLEND_W = 0.75  # dev.9 (= dev.4 re-run clean on dev.8)


class Model:
    def __init__(self, dev, b):
        cols = [c for c in T.COLS if c not in DROP] + [c for c, _ in EXTRA]
        cst = [k for c, k in zip(T.COLS, T.CST) if c not in DROP] + [k for _, k in EXTRA]
        v39.PARTS = PARTS
        self.cc = v39.CaseCrossover(dev, b, cols, cst)
        cc, X_ = self.cc, None

        def raw(X, cc=cc):  # same as v39.CaseCrossover.raw, with GROWTH_W on the growth part
            Xd = pd.DataFrame(np.asarray(X, float), columns=cc.cols)
            clip = lambda q: np.clip(q, 1e-9, 1 - 1e-9)
            part = lambda f: clip(f[0].predict_proba(f[1].transform(Xd[f[2]].values))[:, 1])
            return v39._logit(part(cc.p)) + v39.BETA * v39._logit(part(cc.d)) + GROWTH_W * np.log(part(cc.b))
        self.cc.raw = raw
        self.m37 = T.fit_combined(dev, b)
        self.ref_s = np.sort(self.cc.raw(dev[cols].values))
        self.ref_p37 = np.sort(self._p37(dev))
        self.light = light_model(dev)
        # dev.2 (best): level constant fitted on training fires + random spots at the real tile-day rate
        p = self._combine(dev)
        w, y = T._population_weights(dev), dev["large_start"].values
        pop = population_rows(dev["control_type"].fillna("").values)
        wr = real_rate_weights(y[pop], w[pop], None)  # dev.2 exactly: one real rate (per-year here lost ranking: dev.7)
        self.k = float(np.average(y[pop], weights=wr) / np.average(p[pop], weights=wr))
        self.cols = cols

    def _p37(self, rows):
        return self.m37.predict_proba(rows[self.m37.cols].values, pi=T._row_pi(rows))[:, 1]

    def _combine(self, rows):
        s = self.cc.raw(rows[[c for c in self.cc.cols]].values)
        q = np.clip(np.searchsorted(self.ref_s, s) / len(self.ref_s), 0, 1)
        pm = BLEND_W * np.quantile(self.ref_p37, q) + (1 - BLEND_W) * self._p37(rows)
        return 1 - (1 - pm) * (1 - self.light(rows))

    def predict(self, rows):
        return self._combine(rows) * self.k


assert any(c == "own_dry_thunder" for c, _ in LIGHT), "lightning part must include the dry-thunder inputs"


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)
