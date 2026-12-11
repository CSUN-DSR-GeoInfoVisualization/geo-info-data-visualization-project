"""D27 (2026-11-29): does the v3.9 candidate (live 24 inputs + same-place-day controls) beat the live v3.7
recipe? Answered on 20 years out of fold, never the locked tests. For each 5-year group: the candidate is
trained on merged_v38 without it, the live recipe on merged_v37 without it; both score the same held-out
rows. Reported on all rows (incl. day controls, like the day-control locked test) and on the established
design (no day controls), with paired bootstrap 90 % intervals.

  OMP_NUM_THREADS=4 python -m ml.research.d27_vs_live --v37 merged_v37.csv --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --out d27.json
"""
import argparse
import json

import numpy as np

from ml import train_ab as T
from ml.research.d19_candidate import _met
from ml.input_weights_oof import _load


def main(v37, v38, growth, weights_path, out):
    dev7, b7 = _load(v37, growth, weights_path)
    dev8, b8 = _load(v38, growth, weights_path)
    g8 = dev8["_grp"].values
    pc, pl = np.full(len(dev8), np.nan), np.full(len(dev8), np.nan)
    for grp in sorted(np.unique(g8)):
        te = g8 == grp
        if dev8.loc[te, "large_start"].sum() == 0:
            continue
        cand = T.fit_combined(dev8[~te], b8[b8["_grp"] != grp])
        live = T.fit_combined(dev7[dev7["_grp"] != grp], b7[b7["_grp"] != grp])
        X, pi = dev8.loc[te], T._row_pi(dev8[te])
        pc[te] = cand.predict_proba(X[cand.cols].values, pi=pi)[:, 1]
        pl[te] = live.predict_proba(X[live.cols].values, pi=pi)[:, 1]
        print("group", grp, "done", flush=True)
    ok = ~np.isnan(pc) & ~np.isnan(pl)
    np.savez(out.replace(".json", "_oof.npz"), cand=pc, live=pl, idx=dev8.index.values)  # for D28 blends
    dayc = dev8["control_type"].fillna("").eq("same_place_day").values
    res = {}
    for name, sel in (("all rows (incl. day controls)", ok), ("established design (no day controls)", ok & ~dayc)):
        d = dev8[sel]
        y, w = d["large_start"].values, T._population_weights(d)
        b = float(np.average(y, weights=w))
        a_, c_ = pc[sel], pl[sel]
        r = {"rows": int(sel.sum()), "large fires": int(y.sum()),
             "candidate": {k: float(f"{v:.4g}") for k, v in _met(a_, y, w, b).items()},
             "live recipe": {k: float(f"{v:.4g}") for k, v in _met(c_, y, w, b).items()}}
        rng = np.random.default_rng(0); fi, ci = np.where(y == 1)[0], np.where(y == 0)[0]
        D = {k: [] for k in r["candidate"]}
        for _ in range(500):
            i = np.r_[rng.choice(fi, len(fi)), rng.choice(ci, len(ci))]
            m1, m0 = _met(a_[i], y[i], w[i], b), _met(c_[i], y[i], w[i], b)
            for k in D:
                D[k].append(m1[k] - m0[k])
        r["candidate - live, 90% CI"] = {k: [float(f"{q:.3g}") for q in np.percentile(v, [5, 95])] for k, v in D.items()}
        r["verdict"] = {k: ("win" if lo > 0 else "loss" if hi < 0 else "tie") for k, (lo, hi) in r["candidate - live, 90% CI"].items()}
        res[name] = r
        print(name, json.dumps(r), flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v37", "--v38", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.v37, a.v38, a.growth, a.weights, a.out)
