"""v3.7 input experiments (B6b step 4): retrain the combined A x B model with some inputs removed
and score each variant on the locked test against every official system (same weights, same rows).

  python -m ml.research.input_experiments --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out exp_heat.json
"""
import argparse
import json

import numpy as np
import pandas as pd

from ml import gates, train_ab as T
from ml.input_weights import _score

VARIANTS = {
    "baseline": [],
    "heat as anomalies only (drop air temp, VPD)": ["air_temp_encoded", "vpd_max_event"],
    "drop VPD only": ["vpd_max_event"],
    "drop air temp only": ["air_temp_encoded"],
    "heat anomalies + drop noisy human (population, power line)": ["air_temp_encoded", "vpd_max_event", "pop_log", "tline_m"],
}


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
    y, w = test["large_start"].values, T._population_weights(test)
    res = {}
    for name, drop in VARIANTS.items():
        p = _score(dev, b_dev, test, drop)
        board = gates.scoreboard(p, y, T._refs(test), test["_grp"].values,
                                 gates.fit_reference_probs(T._refs(dev), dev["large_start"].values, T._refs(test), T._population_weights(dev)), w)
        fs = board["FireScope"]
        rf = board.get("NWS Red Flag Warning", {}).get("_own_rate", {})
        res[name] = {"auroc": fs["AUROC"], "cap10": fs["fire capture top 10%"], "cap3": fs["fire capture top 3%"],
                     "csi10": fs["CSI top 10%"], "brier_skill": fs["Brier skill"],
                     "rfw_own_rate_capture": rf.get("FireScope capture"), "rfw_capture": rf.get("reference capture"),
                     "dropped": drop}
        print(name, res[name], flush=True)
        json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
