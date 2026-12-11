"""v4.0-dev.34 RESEARCH (2026-12-06, registry D.aa, pre-registered before scoring): frozen dev.31 + one input,
hrrr_ltng = the fire day's maximum HRRR lightning threat (LTNG) from the 06Z run, issued the evening before and known
before 06:00 Pacific (ml/research/hrrr_morning ltng). Lightning part only, rising. Blank before 2018-07-14 (archive start) and
where no run exists; the lightning part's gradient boosting handles blanks. Everything else is dev.31.
Why: D.z found the 2018-20 06:00 gap is the Aug 2020 dry-lightning outbreak, which Red Flag forecast and FireScope's
overnight station thunder only sees once it happens."""
import json
import os

import numpy as np

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported
import ml.v314 as _V314
from ml import live_features as L
from ml.research.morning_eval import _key

CACHE = "/home/cohedo/firescope_backfill/morning_cache_h06"
_V314.LIGHT = list(_V314.LIGHT) + [("hrrr_ltng", 1)]
_LT = {}
_night = base.with_night


def ltng(la, lo, ds):
    f = os.path.join(CACHE, _key(L.cell_of(la, lo), ds) + ".json")
    if not os.path.exists(f):
        return np.nan
    v = [x for x in json.load(open(f))["hourly"].get("lightning_threat", []) if x is not None]
    return max(v) if v else np.nan


def with_night(rows):
    """dev.31's night thunder + hrrr_ltng (memoised by cell and day)."""
    rows = _night(rows)
    k = list(zip(rows["lat"].astype(float), rows["lon"].astype(float), rows["acq_date"].astype(str).str[:10]))
    for x in k:
        if x not in _LT:
            _LT[x] = ltng(*x)
    return rows.assign(hrrr_ltng=[_LT[x] for x in k])


base.with_night = with_night  # Model looks it up in its module at call time
fit = base.fit
