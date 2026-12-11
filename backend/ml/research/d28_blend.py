"""D28 (2026-11-29): place x day. One model cannot hold both skills: the same-place-day controls teach
which day but cost which place (D25b). Blend the two 20-year out-of-fold predictions from D27:
  live recipe (no day controls: which place)   candidate (with day controls: which day)
  logit p = (1 - a) * logit(p_live) + a * logit(p_cand)
For each a: both designs (all rows; established design without day controls), against the live recipe,
paired bootstrap 90 % intervals. Chosen on out-of-fold data only; the locked tests get one look after.

  PYTHONPATH=. python -m ml.research.d28_blend --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --oof d27_oof.npz --out d28.json
"""
import argparse
import json

import numpy as np

from ml import train_ab as T
from ml.absolute_risk import _logit
from ml.research.d19_candidate import _met
from ml.input_weights_oof import _load

A = (0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0)


def _sig(z):
    return 1 / (1 + np.exp(-z))


def main(v38, growth, weights_path, oof, out):
    dev, _ = _load(v38, growth, weights_path)
    z = np.load(oof)
    assert (z["idx"] == dev.index.values).all()
    pc, pl = z["cand"], z["live"]
    ok = ~np.isnan(pc) & ~np.isnan(pl)
    dayc = dev["control_type"].fillna("").eq("same_place_day").values
    lc, ll = _logit(np.clip(pc, 1e-12, 1 - 1e-12)), _logit(np.clip(pl, 1e-12, 1 - 1e-12))
    designs = {"all rows": ok, "established design": ok & ~dayc}
    W = {k: T._population_weights(dev[m]) for k, m in designs.items()}
    res = {}
    for a in A:
        pb = _sig((1 - a) * ll + a * lc)
        r = {}
        for k, m in designs.items():
            y, w = dev["large_start"].values[m], W[k]
            b = float(np.average(y, weights=w))
            r[k] = {kk: float(f"{v:.4g}") for kk, v in _met(pb[m], y, w, b).items()}
            if a not in (0.0,):
                rng = np.random.default_rng(0); fi, ci = np.where(y == 1)[0], np.where(y == 0)[0]
                D = {kk: [] for kk in r[k]}
                for _ in range(300):
                    i = np.r_[rng.choice(fi, len(fi)), rng.choice(ci, len(ci))]
                    m1, m0 = _met(pb[m][i], y[i], w[i], b), _met(pl[m][i], y[i], w[i], b)
                    for kk in D:
                        D[kk].append(m1[kk] - m0[kk])
                r[k]["verdict vs live"] = {kk: ("win" if np.percentile(v, 5) > 0 else "loss" if np.percentile(v, 95) < 0 else "tie")
                                           for kk, v in D.items()}
        res[f"a={a}"] = r
        print(a, json.dumps(r), flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v38", "--growth", "--weights", "--oof", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.v38, a.growth, a.weights, a.oof, a.out)
