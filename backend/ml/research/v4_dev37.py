"""v4.0-dev.37 RESEARCH (2026-12-06, registry D.ad, pre-registered before scoring): dev.31 trained and scored on the gust
it sees at 06:00. gust_event := HRRR 06Z fire-day peak gust (ml/research/hrrr_morning cache) mapped onto the ERA5 scale with the
D.z correction (forecast_correction_h06.json, inputs only), wherever a cache file exists (2018-07-14 on); ERA5 elsewhere."""
import json
import os

import numpy as np

import ml.v4_dev31 as base
from ml import gates, live_features as L
from ml.research.morning_eval import _key, morning_events

B = "/home/cohedo/firescope_backfill"
CACHE, CORR = f"{B}/morning_cache_h06", json.load(open(f"{B}/forecast_correction_h06.json"))
_G = {}


def hrrr_gust(rows):
    region = gates.region_of(rows["lat"].astype(float).values, rows["elevation"].astype(float).fillna(0).values)
    out = []
    for la, lo, ds, r in zip(rows["lat"].astype(float), rows["lon"].astype(float), rows["acq_date"].astype(str).str[:10], region):
        k = (_key(L.cell_of(la, lo), ds), r)
        if k not in _G:
            f = os.path.join(CACHE, k[0] + ".json")
            g = morning_events(json.load(open(f)), ds).get("era5_gust_event") if os.path.exists(f) else None
            _G[k] = np.nan if g is None else L.apply_correction({"era5_gust_event": g}, r, CORR)["era5_gust_event"]
        out.append(_G[k])
    return np.array(out, float)


def swap(rows):
    g = hrrr_gust(rows)
    return rows.assign(gust_event=np.where(np.isnan(g), rows["gust_event"].astype(float).values, g))


class Model:
    def __init__(self, dev, b):
        self.m = base.fit(swap(dev), swap(b) if "gust_event" in b else b)

    def predict(self, rows):
        return self.m.predict(swap(rows))


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)
