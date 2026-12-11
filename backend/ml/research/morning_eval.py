"""Morning-time comparison with NWS Red Flag Warnings (D11; Ido 2026-11-29: option 1).

"Beating Red Flag" is judged on what each side knew before 06:00 Pacific on the fire day:
  - Red Flag: warnings issued before 06:00 (ml.rfw_gap.rfw_prior).
  - FireScope: the fire-day event inputs (peak gust, offshore push, lowest humidity, peak drying power)
    are rebuilt from day-ahead information only: the day before from the latest run (previous_day0,
    near-analysis) and the fire day from the forecast issued 24 h earlier (previous_day1), both from
    the Open-Meteo Previous Runs API (archived from Jan 2024 = the locked-test years), mapped onto the
    training scale by the live forecast correction (ml/models/forecast_correction_v0.json).
Known limit: slow inputs (fuel moisture, 7-day means, rain_7d) still include the fire day itself;
they move little within a day, but the bias favours FireScope and is reported with the result.

  python -m ml.research.morning_eval fetch --data merged_v37.csv --cache morning_cache
  python -m ml.research.morning_eval score --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json \
      --cache morning_cache --rfw rfw --out morning_eval.json
"""
import argparse
import datetime as dt
import json
import math
import os
import time

import numpy as np
import pandas as pd
import requests

API = "https://previous-runs-api.open-meteo.com/v1/forecast"
VARS = ("wind_gusts_10m", "wind_speed_10m", "wind_direction_10m", "relative_humidity_2m", "temperature_2m")


def _key(cell, day):
    return f"{cell[0]:.2f}_{cell[1]:.2f}_{day}"


def fetch(data, cache, years=("2024", "2025"), model=None, max_calls=None):
    """One request per 0.25-degree cell x fire date, cached on disk. Default: the locked-test years with
    the default model. D23: earlier years need a model archived that far back (GFS from 2021-03, JMA
    from 2018) and a cache of their own, so forecasts from different models never mix."""
    from ml import live_features as L
    os.makedirs(cache, exist_ok=True)
    d = pd.read_csv(data, low_memory=False, usecols=["lat", "lon", "acq_date"])
    d = d[d.acq_date.str[:4].isin(list(years))]
    todo = sorted({(L.cell_of(la, lo), ds) for la, lo, ds in zip(d.lat, d.lon, d.acq_date)})
    todo = [(c, ds) for c, ds in todo if not os.path.exists(os.path.join(cache, _key(c, ds) + ".json"))]
    if max_calls:  # stay under the free tier's 10,000 calls/day per IP (2026-11-30: hit it at ~10,400)
        todo = todo[:max_calls]
    print(f"{len(todo)} cell-days to fetch", flush=True)
    hourly = ",".join([v for v in VARS] + [f"{v}_previous_day1" for v in VARS])
    for i, (c, ds) in enumerate(todo):
        day = dt.date.fromisoformat(ds)
        js = None
        for attempt in range(5):
            try:
                from data.open_meteo import prepare  # paid key: customer host + ledger (free tier: unchanged)
                r = requests.get(*prepare(API, {"latitude": c[0], "longitude": c[1], "hourly": hourly,
                                                "start_date": str(day - dt.timedelta(days=1)), "end_date": ds,
                                                "timezone": "America/Los_Angeles", "wind_speed_unit": "ms",
                                                **({"models": model} if model else {})}, "ingest"), timeout=60)
            except requests.RequestException as e:  # read timeouts happen; one must not end the whole job
                print(f"retry {i} {c} {ds}: {type(e).__name__}", flush=True)
                time.sleep(10 * (attempt + 1))
                continue
            if r.status_code == 429 and "Daily" in r.text:  # daily quota gone: retrying only burns skips
                raise SystemExit(f"STOPPED at {i}: daily Open-Meteo limit reached; rerun after 00:00 UTC (16:00 PST) to resume")
            if r.status_code == 429:  # the archive endpoint weighs these calls more: back off, and say so
                print(f"429 at {i}: {r.text[:120]}", flush=True)
                time.sleep(60 * (attempt + 1))
                continue
            if r.ok:
                js = r.json()
                break
            print(f"HTTP {r.status_code} at {i} {c} {ds}", flush=True)
            time.sleep(10 * (attempt + 1))
        if js is None:
            print(f"SKIPPED {c} {ds} after 5 attempts", flush=True)
            continue
        json.dump(js, open(os.path.join(cache, _key(c, ds) + ".json"), "w"))
        time.sleep(1.0)  # 1/s: 4/s hit 429 after 11 calls on the Previous Runs endpoint (2026-11-29)
        if i % 200 == 0:
            print(i, flush=True)


def _vpd(t, rh):
    es = 0.6108 * math.exp(17.27 * t / (t + 237.3))
    return es * (1 - rh / 100)


def morning_events(js, fire_day):
    """Event inputs from day-ahead information: day before = previous_day0, fire day = previous_day1."""
    from routes.ml_ingest import OFFSHORE_FROM_DEG
    h = js.get("hourly", {})
    gust, off, rh, vpd = [], [], [], []
    for i, t in enumerate(h.get("time", [])):
        suffix = "_previous_day1" if t[:10] == fire_day else ""
        g = h.get("wind_gusts_10m" + suffix, [None])[i]
        s = h.get("wind_speed_10m" + suffix, [None])[i]
        dr = h.get("wind_direction_10m" + suffix, [None])[i]
        r = h.get("relative_humidity_2m" + suffix, [None])[i]
        tc = h.get("temperature_2m" + suffix, [None])[i]
        if g is None:
            g = s  # D23: JMA archives no gusts; peak wind speed stands in, mapped by its own fitted correction
        if g is not None:
            gust.append(g)
        if s is not None and dr is not None:
            off.append(s * math.cos(math.radians(dr - OFFSHORE_FROM_DEG)))
        if r is not None:
            rh.append(r)
            if tc is not None:
                vpd.append(_vpd(tc, r))
    return {"era5_gust_event": max(gust, default=None), "era5_offshore_event": max(off, default=None),
            "era5_rh_min_event": min(rh, default=None), "era5_vpd_max_event": max(vpd, default=None)}


def fit_correction(data, cache, years, out):
    """Forecast -> ERA5 linear map per region (the v0 format) for one model's cache, from the rows' own
    ERA5 event values (inputs only, no fire labels)."""
    from ml import gates, live_features as L
    d = pd.read_csv(data, low_memory=False)
    d = d[d.acq_date.str[:4].isin(list(years))]
    region = gates.region_of(d["lat"].values, pd.to_numeric(d["elevation"], errors="coerce").fillna(0).values)
    rows = []
    for (la, lo, ds), r in zip(zip(d.lat, d.lon, d.acq_date), region):
        f = os.path.join(cache, _key(L.cell_of(la, lo), ds) + ".json")
        if os.path.exists(f):
            rows.append((r, morning_events(json.load(open(f)), ds)))
    keys = ("era5_gust_event", "era5_offshore_event", "era5_rh_min_event", "era5_vpd_max_event")
    have = d.assign(_r=region)[[os.path.exists(os.path.join(cache, _key(L.cell_of(a, b), s) + ".json"))
                                for a, b, s in zip(d.lat, d.lon, d.acq_date)]]
    res = {"method": f"forecast_to_era5_v0 ({os.path.basename(os.path.normpath(cache))})", "pairs": len(rows), "corrections": {}}
    for k in keys:
        fx = np.array([v.get(k) if v.get(k) is not None else np.nan for _, v in rows], float)
        ex = pd.to_numeric(have[k], errors="coerce").values
        rg = have["_r"].values
        ok = ~np.isnan(fx) & ~np.isnan(ex)
        if ok.sum() < 30:
            continue
        slope, icpt = np.polyfit(fx[ok], ex[ok], 1)
        c = {"all": [round(float(slope), 4), round(float(icpt), 4)], "n": int(ok.sum()),
             "mae_before": round(float(np.mean(np.abs(fx[ok] - ex[ok]))), 3),
             "mae_after": round(float(np.mean(np.abs(slope * fx[ok] + icpt - ex[ok]))), 3)}
        for r in np.unique(rg[ok]):
            m = ok & (rg == r)
            if m.sum() >= 30:
                c[r] = [round(float(x), 4) for x in np.polyfit(fx[m], ex[m], 1)]
        res["corrections"][k] = c
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


def score(data, growth, weights_path, cache, rfw_dir, out, years=None, correction=None):
    from sklearn.metrics import roc_auc_score
    from ml import gates, live_features as L, train_ab as T
    from ml.rfw_gap import rfw_prior, capture, _wq
    weights = json.load(open(weights_path))["weights"]
    corr = json.load(open(correction or os.path.join(os.path.dirname(os.path.dirname(__file__)), "models", "forecast_correction_v0.json")))
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked].copy(), b[~b_locked]
    if years:  # D23: development years, scored out of fold (model trained without their 5-year groups)
        test = dev[dev["acq_date"].str[:4].isin(list(years))].copy()
        held = set(test["_grp"].unique())
        dev, b_dev = dev[~dev["_grp"].isin(held)], b_dev[~b_dev["_grp"].isin(held)]
    comb = T.fit_combined(dev, b_dev)
    y, w = test["large_start"].values, T._population_weights(test)
    p_eod = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
    # morning-time event inputs
    region = gates.region_of(test["lat"].values, pd.to_numeric(test["elevation"]).fillna(0).values)
    morning = test.copy()
    have = np.zeros(len(test), bool)
    rhx = np.full(len(test), np.nan)  # D46 morning version: highest RH 00:00-06:00 on the fire day (known by 06:00)
    for i, (la, lo, ds, r) in enumerate(zip(test.lat, test.lon, test.acq_date, region)):
        f = os.path.join(cache, _key(L.cell_of(la, lo), ds) + ".json")
        if not os.path.exists(f):
            continue
        js = json.load(open(f))
        v = L.apply_correction({k: x for k, x in morning_events(js, ds).items() if x is not None}, r, corr)
        hh = js.get("hourly", {})
        night = [x for t_, x in zip(hh.get("time", []), hh.get("relative_humidity_2m", [])) if t_[:10] == ds and int(t_[11:13]) <= 6 and x is not None]
        if night:
            rhx[i] = max(night)
        for k in ("gust_event", "offshore_event", "rh_min_event", "vpd_max_event"):
            if v.get("era5_" + k) is not None:
                morning.iat[i, morning.columns.get_loc(k)] = v["era5_" + k]
        have[i] = True
    if "rh_max_overnight" in comb.cols:  # map the forecast overnight max RH onto gridMET's scale (inputs only)
        obs = pd.to_numeric(test["rh_max_overnight"], errors="coerce").values
        okr = ~np.isnan(rhx) & ~np.isnan(obs)
        a, b = np.polyfit(rhx[okr], obs[okr], 1)
        morning["rh_max_overnight"] = np.where(np.isnan(rhx), np.nan, a * rhx + b)
        res_extra = {"overnight RH map (forecast -> gridMET)": [round(float(a), 3), round(float(b), 2)], "pairs": int(okr.sum())}
    else:
        res_extra = {}
    if "wind_people" in comb.cols:  # derived from gust: recompute from the forecast gust, never the observed one
        from ml.research.d18_parts import wind_people
        morning["wind_people"] = wind_people(morning)
    p_am = comb.predict_proba(morning[comb.cols].values, pi=T._row_pi(test))[:, 1]
    prior = rfw_prior(test, rfw_dir)
    rfw = pd.to_numeric(test["bench_rfw"], errors="coerce").values
    k = have & ~np.isnan(prior)
    share = float(w[k & (prior == 1)].sum() / w[k].sum())
    cap = lambda alarm: float(w[alarm & (y == 1) & k].sum() / w[(y == 1) & k].sum())
    res = {"rows": int(k.sum()), "large_fires": int(y[k].sum()), "morning_alarm_share (RFW issued before 06:00)": round(share, 4),
           "Red Flag issued before 06:00": round(cap(prior == 1), 4),
           "FireScope morning-time": round(cap(p_am >= _wq(p_am[k], w[k], 1 - share)), 4),
           "FireScope end-of-day (for reference)": round(cap(p_eod >= _wq(p_eod[k], w[k], 1 - share)), 4),
           "Red Flag day-level (for reference)": round(cap(rfw == 1), 4),
           "AUROC morning-time": round(float(roc_auc_score(y[k], p_am[k], sample_weight=w[k])), 4),
           "AUROC end-of-day": round(float(roc_auc_score(y[k], p_eod[k], sample_weight=w[k])), 4), **res_extra}
    # paired bootstrap on the morning-time capture difference (fires resampled)
    # D37 (2026-11-29): fires resampled by EVENT (same date, same region count once): one dry-lightning
    # day gave 11 of 19 Red Flag-only catches in 2021-23, so fire-by-fire draws overstated certainty
    rng = np.random.default_rng(0)
    fires, ctl = np.flatnonzero(k & (y == 1)), np.flatnonzero(k & (y == 0))
    ev = pd.Series(list(zip(test["acq_date"].values[fires], region[fires]))).factorize()[0]
    groups = [fires[ev == e] for e in range(ev.max() + 1)]
    res["fire events (date x region)"] = len(groups)
    diffs = []
    for _ in range(1000):
        pick = rng.integers(0, len(groups), len(groups))
        ii = np.concatenate([np.concatenate([groups[j] for j in pick]), rng.choice(ctl, len(ctl))])
        yy, ww, pp, pr = y[ii], w[ii], p_am[ii], prior[ii]
        cut = _wq(pp, ww, 1 - share)
        fs = ww[(pp >= cut) & (yy == 1)].sum() / ww[yy == 1].sum()
        rf = ww[(pr == 1) & (yy == 1)].sum() / ww[yy == 1].sum()
        diffs.append(fs - rf)
    res["FireScope minus Red Flag, 90 % CI"] = [round(float(np.percentile(diffs, 5)), 4), round(float(np.percentile(diffs, 95)), 4)]
    json.dump(res, open(out, "w"), indent=1)
    # per-row arrays for diagnosis (D35): which fires each side catches
    np.savez(out.replace(".json", "_rows.npz"), idx=test.index.values, y=y, w=w, prior=prior, p_am=p_am, p_eod=p_eod,
             have=have, cut=_wq(p_am[k], w[k], 1 - share))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--data", required=True)
    f.add_argument("--cache", required=True)
    f.add_argument("--years", nargs="+", default=["2024", "2025"])
    f.add_argument("--model", default=None, help="Open-Meteo model, e.g. gfs_seamless (archived from 2021-03)")
    f.add_argument("--max-calls", type=int, default=None, help="cap per run (free tier: 10,000 calls/day per IP)")
    c = sub.add_parser("correction")
    for k in ("--data", "--cache", "--out"):
        c.add_argument(k, required=True)
    c.add_argument("--years", nargs="+", required=True)
    s = sub.add_parser("score")
    for k in ("--data", "--growth", "--weights", "--cache", "--rfw", "--out"):
        s.add_argument(k, required=True)
    s.add_argument("--years", nargs="+", default=None, help="development years, scored out of fold")
    s.add_argument("--correction", default=None)
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch(a.data, a.cache, a.years, a.model, a.max_calls)
    elif a.cmd == "correction":
        fit_correction(a.data, a.cache, a.years, a.out)
    else:
        score(a.data, a.growth, a.weights, a.cache, a.rfw, a.out, a.years, a.correction)
