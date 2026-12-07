"""v4.0-dev.36 RESEARCH (2026-12-06, registry D.ac, pre-registered before scoring): dev.31 with one change: the outbreak
band (dev.28's own level constant k_out, refitted on the training rows exactly as dev.31 does) covers a row when the
150 km airport-thunder share is >= 0.5 on the scored night OR on any of the 7 nights before (holdover ignitions).
Same stations and 150 km as dev.31's night_thunder_150, all known before 06:00."""
import datetime as dt

import numpy as np
import pandas as pd

import ml.v4_dev31 as base

DAYS = 7
_OB = {}


def _band(rows):
    """dev.31's band, with 2 (outbreak) also for the 7 nights after an outbreak night."""
    from ml.night_lightning import station_night
    band = base._band_night(rows)
    k = list(zip(rows["lat"].astype(float).round(4), rows["lon"].astype(float).round(4), rows["acq_date"].astype(str).str[:10]))
    new = [i for i, x in enumerate(k) if x not in _OB]
    if new:
        r = rows.iloc[new]
        best = np.zeros(len(new))
        for d in range(1, DAYS + 1):
            sh = r.assign(acq_date=[str(dt.date.fromisoformat(x[:10]) - dt.timedelta(days=d)) for x in r["acq_date"].astype(str)])
            best = np.fmax(best, np.nan_to_num(np.asarray(station_night(sh, km=150.0), float)))
        _OB.update({k[i]: best[j] for j, i in enumerate(new)})
    return np.where(np.array([_OB[x] for x in k]) >= 0.5, 2, band)


base._band_night = base._band
base._band = _band  # Model (fit and predict) looks it up in its module at call time
fit = base.fit
