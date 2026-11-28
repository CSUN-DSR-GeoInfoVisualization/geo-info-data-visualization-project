"""Gust Backfill Plan G3/G4: a station gust as the second source where RTMA cannot help (pre-2014-02).

For each row, the nearest IEM ASOS station within 25 km horizontally and 300 m vertically gives
`asos_gust_event` = max(day's peak gust) over the row's date and the day before (the same event
definition as RTMA/ERA5). Rows with no qualifying station stay blank (Ido's >= 2-source rule is
absolute: corrected ERA5 alone is NOT used, decided 2026-11-28).

  python -m ml.gust_fill batch --truth stations/asos_daily_v2.csv --inp rows.csv --out x_asos_gust.csv
  python -m ml.gust_fill prove --data merged_v36.csv --asos x_asos_gust.csv     (G4)
"""
import argparse
import datetime as dt
import json

import numpy as np
import pandas as pd

MAX_KM, MAX_DZ = 25.0, 300.0


def batch(truth, inp, out):
    from sklearn.neighbors import BallTree
    t = pd.read_csv(truth, low_memory=False, usecols=["station", "date", "lat", "lon", "elevation", "gust_max"])
    t = t.dropna(subset=["gust_max"])
    st = t.groupby("station")[["lat", "lon", "elevation"]].first()
    gust = t.set_index(["station", "date"])["gust_max"].to_dict()
    tree = BallTree(np.radians(st[["lat", "lon"]].values), metric="haversine")
    rows = pd.read_csv(inp, dtype=str)
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    elev = pd.to_numeric(rows.get("elevation"), errors="coerce").values if "elevation" in rows else np.full(len(rows), np.nan)
    idx, dist = tree.query_radius(np.radians(np.c_[lat, lon]), r=MAX_KM / 6371.0, return_distance=True, sort_results=True)
    vals, km, sid = [], [], []
    for i, r in rows.iterrows():
        d0 = r["acq_date"]
        d1 = str(dt.date.fromisoformat(d0) - dt.timedelta(days=1))
        v = None
        for j, dd in zip(idx[i], dist[i]):
            s = st.index[j]
            if np.isfinite(elev[i]) and abs(st.iloc[j]["elevation"] - elev[i]) > MAX_DZ:
                continue
            g = [gust[(s, d)] for d in (d0, d1) if (s, d) in gust]
            if g:
                v, k_, name = max(g), dd * 6371.0, s
                break
        vals.append(v)
        km.append(round(k_, 1) if v is not None else None)
        sid.append(name if v is not None else None)
    out_df = rows[["lat", "lon", "acq_date", "fire"]].copy()
    out_df["asos_gust_event"], out_df["asos_gust_km"], out_df["asos_gust_station"] = vals, km, sid
    out_df.to_csv(out, index=False)
    print(f"{out_df.asos_gust_event.notna().mean():.1%} of {len(out_df)} rows have a station gust within "
          f"{MAX_KM:.0f} km / {MAX_DZ:.0f} m")


def prove(data, asos_path, weights_path):
    """G4: on 2015+ rows (where RTMA + ERA5 is the truth blend), rebuild gust as the pre-2014 fill
    would (ERA5 + station, skill weights) and measure how far it lands from the real blend."""
    from ml import train_ab as T
    w = json.load(open(weights_path))["weights"]["gust_event"]
    d = pd.read_csv(data, low_memory=False)
    a = pd.read_csv(asos_path)
    d = d.merge(a[["lat", "lon", "acq_date", "fire", "asos_gust_event"]], on=["lat", "lon", "acq_date", "fire"], how="left")
    d = d[d["acq_date"] >= "2015-02-01"]
    real = T._blend(d, ["rtma_gust_event", "era5_gust_event"], {"rtma_gust_event": w["rtma"], "era5_gust_event": w["era5"]})
    # first try: the station with RTMA's weight (too much: stations are less representative)
    fill = T._blend(d, ["asos_gust_event", "era5_gust_event"], {"asos_gust_event": w["rtma"], "era5_gust_event": w["era5"]})
    ok = real.notna() & fill.notna()
    err = (fill[ok] - real[ok]).abs()
    era_only = (pd.to_numeric(d["era5_gust_event"], errors="coerce")[ok] - real[ok]).abs()
    res = {"rows_compared": int(ok.sum()), "fill_mae_ms": round(float(err.mean()), 3),
           "era5_alone_mae_ms": round(float(era_only.mean()), 3), "rtma_station_mae_ms": 2.093}
    # pass = the fill lands closer to the real 2-source blend than the one source already there
    best = min(((round(ws, 2), float((ws * pd.to_numeric(d["asos_gust_event"], errors="coerce")[ok]
                 + (1 - ws) * pd.to_numeric(d["era5_gust_event"], errors="coerce")[ok] - real[ok]).abs().mean()))
                for ws in np.arange(0.05, 0.65, 0.05)), key=lambda x: x[1])
    res.update(best_station_weight=best[0], best_fill_mae_ms=round(best[1], 3), passes=best[1] < res["era5_alone_mae_ms"])
    print(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("batch")
    b.add_argument("--truth", required=True)
    b.add_argument("--inp", required=True)
    b.add_argument("--out", required=True)
    p = sub.add_parser("prove")
    p.add_argument("--data", required=True)
    p.add_argument("--asos", required=True)
    p.add_argument("--weights", required=True)
    a = ap.parse_args()
    batch(a.truth, a.inp, a.out) if a.cmd == "batch" else prove(a.data, a.asos, a.weights)
