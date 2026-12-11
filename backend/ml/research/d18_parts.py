"""D18 (2026-11-29): why do wind-event fires near people rank low (D15)? FireScope's score is
P_A (a fire starts) x P_B (it grows past 1,000 acres). For the large fires the Burning Index catches in
its riskiest 1 % of tile-days and FireScope does not, compare where P_A and P_B place them (weighted
percentile among all tile-days, 20 years out of fold, live v3.7 recipe) with the fires FireScope catches.

  OMP_NUM_THREADS=4 python -m ml.research.d18_parts --data merged_v37.csv --growth growth_merged.csv --weights event_weights_v0.json --out d18_parts.json
"""
import argparse
import json

import numpy as np
import pandas as pd

from ml import train_ab as T
from ml.input_weights_oof import _load
from ml.rfw_gap import _wq


def _pct(x, w):
    o = np.argsort(x); r = np.empty(len(x)); r[o] = np.cumsum(w[o]) / w.sum()
    return r


def main(data, growth, weights_path, out):
    dev, b_dev = _load(data, growth, weights_path)
    pa, pb, p = (np.full(len(dev), np.nan) for _ in range(3))
    for grp in sorted(dev["_grp"].unique()):
        te = (dev["_grp"] == grp).values
        if dev.loc[te, "large_start"].sum() == 0:
            continue
        c = T.fit_combined(dev[~te], b_dev[b_dev["_grp"] != grp])
        X = pd.DataFrame(dev.loc[te, c.cols].values.astype(float), columns=c.cols)
        pa[te] = c.a[0].predict_proba(c.a[1].transform(X[c.a[2]].values))[:, 1]
        pb[te] = c.b[0].predict_proba(c.b[1].transform(X[c.b[2]].values))[:, 1]
        p[te] = c.predict_proba(dev.loc[te, c.cols].values, pi=T._row_pi(dev[te]))[:, 1]
    y, w = dev["large_start"].values, T._population_weights(dev)
    bi = np.asarray(T._refs(dev)["USFS Burning Index"], float)
    m = ~np.isnan(p) & ~np.isnan(bi)
    y, w, pa, pb, p, bi = y[m], w[m], pa[m], pb[m], p[m], bi[m]
    sub = dev[m]
    fa, ra = p >= _wq(p, w, 0.99), bi >= _wq(bi, w, 0.99)
    groups = {"BI catches, FireScope misses": (ra & ~fa) & (y == 1), "FireScope catches": fa & (y == 1),
              "all large fires": y == 1}
    rk = {"P_A (start)": _pct(pa, w), "P_B (grows > 1,000 ac)": _pct(pb, w), "FireScope": _pct(p, w)}
    res = {}
    for g, sel in groups.items():
        res[g] = {"fires": int(sel.sum()),
                  **{f"median percentile, {k}": round(float(np.median(v[sel])), 3) for k, v in rk.items()},
                  "median pop_log": round(float(np.nanmedian(pd.to_numeric(sub["pop_log"], errors="coerce")[sel])), 2),
                  "median gust_event": round(float(np.nanmedian(pd.to_numeric(sub["gust_event"], errors="coerce")[sel])), 1)}
        print(g, res[g], flush=True)
    json.dump(res, open(out, "w"), indent=1)


def fix_test(data38, data37, growth, weights_path, out):
    """Fix candidate: B (growth) without the human inputs; A keeps them. Judged vs the live recipe on both
    locked tests (dev-trained) and 20 years out of fold."""
    from sklearn.metrics import roc_auc_score, average_precision_score
    from ml.research.d16_cal import _rows
    from ml.rfw_gap import capture
    weights = json.load(open(weights_path))["weights"]
    _, t7, _ = _rows(data37, growth, weights)
    dev, t8, b_dev = _rows(data38, growth, weights)
    dev7, _, b7 = _rows(data37, growth, weights)
    orig = T._fit
    def fit_b_no_human(rows, target, cols, cst, *rest):
        if target == "large":
            keep = [i for i, c in enumerate(cols) if c not in T.HUMAN]
            return orig(rows, target, [cols[i] for i in keep], [cst[i] for i in keep], *rest)
        return orig(rows, target, cols, cst, *rest)
    met = lambda p, y, w, b: {"AUROC": roc_auc_score(y, p, sample_weight=w), "PR-AUC": average_precision_score(y, p, sample_weight=w),
                              "cap10": capture(p, y, w, .10), "cap3": capture(p, y, w, .03),
                              "Brier skill": 1 - np.average((p - y) ** 2, weights=w) / (b * (1 - b))}
    res = {}
    for name, fitter in (("live recipe (v3.7)", orig), ("growth model without human inputs", fit_b_no_human)):
        T._fit = fitter
        try:
            m = T.fit_combined(dev7, b7)                     # same rows as the live recipe (established design)
            r = {}
            for tn, t in (("established locked", t7), ("day-control locked", t8)):
                y, w = t["large_start"].values, T._population_weights(t); b = float(np.average(y, weights=w))
                p = m.predict_proba(t[m.cols].values, pi=T._row_pi(t))[:, 1]
                r[tn] = {k: float(f"{v:.4g}") for k, v in met(p, y, w, b).items()}
                r[tn]["_p"] = p
            oof = np.full(len(dev7), np.nan)
            for grp in sorted(dev7["_grp"].unique()):
                te = (dev7["_grp"] == grp).values
                if dev7.loc[te, "large_start"].sum() == 0:
                    continue
                c = T.fit_combined(dev7[~te], b7[b7["_grp"] != grp])
                oof[te] = c.predict_proba(dev7.loc[te, c.cols].values, pi=T._row_pi(dev7[te]))[:, 1]
            ok = ~np.isnan(oof); yd, wd = dev7["large_start"].values[ok], T._population_weights(dev7)[ok]
            r["20y OOF"] = {"AUROC": round(float(roc_auc_score(yd, oof[ok], sample_weight=wd)), 4),
                            "PR-AUC": float(f"{average_precision_score(yd, oof[ok], sample_weight=wd):.4g}"),
                            "caught top 0.1%": round(capture(oof[ok], yd, wd, .001), 4), "caught top 1%": round(capture(oof[ok], yd, wd, .01), 4)}
        finally:
            T._fit = orig
        res[name] = r
    a_, b_ = res["growth model without human inputs"], res["live recipe (v3.7)"]
    for tn, t in (("established locked", t7), ("day-control locked", t8)):
        y, w = t["large_start"].values, T._population_weights(t); bb = float(np.average(y, weights=w))
        P1, P0 = a_[tn].pop("_p"), b_[tn].pop("_p")
        rng = np.random.default_rng(0); f_, c_ = np.where(y == 1)[0], np.where(y == 0)[0]; D = {k: [] for k in a_[tn]}
        for _ in range(500):
            i = np.r_[rng.choice(f_, len(f_)), rng.choice(c_, len(c_))]
            x1, x0 = met(P1[i], y[i], w[i], bb), met(P0[i], y[i], w[i], bb)
            for k in D: D[k].append(x1[k] - x0[k])
        a_[tn]["fix - live, 90% CI"] = {k: [float(f"{q:.3g}") for q in np.percentile(v, [5, 95])] for k, v in D.items()}
    print(json.dumps(res), flush=True)
    json.dump(res, open(out, "w"), indent=1)


def wind_people(df):
    """Wind near people: fire-day peak gust (m/s) x (1 - exp(-pop_log)); rises with both (monotone +1)."""
    g = pd.to_numeric(df["gust_event"], errors="coerce").clip(lower=0)
    pop = pd.to_numeric(df["pop_log"], errors="coerce").clip(lower=0)
    return g * (1 - np.exp(-pop))


def fix_test_b(data38, data37, growth, weights_path, out):
    """D18b: keep the human inputs; add wind near people (+1). Same judging as fix_test."""
    import ml.research.d16_cal as D
    orig_rows = D._rows
    def rows_wp(path, growth_, weights_):
        d, t, b = orig_rows(path, growth_, weights_)
        for x in (d, t, b):
            x["wind_people"] = wind_people(x)
        return d, t, b
    D._rows = rows_wp
    cols0, cst0 = list(T.COLS), list(T.CST)
    try:
        _judge(data38, data37, growth, weights_path, out,
               (("live recipe (v3.7)", cols0, cst0), ("+ wind near people (+1)", cols0 + ["wind_people"], cst0 + [1])))
    finally:
        T.COLS[:], T.CST[:] = cols0, cst0
        D._rows = orig_rows


def _judge(data38, data37, growth, weights_path, out, variants):
    from sklearn.metrics import roc_auc_score, average_precision_score
    from ml.research.d16_cal import _rows
    from ml.rfw_gap import capture
    weights = json.load(open(weights_path))["weights"]
    _, t7, _ = _rows(data37, growth, weights)
    _, t8, _ = _rows(data38, growth, weights)
    dev7, _, b7 = _rows(data37, growth, weights)
    met = lambda p, y, w, b: {"AUROC": roc_auc_score(y, p, sample_weight=w), "PR-AUC": average_precision_score(y, p, sample_weight=w),
                              "cap10": capture(p, y, w, .10), "cap3": capture(p, y, w, .03),
                              "Brier skill": 1 - np.average((p - y) ** 2, weights=w) / (b * (1 - b))}
    res, P = {}, {}
    for name, cols, cst in variants:
        T.COLS[:], T.CST[:] = cols, cst
        m = T.fit_combined(dev7, b7)
        r = {}
        for tn, t in (("established locked", t7), ("day-control locked", t8)):
            y, w = t["large_start"].values, T._population_weights(t); b = float(np.average(y, weights=w))
            p = m.predict_proba(t[m.cols].values, pi=T._row_pi(t))[:, 1]; P[(name, tn)] = p
            r[tn] = {k: float(f"{x:.4g}") for k, x in met(p, y, w, b).items()}
        oof = np.full(len(dev7), np.nan)
        for grp in sorted(dev7["_grp"].unique()):
            te = (dev7["_grp"] == grp).values
            if dev7.loc[te, "large_start"].sum() == 0:
                continue
            c = T.fit_combined(dev7[~te], b7[b7["_grp"] != grp])
            oof[te] = c.predict_proba(dev7.loc[te, c.cols].values, pi=T._row_pi(dev7[te]))[:, 1]
        ok = ~np.isnan(oof); yd, wd = dev7["large_start"].values[ok], T._population_weights(dev7)[ok]
        r["20y OOF"] = {"AUROC": round(float(roc_auc_score(yd, oof[ok], sample_weight=wd)), 4),
                        "PR-AUC": float(f"{average_precision_score(yd, oof[ok], sample_weight=wd):.4g}"),
                        "caught top 0.1%": round(capture(oof[ok], yd, wd, .001), 4), "caught top 1%": round(capture(oof[ok], yd, wd, .01), 4)}
        res[name] = r
        print(name, json.dumps(r), flush=True)
    n0, n1 = variants[0][0], variants[1][0]
    for tn, t in (("established locked", t7), ("day-control locked", t8)):
        y, w = t["large_start"].values, T._population_weights(t); bb = float(np.average(y, weights=w))
        rng = np.random.default_rng(0); f_, c_ = np.where(y == 1)[0], np.where(y == 0)[0]; Dd = {k: [] for k in res[n1][tn]}
        for _ in range(500):
            i = np.r_[rng.choice(f_, len(f_)), rng.choice(c_, len(c_))]
            x1, x0 = met(P[(n1, tn)][i], y[i], w[i], bb), met(P[(n0, tn)][i], y[i], w[i], bb)
            for k in Dd: Dd[k].append(x1[k] - x0[k])
        res[n1][tn]["fix - live, 90% CI"] = {k: [float(f"{q:.3g}") for q in np.percentile(v, [5, 95])] for k, v in Dd.items()}
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--growth", "--weights", "--out"):
        ap.add_argument(k, required=True)
    ap.add_argument("--data37")
    a = ap.parse_args()
    if a.data37 and a.out.endswith("d18b.json"):
        fix_test_b(a.data, a.data37, a.growth, a.weights, a.out)
    elif a.data37:
        fix_test(a.data, a.data37, a.growth, a.weights, a.out)
    else:
        main(a.data, a.growth, a.weights, a.out)
