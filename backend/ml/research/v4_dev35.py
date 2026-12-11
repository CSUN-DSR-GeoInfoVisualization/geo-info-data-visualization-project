"""v4.0-dev.35 RESEARCH (2026-12-06, registry D.ab, pre-registered before scoring): frozen dev.31, fitted unchanged; at
prediction a row is an outbreak (dev.28's level constant k_out, fitted on station-thunder outbreak nights 2001-2025) when
the station rule holds (night_thunder_150 >= 0.5) OR HRRR forecasts one: share of land cells within 150 km with fire-day
lightning threat > 0 (06Z run, known before 06:00; ml/research/hrrr_morning ltng_grid) >= 0.5. Same 150 km and 0.5 as the
station rule; nothing tuned. Without a grid file (before 2018-07-14, no run): station rule only = dev.31."""
import json
import os

import numpy as np

import ml.v4_dev31 as base

GRID = "/home/cohedo/firescope_backfill/hrrr_ltng_grid"
_G, _S = {}, {}


def _grid(ds):
    if ds not in _G:
        f = os.path.join(GRID, f"{ds}.json")
        g = json.load(open(f)) if os.path.exists(f) else {}
        ll = np.array([[float(x) for x in k.split("_")] for k in g]) if g else np.zeros((0, 2))
        _G[ds] = (ll, np.array([np.nan if v is None else v for v in g.values()], float))
    return _G[ds]


def forecast_share(la, lo, ds, km=150.0):
    """Share of land cells within km with lightning threat > 0 (cells without a value left out); nan without a file."""
    if (la, lo, ds) not in _S:
        ll, v = _grid(ds)
        if not len(v):
            _S[(la, lo, ds)] = np.nan
        else:
            p1, p2, dl = np.radians(la), np.radians(ll[:, 0]), np.radians(ll[:, 1] - lo)
            d = 6371.0 * np.arccos(np.clip(np.sin(p1) * np.sin(p2) + np.cos(p1) * np.cos(p2) * np.cos(dl), -1, 1))
            m = (d <= km) & ~np.isnan(v)
            _S[(la, lo, ds)] = float((v[m] > 0).mean()) if m.any() else np.nan
    return _S[(la, lo, ds)]


class Model:
    def __init__(self, dev, b):
        self.m = base.fit(dev, b)  # dev.31 exactly, k and k_out included

    def predict(self, rows):
        m = self.m
        fc = np.array([forecast_share(a, o, d) for a, o, d in zip(rows["lat"].astype(float), rows["lon"].astype(float),
                                                                    rows["acq_date"].astype(str).str[:10])])
        out = (base._band(rows) == 2) | (np.nan_to_num(fc) >= 0.5)
        return m._combine(rows) * np.where(out, m.k_out, m.k)


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)


