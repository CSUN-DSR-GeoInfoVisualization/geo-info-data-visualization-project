"""D16 (2026-11-29): why does v3.8 over-predict? v3.8 changed two things at once: 28,405 same-place-day
controls (merged_v38) and two dropped inputs (7-day wind, power-line distance). Separate them:

  rows      inputs
  v3.7      v3.7     (= the live model's recipe)
  v3.7      v3.8
  v3.8      v3.7
  v3.8      v3.8     (= the candidate)

For each: probability level (mean p / true rate) per 5-year group out of fold, and on the locked test,
plus locked-test Brier skill and AUROC. Diagnosis only; no fix is fitted on the locked test.

  OMP_NUM_THREADS=4 python -m ml.research.d16_cal --v37 merged_v37.csv --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --out d16_cal.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ml import train_ab as T

V37_EXTRA = [x for x in (("wind", 1), ("tline_m", 0)) if x[0] not in T.COLS]  # v3.7 recipe (wind +1, human free) on top of COLS


def _rows(data, growth, weights):
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    return a[~locked].copy(), a[locked].copy(), b[~b_locked].copy()


def _level(p, y, w):
    return round(float(np.average(p, weights=w) / np.average(y, weights=w)), 3)


def main(v37, v38, growth, weights_path, out):
    weights = json.load(open(weights_path))["weights"]
    cols0, cst0 = list(T.COLS), list(T.CST)
    res = {}
    try:
        for rname, path in (("v3.7 rows", v37), ("v3.8 rows", v38)):
            dev, test, b_dev = _rows(path, growth, weights)
            y, w = test["large_start"].values, T._population_weights(test)
            yd, wd = dev["large_start"].values, T._population_weights(dev)
            base = float(np.average(y, weights=w))
            for iname, extra in (("v3.7 inputs", V37_EXTRA), ("v3.8 inputs", [])):
                T.COLS[:] = cols0 + [c for c, _ in extra]
                T.CST[:] = cst0 + [k for _, k in extra]
                comb = T.fit_combined(dev, b_dev)
                p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
                oof = np.full(len(dev), np.nan)
                for grp in sorted(dev["_grp"].unique()):
                    te = (dev["_grp"] == grp).values
                    if dev.loc[te, "large_start"].sum() == 0:
                        continue
                    c2 = T.fit_combined(dev[~te], b_dev[b_dev["_grp"] != grp])
                    oof[te] = c2.predict_proba(dev.loc[te, c2.cols].values, pi=T._row_pi(dev[te]))[:, 1]
                bs = np.average((p - y) ** 2, weights=w)
                r = {"locked level (mean p / true rate)": _level(p, y, w),
                     "locked Brier skill": float(f"{1 - bs / (base * (1 - base)):.4g}"),
                     "locked AUROC": round(float(roc_auc_score(y, p, sample_weight=w)), 4),
                     "oof level by 5-year group": {}}
                for grp in sorted(dev["_grp"].unique()):
                    m = (dev["_grp"] == grp).values & ~np.isnan(oof)
                    if yd[m].sum():
                        yrs = dev.loc[m, "acq_date"].str[:4].astype(int)
                        r["oof level by 5-year group"][f"{yrs.min()}-{yrs.max()}"] = _level(oof[m], yd[m], wd[m])
                ok = ~np.isnan(oof)
                r["oof level overall"] = _level(oof[ok], yd[ok], wd[ok])
                res[f"{rname} + {iname}"] = r
                print(rname, iname, r, flush=True)
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v37", "--v38", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.v37, a.v38, a.growth, a.weights, a.out)
