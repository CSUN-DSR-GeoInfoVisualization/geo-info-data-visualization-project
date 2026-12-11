"""LTG2 (2026-12-02): lightning for every year, then the input trial.

1. NEXRAD storm cells / hail / max VIL within 25 km on each row's UTC day (ml.research.nexrad.storm_event) for every training
   and growth row; cached to x_nexrad_{merged,growth}.csv (additive).
2. Calibrate on 2018+ rows, where GOES GLM exists: P(GLM flashes within 25 km > 0 | NEXRAD features), logistic.
   Evidence before this script: radar storm cells were present on 231 of 258 GLM lightning days (90 %), Spearman 0.61.
3. lightning_likelihood = that probability for EVERY row (one definition across all years: lesson 19).
4. ml.input_trial.trial: v3.9 recipe with vs without lightning_likelihood, 20 years out of fold.
Source rule: before 2018 radar is the only source until ERA5 lightning flash density is added (needs the owner's free
Copernicus account); this is a research trial, flagged before any promotion.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.ltg2_trial
"""
import json
import os

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from ml import glm, thunder, v39, train_ab as T

from ml.research import nexrad
from ml.input_trial import B, trial

KEY = ["lat", "lon", "acq_date"]


def features(path, out):
    if os.path.exists(out):
        x = pd.read_csv(out)
        if "station_thunder" not in x:  # cached before LTG3: add the station column (additive)
            x["station_thunder"] = thunder.station_thunder(x)
            x.to_csv(out, index=False)
        return x
    d = pd.read_csv(path, usecols=KEY, low_memory=False).drop_duplicates(KEY)
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    x = pd.concat([d.reset_index(drop=True), nexrad.storm_event(d.reset_index(drop=True))], axis=1)
    x["station_thunder"] = thunder.station_thunder(x)  # LTG3: second source, independent of radar
    x.to_csv(out, index=False)
    print("nexrad features", len(x), "->", out, flush=True)
    return x


def main():
    xm = features(f"{B}/merged_v38.csv", f"{B}/x_nexrad_merged.csv")
    xg = features(f"{B}/growth_merged.csv", f"{B}/x_nexrad_growth.csv")
    cal = xm[(xm["acq_date"] >= "2018-02-13") & xm["nexrad_cells"].notna()].sample(20000, random_state=0)
    g = np.asarray(glm.lightning_event(cal, f"{B}/glm_daily"), float)
    ok = ~np.isnan(g)
    # v3.11b: no hail index, it is not published live (live gate 2026-12-02); cells + VIL come live from AWS Level-3
    X = lambda t: np.c_[np.log1p(t["nexrad_cells"]), np.log1p(t["nexrad_vil_max"].fillna(0)),
                        t["station_thunder"].fillna(0), t["station_thunder"].notna()]  # LTG3: station share + known flag
    lr = LogisticRegression(max_iter=1000).fit(X(cal[ok]), (g[ok] > 0).astype(int))
    from sklearn.metrics import roc_auc_score
    auc = roc_auc_score((g[ok] > 0).astype(int), lr.predict_proba(X(cal[ok]))[:, 1])
    print(f"calibration rows {int(ok.sum())}, GLM lightning share {float((g[ok] > 0).mean()):.3f}, in-sample AUROC {auc:.3f}", flush=True)
    for x in (xm, xg):
        m = x["nexrad_cells"].notna()
        x["lightning_likelihood"] = np.nan
        x.loc[m, "lightning_likelihood"] = lr.predict_proba(X(x[m]))[:, 1]
    lk = pd.concat([xm, xg]).drop_duplicates(KEY).set_index(KEY)["lightning_likelihood"]

    def add_fn(df, _v39=v39.training_add_fn()):
        df = _v39(df)
        k = pd.MultiIndex.from_arrays([pd.to_numeric(df["lat"]).round(4), pd.to_numeric(df["lon"]).round(4), df["acq_date"].astype(str).str[:10]])
        ref = lk.copy(); ref.index = pd.MultiIndex.from_arrays([ref.index.get_level_values(0).astype(float).round(4),
                                                                ref.index.get_level_values(1).astype(float).round(4),
                                                                ref.index.get_level_values(2).astype(str)])
        df["lightning_likelihood"] = ref.reindex(k).values
        return df

    # baseline = the live v3.10 inputs (v3.7's 24 minus road_m, plus v3.9's four) in both arms; v3.9's part placement
    # is not reproduced by the harness, so both arms share the same simplification (a fair paired comparison)
    keep = [i for i, c in enumerate(T.COLS) if c != "road_m"]
    T.COLS[:] = [T.COLS[i] for i in keep] + [c for c in v39.NEW if c not in T.COLS]
    T.CST[:] = [T.CST[i] for i in keep] + list(v39.NEW_CST)
    res = trial("v3.11b candidate (pre-registered): v3.10 + lightning likelihood (NEXRAD cells + VIL, no hail, + station thunder, calibrated to GLM)",
                add_fn, ["lightning_likelihood"], [1], f"{B}/ltg3b.json")
    json.dump({"calibration_auroc": auc, "coef": lr.coef_.tolist(), "intercept": lr.intercept_.tolist()},
              open(f"{B}/ltg3b_calibration.json", "w"), indent=1)
    print("DECISION v3.11b:", res.get("decision"), flush=True)


if __name__ == "__main__":
    main()
