"""D26 (2026-11-29): a Brier-safe form of wind near people. D25: the candidate's small 20-year Brier gap comes
from wind near people. D18: the near-people penalty sits in the growth model (P_B), so the input may only
be needed there. Variants, all on merged_v38 (same-place-day controls), 20 years out of fold, same rows:
  none      live inputs
  both      wind near people in the start AND growth models (the D19 candidate)
  growth    wind near people in the growth model only

  OMP_NUM_THREADS=4 python -m ml.research.d26_wind_people_b --data merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --out d26.json
"""
import argparse
import json

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from ml import train_ab as T
from ml.research.d18_parts import wind_people
from ml.input_weights_oof import _load
from ml.rfw_gap import capture
from ml.research.v39_calibration import _bss


def main(data, growth, weights_path, out):
    _bi = T.build_inputs
    T.build_inputs = lambda d, w: _bi(d, w).assign(wind_people=lambda x: wind_people(x))
    try:
        dev, b_dev = _load(data, growth, weights_path)
    finally:
        T.build_inputs = _bi
    y, w, g = dev["large_start"].values, T._population_weights(dev), dev["_grp"].values
    same = (y == 1) | dev["control_type"].fillna("").isin(["same_place", "same_place_day"]).values
    cols0, cst0, fit0 = list(T.COLS), list(T.CST), T._fit
    mode = ["none"]

    def fit(rows, target, cols, cst, *rest):
        if mode[0] == "growth" and target != "large":  # start model never sees it
            keep = [i for i, c in enumerate(cols) if c != "wind_people"]
            cols, cst = [cols[i] for i in keep], [cst[i] for i in keep]
        return fit0(rows, target, cols, cst, *rest)

    res = {}
    T._fit = fit
    try:
        for m in ("none", "both", "growth"):
            mode[0] = m
            T.COLS[:], T.CST[:] = (cols0, cst0) if m == "none" else (cols0 + ["wind_people"], cst0 + [1])
            p = np.full(len(dev), np.nan)
            for grp in sorted(np.unique(g)):
                te = g == grp
                if y[te].sum() == 0:
                    continue
                c = T.fit_combined(dev[~te], b_dev[b_dev["_grp"] != grp])
                p[te] = c.predict_proba(dev.loc[te, c.cols].values, pi=T._row_pi(dev[te]))[:, 1]
            ok = ~np.isnan(p)
            r = {"AUROC overall": round(float(roc_auc_score(y[ok], p[ok], sample_weight=w[ok])), 4),
                 "AUROC which day": round(float(roc_auc_score(y[ok & same], p[ok & same], sample_weight=w[ok & same])), 4),
                 "PR-AUC": float(f"{average_precision_score(y[ok], p[ok], sample_weight=w[ok]):.4g}"),
                 "caught top 0.1%": round(capture(p[ok], y[ok], w[ok], .001), 4),
                 "caught top 1%": round(capture(p[ok], y[ok], w[ok], .01), 4),
                 "Brier skill overall": float(f"{_bss(p[ok], y[ok], w[ok]):.4g}"), "Brier skill by 5-year group": {}}
            for grp in np.unique(g[ok]):
                mm = ok & (g == grp)
                if y[mm].sum():
                    yrs = dev.loc[mm, "acq_date"].str[:4].astype(int)
                    r["Brier skill by 5-year group"][f"{yrs.min()}-{yrs.max()}"] = float(f"{_bss(p[mm], y[mm], w[mm]):.4g}")
            res[m] = r
            print(m, json.dumps(r), flush=True)
    finally:
        T._fit, T.COLS[:], T.CST[:] = fit0, cols0, cst0
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
