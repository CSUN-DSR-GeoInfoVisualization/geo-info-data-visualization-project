"""v4.0-dev.33 RESEARCH (2026-12-06, owner: "yes run the red flag input test"): dev.31 + one input, rfw_prior = an NWS
Red Flag Warning covering the tile was issued before 06:00 Pacific on the scored day (ml.rfw_gap.rfw_prior, the same
definition the 06:00 benchmark uses; blank before the 2006 archive). Day part only, rising. Everything else is dev.31.
Registry D.t. Research only: shipping it is the owner's call (it uses the system FireScope is judged against)."""
"""v4.0 autoresearch CANDIDATE: the ONE file the loop edits (Karpathy's train.py role).

Must provide fit(dev_train, growth_train) -> object with .predict(rows) -> probability of a large-fire start.
Everything below is fair game: which inputs, which model part each goes in, the lightning part, settings.
Rules: inputs must be known by 06:00 on the scored day (lesson 21) and come from >= 2 sources; no labels from
the rows being predicted; simpler beats equal.

v4.0-dev.1 (baseline) = the live v3.18 recipe + fuel type (F1):
  main part: case-crossover (place, day, growth) on INPUTS minus DROP, mapped to the v3.7 recipe's probability
  level and averaged 50/50 with it; lightning part: monotone HistGB on large lightning-caused starts;
  P = 1 - (1 - P_main)(1 - P_lightning), then a level constant fitted on the training rows.
"""
import os

os.environ.setdefault("V317", "1")  # lightning part includes the dry-thunder inputs (set before ml.v314 is imported)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import train_ab as T, v39  # noqa: E402
from ml.v314 import light_model, LIGHT  # noqa: E402
from ml.measure_audit import population_rows, real_rate_weights  # noqa: E402

DROP = ("road_m", "air_temp_encoded", "temp_anom", "vpd_max_event")  # v3.10 road + v3.16 heat family
EXTRA = [("years_since_fire", 0), ("rh_max_overnight", -1), ("wet_pct", 0), ("tree_stress", 0),
         ("grass_share", 0), ("shrub_share", 0),  # v3.9 four + F1 fuel type
         ("night_thunder_150", 1), ("rfw_prior", 1)]  # dev.30: outbreak extent in the GROWTH part only (many starts at once strain crews)
PARTS = {"years_since_fire": ("place", "growth"), "rh_max_overnight": ("place", "day", "growth"),
         "wet_pct": ("place", "growth"), "tree_stress": ("place", "growth"),
         "grass_share": ("place", "day", "growth"), "shrub_share": ("place", "day", "growth"),  # dev.8 (= dev.6 re-run clean)
         "night_thunder_150": ("growth",), "rfw_prior": ("day",)}  # dev.30 (dev.25 day+growth and dev.26 day-only cut PR-AUC below BI)
GROWTH_W = 2.0  # dev.31 (dev.30 + growth weight 2.0: outbreak growth signal). dev.11 was 1.5: weight of log(growth) in the case-crossover score (v3.9 used 1): top-rank precision (PR-AUC ties vs BI, Fosberg)
BLEND_W = 0.75  # dev.9 (= dev.4 re-run clean on dev.8)
# dev.22 (2026-12-05): overnight thunder, known before 06:00 (ml/night_lightning.station_night: share of thunder-capable
# ASOS stations within 50 km reporting thunder in the 24 h ending 12:00 UTC, 2001+). Lesson 21 had moved every lightning
# input to earlier UTC days; the night itself was never used. Enters the lightning part only, rising (+1).
import ml.v314 as _V314  # noqa: E402
_V314.LIGHT = list(_V314.LIGHT) + [("night_thunder", 1), ("night_thunder_150", 1)]
# dev.24 (2026-12-05): + night_thunder_150 = the same share within 150 km (outbreak EXTENT). 29 % of lightning-caused large
# starts (186 of 637) fall on 16 outbreak days; among dry-thunder days (2014-2022, 2023 excluded so the 2023-08-15 miss
# did not shape it) the 150 km share separates outbreak days at AUROC 0.776 vs 0.575 for 50 km.
_NIGHT = {}
_RFW = {}
# The leakage gate forbids every "rfw*" column. dev.33 is the owner-approved test of exactly one: rfw_prior, a warning
# issued BEFORE 06:00 (known at scoring time, not a label). Same scoped exception as ml/rfw_gap.py; only this research
# module installs it, and only that column is let through.
_leak0 = T.gates.leakage_failures
T.gates.leakage_failures = lambda cols: [f for f in _leak0(cols) if not f.startswith("rfw_prior ")]


def with_night(rows):
    """rows + night_thunder (memoised by place and day: the evaluator passes slices and morning copies)."""
    from ml.night_lightning import station_night
    k = list(zip(rows["lat"].astype(float).round(4), rows["lon"].astype(float).round(4), rows["acq_date"].astype(str).str[:10]))
    new = [i for i, x in enumerate(k) if x not in _NIGHT]
    if new:
        v, v150 = station_night(rows.iloc[new]), station_night(rows.iloc[new], km=150.0)
        _NIGHT.update({k[i]: (v[j], v150[j]) for j, i in enumerate(new)})
    rows = rows.assign(night_thunder=[_NIGHT[x][0] for x in k], night_thunder_150=[_NIGHT[x][1] for x in k])
    new = [i for i, x in enumerate(k) if x not in _RFW]  # dev.33: Red Flag issued before 06:00, memoised the same way
    if new:
        from ml.rfw_gap import rfw_prior
        v = rfw_prior(rows.iloc[new], "/home/cohedo/firescope_backfill/rfw")
        _RFW.update({k[i]: v[j] for j, i in enumerate(new)})
    return rows.assign(rfw_prior=[_RFW[x] for x in k])


class Model:
    def __init__(self, dev, b):
        dev, b = with_night(dev), with_night(b)  # dev.30: the growth part needs night_thunder_150
        cols = [c for c in T.COLS if c not in DROP] + [c for c, _ in EXTRA]
        cst = [k for c, k in zip(T.COLS, T.CST) if c not in DROP] + [k for _, k in EXTRA]
        v39.PARTS = PARTS
        self.cc = v39.CaseCrossover(dev, b, cols, cst)
        cc, X_ = self.cc, None

        def raw(X, cc=cc):  # same as v39.CaseCrossover.raw, with GROWTH_W on the growth part
            Xd = pd.DataFrame(np.asarray(X, float), columns=cc.cols)
            clip = lambda q: np.clip(q, 1e-9, 1 - 1e-9)
            part = lambda f: clip(f[0].predict_proba(f[1].transform(Xd[f[2]].values))[:, 1])
            return v39._logit(part(cc.p)) + v39.BETA * v39._logit(part(cc.d)) + GROWTH_W * np.log(part(cc.b))
        self.cc.raw = raw
        self.m37 = T.fit_combined(dev, b)
        self.ref_s = np.sort(self.cc.raw(dev[cols].values))
        self.ref_p37 = np.sort(self._p37(dev))
        self.light = light_model(with_night(dev))  # dev.22: + night_thunder
        # dev.2 (best): level constant fitted on training fires + random spots at the real tile-day rate
        p = self._combine(dev)
        w, y = T._population_weights(dev), dev["large_start"].values
        pop = population_rows(dev["control_type"].fillna("").values)
        wr = real_rate_weights(y[pop], w[pop], None)  # dev.2 exactly: one real rate (per-year here lost ranking: dev.7)
        self.k = float(np.average(y[pop], weights=wr) / np.average(p[pop], weights=wr))
        # dev.28 (2026-12-05): outbreak nights (regional overnight thunder share >= 0.5) get their own level constant,
        # fitted the same way on the same training rows. dev.25/27 put the outbreak signal in the main model and won
        # Red Flag at 06:00 but cut weighted PR-AUC 0.00139 -> 0.00105 (below Burning Index); this leaves the ranking of
        # ordinary days untouched. Needs >= 20 training large fires on outbreak nights, else the global constant.
        ob = _band(dev)[pop] == 2  # dev.29's moderate band fitted ~1.0-1.1x the global constant: dropped
        yo, po, wo = y[pop][ob], p[pop][ob], wr[ob]
        self.k_out = float(np.average(yo, weights=wo) / np.average(po, weights=wo)) if yo.sum() >= 20 else self.k
        self.cols = cols

    def _p37(self, rows):
        return self.m37.predict_proba(rows[self.m37.cols].values, pi=T._row_pi(rows))[:, 1]

    def _combine(self, rows):
        rows = with_night(rows)
        s = self.cc.raw(rows[[c for c in self.cc.cols]].values.astype(float))
        q = np.clip(np.searchsorted(self.ref_s, s) / len(self.ref_s), 0, 1)
        pm = BLEND_W * np.quantile(self.ref_p37, q) + (1 - BLEND_W) * self._p37(rows)
        return 1 - (1 - pm) * (1 - self.light(with_night(rows)))

    def predict(self, rows):
        return self._combine(rows) * np.where(_band(rows) == 2, self.k_out, self.k)


def _band(rows):
    """0 ordinary, 1 moderate (regional overnight thunder share 0.25-0.5), 2 outbreak (>= 0.5)."""
    v = np.nan_to_num(with_night(rows)["night_thunder_150"].values.astype(float))
    return np.where(v >= 0.5, 2, np.where(v >= 0.25, 1, 0))


assert any(c == "own_dry_thunder" for c, _ in LIGHT), "lightning part must include the dry-thunder inputs"


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)


# ---- live artifact (2026-12-05): picklable stand-ins for the two closures Model.__init__ creates. ml.v4_artifact swaps
# them in after fitting and asserts identical predictions; behaviour is unchanged.
class _Raw:
    def __init__(self, cc):
        self.cc = cc

    def __call__(self, X):
        cc = self.cc
        Xd = pd.DataFrame(np.asarray(X, float), columns=cc.cols)
        clip = lambda q: np.clip(q, 1e-9, 1 - 1e-9)
        part = lambda f: clip(f[0].predict_proba(f[1].transform(Xd[f[2]].values))[:, 1])
        return v39._logit(part(cc.p)) + v39.BETA * v39._logit(part(cc.d)) + GROWTH_W * np.log(part(cc.b))


class _Light:
    def __init__(self, model, cols):
        self.model, self.cols = model, cols

    def __call__(self, t):
        return self.model.predict_proba(t[self.cols].apply(pd.to_numeric, errors="coerce").values)[:, 1]
