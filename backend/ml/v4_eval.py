"""v4.0 autoresearch EVALUATOR, FROZEN (Karpathy's prepare.py role; the loop never edits this file).

It owns the data, the folds and the score; the candidate (ml/v4_candidate.py, the one file the loop edits) only
provides fit(dev_train, growth_train) -> model with .predict(rows) -> probability. The candidate never sees a held-out
fold's labels.

Folds (fixed 2026-12-02 before any experiment):
  AUDIT = 5-year block 402 (2008-2014): never trained on or scored during the search; `--audit` scores it ONCE.
  SEARCH = every other development block (400, 401, 403, 404, 405), out of fold.
  Fresh confirmation (v4.0 finish line) = live shadow scoring on labelled tile-days, outside this file.
Score (same rules as the gate ratchet): ranking on all rows; probability (Brier, log loss) at the real tile-day rate
(ml/measure_audit.head_to_head). KEEP = no loss and at least one win vs the current best; ties -> keep only if simpler.

  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.v4_eval --tag dev.2 --desc "what changed"
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.v4_eval --audit --tag final   # once, at the end
"""
import argparse
import importlib
import json
import os
import time

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from ml import gates, train_ab as T  # noqa: E402
from ml.measure_audit import head_to_head, real_rate_weights, population_rows  # noqa: E402

D = "/home/cohedo/firescope_backfill/v4"
AUDIT = 402


def _ev(t):
    return t["acq_date"].astype(str).values + "|" + gates.region_of(t["lat"].values, pd.to_numeric(t["elevation"]).fillna(0).values)


def summary(p, dev):
    y, w, ct = dev["large_start"].values, T._population_weights(dev), dev["control_type"].fillna("").values
    ok = ~np.isnan(p)
    pop = population_rows(ct) & ok
    yrs = dev["acq_date"].astype(str).str[:4].astype(int).values
    wr = real_rate_weights(y[pop], w[pop], None, years=yrs[pop])  # lesson 27: per-year real rate
    q = np.clip(p, 1e-9, 1 - 1e-9)
    ll = -np.average(y[pop] * np.log(q[pop]) + (1 - y[pop]) * np.log(1 - q[pop]), weights=wr)
    return {"auroc": round(float(roc_auc_score(y[ok], p[ok], sample_weight=w[ok])), 5),
            "logloss_real_rate": round(float(ll), 6),
            "pred_obs_real_rate": round(float(np.average(p[pop], weights=wr) / np.average(y[pop], weights=wr)), 3)}


def main(tag, desc, module, audit=False):
    dev, b = pd.read_pickle(f"{D}/cache_dev.pkl"), pd.read_pickle(f"{D}/cache_growth.pkl")
    cand = importlib.import_module(module)
    t0 = time.time()
    if audit:  # train on every search block, score the audit block once
        tr, te = dev["_grp"] != AUDIT, dev["_grp"] == AUDIT
        model = cand.fit(dev[tr].copy(), b[b["_grp"] != AUDIT].copy())
        p = np.full(len(dev), np.nan); p[te.values] = model.predict(dev[te].copy())
        rows = te.values
    else:
        p = np.full(len(dev), np.nan)
        for g in sorted(set(dev["_grp"].unique()) - {AUDIT}):
            tr = (dev["_grp"] != g) & (dev["_grp"] != AUDIT); te = dev["_grp"] == g
            model = cand.fit(dev[tr].copy(), b[(b["_grp"] != g) & (b["_grp"] != AUDIT)].copy())
            p[te.values] = model.predict(dev[te].copy())
            print(f"  fold {g}: {int(te.sum())} rows scored", flush=True)
        rows = (dev["_grp"] != AUDIT).values
    sub = dev[rows]
    s = summary(p[rows], sub)
    best_f = f"{D}/{'audit_' if audit else ''}best.npz"
    verdict, status = {}, "baseline"
    if os.path.exists(best_f):
        bp = np.load(best_f)["p"]
        r = head_to_head(p[rows], bp[rows], sub["large_start"].values, T._population_weights(sub),
                         sub["control_type"].fillna("").values, events=_ev(sub),
                         years=sub["acq_date"].astype(str).str[:4].astype(int).values)
        verdict = {k: v[0] for k, v in r.items()}
        losses, wins = [k for k, v in verdict.items() if v == "loss"], [k for k, v in verdict.items() if v == "win"]
        status = "discard" if losses else "keep" if wins else "tie"
    if status in ("baseline", "keep"):
        np.savez(best_f, p=p)
    np.savez(f"{D}/runs_{tag}.npz", p=p)
    line = "\t".join([time.strftime("%Y-%m-%d %H:%M"), tag, "audit" if audit else "search", str(s["auroc"]), str(s["logloss_real_rate"]),
                      str(s["pred_obs_real_rate"]), status, json.dumps(verdict), desc, f"{(time.time() - t0) / 60:.0f} min"])
    hdr = "when\ttag\tsplit\tauroc\tlogloss_real_rate\tpred_obs_real_rate\tstatus\tverdicts_vs_best\tdescription\tminutes\n"
    f = f"{D}/results.tsv"
    need_header = not os.path.exists(f)
    with open(f, "a") as o:
        if need_header:
            o.write(hdr)
        o.write(line + "\n")
    print("RESULT", tag, s, status, verdict, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True); ap.add_argument("--desc", default="")
    ap.add_argument("--candidate", default="ml.v4_candidate"); ap.add_argument("--audit", action="store_true")
    a = ap.parse_args()
    main(a.tag, a.desc, a.candidate, a.audit)
