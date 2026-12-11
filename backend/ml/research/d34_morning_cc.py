"""D34 (2026-11-29): morning-time Red Flag comparison for the case-crossover candidate (D30). The morning
measures are ranking-only (capture at Red Flag's pre-06:00 alarm rate, AUROC), so the case-crossover score
is passed to ml.research.morning_eval.score unchanged in every other respect, via a fit_combined stand-in.

  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.d34_morning_cc --data merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --cache morning_cache --rfw rfw --out morning_eval_cc.json
"""
import argparse

import numpy as np
import pandas as pd

from ml import train_ab as T

from ml.research import morning_eval as M
from ml.absolute_risk import _logit

BETA = 3.0
PLACE_CTL = ("spatial", "same_season")
DAY_CTL = ("same_place", "same_place_day")


class CaseCrossover:
    """place model + BETA x day model + growth model, as one score (ranking only)."""

    SKIP = {}  # {"place"|"day"|"growth": [cols]} kept out of that part (e.g. place-only inputs out of the day model)

    def __init__(self, dev, b_dev):
        ct, fire = dev["control_type"].fillna("").values, dev["fire"].values == 1
        cc = lambda part: ([c for c in T.COLS if c not in self.SKIP.get(part, [])],
                           [k for c, k in zip(T.COLS, T.CST) if c not in self.SKIP.get(part, [])])
        self.p = T._fit(dev[fire | np.isin(ct, PLACE_CTL)], "fire", *cc("place"))
        self.d = T._fit(dev[fire | np.isin(ct, DAY_CTL)], "fire", *cc("day"))
        self.b = T._fit(b_dev, "large", *cc("growth"))
        self.cols = list(T.COLS)

    def predict_proba(self, X, pi=None):
        X = pd.DataFrame(np.asarray(X, float), columns=self.cols)
        clip = lambda p: np.clip(p, 1e-9, 1 - 1e-9)
        part = lambda f: clip(f[0].predict_proba(f[1].transform(X[f[2]].values))[:, 1])
        s = _logit(part(self.p)) + BETA * _logit(part(self.d)) + np.log(part(self.b))
        p = 1 / (1 + np.exp(-s))
        return np.c_[1 - p, p]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--cache", "--rfw", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    T.fit_combined = CaseCrossover
    M.score(a.data, a.growth, a.weights, a.cache, a.rfw, a.out)
