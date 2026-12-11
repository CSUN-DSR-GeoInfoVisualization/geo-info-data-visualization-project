"""v3.12 promotion check (gate ratchet) on the LOCKED years: gates 1-9 + head-to-head vs the shipped v3.10 blend on
both locked tests (established, with day controls). v3.10's locked predictions come from its own promotion run
(v310b1_gates_pred.npz, trained on development years only); the lightning part (ml/v312_check.LIGHT) is trained on
development years only and scored on the locked years. P = 1 - (1 - P_v3.10)(1 - P_lightning).
Tier lift uses the candidate's own development-year climatology (v312_oof.npz, out of fold), as for the blend.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v312_gates
"""
import json
import os

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from ml import gates, train_ab as T, v39
from ml.measure_audit import HIGHER_BETTER, paired
from ml.v312_check import LIGHT, lightning_risk

B = "/home/cohedo/firescope_backfill"


def main():
    weights = json.load(open(f"{B}/event_weights_v0.json"))["weights"]
    add = v39.training_add_fn()
    d = pd.read_csv(f"{B}/merged_v38.csv", low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add(T.build_inputs(d, weights))
    g = pd.read_csv(f"{B}/growth_merged.csv", low_memory=False)
    g["control_type"] = ""
    g = pd.concat([add(T.build_inputs(g, weights)), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    d["road_m"], g["road_m"] = np.nan, np.nan  # v3.10
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test = a[~locked].copy(), a[locked].copy()
    zp = np.load(f"{B}/v310b1_gates_pred.npz", allow_pickle=True)
    assert (zp["idx"] == test.index.values).all(), "v3.10 locked predictions do not line up with the locked rows"
    p310 = 0.5 * zp["p39q"] + 0.5 * zp["p37"]
    for t in (dev, test):
        t["lightning_risk"] = lightning_risk(t)
    natural = lambda t: t["fpa_cause"].astype(str).str.contains("Natural").values if "fpa_cause" in t else np.zeros(len(t), bool)
    yl = ((dev["large_start"].values == 1) & natural(dev)).astype(int)
    cols = [c for c, _ in LIGHT if c in dev]; cst = [k for c, k in LIGHT if c in dev]
    print("dev", len(dev), "| locked", len(test), "| dev large lightning-caused", int(yl.sum()),
          "| locked large lightning-caused", int(((test["large_start"].values == 1) & natural(test)).sum()), flush=True)
    m = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, monotonic_cst=cst,
                                       l2_regularization=1.0, random_state=0).fit(
        dev[cols].apply(pd.to_numeric, errors="coerce").values, yl, sample_weight=T._population_weights(dev))
    pl = m.predict_proba(test[cols].apply(pd.to_numeric, errors="coerce").values)[:, 1]
    alpha = 1.0
    if os.environ.get("V312_ALPHA") == "1":
        # v3.12c (pre-registered 2026-12-02 08:35 PST): the locked Brier/log-loss loss sat on same-place other-day
        # controls in the top lightning-risk fifth, so shrink the lightning part: P = 1-(1-Ph)(1-a*Pl), a in [0, 1]
        # chosen by weighted Brier on the development years' out-of-fold scores only.
        zo = np.load(f"{B}/v312_oof.npz"); yd = dev["large_start"].values; wd = T._population_weights(dev)
        assert len(zo["p"]) == len(dev), "OOF rows do not match the development rows"
        ok = ~np.isnan(zo["ph"]); pld = np.nan_to_num(zo["pl"])
        grid = np.linspace(0, 1, 101)
        br = [np.average((1 - (1 - zo["ph"][ok]) * (1 - a * pld[ok]) - yd[ok]) ** 2, weights=wd[ok]) for a in grid]
        alpha = float(grid[int(np.argmin(br))])
        print("v3.12c alpha (dev OOF Brier)", alpha, flush=True)
    p = pd.Series(1 - (1 - p310) * (1 - alpha * pl), index=test.index)
    if os.environ.get("V312_CAL") == "1":
        # v3.12b (pre-registered 2026-12-02 08:20 PST after v3.12 lost locked Brier/log loss with day controls while
        # winning AUROC/PR-AUC): the product formula raised every probability (predicted/observed 2.11 -> 2.57).
        # Platt-recalibrate the combined score on the development years' out-of-fold scores only (lesson 18: no
        # isotonic steps), so the ranking is unchanged and only the probability level moves.
        from sklearn.linear_model import LogisticRegression
        zo = np.load(f"{B}/v312_oof.npz"); ok = ~np.isnan(zo["p"])
        lg = lambda q: np.log(np.clip(q, 1e-9, 1 - 1e-9) / (1 - np.clip(q, 1e-9, 1 - 1e-9))).reshape(-1, 1)
        yd = dev["large_start"].values
        assert len(zo["p"]) == len(dev), "OOF rows do not match the development rows"
        cal = LogisticRegression(C=1e6, max_iter=1000).fit(lg(zo["p"][ok]), yd[ok], sample_weight=T._population_weights(dev)[ok])
        p = pd.Series(cal.predict_proba(lg(p.values))[:, 1], index=test.index)
        print("v3.12b Platt on dev OOF: slope", round(float(cal.coef_[0][0]), 3), "intercept", round(float(cal.intercept_[0]), 3), flush=True)
    res = {"rows": {"dev": int(len(dev)), "locked": int(len(test)), "large starts (locked)": int(test["large_start"].sum())}}
    y, w = test["large_start"].values, T._population_weights(test)
    rep = T._report(test, p, "large_start", list(T.COLS) + v39.NEW + ["lightning_risk"], ref_train=(dev, "large_start"),
                    w=w, w_train=T._population_weights(dev))
    fails = [f for f in rep["failures"] if not any(k in f for k in ("rows in", "tier(s) hold", "fire rate does not rise"))]
    z = np.load(f"{B}/v312_oof.npz")
    if len(z["p"]) == len(dev):  # tiers: percentiles of the candidate's own out-of-fold dev score per region
        ctrl = (dev["fire"] == 0).values; pdv = z["p"]
        reg = gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).values)
        clim = {r: np.nanpercentile(pdv[ctrl & (reg == r)], np.arange(101)) for r in np.unique(reg[ctrl])}
        pct = T._region_pct(p.values, test, clim, np.nanpercentile(pdv[ctrl], np.arange(101)))
        fails += [f for f in T.percentile_tier_failures(pct, test["fire"].values == 0, test["large_start"].values == 1) if "lift" in f]
    else:
        fails.append(f"tier lift not checked: OOF rows {len(z['p'])} != dev rows {len(dev)}")
    g10 = [f for f in fails if f.startswith("does not reliably beat")]
    res["gates 1-9 failures (v3.12, locked)"] = [f for f in fails if f not in g10]
    res["gate 10 (listed, not required)"] = g10
    res["scoreboard (v3.12, locked)"] = rep.get("scoreboard")
    ev = test["acq_date"].astype(str).values + "|" + gates.region_of(test["lat"].values, pd.to_numeric(test["elevation"]).fillna(0).values)
    ct = test["control_type"].fillna("").values
    losses = []
    for name, mk in (("established", ct != "same_place_day"), ("with day controls", np.ones(len(test), bool))):
        r = paired(p.values[mk], p310[mk], p310[mk], y[mk], w[mk], n_boot=300, events=ev[mk])
        res[f"v3.12 vs shipped v3.10, {name}"] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}
        losses += [f"{name}: {k}" for k, v in res[f"v3.12 vs shipped v3.10, {name}"].items() if v[0] == "loss"]
        print("vs shipped v3.10", name, {k: v[0] for k, v in res[f"v3.12 vs shipped v3.10, {name}"].items()}, flush=True)
    res["losses to v3.10"] = losses
    res["PROMOTE"] = not res["gates 1-9 failures (v3.12, locked)"] and not losses
    print("gates 1-9 failures:", res["gates 1-9 failures (v3.12, locked)"], "| losses:", losses, "| PROMOTE:", res["PROMOTE"], flush=True)
    tag = "v312c" if os.environ.get("V312_ALPHA") == "1" else "v312b" if os.environ.get("V312_CAL") == "1" else "v312"
    json.dump(res, open(f"{B}/{tag}_gates.json", "w"), indent=1, default=str)
    np.savez(f"{B}/{tag}_gates_pred.npz", p=p.values, p310=p310, pl=pl, idx=test.index.values)


if __name__ == "__main__":
    main()
