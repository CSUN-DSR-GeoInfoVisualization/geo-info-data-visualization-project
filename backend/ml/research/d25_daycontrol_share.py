"""D25 (2026-11-29): how much of the same-place-day control set to train on. The day controls teach which
day (D12) but some are genuinely extreme no-fire days at fire spots (D21), which costs probability
accuracy (V39). Training keeps a random share (1, 0.5, 0.25) of them; every variant is scored on the SAME
rows (all of them), 20 years out of fold. Candidate inputs (live + wind near people). Chosen on OOF only.

  OMP_NUM_THREADS=4 python -m ml.research.d25_daycontrol_share --data merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --out d25.json
"""
import argparse
import json

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from ml import train_ab as T
from ml.research.d18_parts import wind_people
from ml.input_weights_oof import _load
from ml.research.v39_calibration import _bss

SHARES = (1.0, 0.5, 0.25, 0.1, 0.0)
WIND_PEOPLE = False  # D26: dropped; D25b re-runs on the v3.9 candidate's inputs


def main(data, growth, weights_path, out):
    _bi = T.build_inputs
    T.build_inputs = lambda d, w: _bi(d, w).assign(wind_people=lambda x: wind_people(x))
    if WIND_PEOPLE:
        T.COLS.append("wind_people"); T.CST.append(1)
    try:
        dev, b_dev = _load(data, growth, weights_path)
    finally:
        T.build_inputs = _bi
    y, w, g = dev["large_start"].values, T._population_weights(dev), dev["_grp"].values
    dayc = dev["control_type"].fillna("").eq("same_place_day").values
    same = (y == 1) | dev["control_type"].fillna("").isin(["same_place", "same_place_day"]).values
    rng = np.random.default_rng(0)
    u = rng.random(len(dev))  # one draw per row: smaller shares are subsets of larger ones
    res = {}
    try:
        for share in SHARES:
            keep = ~dayc | (u < share)
            p = np.full(len(dev), np.nan)
            for grp in sorted(np.unique(g)):
                te = g == grp
                if y[te].sum() == 0:
                    continue
                c = T.fit_combined(dev[~te & keep], b_dev[b_dev["_grp"] != grp])
                p[te] = c.predict_proba(dev.loc[te, c.cols].values, pi=T._row_pi(dev[te]))[:, 1]
            ok = ~np.isnan(p)
            r = {"day controls trained on": int((dayc & keep).sum()),
                 "AUROC overall": round(float(roc_auc_score(y[ok], p[ok], sample_weight=w[ok])), 4),
                 "AUROC which day": round(float(roc_auc_score(y[ok & same], p[ok & same], sample_weight=w[ok & same])), 4),
                 "PR-AUC": float(f"{average_precision_score(y[ok], p[ok], sample_weight=w[ok]):.4g}"),
                 "Brier skill overall": float(f"{_bss(p[ok], y[ok], w[ok]):.4g}"), "Brier skill by 5-year group": {}}
            est = ok & ~dayc  # established design (which place), scored with its own weights
            we = T._population_weights(dev[est])
            r["established design"] = {"AUROC": round(float(roc_auc_score(y[est], p[est], sample_weight=we)), 4),
                                       "Brier skill": float(f"{_bss(p[est], y[est], we):.4g}")}
            for grp in np.unique(g[ok]):
                m = ok & (g == grp)
                if y[m].sum():
                    yrs = dev.loc[m, "acq_date"].str[:4].astype(int)
                    r["Brier skill by 5-year group"][f"{yrs.min()}-{yrs.max()}"] = float(f"{_bss(p[m], y[m], w[m]):.4g}")
            res[f"share {share}"] = r
            print(share, json.dumps(r), flush=True)
    finally:
        if WIND_PEOPLE:
            T.COLS.remove("wind_people"); T.CST.pop()
    res["live v3.7 recipe, established design (D27)"] = {"AUROC": 0.7204, "Brier skill": 4.383e-05}
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
