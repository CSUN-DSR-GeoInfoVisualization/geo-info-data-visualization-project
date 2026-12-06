"""v4.0 shadow artifact (2026-12-05): the frozen dev.31 model (ml/v4_dev31.py) fitted on ALL development rows (the
audit block is spent), for live shadow scoring beside v3.18. Never served on the map.
Percentile climatology per region: out-of-fold predictions on the no-large-fire rows (search folds runs_dev.31 +
the audit run runs_audit.dev31), so a tile's percentile compares it with held-out predictions, as v3.9's did.

  FS_LOCKED_YEARS=2026 PYTHONPATH=. python -m ml.v4_artifact   -> ml/models/v4_dev31.pkl + v4_shadow.json
"""
import datetime as dt
import json
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import joblib  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import gates  # noqa: E402
from ml.v4_eval import AUDIT, D  # noqa: E402

MODELS = os.path.join(os.path.dirname(__file__), "models")
B = "/home/cohedo/firescope_backfill"


def climatology(dev):
    """Per-region percentiles of out-of-fold predictions on no-large-fire rows, plus "all" (every such row) for live
    regions with no development controls (south-high, 2026-12-06: its NaN percentile broke the grid's DB save)."""
    p = np.load(f"{D}/runs_dev.31.npz")["p"]
    pa = np.load(f"{D}/runs_audit.dev31ca.npz")["p"]  # 2026-12-06: California-only station thunder (audit.dev31 had OR/NV mixed in)
    aud = (dev["_grp"] == AUDIT).values
    p[aud] = pa[aud]
    assert np.isfinite(p).all(), "every development row needs an out-of-fold prediction"
    ctrl = (dev["large_start"] == 0).values
    region = gates.region_of(dev["lat"].astype(float).values, pd.to_numeric(dev["elevation"]).values)
    clim = {r: np.percentile(p[ctrl & (region == r)], np.arange(101)).tolist() for r in np.unique(region[ctrl])}
    clim["all"] = np.percentile(p[ctrl], np.arange(101)).tolist()
    return clim, ctrl, region


def main():
    from ml import v4_dev31
    dev, b = pd.read_pickle(f"{D}/cache_dev.pkl"), pd.read_pickle(f"{D}/cache_growth.pkl")
    model = v4_dev31.fit(dev.copy(), b.copy())
    sample = dev.sample(3000, random_state=0).copy()
    before = model.predict(sample.copy())
    model.cc.raw, model.light = v4_dev31._Raw(model.cc), v4_dev31._Light(model.light.model, model.light.cols)
    assert np.allclose(model.predict(sample.copy()), before, rtol=0, atol=0), "picklable stand-ins changed predictions"
    clim, ctrl, region = climatology(dev)
    meta = {"version": "v4.0-dev.31", "trained_at": dt.datetime.now().isoformat(timespec="seconds"), "rows": int(len(dev)),
            "growth_rows": int(len(b)), "module": "ml.v4_dev31", "k": model.k, "k_outbreak": model.k_out,
            "climatology_rows": {r: int((ctrl & (region == r)).sum()) for r in clim if r != "all"}}
    art = {"model": model, "weights": json.load(open(f"{B}/event_weights_v0.json"))["weights"],
           "calib": json.load(open(f"{B}/v311c_calibration.json")), "climatology": clim, "meta": meta}
    joblib.dump(art, os.path.join(MODELS, "v4_dev31.pkl"), compress=3)
    sw = os.path.join(MODELS, "v4_shadow.json")  # a refit keeps the switch (live_from) and its notes
    old = json.load(open(sw)) if os.path.exists(sw) else {"since": str(dt.date.today())}
    json.dump({**old, "version": "v4.0-dev.31", "artifact": "v4_dev31.pkl", "refit": str(dt.date.today())}, open(sw, "w"), indent=1)
    print("artifact", meta, flush=True)


if __name__ == "__main__":
    import sys
    if "--climatology-only" in sys.argv:  # refresh the climatology in the shipped artifact; the model is untouched
        f = os.path.join(MODELS, "v4_dev31.pkl")
        art = joblib.load(f)
        art["climatology"] = climatology(pd.read_pickle(f"{D}/cache_dev.pkl"))[0]
        joblib.dump(art, f, compress=3)
        print("climatology regions", sorted(art["climatology"]))
    else:
        main()
