"""v4.0-dev.38 RESEARCH (2026-12-06, registry D.ae, pre-registered before scoring): dev.37 + the same swap for lowest RH
and offshore push. gust_event, rh_min_event, offshore_event := HRRR 06Z fire-day values (ml/research/hrrr_morning cache) mapped
onto the model's blended-column scale (D.af correction), in training and scoring, wherever a cache file exists (2018-07-14 on);
ERA5 elsewhere. Same values the 06:00 test (ml.research.v4_morning) puts in."""
import json
import os

import numpy as np

import ml.v4_dev31 as base
from ml import gates, live_features as L
from ml.research.morning_eval import _key, morning_events

B = "/home/cohedo/firescope_backfill"
CACHE, CORR = f"{B}/morning_cache_h06", json.load(open(f"{B}/forecast_correction_h06_blend.json"))  # D.af: the model's blended scale
COLS = ("gust_event", "rh_min_event", "offshore_event")
_E = {}


def hrrr_events(rows):
    """{col: array} of corrected HRRR fire-day values, nan where no cache file."""
    region = gates.region_of(rows["lat"].astype(float).values, rows["elevation"].astype(float).fillna(0).values)
    out = {c: [] for c in COLS}
    for la, lo, ds, r in zip(rows["lat"].astype(float), rows["lon"].astype(float), rows["acq_date"].astype(str).str[:10], region):
        k = (_key(L.cell_of(la, lo), ds), r)
        if k not in _E:
            f = os.path.join(CACHE, k[0] + ".json")
            ev = {x: v for x, v in morning_events(json.load(open(f)), ds).items() if v is not None} if os.path.exists(f) else {}
            ev = L.apply_correction(ev, r, CORR)
            _E[k] = {c: ev.get("era5_" + c, np.nan) for c in COLS}
        for c in COLS:
            out[c].append(_E[k][c])
    return {c: np.array(v, float) for c, v in out.items()}


def swap(rows):
    if "gust_event" not in rows:
        return rows
    ev = hrrr_events(rows)
    return rows.assign(**{c: np.where(np.isnan(ev[c]), rows[c].astype(float).values, ev[c]) for c in COLS if c in rows})


class Model:
    def __init__(self, dev, b):
        self.m = base.fit(swap(dev), swap(b))

    def predict(self, rows):
        return self.m.predict(swap(rows))


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)
