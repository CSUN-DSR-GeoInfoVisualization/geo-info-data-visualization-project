"""V39 recipe (case-crossover + years since fire + overnight humidity recovery) vs every official system,
20 years out of fold, event-clustered; research preview (overnight humidity is still one source)."""
import json, sys, numpy as np, pandas as pd
from sklearn.isotonic import IsotonicRegression
from ml import gates, train_ab as T
from ml.input_weights_oof import _load
from ml.measure_audit import HIGHER_BETTER, paired
B = "/home/cohedo/firescope_backfill"
dev, _ = _load(f"{B}/merged_v38.csv", f"{B}/growth_merged.csv", f"{B}/event_weights_v0.json")
SCORES = sys.argv[1] if len(sys.argv) > 1 else f"{B}/v39_recipe_capped_scores.npz"
OUT = sys.argv[2] if len(sys.argv) > 2 else f"{B}/v39_systems.json"
z = np.load(SCORES); assert (z["idx"] == dev.index.values).all()
s = z["with_"]; y, g, w = dev["large_start"].values, dev["_grp"].values, T._population_weights(dev)
p = np.full(len(dev), np.nan); ok = ~np.isnan(s)
for grp in np.unique(g[ok]):
    tr, te = ok & (g != grp), ok & (g == grp)
    p[te] = IsotonicRegression(out_of_bounds="clip", y_min=1e-7, y_max=0.003).fit(s[tr], y[tr], sample_weight=w[tr]).predict(s[te])
names = list(T._refs(dev)); cal = {n: np.full(len(dev), np.nan) for n in names}
for grp in sorted(dev["_grp"].unique()):
    te = (dev["_grp"] == grp).values; tr_a = dev[~te]
    if tr_a["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0: continue
    for n, v in gates.fit_reference_probs(T._refs(tr_a), tr_a["large_start"].values, T._refs(dev[te]), T._population_weights(tr_a)).items():
        cal[n][te] = v
ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
refs = T._refs(dev); res = {}
for n in names:
    sc = np.asarray(refs[n], float); m = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(cal[n])
    r = paired(p[m], sc[m], cal[n][m], y[m], w[m], n_boot=300, events=ev[m]); res[n] = r
    print(n, {k: (v["verdict"], v["FireScope"], v["system"]) for k, v in r.items() if k in HIGHER_BETTER}, flush=True)
json.dump(res, open(OUT, "w"), indent=1)
