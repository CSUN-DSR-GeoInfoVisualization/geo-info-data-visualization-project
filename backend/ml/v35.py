"""FireScope v3.5: the shipped A x B model (Architecture v2), its daily live grid, tile lookup.

  train:  python -m ml.v35 train --data merged_v35.csv --growth growth_merged.csv
              --weights event_weights_v0.json --out ml/models/v35_ab.pkl
  live:   build_grid(date) inside the app (POST /api/research/admin/build-v35-grid, daily cron)

Risk = P(a wildfire that grows >= 1,000 acres starts in this 0.1-degree tile today), from
P_A(start) x P_B(large | start), calibrated, then shifted to the tile's region x month FPA FOD
start rate (A5e). Tiers are NFDRS-style percentile classes (Low < 60th, Moderate 60-80,
High 80-90, Very High 90-97, Extreme >= 97th) of that probability against ordinary days
(the no-fire training rows) in the same region. The display score maps those cut points onto
the site's 0.2 colour bands, so existing map colours and labels stay correct.
"""
import argparse
import datetime as dt
import json
import logging
import os

import joblib
import numpy as np
import pandas as pd

from ml import gates

logger = logging.getLogger(__name__)
_MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
# newest shipped A x B release; the previous artifact stays on disk as the rollback (gate 12)
ARTIFACT = next(p for p in (os.path.join(_MODELS, "v37_ab.pkl"), os.path.join(_MODELS, "v36_ab.pkl"), os.path.join(_MODELS, "v35_ab.pkl")) if os.path.exists(p))
TILE_STATIC = os.path.join(_MODELS, "tile_static_v1.json")  # B2 human + power-line inputs per tile (static layers)
GRID_KEY = "v35_grid"
GRID_MAX_AGE_H = 36
PROGRESS = {}  # {"stage", "done", "total", "started_at", "updated_at", "error"}: read by /admin/v35-status


def _progress(stage, done=0, total=0):
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    PROGRESS.update(stage=stage, done=done, total=total, updated_at=now)
    PROGRESS.setdefault("started_at", now)
V35_INPUTS = ("gust_event", "offshore_event", "rh_min_event", "vpd_max_event", "rain_7d", "fm100", "fm1000",
              "temp_anom", "rh_anom", "soil", "slope", "southness", "built", "pop_log", "road_m", "tline_m", "wildland", "veg_anom")
PCT_CUTS = [0, 60, 80, 90, 97, 100]          # percentile class edges (Ido, 2026-11-26)
DISPLAY = [0, 0.2, 0.4, 0.6, 0.8, 1.0]       # the site's Low/Moderate/High/Very High/Extreme bands


def display_score(pct):
    """Percentile (0-100) -> 0-1 score whose 0.2 bands are exactly the percentile classes."""
    return float(np.interp(pct, PCT_CUTS, DISPLAY))


def train(data, growth, weights_path, out):
    from ml import train_ab as T
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, _, _ = T.combined_rows(d, g)
    comb = T.fit_combined(a, b)  # shipped model: every row, locked test included (evaluated already)
    # climatology = every no-fire row (29k matched, random-spot, same-season days), not only the
    # 6.6k paired with confirmed fires (fire-season-biased: ordinary days read as Low, 2026-11-28).
    # shortcut: region-level, sampled days; upgrade to per-tile year-round score history (A6b).
    ctrl = d[d["fire"] == 0]
    p = comb.predict_proba(ctrl[comb.cols].values, pi=T._row_pi(ctrl))[:, 1]
    region = gates.region_of(ctrl["lat"].values, pd.to_numeric(ctrl["elevation"]).values)
    clim = {r: np.percentile(p[region == r], np.arange(101)).tolist() for r in np.unique(region)}
    meta = {"version": os.path.basename(out).split("_")[0].replace("v3", "v3."), "trained_at": dt.datetime.now().isoformat(timespec="seconds"),
            "rows_a": int(len(a)), "rows_b": int(len(b)), "cols": comb.cols,
            "climatology_rows": {r: int((region == r).sum()) for r in clim}}
    joblib.dump({"model": comb, "weights": weights, "climatology": clim, "meta": meta}, out, compress=3)
    print(json.dumps(meta, indent=1))


_loaded = {}


def load():
    if "a" not in _loaded:
        _loaded["a"] = joblib.load(ARTIFACT)
    return _loaded["a"]


def score(rows):
    """rows: DataFrame with lat, lon, elevation, acq_date and the raw source columns ->
    DataFrame of probability, percentile, risk_score (display), label."""
    from ml import train_ab as T
    from ml.inference import risk_label
    art = load()
    d = T.build_inputs(rows.copy(), art["weights"])
    comb = art["model"]
    p = comb.predict_proba(d[comb.cols].values.astype(float), pi=T._row_pi(d))[:, 1]
    region = gates.region_of(d["lat"].values, pd.to_numeric(d["elevation"]).values)
    pct = np.array([np.interp(pi, art["climatology"][r], np.arange(101)) if r in art["climatology"] else np.nan
                    for pi, r in zip(p, region)])
    disp = np.array([display_score(x) if np.isfinite(x) else 0.0 for x in pct])
    return pd.DataFrame({"probability": p, "percentile": pct, "risk_score": disp,
                         "label": [risk_label(x) for x in disp]}, index=d.index)


# Researcher sliders (2026-11-29): every input the live model uses, nothing decorative. Ranges are
# the 0.5th-99.5th percentile of the training rows (rounded out); units are the model's own scale.
WHAT_IF_INPUTS = [
    # key, label, unit, min, max, step, group. Bounds are physical (they validate requests, and a
    # zone's own live value must always fit); the training rows' 0.5-99.5 % span sits well inside.
    ("gust_event", "Peak gust", "m/s", 0, 45, 0.5, "wind"),
    ("offshore_event", "Offshore wind push", "m/s", -20, 30, 0.5, "wind"),
    ("wind", "Wind, 7-day mean", "m/s", 0, 25, 0.1, "wind"),
    ("air_temp_encoded", "Air temperature", "K x 50", 12900, 16300, 10, "heat"),
    ("temp_anom", "Temperature vs normal", "°C", -20, 20, 0.1, "heat"),
    ("vpd_max_event", "Peak drying power (VPD)", "kPa", 0, 12, 0.05, "heat"),
    ("rh_min_event", "Lowest humidity", "%", 0, 100, 1, "moisture"),
    ("humidity", "Humidity, 7-day mean", "%", 0, 100, 1, "moisture"),
    ("rh_anom", "Humidity vs normal", "pts", -60, 60, 1, "moisture"),
    ("fm100", "100-hour fuel moisture", "%", 0, 40, 0.5, "moisture"),
    ("fm1000", "1000-hour fuel moisture", "%", 0, 40, 0.5, "moisture"),
    ("kbdi", "Drought (KBDI)", "0-800", 0, 800, 5, "moisture"),
    ("soil", "Soil moisture", "m³/m³", 0, 0.6, 0.01, "moisture"),
    ("rain_7d", "Rain, last 7 days", "mm", 0, 400, 1, "moisture"),
    ("evi", "Vegetation greenness (EVI)", "0-1", -0.2, 1, 0.01, "vegetation"),
    ("veg_anom", "Greenness vs normal", "NDVI", -1, 1, 0.01, "vegetation"),
    ("elevation", "Elevation", "m", -100, 4500, 10, "terrain"),
    ("slope", "Slope", "°", 0, 80, 1, "terrain"),
    ("southness", "Sun exposure (aspect)", "-1 north .. +1 south", -1, 1, 0.05, "terrain"),
    ("wildland", "Wildland share", "0-1", 0, 1, 0.05, "human"),
    ("built", "Built-up area", "0-1", 0, 1, 0.01, "human"),
    ("pop_log", "People within 1 km", "log(1+n)", 0, 12, 0.1, "human"),
    ("road_m", "Nearest road", "m", 0, 20000, 10, "human"),
    ("tline_m", "Nearest transmission line", "m", 0, 20000, 100, "human"),
    # v3.9 inputs (shown only when v3.9 is the live model)
    ("rh_max_overnight", "Overnight humidity recovery", "%", 0, 100, 1, "moisture"),
    ("wet_pct", "Last winter's rain vs normal", "%", 0, 400, 5, "moisture"),
    ("tree_stress", "Stressed or dying trees nearby", "0-1", 0, 1, 0.01, "vegetation"),
    ("lightning_risk", "Lightning risk today (storm outlook + recent thunder)", "0-1", 0, 1, 0.01, "lightning"),
    ("spc_dry_thunder", "Dry thunderstorms forecast (SPC fire weather outlook)", "0 none, 1 isolated, 2 scattered", 0, 2, 1, "lightning"),
    ("own_dry_thunder", "Thunder on a dry day (storm outlook x low humidity)", "0-6", 0, 6, 0.1, "lightning"),
    ("years_since_fire", "Years since this place last burned", "years", 0, 100, 1, "vegetation"),
    # v4.0 inputs (shown only when v4.0 is the live model)
    ("night_thunder", "Thunder overnight within 50 km (airport stations)", "0-1 share of stations", 0, 1, 0.05, "lightning"),
    ("night_thunder_150", "Thunder overnight within 150 km (how widespread)", "0-1 share of stations", 0, 1, 0.05, "lightning"),
    ("grass_share", "Grass fuel share", "0-1", 0, 1, 0.05, "vegetation"),
    ("shrub_share", "Shrub fuel share", "0-1", 0, 1, 0.05, "vegetation"),
]


def grid_to_csv(grid):
    """Daily tile log (D13a, Ido 2026-11-29: keep daily data for every input). One row per tile:
    build identity, outputs, every live-model input exactly as scored, and the official indices."""
    import csv
    import io
    keys = [k for k, *_ in WHAT_IF_INPUTS]
    official = ["erc", "bi", "fm100", "fm1000"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "built_at", "model", "lat", "lon", "label", "probability", "percentile", "risk_score",
                "inputs_filled"] + keys + [f"official_{k}" for k in official] + ["rfw_event", "rfw_onset", "rfw_ends"]
               + ["cand_model", "cand_probability", "cand_percentile"]
               + ["v4_model", "v4_probability", "v4_percentile", "v4_night_thunder_150"])
    for tile, t in sorted(grid.get("tiles", {}).items()):
        la, lo = tile.split(",")
        vals = {**(t.get("features") or {}), **(t.get("inputs") or {})}
        w.writerow([grid.get("date"), grid.get("built_at"), t.get("scored_by", grid.get("model")), la, lo, t.get("label"),
                    t.get("probability"), t.get("percentile"), t.get("risk_score"), t.get("inputs_filled")]
                   + ["" if vals.get(k) is None else vals[k] for k in keys]
                   + ["" if (t.get("official") or {}).get(k) is None else t["official"][k] for k in official]
                   + (t.get("rfw") or ["", "", ""])
                   + ([(grid.get("candidate") or {}).get("version", ""), *t["cand"]] if t.get("cand") else ["", "", ""])
                   + ([(grid.get("v4_shadow") or {}).get("version", ""), *t["v4"]] if t.get("v4") else ["", "", "", ""]))
    return buf.getvalue()


def what_if_meta():
    """Slider metadata for the live artifact: only inputs the model uses, with its direction rule
    (+1 risk never falls as the input rises, -1 never rises, 0 free)."""
    from ml import train_ab as T
    if v4_serves(dt.date.today()):
        from ml import v4_dev31
        m = _v4_artifact()["model"]
        m = getattr(m, "base", m)  # dev.34 (live 2026-12-13) wraps a dev.31 model; its size head uses the same inputs
        cols = set(m.cc.cols) | set(m.light.cols)
        extra = {**dict(v4_dev31.EXTRA), "lightning_risk": 1, "spc_dry_thunder": 1, "own_dry_thunder": 1, "night_thunder": 1}
    elif live_model(dt.date.today()) in CASE_CROSSOVER:
        from ml import v39
        a39 = v39.load()
        cols = set(a39["model"].cols) - set(a39["meta"].get("dropped_inputs") or [])  # v3.10: no road_m slider
        extra = dict(zip(v39.NEW, v39.NEW_CST))
        if "lightning" in a39:  # v3.15: the lightning part's inputs are sliders too (direction: lightning risk +1)
            cols |= set(a39["lightning"]["cols"]); extra.update({"lightning_risk": 1, "spc_dry_thunder": 1, "own_dry_thunder": 1})
    else:
        cols, extra = set(load()["model"].cols), {}
    return [{"key": k, "label": lb, "unit": u, "min": lo, "max": hi, "step": st, "group": g,
             "direction": T.CST[T.COLS.index(k)] if k in T.COLS else extra.get(k, 0)}
            for k, lb, u, lo, hi, st, g in WHAT_IF_INPUTS if k in cols]


def clean_what_if(lat, raw):
    """Validate a what-if request at the trust boundary -> (lat, inputs, error message or None).
    Every key must be a live-model input; every value a finite number inside its slider range."""
    import math
    try:
        lat = float(lat)
    except (TypeError, ValueError):
        return None, None, "lat is required"
    if not 32.0 <= lat <= 42.5:
        return None, None, "lat must be inside California"
    if not isinstance(raw, dict) or not raw:
        return None, None, "inputs must be an object of model inputs"
    meta = {m["key"]: m for m in what_if_meta()}
    out = {}
    for k, v in raw.items():
        if k not in meta:
            return None, None, f"unknown input: {k}"
        if v is None:
            continue  # blank: the model handles it
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None, None, f"{k} must be a number"
        if not math.isfinite(x) or x < meta[k]["min"] or x > meta[k]["max"]:
            return None, None, f"{k} must be between {meta[k]['min']} and {meta[k]['max']}"
        out[k] = x
    return lat, out, None


def what_if(lat, inputs, date=None):
    """Researcher what-if (2026-11-29): score the LIVE artifact on a zone's 24 model inputs with any
    of them changed, the same way the map scores a tile (base rate for the row's region x month,
    percentile against that region's ordinary days, display % risk, tier). inputs: {model column:
    value}; a missing column stays blank (the model handles blanks). Returns the same keys as a tile."""
    from ml import train_ab as T
    from ml.inference import risk_label
    art = load()
    comb = art["model"]
    day = str(date or dt.date.today())
    if v4_serves(day):  # v4.0 serves the map: same artifact, region climatology and display mapping as build_grid
        from ml import v4_dev31
        a4 = _v4_artifact()
        m = a4["model"]
        b31 = getattr(m, "base", m)  # dev.34 wraps a dev.31 model; its size head uses the same inputs
        need = set(b31.cc.cols) | set(b31.light.cols) | set(b31.m37.cols)
        # lon 0.0 is outside California, so this key never collides with a map tile's overnight-thunder entry
        row = pd.DataFrame([{**{c: inputs.get(c, np.nan) for c in need}, "lat": float(lat), "lon": 0.0, "acq_date": day}])
        row["elevation"] = pd.to_numeric(row.get("elevation"), errors="coerce").fillna(0.0)
        v4_dev31._NIGHT[(round(float(lat), 4), 0.0, day)] = (inputs.get("night_thunder", np.nan), inputs.get("night_thunder_150", np.nan))
        p = float(np.asarray(m.predict(row), float)[0])
        region = gates.region_of(row["lat"].values, row["elevation"].values)[0]
        pct = float(np.interp(p, a4["climatology"].get(region, a4["climatology"]["all"]), np.arange(101)))
        disp = display_score(pct) if np.isfinite(pct) else 0.0
        return {"probability": float(f"{p:.4g}"), "percentile": round(pct, 1), "risk_score": round(disp, 4),
                "label": risk_label(disp), "region": str(region), "model": "v4.0"}
    live = live_model(dt.date.fromisoformat(day))
    if live in CASE_CROSSOVER:  # the map's model: v3.9/v3.10 blend and percentiles
        from ml import v39
        a39 = v39.load()
        m39 = a39["model"]
        row = pd.DataFrame([{**{c: inputs.get(c, np.nan) for c in set(m39.cols) | set(comb.cols)},
                             "lat": float(lat), "lon": np.nan, "acq_date": day}])
        row["elevation"] = pd.to_numeric(row.get("elevation"), errors="coerce").fillna(0.0)
        p37 = comb.predict_proba(row[comb.cols].values.astype(float), pi=T._row_pi(row))[:, 1]
        p = float(v39.blend(a39, m39.raw(row[m39.cols].values.astype(float)), p37)[0])
        if "lightning" in a39:  # v3.15 lightning part on the same inputs (blank lightning risk = unknown)
            L = a39["lightning"]
            lr = pd.DataFrame([{c: inputs.get(c, np.nan) for c in L["cols"]}]).apply(pd.to_numeric, errors="coerce")
            p = 1 - (1 - p) * (1 - float(L["model"].predict_proba(lr[L["cols"]].values)[:, 1][0]))
        p = p * a39.get("scale", 1.0)  # v3.18 level calibration (climatology in the artifact is scaled alike)
        region = gates.region_of(row["lat"].values, row["elevation"].values)[0]
        pct = float(np.interp(p, a39["climatology"][region], np.arange(101))) if region in a39["climatology"] else float("nan")
        disp = display_score(pct) if np.isfinite(pct) else 0.0
        return {"probability": float(f"{p:.4g}"), "percentile": round(pct, 1), "risk_score": round(disp, 4),
                "label": risk_label(disp), "region": str(region), "model": live}
    row = pd.DataFrame([{**{c: inputs.get(c, np.nan) for c in comb.cols},
                         "lat": float(lat), "lon": np.nan, "acq_date": day}])
    row["elevation"] = pd.to_numeric(row.get("elevation"), errors="coerce").fillna(0.0)
    p = float(comb.predict_proba(row[comb.cols].values.astype(float), pi=T._row_pi(row))[:, 1][0])
    region = gates.region_of(row["lat"].values, row["elevation"].values)[0]
    pct = float(np.interp(p, art["climatology"][region], np.arange(101))) if region in art["climatology"] else float("nan")
    disp = display_score(pct) if np.isfinite(pct) else 0.0
    return {"probability": float(f"{p:.4g}"), "percentile": round(pct, 1), "risk_score": round(disp, 4),
            "label": risk_label(disp), "region": str(region), "model": art["meta"].get("version")}


def _gridmet_rain_7d(date_str, points):
    """7-day precipitation sum (mm) from gridMET: the live second rain source (training's
    MERRA-2 is ~weeks behind real time). shortcut: different source than training's merra2 slot,
    same definition; parity measured once MERRA-2 catches up (gate 11 known issue)."""
    from ml.fire_danger import _ee, _reduce
    ee = _ee()
    t = dt.date.fromisoformat(date_str)
    img = (ee.ImageCollection("IDAHO_EPSCOR/GRIDMET").filterDate(str(t - dt.timedelta(days=6)), str(t + dt.timedelta(days=1)))
           .select("pr").sum())
    out = {}
    for c0 in range(0, len(points), 500):
        out.update(_reduce(img, points[c0:c0 + 500], 4000))
    return {k: v.get("pr") for k, v in out.items()}


def _latest(fn, date, back=3):
    """Earth Engine products publish with a lag: try date, then earlier days."""
    for k in range(back + 1):
        try:
            r = fn(str(date - dt.timedelta(days=k)))
            if r and any(r.values()):
                return r
        except Exception as e:
            logger.info("v35 grid: %s not ready for %s (%s)", getattr(fn, "__name__", fn), date - dt.timedelta(days=k), e)
    return {}


def _gridmet_or_terrain(date, pts):
    """gridMET (+ terrain) for the newest published day; when gridMET is late past the lookback,
    still return the static slope/aspect so terrain inputs never go blank with it (2026-12-21)."""
    from ml import fire_danger as fd
    gm = _latest(lambda s: _chunked(lambda p: fd.gridmet_at(s, p), pts), date)
    if gm:
        return gm
    logger.warning("v35 grid: gridMET not published for %s or the 3 days before; terrain only", date)
    try:
        return _chunked(fd.terrain_at, pts)
    except Exception as e:
        logger.warning("v35 grid: terrain unavailable: %s", e)
        return {}


def _chunked(fn, points):
    out = {}
    for c0 in range(0, len(points), 500):
        out.update(fn(points[c0:c0 + 500]))
    return out


def raw_grid(date, get_feature, fuel=None, power=None):
    """Every raw source column for each California land tile on `date`, same definitions as
    the training rows. get_feature(lat, lon, name) is the server's cached reader, already
    wrapped in an app context for worker threads (passed in so this module has no Flask
    dependency). fuel: {"lat,lon" 0.5-degree cell: era5_fm100/1000} from an earlier build today,
    else fetched here. Returns (rows, fuel) so the caller can cache fuel for the day."""
    from concurrent.futures import ThreadPoolExecutor
    from ml import fire_danger as fd
    from ml import live_features as L
    tiles = L.land_tiles()
    pts = [(str(i), la, lo) for i, (la, lo) in enumerate(tiles)]
    ds = str(date)
    df = pd.DataFrame({"lat": [t[0] for t in tiles], "lon": [t[1] for t in tiles], "acq_date": ds, "control_type": ""})

    def one(args):
        (la, lo), k = args
        try:
            return get_feature(la, lo, k)
        except Exception:
            return np.nan

    def fetch_all(points, name, workers=16):
        out = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for i, v in enumerate(ex.map(one, [(p, name) for p in points])):
                out.append(v)
                if i % 200 == 0:
                    _progress(f"features:{name}", i, len(points))
        return out
    df["evi"] = fetch_all(tiles, "evi")
    df["elevation"] = fetch_all(tiles, "elevation")
    cells = sorted({L.cell_of(*t) for t in tiles})
    # KBDI is cached per 0.25-degree cell: ask once per cell, not per tile (16 threads asking the
    # same cell raced each other into NASA POWER's ~90/min limit, 2026-11-28)
    # paced below NASA POWER's ~90/min (16 threads made 341 429s that then burned the Open-Meteo
    # fallback, 2026-11-28): 2 workers x ~1 s/request ~ 60-100/min, cached 24 h after the first fill
    kb = dict(zip(cells, fetch_all(cells, "kbdi", workers=2)))
    df["kbdi"] = [kb.get(L.cell_of(*t), np.nan) for t in tiles]
    _progress("weather", 0, len(cells))
    budget = {}  # one Open-Meteo pacing budget for the whole build
    cw = L.cell_weather(cells, ds, state=budget)
    for k in ("air_temp_encoded", "wind", "humidity", "om_rh_max"):
        df[k] = [cw.get(L.cell_of(*t), {}).get(k, np.nan) for t in tiles]

    _progress("earth-engine")
    rt = L.rtma_event_grid(ds, tiles)
    for k in ("rtma_gust_event", "rtma_offshore_event", "rtma_rh_min_event", "rtma_vpd_max_event", "rtma_rh_max_night"):
        df[k] = [rt.get(i, {}).get(k, np.nan) for i in range(len(tiles))]
    corr_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "forecast_correction_v0.json")
    corr = json.load(open(corr_path))
    if fuel is None:
        cells05 = sorted({L.cell05_of(*t) for t in tiles})
        fuel = {f"{c[0]},{c[1]}": v for c, v in L.cell_fuel(cells05, ds, state=budget).items()}
    region = gates.region_of(df["lat"].values, pd.to_numeric(df["elevation"]).fillna(0).values)
    era = []
    for t, r in zip(tiles, region):
        c05 = L.cell05_of(*t)
        v = {k: x for k, x in cw.get(L.cell_of(*t), {}).items() if k.startswith("era5_")}
        v.update(fuel.get(f"{c05[0]},{c05[1]}", {}))
        era.append(L.apply_correction(v, r, corr))
    for k in L.CORRECTED:
        df[k] = [e.get(k, np.nan) for e in era]

    gm = _gridmet_or_terrain(date, pts)
    # soil sources publish with different lags (SMAP ~3 days, ERA5-Land ~5-7): each column takes
    # its own newest day, up to 10 days back, so the blend keeps >= 2 sources (2026-11-28)
    soil, need = {}, {"era5l_sm1", "era5l_sm2", "smap_sm"}
    for back in range(2, 12):
        if not need:
            break
        try:
            day = _chunked(lambda p: fd.soil_at(str(date - dt.timedelta(days=back)), p), pts)
        except Exception as e:
            logger.info("v35 grid: soil %s not ready (%s)", date - dt.timedelta(days=back), e)
            continue
        got = {c for v in day.values() for c in v}
        for k, v in day.items():
            soil.setdefault(k, {}).update({c: x for c, x in v.items() if c in need})
        need -= got
    norm = _chunked(lambda p: fd.normals_at(date.month, p), pts)
    # v3.7 veg_anom: the training reader for today's 16-day MODIS period (newest completed composite)
    _progress("vegetation")
    try:
        y, per = fd.veg_period(ds)
        veg = _chunked(lambda p: fd.veg_at(f"{y}-{per}", p), pts)
    except Exception as e:  # the build continues; the input stays blank and the failure log records it
        logger.warning("v35 grid: vegetation anomaly unavailable for %s: %s", ds, e)
        veg = {}
    rain = _latest(lambda s: _gridmet_rain_7d(s, pts), date)
    for i in range(len(tiles)):
        k = str(i)
        for src in (gm.get(k, {}), soil.get(k, {}), norm.get(k, {}), veg.get(k, {})):
            for c, v in src.items():
                if c != "k" and v is not None:
                    df.loc[i, c] = v
        df.loc[i, "merra2_rain_7d"] = rain.get(k, np.nan)
    if os.path.exists(TILE_STATIC):  # static B2 layers, built with the training readers (gate 11)
        st = json.load(open(TILE_STATIC))["tiles"]
        for c in sorted({c for v in st.values() for c in v}):
            df[c] = [st.get(f"{la:.1f},{lo:.1f}", {}).get(c, np.nan) for la, lo in tiles]
    if power:  # newest daily power-line distances (B2b) override the static snapshot
        for c in sorted({c for v in power.values() for c in v}):
            df[c] = [power.get(f"{la:.1f},{lo:.1f}", {}).get(c, df.at[i, c] if c in df else np.nan)
                     for i, (la, lo) in enumerate(tiles)]
    return df, fuel


LIVE_SWITCH = os.path.join(_MODELS, "live_model.json")
CASE_CROSSOVER = ("v3.9", "v3.10", "v3.15", "v3.16", "v3.17", "v3.18")  # v3.15 = v3.10 + lightning part (same code path)


def live_model(date):
    """Which model serves the map on `date`: the committed switch file (v3.9 promotion, 2026-12-01) or the A x B
    artifact. Deleting the file, or a 'from' date later than today, rolls back to v3.7 at the next build."""
    try:
        sw = json.load(open(LIVE_SWITCH))
        if sw.get("model") in CASE_CROSSOVER and str(date) >= sw.get("from", "9999"):
            return sw["model"]  # v3.9 or v3.10 (same case-crossover code path; artifact named in the switch)
    except (OSError, ValueError):
        pass
    return None


V4_SWITCH = os.path.join(_MODELS, "v4_shadow.json")
_V4 = {}


def v4_serves(date):
    """v4.0 serves the map from the 'live_from' date in v4_shadow.json (owner 2026-12-06). v3.18 (live_model) still
    scores first and stays on each tile, so a failed v4 scoring keeps v3.18 on the map. Removing live_from rolls back."""
    try:
        return str(date) >= json.load(open(V4_SWITCH)).get("live_from", "9999")
    except (OSError, ValueError):
        return False


def serve_v4(tiles, payload):
    """v4.0 serves the map: each tile scored by v4 takes its probability, percentile, tier and new inputs; the
    previous live values stay on the tile as 'prev' (rollback, comparison)."""
    from ml.inference import risk_label
    served = 0
    for t in tiles.values():
        if "v4" in t and np.isfinite(t["v4"][1]):
            t["prev"] = [t["probability"], t["percentile"], t["risk_score"], t["label"]]
            t["probability"], t["percentile"] = t["v4"][0], t["v4"][1]
            t["risk_score"] = round(float(display_score(t["percentile"])), 4)
            t["label"] = risk_label(t["risk_score"])
            t.setdefault("inputs", {}).update(t.get("v4_inputs") or {})  # popups show v4.0's own inputs
            served += 1
    payload["rollback"], payload["model"] = payload["model"], "v4.0"
    payload.setdefault("v4_shadow", {})["tiles_served"] = served
    return served


def serving_model(date):
    """The model name the map shows on `date`."""
    return "v4.0" if v4_serves(date) else live_model(date)


def _v4_artifact():
    if "a" not in _V4:
        import joblib
        _V4["a"] = joblib.load(os.path.join(_MODELS, json.load(open(V4_SWITCH))["artifact"]))
    return _V4["a"]


def build_grid(date, get_feature, fuel=None, power=None):
    """Score every tile -> (JSON-able payload for the endpoint cache, fuel cache for the day)."""
    PROGRESS.clear()
    _progress("starting")
    raw, fuel = raw_grid(date, get_feature, fuel, power)
    _progress("scoring")
    s = score(raw)
    art = load()
    cols = art["model"].cols
    from ml import train_ab as T
    built = T.build_inputs(raw.copy(), art["weights"])
    filled = pd.Series(np.isfinite(built[cols].to_numpy(dtype=float)).mean(axis=1), index=raw.index)
    tiles = {}
    for i, r in raw.iterrows():
        tiles[f"{r.lat:.1f},{r.lon:.1f}"] = {
            "risk_score": round(float(s.risk_score[i]), 4), "label": s.label[i],
            "probability": float(f"{s.probability[i]:.4g}"), "percentile": round(float(s.percentile[i]), 1),
            "scored_by": art["meta"].get("version", "v3.5"), "inputs_filled": round(float(filled[i]), 2),
            "features": {k: (None if pd.isna(r.get(k)) else float(r.get(k)))
                         for k in ("evi", "air_temp_encoded", "wind", "humidity", "elevation", "kbdi")},
            # v3.5 inputs as the model saw them (blended from >= 2 sources) + official indices for comparison
            "inputs": {k: (None if pd.isna(built.at[i, k]) else round(float(built.at[i, k]), 3))
                       for k in V35_INPUTS if k in built},
            "official": {k: (None if pd.isna(r.get(c)) else round(float(r.get(c)), 1))
                         for k, c in (("erc", "bench_erc"), ("bi", "bench_bi"),
                                      ("fm100", "gridmet_fm100"), ("fm1000", "gridmet_fm1000"))}}
    payload = {"date": str(date), "model": art["meta"].get("version", "v3.5"), "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "tiles": tiles, "inputs_filled_mean": round(float(filled.mean()), 3)}
    # v3.9 shadow (2026-12-01): scored beside the live model, never shown, until the gates promote it.
    # Compact [probability, percentile] per tile keeps the cached grid row small. Never fails the build.
    try:
        from ml import v39
        if os.path.exists(v39.ARTIFACT):
            _progress("v39-shadow")
            sh, info = v39.score(raw, date, p37=s.probability.values)
            for i, r in raw.iterrows():
                key = f"{r.lat:.1f},{r.lon:.1f}"
                if key in tiles and np.isfinite(sh.probability[i]):
                    tiles[key]["v39"] = [float(f"{sh.probability[i]:.4g}"), round(float(sh.percentile[i]), 1)]
            payload["v39_shadow"] = info
            live = live_model(date)
            if live in CASE_CROSSOVER:  # promoted: v3.9/v3.10 serves the map; v3.7's values stay on each tile (comparison + rollback)
                for i, r in raw.iterrows():
                    t = tiles.get(f"{r.lat:.1f},{r.lon:.1f}")
                    if not t or "v39" not in t:
                        continue
                    from ml.inference import risk_label
                    t["scored_by"] = live
                    t["v37"] = [t["probability"], t["percentile"], t["risk_score"], t["label"]]
                    t["probability"], t["percentile"] = t["v39"]
                    t["risk_score"] = round(float(display_score(t["percentile"])), 4)
                    t["label"] = risk_label(t["risk_score"])
                    t.setdefault("inputs", {}).update({c: (None if pd.isna(sh.at[i, c]) else round(float(sh.at[i, c]), 3))
                                                       for c in v39.NEW + ["lightning_risk", "spc_dry_thunder", "own_dry_thunder"] if c in sh})
                payload["model"] = live
                payload["rollback"] = art["meta"].get("version", "v3.7")
    except Exception as e:
        logger.warning("v35 grid: v3.9 shadow scoring failed: %s", e)
        payload["v39_shadow"] = {"error": str(e)[:200]}
    # F1 shadow candidate (2026-12-03): scored beside the live model, never shown; prospective confirmation on
    # labelled tile-days decides promotion. Never fails the build.
    try:
        cj = os.path.join(_MODELS, "candidate.json")
        if os.path.exists(cj):
            from ml import v39
            import joblib
            c = json.load(open(cj))
            _progress("candidate-shadow")
            sc, cinfo = v39.score(raw, date, p37=s.probability.values, art=joblib.load(os.path.join(_MODELS, c["artifact"])))
            n_ok = 0
            for i, r in raw.iterrows():
                t = tiles.get(f"{r.lat:.1f},{r.lon:.1f}")
                if t is not None and np.isfinite(sc.probability[i]):
                    t["cand"] = [float(f"{sc.probability[i]:.4g}"), round(float(sc.percentile[i]), 1)]; n_ok += 1
            payload["candidate"] = {"version": c["version"], "tiles_scored": n_ok, "artifact_version": cinfo.get("version")}
    except Exception as e:
        logger.warning("v35 grid: candidate shadow scoring failed: %s", e)
        payload["candidate"] = {"error": str(e)[:200]}
    # Score v4 alongside the fallback. Promote only valid tiles when the date switch is active.
    try:
        from ml import v4_live
        if os.path.exists(v4_live.SWITCH):
            _progress("v4-shadow")
            sc, info = v4_live.score(raw, date)
            # Stage the full input snapshot before promoting any v4 scores.
            values = sc.drop(columns=["probability", "percentile"]).astype(float)
            finite = np.isfinite(values)
            coverage = finite.mean(axis=1)
            records = values.astype(object).where(finite, None).to_dict("index")
            promoted = []
            for i, r in raw.iterrows():
                t = tiles.get(f"{r.lat:.1f},{r.lon:.1f}")
                if t is not None and np.isfinite(sc.probability[i]) and np.isfinite(sc.percentile[i]):  # NaN breaks the DB save
                    nt = sc.night_thunder_150[i]
                    t["v4"] = [float(f"{sc.probability[i]:.4g}"), round(float(sc.percentile[i]), 1),
                               "" if not np.isfinite(nt) else round(float(nt), 3)]
                    t["v4_inputs"] = {c: (None if not np.isfinite(sc.at[i, c]) else round(float(sc.at[i, c]), 3))
                                      for c in ("grass_share", "shrub_share", "night_thunder", "night_thunder_150")}
                    promoted.append((i, t))
            n_ok = len(promoted)
            payload["v4_shadow"] = {**info, "tiles_scored": n_ok}
            if v4_serves(date) and n_ok:
                serve_v4(tiles, payload)
                for i, t in promoted:
                    filled.at[i] = coverage.at[i]
                    t.update(scored_by="v4.0", inputs_filled=round(float(coverage.at[i]), 2), inputs=records[i])
    except Exception as e:
        logger.warning("v35 grid: v4 shadow scoring failed: %s", e)
        payload["v4_shadow"] = {"error": str(e)[:200]}
    payload["inputs_filled_mean"] = round(float(filled.mean()), 3)
    payload["red_flag"] = red_flag_record(tiles)
    return payload, fuel


def red_flag_record(tiles, alerts=None):
    """Ido 2026-12-03: record which NWS fire-weather alert covered each tile when this build ran, so the tile log holds a
    same-moment FireScope vs Red Flag comparison (what was public at build time, not reconstructed later).
    t["rfw"] = [event(s) or "none", earliest onset, latest end]. Blank = unknown: feed down, or an alert whose zone
    polygon did not resolve (an uncovered tile could still be inside it). Never fails the build.
    shortcut: tile centre point only, so a warning edge that clips a tile corner reads as "none"; upgrade to polygon
    overlap if the comparison ever needs partial-tile coverage."""
    try:
        from shapely.geometry import Point, shape
        if alerts is None:
            from services.ops_layers import compute_fire_weather_alerts
            alerts = compute_fire_weather_alerts()
        if alerts.get("status") == "down":
            return {"status": "down", "error": "NWS alerts feed down"}
        feats = alerts.get("features") or []
        complete = alerts.get("status") == "ok" and all(a.get("geometry") for a in feats)
        polys = [(shape(a["geometry"]), a) for a in feats if a.get("geometry")]
        covered = 0
        for key, t in tiles.items():
            la, lo = (float(v) for v in key.split(","))
            hit = [a for g, a in polys if g.covers(Point(lo, la))]
            if hit:
                covered += 1
                t["rfw"] = ["; ".join(sorted({a["event"] for a in hit})), min(a.get("onset") or "" for a in hit),
                            max((a.get("ends") or a.get("expires") or "") for a in hit)]
            elif complete:
                t["rfw"] = ["none", "", ""]
        return {"status": "ok" if complete else "partial", "alerts": len(feats), "tiles_covered": covered,
                "events": sorted({a["event"] for a in feats})}
    except Exception as e:
        logger.warning("v35 grid: Red Flag record failed: %s", e)
        return {"status": "error", "error": str(e)[:200]}


def lookup(grid, lat, lon):
    """Nearest scored tile to a point (zone centroid), within 0.3 degrees."""
    tiles = grid.get("tiles", {})
    la, lo = round(lat, 1), round(lon, 1)
    for r in range(4):
        for dla in np.arange(-r, r + 1) / 10:
            for dlo in np.arange(-r, r + 1) / 10:
                hit = tiles.get(f"{la + dla:.1f},{lo + dlo:.1f}")
                if hit:
                    return hit
    return None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("--data", required=True)
    t.add_argument("--growth", required=True)
    t.add_argument("--weights", required=True)
    t.add_argument("--out", default=ARTIFACT)
    a = ap.parse_args()
    train(a.data, a.growth, a.weights, a.out)
