"""D17 (2026-11-29): a calibration for v3.8 that holds across periods. D16: v3.8's probability level swings
by period (0.63x the true rate in 2018-23, 1.9x on the 2024-25 locked test) and the pooled fit follows the
large, fire-rich periods. Variants of the ranking-safe rescaling (p = sigmoid(c + d * z)):
  pooled     as shipped (each row by its population weight)
  balanced   each 5-year group gets equal total weight
Both recipes are trained on development years only and scored on both locked tests (D16 rule).

  OMP_NUM_THREADS=4 python -m ml.research.d17_cal --v37 merged_v37.csv --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --out d17_cal.json
"""
import argparse
import json

import numpy as np

from ml import train_ab as T
from ml.research.d16_cal import _rows, _level


def balanced(dev, w):
    w = w.copy()
    for g in np.unique(dev["_grp"].values):
        m = dev["_grp"].values == g
        w[m] *= 1.0 / w[m].sum()
    return w * len(w) / w.sum()


def main(v37, v38, growth, weights_path, out):
    weights = json.load(open(weights_path))["weights"]
    _, test7, _ = _rows(v37, growth, weights)
    dev, test8, b_dev = _rows(v38, growth, weights)
    orig = T._fit_temperature
    res = {}
    try:
        for name, wfn in (("pooled", None), ("balanced", balanced)):
            if wfn:
                T._fit_temperature = lambda d, b, pa, cal, w: orig(d, b, pa, cal, wfn(d, w))
            comb = T.fit_combined(dev, b_dev)
            T._fit_temperature = orig
            r = {}
            for tname, test in (("established locked", test7), ("day-control locked", test8)):
                y, w = test["large_start"].values, T._population_weights(test)
                base = float(np.average(y, weights=w))
                p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
                r[tname] = {"Brier skill": float(f"{1 - np.average((p - y) ** 2, weights=w) / (base * (1 - base)):.4g}"),
                            "level": _level(p, y, w)}
            res[name] = r
            print(name, r, flush=True)
    finally:
        T._fit_temperature = orig
    res["v3.7 recipe (D16 fair run)"] = {"established locked": {"Brier skill": -1.897e-05}, "day-control locked": {"Brier skill": -1.402e-05}}
    json.dump(res, open(out, "w"), indent=1)


def quantile_map(src_dev, dst_dev, w_dev):
    """Monotone map: a v3.8 score -> the v3.7 probability at the same weighted rank on development rows."""
    o = np.argsort(src_dev); s, cw = src_dev[o], np.cumsum(w_dev[o]); cw /= cw[-1]
    od = np.argsort(dst_dev); d, cd = dst_dev[od], np.cumsum(w_dev[od]); cd /= cd[-1]
    return lambda p: np.interp(np.interp(p, s, cw), cd, d)


def main_qmap(v37, v38, growth, weights_path, out):
    from ml.research.d16_cal import V37_EXTRA
    weights = json.load(open(weights_path))["weights"]
    dev7, test7, b7 = _rows(v37, growth, weights)
    dev, test8, b_dev = _rows(v38, growth, weights)
    cols0, cst0 = list(T.COLS), list(T.CST)
    T.COLS[:] = cols0 + [c for c, _ in V37_EXTRA]; T.CST[:] = cst0 + [k for _, k in V37_EXTRA]
    m7 = T.fit_combined(dev7, b7)
    T.COLS[:], T.CST[:] = cols0, cst0
    m8 = T.fit_combined(dev, b_dev)
    pi = T._row_pi(dev)
    f = quantile_map(m8.predict_proba(dev[m8.cols].values, pi=pi)[:, 1], m7.predict_proba(dev[m7.cols].values, pi=pi)[:, 1],
                     T._population_weights(dev))
    from sklearn.metrics import roc_auc_score
    res = {}
    for tname, test in (("established locked", test7), ("day-control locked", test8)):
        y, w = test["large_start"].values, T._population_weights(test); base = float(np.average(y, weights=w))
        p7 = m7.predict_proba(test[m7.cols].values, pi=T._row_pi(test))[:, 1]
        p8 = f(m8.predict_proba(test[m8.cols].values, pi=T._row_pi(test))[:, 1])
        bs = lambda p: 1 - np.average((p - y) ** 2, weights=w) / (base * (1 - base))
        rng = np.random.default_rng(0); f_, c_ = np.where(y == 1)[0], np.where(y == 0)[0]; d = []
        for _ in range(1000):
            i = np.r_[rng.choice(f_, len(f_)), rng.choice(c_, len(c_))]
            d.append(np.average((p7[i] - y[i]) ** 2, weights=w[i]) - np.average((p8[i] - y[i]) ** 2, weights=w[i]))
        res[tname] = {"v3.7 Brier skill": float(f"{bs(p7):.4g}"), "v3.8 mapped Brier skill": float(f"{bs(p8):.4g}"),
                      "v3.8 mapped level": _level(p8, y, w), "v3.7 level": _level(p7, y, w),
                      "v3.8 mapped AUROC": round(float(roc_auc_score(y, p8, sample_weight=w)), 4),
                      "Brier gain mapped v3.8 vs v3.7, 90% CI": [float(f"{x:.3g}") for x in np.percentile(d, [5, 95])]}
        print(tname, res[tname], flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v37", "--v38", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    (main_qmap if a.out.endswith("qmap.json") else main)(a.v37, a.v38, a.growth, a.weights, a.out)
