"""Why do NWS Red Flag Warnings beat FireScope at their own alarm rate? (Ido 2026-11-29, CStack DEBUG)

Tests on the locked test (real-world weights), with per-row predictions of the combined model:
  H1 places vs days: how much of FireScope's top 2.5 % is explained by slow inputs (terrain, human,
     land cover) vs day-to-day weather; same score with weather inputs frozen to the tile's median.
  H2 wind-driven fires: capture for offshore-wind-season large fires vs the rest, FireScope vs RFW.
  H3 under-read extremes: large fires under a warning that FireScope ranks low; their gust/offshore.
  H4 forecast vs observed: re-score with event-day weather replaced by the DAY-BEFORE-only view
     (proxy: event features damped toward the tile median), to see if timing explains the gap.

  python -m ml.rfw_gap --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out rfw_gap.json
"""
import argparse
import json

import numpy as np
import pandas as pd

from ml import train_ab as T

DAILY = ["gust_event", "offshore_event", "rh_min_event", "vpd_max_event", "rain_7d", "wind", "humidity",
         "air_temp_encoded", "temp_anom", "rh_anom", "fm100", "fm1000", "kbdi", "soil", "veg_anom", "evi"]


def _wq(x, w, q):
    o = np.argsort(x)
    c = np.cumsum(w[o]) / w.sum()
    return x[o][min(np.searchsorted(c, q), len(x) - 1)]


def capture(p, y, w, share, mask=None):
    m = np.ones(len(y), bool) if mask is None else mask
    cut = _wq(p, w, 1 - share)
    hit = (p >= cut) & (y == 1) & m
    return float(w[hit].sum() / max(w[(y == 1) & m].sum(), 1e-12))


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
    dev, test, b_dev = a[~locked], a[locked].copy(), b[~b_locked]
    comb = T.fit_combined(dev, b_dev)
    cols = comb.cols
    y, w = test["large_start"].values, T._population_weights(test)
    pi = T._row_pi(test)
    p = comb.predict_proba(test[cols].values, pi=pi)[:, 1]
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    res = {"alarm_share": round(share, 4),
           "firescope_capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
           "rfw_capture": round(float(w[known & (rfw == 1) & (y == 1)].sum() / w[known & (y == 1)].sum()), 4)}

    # H1: freeze every day-to-day input at the tile-set median -> what is left is "place" ranking
    frozen = test[cols].copy()
    for c in [c for c in DAILY if c in cols]:
        frozen[c] = np.nanmedian(dev[c])
    p_place = comb.predict_proba(frozen.values, pi=pi)[:, 1]
    top = p >= _wq(p, w, 1 - share)
    res["H1"] = {"capture_place_only": round(capture(p_place, y, w, share, known), 4),
                 "top_alarm_overlap_with_place_only": round(float(((p_place >= _wq(p_place, w, 1 - share)) & top).sum() / max(top.sum(), 1)), 3),
                 "corr_full_vs_place_rank": round(float(pd.Series(p).rank().corr(pd.Series(p_place).rank())), 3)}

    # H2: wind-driven season = Sep-Jan with offshore push above its dev 75th percentile
    month = test["acq_date"].str[5:7].astype(int).values
    off = test["offshore_event"].values
    windy = np.isin(month, [9, 10, 11, 12, 1]) & (off >= np.nanpercentile(dev["offshore_event"], 75))
    res["H2"] = {}
    for name, m in (("wind-driven", windy), ("other", ~windy)):
        mm = m & known
        res["H2"][name] = {"large_fires_weight_share": round(float(w[mm & (y == 1)].sum() / w[known & (y == 1)].sum()), 3),
                           "firescope_capture": round(capture(p, y, w, share, mm), 4),
                           "rfw_capture": round(float(w[mm & (rfw == 1) & (y == 1)].sum() / max(w[mm & (y == 1)].sum(), 1e-12)), 4)}

    # H3: large fires under a warning that FireScope ranks below its alarm
    pct = np.array([(p < v).mean() * 100 for v in p])
    under = known & (rfw == 1) & (y == 1)
    missed = under & ~top
    res["H3"] = {"large_under_warning": int(under.sum()), "missed_by_firescope": int(missed.sum()),
                 "missed_median_pct": round(float(np.median(pct[missed])), 1) if missed.any() else None,
                 "missed_gust_ms": round(float(np.nanmedian(test["gust_event"].values[missed])), 2) if missed.any() else None,
                 "caught_gust_ms": round(float(np.nanmedian(test["gust_event"].values[under & top])), 2) if (under & top).any() else None,
                 "missed_offshore": round(float(np.nanmedian(off[missed])), 2) if missed.any() else None,
                 "all_controls_gust_ms": round(float(np.nanmedian(test["gust_event"].values[y == 0])), 2)}

    # H4: forecast-like view: halve each event-day anomaly toward the dev median (a forecaster's
    # day-ahead view is smoother than the observed extreme); if capture barely moves, timing is not the gap
    fc = test[cols].copy()
    for c in ["gust_event", "offshore_event", "rh_min_event", "vpd_max_event"]:
        if c in cols:
            med = np.nanmedian(dev[c])
            fc[c] = med + 0.5 * (fc[c] - med)
    p_fc = comb.predict_proba(fc.values, pi=pi)[:, 1]
    res["H4"] = {"capture_forecast_like": round(capture(p_fc, y, w, share, known), 4)}
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)


def station_gust_test(data, growth, weights_path, out):
    """H5 (2026-11-29): would better wind data close the Red Flag gap? Before chasing RAWS history
    (all sources need an account), test with what we have: airport (ASOS) measured gusts within
    25 km / 300 m on the locked test. (a) scale-free: does measured gust rank large fires better than
    our gridded gust? (b) swap: score with gust_event blended with the station gust as training does
    before 2015 (station weight from gust_fill_v0.json), and with the larger of the two."""
    import os
    from sklearn.metrics import roc_auc_score
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked].copy(), b[~b_locked]
    comb = T.fit_combined(dev, b_dev)
    cols, pi = comb.cols, T._row_pi(test)
    y, w = test["large_start"].values, T._population_weights(test)
    st = pd.to_numeric(test["asos_gust_event"], errors="coerce").values
    gr = pd.to_numeric(test["gust_event"], errors="coerce").values
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    month = test["acq_date"].str[5:7].astype(int).values
    windy = np.isin(month, [9, 10, 11, 12, 1]) & (test["offshore_event"].values >= np.nanpercentile(dev["offshore_event"], 75))
    S = ~np.isnan(st) & ~np.isnan(gr) & ~np.isnan(rfw)
    res = {"rows_with_station": int(S.sum()), "large_with_station": int(y[S].sum()),
           "large_windy_with_station": int(y[S & windy].sum())}

    def auc(m, s):
        return round(float(roc_auc_score(y[m], s[m], sample_weight=w[m])), 4) if len(np.unique(y[m])) == 2 else None
    for name, m in (("all station rows", S), ("wind-driven station rows", S & windy)):
        res[name] = {"gridded gust AUROC": auc(m, gr), "station gust AUROC": auc(m, st),
                     "max of both AUROC": auc(m, np.fmax(gr, st)),
                     "median gust large fires (gridded, station)": [round(float(np.nanmedian(gr[m & (y == 1)])), 2), round(float(np.nanmedian(st[m & (y == 1)])), 2)],
                     "median gust no-fire (gridded, station)": [round(float(np.nanmedian(gr[m & (y == 0)])), 2), round(float(np.nanmedian(st[m & (y == 0)])), 2)]}
    gf = json.load(open(os.path.join(os.path.dirname(__file__), "models", "gust_fill_v0.json")))
    ws = float(gf["sources"].get("asos_gust_event", 0.3))
    share = float(w[S & (rfw == 1)].sum() / w[S].sum())
    res["red_flag_alarm_share_on_station_rows"] = round(share, 4)
    res["red_flag_capture"] = round(float(w[S & (rfw == 1) & (y == 1)].sum() / w[S & (y == 1)].sum()), 4)
    res["red_flag_wind_driven_capture"] = round(float(w[S & windy & (rfw == 1) & (y == 1)].sum() / max(w[S & windy & (y == 1)].sum(), 1e-12)), 4)
    for name, gust in (("model, gridded gust (as today)", gr), (f"model, station blend (weight {ws})", (1 - ws) * gr + ws * st),
                       ("model, max of both", np.fmax(gr, st))):
        X = test[cols].copy()
        X["gust_event"] = np.where(S, gust, X["gust_event"])
        p = comb.predict_proba(X.values, pi=pi)[:, 1]
        pS, yS, wS = p[S], y[S], w[S]
        cut = _wq(pS, wS, 1 - share)
        cap = lambda mm: round(float(wS[(pS >= cut) & (yS == 1) & mm].sum() / max(wS[(yS == 1) & mm].sum(), 1e-12)), 4)
        res[name] = {"capture_at_rfw_rate": cap(np.ones(len(yS), bool)), "wind_driven_capture": cap(windy[S]),
                     "auroc_station_rows": round(float(roc_auc_score(yS, pS, sample_weight=wS)), 4)}
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))
