"""Measurement audit (2026-11-29, step D1): are FireScope's remaining scoreboard losses real?

For each official system, on the rows where it has a value, a paired bootstrap (fires and no-fire
rows resampled separately, real-world weights kept) of FireScope minus the system for AUROC,
PR-AUC, Brier skill and log loss. Verdict per measure: "win" / "loss" when the 90 % CI excludes 0,
otherwise "tie" (statistically undecided; never counted as a win).

PR-AUC check: at a base rate of a few in ten thousand, average precision can hinge on whether the
single highest-scored row is a fire; reported as PR-AUC with that row removed.

  python -m ml.measure_audit --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out audit.json
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score

from ml import gates
from ml import train_ab as T

HIGHER_BETTER = {"AUROC": True, "PR-AUC": True, "precision top 1%": True, "Brier skill": True, "log loss": False}


def iso_keep_order(s_tr, y_tr, w_tr, s_te, y_max=0.003):
    """Capped isotonic probabilities that KEEP the model's ranking (2026-12-01). Isotonic regression is a step
    function: it tied 82 top-ranked rows (52 large fires) into one value, so ranking measures (PR-AUC) scored
    a flattened FireScope ranking against the official systems' raw rankings: PR-AUC 0.00042 calibrated vs
    0.00162 raw (Burning Index 0.00119). Ties are broken by the raw score via a factor of at most 1 + 1e-6,
    monotone in the score across folds, so Brier / log loss move by < 1e-6 relative."""
    from sklearn.isotonic import IsotonicRegression
    p = IsotonicRegression(out_of_bounds="clip", y_min=1e-7, y_max=y_max).fit(s_tr, y_tr, sample_weight=w_tr).predict(s_te)
    return p * (1.0 + 1e-6 / (1.0 + np.exp(-np.asarray(s_te, float))))


def _precision_top(score, y, w, top):
    """Share of the riskiest `top` (weighted) of rows that are large fires: a sturdier companion to PR-AUC."""
    alarm = score >= gates._weighted_quantile(score, w, 1 - top)
    return float(w[alarm & (y == 1)].sum() / max(w[alarm].sum(), 1e-12))


def _measures(score, prob, y, w):
    prob = np.clip(prob, 1e-6, 1 - 1e-6)
    base = np.average(y, weights=w)
    b = np.average((prob - y) ** 2, weights=w)
    return {"AUROC": roc_auc_score(y, score, sample_weight=w),
            "PR-AUC": average_precision_score(y, score, sample_weight=w),
            "precision top 1%": _precision_top(score, y, w, 0.01),
            "Brier skill": 1 - b / (base * (1 - base)),
            "log loss": log_loss(y, prob, sample_weight=w, labels=[0, 1])}


def paired(p, sc, cal, y, w, n_boot=500, seed=0, events=None):
    """events (optional, one id per row): fires sharing an id (same date x region) are resampled together
    (D37, 2026-11-29: one dry-lightning day gave 11 of 19 Red Flag-only catches; fire-by-fire draws
    overstate certainty). None keeps the old fire-by-fire draw."""
    rng = np.random.default_rng(seed)
    fires, ctl = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    if events is not None:
        ev = pd.factorize(np.asarray(events)[fires])[0]
        groups = [fires[ev == e] for e in range(ev.max() + 1)]
    fs, rf = _measures(p, p, y, w), _measures(sc, cal, y, w)
    diffs = {k: [] for k in HIGHER_BETTER}
    for _ in range(n_boot):
        fi = (np.concatenate([groups[j] for j in rng.integers(0, len(groups), len(groups))]) if events is not None
              else rng.choice(fires, len(fires)))
        i = np.concatenate([fi, rng.choice(ctl, len(ctl))])
        a, b = _measures(p[i], p[i], y[i], w[i]), _measures(sc[i], cal[i], y[i], w[i])
        for k in diffs:
            diffs[k].append(a[k] - b[k])
    out = {}
    for k, hb in HIGHER_BETTER.items():
        lo, hi = np.percentile(diffs[k], [5, 95])
        good_lo, good_hi = (lo, hi) if hb else (-hi, -lo)  # oriented so > 0 favours FireScope
        verdict = "win" if good_lo > 0 else "loss" if good_hi < 0 else "tie"
        out[k] = {"FireScope": float(f"{fs[k]:.4g}"), "system": float(f"{rf[k]:.4g}"),
                  "diff_ci90": [float(f"{lo:.3g}"), float(f"{hi:.3g}")], "verdict": verdict,
                  "diff_median": float(f"{np.median(diffs[k]):.3g}")}  # FireScope - system, bootstrap median (owner 2026-12-07)
    return out


def pr_top_row(score, y, w):
    top = np.argmax(score)
    keep = np.ones(len(y), bool)
    keep[top] = False
    return {"top_row_is_fire": bool(y[top] == 1), "distinct_values": int(len(np.unique(score))),
            "pr_auc_without_top_row": float(f"{average_precision_score(y[keep], score[keep], sample_weight=w[keep]):.4g}")}


def main(data, growth, weights_path, out):
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    comb = T.fit_combined(dev, b_dev)
    p = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
    y, w = test["large_start"].values, T._population_weights(test)
    refs = T._refs(test)
    rp = gates.fit_reference_probs(T._refs(dev), dev["large_start"].values, refs, T._population_weights(dev))
    res = {"rows": int(len(y)), "large_fires": int(y.sum()), "FireScope PR-AUC check": pr_top_row(p, y, w)}
    for name, sc in refs.items():
        sc = np.asarray(sc, float)
        cal = np.asarray(rp.get(name, np.full(len(sc), np.nan)), float)
        ok = ~np.isnan(sc) & ~np.isnan(cal)
        if ok.sum() < 200 or len(np.unique(y[ok])) < 2:
            continue
        r = paired(p[ok], sc[ok], cal[ok], y[ok], w[ok])
        r["PR-AUC check"] = pr_top_row(sc[ok], y[ok], w[ok])
        r["rows"] = int(ok.sum())
        res[name] = r
        print(name, {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER},
              r["PR-AUC check"], flush=True)
    json.dump(res, open(out, "w"), indent=1)


def _diagnose(p, y, w):
    """Calibration on the test rows (diagnostic only, never used to fit): level = mean predicted
    over observed rate; spread = slope of logit(y) on logit(p) (1 = right, < 1 = over-confident)."""
    from ml.absolute_risk import _logit
    obs, pred = np.average(y, weights=w), np.average(p, weights=w)
    m = T.OffsetLogit().fit(_logit(np.clip(p, 1e-9, 1)), np.zeros(len(p)), y, w)
    return {"mean_pred_over_observed": round(float(pred / obs), 3), "test_slope": round(m.b, 3), "test_intercept": round(m.a, 3)}


def calibration_experiment(data, growth, weights_path, out):
    """D2: refit the A x B calibration on scores the models never trained on (A was already
    cross-fitted; B was in-sample) and compare probability measures with every official system."""
    from ml.absolute_risk import _logit
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, test, b_dev = a[~locked], a[locked], b[~b_locked]
    comb = T.fit_combined(dev, b_dev)
    y, w = test["large_start"].values, T._population_weights(test)
    yd, wd = dev["large_start"].values, T._population_weights(dev)
    off_d, off_t = _logit(T._row_pi(dev)), _logit(T._row_pi(test))
    # out-of-fold P_A (already) and now out-of-fold P_B on the dev rows, folds = 5-year groups
    pa_oof, _, ca = T._cv_fits(dev, "fire", dev["_grp"], T.COLS, T.CST)
    pb_oof = pd.Series(np.nan, index=dev.index)
    for grp in sorted(dev["_grp"].unique()):
        tr = b_dev[b_dev["_grp"] != grp]
        if tr["large"].nunique() < 2:
            continue
        mb, sb, cb = T._fit(tr, "large", T.COLS, T.CST)
        te = dev["_grp"] == grp
        pb_oof[te] = mb.predict_proba(sb.transform(dev.loc[te, cb].values))[:, 1]
    ok = (pa_oof.notna() & pb_oof.notna()).values
    x_dev = np.log(np.clip(pa_oof.values * pb_oof.values, 1e-6, 1))
    cal1 = T.OffsetLogit().fit(x_dev[ok], off_d[ok], yd[ok], wd[ok])
    raw_t = np.log(np.clip(comb.raw(test[comb.cols].values), 1e-6, 1))
    p0 = comb.predict_proba(test[comb.cols].values, pi=T._row_pi(test))[:, 1]
    p1 = cal1.predict(raw_t, off_t)
    # ranking-safe: keep the current score z, fit only p = sigmoid(c + d*z) on cross-fitted dev z
    z_dev = comb.cal.a + comb.cal.b * x_dev + off_d
    z_t = comb.cal.a + comb.cal.b * raw_t + off_t
    temp = T.OffsetLogit().fit(z_dev[ok], np.zeros(int(ok.sum())), yd[ok], wd[ok])
    p2 = temp.predict(z_t, np.zeros(len(z_t)))
    res = {"current calibration": {"a": round(comb.cal.a, 3), "b": round(comb.cal.b, 3), **_diagnose(p0, y, w)},
           "temperature on current score": {"c": round(temp.a, 3), "d": round(temp.b, 3), **_diagnose(p2, y, w)},
           "cross-fitted calibration": {"a": round(cal1.a, 3), "b": round(cal1.b, 3), **_diagnose(p1, y, w)},
           "climatology (offset only)": _diagnose(1 / (1 + np.exp(-off_t)), y, w)}
    refs = T._refs(test)
    rp = gates.fit_reference_probs(T._refs(dev), yd, refs, wd)
    for label, p in (("current", p0), ("cross-fitted", p1), ("temperature", p2)):
        res[label] = {}
        for name in ("USFS ERC", "USFS Burning Index", "Fosberg FFWI", "Hot-Dry-Windy"):
            sc, cal = np.asarray(refs[name], float), np.asarray(rp[name], float)
            m = ~np.isnan(sc) & ~np.isnan(cal)
            r = paired(p[m], sc[m], cal[m], y[m], w[m], n_boot=300)
            res[label][name] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items()}
    print(json.dumps(res, indent=1))
    json.dump(res, open(out, "w"), indent=1)


def oof_scoreboard(data, growth, weights_path, out):
    """D7 (2026-11-29): the open ties are power-limited (~50 large fires in the locked test). Score
    every development 5-year group with a model trained WITHOUT it, pool the out-of-fold
    predictions (~20 years of unseen fires), and rerun the paired bootstrap vs every system;
    each reference calibrated on the same training folds. Evidence only; the locked test stays the
    promotion gate."""
    weights = json.load(open(weights_path))["weights"]
    d = pd.read_csv(data, low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = T.build_inputs(d, weights)
    g = pd.read_csv(growth, low_memory=False)
    g["control_type"] = ""
    g = pd.concat([T.build_inputs(g, weights), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, b, locked, b_locked = T.combined_rows(d, g)
    dev, b_dev = a[~locked].copy(), b[~b_locked]
    names = list(T._refs(dev))
    p = np.full(len(dev), np.nan)
    cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values
        tr_a, tr_b = dev[~te], b_dev[b_dev["_grp"] != grp]
        if tr_a["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        comb = T.fit_combined(tr_a, tr_b)
        p[te] = comb.predict_proba(dev.loc[te, comb.cols].values, pi=T._row_pi(dev[te]))[:, 1]
        rp = gates.fit_reference_probs(T._refs(tr_a), tr_a["large_start"].values, T._refs(dev[te]), T._population_weights(tr_a))
        for n, v in rp.items():
            cal[n][te] = v
        print("fold", grp, "large fires", int(dev.loc[te, "large_start"].sum()), flush=True)
    ok = ~np.isnan(p)
    y, w = dev["large_start"].values, T._population_weights(dev)
    refs = T._refs(dev)
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)  # D37 fire events
    res = {"rows": int(ok.sum()), "large_fires": int(y[ok].sum())}
    for n in names:
        sc = np.asarray(refs[n], float)
        m = ok & ~np.isnan(sc) & ~np.isnan(cal[n])
        if m.sum() < 200 or len(np.unique(y[m])) < 2:
            continue
        r = paired(p[m], sc[m], cal[n][m], y[m], w[m], n_boot=300, events=ev[m])
        r["rows"], r["large_fires"] = int(m.sum()), int(y[m].sum())
        fs_b, rf_b = gates._skill(p[m], y[m], None, w[m]), gates._skill(sc[m], y[m], None, w[m])
        r["capture top 10% / 3% (FireScope, system)"] = [[fs_b["fire capture top 10%"], rf_b["fire capture top 10%"]],
                                                       [fs_b["fire capture top 3%"], rf_b["fire capture top 3%"]]]
        if len(np.unique(sc[m])) <= 2:  # yes/no product: compare at its own alarm rate
            r["own_rate"] = gates._own_rate(p[m], sc[m], y[m], w[m])
        res[n] = r
        print(n, {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}, flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.growth, a.weights, a.out)


PROBABILITY = ("Brier skill", "log loss")
POPULATION_CONTROLS = ("spatial",)


def population_rows(control_type):
    """Rows that stand for the real map population: fires (no control type) and random-spot controls.
    Lesson 23 (2026-12-02): the live v3.10 read 0.31x / 0.86x / 2.38x of the observed rate on different control
    mixes, so probability accuracy is judged only here; same-place and same-season controls judge ranking."""
    ct = np.asarray(control_type, dtype=object)
    ct = np.where(pd.isna(ct), "", ct).astype(str)
    return (ct == "") | np.isin(ct, POPULATION_CONTROLS)


REAL_TILE_DAY_RATE = 7.37e-05  # lesson 26 (2026-12-02): 2,896 large starts / 26 development years / 4,142 tiles / 365 days


_YEAR_RATE = None


def year_rates():
    """Lesson 27 (2026-12-02): real large-start rate per tile-day for each labelled year (2001-2024); fire activity
    varies 23x (2010 1.7e-5, 2020 3.9e-4), so one average rate mis-judges busy and quiet years."""
    global _YEAR_RATE
    if _YEAR_RATE is None:
        import json, os
        f = os.path.join(os.path.dirname(__file__), "models", "large_start_rate_by_year.json")
        _YEAR_RATE = {int(k): v for k, v in json.load(open(f))["rates"].items()}
    return _YEAR_RATE


def real_rate_weights(y, w, control_type, rate=REAL_TILE_DAY_RATE, years=None):
    """AUDIT-1: fires + random spots carry a weighted large-start rate 9.2x the real tile-day rate (6.8e-4 vs 7.4e-5),
    so Brier and log loss there rewarded over-prediction (v3.14). Rescale the control weights so the weighted rate
    equals the real tile-day rate; fire weights unchanged."""
    y, w = np.asarray(y, float), np.asarray(w, float).copy()
    if years is not None:  # lesson 27: each year at its own real rate (unlabelled years fall back to the average)
        yrs = np.asarray(years).astype(int); table = year_rates()
        for yr in np.unique(yrs):
            m = yrs == yr
            w[m] = real_rate_weights(y[m], w[m], None, rate=table.get(int(yr), REAL_TILE_DAY_RATE))
        return w
    ctl = y == 0
    fw, cw = w[~ctl].sum(), w[ctl].sum()
    if cw > 0 and fw > 0:
        w[ctl] *= (fw * (1 - rate) / rate) / cw
    return w


def head_to_head(p, q, y, w, control_type, events=None, n_boot=300, real_rate=True, years=None):
    """Candidate p vs incumbent q (FWD1 gate rule, pre-registered 2026-12-02 before any v3.14 result):
    ranking measures on all rows; Brier skill and log loss on population_rows only.
    Returns {measure: (verdict, candidate, incumbent, rows used)}."""
    p, q, y, w = (np.asarray(a, float) for a in (p, q, y, w))
    ev = None if events is None else np.asarray(events)
    pop = population_rows(control_type)
    wp = w.copy()
    if real_rate:  # probability measures on population rows reweighted to the real tile-day rate (AUDIT-1)
        wp[pop] = real_rate_weights(y[pop], w[pop], None, years=None if years is None else np.asarray(years)[pop])
    out = {}
    for rows, keep, ww in ((np.ones(len(y), bool), lambda k: k not in PROBABILITY, w), (pop, lambda k: k in PROBABILITY, wp)):
        r = paired(p[rows], q[rows], q[rows], y[rows], ww[rows], n_boot=n_boot, events=None if ev is None else ev[rows])
        out.update({k: (v["verdict"], v["FireScope"], v["system"], int(rows.sum())) for k, v in r.items()
                    if k in HIGHER_BETTER and keep(k)})
    return out
