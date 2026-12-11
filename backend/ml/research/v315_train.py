"""Build the v3.15 artifact (promoted by the gate ratchet 2026-12-02: ml/v314.py with V315=1, v315.json PROMOTE true).
v3.15 = the shipped v3.10 artifact (v310_ab.pkl, unchanged) + a lightning part:
  P = 1 - (1 - P_v3.10)(1 - P_L), P_L = monotone HistGB on large lightning-caused starts (FPA 'Natural'), inputs
  ml/v312_check.LIGHT, trained on every row (as v39.train trains on every row once evaluated).
  lightning_risk = the v3.11c calibration of the two live sources (ml/thunder_risk.live_lightning_risk).
Percentile scale: every non-fire row of the training table per region, scored by the combined model (as v39.train).
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v315_train
"""
import datetime as dt
import json
import os

import joblib
import numpy as np
import pandas as pd

from ml import gates, train_ab as T, v39
from ml.v312_check import lightning_risk
from ml.v314 import light_model

B = "/home/cohedo/firescope_backfill"
MODELS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "models")


def main():
    base = os.environ.get("BASE_ARTIFACT", os.path.join(MODELS, "v310_ab.pkl"))  # v3.16: the case-crossover half minus heat
    version = os.environ.get("VERSION", "v3.15")
    art = joblib.load(base)
    weights = art["weights"]
    add = v39.training_add_fn()
    d = pd.read_csv(f"{B}/merged_v38.csv", low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add(T.build_inputs(d, weights))
    g = pd.read_csv(f"{B}/growth_merged.csv", low_memory=False); g["control_type"] = ""
    g = pd.concat([add(T.build_inputs(g, weights)), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, _, _, _ = T.combined_rows(d, g)
    a = a.copy(); a["lightning_risk"] = lightning_risk(a)
    if os.environ.get("V317") == "1":  # v3.17: dry-thunder inputs in the lightning part (LIGHT extended in ml.v314)
        from ml.v314 import add_dry
        a = add_dry(a)
    pl_of = light_model(a)
    calib = json.load(open(f"{B}/v311c_calibration.json"))
    # percentile scale from the combined probability on every non-fire row (v39.train's rule)
    from ml import v35
    a37 = joblib.load(v35.ARTIFACT); c37 = a37["model"]
    ctrl = d[d["fire"] == 0].copy(); ctrl["lightning_risk"] = lightning_risk(ctrl)
    if os.environ.get("V317") == "1":
        from ml.v314 import add_dry
        ctrl = add_dry(ctrl)
    p310 = v39.blend(art, art["model"].raw(ctrl[art["model"].cols].values.astype(float)),
                     c37.predict_proba(ctrl[c37.cols].values.astype(float), pi=T._row_pi(ctrl))[:, 1])
    p = 1 - (1 - p310) * (1 - pl_of(ctrl))
    region = gates.region_of(ctrl["lat"].values, pd.to_numeric(ctrl["elevation"]).values)
    clim = {r: np.percentile(p[region == r], np.arange(101)).tolist() for r in np.unique(region)}
    fitted, cols = pl_of.model, pl_of.cols
    meta = {**art["meta"], "version": version, "kind": "case_crossover+lightning", "trained_at": dt.datetime.now().isoformat(timespec="seconds"),
            "lightning": {"inputs": cols, "formula": "1 - (1 - P_v3.10)(1 - P_L)", "target": "large lightning-caused starts (FPA Natural)",
                          "sources": ["NOAA SPC Day-1 categorical outlook issued before 14:00 UTC (IEM archive/API)",
                                      "IEM ASOS thunder (wxcodes TS) at 118 thunder-capable stations, 3 UTC days before"],
                          "rows": int(len(a)), "lightning_starts": int(((a["large_start"] == 1) & a["fpa_cause"].astype(str).str.contains("Natural")).sum())},
            "base_artifact": os.path.basename(base), "climatology_rows": {r: int((region == r).sum()) for r in clim}}
    out = {**art, "climatology": clim, "meta": meta,
           "lightning": {"model": fitted, "cols": cols, "calib": {"coef": calib["coef"], "intercept": calib["intercept"]}}}
    joblib.dump(out, os.path.join(MODELS, os.environ.get("OUT_NAME", "v315_ab.pkl")), compress=3)
    print(json.dumps({k: v for k, v in meta.items() if k not in ("cols", "parts")}, indent=1, default=str))


if __name__ == "__main__":
    main()
