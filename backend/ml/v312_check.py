"""v3.12 (pre-registered 2026-12-02 06:55 PST, after v3.11c/d): lightning as its own part, not one more input.
Lightning starts ~8 % of fires and any lightning column in the shared day model disturbed the which-day ranking of
the human-caused majority (v3.11c/d all-rows losses). So: P = 1 - (1 - P_v3.10)(1 - P_lightning).
  P_v3.10: the shipped v3.10 recipe's own out-of-fold blend (v310b1 scores + v3.7 half, as in ml/research/v310_check.py).
  P_lightning: a small monotone model trained ONLY to find large lightning-caused starts (FPA cause 'Natural') vs
  every other row, same 20-year groups out of fold, inputs known by morning: lightning_risk (SPC Day-1 outlook +
  prior-3-day station thunder, ml/thunder_risk.py, v3.11c calibration), day min RH, KBDI, 1000-h fuel, elevation, EVI.
Judged like a release: head-to-head vs v3.10 OOF on the same rows + vs the 7 official systems; locked gates follow
only if this shows no loss.   OMP_NUM_THREADS=2 PYTHONPATH=. python -m ml.v312_check
"""
import json

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from ml import gates, train_ab as T
from ml.input_weights_oof import _load, _oof
from ml.measure_audit import HIGHER_BETTER, paired
from ml.v39g_check import PATHS, blend_oof

B = "/home/cohedo/firescope_backfill"
LIGHT = [("lightning_risk", 1), ("rh_min_event", -1), ("kbdi", 1), ("fm1000", -1), ("elevation", 0), ("evi", 0)]


def lightning_risk(dev):
    x = pd.read_csv(f"{B}/x_v311c_merged.csv")
    c = json.load(open(f"{B}/v311c_calibration.json")); w = np.array(c["coef"][0]); b0 = c["intercept"][0]
    f = np.c_[x["spc_category"].fillna(0), x["spc_category"].notna(), x["prior_thunder"].fillna(0), x["prior_thunder"].notna()]
    x["lightning_risk"] = 1 / (1 + np.exp(-(b0 + f @ w)))
    x.loc[x["spc_category"].isna() & x["prior_thunder"].isna(), "lightning_risk"] = np.nan
    k = lambda t: list(zip(pd.to_numeric(t["lat"]).round(4), pd.to_numeric(t["lon"]).round(4), t["acq_date"].astype(str).str[:10]))
    return pd.Series(x["lightning_risk"].values, index=pd.MultiIndex.from_tuples(k(x))).groupby(level=[0, 1, 2]).first().reindex(k(dev)).values


def main():
    dev, _ = _load(*PATHS)
    z = np.load(f"{B}/v310b1_recipe_scores.npz")
    assert (z["idx"] == dev.index.values).all(), "v3.10 scores do not line up with the check rows"
    _, p37 = _oof(("v3.7 recipe", [], PATHS))
    ph = blend_oof(dev, z["with_"], p37)
    raw = pd.read_csv(PATHS[0], usecols=["lat", "lon", "acq_date", "fpa_cause"], low_memory=False)
    raw = raw.drop_duplicates(["lat", "lon", "acq_date"]).set_index(["lat", "lon", "acq_date"])["fpa_cause"]
    cause = raw.reindex(list(zip(dev["lat"], dev["lon"], dev["acq_date"].astype(str)))).values
    y, g, w = dev["large_start"].values, dev["_grp"].values, T._population_weights(dev)
    yl = ((y == 1) & (pd.Series(cause).astype(str).str.contains("Natural").values)).astype(int)
    dev = dev.copy(); dev["lightning_risk"] = lightning_risk(dev)
    cols = [c for c, _ in LIGHT if c in dev]; cst = [k for c, k in LIGHT if c in dev]
    X = dev[cols].apply(pd.to_numeric, errors="coerce").values
    print("rows", len(dev), "| large fires", int(y.sum()), "| large lightning-caused", int(yl.sum()), "| inputs", cols, flush=True)
    pl = np.full(len(dev), np.nan)
    for grp in np.unique(g):
        te = g == grp; tr = ~te
        if yl[tr].sum() < 10:
            continue
        m = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, monotonic_cst=cst,
                                           l2_regularization=1.0, random_state=0).fit(X[tr], yl[tr], sample_weight=w[tr])
        pl[te] = m.predict_proba(X[te])[:, 1]
    p = 1 - (1 - ph) * (1 - np.nan_to_num(pl))
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    m = ~np.isnan(p) & ~np.isnan(ph)
    r = paired(p[m], ph[m], ph[m], y[m], w[m], n_boot=300, events=ev[m])
    res = {"candidate": "v3.12: v3.10 + separate lightning part", "lightning fires": int(yl.sum()),
           "vs v3.10": {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}}
    print("vs v3.10:", {k: v[0] for k, v in res["vs v3.10"].items()}, flush=True)
    lt = yl == 1
    print("lightning fires: mean rank pct v3.10", round(float(pd.Series(ph[m]).rank(pct=True)[lt[m]].mean()), 3),
          "-> v3.12", round(float(pd.Series(p[m]).rank(pct=True)[lt[m]].mean()), 3), flush=True)
    names = list(T._refs(dev)); cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(np.unique(g)):
        te = g == grp; tr_a = dev[~te]
        if tr_a["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        for n, v in gates.fit_reference_probs(T._refs(tr_a), tr_a["large_start"].values, T._refs(dev[te]), T._population_weights(tr_a)).items():
            cal[n][te] = v
    refs = T._refs(dev)
    for n in names:
        sc = np.asarray(refs[n], float); mm = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(cal[n])
        rr = paired(p[mm], sc[mm], cal[n][mm], y[mm], w[mm], n_boot=300, events=ev[mm])
        res[n] = {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in rr.items() if k in HIGHER_BETTER}
        print(n, {k: v[0] for k, v in res[n].items()}, flush=True)
    json.dump(res, open(f"{B}/v312_systems.json", "w"), indent=1, default=str)
    np.savez(f"{B}/v312_oof.npz", p=p, ph=ph, pl=pl, idx=dev.index.values)


if __name__ == "__main__":
    main()
