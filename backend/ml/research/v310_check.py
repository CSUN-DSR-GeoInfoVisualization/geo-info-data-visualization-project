"""v3.10a (tie loop, 2026-12-01): v3.9 with the five inputs that over-fit (ml/v39_weights.py: humidity, rh_min_event,
temp_anom, gust_event, road_m; dropping them together gained OOF AUROC +0.013 overall / +0.018 which-day) removed
from the v3.9 half; the v3.7 half of the blend is unchanged in this first candidate.

Same evidence as the v3.9 release (ml/v39g_check.py): 20 years out of fold vs the seven official systems, plus
head-to-head vs v3.9's own out-of-fold predictions (v39g_oof.npz) on the same rows.
  OMP_NUM_THREADS=2 PYTHONPATH=. python -m ml.research.v310_check
"""
import json

import numpy as np
import pandas as pd

from ml import gates, train_ab as T, v39_weights as W
from ml.input_weights_oof import _load, _oof
from ml.measure_audit import HIGHER_BETTER, paired
from ml.v39g_check import PATHS, blend_oof

B = "/home/cohedo/firescope_backfill"
import os
DROP = os.environ.get("V310_DROP", "humidity,rh_min_event,temp_anom,gust_event,road_m").split(",")
TAG = os.environ.get("V310_TAG", "v310a")


def main():
    cols0, cst0 = list(T.COLS), list(T.CST)  # W._setup extends the shared lists to v3.9's 28 inputs
    W._setup()
    _, s = W._score(DROP)
    idx = W._D["dev"].index.values
    T.COLS[:], T.CST[:] = cols0, cst0  # the v3.7 half must see its own 24 inputs
    np.savez(f"{B}/{TAG}_recipe_scores.npz", with_=s, idx=idx)
    dev, _ = _load(*PATHS)
    assert (dev.index.values == idx).all(), "v3.10a scores do not line up with the v3.9 check rows"
    _, p37 = _oof(("v3.7 recipe", [], PATHS))
    p = blend_oof(dev, s, p37)
    y, g, w = dev["large_start"].values, dev["_grp"].values, T._population_weights(dev)
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    res = {"candidate": f"{TAG}: v3.9 minus " + ", ".join(DROP)}
    # head-to-head vs the live v3.9 (its own out-of-fold blend, same rows)
    z = np.load(f"{B}/v39g_oof.npz")
    assert (z["idx"] == dev.index.values).all()
    m = ~np.isnan(p) & ~np.isnan(z["p"])
    r = paired(p[m], z["p"][m], z["p"][m], y[m], w[m], n_boot=300, events=ev[m])
    res["vs v3.9"] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}
    print("vs v3.9:", res["vs v3.9"], flush=True)
    # vs the seven official systems (calibrated on the other folds, as in v39g_check)
    names = list(T._refs(dev)); cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values; tr_a = dev[~te]
        if tr_a["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        for n, v in gates.fit_reference_probs(T._refs(tr_a), tr_a["large_start"].values, T._refs(dev[te]), T._population_weights(tr_a)).items():
            cal[n][te] = v
    refs = T._refs(dev)
    for n in names:
        sc = np.asarray(refs[n], float); mm = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(cal[n])
        rr = paired(p[mm], sc[mm], cal[n][mm], y[mm], w[mm], n_boot=300, events=ev[mm])
        res[n] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in rr.items() if k in HIGHER_BETTER}
        print(n, {k: v[0] for k, v in res[n].items()}, flush=True)
    wins = sum(1 for n in names for v in res[n].values() if v[0] == "win")
    total = sum(len(res[n]) for n in names)
    res["summary"] = {"wins vs systems": wins, "of": total,
                      "losses to v3.9": [k for k, v in res["vs v3.9"].items() if v[0] == "loss"]}
    print(TAG, "vs systems:", wins, "of", total, "| losses to v3.9:", res["summary"]["losses to v3.9"], flush=True)
    json.dump(res, open(f"{B}/{TAG}_systems.json", "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
