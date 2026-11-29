"""Input-weight research, step 1 (vault plan "Input-weight research plan", B6b): earned weight.

Earned weight of an input = how much the combined A x B score gets worse on the locked test
(real-world mix) when the model is retrained without it. Twin groups are also dropped together, so
"redundant" (weak alone, strong as a group) is told apart from "uninformative" (weak both ways).
Paired bootstrap over locked rows gives a 90 % CI.

  python -m ml.input_weights --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out earned_weights.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import log_loss, roc_auc_score

from ml import train_ab as T

TWINS = {
    "moisture_twins": ["rain_7d", "fm100", "fm1000", "kbdi", "soil"],
    "humidity_twins": ["humidity", "rh_min_event", "rh_anom"],
    "wind_twins": ["wind", "gust_event", "offshore_event"],
    "heat_twins": ["air_temp_encoded", "temp_anom", "vpd_max_event"],
    "human_twins": ["built", "pop_log", "road_m", "tline_m", "wildland"],
}


def _score(dev, b_dev, test, drop=()):
    dev, b_dev = dev.copy(), b_dev.copy()
    for c in drop:  # an all-blank column is dropped by the fitter: the model never sees it
        dev[c], b_dev[c] = np.nan, np.nan
    comb = T.fit_combined(dev, b_dev)
    return comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]


def main(data, growth, weights_path, out, boot=200, seed=0):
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
    y, w = test["large_start"].values, T._population_weights(test)
    rng = np.random.default_rng(seed)
    idx = [rng.integers(0, len(y), len(y)) for _ in range(boot)]

    def metrics(p, ii=None):
        ii = np.arange(len(y)) if ii is None else ii
        return (roc_auc_score(y[ii], p[ii], sample_weight=w[ii]),
                log_loss(y[ii], np.clip(p[ii], 1e-9, 1 - 1e-9), sample_weight=w[ii], labels=[0, 1]))

    base = _score(dev, b_dev, test)
    auc0, ll0 = metrics(base)
    res = {"baseline": {"auroc": round(auc0, 4), "logloss": round(ll0, 6)}, "inputs": {}, "twin_groups": {}}
    jobs = [(c, (c,), "inputs") for c in T.COLS] + [(k, tuple(v), "twin_groups") for k, v in TWINS.items()]
    for name, drop, kind in jobs:
        p = _score(dev, b_dev, test, drop)
        auc, ll = metrics(p)
        da = [metrics(base, ii)[0] - metrics(p, ii)[0] for ii in idx]
        res[kind][name] = {"auroc_loss": round(auc0 - auc, 4), "logloss_gain": round(ll - ll0, 7),
                           "auroc_loss_ci90": [round(float(np.percentile(da, 5)), 4), round(float(np.percentile(da, 95)), 4)],
                           "significant": bool(np.percentile(da, 5) > 0)}
        print(name, res[kind][name], flush=True)
        json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--growth", required=True)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
