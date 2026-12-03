"""v3.9 production artifact: the case-crossover model (which place x which day x will it grow) with four new
inputs, each from two sources. Evaluated as candidate V39d (docs/research/v3.6-v3.7-findings.md): 34 of 35 wins
vs the seven official systems; raw PR-AUC vs the Burning Index ties.

  years_since_fire  (place, growth)       CAL FIRE + NIFC perimeters, earlier years only
  rh_max_overnight  (place, day, growth)  training: gridMET rmax + ERA5-Land night max; live: RTMA + Open-Meteo
  wet_pct           (place, day, growth)  gridMET + PRISM, last completed Oct-Apr % of normal
  tree_stress       (place, growth)       USFS LCMS class 12 + USFS aerial survey (2022+), 5 prior years

Training follows the shipped v3.7 pattern: evaluated first, then fitted on every row (locked tests included).
Calibration: capped isotonic on the evaluated out-of-fold V39d scores, kept in rank order (iso_keep_order).

  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.v39 train --out ml/models/v39_ab.pkl
"""
import argparse
import datetime as dt
import json
import os

import joblib
import numpy as np
import pandas as pd

from ml import gates, train_ab as T
from ml.absolute_risk import _logit

B = "/home/cohedo/firescope_backfill"  # research backfill files (training only; never read by the live path)
ARTIFACT = os.path.join(os.path.dirname(__file__), "models", "v39_ab.pkl")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "v39_static")
BETA = 3.0
PLACE_CTL = ("spatial", "same_season")
DAY_CTL = ("same_place", "same_place_day")
NEW = ["years_since_fire", "rh_max_overnight", "wet_pct", "tree_stress"]
NEW_CST = [0, -1, 0, 0]
PARTS = {"years_since_fire": ("place", "growth"), "rh_max_overnight": ("place", "day", "growth"),
         "wet_pct": ("place", "growth"), "tree_stress": ("place", "growth")}  # V39f: seasonal rain out of the day model
CAP = 0.003
if os.environ.get("V39_PARTS"):  # research override (tie loop), e.g. '{"wet_pct": ["place", "growth"]}'
    PARTS = {**PARTS, **{k: tuple(v) for k, v in json.loads(os.environ["V39_PARTS"]).items()}}


def _key(d):
    return d["lat"].astype(float).round(4).astype(str) + "|" + d["lon"].astype(float).round(4).astype(str) + "|" + d["acq_date"].astype(str)


def training_add_fn():
    """The exact V39d input construction (v39d_chain.sh), from the research backfill files."""
    from ml.fire_history import years_since_fire
    rd = lambda a, b: pd.concat([pd.read_csv(f"{B}/{a}"), pd.read_csv(f"{B}/{b}")])
    R, W, L, I = rd("x_rhmax.csv", "x_rhmax_growth.csv"), rd("x_wet.csv", "x_wet_growth.csv"), \
        rd("x_lcms.csv", "x_lcms_growth.csv"), rd("x_ids.csv", "x_ids_growth.csv")
    W["w"] = W[["gridmet_wet_pct", "prism_wet_pct"]].mean(axis=1)
    RM, WM = dict(zip(_key(R), R["era5l_rhmax_night"])), dict(zip(_key(W), W["w"]))
    LM, IM = dict(zip(_key(L), L["lcms_stress_5y"])), dict(zip(_key(I), I["ids_mortality_5y"]))

    def add(df):
        k = _key(df)
        df["years_since_fire"] = years_since_fire(df)
        g = pd.to_numeric(df.get("gridmet_rmax"), errors="coerce")
        df["rh_max_overnight"] = pd.concat([g, k.map(RM).astype(float)], axis=1).mean(axis=1)
        df["wet_pct"] = k.map(WM).astype(float)
        df["tree_stress"] = pd.concat([k.map(LM).astype(float), k.map(IM).astype(float)], axis=1).mean(axis=1)
        return df
    return add


class CaseCrossover:
    """place model + BETA x day model + log growth model -> raw score; calibrated by a stored, rank-keeping
    isotonic step function. predict_proba matches the v3.5-v3.7 artifact interface (pi is unused)."""

    def __init__(self, a, b, cols, cst):
        ct, fire = a["control_type"].fillna("").values, a["fire"].values == 1
        cc = lambda part: ([c for c in cols if not (c in PARTS and part not in PARTS[c])],
                           [k for c, k in zip(cols, cst) if not (c in PARTS and part not in PARTS[c])])
        self.cols = list(cols)
        self.p = T._fit(a[fire | np.isin(ct, PLACE_CTL)], "fire", *cc("place"))
        self.d = T._fit(a[fire | np.isin(ct, DAY_CTL)], "fire", *cc("day"))
        self.b = T._fit(b, "large", *cc("growth"))
        self.iso = None

    def raw(self, X):
        X = pd.DataFrame(np.asarray(X, float), columns=self.cols)
        clip = lambda p: np.clip(p, 1e-9, 1 - 1e-9)
        part = lambda f: clip(f[0].predict_proba(f[1].transform(X[f[2]].values))[:, 1])
        return _logit(part(self.p)) + BETA * _logit(part(self.d)) + np.log(part(self.b))

    def calibrate(self, s, y, w):
        from sklearn.isotonic import IsotonicRegression
        ok = ~np.isnan(s)
        self.iso = IsotonicRegression(out_of_bounds="clip", y_min=1e-7, y_max=CAP).fit(s[ok], y[ok], sample_weight=w[ok])

    def predict_proba(self, X, pi=None):
        s = self.raw(X)
        p = self.iso.predict(s) * (1.0 + 1e-6 / (1.0 + np.exp(-s)))  # iso_keep_order: ranking kept
        return np.c_[1 - p, p]


def live_columns(df, date):
    """The four v3.9 inputs for live tiles: yearly per-tile file (scripts/v39_static_tiles.py) + overnight humidity
    = mean of RTMA night max (00-07 PT) and Open-Meteo daily max RH (lag-matched sources; parity checked)."""
    path = os.path.join(STATIC_DIR, f"tiles_{date.year}.json")
    if not os.path.exists(path):  # e.g. January before the new year's file: last year's values, never blanks
        path = os.path.join(STATIC_DIR, f"tiles_{date.year - 1}.json")
    st = json.load(open(path))["tiles"] if os.path.exists(path) else {}
    for c in ("years_since_fire", "wet_pct", "tree_stress"):
        df[c] = [(st.get(f"{la:.1f},{lo:.1f}") or {}).get(c, np.nan) for la, lo in zip(df["lat"], df["lon"])]
    srcs = [pd.to_numeric(df[c], errors="coerce") for c in ("rtma_rh_max_night", "om_rh_max") if c in df]
    df["rh_max_overnight"] = pd.concat(srcs, axis=1).mean(axis=1) if srcs else np.nan
    return df, os.path.basename(path)


_loaded = {}


BLEND_W = 0.5  # V39g: fixed in advance, never tuned on the locked test


def blend(art, s39, p37):
    """V39g: v3.9's ranking mapped to v3.7's probability level (reference tables from the training rows), kept in
    v3.9's order, then a fixed 50/50 average with the live v3.7 probability."""
    b = art["blend"]
    q = np.clip(np.searchsorted(b["ref_s"], s39) / len(b["ref_s"]), 0, 1)
    p39q = np.quantile(b["ref_p37"], q) * (1 + 1e-6 / (1 + np.exp(-np.asarray(s39, float))))
    return b["w"] * p39q + (1 - b["w"]) * np.asarray(p37, float)


def score(raw, date, p37=None, art=None):
    """Live tiles -> (DataFrame probability / percentile, info dict). Same percentile scale as v3.5-v3.7.
    p37: the live v3.7 probability for the same rows (the grid build has it); computed here if not given."""
    art = art or load()  # the switch's artifact (or a shadow candidate's, F1). 2026-12-02: this loaded v39_ab.pkl directly and shared load()'s cache, so a
    m = art["model"]  # grid build that ran before any what-if scored the map with v3.9's artifact under the v3.10 label
    d = T.build_inputs(raw.copy(), art["weights"])
    d, static = live_columns(d, date)
    if "grass_share" in m.cols:  # F1 shadow candidate: fuel type per tile (models/tile_fuel_v1.json, same definition as training)
        tf = json.load(open(os.path.join(os.path.dirname(ARTIFACT), "tile_fuel_v1.json")))["tiles"]
        key = [f"{la:.1f},{lo:.1f}" for la, lo in zip(d["lat"].astype(float), d["lon"].astype(float))]
        d["grass_share"] = [(tf.get(k_) or [None, None])[0] for k_ in key]
        d["shrub_share"] = [(tf.get(k_) or [None, None])[1] for k_ in key]
        d[["grass_share", "shrub_share"]] = d[["grass_share", "shrub_share"]].apply(pd.to_numeric, errors="coerce")
    X = d[m.cols].values.astype(float)
    if "blend" in art:
        if p37 is None:
            from ml import v35
            p37 = v35.score(raw).probability.values
        p = blend(art, m.raw(X), p37)
    else:
        p = m.predict_proba(X)[:, 1]
    lt = None
    if "lightning" in art:  # v3.15: P = 1 - (1 - P_v3.10)(1 - P_L), lightning risk from the two live sources
        from ml.thunder_risk import live_lightning_risk
        L = art["lightning"]
        d["lightning_risk"], lt = live_lightning_risk(d, date, L["calib"], dry="spc_dry_thunder" in L["cols"])  # v3.17
        pl = L["model"].predict_proba(d[L["cols"]].apply(pd.to_numeric, errors="coerce").values)[:, 1]
        p = 1 - (1 - np.asarray(p, float)) * (1 - pl)
    p = np.asarray(p, float) * art.get("scale", 1.0)  # v3.18: level fitted on development years (climatology scaled alike)
    region = gates.region_of(d["lat"].values, pd.to_numeric(d["elevation"]).values)
    pct = np.array([np.interp(pi, art["climatology"][r], np.arange(101)) if r in art["climatology"] else np.nan
                    for pi, r in zip(p, region)])
    info = {"version": art["meta"]["version"], "static_file": static, "lightning": lt,
            "filled": {c: round(float(d[c].notna().mean()), 3) for c in NEW},
            "inputs_filled_mean": round(float(d[m.cols].notna().mean(axis=1).mean()), 3)}
    out = pd.DataFrame({"probability": p, "percentile": pct}, index=d.index)
    for c in NEW + ([c for c in art["lightning"]["cols"] if c in ("lightning_risk", "spc_dry_thunder", "own_dry_thunder")] if "lightning" in art else []):  # live values of the newer inputs (tile details + sliders)
        out[c] = d[c].values
    return out, info


def load():
    """The case-crossover artifact serving the map: the one the live switch names (v3.10: v310_ab.pkl), else v3.9's."""
    if "a" not in _loaded:
        path = ARTIFACT
        try:
            from ml import v35
            name = json.load(open(v35.LIVE_SWITCH)).get("artifact")
            if name:
                path = os.path.join(os.path.dirname(ARTIFACT), os.path.basename(name))
        except (OSError, ValueError):
            pass
        _loaded["a"] = joblib.load(path)
    return _loaded["a"]


def train(out, scores=f"{B}/v39f_recipe_scores.npz"):
    from ml.input_weights_oof import _load
    weights = json.load(open(f"{B}/event_weights_v0.json"))["weights"]
    add = training_add_fn()
    d = pd.read_csv(f"{B}/merged_v38.csv", low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add(T.build_inputs(d, weights))
    g = pd.read_csv(f"{B}/growth_merged.csv", low_memory=False)
    g["control_type"] = ""
    g = pd.concat([add(T.build_inputs(g, weights)), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    drop = [c for c in os.environ.get("V39_DROP", "").split(",") if c]  # v3.10: inputs removed (fitter drops all-blank)
    for c in drop:
        d[c], g[c] = np.nan, np.nan
    a, b, _, _ = T.combined_rows(d, g)
    cols, cst = list(T.COLS) + NEW, list(T.CST) + NEW_CST
    model = CaseCrossover(a, b, cols, cst)  # every row, locked tests included (evaluated already)
    # calibration on the evaluated out-of-fold V39d scores (dev rows), the numbers the scoreboard judged
    _bi = T.build_inputs
    T.build_inputs = lambda x, w: add(_bi(x, w))
    try:
        dev, _ = _load(f"{B}/merged_v38.csv", f"{B}/growth_merged.csv", f"{B}/event_weights_v0.json")
    finally:
        T.build_inputs = _bi
    z = np.load(scores)
    assert (z["idx"] == dev.index.values).all(), "OOF scores do not line up with the dev rows"
    model.calibrate(z["with_"], dev["large_start"].values, T._population_weights(dev))
    # V39g blend tables: v3.9's evaluated out-of-fold scores -> the shipped v3.7's probabilities on the same rows
    from ml import v35
    a37 = joblib.load(v35.ARTIFACT)
    c37 = a37["model"]
    p37_of = lambda rows: c37.predict_proba(rows[c37.cols].values.astype(float), pi=T._row_pi(rows))[:, 1]
    ok = ~np.isnan(z["with_"])
    blend_tables = {"w": BLEND_W, "ref_s": np.sort(z["with_"][ok]).astype(np.float32),
                    "ref_p37": np.sort(p37_of(dev)).astype(np.float64), "base": os.path.basename(v35.ARTIFACT)}
    art_tmp = {"blend": blend_tables}
    ctrl = d[d["fire"] == 0]
    p = blend(art_tmp, model.raw(ctrl[cols].values), p37_of(ctrl))
    region = gates.region_of(ctrl["lat"].values, pd.to_numeric(ctrl["elevation"]).values)
    clim = {r: np.percentile(p[region == r], np.arange(101)).tolist() for r in np.unique(region)}
    meta = {"version": os.environ.get("V39_VERSION", "v3.9"), "kind": "case_crossover", "dropped_inputs": drop, "trained_at": dt.datetime.now().isoformat(timespec="seconds"),
            "rows_a": int(len(a)), "rows_b": int(len(b)), "cols": cols, "new_inputs": NEW, "parts": PARTS,
            "calibration": f"V39g: 0.5 x (v3.9 ranking mapped to {os.path.basename(v35.ARTIFACT)} probability level) + 0.5 x {os.path.basename(v35.ARTIFACT)}",
            "climatology_rows": {r: int((region == r).sum()) for r in clim}}
    joblib.dump({"model": model, "weights": weights, "climatology": clim, "meta": meta, "blend": blend_tables}, out, compress=3)
    print(json.dumps({k: v for k, v in meta.items() if k != "cols"}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "models", "v39_ab.pkl"))
    t.add_argument("--scores", default=f"{B}/v39f_recipe_scores.npz", help="evaluated OOF scores for calibration + blend tables")
    a = ap.parse_args()
    # import from the module, not __main__: pickle must record ml.v39.CaseCrossover, or the server cannot load it
    from ml.v39 import train as _train
    _train(a.out, a.scores)
