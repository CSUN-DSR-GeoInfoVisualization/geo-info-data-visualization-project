"""D15 (2026-11-29): why do the Burning Index and Fosberg tie FireScope on PR-AUC? PR-AUC is decided by
the very top of the ranking, so compare the extreme top on 20 years out-of-fold (v3.7 inputs).

For alarm levels 0.1 / 0.5 / 1 / 3 % (weighted, real-world mix): share of large fires caught, and the
large fires each index catches at its top that FireScope does not, with their median conditions vs the
fires FireScope does catch.

  OMP_NUM_THREADS=4 python -m ml.research.d15_top --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out d15_top.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

from ml import train_ab as T
from ml.input_weights_oof import _load
from ml.rfw_gap import _wq

LEVELS = (0.001, 0.005, 0.01, 0.03)
LOOK = ["fm100", "fm1000", "kbdi", "gust_event", "wind", "offshore_event", "rh_min_event", "vpd_max_event",
        "air_temp_encoded", "temp_anom", "elevation", "slope", "evi", "veg_anom", "wildland", "pop_log"]


def main(data, growth, weights_path, out):
    dev, b_dev = _load(data, growth, weights_path)
    p = np.full(len(dev), np.nan)
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values
        if dev.loc[te, "large_start"].sum() == 0:
            continue
        comb = T.fit_combined(dev[~te], b_dev[b_dev["_grp"] != grp])
        p[te] = comb.predict_proba(dev.loc[te, comb.cols].values, pi=T._row_pi(dev[te]))[:, 1]
    y, w = dev["large_start"].values, T._population_weights(dev)
    refs = T._refs(dev)
    res = {}
    for name in ("USFS Burning Index", "Fosberg FFWI"):
        sc = np.asarray(refs[name], float)
        m = ~np.isnan(sc) & ~np.isnan(p)
        yy, ww, pp, ss = y[m], w[m], p[m], sc[m]
        r = {"rows": int(m.sum()), "large_fires": int(yy.sum()),
             "pr_auc": {"FireScope": float(f"{average_precision_score(yy, pp, sample_weight=ww):.4g}"),
                        name: float(f"{average_precision_score(yy, ss, sample_weight=ww):.4g}")}, "levels": {}}
        for lv in LEVELS:
            fa, ra = pp >= _wq(pp, ww, 1 - lv), ss >= _wq(ss, ww, 1 - lv)
            cap = lambda a: round(float(ww[a & (yy == 1)].sum() / ww[yy == 1].sum()), 4)
            prec = lambda a: float(f"{ww[a & (yy == 1)].sum() / max(ww[a].sum(), 1e-12):.4g}")
            r["levels"][f"{lv:.1%}"] = {"FireScope_caught": cap(fa), f"{name}_caught": cap(ra),
                                       "FireScope_precision": prec(fa), f"{name}_precision": prec(ra),
                                       "fires_only_index_catches": int(((ra & ~fa) & (yy == 1)).sum()),
                                       "fires_only_FireScope_catches": int(((fa & ~ra) & (yy == 1)).sum())}
        fa, ra = pp >= _wq(pp, ww, 0.99), ss >= _wq(ss, ww, 0.99)
        sub = dev[m]
        missed, caught = (ra & ~fa) & (yy == 1), fa & (yy == 1)
        r["at_1pct_conditions_median"] = {c: {"index_catches_FS_misses": round(float(np.nanmedian(pd.to_numeric(sub[c], errors="coerce")[missed])), 3) if missed.any() else None,
                                              "FS_catches": round(float(np.nanmedian(pd.to_numeric(sub[c], errors="coerce")[caught])), 3) if caught.any() else None}
                                          for c in LOOK if c in sub}
        res[name] = r
        print(name, json.dumps(r["pr_auc"]), json.dumps(r["levels"]), flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)
