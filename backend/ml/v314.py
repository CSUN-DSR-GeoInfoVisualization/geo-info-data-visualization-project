"""v3.14 (pre-registered 2026-12-02 09:28 PST in the vault plan, before any result): the forward plan's first candidate.
  FWD1: head-to-head probability measures on the real population only (ml/measure_audit.head_to_head).
  FWD2: locked window = the 2026 season (FS_LOCKED_YEARS=2026); 2024-25 join development; incumbent retrained.
  FWD3: one Platt calibration of the final combined score on development out-of-fold population rows.
  Candidate: P = Platt(1 - (1 - P_v3.10)(1 - P_L)), P_L = the v3.12 lightning part (ml/v312_check.LIGHT).
Stage A: development years out of fold vs v3.10's OOF + the 7 official systems.
Stage B: 2026 locked gates 1-9 + head-to-head vs the retrained v3.10 on established and with-day-control rows.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.v314
"""
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")  # before ml.train_ab is imported anywhere

import json  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

from ml import gates, train_ab as T, v39, v39_weights as W  # noqa: E402
from ml.input_weights_oof import _load, _oof  # noqa: E402
from ml.measure_audit import HIGHER_BETTER, PROBABILITY, head_to_head, paired, population_rows  # noqa: E402
from ml.v312_check import LIGHT, lightning_risk  # noqa: E402
from ml.v39g_check import PATHS, blend_oof  # noqa: E402

B = "/home/cohedo/firescope_backfill"
# v3.15 (pre-registered 2026-12-02 10:05 PST after v3.14 failed the 2026 locked test): FWD3's Platt step was fitted on
# fires + random spots, a fire-enriched subset, and inflated every probability ~10x (slope 0.78; 1e-4 -> 7e-4).
# A real-population calibration needs the labelled tile log (D13c); until then, no extra calibration: v3.15 = v3.14
# without FWD3 (the v3.12 design under FWD1 judging on the 2026 window). Second look at the 2026 window.
V318F = os.environ.get("V318F") == "1"
V317 = os.environ.get("V317") == "1" or V318F  # F1 builds on v3.17's lightning part (+ v3.18's level constant)
if V318F:
    # F1 (pre-registered 2026-12-02 17:45 PST): v3.18 + fuel type (grass_share, shrub_share within 1 km; mean of
    # NLCD epoch <= row year and LANDFIRE EVC 2014, x_fuel_type_v2.csv) in the case-crossover PLACE and GROWTH parts,
    # direction free; the candidate gets its own level constant fitted on development years (as v3.18). Incumbent =
    # live v3.18 (v318 saved preds). Judged under the real-rate rule; 2026 = 6th look, EXPLORATORY ONLY: promotion
    # additionally needs prospective shadow confirmation.
    from ml import v39 as _v39
    _FUEL = pd.read_csv("/home/cohedo/firescope_backfill/x_fuel_type_v2.csv")
    _FK = {(round(a, 4), round(b, 4), int(c)): (g_, s_) for a, b, c, g_, s_ in
           zip(_FUEL.lat, _FUEL.lon, _FUEL.year, _FUEL.grass_share, _FUEL.shrub_share)}
    _orig_add = _v39.training_add_fn

    def _fuel_add_fn():
        base = _orig_add()

        def add(df):
            df = base(df)
            k = zip(pd.to_numeric(df["lat"]).round(4), pd.to_numeric(df["lon"]).round(4),
                    pd.to_numeric(df["acq_date"].astype(str).str[:4], errors="coerce").fillna(0).astype(int))
            v = [_FK.get(x, (np.nan, np.nan)) for x in k]
            df["grass_share"] = [a for a, _ in v]; df["shrub_share"] = [b for _, b in v]
            return df
        return add
    _v39.training_add_fn = _fuel_add_fn
    _v39.NEW = list(_v39.NEW) + ["grass_share", "shrub_share"]
    _v39.NEW_CST = list(_v39.NEW_CST) + [0, 0]
    _v39.PARTS = {**_v39.PARTS, "grass_share": ("place", "growth"), "shrub_share": ("place", "growth")}
NO_CAL = os.environ.get("V315") == "1" or os.environ.get("V316") == "1" or V317
# v3.16 (pre-registered 2026-12-02 11:15 PST after F2: the heat family is over-fitted after Bonferroni correction):
# v3.15 minus the heat family in the case-crossover half (the v3.7 half and the lightning part unchanged), judged
# against the LIVE v3.15 (its saved OOF and 2026-locked predictions on the same rows). 3rd look at the 2026 window.
V316 = os.environ.get("V316") == "1" or V317  # v3.17 keeps v3.16's heat removal
EXTRA_DROP = ("air_temp_encoded", "temp_anom", "vpd_max_event") if V316 else ()
# v3.17 (F5, pre-registered 2026-12-02 14:00 PST): v3.16 + two dry-thunderstorm inputs in the lightning part, both +1:
# SPC fire-weather dry-thunder level (2014+, blank before) and our own (SPC thunder level x day-minimum-RH dryness).
# Incumbent = the live v3.16's saved predictions; development OOF judged on 2014+ rows only (lesson 19). 4th 2026 look.
TAG = "v318f" if V318F else "v317" if V317 else "v316" if V316 else "v315" if NO_CAL else "v314"
if V317:
    LIGHT = list(LIGHT) + [("spc_dry_thunder", 1), ("own_dry_thunder", 1)]


def add_dry(t):
    """F5 inputs for a frame that already has lightning_risk's sources (lat, lon, acq_date, rh_min_event)."""
    from ml import thunder_risk as R
    t["spc_dry_thunder"] = R.spc_dry_thunder(t)
    x = pd.read_csv(f"{B}/x_v311c_merged.csv")
    k = lambda f_: list(zip(pd.to_numeric(f_["lat"]).round(4), pd.to_numeric(f_["lon"]).round(4), f_["acq_date"].astype(str).str[:10]))
    cat = pd.Series(x["spc_category"].values, index=pd.MultiIndex.from_tuples(k(x))).groupby(level=[0, 1, 2]).first()
    t["own_dry_thunder"] = R.own_dry_thunder(cat.reindex(k(t)).values, t["rh_min_event"])
    return t
lg = lambda q: np.log(np.clip(q, 1e-12, 1 - 1e-12) / (1 - np.clip(q, 1e-12, 1 - 1e-12))).reshape(-1, 1)
natural = lambda t: t["fpa_cause"].astype(str).str.contains("Natural").values if "fpa_cause" in t else np.zeros(len(t), bool)


def light_model(tr):
    cols = [c for c, _ in LIGHT if c in tr]; cst = [k for c, k in LIGHT if c in tr]
    yl = ((tr["large_start"].values == 1) & natural(tr)).astype(int)
    m = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, monotonic_cst=cst,
                                       l2_regularization=1.0, random_state=0)
    m.fit(tr[cols].apply(pd.to_numeric, errors="coerce").values, yl, sample_weight=T._population_weights(tr))
    f = lambda t: m.predict_proba(t[cols].apply(pd.to_numeric, errors="coerce").values)[:, 1]
    f.model, f.cols = m, cols  # v3.15 artifact stores the fitted part
    return f


def ev_of(t):
    return t["acq_date"].astype(str).values + "|" + gates.region_of(t["lat"].values, pd.to_numeric(t["elevation"]).fillna(0).values)


def systems(p, dev, y, w, ev, ct):
    """FWD1 rule against the official systems: ranking on all rows, Brier/log loss on population rows."""
    g = dev["_grp"].values; names = list(T._refs(dev)); cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(np.unique(g)):
        te = g == grp; tr = dev[~te]
        if tr["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        for n, v in gates.fit_reference_probs(T._refs(tr), tr["large_start"].values, T._refs(dev[te]), T._population_weights(tr)).items():
            cal[n][te] = v
    refs, pop, out = T._refs(dev), population_rows(ct), {}
    for n in names:
        sc = np.asarray(refs[n], float); ok = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(cal[n]); res = {}
        for rows, keep in ((ok, lambda k: k not in PROBABILITY), (ok & pop, lambda k: k in PROBABILITY)):
            r = paired(p[rows], sc[rows], cal[n][rows], y[rows], w[rows], n_boot=300, events=ev[rows])
            res.update({k: v["verdict"] for k, v in r.items() if k in HIGHER_BETTER and keep(k)})
        out[n] = res
        print(n, res, flush=True)
    return out


def main():
    assert T.LOCKED_YEARS == (2026,), T.LOCKED_YEARS
    res = {"candidate": TAG, "locked years": list(T.LOCKED_YEARS)}
    # ---- stage A: development years out of fold ----
    cols0, cst0 = list(T.COLS), list(T.CST)
    W._setup()
    _, s = W._score(["road_m", *EXTRA_DROP])  # v3.10's case-crossover half (minus EXTRA_DROP), OOF on the new dev rows
    idx = W._D["dev"].index.values
    T.COLS[:], T.CST[:] = cols0, cst0
    dev, _ = _load(*PATHS)
    assert (dev.index.values == idx).all(), "case-crossover OOF scores do not line up with the development rows"
    _, p37 = _oof(("v3.7 recipe", [], PATHS))
    ph = blend_oof(dev, s, p37)
    dev = dev.copy(); dev["lightning_risk"] = lightning_risk(dev)
    if V317:
        dev = add_dry(dev)
    g, y, w = dev["_grp"].values, dev["large_start"].values, T._population_weights(dev)
    ct, ev = dev["control_type"].fillna("").values, ev_of(dev)
    pl = np.full(len(dev), np.nan)
    for grp in np.unique(g):
        te = g == grp
        pl[te] = light_model(dev[~te])(dev[te])
    raw = 1 - (1 - ph) * (1 - np.nan_to_num(pl))
    pop = population_rows(ct); ok = ~np.isnan(raw) & pop
    cal = LogisticRegression(C=1e6, max_iter=1000).fit(lg(raw[ok]), y[ok], sample_weight=w[ok])   # FWD3
    p = np.where(np.isnan(raw), np.nan, cal.predict_proba(lg(np.nan_to_num(raw)))[:, 1])
    if NO_CAL:
        p = raw
    res["FWD3 Platt"] = {"slope": float(cal.coef_[0][0]), "intercept": float(cal.intercept_[0])}
    if V316:  # the incumbent is the live model (v3.15 for v3.16, v3.16 for v3.17), same rows, same split
        z15 = np.load(f"{B}/{'v318' if V318F else 'v316' if V317 else 'v315'}_oof.npz"); assert (z15["idx"] == idx).all(); ph = z15["p"]
    m = ~np.isnan(p) & ~np.isnan(ph)
    if V318F:  # own level constant, development years only (as v3.18)
        okk = ~np.isnan(p)
        KF = float(np.average(y[okk], weights=w[okk]) / np.average(p[okk], weights=w[okk])); p = p * KF
        res["level constant"] = KF
    if V317 and not V318F:  # lesson 19: the dry-thunder categories exist from 2014 only
        m &= dev["acq_date"].astype(str).str[:4].values >= "2014"
    res["OOF vs v3.10"] = head_to_head(p[m], ph[m], y[m], w[m], ct[m], events=ev[m])
    print("rows", len(dev), "| large", int(y.sum()), "| lightning large", int(((y == 1) & natural(dev)).sum()),
          "| Platt", res["FWD3 Platt"], flush=True)
    print("OOF vs v3.10:", {k: v[0] for k, v in res["OOF vs v3.10"].items()}, flush=True)
    res["OOF vs systems"] = systems(p, dev, y, w, ev, ct)
    np.savez(f"{B}/{TAG}_oof.npz", p=p, ph=ph, pl=pl, s=s, p37=p37, idx=idx)
    # ---- stage B: the 2026 locked window, both models trained on development years only ----
    weights = json.load(open(f"{B}/event_weights_v0.json"))["weights"]
    add = v39.training_add_fn()
    d = pd.read_csv(f"{B}/merged_v38.csv", low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add(T.build_inputs(d, weights))
    gr = pd.read_csv(f"{B}/growth_merged.csv", low_memory=False); gr["control_type"] = ""
    gr = pd.concat([add(T.build_inputs(gr, weights)), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, gr)
    dv, test, b_dev = a[~locked].copy(), a[locked].copy(), b[~b_locked]
    assert (dv.index.values == idx).all(), "locked-stage development rows differ from stage A"
    cols39 = [c for c in list(T.COLS) + v39.NEW if c != "road_m" and c not in EXTRA_DROP]
    cst39 = [k for c, k in zip(list(T.COLS) + v39.NEW, list(T.CST) + v39.NEW_CST) if c != "road_m" and c not in EXTRA_DROP]
    m39 = v39.CaseCrossover(dv, b_dev, cols39, cst39)
    m39.calibrate(s, dv["large_start"].values, T._population_weights(dv))
    m37 = T.fit_combined(dv, b_dev)
    p37t = m37.predict_proba(test[m37.cols].values, pi=T._row_pi(test))[:, 1]
    p37d = np.sort(m37.predict_proba(dv[m37.cols].values, pi=T._row_pi(dv))[:, 1])
    oof = np.sort(s[~np.isnan(s)])
    rt = m39.raw(test[cols39].values)
    p39q = np.quantile(p37d, np.clip(np.searchsorted(oof, rt) / len(oof), 0, 1)) * (1 + 1e-6 / (1 + np.exp(-rt)))
    p310 = 0.5 * p39q + 0.5 * p37t                                     # the shipped v3.10 blend, retrained
    for t in (dv, test):
        t["lightning_risk"] = lightning_risk(t)
        if V317:
            add_dry(t)
    plt = light_model(dv)(test)
    pt = pd.Series(cal.predict_proba(lg(1 - (1 - p310) * (1 - plt)))[:, 1], index=test.index)
    if NO_CAL:
        pt = pd.Series(1 - (1 - p310) * (1 - plt), index=test.index)
    yt, wt, ctt, evt = test["large_start"].values, T._population_weights(test), test["control_type"].fillna("").values, ev_of(test)
    if V316:  # compare against the live v3.15's 2026 predictions, not the retrained v3.10
        if V318F:
            pt = pd.Series(pt.values * KF, index=test.index)
        z15 = np.load(f"{B}/{'v318' if V318F else 'v316' if V317 else 'v315'}_locked_pred.npz"); assert (z15["idx"] == test.index.values).all(); p310 = z15["p"]
    res["rows (locked 2026 + region)"] = {"rows": int(len(test)), "large starts": int(yt.sum())}
    rep = T._report(test, pt, "large_start", cols39 + ["lightning_risk"], ref_train=(dv, "large_start"), w=wt, w_train=w)
    fails = [f for f in rep["failures"] if not any(k in f for k in ("rows in", "tier(s) hold", "fire rate does not rise"))]
    ctrl, reg = (dev["fire"] == 0).values, gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).values)
    clim = {r: np.nanpercentile(p[ctrl & (reg == r)], np.arange(101)) for r in np.unique(reg[ctrl])}
    pct = T._region_pct(pt.values, test, clim, np.nanpercentile(p[ctrl], np.arange(101)))
    fails += [f for f in T.percentile_tier_failures(pct, test["fire"].values == 0, yt == 1) if "lift" in f]
    g10 = [f for f in fails if f.startswith("does not reliably beat")]
    res["locked gates 1-9 failures"] = [f for f in fails if f not in g10]
    res["locked gate 10 (listed)"] = g10
    losses = [f"OOF: {k}" for k, v in res["OOF vs v3.10"].items() if v[0] == "loss"]
    for name, mk in (("established", ctt != "same_place_day"), ("with day controls", np.ones(len(test), bool))):
        r = head_to_head(pt.values[mk], p310[mk], yt[mk], wt[mk], ctt[mk], events=evt[mk])
        res[f"locked vs v3.10, {name}"] = r
        losses += [f"locked {name}: {k}" for k, v in r.items() if v[0] == "loss"]
        print("locked vs v3.10", name, {k: v[0] for k, v in r.items()}, flush=True)
    popt = population_rows(ctt)
    res["predicted / observed (locked, population rows)"] = {
        "v3.10": round(float(np.average(p310[popt], weights=wt[popt]) / np.average(yt[popt], weights=wt[popt])), 2),
        "v3.14": round(float(np.average(pt.values[popt], weights=wt[popt]) / np.average(yt[popt], weights=wt[popt])), 2)}
    res["losses"] = losses
    res["PROMOTE"] = not res["locked gates 1-9 failures"] and not losses
    print("pred/obs", res["predicted / observed (locked, population rows)"], "| gates 1-9 failures:", res["locked gates 1-9 failures"],
          "| losses:", losses, "| PROMOTE:", res["PROMOTE"], flush=True)
    json.dump(res, open(f"{B}/{TAG}.json", "w"), indent=1, default=str)
    np.savez(f"{B}/{TAG}_locked_pred.npz", p=pt.values, p310=p310, pl=plt, idx=test.index.values)


if __name__ == "__main__":
    main()
