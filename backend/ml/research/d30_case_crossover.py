"""D30 (2026-11-29): case-crossover start model. Same-place controls share their fire's location, so mixing
them with random-spot controls teaches the start model that place does not matter (D25b). Train each
comparison separately:
  place model  fires vs random-spot + same-season controls      (which place, on that day)
  day model    fires vs same-place controls (matched + day)     (same place: which day)
  score        logit(place) + beta * logit(day) + log(P_B)
First pass = ranking only (AUROC, PR-AUC, captures; a monotone score needs no calibration), 20 years out of
fold on merged_v38, both designs, against the live recipe's out-of-fold predictions from D27 (same rows).
Calibration follows only if ranking wins on both designs.

  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.d30_case_crossover --v38 merged_v38.csv --growth growth_merged.csv --weights event_weights_v0.json --oof d27_oof.npz --out d30.json
"""
import argparse
import json

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from ml import train_ab as T
from ml.absolute_risk import _logit
from ml.input_weights_oof import _load
from ml.rfw_gap import capture

BETAS = (0.0, 0.5, 1.0, 1.5)
PLACE_CTL = ("spatial", "same_season")
DAY_CTL = ("same_place", "same_place_day")


def _rank(p, y, w):
    return {"AUROC": roc_auc_score(y, p, sample_weight=w), "PR-AUC": average_precision_score(y, p, sample_weight=w),
            "cap10": capture(p, y, w, .10), "cap3": capture(p, y, w, .03)}


def main(v38, growth, weights_path, oof, out):
    dev, b_dev = _load(v38, growth, weights_path)
    z = np.load(oof)
    assert (z["idx"] == dev.index.values).all()
    pl = z["live"]
    ct = dev["control_type"].fillna("").values
    fire = dev["fire"].values == 1
    g = dev["_grp"].values
    lp, ld, lb = (np.full(len(dev), np.nan) for _ in range(3))
    for grp in sorted(np.unique(g)):
        te = g == grp
        if dev.loc[te, "large_start"].sum() == 0:
            continue
        tr = ~te
        mp, sp, cp = T._fit(dev[tr & (fire | np.isin(ct, PLACE_CTL))], "fire", T.COLS, T.CST)
        md, sd, cd = T._fit(dev[tr & (fire | np.isin(ct, DAY_CTL))], "fire", T.COLS, T.CST)
        mb, sb, cb = T._fit(b_dev[b_dev["_grp"] != grp], "large", T.COLS, T.CST)
        X = dev[te]
        clip = lambda p: np.clip(p, 1e-9, 1 - 1e-9)
        lp[te] = _logit(clip(mp.predict_proba(sp.transform(X[cp].values))[:, 1]))
        ld[te] = _logit(clip(md.predict_proba(sd.transform(X[cd].values))[:, 1]))
        lb[te] = np.log(clip(mb.predict_proba(sb.transform(X[cb].values))[:, 1]))
        print("group", grp, "done", flush=True)
    ok = ~np.isnan(lp) & ~np.isnan(pl)
    dayc = ct == "same_place_day"
    designs = {"all rows": ok, "established design": ok & ~dayc}
    W = {k: T._population_weights(dev[m]) for k, m in designs.items()}
    res = {}
    for beta in BETAS:
        s = lp + beta * ld + lb
        r = {}
        for k, m in designs.items():
            y, w = dev["large_start"].values[m], W[k]
            r[k] = {kk: float(f"{v:.4g}") for kk, v in _rank(s[m], y, w).items()}
            rng = np.random.default_rng(0); fi, ci = np.where(y == 1)[0], np.where(y == 0)[0]
            D = {kk: [] for kk in r[k]}
            for _ in range(300):
                i = np.r_[rng.choice(fi, len(fi)), rng.choice(ci, len(ci))]
                m1, m0 = _rank(s[m][i], y[i], w[i]), _rank(pl[m][i], y[i], w[i])
                for kk in D:
                    D[kk].append(m1[kk] - m0[kk])
            r[k]["verdict vs live"] = {kk: ("win" if np.percentile(v, 5) > 0 else "loss" if np.percentile(v, 95) < 0 else "tie")
                                       for kk, v in D.items()}
        res[f"beta={beta}"] = r
        print(beta, json.dumps(r), flush=True)
    res["live recipe"] = {k: {kk: float(f"{v:.4g}") for kk, v in _rank(pl[m], dev["large_start"].values[m], W[k]).items()}
                          for k, m in designs.items()}
    np.savez(out.replace(".json", "_oof.npz"), lp=lp, ld=ld, lb=lb, idx=dev.index.values)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--v38", "--growth", "--weights", "--oof", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.v38, a.growth, a.weights, a.oof, a.out)
