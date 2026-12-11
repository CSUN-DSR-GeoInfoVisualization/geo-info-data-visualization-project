"""D14 (2026-11-29): fix the two over-fitted inputs found by ml.input_weights_oof (7-day mean wind,
power-line distance). Variants, judged on the locked test AND on 20 years out-of-fold on both measures
(overall; which day = fires vs the same place on another day):
  A  v3.7 as is
  B  drop 7-day wind
  C  drop 7-day wind; power-line distance -> exposure under offshore wind:
     tline_offshore = max(offshore_event, 0) * exp(-tline_m / 2000 m)  (monotone +1: closer line and
     stronger offshore push both raise it; the mechanism of utility-caused wind fires)
  D  drop 7-day wind and power-line distance

  OMP_NUM_THREADS=4 python -m ml.research.d14_fix --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out d14.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ml import train_ab as T
from ml.rfw_gap import capture


def add_feature(df):
    off = pd.to_numeric(df["offshore_event"], errors="coerce").clip(lower=0)
    dist = pd.to_numeric(df["tline_m"], errors="coerce")
    df["tline_offshore"] = off * np.exp(-dist / 2000.0)
    return df


def main(data, growth, weights_path, out):
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add_feature(T.build_inputs(d, weights))
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = add_feature(pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True))
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked].copy(), a[locked].copy(), b[~b_locked].copy()
    y, w = test["large_start"].values, T._population_weights(test)
    yd, wd = dev["large_start"].values, T._population_weights(dev)
    same = (yd == 1) | dev["control_type"].fillna("").isin(["same_place", "same_place_day"]).values
    base_b = float(np.average(y, weights=w))
    cols0, cst0 = list(T.COLS), list(T.CST)
    variants = {"A v3.7": ([], []), "B drop 7-day wind": (["wind"], []),
                "C drop wind + power-line exposure under offshore wind": (["wind", "tline_m"], ["tline_offshore"]),
                "D drop wind + drop power-line distance": (["wind", "tline_m"], [])}
    res = {}
    try:
        for name, (drop, add) in variants.items():
            T.COLS[:] = [c for c in cols0 if c not in drop] + add
            T.CST[:] = [cst0[cols0.index(c)] for c in cols0 if c not in drop] + [1] * len(add)
            comb = T.fit_combined(dev, b_dev)
            p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
            bs = np.average((p - y) ** 2, weights=w)
            oof = np.full(len(dev), np.nan)
            for grp in sorted(dev["_grp"].unique()):
                te = (dev["_grp"] == grp).values
                if dev.loc[te, "large_start"].sum() == 0:
                    continue
                c2 = T.fit_combined(dev[~te], b_dev[b_dev["_grp"] != grp])
                oof[te] = c2.predict_proba(dev.loc[te, c2.cols].values, pi=T._row_pi(dev[te]))[:, 1]
            ok = ~np.isnan(oof)
            res[name] = {"locked_auroc": round(float(roc_auc_score(y, p, sample_weight=w)), 4),
                         "locked_cap10": round(capture(p, y, w, 0.10), 4), "locked_cap3": round(capture(p, y, w, 0.03), 4),
                         "locked_brier_skill": float(f"{1 - bs / (base_b * (1 - base_b)):.4g}"),
                         "oof_overall_auroc": round(float(roc_auc_score(yd[ok], oof[ok], sample_weight=wd[ok])), 4),
                         "oof_which_day_auroc": round(float(roc_auc_score(yd[ok & same], oof[ok & same], sample_weight=wd[ok & same])), 4)}
            print(name, res[name], flush=True)
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
