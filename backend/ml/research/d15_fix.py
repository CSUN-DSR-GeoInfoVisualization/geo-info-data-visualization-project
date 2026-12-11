"""D15 step 2 (2026-11-29): close the PR-AUC ties with Burning Index / Fosberg. The indices win only in
the top 0.1 % of tile-days, on cool, windy, wind-event fires near people (ml/research/d15_top.py). Test a
Fosberg-style fire-weather input computed from FireScope's OWN variables (the official indices are
never inputs): Fosberg (1978) with the fire-day peak gust as wind, the fire day's lowest humidity, and
air temperature for the equilibrium moisture content (Simard 1968). High when wind and dryness
coincide, whether or not it is hot. Base = the v3.8 inputs (v3.7 minus 7-day wind and power-line
distance, D14 variant D).

  OMP_NUM_THREADS=4 python -m ml.research.d15_fix --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out d15_fix.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

from ml import train_ab as T
from ml.rfw_gap import _wq, capture


def own_ffwi(df):
    """Fosberg Fire Weather Index from FireScope's own fire-day gust (m/s), lowest RH (%) and air temp."""
    t_f = (pd.to_numeric(df["air_temp_encoded"], errors="coerce") * 0.02 - 273.15) * 9 / 5 + 32
    h = pd.to_numeric(df["rh_min_event"], errors="coerce").clip(0, 100)
    u = pd.to_numeric(df["gust_event"], errors="coerce") * 2.23694  # mph
    emc = np.where(h < 10, 0.03229 + 0.281073 * h - 0.000578 * h * t_f,
          np.where(h <= 50, 2.22749 + 0.160107 * h - 0.01478 * t_f,
                   21.0606 + 0.005565 * h ** 2 - 0.00035 * h * t_f - 0.483199 * h))
    m = np.clip(emc, 0, None) / 30.0
    eta = 1 - 2 * m + 1.5 * m ** 2 - 0.5 * m ** 3
    return pd.Series(np.where(t_f.notna() & h.notna() & u.notna(), eta * np.sqrt(1 + u ** 2) / 0.3002, np.nan), index=df.index)


def main(data, growth, weights_path, out):
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    d["ffwi_own"] = own_ffwi(d)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    g["ffwi_own"] = own_ffwi(g)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked].copy(), a[locked].copy(), b[~b_locked].copy()
    y, w = test["large_start"].values, T._population_weights(test)
    yd, wd = dev["large_start"].values, T._population_weights(dev)
    same = (yd == 1) | dev["control_type"].fillna("").isin(["same_place", "same_place_day"]).values
    cols0, cst0 = list(T.COLS), list(T.CST)
    base_drop = ["wind", "tline_m"]
    variants = {"v3.8 base (no 7-day wind, no power-line distance)": [], "+ own Fosberg-style fire weather": ["ffwi_own"]}
    res = {"ffwi_own_filled": round(float(dev["ffwi_own"].notna().mean()), 3)}
    try:
        for name, add in variants.items():
            T.COLS[:] = [c for c in cols0 if c not in base_drop] + add
            T.CST[:] = [cst0[cols0.index(c)] for c in cols0 if c not in base_drop] + [1] * len(add)
            comb = T.fit_combined(dev, b_dev)
            p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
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
                         "oof_overall_auroc": round(float(roc_auc_score(yd[ok], oof[ok], sample_weight=wd[ok])), 4),
                         "oof_which_day_auroc": round(float(roc_auc_score(yd[ok & same], oof[ok & same], sample_weight=wd[ok & same])), 4),
                         "oof_pr_auc": float(f"{average_precision_score(yd[ok], oof[ok], sample_weight=wd[ok]):.4g}"),
                         "oof_caught_top_0.1%": round(capture(oof[ok], yd[ok], wd[ok], 0.001), 4),
                         "oof_caught_top_0.5%": round(capture(oof[ok], yd[ok], wd[ok], 0.005), 4),
                         "oof_caught_top_3%": round(capture(oof[ok], yd[ok], wd[ok], 0.03), 4)}
            print(name, res[name], flush=True)
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
    res["reference (20y OOF)"] = {"Burning Index PR-AUC": 0.001158, "Fosberg PR-AUC": 0.0001088,
                                  "BI caught top 0.1%": 0.0036, "Fosberg caught top 0.1%": 0.0062}
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
