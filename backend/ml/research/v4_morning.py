"""v4.0 FROZEN morning-time evaluator vs NWS Red Flag Warnings (the open finish-line gap, 2026-12-04).

Same rule as ml/research/morning_eval (D11, owner option 1): each side only knows what was known before 06:00 Pacific.
  Red Flag: warnings issued before 06:00 (rfw_gap.rfw_prior).
  FireScope: the candidate (ml/v4_candidate) scores each row with its fire-day event inputs (peak gust, offshore push,
  lowest humidity, peak drying power, overnight humidity) rebuilt from day-ahead forecasts (morning_eval.morning_events
  + the window's forecast correction). Slow inputs still include the fire day (they move little; bias favours FireScope;
  reported).
Windows (development years, scored out of fold: the model never trains on their 5-year blocks; audit block 402 never
used): 2021-23 (JMA forecast archive) and 2024-25 (Open-Meteo previous-runs archive).
Score: share of large-fire starts caught at Red Flag's own morning alarm budget, FireScope minus Red Flag with a 90 % CI
from an event-clustered paired bootstrap (fires resampled by date x region, as D37). KEEP for the loop = CI above 0.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v4_morning --tag dev.11
"""
import argparse
import importlib
import json
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from ml import gates, live_features as L, train_ab as T  # noqa: E402
from ml.research.morning_eval import _key, morning_events  # noqa: E402
from ml.rfw_gap import _wq, rfw_prior, rfw_prior_pub  # noqa: E402
from ml.v4_eval import AUDIT, D  # noqa: E402

B = "/home/cohedo/firescope_backfill"
MODELS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "models")
WINDOWS = {"2021-23": (("2021", "2022", "2023"), f"{B}/morning_cache_jma", f"{B}/forecast_correction_jma.json"),
           "2024-25": (("2024", "2025"), f"{B}/morning_cache", os.path.join(MODELS, "forecast_correction_v0.json"))}
# Extra forecast-source windows (2026-12-04): same rows, a different day-ahead archive; never replaces a frozen window.
EXTRA = {"2024-25 HRRR": (("2024", "2025"), f"{B}/morning_cache_hrrr", f"{B}/forecast_correction_hrrr.json"),
         # 2026-12-06 fresh window (registry D.v, pre-registered before scoring): JMA day-ahead, as 2021-23
         "2018-20": (("2018", "2019", "2020"), f"{B}/morning_cache_jma", f"{B}/forecast_correction_jma.json"),
         # 2026-12-06 registry D.z (pre-registered before any cache existed): NOAA HRRR 06Z run (ml/research/hrrr_morning)
         **{f"{w} H06": (ys, f"{B}/morning_cache_h06", f"{B}/forecast_correction_h06.json")
            for w, ys in (("2018-20", ("2018", "2019", "2020")), ("2021-23", ("2021", "2022", "2023")), ("2024-25", ("2024", "2025")))},
         # registry D.af: same HRRR cache, correction onto the model's own BLENDED columns (H06 mapped onto ERA5 only)
         **{f"{w} H06b": (ys, f"{B}/morning_cache_h06", f"{B}/forecast_correction_h06_blend.json")
            for w, ys in (("2018-20", ("2018", "2019", "2020")), ("2021-23", ("2021", "2022", "2023")), ("2024-25", ("2024", "2025")))},
         # registry D.ap: 2015-17 from the HRRR GRIB2 archive (ml/research/hrrr_grib), own blend-scale correction
         "2015-17 H06g": (("2015", "2016", "2017"), f"{B}/morning_cache_h06g", f"{B}/forecast_correction_h06g_blend.json"),
         # registry D.aw: GEFSv12 reforecast 00Z (ml/research/gefs_morning), before HRRR; no Red Flag archive before 2006
         **{f"{w} GEFS": (ys, f"{B}/morning_cache_gefs", f"{B}/forecast_correction_gefs_blend.json")
            for w, ys in (("2001-05", ("2001", "2002", "2003", "2004", "2005")), ("2006-09", ("2006", "2007", "2008", "2009")))}}
if os.environ.get("FS_MORNING_EXTRA"):
    WINDOWS = {**WINDOWS, **{k: EXTRA[k] for k in os.environ["FS_MORNING_EXTRA"].split(";") if k in EXTRA}}


def morning_rows(test, cache, corr):
    """Copy of `test` with the fire-day event inputs replaced by day-ahead values; `have` marks rows with a forecast."""
    region = gates.region_of(test["lat"].values, pd.to_numeric(test["elevation"]).fillna(0).values)
    m, have, rhx = test.copy(), np.zeros(len(test), bool), np.full(len(test), np.nan)
    for i, (la, lo, ds, r) in enumerate(zip(test.lat.astype(float), test.lon.astype(float), test.acq_date.astype(str).str[:10], region)):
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
                m.iat[i, m.columns.get_loc(k)] = v["era5_" + k]
        have[i] = True
    obs = pd.to_numeric(test["rh_max_overnight"], errors="coerce").values
    ok = ~np.isnan(rhx) & ~np.isnan(obs)
    a, b = np.polyfit(rhx[ok], obs[ok], 1)  # forecast overnight max RH onto gridMET's scale (inputs only, no labels)
    m["rh_max_overnight"] = np.where(np.isnan(rhx), np.nan, a * rhx + b)
    return m, have, region


def run(tag, module):
    cand = importlib.import_module(module)
    dev, b = pd.read_pickle(f"{D}/cache_dev.pkl"), pd.read_pickle(f"{D}/cache_growth.pkl")
    yrs = dev["acq_date"].astype(str).str[:4]
    out = {}
    for name, (years, cache, corr_f) in WINDOWS.items():
        test = dev[yrs.isin(years) & (dev["_grp"] != AUDIT)].copy()
        held = set(test["_grp"].unique()) | {AUDIT}
        model = cand.fit(dev[~dev["_grp"].isin(held)].copy(), b[~b["_grp"].isin(held)].copy())
        morning, have, region = morning_rows(test, cache, json.load(open(corr_f)))
        p_am, p_eod = model.predict(morning.copy()), model.predict(test.copy())
        y, w = test["large_start"].values, T._population_weights(test)
        prior = (rfw_prior_pub if os.environ.get("FS_RFW_PUB") == "1" else rfw_prior)(test, f"{B}/rfw")  # D.aq
        k = have & ~np.isnan(prior) & ~np.isnan(p_am)
        if not k.any():  # D.aw: no Red Flag archive in this window; keep the rows for the index tests (D.as / D.at)
            k = have & ~np.isnan(p_am)
            print(name, "no Red Flag records: rows kept for the index tests only", int(k.sum()), flush=True)
            out[name] = {"rows": int(k.sum()), "large_fires": int(y[k].sum()), "verdict": "n/a (no Red Flag archive)"}
            np.savez(f"{D}/morning_{tag}_{name}.npz", idx=test.index.values, y=y, w=w, prior=prior, p_am=p_am, k=k)
            continue
        share = float(w[k & (prior == 1)].sum() / w[k].sum())
        cap = lambda alarm: float(w[alarm & (y == 1) & k].sum() / w[(y == 1) & k].sum())
        r = {"rows": int(k.sum()), "large_fires": int(y[k].sum()), "alarm share (Red Flag issued before 06:00)": round(share, 4),
             "Red Flag before 06:00 catches": round(cap(prior == 1), 4),
             "FireScope morning-time catches": round(cap(p_am >= _wq(p_am[k], w[k], 1 - share)), 4),
             "FireScope end-of-day (reference)": round(cap(p_eod >= _wq(p_eod[k], w[k], 1 - share)), 4),
             "AUROC morning-time": round(float(roc_auc_score(y[k], p_am[k], sample_weight=w[k])), 4)}
        rng = np.random.default_rng(0)
        fires, ctl = np.flatnonzero(k & (y == 1)), np.flatnonzero(k & (y == 0))
        ev = pd.Series(list(zip(test["acq_date"].astype(str).values[fires], region[fires]))).factorize()[0]
        groups = [fires[ev == e] for e in range(ev.max() + 1)]
        diffs = []
        for _ in range(1000):
            ii = np.concatenate([np.concatenate([groups[j] for j in rng.integers(0, len(groups), len(groups))]), rng.choice(ctl, len(ctl))])
            yy, ww, pp, pr = y[ii], w[ii], p_am[ii], prior[ii]
            cut = _wq(pp, ww, 1 - share)
            diffs.append(ww[(pp >= cut) & (yy == 1)].sum() / ww[yy == 1].sum() - ww[(pr == 1) & (yy == 1)].sum() / ww[yy == 1].sum())
        lo, hi = float(np.percentile(diffs, 5)), float(np.percentile(diffs, 95))
        r.update({"fire events (date x region)": len(groups), "FireScope minus Red Flag, 90 % CI": [round(lo, 4), round(hi, 4)],
                  "verdict": "win" if lo > 0 else "loss" if hi < 0 else "tie"})
        out[name] = r
        print(name, json.dumps(r), flush=True)
        np.savez(f"{D}/morning_{tag}_{name}.npz", idx=test.index.values, y=y, w=w, prior=prior, p_am=p_am, k=k)
    json.dump(out, open(f"{D}/morning_{tag}.json", "w"), indent=1)
    print("MORNING", tag, {n: v["verdict"] for n, v in out.items()}, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--tag", required=True); ap.add_argument("--candidate", default="ml.v4_candidate")
    a = ap.parse_args(); run(a.tag, a.candidate)
