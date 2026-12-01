"""V39g (tie loop, 2026-12-01): fixed 50/50 blend of v3.9 (V39f recipe, its ranking mapped to v3.7's probability
level) and the live v3.7 recipe. Root cause it addresses: V39d/V39f over-predict the low-fire locked years on
same-place-day rows (2.5x vs v3.7's 1.96x) and lose Brier / log loss to v3.7 there; the blend has no loss to v3.7
on either locked test (weights fixed in advance, map fitted on development years).

This script: 20 years out of fold vs the seven official systems, every step fitted on the other folds only.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.v39g_check
"""
import json

import numpy as np
import pandas as pd

from ml import gates, train_ab as T
from ml.input_weights_oof import _load, _oof
from ml.measure_audit import HIGHER_BETTER, iso_keep_order, paired

B = "/home/cohedo/firescope_backfill"
PATHS = (f"{B}/merged_v38.csv", f"{B}/growth_merged.csv", f"{B}/event_weights_v0.json")


def blend_oof(dev, s39, p37):
    y, w, g = dev["large_start"].values, T._population_weights(dev), dev["_grp"].values
    out = np.full(len(dev), np.nan)
    ok = ~np.isnan(s39) & ~np.isnan(p37)
    for grp in np.unique(g[ok]):
        tr, te = ok & (g != grp), ok & (g == grp)
        q = np.searchsorted(np.sort(s39[tr]), s39[te]) / tr.sum()       # rank within the training folds
        p39q = np.quantile(np.sort(p37[tr]), np.clip(q, 0, 1))          # v3.7's probability at that rank
        p39q = p39q * (1 + 1e-6 / (1 + np.exp(-s39[te])))               # keep v3.9's order
        out[te] = 0.5 * p39q + 0.5 * p37[te]
    return out


def main():
    dev, _ = _load(*PATHS)
    z = np.load(f"{B}/v39f_recipe_scores.npz")
    assert (z["idx"] == dev.index.values).all()
    _, p37 = _oof(("v3.7 recipe", [], PATHS))
    p = blend_oof(dev, z["with_"], p37)
    np.savez(f"{B}/v39g_oof.npz", p=p, p37=p37, idx=dev.index.values)
    y, g, w = dev["large_start"].values, dev["_grp"].values, T._population_weights(dev)
    names = list(T._refs(dev)); cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values; tr_a = dev[~te]
        if tr_a["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        for n, v in gates.fit_reference_probs(T._refs(tr_a), tr_a["large_start"].values, T._refs(dev[te]), T._population_weights(tr_a)).items():
            cal[n][te] = v
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    refs, res = T._refs(dev), {}
    for n in names:
        sc = np.asarray(refs[n], float); m = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(cal[n])
        r = paired(p[m], sc[m], cal[n][m], y[m], w[m], n_boot=300, events=ev[m]); res[n] = r
        print(n, {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}, flush=True)
    wins = sum(1 for r in res.values() for k, v in r.items() if k in HIGHER_BETTER and v["verdict"] == "win")
    total = sum(1 for r in res.values() for k in r if k in HIGHER_BETTER)
    res["summary"] = {"wins": wins, "of": total}
    print("V39g vs systems:", wins, "of", total, flush=True)
    json.dump(res, open(f"{B}/v39g_systems.json", "w"), indent=1)


if __name__ == "__main__":
    main()
