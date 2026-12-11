"""D31 (2026-11-29): the case-crossover candidate (D30: place model + 3 x day model + growth model, isotonic
calibration cross-fitted by 5-year group) against every official system, 20 years out of fold. Same
comparison as ml.measure_audit.oof_scoreboard (each reference calibrated on the training groups, paired
bootstrap per measure); only FireScope's out-of-fold predictions differ.

  PYTHONPATH=. python -m ml.research.d31_systems --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --oof d30_oof.npz --out d31.json
"""
import argparse
import json

import numpy as np
from ml.measure_audit import iso_keep_order
import pandas as pd
from sklearn.isotonic import IsotonicRegression

from ml import gates, train_ab as T
from ml.input_weights_oof import _load
from ml.measure_audit import HIGHER_BETTER, paired

BETA = 3.0


def case_crossover_oof(dev, oof):
    z = np.load(oof)
    assert (z["idx"] == dev.index.values).all()
    s = z["lp"] + BETA * z["ld"] + z["lb"]
    y, g, w = dev["large_start"].values, dev["_grp"].values, T._population_weights(dev)
    p = np.full(len(dev), np.nan)
    ok = ~np.isnan(s)
    for grp in np.unique(g[ok]):
        tr, te = ok & (g != grp), ok & (g == grp)
        p[te] = iso_keep_order(s[tr], y[tr], w[tr], s[te], y_max=1.0)  # keeps the ranking (ties broken by raw score)
    return p


def main(v38, growth, weights_path, oof, out):
    dev, _ = _load(v38, growth, weights_path)
    p = case_crossover_oof(dev, oof)
    names = list(T._refs(dev))
    cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values
        tr_a = dev[~te]
        if tr_a["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        rp = gates.fit_reference_probs(T._refs(tr_a), tr_a["large_start"].values, T._refs(dev[te]), T._population_weights(tr_a))
        for n, v in rp.items():
            cal[n][te] = v
    ok = ~np.isnan(p)
    y, w = dev["large_start"].values, T._population_weights(dev)
    refs = T._refs(dev)
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)  # D37 fire events
    res = {"rows": int(ok.sum()), "large_fires": int(y[ok].sum())}
    for n in names:
        sc = np.asarray(refs[n], float)
        m = ok & ~np.isnan(sc) & ~np.isnan(cal[n])
        if m.sum() < 200 or len(np.unique(y[m])) < 2:
            continue
        r = paired(p[m], sc[m], cal[n][m], y[m], w[m], n_boot=300, events=ev[m])
        r["rows"], r["large_fires"] = int(m.sum()), int(y[m].sum())
        fs_b, rf_b = gates._skill(p[m], y[m], None, w[m]), gates._skill(sc[m], y[m], None, w[m])
        r["capture top 10% / 3% (FireScope, system)"] = [[fs_b["fire capture top 10%"], rf_b["fire capture top 10%"]],
                                                       [fs_b["fire capture top 3%"], rf_b["fire capture top 3%"]]]
        if len(np.unique(sc[m])) <= 2:
            r["own_rate"] = gates._own_rate(p[m], sc[m], y[m], w[m])
        res[n] = r
        print(n, {k: (v["verdict"], v["FireScope"], v["system"], v["diff_ci90"]) for k, v in r.items() if k in HIGHER_BETTER}, flush=True)
    np.savez(out.replace(".json", "_p.npz"), p=p, idx=dev.index.values)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v38", "--growth", "--weights", "--oof", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.v38, a.growth, a.weights, a.oof, a.out)
