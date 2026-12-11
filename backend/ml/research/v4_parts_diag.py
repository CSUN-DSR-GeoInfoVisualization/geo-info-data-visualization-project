"""v4.0 diagnosis (2026-12-03): per search fold, fit the candidate and record each part's score for the held-out rows
(place, day, growth, the case-crossover blend, the v3.7 part, lightning) so a miss can be traced to the part that
ranks it low. Writes v4/parts_<tag>.pkl. Same folds as ml/v4_eval; never touches the audit block.
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v4_parts_diag --tag dev.11
"""
import argparse
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import v39, v4_candidate as C  # noqa: E402
from ml.v4_eval import AUDIT, D  # noqa: E402


def parts(m, rows):
    cc = m.cc
    X = pd.DataFrame(rows[cc.cols].values.astype(float), columns=cc.cols)
    clip = lambda q: np.clip(q, 1e-9, 1 - 1e-9)
    part = lambda f: clip(f[0].predict_proba(f[1].transform(X[f[2]].values))[:, 1])
    return {"place": v39._logit(part(cc.p)), "day": v39.BETA * v39._logit(part(cc.d)), "growth": C.GROWTH_W * np.log(part(cc.b)),
            "p37": m._p37(rows), "light": m.light(rows), "p": m.predict(rows)}


def main(tag):
    dev, b = pd.read_pickle(f"{D}/cache_dev.pkl"), pd.read_pickle(f"{D}/cache_growth.pkl")
    out = []
    for g in sorted(set(dev["_grp"].unique()) - {AUDIT}):
        tr = (dev["_grp"] != g) & (dev["_grp"] != AUDIT); te = dev["_grp"] == g
        m = C.fit(dev[tr].copy(), b[(b["_grp"] != g) & (b["_grp"] != AUDIT)].copy())
        r = pd.DataFrame(parts(m, dev[te].copy()), index=dev.index[te])
        out.append(r); print(f"  fold {g}: {int(te.sum())} rows", flush=True)
    pd.concat(out).to_pickle(f"{D}/parts_{tag}.pkl"); print("DONE", tag, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--tag", required=True); main(ap.parse_args().tag)
