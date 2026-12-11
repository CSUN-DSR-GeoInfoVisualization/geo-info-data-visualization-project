"""D19 (2026-11-29): the combined v3.8 candidate. v3.7's inputs + wind near people (D18b), trained with the
same-place-day controls (D12, merged_v38), probabilities quantile-mapped onto the v3.7 recipe's levels on
development rows (D17). Judged against the v3.7 recipe on both locked tests (dev-trained, paired bootstrap).

  OMP_NUM_THREADS=4 python -m ml.research.d19_candidate --v37 merged_v37.csv --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --out d19.json
"""
import argparse
import json

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from ml import train_ab as T
from ml.research.d16_cal import _level, _rows
from ml.research.d17_cal import quantile_map
from ml.research.d18_parts import wind_people
from ml.rfw_gap import capture


def _met(p, y, w, b):
    return {"AUROC": roc_auc_score(y, p, sample_weight=w), "PR-AUC": average_precision_score(y, p, sample_weight=w),
            "cap10": capture(p, y, w, .10), "cap3": capture(p, y, w, .03),
            "Brier skill": 1 - np.average((p - y) ** 2, weights=w) / (b * (1 - b))}


def main(v37, v38, growth, weights_path, out, map_rows="v3.8"):
    weights = json.load(open(weights_path))["weights"]
    dev7, t7, b7 = _rows(v37, growth, weights)
    dev8, t8, b8 = _rows(v38, growth, weights)
    for x in (dev7, t7, b7, dev8, t8, b8):
        x["wind_people"] = wind_people(x)
    cols0, cst0 = list(T.COLS), list(T.CST)
    try:
        m7 = T.fit_combined(dev7, b7)                                   # live recipe
        T.COLS[:], T.CST[:] = cols0 + ["wind_people"], cst0 + [1]
        m8 = T.fit_combined(dev8, b8)                                   # candidate
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
    mr = dev8 if map_rows == "v3.8" else dev7   # rows the quantile map is fitted on (development years only)
    pi = T._row_pi(mr)
    f = quantile_map(m8.predict_proba(mr[m8.cols].values, pi=pi)[:, 1],
                     m7.predict_proba(mr[m7.cols].values, pi=pi)[:, 1], T._population_weights(mr))
    res = {}
    for tn, t in (("established locked", t7), ("day-control locked", t8)):
        y, w = t["large_start"].values, T._population_weights(t); b = float(np.average(y, weights=w))
        P = {"v3.7 recipe": m7.predict_proba(t[m7.cols].values, pi=T._row_pi(t))[:, 1],
             "candidate": f(m8.predict_proba(t[m8.cols].values, pi=T._row_pi(t))[:, 1])}
        r = {n: {**{k: float(f"{v:.4g}") for k, v in _met(p, y, w, b).items()}, "level": _level(p, y, w)} for n, p in P.items()}
        rng = np.random.default_rng(0); fi, ci = np.where(y == 1)[0], np.where(y == 0)[0]; D = {k: [] for k in _met(P["candidate"], y, w, b)}
        for _ in range(1000):
            i = np.r_[rng.choice(fi, len(fi)), rng.choice(ci, len(ci))]
            a_, b_ = _met(P["candidate"][i], y[i], w[i], b), _met(P["v3.7 recipe"][i], y[i], w[i], b)
            for k in D:
                D[k].append(a_[k] - b_[k])
        r["candidate - v3.7, 90% CI"] = {k: [float(f"{q:.3g}") for q in np.percentile(v, [5, 95])] for k, v in D.items()}
        r["verdict"] = {k: ("win" if lo > 0 else "loss" if hi < 0 else "tie") for k, (lo, hi) in r["candidate - v3.7, 90% CI"].items()}
        res[tn] = r
        print(tn, json.dumps(r), flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v37", "--v38", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    ap.add_argument("--map-rows", default="v3.8", choices=["v3.8", "v3.7"])
    a = ap.parse_args()
    main(a.v37, a.v38, a.growth, a.weights, a.out, a.map_rows)
