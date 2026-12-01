"""Input trial harness (2026-11-30, owner: test every driver we don't measure yet and how much it should weigh).

For one candidate input (or group): the v3.9 case-crossover candidate (place model + 3 x day model + growth
model, D30) is trained with and without it, 20 years out of fold by 5-year group, on merged_v38. Judged on:
  designs   all rows | established (no same-place-day controls) | fires vs random spots
  measures  AUROC, precision top 1%, caught 10 % / 3 %, Brier skill (isotonic, cross-fitted)
  intervals paired bootstrap resampling fires by event (date x region), 90 %
The input's earned weight = its gain on each measure. Kept only if it wins something and loses nothing.

  from ml.input_trial import trial
  trial("d38", add_fn, ["years_since_fire"], [0], out="d38.json")
"""
import json

import numpy as np
from ml.measure_audit import iso_keep_order
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import roc_auc_score

from ml import gates, train_ab as T
from ml.absolute_risk import _logit
from ml.input_weights_oof import _load
from ml.measure_audit import _precision_top
from ml.rfw_gap import capture

BETA = 3.0
PLACE_CTL = ("spatial", "same_season")
DAY_CTL = ("same_place", "same_place_day")
B = "/home/cohedo/firescope_backfill"


def _cc_scores(dev, b_dev, skip=None):
    """Case-crossover out-of-fold score per row (ranking) under the current T.COLS / T.CST.
    skip: {"place"|"day"|"growth": [cols]} kept out of that part (a place-only input never enters the day
    model, which compares one place across days; D38, 2026-11-30)."""
    skip = skip or {}
    def cc(part):
        keep = [i for i, c in enumerate(T.COLS) if c not in skip.get(part, [])]
        return [T.COLS[i] for i in keep], [T.CST[i] for i in keep]
    ct, fire, g = dev["control_type"].fillna("").values, dev["fire"].values == 1, dev["_grp"].values
    s = np.full(len(dev), np.nan)
    clip = lambda p: np.clip(p, 1e-9, 1 - 1e-9)
    for grp in sorted(np.unique(g)):
        te = g == grp
        if dev.loc[te, "large_start"].sum() == 0:
            continue
        tr = ~te
        mp, sp, cp = T._fit(dev[tr & (fire | np.isin(ct, PLACE_CTL))], "fire", *cc("place"))
        md, sd, cd = T._fit(dev[tr & (fire | np.isin(ct, DAY_CTL))], "fire", *cc("day"))
        mb, sb, cb = T._fit(b_dev[b_dev["_grp"] != grp], "large", *cc("growth"))
        X = dev[te]
        part = lambda m, sc, c: clip(m.predict_proba(sc.transform(X[c].values))[:, 1])
        s[te] = _logit(part(mp, sp, cp)) + BETA * _logit(part(md, sd, cd)) + np.log(part(mb, sb, cb))
    return s


def _iso(s, y, w, g):
    p = np.full(len(s), np.nan)
    ok = ~np.isnan(s)
    for grp in np.unique(g[ok]):
        tr, te = ok & (g != grp), ok & (g == grp)
        # capped (D32): uncapped isotonic fits near-certain steps on thin slices and made Brier skill read -2.8
        p[te] = iso_keep_order(s[tr], y[tr], w[tr], s[te])  # keeps the ranking (ties broken by raw score)
    return p


def _met(s, p, y, w):
    b = float(np.average(y, weights=w))
    return {"AUROC": roc_auc_score(y, s, sample_weight=w), "precision top 1%": _precision_top(s, y, w, 0.01),
            "cap10": capture(s, y, w, 0.10), "cap3": capture(s, y, w, 0.03),
            "Brier skill": 1 - np.average((p - y) ** 2, weights=w) / (b * (1 - b))}


def trial(name, add_fn, cols, cst, out, n_boot=300, data=f"{B}/merged_v38.csv", parts=("place", "day", "growth")):
    """add_fn(df) -> df with the new column(s); applied to training and growth rows alike."""
    _bi = T.build_inputs
    T.build_inputs = lambda d, w: add_fn(_bi(d, w))
    try:
        dev, b_dev = _load(data, f"{B}/growth_merged.csv", f"{B}/event_weights_v0.json")
    finally:
        T.build_inputs = _bi
    filled = {c: round(float(dev[c].notna().mean()), 3) for c in cols}
    # gate (lesson 15, 2026-11-30): an input must not encode the calendar year (D38's first cap did, and the
    # models learned the year trend instead of burn history)
    yr = pd.to_numeric(dev["acq_date"].astype(str).str[:4], errors="coerce")
    year_corr = {c: round(float(pd.to_numeric(dev[c], errors="coerce").corr(yr)), 3) for c in cols}
    bad = {c: r for c, r in year_corr.items() if abs(r) > 0.3}
    if bad:
        raise SystemExit(f"{name}: input encodes the calendar year {bad}; fix the input before trialling it")
    cols0, cst0 = list(T.COLS), list(T.CST)
    S = {}
    try:
        for v, (c, k) in (("without", (cols0, cst0)), ("with", (cols0 + cols, cst0 + cst))):
            T.COLS[:], T.CST[:] = c, k
            pp = parts if isinstance(parts, dict) else {c: parts for c in cols}  # per-input placement allowed
            S[v] = _cc_scores(dev, b_dev, {p: [c for c in cols if p not in pp[c]] for p in ("place", "day", "growth")})
            print(name, v, "scored", flush=True)
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
    np.savez(out.replace(".json", "_scores.npz"), without=S["without"], with_=S["with"], idx=dev.index.values)
    y, g = dev["large_start"].values, dev["_grp"].values
    ct = dev["control_type"].fillna("").values
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    ok = ~np.isnan(S["with"]) & ~np.isnan(S["without"])
    designs = {"all rows": ok, "established": ok & (ct != "same_place_day"),
               "fires vs random spots": ok & ((dev["fire"].values == 1) | (ct == "spatial"))}
    res = {"candidate": name, "inputs": cols, "in parts": parts if isinstance(parts, dict) else list(parts), "filled share": filled, "correlation with year": year_corr}
    for dn, m in designs.items():
        d = dev[m]
        yy, ww, gg, ee = y[m], T._population_weights(d), g[m], ev[m]
        P = {v: _iso(S[v][m], yy, ww, gg) for v in S}
        r = {v: {k: float(f"{x:.4g}") for k, x in _met(S[v][m], P[v], yy, ww).items()} for v in S}
        fires = np.flatnonzero(yy == 1)
        grp_ids = pd.factorize(ee[fires])[0]
        groups = [fires[grp_ids == e] for e in range(grp_ids.max() + 1)]
        ctl = np.flatnonzero(yy == 0)
        rng = np.random.default_rng(0)
        D = {k: [] for k in r["with"]}
        for _ in range(n_boot):
            i = np.r_[np.concatenate([groups[j] for j in rng.integers(0, len(groups), len(groups))]), rng.choice(ctl, len(ctl))]
            a, b_ = _met(S["with"][m][i], P["with"][i], yy[i], ww[i]), _met(S["without"][m][i], P["without"][i], yy[i], ww[i])
            for k in D:
                D[k].append(a[k] - b_[k])
        r["gain (earned weight), 90% CI"] = {k: [float(f"{q:.3g}") for q in np.percentile(v, [5, 95])] for k, v in D.items()}
        r["verdict"] = {k: ("win" if lo > 0 else "loss" if hi < 0 else "tie") for k, (lo, hi) in r["gain (earned weight), 90% CI"].items()}
        res[dn] = r
        print(name, dn, r["verdict"], flush=True)
    v = [res[dn]["verdict"] for dn in designs]
    res["decision"] = ("keep" if any("win" in x.values() for x in v) and not any("loss" in x.values() for x in v)
                       else "reject" if any("loss" in x.values() for x in v) else "no effect (tie everywhere)")
    json.dump(res, open(out, "w"), indent=1)
    return res
