"""v3.9 promotion check (gate ratchet): gates 1-10b on the locked test + v3.9 vs the live v3.7 recipe, both trained on
development years only (the fair comparison used for v3.7's promotion), on BOTH locked tests (rule since v3.8):
  established   = locked rows without same-place-day controls (v3.7's test)
  with day ctl  = every locked row
Promotion requires no gate failure and no loss to v3.7 on either locked test.

  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v39_gates --out /home/cohedo/firescope_backfill/v39_gates.json
"""
import argparse
import json

import numpy as np
import pandas as pd

from ml import gates, train_ab as T
from ml.measure_audit import HIGHER_BETTER, paired

B = "/home/cohedo/firescope_backfill"


def main(out, scores=f"{B}/v39d_recipe_scores.npz"):
    import os
    scores = os.environ.get("V39_SCORES", scores)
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
    drop = [c for c in os.environ.get("V39_DROP", "").split(",") if c]  # v3.10 candidates (2026-12-01): inputs removed
    for c in drop:
        d[c], g[c] = np.nan, np.nan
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
    # as evaluate_combined: fixed probability bands are meaningless at a 0.3 % cap; tiers are judged as percentiles
    # of the ordinary-day score per region (the site's scale), and on the locked test only the lift is checked
    fails = [f for f in rep["failures"] if not any(k in f for k in ("rows in", "tier(s) hold", "fire rate does not rise"))]
    clim, clim_r = T._climatology(m39, dev), T._climatology(m39, dev, by_region=True)
    pct = T._region_pct(p39.values, test, clim_r, clim)
    fails += [f for f in T.percentile_tier_failures(pct, test["fire"].values == 0, test["large_start"].values == 1) if "lift" in f]
    rep["failures"] = fails
    res["gates 1-10b failures (v3.9, locked)"] = rep["failures"]
    res["scoreboard (v3.9, locked)"] = rep.get("scoreboard")
    # calibration level on the locked years (mean predicted / observed, population-weighted)
    y_, w_ = test["large_start"].values, T._population_weights(test)
    ct_ = test["control_type"].fillna("").values
    res["predicted / observed (locked)"] = {
        n: {"v3.9": round(float(np.average(p39.values[m], weights=w_[m]) / max(np.average(y_[m], weights=w_[m]), 1e-12)), 2),
            "v3.7": round(float(np.average(p37.values[m], weights=w_[m]) / max(np.average(y_[m], weights=w_[m]), 1e-12)), 2)}
        for n, m in (("established", ct_ != "same_place_day"), ("with day controls", np.ones(len(test), bool)))}
    print("predicted/observed:", res["predicted / observed (locked)"], flush=True)
    # variant (D17 for v3.8): v3.9's ranking with v3.7's probability at the same rank, fitted on dev only
    p37_dev = np.sort(m37.predict_proba(dev[m37.cols].values, pi=T._row_pi(dev))[:, 1])
    oof = np.sort(z["with_"][~np.isnan(z["with_"])])
    q = np.searchsorted(oof, m39.raw(test[cols39].values)) / len(oof)
    p39q = pd.Series(np.quantile(p37_dev, np.clip(q, 0, 1)) * (1 + 1e-6 / (1 + np.exp(-m39.raw(test[cols39].values)))), index=test.index)
    # V39g: fixed 50/50 blend of the mapped v3.9 and v3.7 (weights chosen in advance, not on the locked test)
    pbl = pd.Series(0.5 * p39q.values + 0.5 * p37.values, index=test.index)
    rb = T._report(test, pbl, "large_start", cols39, ref_train=(dev, "large_start"), w=w_, w_train=T._population_weights(dev))
    fb = [f for f in rb["failures"] if not any(k in f for k in ("rows in", "tier(s) hold", "fire rate does not rise"))]
    # tiers for the blend: percentiles of its own ordinary-day score on dev (the blend's climatology)
    p39q_dev = np.quantile(p37_dev, np.clip(np.searchsorted(oof, m39.raw(dev[cols39].values)) / len(oof), 0, 1))
    pbl_dev = 0.5 * p39q_dev + 0.5 * m37.predict_proba(dev[m37.cols].values, pi=T._row_pi(dev))[:, 1]
    ctrl = (dev["fire"] == 0).values
    reg_dev = gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).values)
    clim_b = {r: np.percentile(pbl_dev[ctrl & (reg_dev == r)], np.arange(101)) for r in np.unique(reg_dev[ctrl])}
    pct_b = T._region_pct(pbl.values, test, clim_b, np.percentile(pbl_dev[ctrl], np.arange(101)))
    fb += [f for f in T.percentile_tier_failures(pct_b, test["fire"].values == 0, test["large_start"].values == 1) if "lift" in f]
    res["V39g blend gates 1-9 failures (gate 10 listed separately)"] = [f for f in fb if not f.startswith("does not reliably beat")]
    res["scoreboard (blend, locked)"] = rb.get("scoreboard")  # the SHIPPED model's numbers (2026-12-01: cards showed pre-blend)
    if os.environ.get("V39_VS_PRED"):  # a v3.10 candidate must not lose to the shipped v3.9 blend on the locked test
        zp = np.load(os.environ["V39_VS_PRED"])
        assert (zp["idx"] == test.index.values).all(), "shipped-model predictions do not line up with the locked rows"
        pb0 = 0.5 * zp["p39q"] + 0.5 * zp["p37"]
        ev_ = test["acq_date"].astype(str).values + "|" + gates.region_of(test["lat"].values, pd.to_numeric(test["elevation"]).fillna(0).values)
        ct_l = test["control_type"].fillna("").values
        for name, m in (("established", ct_l != "same_place_day"), ("with day controls", np.ones(len(test), bool))):
            r = paired(pbl.values[m], pb0[m], pb0[m], y_[m], w_[m], n_boot=300, events=ev_[m])
            res[f"candidate blend vs shipped v3.9, {name}"] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}
            print("vs shipped v3.9", name, res[f"candidate blend vs shipped v3.9, {name}"], flush=True)
    res["V39g blend gate 10 (not yet required)"] = [f for f in fb if f.startswith("does not reliably beat")]
    print("V39g gates 1-9 failures:", res["V39g blend gates 1-9 failures (gate 10 listed separately)"], flush=True)
    np.savez(out.replace(".json", "_pred.npz"), p39=p39.values, p37=p37.values, p39q=p39q.values, y=y_, w=w_, ct=ct_, idx=test.index.values)
    ev = test["acq_date"].astype(str).values + "|" + gates.region_of(test["lat"].values, pd.to_numeric(test["elevation"]).fillna(0).values)
    y, w = test["large_start"].values, T._population_weights(test)
    ct = test["control_type"].fillna("").values
    for name, m in (("established", ct != "same_place_day"), ("with day controls", np.ones(len(test), bool))):
        r = paired(p39.values[m], p37.values[m], p37.values[m], y[m], w[m], n_boot=300, events=ev[m])
        res[f"v3.9 vs v3.7, {name}"] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}
        print(name, res[f"v3.9 vs v3.7, {name}"], flush=True)
    for name, m in (("established", ct != "same_place_day"), ("with day controls", np.ones(len(test), bool))):
        r = paired(p39q.values[m], p37.values[m], p37.values[m], y[m], w[m], n_boot=300, events=ev[m])
        res[f"v3.9 quantile-mapped vs v3.7, {name}"] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}
        print("qmap", name, res[f"v3.9 quantile-mapped vs v3.7, {name}"], flush=True)
    losses = [f"{t}: {k}" for t in ("established", "with day controls")
              for k, v in res[f"v3.9 vs v3.7, {t}"].items() if v[0] == "loss"]
    res["losses to v3.7"] = losses
    g10 = [f for f in rep["failures"] if f.startswith("does not reliably beat")]
    res["gate 10 (not required before the first win; ratchet)"] = g10
    res["PROMOTE"] = not [f for f in rep["failures"] if f not in g10] and not losses
    print("gate failures:", rep["failures"], "| losses to v3.7:", losses, "| PROMOTE:", res["PROMOTE"], flush=True)
    json.dump(res, open(out, "w"), indent=1, default=str)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=f"{B}/v39_gates.json")
    main(ap.parse_args().out)
