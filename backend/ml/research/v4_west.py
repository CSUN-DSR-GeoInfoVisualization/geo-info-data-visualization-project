"""v4.0 West pilot EVALUATOR, FROZEN (pre-registered 2026-12-05 08:50 PST, before any West row was scored).

Question (owner, Option A): does adding Oregon + Nevada rows to TRAINING make the California model better?
The live site stays California-only, so California rows are the only rows scored.

Rule: the same search folds as ml/v4_eval (5-year blocks 400, 401, 403, 404, 405; AUDIT 402 untouched). For California
fold g the candidate is fitted on California rows outside g and AUDIT PLUS West rows (cache_west_*.pkl, same inputs,
_grp = the fire's year // 5, as California) whose block is neither g nor AUDIT, so no held-out year's weather days reach training through the
West. Scored rows = California fold g only. Compared with the current best California-only predictions (best.npz,
same rows) by ml/measure_audit.head_to_head; KEEP = no loss and at least one win (as v4_eval). Logged in
results.tsv with split "west". The candidate file is unchanged: only the training rows differ.

  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v4_west --tag west.1 --desc "dev.22 + OR/NV training rows"
"""
import argparse
import importlib
import json
import os
import time

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import train_ab as T  # noqa: E402
from ml.measure_audit import head_to_head  # noqa: E402
from ml.v4_eval import AUDIT, D, _ev, summary  # noqa: E402


def main(tag, desc, module):
    dev, b = pd.read_pickle(f"{D}/cache_dev.pkl"), pd.read_pickle(f"{D}/cache_growth.pkl")
    wd, wb = pd.read_pickle(f"{D}/cache_west_dev.pkl"), pd.read_pickle(f"{D}/cache_west_growth.pkl")
    for t in (wd, wb):  # sanity check corrected 2026-12-05 20:15 before any West row was scored: train_ab blocks by the
        # FIRE's year (pair_year // 5; a 2004 control of a 2005 fire is block 401), as California (100 % match)
        assert (t["_grp"].values == T._pair_day(t).dt.year.values // 5).all(), "West blocks must be pair_year // 5"
    cand = importlib.import_module(module)
    if hasattr(cand, "with_night"):  # 2026-12-06: West rows' overnight thunder from their own state's stations only
        import ml.night_lightning as NL
        from ml.research.v4_west_cache import FOLDERS, state_of
        ca_dir = NL.NIGHT_DIR
        for t in (wd, wb):
            st = state_of(t)
            for s in ("or", "nv"):
                if (st == s).any():
                    NL.NIGHT_DIR = FOLDERS["night"][s]
                    cand.with_night(t[st == s])  # fills the candidate's memo; California rows fill later from ca_dir
        NL.NIGHT_DIR = ca_dir
    t0, p = time.time(), np.full(len(dev), np.nan)
    for g in sorted(set(dev["_grp"].unique()) - {AUDIT}):
        out = {g, AUDIT}
        # _west marks extra-region rows (added 2026-12-05 after west.1, before west.2): a candidate may keep its
        # California-population steps (rank references, level constants) on California rows; scoring is unchanged
        tr = pd.concat([dev[~dev["_grp"].isin(out)].assign(_west=0), wd[~wd["_grp"].isin(out)].assign(_west=1)], ignore_index=True)
        btr = pd.concat([b[~b["_grp"].isin(out)].assign(_west=0), wb[~wb["_grp"].isin(out)].assign(_west=1)], ignore_index=True)
        te = (dev["_grp"] == g).values
        p[te] = cand.fit(tr, btr).predict(dev[te].copy())
        print(f"  fold {g}: {int(te.sum())} CA rows scored | West training rows {int((~wd['_grp'].isin(out)).sum())}", flush=True)
    rows = (dev["_grp"] != AUDIT).values
    sub = dev[rows]
    s = summary(p[rows], sub)
    bp = np.load(f"{D}/best.npz")["p"]
    r = head_to_head(p[rows], bp[rows], sub["large_start"].values, T._population_weights(sub),
                     sub["control_type"].fillna("").values, events=_ev(sub),
                     years=sub["acq_date"].astype(str).str[:4].astype(int).values)
    verdict = {k: v[0] for k, v in r.items()}
    status = "discard" if "loss" in verdict.values() else "keep" if "win" in verdict.values() else "tie"
    np.savez(f"{D}/runs_{tag}.npz", p=p)  # never overwrites best.npz: promotion is a separate, logged step
    with open(f"{D}/results.tsv", "a") as o:
        o.write("\t".join([time.strftime("%Y-%m-%d %H:%M"), tag, "west", str(s["auroc"]), str(s["logloss_real_rate"]),
                           str(s["pred_obs_real_rate"]), status, json.dumps(verdict), desc, f"{(time.time() - t0) / 60:.0f} min"]) + "\n")
    print("RESULT", tag, s, status, verdict, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True); ap.add_argument("--desc", default="")
    ap.add_argument("--candidate", default="ml.v4_candidate")
    a = ap.parse_args()
    main(a.tag, a.desc, a.candidate)
