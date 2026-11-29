"""Measurement audit (2026-11-29, step D1): are FireScope's remaining scoreboard losses real?

For each official system, on the rows where it has a value, a paired bootstrap (fires and no-fire
rows resampled separately, real-world weights kept) of FireScope minus the system for AUROC,
PR-AUC, Brier skill and log loss. Verdict per measure: "win" / "loss" when the 90 % CI excludes 0,
otherwise "tie" (statistically undecided; never counted as a win).

PR-AUC check: at a base rate of a few in ten thousand, average precision can hinge on whether the
single highest-scored row is a fire; reported as PR-AUC with that row removed.

  python -m ml.measure_audit --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out audit.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score

from ml import gates
from ml import train_ab as T

HIGHER_BETTER = {"AUROC": True, "PR-AUC": True, "Brier skill": True, "log loss": False}


def _measures(score, prob, y, w):
    prob = np.clip(prob, 1e-6, 1 - 1e-6)
    base = np.average(y, weights=w)
    b = np.average((prob - y) ** 2, weights=w)
    return {"AUROC": roc_auc_score(y, score, sample_weight=w),
            "PR-AUC": average_precision_score(y, score, sample_weight=w),
            "Brier skill": 1 - b / (base * (1 - base)),
            "log loss": log_loss(y, prob, sample_weight=w, labels=[0, 1])}


def paired(p, sc, cal, y, w, n_boot=500, seed=0):
    rng = np.random.default_rng(seed)
    fires, ctl = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    fs, rf = _measures(p, p, y, w), _measures(sc, cal, y, w)
    diffs = {k: [] for k in HIGHER_BETTER}
    for _ in range(n_boot):
        i = np.concatenate([rng.choice(fires, len(fires)), rng.choice(ctl, len(ctl))])
        a, b = _measures(p[i], p[i], y[i], w[i]), _measures(sc[i], cal[i], y[i], w[i])
        for k in diffs:
            diffs[k].append(a[k] - b[k])
    out = {}
    for k, hb in HIGHER_BETTER.items():
        lo, hi = np.percentile(diffs[k], [5, 95])
        good_lo, good_hi = (lo, hi) if hb else (-hi, -lo)  # oriented so > 0 favours FireScope
        verdict = "win" if good_lo > 0 else "loss" if good_hi < 0 else "tie"
        out[k] = {"FireScope": float(f"{fs[k]:.4g}"), "system": float(f"{rf[k]:.4g}"),
                  "diff_ci90": [float(f"{lo:.3g}"), float(f"{hi:.3g}")], "verdict": verdict}
    return out


def pr_top_row(score, y, w):
    top = np.argmax(score)
    keep = np.ones(len(y), bool)
    keep[top] = False
    return {"top_row_is_fire": bool(y[top] == 1), "distinct_values": int(len(np.unique(score))),
            "pr_auc_without_top_row": float(f"{average_precision_score(y[keep], score[keep], sample_weight=w[keep]):.4g}")}


def main(data, growth, weights_path, out):
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    comb = T.fit_combined(dev, b_dev)
    p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
    y, w = test["large_start"].values, T._population_weights(test)
    refs = T._refs(test)
    rp = gates.fit_reference_probs(T._refs(dev), dev["large_start"].values, refs, T._population_weights(dev))
    res = {"rows": int(len(y)), "large_fires": int(y.sum()), "FireScope PR-AUC check": pr_top_row(p, y, w)}
    for name, sc in refs.items():
        sc = np.asarray(sc, float)
        cal = np.asarray(rp.get(name, np.full(len(sc), np.nan)), float)
        ok = ~np.isnan(sc) & ~np.isnan(cal)
        if ok.sum() < 200 or len(np.unique(y[ok])) < 2:
            continue
        r = paired(p[ok], sc[ok], cal[ok], y[ok], w[ok])
        r["PR-AUC check"] = pr_top_row(sc[ok], y[ok], w[ok])
        r["rows"] = int(ok.sum())
        res[name] = r
        print(name, {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER},
              r["PR-AUC check"], flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
