"""Wind-regime sub-model experiment (Red Flag gap fix, 2026-11-29).

Regime = fall (Sep-Jan) with offshore push >= its development 75th percentile (the H2 definition in
ml.rfw_gap). Regime rows are scored by a combined A x B model trained on regime rows only; all other
rows by the normal model. Variants:
  R1: regime model WITHOUT heat inputs (cool, dry, windy fall days are not penalized for being cool)
  R2: regime model with every input
Scored on the locked test: AUROC, capture @10 % / 3 %, capture at Red Flag's own alarm rate, and
capture of wind-driven large fires.

  python -m ml.regime_experiment --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out regime.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ml import train_ab as T
from ml.input_weights import _score
from ml.rfw_gap import _wq, capture

HEAT = ["air_temp_encoded", "vpd_max_event", "temp_anom"]


def regime_mask(df, off_p75):
    month = df["acq_date"].str[5:7].astype(int).values
    return np.isin(month, [9, 10, 11, 12, 1]) & (pd.to_numeric(df["offshore_event"], errors="coerce").values >= off_p75)


def main(data, growth, weights_path, out):
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    off_p75 = float(np.nanpercentile(dev["offshore_event"], 75))
    dev_r, test_r = regime_mask(dev, off_p75), regime_mask(test, off_p75)
    b_r = regime_mask(b_dev, off_p75)
    y, w = test["large_start"].values, T._population_weights(test)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    base = _score(dev, b_dev, test)
    res = {"regime_rows": {"dev": int(dev_r.sum()), "dev_large": int(dev.loc[dev_r, "large_start"].sum()),
                           "b_dev": int(b_r.sum()), "test": int(test_r.sum()), "test_large": int(y[test_r].sum())}}

    def report(name, p):
        res[name] = {"auroc": round(roc_auc_score(y, p, sample_weight=w), 4),
                     "cap10": round(capture(p, y, w, 0.10), 4), "cap3": round(capture(p, y, w, 0.03), 4),
                     "capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
                     "wind_driven_capture": round(capture(p, y, w, share, known & test_r), 4)}
        print(name, res[name], flush=True)
    report("baseline", base)
    for name, drop in (("R1 regime model without heat", HEAT), ("R2 regime model, all inputs", [])):
        p_reg = _score(dev[dev_r], b_dev[b_r], test[test_r], drop)
        p = base.copy()
        p[test_r] = p_reg
        report(name, p)
    rf_wd = float(w[known & test_r & (rfw == 1) & (y == 1)].sum() / max(w[known & test_r & (y == 1)].sum(), 1e-12))
    res["rfw"] = {"capture": round(float(w[known & (rfw == 1) & (y == 1)].sum() / w[known & (y == 1)].sum()), 4),
                  "wind_driven_capture": round(rf_wd, 4), "alarm_share": round(share, 4)}
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
