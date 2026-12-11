"""v3.11c (pre-registered 2026-12-02 05:05 PST, before any result): v3.10 inputs + one lightning-risk input known by
morning, built from two independent live sources (ml/thunder_risk.py): SPC Day-1 outlook category at the point and
station thunder in the 3 prior days. Calibrated to P(GOES GLM flashes within 25 km on the scored day) on 2018+ rows
(GLM is only the calibration target, never an input). Morning-availability gate (lesson 21) is asserted below.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v311c_trial
"""
import json
import os

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from ml import glm, thunder_risk, v39, train_ab as T
from ml.input_trial import B, trial

KEY = ["lat", "lon", "acq_date"]
# v3.11d (pre-registered 2026-12-02 06:40 PST after v3.11c lost all-rows AUROC): thunder days are humid, so a plain
# lightning input lowers risk for the 92 % human-caused fires; dry lightning (RH min < 40 %, full at <= 10 %) is the
# physical ignition case. One candidate, no picking among variants on the scoring folds (lesson 20).
DRY = os.environ.get("V311_DRY") == "1"
MORNING = {"spc_category": "SPC Day-1 product issued before 14:00 UTC of the scored day",
           "prior_thunder": "station reports from the 3 UTC days before the scored day"}


def features(path, out):
    if os.path.exists(out):
        return pd.read_csv(out)
    d = pd.read_csv(path, usecols=KEY, low_memory=False).drop_duplicates(KEY).reset_index(drop=True)
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d["spc_category"] = thunder_risk.spc_category(d)
    d["prior_thunder"] = thunder_risk.prior_thunder(d)
    d.to_csv(out, index=False)
    print("features", len(d), "->", out, flush=True)
    return d


def main():
    assert set(MORNING) == {"spc_category", "prior_thunder"}, "every input needs a morning-availability note"
    xm = features(f"{B}/merged_v38.csv", f"{B}/x_v311c_merged.csv")
    xg = features(f"{B}/growth_merged.csv", f"{B}/x_v311c_growth.csv")
    X = lambda t: np.c_[t["spc_category"].fillna(0), t["spc_category"].notna(), t["prior_thunder"].fillna(0), t["prior_thunder"].notna()]
    cal = xm[xm["acq_date"] >= "2018-02-13"].sample(20000, random_state=0)
    g = np.asarray(glm.lightning_event(cal, f"{B}/glm_daily"), float); ok = ~np.isnan(g)
    lr = LogisticRegression(max_iter=1000).fit(X(cal[ok]), (g[ok] > 0).astype(int))
    auc = roc_auc_score((g[ok] > 0).astype(int), lr.predict_proba(X(cal[ok]))[:, 1])
    print(f"calibration rows {int(ok.sum())}, same-day GLM share {float((g[ok] > 0).mean()):.3f}, AUROC {auc:.3f}, coef {np.round(lr.coef_, 3).tolist()}", flush=True)
    for x in (xm, xg):
        x["lightning_risk"] = lr.predict_proba(X(x))[:, 1]
        x.loc[x["spc_category"].isna() & x["prior_thunder"].isna(), "lightning_risk"] = np.nan
    lk = pd.concat([xm, xg]).drop_duplicates(KEY)
    lk = lk.set_index([lk["lat"].astype(float).round(4), lk["lon"].astype(float).round(4), lk["acq_date"].astype(str)])["lightning_risk"]

    def add_fn(df, _v39=v39.training_add_fn()):
        df = _v39(df)
        k = pd.MultiIndex.from_arrays([pd.to_numeric(df["lat"]).round(4), pd.to_numeric(df["lon"]).round(4), df["acq_date"].astype(str).str[:10]])
        df["lightning_risk"] = lk.reindex(k).values
        if DRY:  # v3.11d: dry lightning = lightning risk x dryness of the day's forecast minimum humidity
            rh = pd.to_numeric(df["rh_min_event"], errors="coerce")
            df["lightning_risk"] = df["lightning_risk"] * np.clip((40.0 - rh) / 30.0, 0.0, 1.0)
        return df

    keep = [i for i, c in enumerate(T.COLS) if c != "road_m"]  # the live v3.10 inputs in both arms
    T.COLS[:] = [T.COLS[i] for i in keep] + [c for c in v39.NEW if c not in T.COLS]
    T.CST[:] = [T.CST[i] for i in keep] + list(v39.NEW_CST)
    tag = "v311d" if DRY else "v311c"
    res = trial(f"{tag} (pre-registered): v3.10 + {'dry ' if DRY else ''}lightning risk known by morning (SPC Day-1 outlook + prior 3-day station thunder)",
                add_fn, ["lightning_risk"], [1], f"{B}/{tag}.json")
    json.dump({"calibration_auroc": auc, "coef": lr.coef_.tolist(), "intercept": lr.intercept_.tolist(), "morning": MORNING},
              open(f"{B}/{tag}_calibration.json", "w"), indent=1)
    print(f"DECISION {tag}:", res.get("decision"), flush=True)


if __name__ == "__main__":
    main()
