"""Models A and B (Weather App Plan). Evaluation only: writes nothing but its report.

  A, "will a wildfire start here today": confirmed wildfires (label_class, Ido
     2026-11-26) vs same-place, same-season and burnable random-spot controls.
  B, "will this fire grow large": each mapped fire at its first detection
     (growth set) plus small unmapped confirmed detections; large = >= LARGE_ACRES.

Inputs are built from raw per-source columns at load time, each needing >= 2
sources (else blank): event-day weather, dead fuel moisture (gridMET + our
NFDRS), temperature/humidity vs normal (ERA5-Land + PRISM normals), soil
moisture (ERA5-Land + SMAP, 2015+), terrain. Reference systems (bench_*) are
benchmarks only. A locked test set (LOCKED_YEARS + LOCKED_REGION) is never used
for selection and is scored once.

  python -m ml.train_ab --data merged.csv [--growth growth.csv] [--weights event_weights.json]
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score, brier_score_loss

from ml import gates
from ml.backfill_matched import NLCD_WILDLAND
from ml.train_monotonic import train_monotonic, FEATURE_COLS, MIN_INPUT_EFFECT, tier_report, tier_failures
from routes.ml_ingest import EVENT_KEYS, WEATHER_SOURCES

WEATHERAPP = "ml/training_data/weather_app_plan/california_weatherapp.csv"
GROWTH = "ml/training_data/weather_app_plan/california_growth.csv"
LARGE_ACRES = 1000
GUST_PAIRS_FROM = "2015-02-01"   # a fire's year-earlier control must also be in the RTMA gust era
SOIL_FROM = "2015-04-01"         # SMAP starts; before, one soil source -> blank (gap plan G-SM)
# FWD2 (2026-12-02, lesson 23): 2024-25 were looked at ~8x in one day; research runs set FS_LOCKED_YEARS=2026 to judge
# on the never-locked 2026 season (both incumbent and candidate retrained without it). Default unchanged.
LOCKED_YEARS = tuple(int(y) for y in __import__("os").environ.get("FS_LOCKED_YEARS", "2024,2025").split(","))
LOCKED_REGION = "south-high"
NEW = ["fm100", "fm1000", "temp_anom", "rh_anom", "soil", "slope", "southness"]
HUMAN = ["built", "pop_log", "road_m", "tline_m", "wildland"]   # v3.6 (B2); free direction
VEG = ["veg_anom"]   # v3.7 (B5): NDVI vs normal, Terra + Aqua; free direction (cured vs extra grass)
COLS = FEATURE_COLS + list(EVENT_KEYS) + NEW + HUMAN + VEG
# +1 risk never falls as the input rises, -1 never rises, 0 free
CST = ([0, 1, 1, -1, 0, 1] + [1, 1, -1, 1, -1]      # base six; gust, offshore, rh_min, vpd_max, rain_7d
       + [-1, -1, 1, -1, -1, 0, 0]                 # fm100, fm1000, temp_anom, rh_anom, soil, slope, southness
       + [0, 0, 0, 0, 0]                           # human: people raise ignitions but also speed suppression
       + [0])                                      # veg_anom
# v3.8 candidate (D14/D15) drops ("wind", "tline_m"); HELD 2026-11-29 (findings §13l-m: loses Brier on the
# established locked test), so training stays on the live v3.7 recipe until a candidate passes the gate
V38_DROP = ()
CST = [c for col, c in zip(COLS, CST) if col not in V38_DROP]
COLS = [c for c in COLS if c not in V38_DROP]
ERA = {"gust_event": GUST_PAIRS_FROM}  # soil has 2 sources from 2001 with GLDAS (G-SM)


def _num(d, c):
    return pd.to_numeric(d[c], errors="coerce") if c in d else pd.Series(np.nan, index=d.index)


def _blend(d, cols, weights=None):
    """Weighted mean of the sources present, blank unless >= 2 answered."""
    v = pd.DataFrame({c: _num(d, c) for c in cols})
    w = pd.Series({c: (weights or {}).get(c, 1.0) for c in cols})
    ok = v.notna()
    out = (v.fillna(0) * w).sum(axis=1) / (ok * w).sum(axis=1).replace(0, np.nan)
    out[ok.sum(axis=1) < 2] = np.nan
    return out


def _pair_day(d):
    """The date of the fire each row is paired with (gust pairing, year groups, the locked split):
    same-place controls one year earlier -> +1 year; D12b same-place-day controls -> their fire's
    own date via pair_of; every other row -> its own date."""
    day = pd.to_datetime(d["acq_date"].astype(str).str[:10])
    ct = d["control_type"].fillna("") if "control_type" in d else pd.Series("", index=d.index)
    day = day.where(~ct.eq("same_place"), day + pd.DateOffset(years=1))
    m = ct.eq("same_place_day")
    if m.any() and "pair_of" in d:
        f = d[(d["fire"] == 1) & d["pair_of"].notna()]
        fire_day = pd.to_datetime(f.drop_duplicates("pair_of").set_index("pair_of")["acq_date"].astype(str).str[:10])
        day[m] = d.loc[m, "pair_of"].map(fire_day).fillna(day[m])
    return day


def build_inputs(d, weights=None):
    for k in EVENT_KEYS:
        d[k] = _blend(d, [f"{s}_{k}" for s in WEATHER_SOURCES],
                      {f"{s}_{k}": w for s, w in (weights or {}).get(k, {}).items()})
    pair_day = _pair_day(d)
    d.loc[pair_day < GUST_PAIRS_FROM, "gust_event"] = np.nan
    # Gust Backfill Plan G3 (v3.7): before RTMA gusts, a station within 25 km / 300 m is the second
    # source (weight 0.30, ERA5 0.70; G4 proof in ml/models/gust_fill_v0.json). No station -> blank.
    if "asos_gust_event" in d:
        import os
        gf = json.load(open(os.path.join(os.path.dirname(__file__), "models", "gust_fill_v0.json")))
        early = pair_day < gf["applies_before"]
        filled = _blend(d, list(gf["sources"]), gf["sources"])
        d.loc[early, "gust_event"] = filled[early]
    d["fm100"] = _blend(d, ["gridmet_fm100", "era5_fm100"])
    d["fm1000"] = _blend(d, ["gridmet_fm1000", "era5_fm1000"])
    t = _num(d, "air_temp_encoded") * 0.02 - 273.15
    d["temp_anom"] = t - _blend(d, ["era5l_tnorm", "prism_tnorm"])
    d["rh_anom"] = _num(d, "humidity") - _blend(d, ["era5l_rhnorm", "prism_rhnorm"])
    d["soil"] = _blend(d, ["era5l_sm1", "smap_sm", "gldas_sm"])  # GLDAS gives 2 sources from 2001 (G-SM)
    if "gldas_sm" not in d:
        d.loc[pair_day < SOIL_FROM, "soil"] = np.nan
    d["slope"] = _num(d, "slope")
    d["southness"] = -np.cos(np.radians(_num(d, "aspect")))  # +1 south-facing (sunnier, drier)
    # B2 human footprint (v3.6), two pre-fire sources each (gate 3b)
    d["built"] = _blend(pd.DataFrame({"g": _num(d, "ghsl_built_1km") / 10000, "n": _num(d, "nlcd_imperv_1km") / 100}), ["g", "n"])
    d["pop_log"] = np.log1p(_blend(d, ["worldpop_1km", "ghsl_pop_1km"]))
    d["road_m"] = _nearest(d, ["tiger_road_m", "grip_road_m"])
    d["tline_m"] = _nearest(d, ["cec_tline_m", "hifld_tline_m"])
    nl = _num(d, "nlcd_lc").map(lambda v: np.nan if pd.isna(v) else float(str(int(v)) in NLCD_WILDLAND))
    md = _num(d, "modis_lc").map(lambda v: np.nan if pd.isna(v) else float(1 <= v <= 11))  # IGBP forest..wetland
    d["wildland"] = _blend(pd.DataFrame({"n": nl, "m": md}), ["n", "m"])
    d["veg_anom"] = _blend(d, ["terra_ndvi_anom", "aqua_ndvi_anom"])
    return d


def _nearest(d, cols):
    """Distance to the nearest feature known to ANY source (a road/line in either map is real),
    blank unless >= 2 sources answered."""
    v = pd.DataFrame({c: _num(d, c) for c in cols})
    out = v.min(axis=1)
    out[v.notna().sum(axis=1) < 2] = np.nan
    return out


def model_a_rows(d, burnable_only=True):
    """Confirmed wildfires and the controls paired with them."""
    f = d[(d["fire"] == 1) & (d["label_class"] == "wildfire_confirmed")]
    keys = set(f["lat"].round(5).astype(str) + "," + f["lon"].round(5).astype(str))
    fire_keys = set(f["pair_key"]) | set(f["pair_of"].dropna()) if "pair_of" in f else set(f["pair_key"])  # FPA groups link by fpa:<id>
    c = d[d["fire"] == 0]
    loc = c["lat"].round(5).astype(str) + "," + c["lon"].round(5).astype(str)
    same = c[c["control_type"].isin(["same_place", "same_season", "same_place_day"]) & loc.isin(keys)]
    sp = c[c["control_type"].eq("spatial") & c["pair_of"].isin(fire_keys)]
    if burnable_only:
        sp = sp[sp["burnable"].astype(str).isin(["1", "1.0"])]
    return pd.concat([f, same, sp])


class StackedGroups:
    """Sub-models (Ido, 2026-11-27): one monotonic model per factor group (wind, heat,
    moisture, vegetation, terrain), combined by a logistic whose weights must stay
    positive. Every group has a measurable weight, and every input is judged inside
    its own group's model, so overlapping inputs no longer hide each other."""

    def __init__(self, cols, cst):
        self.cols, self.cst = cols, cst
        self.groups = {g: [c for c in m if c in cols] for g, m in gates.INPUT_GROUPS.items()}
        self.groups = {g: m for g, m in self.groups.items() if m}
        for c in cols:
            if not any(c in m for m in self.groups.values()):
                self.groups[c] = [c]

    def _score(self, models, X):
        return np.column_stack([models[g][0].decision_function(models[g][1].transform(X[:, [self.cols.index(c) for c in m]]))
                                for g, m in self.groups.items()])

    def fit(self, X, y, grp, k=5):
        from sklearn.linear_model import LogisticRegression
        X, y = np.asarray(X, float), np.asarray(y)
        fold = np.unique(np.asarray(grp).astype(str), return_inverse=True)[1] % k
        fit_g = lambda Xg, yg, m: train_monotonic(Xg, yg, calibrate=False,
                                                  monotonic_cst=[self.cst[self.cols.index(c)] for c in m])
        oof = np.full((len(y), len(self.groups)), np.nan)
        for f in range(k):
            tr, te = fold != f, fold == f
            if te.any():
                ms = {}
                for g, m in self.groups.items():
                    Xg = X[tr][:, [self.cols.index(c) for c in m]].copy()
                    Xg[:, np.isnan(Xg).all(axis=0)] = 0.0  # input absent from this fold's years
                    ms[g] = fit_g(Xg, y[tr], m)
                oof[te] = self._score(ms, X[te])
        self.models = {g: fit_g(X[:, [self.cols.index(c) for c in m]], y, m) for g, m in self.groups.items()}
        keep = list(range(len(self.groups)))
        while True:  # positive weights only: a group the combiner would weigh negatively carries no weight
            meta = LogisticRegression().fit(oof[:, keep], y)
            neg = [keep[i] for i, w in enumerate(meta.coef_[0]) if w <= 0]
            if not neg or len(keep) == 1:
                break
            keep = [i for i in keep if i not in neg]
        self.keep, self.meta = keep, meta
        names = list(self.groups)
        sd = oof[:, keep].std(axis=0)
        w = meta.coef_[0] * sd
        self.weights = {names[i]: round(float(v / w.sum()), 3) for i, v in zip(keep, w)}
        self.dropped = [names[i] for i in range(len(names)) if i not in keep]
        return self

    def predict_proba(self, X):
        return self.meta.predict_proba(self._score(self.models, np.asarray(X, float))[:, self.keep])


class _Identity:
    def transform(self, X):
        return np.asarray(X, float)


def _metrics(y, p):
    return {"auroc": round(roc_auc_score(y, p), 3), "brier": round(brier_score_loss(y, p), 3), "n": int(len(y))}


def _fit(d, label, cols, cst, stacked=False):
    keep = [i for i, c in enumerate(cols) if d[c].notna().any()]
    cols, cst = [cols[i] for i in keep], [cst[i] for i in keep]
    assert not gates.leakage_failures(cols), gates.leakage_failures(cols)
    if stacked:
        m = StackedGroups(cols, cst).fit(d[cols].values, d[label].values, d["_grp"].values)
        return m, _Identity(), cols
    m, s = train_monotonic(d[cols].values, d[label].values, monotonic_cst=cst,
                           groups=d["_grp"].values if "_grp" in d else None)
    return m, s, cols


def _cv(d, label, group, cols, cst, k=5, stacked=False):
    p = pd.Series(np.nan, index=d.index)
    g = pd.factorize(group)[0] % k
    for f in range(k):
        tr, te = g != f, g == f
        if not te.any() or d.loc[tr, label].nunique() < 2:
            continue
        m, s, c = _fit(d[tr], label, cols, cst, stacked)
        p[te] = m.predict_proba(s.transform(d.loc[te, c].values))[:, 1]
    return p


def input_effects(d, label, cols, cst):
    m, s, cols = _fit(d, label, cols, cst)
    ref = d[cols].sample(min(400, len(d)), random_state=0).values
    out = {}
    for i, c in enumerate(cols):
        lo, hi = np.nanpercentile(d[c], [5, 95])
        r = []
        for v in np.linspace(lo, hi, 15):
            z = ref.copy()
            z[:, i] = v
            r.append(m.predict_proba(s.transform(z))[:, 1].mean())
        out[c] = round(float(max(r) - min(r)), 3)
    return out


def _refs(d):
    return {n: sgn * _num(d, c).values for n, c, sgn in
            (("USFS ERC", "bench_erc", 1), ("USFS Burning Index", "bench_bi", 1),
             ("100h fuel moisture", "gridmet_fm100", -1), ("1000h fuel moisture", "gridmet_fm1000", -1),
             ("Fosberg FFWI", "bench_ffwi", 1), ("Hot-Dry-Windy", "bench_hdw", 1),
             ("NWS Red Flag Warning", "bench_rfw", 1)) if c in d and _num(d, c).notna().any()}


def _report(d, p, label, cols, ref_train=None, w=None, w_train=None):
    """ref_train: (training rows, label) to calibrate the reference systems on, as the model was.
    w: explicit per-row design weights (overrides the training-share reweighting)."""
    y = d[label].values
    ref_auroc = {}
    for n, sc in _refs(d).items():
        ok = ~np.isnan(sc)
        if ok.sum() > 200 and len(np.unique(y[ok])) == 2:
            ref_auroc[n] = round(roc_auc_score(y[ok], sc[ok]), 3)
    rp = gates.fit_reference_probs(_refs(ref_train[0]), ref_train[0][ref_train[1]].values, _refs(d), w_train) if ref_train else None
    share = float(ref_train[0][ref_train[1]].mean()) if ref_train else None  # judge under the training design
    share = w if w is not None else share
    board = gates.scoreboard(p.values, y, _refs(d), d["_grp"].values if "_grp" in d else None, rp, share)
    fails = (gates.operational_failures(board) + gates.calibration_failures(p.values, y, w=gates.design_weights(y, share))
             + gates.region_failures(p.values, y, d["lat"].values, pd.to_numeric(d["elevation"]).values)
             + gates.beats_reference_failures(p.values, y, _refs(d), d["_grp"].values if "_grp" in d else None,
                                              ref_probs=rp, target_share=share)
             + tier_failures(tier_report(p.values, y)))
    return {**_metrics(y, p), "references": ref_auroc, "scoreboard": board, "failures": fails}


def evaluate_a(d, burnable_only=True):
    a = model_a_rows(d, burnable_only).copy()
    pair_year = _pair_day(a).dt.year.values
    region = gates.region_of(a["lat"].values, pd.to_numeric(a["elevation"]).values)
    locked = np.isin(pair_year, LOCKED_YEARS) | (region == LOCKED_REGION)
    a["_grp"] = pair_year // 5  # calibration folds hold out whole year blocks
    dev, test = a[~locked], a[locked]
    place = (dev["lat"] // 1).astype(int).astype(str) + "," + (dev["lon"] // 1).astype(int).astype(str)
    out = {"rows": {"dev": int(len(dev)), "locked test": int(len(test)),
                    "confirmed fires": int(a["fire"].sum()), "controls": int((a["fire"] == 0).sum())}}
    for name, cols, cst, stk in (("base 6", FEATURE_COLS, CST[:6], False), ("all inputs", COLS, CST, False),
                                 ("stacked groups", COLS, CST, True)):
        r = {}
        for split, grp in (("held-out years", pair_year[~locked] // 5), ("held-out places", place)):
            r[split] = _report(dev, _cv(dev, "fire", grp, cols, cst, stacked=stk), "fire", cols)
        r["dead inputs"] = gates.missing_failures(dev, [c for c in cols if c not in ERA]) + \
            gates.missing_failures(dev, [c for c in cols if c in ERA], ERA)
        eff = input_effects(dev, "fire", cols, cst)
        r["input effects (each alone)"] = eff
        m_, s_, c_ = _fit(dev, "fire", cols, cst, stk)
        geff = gates.group_effects(m_, s_, dev[c_].sample(min(400, len(dev)), random_state=0).values, c_,
                                   [cst[cols.index(c)] for c in c_])
        r["group effects (gate 5)"] = geff
        r["weak groups (< %s)" % MIN_INPUT_EFFECT] = [g for g, e in geff.items() if e < MIN_INPUT_EFFECT]
        if stk:
            r["group weights in the combiner"] = m_.weights
            r["groups with no weight (gate 5 fail)"] = m_.dropped
        m, s, c = m_, s_, c_
        r["LOCKED TEST"] = _report(test, pd.Series(m.predict_proba(s.transform(test[c].values))[:, 1], index=test.index),
                                   "fire", c, ref_train=(dev, "fire"))
        out[name] = r
    return out


def evaluate_b(g, d):
    """Model B: growth-set fires (first detection, start-day weather) plus confirmed
    wildfires with no mapped perimeter (they stayed small); large = >= LARGE_ACRES."""
    small = d[(d["fire"] == 1) & (d["label_class"] == "wildfire_confirmed") & d["fire_id"].isna()]
    b = pd.concat([g, small], ignore_index=True)
    b["large"] = (pd.to_numeric(b["fire_acres"], errors="coerce").fillna(0) >= LARGE_ACRES).astype(int)
    year = b["acq_date"].str[:4].astype(int)
    region = gates.region_of(b["lat"].values, pd.to_numeric(b["elevation"]).values)
    locked = np.isin(year, LOCKED_YEARS) | (region == LOCKED_REGION)
    b["_grp"] = year // 5
    dev, test = b[~locked], b[locked]
    out = {"rows": {"dev": int(len(dev)), "locked test": int(len(test)), "large": int(b["large"].sum()),
                    "not large": int((1 - b["large"]).sum())}}
    for name, cols, cst in (("base 6", FEATURE_COLS, CST[:6]), ("all inputs", COLS, CST)):
        r = {"held-out years": _report(dev, _cv(dev, "large", dev["_grp"], cols, cst), "large", cols)}
        m, s, c = _fit(dev, "large", cols, cst)
        r["group effects (gate 5)"] = gates.group_effects(m, s, dev[c].sample(min(400, len(dev)), random_state=0).values, c,
                                                          [cst[cols.index(x)] for x in c])
        r["LOCKED TEST"] = _report(test, pd.Series(m.predict_proba(s.transform(test[c].values))[:, 1], index=test.index),
                                   "large", c, ref_train=(dev, "large"))
        out[name] = r
    return out


class _CrossFit:
    """Average of the fold models whose out-of-fold scores trained the calibration layer
    (cross-fitting), so test predictions and their calibration come from the same models.
    Root-cause fix 2026-11-27: a full refit was sharper than the out-of-fold scores it was
    calibrated on, leaving probabilities overconfident (ECE 0.11)."""

    def __init__(self, fits):
        self.fits = fits

    def predict_proba(self, X):
        p = np.mean([m.predict_proba(s.transform(X))[:, 1] for m, s in self.fits], axis=0)
        return np.c_[1 - p, p]


def _cv_fits(d, label, group, cols, cst, k=5):
    """Out-of-fold predictions plus the fold models (for cross-fitting)."""
    keep = [c for c in cols if d[c].notna().any()]
    p = pd.Series(np.nan, index=d.index)
    g = pd.factorize(group)[0] % k
    fits = []
    for f in range(k):
        tr, te = g != f, g == f
        if not te.any() or d.loc[tr, label].nunique() < 2:
            continue
        m, s, c = _fit(d[tr], label, keep, [cst[cols.index(x)] for x in keep])
        if c != keep:
            continue
        p[te] = m.predict_proba(s.transform(d.loc[te, c].values))[:, 1]
        fits.append((m, s))
    return p, _CrossFit(fits), keep


class _Combined:
    """Live risk = P_A(start) x P_B(large | start), Architecture v2. Both models read the
    same column list, so group effects sweep an input through both at once."""

    def __init__(self, ma, sa, ca, mb, sb, cb, cols, cal=None, pi_ref=None):
        self.a, self.b, self.cols, self.cal, self.pi_ref = (ma, sa, ca), (mb, sb, cb), cols, cal, pi_ref

    def raw(self, X):
        X = pd.DataFrame(np.asarray(X, float), columns=self.cols)
        pa = self.a[0].predict_proba(self.a[1].transform(X[self.a[2]].values))[:, 1]
        pb = self.b[0].predict_proba(self.b[1].transform(X[self.b[2]].values))[:, 1]
        return pa * pb

    def predict_proba(self, X, pi=None):
        p = self.raw(X)
        if isinstance(self.cal, OffsetLogit):
            from ml.absolute_risk import _logit
            pi = np.full(len(p), self.pi_ref) if pi is None else np.asarray(pi, float)
            p = self.cal.predict(np.log(np.clip(p, 1e-6, 1)), _logit(pi))
            temp = getattr(self, "temp", None)  # v3.7+: older artifacts have none
            if temp is not None:
                p = temp.predict(_logit(np.clip(p, 1e-12, 1 - 1e-12)), np.zeros(len(p)))
            return np.c_[1 - p, p]
        if self.cal is not None and getattr(self.cal, "n_features_in_", 1) == 2:
            # v3.6: calibration fitted jointly on [log product, logit pi] (King & Zeng intercept with
            # a learned slope), so the base-rate shift is calibrated, not bolted on afterwards
            from ml.absolute_risk import _logit
            pi = np.full(len(p), self.pi_ref) if pi is None else np.asarray(pi, float)
            z = np.c_[np.log(np.clip(p, 1e-6, 1)), _logit(pi)]
            p = self.cal.predict_proba(z)[:, 1]
            return np.c_[1 - p, p]
        if self.cal is not None:  # v3.5 artifact: 1-feature calibration, then the shift
            p = self.cal.predict_proba(np.log(np.clip(p, 1e-6, 1)).reshape(-1, 1))[:, 1]
        if pi is not None and self.pi_ref:  # A5e: shift to each row's region x month start rate
            from ml.absolute_risk import _logit
            p = 1 / (1 + np.exp(-(_logit(p) + _logit(pi) - _logit(self.pi_ref))))
        return np.c_[1 - p, p]


# Real share of California wildfire starts that grow >= 1,000 acres: 1,185 of 200,113 FPA FOD
# ignitions, development years 2001-2023 (root cause 2026-11-28: the case-control test had 48%).
LARGE_SHARE_OF_STARTS = 1185 / 200113


def _row_pi(rows):
    """Historical wildfire-start chance per tile-day for each row's region x month (FPA FOD)."""
    import os
    rates = json.load(open(os.path.join(os.path.dirname(__file__), "models", "base_rates_v0.json")))["pi"]
    region = gates.region_of(rows["lat"].values, pd.to_numeric(rows["elevation"]).values)
    return np.array([rates[r][str(m)] for r, m in zip(region, rows["acq_date"].str[5:7].astype(int).values)])


def _population_weights(rows):
    """Combined-test design weights for the full real mix (2026-11-28): large vs small fires at the
    FPA FOD ratio, and fire vs no-fire tile-days at the historical start rate pi for each row's
    region x month (ml/models/base_rates_v0.json). References get the same weights."""
    fire = rows["fire"].values == 1
    large = rows["large_start"].values == 1
    pi_bar = float(np.mean(_row_pi(rows)))
    w = np.ones(len(rows))
    nf, nl, nc = fire.sum(), (fire & large).sum(), (~fire).sum()
    if nl and nf > nl and nc:
        w[fire & large] = LARGE_SHARE_OF_STARTS / nl
        w[fire & ~large] = (1 - LARGE_SHARE_OF_STARTS) / (nf - nl)
        w[~fire] = (1 - pi_bar) / pi_bar / nc  # total fire weight 1 : control weight (1-pi)/pi
        w *= len(rows) / w.sum()
    return w


def combined_rows(d, g):
    """Rows for the combined score: (A rows with large_start, B rows with large, A locked mask,
    B locked mask). Shared by the evaluation and the shipped v3.5 model (ml.v35)."""
    a = model_a_rows(d, False).copy()
    pair_year = _pair_day(a).dt.year.values
    region = gates.region_of(a["lat"].values, pd.to_numeric(a["elevation"]).values)
    locked = np.isin(pair_year, LOCKED_YEARS) | (region == LOCKED_REGION)
    a["_grp"] = pair_year // 5
    a["large_start"] = ((a["fire"] == 1) & (pd.to_numeric(a["fire_acres"], errors="coerce").fillna(0) >= LARGE_ACRES)).astype(int)
    small = d[(d["fire"] == 1) & (d["label_class"] == "wildfire_confirmed") & d["fire_id"].isna()]
    b = pd.concat([g, small], ignore_index=True)
    b["large"] = (pd.to_numeric(b["fire_acres"], errors="coerce").fillna(0) >= LARGE_ACRES).astype(int)
    by = b["acq_date"].str[:4].astype(int)
    b["_grp"] = by // 5
    b_locked = np.isin(by, LOCKED_YEARS) | (gates.region_of(b["lat"].values, pd.to_numeric(b["elevation"]).values) == LOCKED_REGION)
    return a, b, locked, b_locked


def fit_combined(dev, b_dev):
    """Fit A (cross-fit), B and the weighted calibration layer -> (_Combined, out-of-fold P_A)."""
    from sklearn.linear_model import LogisticRegression
    pa_oof, ma, ca = _cv_fits(dev, "fire", dev["_grp"], COLS, CST)
    mb, sb, cb = _fit(b_dev, "large", COLS, CST)
    cols = sorted(set(ca) | set(cb), key=COLS.index)
    pb_dev = mb.predict_proba(sb.transform(dev[cb].values))[:, 1]
    ok = pa_oof.notna().values
    w_dev = _population_weights(dev)
    from ml.absolute_risk import _logit
    # King & Zeng with the base rate as a fixed offset (slope 1): a free coefficient on logit(pi)
    # diluted the ranking (AUROC 0.638 -> 0.581, 2026-11-28); only intercept + score slope are fitted
    cal = OffsetLogit().fit(np.log(np.clip(pa_oof.values[ok] * pb_dev[ok], 1e-6, 1)), _logit(_row_pi(dev)[ok]),
                            dev["large_start"].values[ok], w_dev[ok])
    comb = _Combined(ma, _Identity(), ca, mb, sb, cb, cols, cal, pi_ref=float(np.mean(_row_pi(dev))))
    comb.temp = _fit_temperature(dev, b_dev, pa_oof, cal, w_dev)
    return comb


def _fit_temperature(dev, b_dev, pa_oof, cal, w_dev):
    """Ranking-safe probability fix (D2, 2026-11-29): p = sigmoid(c + d * z) on the final score z,
    fitted on scores neither model trained on (B cross-fitted by 5-year group; it was in-sample, so
    the calibration was over-confident: locked-test slope 0.34, Brier skill lost to ERC and Fosberg).
    Monotone in z, so ranking, capture and tiers are unchanged."""
    from ml.absolute_risk import _logit
    pb_oof = pd.Series(np.nan, index=dev.index)
    for grp in sorted(dev["_grp"].unique()):
        tr = b_dev[b_dev["_grp"] != grp]
        if tr["large"].nunique() < 2:
            continue
        mb, sb, cb = _fit(tr, "large", COLS, CST)
        te = (dev["_grp"] == grp).values
        pb_oof[te] = mb.predict_proba(sb.transform(dev.loc[te, cb].values))[:, 1]
    ok = (pa_oof.notna() & pb_oof.notna()).values
    z = cal.a + cal.b * np.log(np.clip(pa_oof.values * pb_oof.values, 1e-6, 1)) + _logit(_row_pi(dev))
    return OffsetLogit().fit(z[ok], np.zeros(int(ok.sum())), dev["large_start"].values[ok], w_dev[ok])


class OffsetLogit:
    """logit p = a + b * x + offset, fitted by weighted IRLS (scikit-learn has no offset term)."""
    def fit(self, x, offset, y, w, iters=50):
        X = np.c_[np.ones(len(x)), x]
        beta = np.zeros(2)
        for _ in range(iters):
            eta = X @ beta + offset
            p = 1 / (1 + np.exp(-eta))
            W = w * np.clip(p * (1 - p), 1e-9, None)
            z = X @ beta + (y - p) / np.clip(p * (1 - p), 1e-9, None)
            new = np.linalg.solve((X * W[:, None]).T @ X + 1e-9 * np.eye(2), (X * W[:, None]).T @ z)
            if np.max(np.abs(new - beta)) < 1e-8:
                beta = new
                break
            beta = new
        self.a, self.b = float(beta[0]), float(beta[1])
        return self

    def predict(self, x, offset):
        return 1 / (1 + np.exp(-(self.a + self.b * np.asarray(x) + offset)))


PCT_TARGET = {"Low": 0.60, "Moderate": 0.20, "High": 0.10, "Very High": 0.07, "Extreme": 0.03}


def percentile_tier_failures(pct, is_control, is_positive, tol=0.08):
    """Gate 6 for the shipped NFDRS percentile classes (2026-11-28): on ordinary (no-fire) days
    each class holds about its design share (60/20/10/7/3 %, within tol), and the positives'
    lift over ordinary days rises from Low to Extreme."""
    from ml.v35 import display_score
    from ml.inference import risk_label
    lab = np.array([risk_label(display_score(x)) for x in pct])
    fails, lifts, ses = [], [], []
    nc, npos = max(int(is_control.sum()), 1), max(int(is_positive.sum()), 1)
    for t, want in PCT_TARGET.items():
        c = float(np.mean(lab[is_control] == t)) if is_control.any() else 0.0
        pos = float(np.mean(lab[is_positive] == t)) if is_positive.any() else 0.0
        if abs(c - want) > tol:
            fails.append(f"ordinary days in {t}: {c:.0%} (design {want:.0%})")
        lift = pos / c if c > 0 else np.nan
        lifts.append(lift)
        # SE of a ratio of two shares (delta method); a dip within 2 SE is noise, not a failure
        ses.append(lift * np.sqrt(1 / max(pos * npos, 1) + 1 / max(c * nc, 1)) if c > 0 else np.nan)
    for i in range(len(lifts) - 1):
        a, b = lifts[i], lifts[i + 1]
        if np.isfinite(a) and np.isfinite(b) and b < a - 2 * np.hypot(ses[i], ses[i + 1]):
            fails.append("large-fire lift falls from tier to tier " + str([round(x, 2) for x in lifts]))
            break
    return fails


def _climatology(comb, rows, by_region=False):
    """Score percentiles of ordinary (no-fire) rows: the reference the tiers rank against.
    by_region=True returns {region: percentiles}, as the shipped model ranks (ml.v35)."""
    ctrl = rows[rows["fire"] == 0]
    p = comb.predict_proba(ctrl[comb.cols].values, pi=_row_pi(ctrl))[:, 1]
    if not by_region:
        return np.percentile(p, np.arange(101))
    reg = gates.region_of(ctrl["lat"].values, pd.to_numeric(ctrl["elevation"]).values)
    return {r: np.percentile(p[reg == r], np.arange(101)) for r in np.unique(reg)}


def _region_pct(p, rows, clim_r, clim_all):
    reg = gates.region_of(rows["lat"].values, pd.to_numeric(rows["elevation"]).values)
    return np.array([np.interp(x, clim_r.get(r, clim_all), np.arange(101)) for x, r in zip(p, reg)])


class _PercentileModel:
    """Gate 5 on the real scale: effects in percentile units of the ordinary-day score."""
    def __init__(self, comb, clim):
        self.comb, self.clim = comb, clim

    def predict_proba(self, X):
        q = np.interp(self.comb.predict_proba(X)[:, 1], self.clim, np.arange(101)) / 100
        return np.c_[1 - q, q]


def evaluate_combined(d, g):
    """A5c: the score the map shows, judged on 'a wildfire that grows >= LARGE_ACRES starts
    here today' (confirmed fires that grew large vs all Model A controls)."""
    a, b, locked, b_locked = combined_rows(d, g)
    b_dev = b[~b_locked]
    dev, test = a[~locked], a[locked]
    comb = fit_combined(dev, b_dev)
    cols, w_dev = comb.cols, _population_weights(dev)
    (ma, sa, ca), (mb, sb, cb) = comb.a, comb.b
    out = {"rows": {"dev": int(len(dev)), "locked test": int(len(test)), "large starts (locked)": int(test["large_start"].sum())}}
    clim = _climatology(comb, dev)
    clim_r = _climatology(comb, dev, by_region=True)
    for name, part in (("dev (in-sample for A, B trained without locked)", dev), ("LOCKED TEST", test)):
        p = pd.Series(comb.predict_proba(part[cols].values, pi=_row_pi(part))[:, 1], index=part.index)
        out[name] = _report(part, p, "large_start", cols, ref_train=(dev, "large_start") if part is test else None,
                            w=_population_weights(part), w_train=w_dev)
        # gate 6 on the shipped percentile tiers, replacing the fixed-band check (meaningless at 0.3 %)
        pct = _region_pct(p.values, part, clim_r, clim)  # per region, as the site ranks
        out[name]["failures"] = [f for f in out[name]["failures"]
                                 if not any(k in f for k in ("rows in", "tier(s) hold", "fire rate does not rise"))]
        # design shares hold over the climatology period by construction (dev); a dry test year
        # legitimately shifts ordinary days upward (as NFDRS percentiles do), so the test checks lift only
        tf = percentile_tier_failures(pct, part["fire"].values == 0, part["large_start"].values == 1)
        out[name]["failures"] += tf if part is dev else [f for f in tf if "lift" in f]
    # root-cause diagnostic (2026-11-28): which part loses ranking on the large-start target?
    from sklearn.metrics import roc_auc_score
    ya = test["large_start"].values
    pa_t = ma.predict_proba(sa.transform(test[ca].values))[:, 1]
    pb_t = mb.predict_proba(sb.transform(test[cb].values))[:, 1]
    sub = test["fire"].values == 1
    out["parts on LOCKED TEST (AUROC)"] = {
        "P_A alone": round(roc_auc_score(ya, pa_t), 3), "P_B alone": round(roc_auc_score(ya, pb_t), 3),
        "P_A x P_B": round(roc_auc_score(ya, pa_t * pb_t), 3),
        "P_B among fires only": round(roc_auc_score(ya[sub], pb_t[sub]), 3),
        "P_A fires vs controls": round(roc_auc_score(test["fire"].values, pa_t), 3),
        "small fires / large / controls": [int((sub & (ya == 0)).sum()), int(ya.sum()), int((~sub).sum())]}
    out["group effects on A x B (gate 5)"] = gates.group_effects(
        _PercentileModel(comb, clim), _Identity(), dev[cols].sample(min(400, len(dev)), random_state=0).values, cols,
        [CST[COLS.index(c)] for c in cols])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=WEATHERAPP)
    ap.add_argument("--growth", default=GROWTH)
    ap.add_argument("--weights")
    ap.add_argument("--only", choices=["combined"], help="run only the combined A x B evaluation")
    a = ap.parse_args()
    weights = json.load(open(a.weights))["weights"] if a.weights else None
    d = pd.read_csv(a.data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]  # same text key the spatial step wrote
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = build_inputs(d, weights)
    out = {"weights": "station-measured" if weights else "PROVISIONAL equal weights (not promotable)"}
    if a.only != "combined":
        out["Model A (burnable random spots)"] = evaluate_a(d, True)
        out["Model A (all random spots)"] = evaluate_a(d, False)
    try:
        g = pd.read_csv(a.growth, low_memory=False)
    except FileNotFoundError:
        g = None
    if g is not None and len(g):
        g["control_type"] = ""
        # Model B also learns from every FPA FOD fire: exact discovery point and date, final size
        fpa = d[d["source"].eq("fpa_fod")]
        g = pd.concat([build_inputs(g, weights), fpa], ignore_index=True)
        if a.only != "combined":
            out["Model B (grows >= %d acres)" % LARGE_ACRES] = evaluate_b(g, d)
        out["Combined A x B (large wildfire starts)"] = evaluate_combined(d, g)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
