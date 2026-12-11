"""v4.0-dev.43 RESEARCH (registry D.ak: dev.41 split by part) (2026-12-07, registry D.aj, pre-registered 2026-12-06 before any data existed; parsing rules fixed
2026-12-07 before scoring): frozen dev.31 + lal_max = the highest NWS Fire Weather Planning Forecast Lightning Activity
Level (1-6, 6 = dry lightning) for the scored day in the tile's fire-weather zones, from the latest product issued before
06:00 local (ml/research/fwf_lightning). Day part (rising) and lightning part (rising); blank where no product. Owner 2026-12-06:
"yes go ahead with the LAL test" (an NWS forecast from the offices FireScope is judged against; release is the owner's
call)."""
import json

import numpy as np

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported
import ml.v314 as _V314
from ml import red_flag as R
from ml.research.fwf_lightning import tile_zones

TABLE = "/home/cohedo/firescope_backfill/fwf_lal.json"
# dev.43: day part only (lightning part unchanged)
base.EXTRA = list(base.EXTRA) + [("lal_max", 1)]
base.PARTS = {**base.PARTS, "lal_max": ("day",)}
_TAB = json.load(open(TABLE))
_TZ = tile_zones("/home/cohedo/firescope_backfill/rfw")
_night = base.with_night


def lal(la, lo, ds):
    v = [_TAB[f"{z}|{ds}"] for z in _TZ.get(R._tile(la, lo), ()) if f"{z}|{ds}" in _TAB]
    return max(v) if v else np.nan


def with_night(rows):
    rows = _night(rows)
    return rows.assign(lal_max=[lal(a, b, d) for a, b, d in zip(rows["lat"].astype(float), rows["lon"].astype(float),
                                                                 rows["acq_date"].astype(str).str[:10])])


base.with_night = with_night  # Model looks it up in its module at call time
fit = base.fit
