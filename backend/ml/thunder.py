"""Station thunder (LTG3, 2026-12-02): the second lightning source before 2018, next to NEXRAD (ml/research/nexrad.py).

Source: Iowa Environmental Mesonet ASOS present-weather codes, 161 California stations, 2001-2026, daily summaries
in thunder_daily/ (scripts_local/thunder_backfill.py). A station counts only if it has ever reported thunder on at
least 5 days (about 40 small stations never report it: no thunder sensor, not calm skies) and filed >= 12 reports
that day. Per row: share of those stations within `km` that reported thunder on the row's UTC day; NaN if none.
"""
import glob

import numpy as np
import pandas as pd

DIR = "/home/cohedo/firescope_backfill/thunder_daily"
_T: dict = {}


def _table():
    if "t" not in _T:
        t = pd.concat([pd.read_csv(f) for f in glob.glob(f"{DIR}/*.csv")], ignore_index=True)
        days = t[t["thunder_reports"] > 0].groupby("station").size()
        t = t[t["station"].isin(days[days >= 5].index) & (t["reports"] >= 12)]
        t["ts"] = (t["thunder_reports"] > 0).astype(float)
        _T["t"] = {d: g[["lat", "lon", "ts"]].values for d, g in t.groupby("date")}
    return _T["t"]


def station_thunder(rows, km=50.0):
    t = _table()
    out = np.full(len(rows), np.nan)
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    day = rows["acq_date"].astype(str).str[:10].values
    for i in range(len(rows)):
        s = t.get(day[i])
        if s is None:
            continue
        dy = (s[:, 0] - lat[i]) * 111.0
        dx = (s[:, 1] - lon[i]) * 111.0 * np.cos(np.radians(lat[i]))
        near = dx * dx + dy * dy <= km * km
        if near.any():
            out[i] = s[near, 2].mean()
    return out


if __name__ == "__main__":
    from ml import glm
    d = pd.read_csv("/home/cohedo/firescope_backfill/merged_v38.csv", usecols=["lat", "lon", "acq_date"], low_memory=False)
    d = d[(d["acq_date"] >= "2018-02-13") & (d["acq_date"] < "2023-06-01")].sample(6000, random_state=0)
    g = np.asarray(glm.lightning_event(d, "/home/cohedo/firescope_backfill/glm_daily"), float)
    s = station_thunder(d)
    ok = ~np.isnan(g) & ~np.isnan(s)
    a, b = g[ok] > 0, s[ok] > 0
    print("rows", int(ok.sum()), "of", len(d), "| GLM lightning days", int(a.sum()), "| station thunder days", int(b.sum()))
    print("both", int((a & b).sum()), "GLM only", int((a & ~b).sum()), "station only", int((~a & b).sum()))
