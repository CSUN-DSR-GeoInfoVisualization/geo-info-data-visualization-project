"""D29 (2026-11-29): place x day. The live recipe ranks places; the day-control candidate ranks days but
costs place ranking whenever it is mixed in (D25b, D28). Separate them:
  d(x)        = logit p_cand(x) - normal(cell, month)      (how unusual this day is FOR THIS PLACE)
  logit p(x)  = logit p_live(x) + beta * d(x)
normal(cell, month) = mean logit p_cand over no-fire rows in that 0.25-degree cell and calendar month from
the OTHER 5-year groups only (falls back to region x month below 5 rows), so d averages ~0 per place and
cannot reorder places on average. Uses the 20-year out-of-fold predictions from D27; beta chosen on them;
both designs judged against the live recipe with paired 90 % intervals.

  PYTHONPATH=. python -m ml.research.d29_place_day --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --oof d27_oof.npz --out d29.json
"""
import argparse
import json

import numpy as np
import pandas as pd

from ml import gates, live_features as L, train_ab as T
from ml.absolute_risk import _logit
from ml.research.d19_candidate import _met
from ml.input_weights_oof import _load

BETAS = (0.0, 0.25, 0.5, 0.75, 1.0, 1.5)
MIN_ROWS = 5


def day_term(dev, lc):
    """lc - its place normal, the normal built only from no-fire rows of other 5-year groups."""
    cell = [L.cell_of(a, b) for a, b in zip(dev["lat"], dev["lon"])]
    df = pd.DataFrame({"cell": [f"{c[0]:.2f},{c[1]:.2f}" for c in cell], "month": dev["acq_date"].str[5:7].values,
                       "region": gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values),
                       "grp": dev["_grp"].values, "ctl": dev["fire"].values == 0, "lc": lc})
    d = np.full(len(df), np.nan)
    for g in df["grp"].unique():
        tr = df[(df["grp"] != g) & df["ctl"] & ~np.isnan(df["lc"])]
        cm = tr.groupby(["cell", "month"])["lc"].agg(["mean", "size"])
        rm = tr.groupby(["region", "month"])["lc"].mean()
        te = df["grp"] == g
        sub = df[te]
        key = list(zip(sub["cell"], sub["month"]))
        mean = cm["mean"].reindex(key).values
        size = cm["size"].reindex(key).fillna(0).values
        fb = rm.reindex(list(zip(sub["region"], sub["month"]))).values
        norm = np.where(size >= MIN_ROWS, mean, fb)
        d[te.values] = sub["lc"].values - norm
    return d


def main(v38, growth, weights_path, oof, out):
    dev, _ = _load(v38, growth, weights_path)
    z = np.load(oof)
    assert (z["idx"] == dev.index.values).all()
    pc, pl = z["cand"], z["live"]
    lc, ll = _logit(np.clip(pc, 1e-12, 1 - 1e-12)), _logit(np.clip(pl, 1e-12, 1 - 1e-12))
    dt = day_term(dev, np.where(np.isnan(pc), np.nan, lc))
    ok = ~np.isnan(pc) & ~np.isnan(pl) & ~np.isnan(dt)
    dayc = dev["control_type"].fillna("").eq("same_place_day").values
    designs = {"all rows": ok, "established design": ok & ~dayc}
    W = {k: T._population_weights(dev[m]) for k, m in designs.items()}
    res = {"rows with a day term": int(ok.sum()), "day term mean on no-fire rows": round(float(np.nanmean(dt[ok & (dev["fire"].values == 0)])), 3)}
    for beta in BETAS:
        pb = 1 / (1 + np.exp(-(ll + beta * np.nan_to_num(dt))))
        r = {}
        for k, m in designs.items():
            y, w = dev["large_start"].values[m], W[k]
            b = float(np.average(y, weights=w))
            r[k] = {kk: float(f"{v:.4g}") for kk, v in _met(pb[m], y, w, b).items()}
            if beta:
                rng = np.random.default_rng(0); fi, ci = np.where(y == 1)[0], np.where(y == 0)[0]
                D = {kk: [] for kk in r[k]}
                for _ in range(300):
                    i = np.r_[rng.choice(fi, len(fi)), rng.choice(ci, len(ci))]
                    m1, m0 = _met(pb[m][i], y[i], w[i], b), _met(pl[m][i], y[i], w[i], b)
                    for kk in D:
                        D[kk].append(m1[kk] - m0[kk])
                r[k]["verdict vs live"] = {kk: ("win" if np.percentile(v, 5) > 0 else "loss" if np.percentile(v, 95) < 0 else "tie")
                                           for kk, v in D.items()}
        res[f"beta={beta}"] = r
        print(beta, json.dumps(r), flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v38", "--growth", "--weights", "--oof", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.v38, a.growth, a.weights, a.oof, a.out)
