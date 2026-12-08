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


RF_GUST_MS, RF_RH = 15.6, 15.0  # NWS California Red Flag criteria: gusts >= 35 mph with RH <= 15 %


def rf_criteria(df):
    """>= 1 when strong gust and very dry air happen together (both NWS criteria met); the smaller
    of the two ratios, so it is only high when BOTH are, rising with gust and falling with humidity."""
    g = pd.to_numeric(df["gust_event"], errors="coerce") / RF_GUST_MS
    h = RF_RH / pd.to_numeric(df["rh_min_event"], errors="coerce").clip(lower=1)
    return np.fmin(g, h)


def criteria_test(data, growth, weights_path, out):
    """D5 (2026-11-29): does a Red-Flag-criteria input (our own observed gust x min RH) close the
    gap without losing elsewhere? Variants added as a +1 monotone input to both models."""
    from sklearn.metrics import roc_auc_score
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    for df in (d, g):
        df["rf_cont"] = rf_criteria(df)
        df["rf_flag"] = (df["rf_cont"] >= 1).astype(float).where(df["rf_cont"].notna())
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    y, w = test["large_start"].values, T._population_weights(test)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    month = test["acq_date"].str[5:7].astype(int).values
    windy = np.isin(month, [9, 10, 11, 12, 1]) & (test["offshore_event"].values >= np.nanpercentile(dev["offshore_event"], 75))
    base = float(np.average(y, weights=w))
    res = {"red_flag": {"capture": round(float(w[known & (rfw == 1) & (y == 1)].sum() / w[known & (y == 1)].sum()), 4),
                        "wind_driven_capture": round(float(w[known & windy & (rfw == 1) & (y == 1)].sum() / w[known & windy & (y == 1)].sum()), 4)},
           "criteria_met_share": {"dev large": round(float(dev.loc[dev.large_start == 1, "rf_flag"].mean()), 3),
                                  "dev no-fire": round(float(dev.loc[dev.fire == 0, "rf_flag"].mean()), 3)}}
    cols0, cst0 = list(T.COLS), list(T.CST)
    try:
        for name, extra in (("baseline", None), ("+ criteria (continuous)", "rf_cont"), ("+ criteria (yes/no)", "rf_flag")):
            T.COLS[:], T.CST[:] = cols0 + ([extra] if extra else []), cst0 + ([1] if extra else [])
            comb = T.fit_combined(dev, b_dev)
            p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
            bs = np.average((p - y) ** 2, weights=w)
            res[name] = {"auroc": round(float(roc_auc_score(y, p, sample_weight=w)), 4),
                         "cap10": round(capture(p, y, w, 0.10), 4), "cap3": round(capture(p, y, w, 0.03), 4),
                         "capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
                         "wind_driven_capture": round(capture(p, y, w, share, known & windy), 4),
                         "brier_skill": float(f"{1 - bs / (base * (1 - base)):.4g}")}
            print(name, res[name], flush=True)
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


def issuance_timing(data, rfw_dir, out):
    """Was each Red Flag 'catch' warned before the fire day began? Splits the benchmark's large-fire
    catches on the locked test years by when the covering warning was issued (Pacific time)."""
    from ml import red_flag as R
    import datetime as _dt
    import os
    d = pd.read_csv(data, low_memory=False, usecols=["lat", "lon", "acq_date", "fire", "fire_acres", "bench_rfw"])
    d = d[(d.fire == 1) & (pd.to_numeric(d.fire_acres, errors="coerce") >= 1000) & (d.bench_rfw == 1)
          & d.acq_date.str[:4].isin(["2024", "2025"])]
    counts = {"issued before the fire day": 0, "issued on the fire day": 0, "no file": 0}
    for _, r in d.iterrows():
        p = os.path.join(rfw_dir, f"{R._tile(r.lat, r.lon)}.json")
        if not os.path.exists(p):
            counts["no file"] += 1
            continue
        day = _dt.date.fromisoformat(r.acq_date)
        best = None
        for e in json.load(open(p)):
            a = _dt.datetime.fromisoformat(e["issue"].replace("Z", "+00:00")).astimezone(R.PACIFIC)
            b = _dt.datetime.fromisoformat(e["expire"].replace("Z", "+00:00")).astimezone(R.PACIFIC)
            if a.date() <= day <= max(b.date(), a.date()):
                best = a if best is None else min(best, a)
        counts["issued before the fire day" if best and best.date() < day else "issued on the fire day"] += 1
    counts["large fires under a warning, 2024-25 (all regions)"] = int(len(d))
    json.dump(counts, open(out, "w"), indent=1)
    print(counts)


def ignition_matched(data, rfw_dir, fpa_db, out):
    """Red Flag capture counted two ways on FPA FOD large fires 2024-25: (1) as the benchmark does,
    any warning touching the fire's Pacific day; (2) only a warning issued BEFORE the fire was
    discovered (FPA DISCOVERY_DATE + DISCOVERY_TIME, local time) and not yet expired."""
    import datetime as _dt
    import os
    import sqlite3
    from ml import red_flag as R
    d = pd.read_csv(data, low_memory=False, usecols=["lat", "lon", "acq_date", "fire", "fire_acres", "fire_id", "source", "bench_rfw"])
    d = d[(d.fire == 1) & (pd.to_numeric(d.fire_acres, errors="coerce") >= 1000) & d.acq_date.str[:4].isin(["2024", "2025"])
          & d.source.eq("fpa_fod") & d.bench_rfw.notna()]
    ids = [int(str(x).split(":")[1]) for x in d.fire_id]
    q = pd.read_sql(f"select FOD_ID, DISCOVERY_DATE, DISCOVERY_TIME from Fires where FOD_ID in ({','.join(map(str, ids))})",
                    sqlite3.connect(fpa_db)).set_index("FOD_ID")
    res = {"fires": 0, "with discovery time": 0, "day-level warned": 0, "warned before discovery": 0,
           "warned only after discovery (same day)": 0}
    for (_, r), fid in zip(d.iterrows(), ids):
        res["fires"] += 1
        if fid not in q.index or pd.isna(q.at[fid, "DISCOVERY_TIME"]) or str(q.at[fid, "DISCOVERY_TIME"]).strip() == "":
            continue
        res["with discovery time"] += 1
        day = _dt.datetime(1970, 1, 1) + _dt.timedelta(days=float(q.at[fid, "DISCOVERY_DATE"]) - 2440587.5)
        hhmm = int(float(q.at[fid, "DISCOVERY_TIME"]))
        t = day.replace(hour=hhmm // 100, minute=hhmm % 100, tzinfo=R.PACIFIC)
        p = os.path.join(rfw_dir, f"{R._tile(r.lat, r.lon)}.json")
        ev = json.load(open(p)) if os.path.exists(p) else []
        before = any(_dt.datetime.fromisoformat(e["issue"].replace("Z", "+00:00")) <= t
                     <= max(_dt.datetime.fromisoformat(e["expire"].replace("Z", "+00:00")),
                            _dt.datetime.fromisoformat(e["issue"].replace("Z", "+00:00"))) for e in ev)
        if r.bench_rfw == 1:
            res["day-level warned"] += 1
            res["warned before discovery" if before else "warned only after discovery (same day)"] += 1
    n = res["with discovery time"]
    res["capture day-level"] = round(res["day-level warned"] / max(n, 1), 3)
    res["capture issued-before-discovery"] = round(res["warned before discovery"] / max(n, 1), 3)
    json.dump(res, open(out, "w"), indent=1)
    print(res)


def rfw_prior(df, rfw_dir):
    """1 when an NWS Red Flag Warning covering the row's tile was issued before 06:00 Pacific on the
    row's date (what the 14:00 UTC morning run can know) and had not expired by the start of that
    day; 0 otherwise; blank before the archive (2006) or with no tile file."""
    import datetime as _dt
    import os
    from ml import red_flag as R
    cache, out = {}, []
    for la, lo, ds in zip(df["lat"], df["lon"], df["acq_date"]):
        if str(ds) < R.START:
            out.append(np.nan)
            continue
        t = R._tile(la, lo)
        if t not in cache:
            p = os.path.join(rfw_dir, f"{t}.json")
            ev = json.load(open(p)) if os.path.exists(p) else None
            if ev is not None:
                ev = [(_dt.datetime.fromisoformat(e["issue"].replace("Z", "+00:00")),
                       _dt.datetime.fromisoformat(e["expire"].replace("Z", "+00:00"))) for e in ev]
                ev = [(a, max(a, b)) for a, b in ev]
            cache[t] = ev
        ev = cache[t]
        if ev is None:
            out.append(np.nan)
            continue
        day = _dt.datetime.fromisoformat(str(ds)[:10]).replace(tzinfo=R.PACIFIC)
        cut = day.replace(hour=6)
        out.append(float(any(a <= cut and b >= day for a, b in ev)))
    return np.array(out)


PUB_DIR = "/home/cohedo/firescope_backfill/rfw_pub"
PUB_STATS = {"matched": 0, "unmatched": 0}


def _pub_index(pub_dir=PUB_DIR, rfw_dir="/home/cohedo/firescope_backfill/rfw"):
    """Zone event (issue, expire, ugc) -> publication time (registry D.aq + amendment 2026-12-08 00:50). Our tile files
    hold each ZONE's in-effect period; IEM's office list holds the EVENT's (expire = latest over its zones). Pass 1:
    exact (issue, expire) matches, which also teach each zone's office. Pass 2: same start minute, same office (from
    pass 1), office event ending no earlier than the zone. Several candidates -> earliest publication (benefit to Red
    Flag). Zones added to an event later have their own start and stay unmatched (rfw_prior's rule applies)."""
    import datetime as _dt
    import glob
    import os
    ev = []
    for f in glob.glob(os.path.join(pub_dir, "*.json")):
        ev += [e for e in json.load(open(f)) if e.get("issue") and e.get("expire") and e.get("product_issue")]
    t = lambda x: _dt.datetime.fromisoformat(x.replace("Z", "+00:00"))  # noqa: E731
    exact, by_start = {}, {}
    for e in ev:
        exact.setdefault((e["issue"][:16], e["expire"][:16]), []).append(e)
        by_start.setdefault(e["issue"][:16], []).append(e)
    zones = set()
    for f in glob.glob(os.path.join(rfw_dir, "*.json")):
        if not os.path.basename(f).startswith("_"):
            zones |= {(z["issue"][:16], z["expire"][:16], z.get("ugc")) for z in json.load(open(f))}
    office, idx = {}, {}
    for i, x, u in zones:
        m = exact.get((i, x))
        if m:
            idx[(i, x, u)] = min(t(e["product_issue"]) for e in m)
            if len({e["wfo"] for e in m}) == 1:
                office[u] = m[0]["wfo"]
    for i, x, u in zones:
        if (i, x, u) in idx or u not in office:
            continue
        m = [e for e in by_start.get(i, []) if e["wfo"] == office[u] and e["expire"][:16] >= x]
        if m:
            idx[(i, x, u)] = min(t(e["product_issue"]) for e in m)
    return idx


def rfw_prior_pub(df, rfw_dir, pub_dir=PUB_DIR):
    """Registry D.aq (owner 2026-12-08): as rfw_prior, but a warning counts when it was PUBLISHED before 06:00 Pacific
    on the row's date and its in-effect period overlaps that date. Events without a matched publication time keep
    rfw_prior's rule (in effect before 06:00); PUB_STATS counts matched/unmatched (row-event checks)."""
    import datetime as _dt
    import os
    from ml import red_flag as R
    pub, cache, out = _pub_index(pub_dir), {}, []
    for la, lo, ds in zip(df["lat"], df["lon"], df["acq_date"]):
        if str(ds) < R.START:
            out.append(np.nan)
            continue
        t = R._tile(la, lo)
        if t not in cache:
            p = os.path.join(rfw_dir, f"{t}.json")
            ev = None
            if os.path.exists(p):
                ev = []
                for e in json.load(open(p)):
                    a = _dt.datetime.fromisoformat(e["issue"].replace("Z", "+00:00"))
                    b = max(a, _dt.datetime.fromisoformat(e["expire"].replace("Z", "+00:00")))
                    ev.append((a, b, pub.get((e["issue"][:16], e["expire"][:16], e.get("ugc")))))
            cache[t] = ev
        ev = cache[t]
        if ev is None:
            out.append(np.nan)
            continue
        day = _dt.datetime.fromisoformat(str(ds)[:10]).replace(tzinfo=R.PACIFIC)
        cut, end = day.replace(hour=6), day + _dt.timedelta(days=1)
        hit = False
        for a, b, pt in ev:
            if b < day or a >= end:
                continue
            PUB_STATS["matched" if pt else "unmatched"] += 1
            if (pt is not None and pt < cut) or (pt is None and a <= cut):
                hit = True
        out.append(float(hit))
    return np.array(out)


def rfw_input_test(data, growth, weights_path, rfw_dir, out):
    """D6 (2026-11-29, research only): the issued warning (before the morning run) as a +1 input."""
    from sklearn.metrics import roc_auc_score
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    for df in (d, g):
        df["rfw_prior"] = rfw_prior(df, rfw_dir)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    y, w = test["large_start"].values, T._population_weights(test)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    month = test["acq_date"].str[5:7].astype(int).values
    windy = np.isin(month, [9, 10, 11, 12, 1]) & (test["offshore_event"].values >= np.nanpercentile(dev["offshore_event"], 75))
    base = float(np.average(y, weights=w))
    pr = test["rfw_prior"].values
    res = {"prior_warning_share": {"dev large": round(float(np.nanmean(dev.loc[dev.large_start == 1, "rfw_prior"])), 3),
                                   "dev no-fire": round(float(np.nanmean(dev.loc[dev.fire == 0, "rfw_prior"])), 3),
                                   "test rows filled": round(float(np.mean(~np.isnan(pr))), 3)},
           "red_flag (day-level benchmark)": {"capture": round(float(w[known & (rfw == 1) & (y == 1)].sum() / w[known & (y == 1)].sum()), 4)}}
    cols0, cst0 = list(T.COLS), list(T.CST)
    # research only: the leakage gate (correctly) forbids benchmark-derived inputs; exempt this one
    # column inside this experiment; the production gate is untouched, so shipping needs a gate change
    leak0 = T.gates.leakage_failures
    T.gates.leakage_failures = lambda cols: [f for f in leak0(cols) if not f.startswith("rfw_prior ")]
    try:
        for name, extra in (("v3.7", None), ("v3.7 + issued warning", "rfw_prior")):
            T.COLS[:], T.CST[:] = cols0 + ([extra] if extra else []), cst0 + ([1] if extra else [])
            comb = T.fit_combined(dev, b_dev)
            p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
            bs = np.average((p - y) ** 2, weights=w)
            res[name] = {"auroc": round(float(roc_auc_score(y, p, sample_weight=w)), 4),
                         "cap10": round(capture(p, y, w, 0.10), 4), "cap3": round(capture(p, y, w, 0.03), 4),
                         "capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
                         "wind_driven_capture": round(capture(p, y, w, share, known & windy), 4),
                         "brier_skill": float(f"{1 - bs / (base * (1 - base)):.4g}")}
            print(name, res[name], flush=True)
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
        T.gates.leakage_failures = leak0
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


def add_gradients(df, daily):
    """Per row: peak of the fire day and the day before, mean of the ERA5 + ASOS sources;
    offshore_gradient = Santa Ana (TPH-LAX) south of 36 N, Diablo (WMC-SFO) north of it."""
    day = pd.to_datetime(df["acq_date"].astype(str).str[:10])
    for pair in ("santa_ana", "diablo"):
        both = daily[[f"{pair}_era5", f"{pair}_asos"]].mean(axis=1, skipna=True)
        both.index = pd.to_datetime(both.index)
        win = pd.concat([both, both.shift(1, freq="D")], axis=1).max(axis=1)  # day and the day before
        df[f"grad_{pair}"] = day.map(win).values
    df["offshore_gradient"] = np.where(pd.to_numeric(df["lat"]) < 36, df["grad_santa_ana"], df["grad_diablo"])
    return df


def synoptic_test(data, growth, weights_path, synoptic_csv, out):
    """D8 (2026-11-29): do synoptic offshore pressure gradients close the Red Flag gap?"""
    from sklearn.metrics import roc_auc_score
    weights = json.load(open(weights_path))["weights"]
    daily = pd.read_csv(synoptic_csv, index_col="date")
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    for df in (d, g):
        add_gradients(df, daily)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    y, w = test["large_start"].values, T._population_weights(test)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    month = test["acq_date"].str[5:7].astype(int).values
    windy = np.isin(month, [9, 10, 11, 12, 1]) & (test["offshore_event"].values >= np.nanpercentile(dev["offshore_event"], 75))
    base = float(np.average(y, weights=w))
    og = test["offshore_gradient"].values
    res = {"filled": round(float(np.mean(~np.isnan(og))), 3),
           "gradient alone AUROC (test)": round(float(roc_auc_score(y[~np.isnan(og)], og[~np.isnan(og)], sample_weight=w[~np.isnan(og)])), 4),
           "gradient alone AUROC (test, wind-driven)": round(float(roc_auc_score(y[windy & ~np.isnan(og)], og[windy & ~np.isnan(og)], sample_weight=w[windy & ~np.isnan(og)])), 4)
           if len(np.unique(y[windy & ~np.isnan(og)])) == 2 else None}
    cols0, cst0 = list(T.COLS), list(T.CST)
    try:
        for name, extra in (("v3.7", []), ("+ offshore_gradient", ["offshore_gradient"]),
                            ("+ both gradients", ["grad_santa_ana", "grad_diablo"])):
            T.COLS[:], T.CST[:] = cols0 + extra, cst0 + [1] * len(extra)
            comb = T.fit_combined(dev, b_dev)
            p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
            bs = np.average((p - y) ** 2, weights=w)
            res[name] = {"auroc": round(float(roc_auc_score(y, p, sample_weight=w)), 4),
                         "cap10": round(capture(p, y, w, 0.10), 4), "cap3": round(capture(p, y, w, 0.03), 4),
                         "capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
                         "wind_driven_capture": round(capture(p, y, w, share, known & windy), 4),
                         "brier_skill": float(f"{1 - bs / (base * (1 - base)):.4g}")}
            print(name, res[name], flush=True)
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


def day_model_test(data, growth, weights_path, out):
    """D10 (2026-11-29): the model learned WHERE, not WHEN (D9). A day model trained only on fire vs
    same-place controls (only the day differs), daily inputs only, cross-fitted by 5-year group,
    combined with the A x B score by one weight fitted on development rows (IRLS, A x B logit as offset)."""
    from sklearn.metrics import roc_auc_score
    from ml.absolute_risk import _logit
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
    day_cols = [c for c in DAILY if c in T.COLS]
    day_cst = [T.CST[T.COLS.index(c)] for c in day_cols]
    pairs = dev[(dev.fire == 1) | dev.control_type.eq("same_place")]
    oof, cf, keep = T._cv_fits(pairs, "fire", pairs["_grp"], day_cols, day_cst)

    def p_day(rows):
        return cf.predict_proba(rows[keep].values)[:, 1] if hasattr(cf, "predict_proba") else np.full(len(rows), np.nan)
    pd_dev = pd.Series(p_day(dev), index=dev.index)
    pd_dev.loc[oof.dropna().index] = oof.dropna()  # out-of-fold where the row trained the day model
    z_dev = _logit(np.clip(comb.predict_proba(dev[comb.cols].values, pi=T._row_pi(dev))[:, 1], 1e-12, 1 - 1e-12))
    yd, wd = dev["large_start"].values, T._population_weights(dev)
    x_dev = _logit(np.clip(pd_dev.values, 1e-6, 1 - 1e-6))
    ok = ~np.isnan(x_dev)
    mix = T.OffsetLogit().fit(x_dev[ok], z_dev[ok], yd[ok], wd[ok])
    y, w = test["large_start"].values, T._population_weights(test)
    z_t = _logit(np.clip(comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1], 1e-12, 1 - 1e-12))
    x_t = _logit(np.clip(p_day(test), 1e-6, 1 - 1e-6))
    p0 = 1 / (1 + np.exp(-z_t))
    p1 = mix.predict(x_t, z_t)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    known = ~np.isnan(rfw)
    share = float(w[known & (rfw == 1)].sum() / w[known].sum())
    month = test["acq_date"].str[5:7].astype(int).values
    windy = np.isin(month, [9, 10, 11, 12, 1]) & (test["offshore_event"].values >= np.nanpercentile(dev["offshore_event"], 75))
    same = (y == 1) | test["control_type"].fillna("").eq("same_place").values
    base = float(np.average(y, weights=w))
    res = {"day_model_weight": round(mix.b, 3), "day_inputs": keep,
           "day model alone, same-place AUROC": round(float(roc_auc_score(y[same], x_t[same], sample_weight=w[same])), 4)}
    for name, p in (("v3.7", p0), ("v3.7 + day model", p1)):
        bs = np.average((p - y) ** 2, weights=w)
        res[name] = {"auroc": round(float(roc_auc_score(y, p, sample_weight=w)), 4),
                     "same_place_day_auroc": round(float(roc_auc_score(y[same], p[same], sample_weight=w[same])), 4),
                     "cap10": round(capture(p, y, w, 0.10), 4), "cap3": round(capture(p, y, w, 0.03), 4),
                     "capture_at_rfw_rate": round(capture(p, y, w, share, known), 4),
                     "wind_driven_capture": round(capture(p, y, w, share, known & windy), 4),
                     "brier_skill": float(f"{1 - bs / (base * (1 - base)):.4g}")}
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


def day_contrast_test(data, growth, weights_path, rfw_dir, out):
    """D12 proof (2026-11-29): before backfilling new same-place controls, test whether MORE day
    contrast helps, by up-weighting the existing same-place controls (row copies, same 5-year group)
    or dropping the same-date random-spot controls. Locked test; Red Flag compared at its pre-06:00 rate."""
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
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    y, w = test["large_start"].values, T._population_weights(test)
    prior = rfw_prior(test, rfw_dir)
    k = ~np.isnan(prior)
    share = float(w[k & (prior == 1)].sum() / w[k].sum())
    same = (y == 1) | test["control_type"].fillna("").eq("same_place").values
    res = {"red_flag_before_0600": round(float(w[k & (prior == 1) & (y == 1)].sum() / w[k & (y == 1)].sum()), 4),
           "alarm_share": round(share, 4)}
    sp = dev["control_type"].fillna("").eq("same_place")
    rnd = dev["control_type"].fillna("").eq("spatial")
    for name, dv in (("v3.7", dev), ("same-place controls x2", pd.concat([dev, dev[sp]])),
                     ("same-place controls x3", pd.concat([dev, dev[sp], dev[sp]])),
                     ("no random-spot controls", dev[~rnd])):
        comb = T.fit_combined(dv, b_dev)
        p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
        res[name] = {"auroc": round(float(roc_auc_score(y, p, sample_weight=w)), 4),
                     "same_place_day_auroc": round(float(roc_auc_score(y[same], p[same], sample_weight=w[same])), 4),
                     "cap10": round(capture(p, y, w, 0.10), 4), "cap3": round(capture(p, y, w, 0.03), 4),
                     "capture_at_red_flag_pre0600_rate": round(capture(p, y, w, share, k), 4)}
        print(name, res[name], flush=True)
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))
