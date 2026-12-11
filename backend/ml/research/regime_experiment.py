"""Wind-regime sub-model experiment (Red Flag gap fix, 2026-11-29).

Regime = fall (Sep-Jan) with offshore push >= its development 75th percentile (the H2 definition in
ml.rfw_gap). Regime rows are scored by a combined A x B model trained on regime rows only; all other
rows by the normal model. Variants:
  R1: regime model WITHOUT heat inputs (cool, dry, windy fall days are not penalized for being cool)
  R2: regime model with every input
Scored on the locked test: AUROC, capture @10 % / 3 %, capture at Red Flag's own alarm rate, and
capture of wind-driven large fires.

  python -m ml.research.regime_experiment --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out regime.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ml import train_ab as T
from ml.input_weights import _score
from ml.rfw_gap import _wq, capture

HEAT = ["air_temp_encoded", "vpd_max_event", "temp_anom"]


def regime_mask(df, off_p75):
    month = df["acq_date"].str[5:7].astype(int).values
    return np.isin(month, [9, 10, 11, 12, 1]) & (pd.to_numeric(df["offshore_event"], errors="coerce").values >= off_p75)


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
    off_p75 = float(np.nanpercentile(dev["offshore_event"], 75))
    dev_r, test_r = regime_mask(dev, off_p75), regime_mask(test, off_p75)
    b_r = regime_mask(b_dev, off_p75)
    y, w = test["large_start"].values, T._population_weights(test)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    base = _score(dev, b_dev, test)
    res = {"regime_rows": {"dev": int(dev_r.sum()), "dev_large": int(dev.loc[dev_r, "large_start"].sum()),
                           "b_dev": int(b_r.sum()), "test": int(test_r.sum()), "test_large": int(y[test_r].sum())}}

    def report(name, p):
        res[name] = {"auroc": round(roc_auc_score(y, p, sample_weight=w), 4),
                     "cap10": round(capture(p, y, w, 0.10), 4), "cap3": round(capture(p, y, w, 0.03), 4),
                     "capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
                     "wind_driven_capture": round(capture(p, y, w, share, known & test_r), 4)}
        print(name, res[name], flush=True)
    report("baseline", base)
    for name, drop in (("R1 regime model without heat", HEAT), ("R2 regime model, all inputs", [])):
        p_reg = _score(dev[dev_r], b_dev[b_r], test[test_r], drop)
        p = base.copy()
        p[test_r] = p_reg
        report(name, p)
    rf_wd = float(w[known & test_r & (rfw == 1) & (y == 1)].sum() / max(w[known & test_r & (y == 1)].sum(), 1e-12))
    res["rfw"] = {"capture": round(float(w[known & (rfw == 1) & (y == 1)].sum() / w[known & (y == 1)].sum()), 4),
                  "wind_driven_capture": round(rf_wd, 4), "alarm_share": round(share, 4)}
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)


def within_regime(data, growth, weights_path):
    """Scale-free test: inside the regime only, does a regime-trained model rank large-fire starts
    better than the base model? (AUROC within regime rows; plus top-25 % capture within regime.)"""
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
    off_p75 = float(np.nanpercentile(dev["offshore_event"], 75))
    dev_r, test_r, b_r = regime_mask(dev, off_p75), regime_mask(test, off_p75), regime_mask(b_dev, off_p75)
    tr = test[test_r]
    y, w = tr["large_start"].values, T._population_weights(test)[test_r]
    rfw = pd.to_numeric(tr["bench_rfw"], errors="coerce").values
    out = {"regime_test_rows": int(len(tr)), "regime_test_large": int(y.sum())}
    scores = {"base model": _score(dev, b_dev, test)[test_r],
              "regime model, all inputs": _score(dev[dev_r], b_dev[b_r], tr),
              "regime model, no heat": _score(dev[dev_r], b_dev[b_r], tr, HEAT)}
    for c in ("gust_event", "offshore_event"):
        scores[f"{c} alone"] = pd.to_numeric(tr[c], errors="coerce").fillna(-1e9).values
    rng = np.random.default_rng(0)
    base_auc = roc_auc_score(y, scores["base model"], sample_weight=w)
    for name, s in scores.items():
        auc = roc_auc_score(y, s, sample_weight=w)
        diffs = []
        for _ in range(300):
            i = rng.integers(0, len(y), len(y))
            if len(np.unique(y[i])) == 2:
                diffs.append(roc_auc_score(y[i], s[i], sample_weight=w[i]) - roc_auc_score(y[i], scores["base model"][i], sample_weight=w[i]))
        out[name] = {"auroc_within_regime": round(auc, 4), "vs_base_ci90": [round(float(np.percentile(diffs, 5)), 4), round(float(np.percentile(diffs, 95)), 4)],
                     "capture_top25pct_within": round(capture(s, y, w, 0.25), 4)}
    known = ~np.isnan(rfw)
    out["NWS Red Flag (within regime)"] = {"auroc_within_regime": round(roc_auc_score(y[known], rfw[known], sample_weight=w[known]), 4),
                                           "warning_share": round(float(w[known & (rfw == 1)].sum() / w[known].sum()), 3)}
    print(json.dumps(out, indent=1))
    return out


def regime_calibration(data, growth, weights_path):
    """Fix the ALLOCATION of alarms between regimes: one extra calibration term (a learned intercept
    for the fall offshore-wind regime) on top of the base model, fitted on development rows only
    by weighted IRLS with the base-rate offset. Ranking within each regime is unchanged."""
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
    off_p75 = float(np.nanpercentile(dev["offshore_event"], 75))
    comb = T.fit_combined(dev, b_dev)
    from ml.absolute_risk import _logit
    def z(df):
        return _logit(comb.predict_proba(df[comb.cols].values, pi=T._row_pi(df))[:, 1])
    # dev scores are in-sample for B and cross-fit for A; good enough to fit ONE intercept term
    zd, rd = z(dev), regime_mask(dev, off_p75).astype(float)
    yd, wd = dev["large_start"].values, T._population_weights(dev)
    m = T.OffsetLogit().fit(rd, zd, yd, wd)  # logit p = a + b*regime + z
    zt, rt = z(test), regime_mask(test, off_p75).astype(float)
    p_base = 1 / (1 + np.exp(-zt))
    p_reg = m.predict(rt, zt)
    y, w = test["large_start"].values, T._population_weights(test)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    out = {"regime_term": round(m.b, 3), "intercept": round(m.a, 3)}
    for name, p in (("base", p_base), ("with regime term", p_reg)):
        out[name] = {"auroc": round(roc_auc_score(y, p, sample_weight=w), 4), "cap10": round(capture(p, y, w, 0.10), 4),
                     "cap3": round(capture(p, y, w, 0.03), 4), "capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
                     "wind_driven_capture": round(capture(p, y, w, share, known & (rt == 1)), 4),
                     "brier_skill": round(float(1 - np.average((p - y) ** 2, weights=w) / (np.average(y, weights=w) * (1 - np.average(y, weights=w)))), 6)}
    out["rfw"] = {"capture": round(float(w[known & (rfw == 1) & (y == 1)].sum() / w[known & (y == 1)].sum()), 4), "alarm_share": round(share, 4)}
    print(json.dumps(out, indent=1))
    return out
