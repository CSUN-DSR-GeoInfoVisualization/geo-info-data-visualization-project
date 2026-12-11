"""v3.13 (pre-registered 2026-12-02 08:55 PST, before any result): lightning part built with the v3.9 case-crossover
recipe so which-day is learned against same-place other-day controls (v3.12 lost locked Brier/log loss there).
  P_L raw = logit(place) + BETA x logit(day)
    place model: large lightning-caused starts (FPA 'Natural') vs place controls (spatial, same_season)
    day model:   the same starts vs day controls (same_place, same_place_day) at their own locations
  P_L = Platt(raw) fitted on development-year out-of-fold raw scores only;  P = 1 - (1 - P_v3.10)(1 - P_L)
Stage 1: 20-y OOF vs v3.10's own OOF (v312_oof.npz ph) + the 7 official systems.
Stage 2: locked gates 1-9 + vs the shipped v3.10 blend (v310b1_gates_pred.npz) on both locked tests.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v313
"""
import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from ml import gates, train_ab as T, v39
from ml.measure_audit import HIGHER_BETTER, paired
from ml.v312_check import LIGHT, lightning_risk

B = "/home/cohedo/firescope_backfill"
COLS, CST = [c for c, _ in LIGHT], [k for _, k in LIGHT]
loc = lambda t: t["lat"].astype(float).round(4).astype(str) + "|" + t["lon"].astype(float).round(4).astype(str)
logit = lambda q: np.log(np.clip(q, 1e-9, 1 - 1e-9) / (1 - np.clip(q, 1e-9, 1 - 1e-9)))


def natural(t):
    return t["fpa_cause"].astype(str).str.contains("Natural").values if "fpa_cause" in t else np.zeros(len(t), bool)


def fit(tr):
    """Two lightning parts on training rows `tr` (needs fire, control_type, large_start, fpa_cause, COLS)."""
    ct = tr["control_type"].fillna("").values
    lf = (tr["fire"].values == 1) & (tr["large_start"].values == 1) & natural(tr)
    t = tr.copy(); t["lfire"] = lf.astype(int)
    place = t[lf | np.isin(ct, v39.PLACE_CTL)]
    day = t[lf | (np.isin(ct, v39.DAY_CTL) & loc(t).isin(set(loc(t[lf]))).values)]
    cols = [c for c in COLS if c in t]; cst = [k for c, k in zip(COLS, CST) if c in t]
    return T._fit(place, "lfire", cols, cst), T._fit(day, "lfire", cols, cst), int(lf.sum()), len(day)


def raw(parts, X):
    part = lambda f: np.clip(f[0].predict_proba(f[1].transform(X[f[2]].apply(pd.to_numeric, errors="coerce").values))[:, 1], 1e-9, 1 - 1e-9)
    return logit(part(parts[0])) + v39.BETA * logit(part(parts[1]))


def build():
    weights = json.load(open(f"{B}/event_weights_v0.json"))["weights"]
    add = v39.training_add_fn()
    d = pd.read_csv(f"{B}/merged_v38.csv", low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add(T.build_inputs(d, weights))
    g = pd.read_csv(f"{B}/growth_merged.csv", low_memory=False); g["control_type"] = ""
    g = pd.concat([add(T.build_inputs(g, weights)), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    d["road_m"], g["road_m"] = np.nan, np.nan  # v3.10
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test = a[~locked].copy(), a[locked].copy()
    for t in (dev, test):
        t["lightning_risk"] = lightning_risk(t)
    return dev, test


def verdicts(p, q, y, w, ev):
    r = paired(p, q, q, y, w, n_boot=300, events=ev)
    return {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}


def main():
    dev, test = build()
    res = {"candidate": "v3.13: v3.10 + case-crossover lightning part"}
    y, g, w = dev["large_start"].values, dev["_grp"].values, T._population_weights(dev)
    yl = ((y == 1) & natural(dev)).astype(int)
    z = np.load(f"{B}/v312_oof.npz")
    assert (z["idx"] == dev.index.values).all(), "v3.10 OOF scores do not line up with the dev rows"
    ph = z["ph"]
    # stage 1: out of fold
    r_oof = np.full(len(dev), np.nan)
    for grp in np.unique(g):
        te = g == grp
        parts = fit(dev[~te])
        r_oof[te] = raw(parts, dev[te])
        print("fold", grp, "lightning starts in training", parts[2], "| day rows", parts[3], flush=True)
    ok = ~np.isnan(r_oof)
    cal = LogisticRegression(C=1e6, max_iter=1000).fit(r_oof[ok].reshape(-1, 1), yl[ok], sample_weight=w[ok])
    pl = np.where(ok, cal.predict_proba(np.nan_to_num(r_oof).reshape(-1, 1))[:, 1], 0.0)
    p = 1 - (1 - ph) * (1 - pl)
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    m = ~np.isnan(p) & ~np.isnan(ph)
    ct = dev["control_type"].fillna("").values
    for name, mk in (("all rows", m), ("which day (fires vs same place other days)", m & ((dev["fire"].values == 1) | (ct == "same_place_day")))):
        res[f"OOF vs v3.10, {name}"] = verdicts(p[mk], ph[mk], y[mk], w[mk], ev[mk])
        print("OOF vs v3.10", name, {k: v[0] for k, v in res[f"OOF vs v3.10, {name}"].items()}, flush=True)
    names = list(T._refs(dev)); calr = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(np.unique(g)):
        te = g == grp; tr_a = dev[~te]
        if tr_a["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        for n, v in gates.fit_reference_probs(T._refs(tr_a), tr_a["large_start"].values, T._refs(dev[te]), T._population_weights(tr_a)).items():
            calr[n][te] = v
    refs = T._refs(dev)
    for n in names:
        sc = np.asarray(refs[n], float); mm = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(calr[n])
        rr = paired(p[mm], sc[mm], calr[n][mm], y[mm], w[mm], n_boot=300, events=ev[mm])
        res[n] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in rr.items() if k in HIGHER_BETTER}
        print(n, {k: v[0] for k, v in res[n].items()}, flush=True)
    np.savez(f"{B}/v313_oof.npz", p=p, ph=ph, pl=pl, raw=r_oof, idx=dev.index.values)
    # stage 2: locked years (trained on all development years, calibration from the OOF raw scores above)
    parts = fit(dev)
    plt = cal.predict_proba(raw(parts, test).reshape(-1, 1))[:, 1]
    zp = np.load(f"{B}/v310b1_gates_pred.npz", allow_pickle=True)
    assert (zp["idx"] == test.index.values).all(), "v3.10 locked predictions do not line up with the locked rows"
    p310 = 0.5 * zp["p39q"] + 0.5 * zp["p37"]
    pt = pd.Series(1 - (1 - p310) * (1 - plt), index=test.index)
    yt, wt = test["large_start"].values, T._population_weights(test)
    rep = T._report(test, pt, "large_start", list(T.COLS) + v39.NEW + ["lightning_risk"], ref_train=(dev, "large_start"),
                    w=wt, w_train=w)
    fails = [f for f in rep["failures"] if not any(k in f for k in ("rows in", "tier(s) hold", "fire rate does not rise"))]
    ctrl = (dev["fire"] == 0).values; reg = gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).values)
    clim = {r: np.nanpercentile(p[ctrl & (reg == r)], np.arange(101)) for r in np.unique(reg[ctrl])}
    pct = T._region_pct(pt.values, test, clim, np.nanpercentile(p[ctrl], np.arange(101)))
    fails += [f for f in T.percentile_tier_failures(pct, test["fire"].values == 0, yt == 1) if "lift" in f]
    g10 = [f for f in fails if f.startswith("does not reliably beat")]
    res["locked gates 1-9 failures"] = [f for f in fails if f not in g10]
    evt = test["acq_date"].astype(str).values + "|" + gates.region_of(test["lat"].values, pd.to_numeric(test["elevation"]).fillna(0).values)
    ctt = test["control_type"].fillna("").values
    losses = []
    for name, mk in (("established", ctt != "same_place_day"), ("with day controls", np.ones(len(test), bool))):
        res[f"locked vs shipped v3.10, {name}"] = verdicts(pt.values[mk], p310[mk], yt[mk], wt[mk], evt[mk])
        losses += [f"{name}: {k}" for k, v in res[f"locked vs shipped v3.10, {name}"].items() if v[0] == "loss"]
        print("locked vs shipped v3.10", name, {k: v[0] for k, v in res[f"locked vs shipped v3.10, {name}"].items()}, flush=True)
    oof_losses = [f"OOF {n}: {k}" for n in ("all rows",) for k, v in res[f"OOF vs v3.10, {n}"].items() if v[0] == "loss"]
    res["losses"] = oof_losses + losses
    res["PROMOTE"] = not res["locked gates 1-9 failures"] and not res["losses"]
    print("locked gates 1-9 failures:", res["locked gates 1-9 failures"], "| losses:", res["losses"], "| PROMOTE:", res["PROMOTE"], flush=True)
    json.dump(res, open(f"{B}/v313.json", "w"), indent=1, default=str)
    np.savez(f"{B}/v313_gates_pred.npz", p=pt.values, p310=p310, pl=plt, idx=test.index.values)


if __name__ == "__main__":
    main()
