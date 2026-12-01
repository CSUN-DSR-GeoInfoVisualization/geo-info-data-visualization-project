"""v3.9 promotion check (gate ratchet): gates 1-10b on the locked test + v3.9 vs the live v3.7 recipe, both trained on
development years only (the fair comparison used for v3.7's promotion), on BOTH locked tests (rule since v3.8):
  established   = locked rows without same-place-day controls (v3.7's test)
  with day ctl  = every locked row
Promotion requires no gate failure and no loss to v3.7 on either locked test.

  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.v39_gates --out /home/cohedo/firescope_backfill/v39_gates.json
"""
import argparse
import json

import numpy as np
import pandas as pd

from ml import gates, train_ab as T
from ml.measure_audit import HIGHER_BETTER, paired

B = "/home/cohedo/firescope_backfill"


def main(out, scores=f"{B}/v39d_recipe_scores.npz"):
    from ml import v39
    weights = json.load(open(f"{B}/event_weights_v0.json"))["weights"]
    add = v39.training_add_fn()
    d = pd.read_csv(f"{B}/merged_v38.csv", low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add(T.build_inputs(d, weights))
    g = pd.read_csv(f"{B}/growth_merged.csv", low_memory=False)
    g["control_type"] = ""
    g = pd.concat([add(T.build_inputs(g, weights)), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]

    # v3.9 on dev only, calibrated on the evaluated out-of-fold dev scores
    cols39, cst39 = list(T.COLS) + v39.NEW, list(T.CST) + v39.NEW_CST
    m39 = v39.CaseCrossover(dev, b_dev, cols39, cst39)
    z = np.load(scores)
    assert (z["idx"] == dev.index.values).all(), "OOF scores do not line up with the dev rows"
    m39.calibrate(z["with_"], dev["large_start"].values, T._population_weights(dev))
    p39 = pd.Series(m39.predict_proba(test[cols39].values)[:, 1], index=test.index)

    # live v3.7 recipe on dev only (T.COLS = the live inputs)
    m37 = T.fit_combined(dev, b_dev)
    p37 = pd.Series(m37.predict_proba(test[m37.cols].values, pi=T._row_pi(test))[:, 1], index=test.index)

    res = {"rows": {"dev": int(len(dev)), "locked": int(len(test)), "large starts (locked)": int(test["large_start"].sum())}}
    rep = T._report(test, p39, "large_start", cols39, ref_train=(dev, "large_start"),
                    w=T._population_weights(test), w_train=T._population_weights(dev))
    res["gates 1-10b failures (v3.9, locked)"] = rep["failures"]
    res["scoreboard (v3.9, locked)"] = rep.get("scoreboard")
    ev = test["acq_date"].astype(str).values + "|" + gates.region_of(test["lat"].values, pd.to_numeric(test["elevation"]).fillna(0).values)
    y, w = test["large_start"].values, T._population_weights(test)
    ct = test["control_type"].fillna("").values
    for name, m in (("established", ct != "same_place_day"), ("with day controls", np.ones(len(test), bool))):
        r = paired(p39.values[m], p37.values[m], p37.values[m], y[m], w[m], n_boot=300, events=ev[m])
        res[f"v3.9 vs v3.7, {name}"] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}
        print(name, res[f"v3.9 vs v3.7, {name}"], flush=True)
    losses = [f"{t}: {k}" for t in ("established", "with day controls")
              for k, v in res[f"v3.9 vs v3.7, {t}"].items() if v[0] == "loss"]
    res["losses to v3.7"] = losses
    res["PROMOTE"] = not rep["failures"] and not losses
    print("gate failures:", rep["failures"], "| losses to v3.7:", losses, "| PROMOTE:", res["PROMOTE"], flush=True)
    json.dump(res, open(out, "w"), indent=1, default=str)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=f"{B}/v39_gates.json")
    main(ap.parse_args().out)
