"""V39 step 5 (2026-11-29): choose the candidate's calibration on 20 years out of fold only (gate-hygiene
rule, findings §13o), never on the locked tests. Candidate = live inputs + wind near people, trained with the
same-place-day controls (merged_v38). Options:
  pooled     the candidate's own probabilities
  qmap       quantile-mapped onto the live recipe's probabilities, the map for each 5-year group fitted on
             the OTHER groups only
Judged by Brier skill per 5-year group and overall, against the live recipe on the same rows.

  OMP_NUM_THREADS=4 python -m ml.research.v39_calibration --data merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --cand d21_oof.npz --out v39_calibration.json
"""
import argparse
import json

import numpy as np

from ml import train_ab as T
from ml.research.d17_cal import quantile_map
from ml.input_weights_oof import _load


def _bss(p, y, w):
    b = float(np.average(y, weights=w))
    return 1 - np.average((p - y) ** 2, weights=w) / (b * (1 - b))


def main(data, growth, weights_path, cand, out):
    dev, b_dev = _load(data, growth, weights_path)          # live inputs (wind_people not needed for the live recipe)
    z = np.load(cand)
    assert (z["idx"] == dev.index.values).all(), "candidate OOF rows differ"
    pc = z["p"]
    pl = np.full(len(dev), np.nan)
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values
        if dev.loc[te, "large_start"].sum() == 0:
            continue
        c = T.fit_combined(dev[~te], b_dev[b_dev["_grp"] != grp])
        pl[te] = c.predict_proba(dev.loc[te, c.cols].values, pi=T._row_pi(dev[te]))[:, 1]
    y, w, g = dev["large_start"].values, T._population_weights(dev), dev["_grp"].values
    ok = ~np.isnan(pc) & ~np.isnan(pl)
    pq = np.full(len(dev), np.nan)
    for grp in np.unique(g[ok]):
        tr, te = ok & (g != grp), ok & (g == grp)
        pq[te] = quantile_map(pc[tr], pl[tr], w[tr])(pc[te])
    res = {"by 5-year group": {}}
    for grp in np.unique(g[ok]):
        m = ok & (g == grp)
        if y[m].sum() == 0:
            continue
        yrs = dev.loc[m, "acq_date"].str[:4].astype(int)
        res["by 5-year group"][f"{yrs.min()}-{yrs.max()}"] = {k: float(f"{_bss(p[m], y[m], w[m]):.4g}") for k, p in
                                                             (("live recipe", pl), ("pooled", pc), ("qmap", pq))}
    res["overall"] = {k: float(f"{_bss(p[ok], y[ok], w[ok]):.4g}") for k, p in (("live recipe", pl), ("pooled", pc), ("qmap", pq))}
    for k in ("pooled", "qmap"):
        res[f"{k}: groups beating the live recipe"] = sum(v[k] > v["live recipe"] for v in res["by 5-year group"].values())
    print(json.dumps(res, indent=1), flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--cand", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.cand, a.out)
