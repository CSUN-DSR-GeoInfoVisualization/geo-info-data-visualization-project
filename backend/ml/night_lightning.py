"""Overnight lightning, known before 06:00 Pacific scoring (v4.0, 2026-12-05). Lesson 21 moved every lightning input to
EARLIER UTC days, so at 06:00 they are 13+ hours old; the night itself was never used. Window for scored day D:
the 24 h ending 11:00 UTC on D (04:00 PDT / 03:00 PST), from two sources:

  glm_night      GOES GLM flashes within `km` (ml.glm files, 1-in-10 sampled). A flash's time comes from its file
                 index (files are in time order); only days with >= 97 % of the expected 432 sampled files are used,
                 so the time error stays under 45 min and nothing after 12:00 UTC can enter. Blank otherwise.
  station_night  share of thunder-capable ASOS stations within `km` reporting thunder in the 24 h ending 12:00 UTC
                 (scripts_local/thunder_night_backfill.py), same station rules as ml.thunder.
"""
import datetime as dt
import os

import numpy as np
import pandas as pd

GLM_DIR = "/home/cohedo/firescope_backfill/glm_daily"
NIGHT_DIR = "/home/cohedo/firescope_backfill/thunder_night"
END = 11 / 24  # window end as a fraction of the UTC day
FULL = 432  # 4,320 files a day, 1 in 10 kept


def _glm_day(ds):
    f = os.path.join(GLM_DIR, f"glm_{ds}.npz")
    if not os.path.exists(f):
        return None
    z = np.load(f)
    n = int(z["n_files"])
    every = int(z["every"]) if "every" in z.files else 1
    failed = int(z["n_failed"]) if "n_failed" in z.files else 0  # older files have no count (as ml.glm.lightning_event)
    if n < 0.97 * FULL * 10 / every or failed > 0.03 * n:
        return None
    return z["lat"], z["lon"], z["fidx"] / n, every


def glm_night(rows, km=25.0):
    from scipy.spatial import cKDTree
    out = np.full(len(rows), np.nan)
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    k, c = 111.0, np.cos(np.radians(37.0))
    for ds, idx in rows.groupby(rows["acq_date"].astype(str).str[:10]).indices.items():
        prev = str(dt.date.fromisoformat(ds) - dt.timedelta(days=1))
        a, b = _glm_day(prev), _glm_day(ds)
        if a is None or b is None:
            continue
        la = np.r_[a[0][a[2] >= END], b[0][b[2] < END]]
        lo = np.r_[a[1][a[2] >= END], b[1][b[2] < END]]
        if len(la) == 0:
            out[idx] = 0.0
            continue
        tree = cKDTree(np.c_[la * k, lo * k * c])
        out[idx] = np.array([len(v) for v in tree.query_ball_point(np.c_[lat[idx] * k, lon[idx] * k * c], r=km)], float) * b[3]
    return out


def station_night(rows, km=50.0):
    from ml import thunder
    old = thunder.DIR, thunder._T.pop("t", None)
    thunder.DIR = NIGHT_DIR
    try:
        return thunder.station_thunder(rows, km=km)
    finally:
        thunder._T.pop("t", None)
        thunder.DIR = old[0]
        if old[1] is not None:
            thunder._T["t"] = old[1]


LIVE_STATIONS = os.path.join(os.path.dirname(__file__), "models", "thunder_night_stations.json")


def live_station_night(rows, date, kms=(50.0, 150.0)):
    """Live station_night for the grid build (v4 shadow): IEM ASOS reports in [D-1 12:00, D 12:00) UTC, the
    training window, from the thunder-capable stations; a station counts with >= 12 reports. Returns {km: array}."""
    import io
    import json
    from ml.thunder_risk import IEM_ASOS, _get
    st = json.load(open(LIVE_STATIONS))["stations"]
    d = dt.date.fromisoformat(str(date)[:10])
    a, b = d - dt.timedelta(days=1), d + dt.timedelta(days=1)
    url = IEM_ASOS.format(st="&".join(f"station={s}" for s in st), y1=a.year, m1=a.month, d1=a.day, y2=b.year, m2=b.month, d2=b.day)
    t = pd.read_csv(io.StringIO(_get(url, 300).text))
    v = pd.to_datetime(t["valid"].astype(str).str[:16], errors="coerce")
    end = pd.Timestamp(d) + pd.Timedelta(hours=12)
    t = t[(v >= end - pd.Timedelta(hours=24)) & (v < end)]
    g = t.assign(ts=t["wxcodes"].astype(str).str.contains("TS", na=False)).groupby("station")["ts"].agg(["size", "any"])
    g = g[(g["size"] >= 12) & g.index.isin(list(st))]
    s = np.array([[st[x][0], st[x][1], float(ok)] for x, ok in zip(g.index, g["any"])]).reshape(-1, 3)
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    out = {}
    for km in kms:
        o = np.full(len(rows), np.nan)
        for i in range(len(rows)):
            dy = (s[:, 0] - lat[i]) * 111.0
            dx = (s[:, 1] - lon[i]) * 111.0 * np.cos(np.radians(lat[i]))
            near = dx * dx + dy * dy <= km * km
            if near.any():
                o[i] = s[near, 2].mean()
        out[km] = o
    return out


if __name__ == "__main__":
    # self-check: the window never reaches 12:00 UTC on the scored day
    z = [_glm_day(d) for d in ("2023-08-14", "2023-08-15")]
    assert all(x is not None for x in z), "test days missing or incomplete"
    assert END * 24 + 0.03 * 24 < 12, "time margin"
    r = pd.DataFrame({"lat": [41.8], "lon": [-123.6], "acq_date": ["2023-08-15"]})
    print("2023-08-15 Six Rivers area, overnight GLM flashes within 25 km:", glm_night(r)[0])
