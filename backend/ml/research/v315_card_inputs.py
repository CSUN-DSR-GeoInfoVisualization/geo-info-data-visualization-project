"""Model-card inputs for v3.15 from its saved predictions (no retraining): ml/v314.py (V315=1) wrote v315_oof.npz
(development years, out of fold) and v315_locked_pred.npz (2026 locked window). Writes, in the card's format:
  v315_systems_card.json  {system: {measure: {FireScope, system, verdict}}} with the FWD1 rule (Brier/log loss on
                          fires + random spots), plus "vs v3.10"
  v315_gates.json         {"scoreboard (v3.9, locked)", "scoreboard (blend, locked)"} = v3.15 on the 2026 window
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v315_card_inputs
"""
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import json  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import gates, train_ab as T, v39  # noqa: E402
from ml.input_weights_oof import _load  # noqa: E402
from ml.measure_audit import HIGHER_BETTER, PROBABILITY, paired, population_rows, real_rate_weights  # noqa: E402
from ml.v39g_check import PATHS  # noqa: E402
from ml.v314 import ev_of  # noqa: E402

B = "/home/cohedo/firescope_backfill"
TAG = os.environ.get("TAG", "v315")  # v3.16: TAG=v316


def main():
    dev, _ = _load(*PATHS)
    z = np.load(f"{B}/{TAG}_oof.npz")
    assert (z["idx"] == dev.index.values).all(), "v3.15 OOF does not line up with the development rows"
    p, ph = z["p"], z["ph"]
    y, w, ct, ev, g = dev["large_start"].values, T._population_weights(dev), dev["control_type"].fillna("").values, ev_of(dev), dev["_grp"].values
    pop = population_rows(ct)
    names = list(T._refs(dev)); cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in sorted(np.unique(g)):
        te = g == grp; tr = dev[~te]
        if tr["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        for n, v in gates.fit_reference_probs(T._refs(tr), tr["large_start"].values, T._refs(dev[te]), T._population_weights(tr)).items():
            cal[n][te] = v
    refs, out = T._refs(dev), {}
    for n in names:
        sc = np.asarray(refs[n], float); ok = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(cal[n]); res = {}
        wr = w.copy(); wr[ok & pop] = real_rate_weights(y[ok & pop], w[ok & pop], None)  # AUDIT-1: real tile-day rate
        for rows, keep, ww in ((ok, lambda k: k not in PROBABILITY, w), (ok & pop, lambda k: k in PROBABILITY, wr)):
            r = paired(p[rows], sc[rows], cal[n][rows], y[rows], ww[rows], n_boot=300, events=ev[rows])
            res.update({k: {"FireScope": v["FireScope"], "system": v["system"], "verdict": v["verdict"]} for k, v in r.items()
                        if k in HIGHER_BETTER and keep(k)})
        out[n] = res
        print(n, {k: v["verdict"] for k, v in res.items()}, flush=True)
    wins = sum(1 for n in names for v in out[n].values() if v["verdict"] == "win")
    out["summary"] = {"wins": wins, "of": sum(len(out[n]) for n in names), "rule": "AUDIT-1: Brier skill + log loss on fires + random spots reweighted to the real tile-day rate"}
    json.dump(out, open(f"{B}/{TAG}_systems_card.json", "w"), indent=1)
    # 2026 locked scoreboard for the card (gates + Red Flag own rate)
    weights = json.load(open(f"{B}/event_weights_v0.json"))["weights"]
    add = v39.training_add_fn()
    d = pd.read_csv(f"{B}/merged_v38.csv", low_memory=False, dtype={"lat": str, "lon": str})
    d["pair_key"] = d["lat"] + "," + d["lon"] + "," + d["acq_date"]
    d["lat"], d["lon"] = pd.to_numeric(d["lat"]), pd.to_numeric(d["lon"])
    d = add(T.build_inputs(d, weights))
    gr = pd.read_csv(f"{B}/growth_merged.csv", low_memory=False); gr["control_type"] = ""
    gr = pd.concat([add(T.build_inputs(gr, weights)), d[d["source"].eq("fpa_fod")]], ignore_index=True)
    a, _, locked, _ = T.combined_rows(d, gr)
    dv, test = a[~locked], a[locked]
    zl = np.load(f"{B}/{TAG}_locked_pred.npz")
    assert (zl["idx"] == test.index.values).all(), "v3.15 locked predictions do not line up with the locked rows"
    rep = T._report(test, pd.Series(zl["p"], index=test.index), "large_start", list(T.COLS), ref_train=(dv, "large_start"),
                    w=T._population_weights(test), w_train=T._population_weights(dv))
    json.dump({"scoreboard (v3.9, locked)": rep.get("scoreboard"), "scoreboard (blend, locked)": rep.get("scoreboard"),
               "locked window": "2026 season + south-high region (FWD2)"}, open(f"{B}/{TAG}_gates.json", "w"), indent=1, default=str)
    print(f"wrote {TAG}_systems_card.json + {TAG}_gates.json | wins", wins, flush=True)


if __name__ == "__main__":
    main()
