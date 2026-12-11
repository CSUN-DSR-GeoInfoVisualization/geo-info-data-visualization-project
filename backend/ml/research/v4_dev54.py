"""v4.0-dev.54 RESEARCH (registry D.bl, pre-registered 2026-12-10 before scoring): dev.53 (live fuel moisture anomaly)
+ lfmc_level = mean absolute live fuel moisture (%) of the latest sample per site-species within 60 km in the 35 days
before the day, DAY part, falling. Blank where no sample (Globe-LFMC 2.0 ends 2023-01)."""
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

import ml.research.v4_dev53 as d53
from ml.research.v4_dev53 import base

base.EXTRA = list(base.EXTRA) + [("lfmc_level", -1)]
base.PARTS = {**base.PARTS, "lfmc_level": ("day",)}
_prev = base.with_night


def lfmc_level(rows):
    s = d53._samples()
    day = pd.to_datetime(rows["acq_date"].astype(str).str[:10]).values
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    out = np.full(len(rows), np.nan)
    k = 111.0 * np.cos(np.radians(37.0))
    for d in np.unique(day):
        w = s[(s.date < d) & (s.date >= d - np.timedelta64(35, "D"))].drop_duplicates("key", keep="last")
        if w.empty:
            continue
        idx = np.flatnonzero(day == d)
        v = w.v.values
        tree = cKDTree(np.c_[w.lat.values * 111.0, w.lon.values * k])
        for i, js in zip(idx, tree.query_ball_point(np.c_[lat[idx] * 111.0, lon[idx] * k], r=60.0)):
            if js:
                out[i] = v[js].mean()
    return out


def with_night(rows):
    rows = _prev(rows)
    return rows.assign(lfmc_level=lfmc_level(rows))


base.with_night = with_night
fit = base.fit
