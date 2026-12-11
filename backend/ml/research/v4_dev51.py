"""v4.0-dev.51 RESEARCH (registry D.bg, pre-registered 2026-12-10 18:17 PST before the input existed): frozen dev.31 +
bi_p90_share_150 = share of tiles within 150 km whose same-day gridMET Burning Index is at or above that tile's own
2000-2025 90th percentile (regional fire-weather extent; firescope_backfill/region_bi_share.npz from
scripts_local/region_bi_share.py, unlabelled). PLACE part only, rising; the day part is untouched (lesson 30)."""
import numpy as np
from scipy.spatial import cKDTree

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported

base.EXTRA = list(base.EXTRA) + [("bi_p90_share_150", 1)]
base.PARTS = {**base.PARTS, "bi_p90_share_150": ("place",)}
NPZ = "/home/cohedo/firescope_backfill/region_bi_share.npz"
_R: dict = {}
_night = base.with_night


def bi_p90_share_150(rows):
    if not _R:
        z = np.load(NPZ, allow_pickle=True)
        _R.update(share=z["share"], tree=cKDTree(z["xy"]), day={d: i for i, d in enumerate(z["dates"])})
    _, ti = _R["tree"].query(np.c_[rows["lat"].astype(float).values, rows["lon"].astype(float).values])
    di = np.array([_R["day"].get(d, -1) for d in rows["acq_date"].astype(str).str[:10].values])
    out = np.full(len(rows), np.nan)
    ok = di >= 0
    out[ok] = _R["share"][ti[ok], di[ok]]
    return out


def with_night(rows):
    rows = _night(rows)
    return rows.assign(bi_p90_share_150=bi_p90_share_150(rows))


base.with_night = with_night
fit = base.fit
