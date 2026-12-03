"""Earned weight of every v3.9 input (owner 2026-12-01: "make sure each [input] has its own weight").

Same method as ml/input_weights_oof.py (v3.7, 2026-11-29), on the live v3.9 recipe: 20 years of development
groups scored out of fold by the case-crossover model (place x day x growth, ml/input_trial._cc_scores) with
all 28 inputs, then with each input blanked everywhere (the fitter drops an all-blank column, so the model never
sees it). Earned weight = AUROC lost without the input, paired event-clustered bootstrap, 90 % CI.

Two measures, as for v3.7: "overall" (all rows; mostly WHERE) and "which day" (fires vs the same place on
another day; only WHEN differs). Verdict per measure: CI > 0 earns its weight, CI < 0 over-fitted, else not
yet proven; the input's verdict is the better of the two unless either says over-fitted.

  OMP_NUM_THREADS=2 PYTHONPATH=. python -m ml.v39_weights --out /home/cohedo/firescope_backfill/v39_weights.json
"""
import argparse
import json
from multiprocessing import Pool

import numpy as np
import pandas as pd

from ml import gates, train_ab as T, v39
from ml.input_trial import B, _cc_scores
from ml.input_weights_oof import _load
from sklearn.metrics import roc_auc_score


def auroc_w(y, s, w):
    return roc_auc_score(y, s, sample_weight=w)

_D: dict = {}


def _setup():
    add = v39.training_add_fn()
    _bi = T.build_inputs
    T.build_inputs = lambda d, w: add(_bi(d, w))
    try:
        dev, b = _load(f"{B}/merged_v38.csv", f"{B}/growth_merged.csv", f"{B}/event_weights_v0.json")
    finally:
        T.build_inputs = _bi
    add_c = [(c, k) for c, k in zip(v39.NEW, v39.NEW_CST) if c not in T.COLS]  # the 24 live inputs + v3.9's 4
    T.COLS[:] = list(T.COLS) + [c for c, _ in add_c]
    T.CST[:] = list(T.CST) + [k for _, k in add_c]
    assert len(T.COLS) == len(T.CST) == 24 + len(add_c), (len(T.COLS), len(T.CST))  # 24 live + the v3.9-family extras
    _D.update(dev=dev, b=b, cols=list(T.COLS),
              skip={p: [c for c, parts in v39.PARTS.items() if p not in parts] for p in ("place", "day", "growth")})


def _score(drop):
    if "dev" not in _D:
        _setup()
    dev, b = _D["dev"].copy(), _D["b"].copy()
    if drop:
        cols = [drop] if isinstance(drop, str) else list(drop)
        dev[cols], b[cols] = np.nan, np.nan
    s = _cc_scores(dev, b, _D["skip"])
    print("scored", drop or "baseline", flush=True)
    return drop, s


def _boot(s0, s1, y, w, ev, n=300, seed=0, alpha=0.10):
    ok = ~np.isnan(s0) & ~np.isnan(s1)
    s0, s1, y, w, ev = s0[ok], s1[ok], y[ok], w[ok], ev[ok]
    fires = np.flatnonzero(y == 1)
    gid = pd.factorize(ev[fires])[0]
    groups = [fires[gid == e] for e in range(gid.max() + 1)]
    ctl = np.flatnonzero(y == 0)
    rng = np.random.default_rng(seed)
    loss = []
    for _ in range(n):
        i = np.r_[np.concatenate([groups[j] for j in rng.integers(0, len(groups), len(groups))]), rng.choice(ctl, len(ctl))]
        loss.append(auroc_w(y[i], s0[i], w[i]) - auroc_w(y[i], s1[i], w[i]))
    point = auroc_w(y, s0, w) - auroc_w(y, s1, w)
    lo, hi = np.percentile(loss, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return {"auroc_loss": round(float(point), 4), "ci90": [round(float(lo), 4), round(float(hi), 4)], "ci_level": round(1 - alpha, 4),
            "verdict": "earns its weight" if lo > 0 else "over-fitted" if hi < 0 else "not yet proven"}


GROUPS = {  # twin groups for the v3.10 tie loop (2026-12-01): 5 inputs over-fitted alone
    "humidity group": ("humidity", "rh_min_event", "rh_anom", "rh_max_overnight"),
    "heat group": ("temp_anom", "air_temp_encoded", "vpd_max_event"),
    "wind group": ("gust_event", "offshore_event", "wind"),
    "human group": ("road_m", "built", "pop_log", "tline_m"),
    "v3.10 candidate: drop the 5 over-fitted": ("humidity", "rh_min_event", "temp_anom", "gust_event", "road_m"),
}


FAMILIES = {  # F2 (pre-registered 2026-12-02 11:05 PST): v3.10's 27 inputs in 8 physical families, nearest road
    # dropped everywhere (as in v3.10); CIs Bonferroni-corrected across the 8 families (98.75 %, alpha 0.10 / 8)
    "wind": ("wind", "gust_event", "offshore_event"),
    "heat": ("air_temp_encoded", "temp_anom", "vpd_max_event"),
    "humidity": ("humidity", "rh_min_event", "rh_anom", "rh_max_overnight"),
    "fuel moisture and drought": ("fm100", "fm1000", "kbdi", "rain_7d", "soil", "wet_pct"),
    "vegetation": ("evi", "veg_anom", "tree_stress"),
    "terrain": ("elevation", "slope", "southness"),
    "people and infrastructure": ("built", "pop_log", "tline_m", "wildland"),
    "fire history": ("years_since_fire",),
}


def main_families(out, workers=3):
    _setup()
    dev = _D["dev"]
    base = ("road_m",)
    with Pool(workers) as pool:
        S = {k: v for k, v in pool.map(_score, [base] + [base + fam for fam in FAMILIES.values()])}
    y, w = dev["large_start"].values, T._population_weights(dev)
    ct = dev["control_type"].fillna("").values
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    designs = {"overall": np.ones(len(dev), bool), "which_day": (dev["fire"].values == 1) | (ct == "same_place_day")}
    alpha = 0.10 / len(FAMILIES)
    res = {"model": "v3.10 (v3.9 recipe minus road_m)", "correction": f"Bonferroni over {len(FAMILIES)} families, alpha {alpha:.4f}", "families": {}}
    for name, fam in FAMILIES.items():
        r = {k: _boot(S[base][m], S[base + fam][m], y[m], w[m], ev[m], alpha=alpha) for k, m in designs.items()}
        vs = [r[k]["verdict"] for k in designs]
        r["verdict"] = "over-fitted" if "over-fitted" in vs else "earns its weight" if "earns its weight" in vs else "not yet proven"
        r["members"] = list(fam)
        res["families"][name] = r
        print(name, r["overall"]["auroc_loss"], r["overall"]["ci90"], r["which_day"]["auroc_loss"], r["which_day"]["ci90"], r["verdict"], flush=True)
    json.dump(res, open(out, "w"), indent=1)


def main(out, workers=3, groups=False):
    _setup()
    dev, cols = _D["dev"], _D["cols"]
    variants = list(GROUPS.values()) if groups else cols
    with Pool(workers) as pool:
        S = {(k if isinstance(k, str) or k is None else tuple(k)): v for k, v in pool.map(_score, [None] + variants)}
    if groups:
        cols = [tuple(g) for g in GROUPS.values()]
    y, w = dev["large_start"].values, T._population_weights(dev)
    ct = dev["control_type"].fillna("").values
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    designs = {"overall": np.ones(len(dev), bool), "which_day": (dev["fire"].values == 1) | (ct == "same_place_day")}
    base = {k: round(float(auroc_w(y[m & ~np.isnan(S[None])], S[None][m & ~np.isnan(S[None])], w[m & ~np.isnan(S[None])])), 4)
            for k, m in designs.items()}
    res = {"model": "v3.9 (case-crossover recipe, V39g inputs)", "rows": int(len(dev)),
           "large_fires": int(y.sum()), "baseline_auroc": base, "inputs": {}}
    names = {tuple(g): n for n, g in GROUPS.items()}
    for c in cols:
        r = {k: _boot(S[None][m], S[c][m], y[m], w[m], ev[m]) for k, m in designs.items()}
        if isinstance(c, tuple):
            r["members"] = list(c)
            c = names[c]
        vs = [r[k]["verdict"] for k in designs]
        r["verdict"] = "over-fitted" if "over-fitted" in vs else "earns its weight" if "earns its weight" in vs else "not yet proven"
        if "members" not in r:
            r["parts"] = list(v39.PARTS.get(c, ("place", "day", "growth")))
        res["inputs"][c] = r
        print(c, r["overall"]["auroc_loss"], r["which_day"]["auroc_loss"], r["verdict"], flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=f"{B}/v39_weights.json")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--groups", action="store_true", help="twin groups + the v3.10 candidate instead of single inputs")
    ap.add_argument("--families", action="store_true", help="F2: 8 physical families, Bonferroni-corrected CIs")
    a = ap.parse_args()
    main_families(a.out, a.workers) if a.families else main(a.out, a.workers, a.groups)
