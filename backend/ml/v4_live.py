"""Score the configured v4 grid artifact and return its actual model inputs.
The grid switch decides whether to promote these scores or retain them for comparison.

Inputs exactly as training: the v3.9 live inputs (ml.v39.live_columns), fuel type per tile, the two live lightning
sources plus the dry-thunder inputs (ml.thunder_risk.live_lightning_risk), and overnight station thunder within
50 / 150 km for the 24 h ending 12:00 UTC (ml.night_lightning.live_station_night). A failed source is blank.
"""
import json
import logging
import os

import numpy as np
import pandas as pd

from ml import gates, train_ab as T

log = logging.getLogger(__name__)
MODELS = os.path.join(os.path.dirname(__file__), "models")
SWITCH = os.path.join(MODELS, "v4_shadow.json")


def input_columns(model):
    """Unique inputs consumed across the primary, embedded and lightning components."""
    base = getattr(model, "base", model)
    return sorted(set(base.cc.cols) | set(base.m37.cols) | set(base.light.cols))


def score(raw, date, art=None):
    """Live tiles -> (DataFrame of model inputs, probability and percentile, info)."""
    from ml import v39, v4_dev31
    from ml.night_lightning import live_station_night
    from ml.thunder_risk import live_lightning_risk
    if art is None:
        import joblib
        art = joblib.load(os.path.join(MODELS, json.load(open(SWITCH))["artifact"]))
    m = art["model"]
    d = T.build_inputs(raw.copy(), art["weights"])
    d, static = v39.live_columns(d, date)
    tf = json.load(open(os.path.join(MODELS, "tile_fuel_v1.json")))["tiles"]
    key = [f"{la:.1f},{lo:.1f}" for la, lo in zip(d["lat"].astype(float), d["lon"].astype(float))]
    d["grass_share"] = pd.to_numeric(pd.Series([(tf.get(k) or [None, None])[0] for k in key], index=d.index), errors="coerce")
    d["shrub_share"] = pd.to_numeric(pd.Series([(tf.get(k) or [None, None])[1] for k in key], index=d.index), errors="coerce")
    d["lightning_risk"], lt = live_lightning_risk(d, date, art["calib"], dry=True)
    d["acq_date"] = str(date)[:10]
    try:
        n = live_station_night(d, date)
        night = {"stations_known": round(float(np.mean(~np.isnan(n[50.0]))), 3)}
    except Exception as e:  # unknown, as in training when no station reported
        n = {50.0: np.full(len(d), np.nan), 150.0: np.full(len(d), np.nan)}
        night = {"error": type(e).__name__}
        log.warning("v4 shadow: overnight station thunder fetch failed: %s", type(e).__name__)
    k = list(zip(d["lat"].astype(float).round(4), d["lon"].astype(float).round(4), d["acq_date"].astype(str).str[:10]))
    v4_dev31._NIGHT.update({x: (n[50.0][i], n[150.0][i]) for i, x in enumerate(k)})
    p = np.asarray(m.predict(d), float)
    region = gates.region_of(d["lat"].astype(float).values, pd.to_numeric(d["elevation"]).values)
    clim = art["climatology"]  # a region with no development controls uses every control row ("all")
    pct = np.array([np.interp(pi, clim.get(r, clim["all"]), np.arange(101)) for pi, r in zip(p, region)])
    info = {"version": art["meta"]["version"], "static_file": static, "lightning": lt, "night_thunder": night,
            "outbreak_tiles": int(np.sum(np.nan_to_num(n[150.0]) >= 0.5))}
    d["night_thunder"], d["night_thunder_150"] = n[50.0], n[150.0]
    return d[input_columns(m)].assign(probability=p, percentile=pct), info
