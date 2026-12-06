"""v4.0 shadow scoring in the live grid build (2026-12-05). Scores every tile with the frozen dev.31 artifact
(models/v4_dev31.pkl, ml/v4_artifact.py) beside the live model; never shown. The tile log keeps its probability
next to the NWS Red Flag record, which decides the 06:00 equal-alarm-budget test prospectively (owner 2026-12-05).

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


def score(raw, date, art=None):
    """Live tiles -> (DataFrame probability / percentile / night_thunder_150, info)."""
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
    return pd.DataFrame({"probability": p, "percentile": pct, "night_thunder": n[50.0], "night_thunder_150": n[150.0],
                         "grass_share": d["grass_share"].values, "shrub_share": d["shrub_share"].values}, index=d.index), info
