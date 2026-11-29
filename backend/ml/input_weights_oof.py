"""Earned weight of every input on 20 years of unseen fires (Ido 2026-11-29: prove each input's
verdict; sort the 4 unproven). The locked-test study (ml/input_weights.py) has ~50 large fires, so
most intervals crossed zero. Here every development 5-year group is scored by models trained
WITHOUT that group, for the baseline and for every input / twin group dropped; the pooled
out-of-fold predictions (~2,758 large fires) are compared by a paired, stratified bootstrap.

Verdict (gate 5c, applied mechanically):
  alone 90 % CI > 0                  -> "earns its weight"
  else its twin group's 90 % CI > 0  -> "earns weight with its group"
  alone 90 % CI < 0                  -> "over-fitted"
  else                               -> "not yet proven"

  OMP_NUM_THREADS=2 python -m ml.input_weights_oof --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out earned_weights_oof.json

Run with OMP_NUM_THREADS=2: each worker's gradient boosting otherwise spawns one thread per core,
and 3 workers on 8 cores thrashed (0 of 32 variants in 58 min, 2026-11-29).
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ml import train_ab as T

TWINS = {
    "wind": ["wind", "gust_event", "offshore_event"],
    "heat": ["air_temp_encoded", "temp_anom", "vpd_max_event"],
    "humidity": ["humidity", "rh_min_event", "rh_anom"],
    "moisture": ["rain_7d", "fm100", "fm1000", "kbdi", "soil"],
    "vegetation": ["evi", "veg_anom"],          # new: was never tested as a group
    "terrain": ["elevation", "slope", "southness"],  # new: was never tested as a group
    "human": ["built", "pop_log", "road_m", "tline_m", "wildland"],
}
_DATA = {}


def _load(data, growth, weights_path):
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    return a[~locked].copy(), b[~b_locked].copy()


def _oof(args):
    """Out-of-fold predictions for one variant (columns in `drop` blanked everywhere)."""
    name, drop, paths = args
    if "dev" not in _DATA:
        _DATA["dev"], _DATA["b"] = _load(*paths)
    dev, b_dev = _DATA["dev"].copy(), _DATA["b"].copy()
    for c in drop:  # an all-blank column is dropped by the fitter: the model never sees it
        dev[c], b_dev[c] = np.nan, np.nan
    p = np.full(len(dev), np.nan)
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values
        if dev.loc[te, "large_start"].sum() == 0:
            continue
        comb = T.fit_combined(dev[~te], b_dev[b_dev["_grp"] != grp])
        p[te] = comb.predict_proba(dev.loc[te, comb.cols].values, pi=T._row_pi(dev[te]))[:, 1]
        print("fold", name, grp, flush=True)
    print("done", name, flush=True)
    return name, p


def main(data, growth, weights_path, out, workers=3, boot=300, seed=0):
    dev, _ = _load(data, growth, weights_path)
    y, w = dev["large_start"].values, T._population_weights(dev)
    inputs = [c for c in T.COLS if dev[c].notna().any()]
    variants = [("baseline", [])] + [(c, [c]) for c in inputs] + [(f"group:{g}", cols) for g, cols in TWINS.items()]
    paths = (data, growth, weights_path)
    with ProcessPoolExecutor(workers) as ex:
        preds = dict(ex.map(_oof, [(n, d, paths) for n, d in variants]))
    ok = ~np.isnan(preds["baseline"])
    rng = np.random.default_rng(seed)
    fires, ctl = np.flatnonzero(ok & (y == 1)), np.flatnonzero(ok & (y == 0))
    idx = [np.concatenate([rng.choice(fires, len(fires)), rng.choice(ctl, len(ctl))]) for _ in range(boot)]
    auc = lambda p, i: roc_auc_score(y[i], p[i], sample_weight=w[i])
    base = preds["baseline"]
    res = {"rows": int(ok.sum()), "large_fires": int(y[ok].sum()), "baseline_auroc": round(auc(base, np.flatnonzero(ok)), 4),
           "inputs": {}, "groups": {}}

    def loss(name):
        p = preds[name]
        full = auc(base, np.flatnonzero(ok)) - auc(p, np.flatnonzero(ok))
        bs = [auc(base, i) - auc(p, i) for i in idx]
        lo, hi = np.percentile(bs, [5, 95])
        return {"auroc_loss": round(float(full), 4), "ci90": [round(float(lo), 4), round(float(hi), 4)]}
    for g in TWINS:
        res["groups"][g] = loss(f"group:{g}")
    for c in inputs:
        r = loss(c)
        grp = next((g for g, cols in TWINS.items() if c in cols), None)
        gr = res["groups"].get(grp)
        if r["ci90"][0] > 0:
            v = "earns its weight"
        elif gr and gr["ci90"][0] > 0:
            v = "earns weight with its group"
        elif r["ci90"][1] < 0:
            v = "over-fitted"
        else:
            v = "not yet proven"
        res["inputs"][c] = {**r, "group": grp, "verdict": v}
    json.dump(res, open(out, "w"), indent=1)
    from collections import Counter
    print(json.dumps({"baseline_auroc": res["baseline_auroc"], "large_fires": res["large_fires"],
                      "verdicts": Counter(v["verdict"] for v in res["inputs"].values())}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out, a.workers)
