"""v4.0 06:00 vs NWS Red Flag, POOLED across windows (pre-registered 2026-12-05, before any pooled number was seen).

Why: each window alone is too small (2024-25: 110 fire events, bootstrap SE 4 points), so a real edge cannot show.
Rule: each window keeps its own frozen result from ml/research/v4_morning (same rows, same model, FireScope alarms at that
window's own Red Flag alarm share). Pooled catches = all windows' caught large fires / all their large fires
(population weights), for Red Flag and for FireScope. 90 % CI of the difference from an event-clustered paired
bootstrap: fire events (date x region) resampled within each window, controls resampled, every window's alarm cut
re-taken in each draw (as v4_morning). Verdict: win if the CI is above 0, loss if below, else tie.
  PYTHONPATH=. python -m ml.research.v4_morning_pooled --tag dev.11hrrr --windows "2021-23" "2024-25 HRRR"
"""
import argparse
import json

import numpy as np
import pandas as pd

from ml import gates
from ml.rfw_gap import _wq
from ml.v4_eval import D


def load(tag, name, dev):
    z = np.load(f"{D}/morning_{tag}_{name}.npz")
    rows = dev.loc[z["idx"]]
    region = gates.region_of(rows["lat"].astype(float).values, pd.to_numeric(rows["elevation"]).fillna(0).values)
    ev = pd.Series(list(zip(rows["acq_date"].astype(str).str[:10].values, region))).factorize()[0]
    k = z["k"]
    share = float(z["w"][k & (z["prior"] == 1)].sum() / z["w"][k].sum())
    return {"y": z["y"][k], "w": z["w"][k], "p": z["p_am"][k], "rf": z["prior"][k] == 1, "ev": ev[k], "share": share}


def caught(win, ii=None):
    """(FireScope caught weight, Red Flag caught weight, all fire weight) for one window, optionally resampled."""
    y, w, p, rf = (win[x] if ii is None else win[x][ii] for x in ("y", "w", "p", "rf"))
    cut = _wq(p, w, 1 - win["share"])
    f = y == 1
    return float(w[(p >= cut) & f].sum()), float(w[rf & f].sum()), float(w[f].sum())


def run(tag, names):
    dev = pd.read_pickle(f"{D}/cache_dev.pkl")
    wins = [load(tag, n, dev) for n in names]
    tot = np.array([caught(w) for w in wins]).sum(0)
    rng, diffs = np.random.default_rng(0), []
    for _ in range(1000):
        s = np.zeros(3)
        for w in wins:
            fires, ctl = np.flatnonzero(w["y"] == 1), np.flatnonzero(w["y"] == 0)
            groups = [fires[w["ev"][fires] == e] for e in np.unique(w["ev"][fires])]
            pick = np.concatenate([groups[j] for j in rng.integers(0, len(groups), len(groups))])
            s += caught(w, np.concatenate([pick, rng.choice(ctl, len(ctl))]))
        diffs.append((s[0] - s[1]) / s[2])
    lo, hi = float(np.percentile(diffs, 5)), float(np.percentile(diffs, 95))
    out = {"windows": names, "large fires": int(sum((w["y"] == 1).sum() for w in wins)),
           "fire events": int(sum(len(np.unique(w["ev"][w["y"] == 1])) for w in wins)),
           "Red Flag before 06:00 catches": round(tot[1] / tot[2], 4), "FireScope morning-time catches": round(tot[0] / tot[2], 4),
           "FireScope minus Red Flag, 90 % CI": [round(lo, 4), round(hi, 4)], "verdict": "win" if lo > 0 else "loss" if hi < 0 else "tie"}
    json.dump(out, open(f"{D}/morning_pooled_{tag}.json", "w"), indent=1)
    print("POOLED", json.dumps(out), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--tag", required=True); ap.add_argument("--windows", nargs="+", required=True)
    a = ap.parse_args(); run(a.tag, a.windows)
