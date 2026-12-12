"""v4.0 finish-line check vs the 7 official systems on the SEARCH folds (audit block 402 excluded), for a saved run.
Same rules as ml/v4_eval: ranking on all rows; Brier and log loss on fires + random spots at the real rate. Each
system's score is calibrated on the other folds (gates.fit_reference_probs), as in every scoreboard since v3.9.
  PYTHONPATH=. python -m ml.research.v4_systems --tag dev.9
  PYTHONPATH=. python -m ml.research.v4_systems --tag audit.dev31 --audit   (added 2026-12-05 before the audit was run: the same
  test on the AUDIT block's rows; each system calibrated on the search blocks, as FireScope was trained on them)
"""
import argparse
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import json  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import gates, train_ab as T  # noqa: E402
from ml.measure_audit import HIGHER_BETTER, PROBABILITY, paired, population_rows, real_rate_weights  # noqa: E402
from ml.v4_eval import AUDIT, D, _ev  # noqa: E402

PER_YEAR = os.environ.get("FS_PER_YEAR") == "1"


def main(tag, audit=False):
    full = pd.read_pickle(f"{D}/cache_dev.pkl")
    s = (full["_grp"] == AUDIT).values if audit else (full["_grp"] != AUDIT).values
    dev = full[s].copy(); p = np.load(f"{D}/runs_{tag}.npz")["p"][s]
    y, w, ct, ev, g = dev["large_start"].values, T._population_weights(dev), dev["control_type"].fillna("").values, _ev(dev), dev["_grp"].values
    yrs = dev["acq_date"].astype(str).str[:4].astype(int).values
    pop = population_rows(ct)
    names = list(T._refs(dev)); cal = {n: np.full(len(dev), np.nan) for n in names}
    for grp in [] if audit else sorted(np.unique(g)):
        te = g == grp; tr = dev[~te]
        if tr["large_start"].sum() < 20 or dev.loc[te, "large_start"].sum() == 0:
            continue
        for n, v in gates.fit_reference_probs(T._refs(tr), tr["large_start"].values, T._refs(dev[te]), T._population_weights(tr)).items():
            cal[n][te] = v
    if audit:
        tr = full[~s]
        cal = gates.fit_reference_probs(T._refs(tr), tr["large_start"].values, T._refs(dev), T._population_weights(tr))
        cal = {n: np.asarray(cal[n], float) for n in names}
    refs, out, open_ = T._refs(dev), {}, []
    for n in names:
        sc = np.asarray(refs[n], float); ok = ~np.isnan(p) & ~np.isnan(sc) & ~np.isnan(cal[n]); res = {}
        wr = w.copy(); m_ = ok & pop
        # FS_PER_YEAR=1 (registry D.bz, 2026-12-12): each year at its own real rate, as lesson 27 set and ml.v4_eval already
        # does; default stays the flat average so every earlier verdict reproduces. Output gets the _py suffix.
        wr[m_] = real_rate_weights(y[m_], w[m_], None, years=yrs[m_] if PER_YEAR else None)
        for rows, keep, ww in ((ok, lambda k: k not in PROBABILITY, w), (ok & pop, lambda k: k in PROBABILITY, wr)):
            r = paired(p[rows], sc[rows], cal[n][rows], y[rows], ww[rows], n_boot=300, events=ev[rows])
            res.update({k: (v["verdict"], v["FireScope"], v["system"], v["diff_median"]) for k, v in r.items() if k in HIGHER_BETTER and keep(k)})
        out[n] = res
        open_ += [f"{n}: {k} {v[0]}" for k, v in res.items() if v[0] != "win"]
        print(n, {k: v[0] for k, v in res.items()}, flush=True)
    wins = sum(1 for n in names for v in out[n].values() if v[0] == "win")
    out["summary"] = {"wins": wins, "of": sum(len(out[n]) for n in names), "not won": open_}
    # Owner rule 2026-12-04 (pre-registered): a PR-AUC tie counts as won only when precision top 1% is a win against
    # that system AND FireScope's PR-AUC is higher; it is reported as statistically unresolvable. Owner 2026-12-07: "higher"
    # = the bootstrap median of FireScope - system > 0, not the point estimate (one rank swap among the top 3 of 38,142
    # rows moved dev.45's point estimate 26 %, registry 2026-12-07).
    top_rank = {n: out[n]["PR-AUC"][0] == "tie" and out[n].get("precision top 1%", ("",))[0] == "win" and float(out[n]["PR-AUC"][3]) > 0
                for n in names if "PR-AUC" in out[n]}
    still = [x for x in open_ if not (x.endswith("PR-AUC tie") and top_rank.get(x.split(": PR-AUC")[0]))]
    out["finish_line"] = {"rule": "PR-AUC tie counts as won when top-1% precision wins and the bootstrap median PR-AUC difference is > 0 (owner 2026-12-04, median 2026-12-07)",
                          "PR-AUC ties won by the top-rank rule": [n for n, v in top_rank.items() if v], "still not won": still}
    json.dump(out, open(f"{D}/systems_{tag}{'_py' if PER_YEAR else ''}.json", "w"), indent=1, default=str)
    print("SYSTEMS" + (" (per-year rate)" if PER_YEAR else ""), tag, wins, "of", out["summary"]["of"], "| not won:", open_, "| finish line, still not won:", still, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--tag", required=True); ap.add_argument("--audit", action="store_true")
    a = ap.parse_args(); main(a.tag, a.audit)
