"""v4.0 shadow artifact (2026-12-05): the frozen dev.31 model (ml/v4_dev31.py) fitted on ALL development rows (the
audit block is spent), for live shadow scoring beside v3.18. Never served on the map.
Percentile climatology per region: out-of-fold predictions on the no-large-fire rows (search folds runs_dev.31 +
the audit run runs_audit.dev31), so a tile's percentile compares it with held-out predictions, as v3.9's did.

  FS_LOCKED_YEARS=2026 PYTHONPATH=. python -m ml.v4_artifact [--version dev.34]   -> ml/models/v4_dev31.pkl (or v4_dev34.pkl) + v4_shadow.json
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


# version -> (module, search-fold runs, audit-block runs); 2026-12-13: dev.34 goes live (owner), dev.31 stays as rollback
VERSIONS = {"dev.31": ("v4_dev31", "runs_dev.31", "runs_audit.dev31ca"), "dev.34": ("v4_dev34", "runs_dev.34", "runs_audit.dev34")}


def climatology(dev, version="dev.31"):
    """Per-region percentiles of out-of-fold predictions on no-large-fire rows, plus "all" (every such row) for live
    regions with no development controls (south-high, 2026-12-06: its NaN percentile broke the grid's DB save)."""
    _, runs, audit = VERSIONS[version]
    p = np.load(f"{D}/{runs}.npz")["p"]
    pa = np.load(f"{D}/{audit}.npz")["p"]  # dev.31: runs_audit.dev31ca, California-only station thunder (2026-12-06)
    aud = (dev["_grp"] == AUDIT).values
    p[aud] = pa[aud]
    assert np.isfinite(p).all(), "every development row needs an out-of-fold prediction"
    ctrl = (dev["large_start"] == 0).values
    region = gates.region_of(dev["lat"].astype(float).values, pd.to_numeric(dev["elevation"]).values)
    clim = {r: np.percentile(p[ctrl & (region == r)], np.arange(101)).tolist() for r in np.unique(region[ctrl])}
    clim["all"] = np.percentile(p[ctrl], np.arange(101)).tolist()
    return clim, ctrl, region


def main(version="dev.31"):
    import importlib
    from ml import v4_dev31
    name = VERSIONS[version][0]
    mod = importlib.import_module(f"ml.{name}")
    dev, b = pd.read_pickle(f"{D}/cache_dev.pkl"), pd.read_pickle(f"{D}/cache_growth.pkl")
    model = mod.fit(dev.copy(), b.copy())
    sample = dev.sample(3000, random_state=0).copy()
    before = model.predict(sample.copy())
    b31 = getattr(model, "base", model)  # dev.34 wraps a dev.31 model
    b31.cc.raw, b31.light = v4_dev31._Raw(b31.cc), v4_dev31._Light(b31.light.model, b31.light.cols)
    assert np.allclose(model.predict(sample.copy()), before, rtol=0, atol=0), "picklable stand-ins changed predictions"
    clim, ctrl, region = climatology(dev, version)
    meta = {"version": f"v4.0-{version}", "trained_at": dt.datetime.now().isoformat(timespec="seconds"), "rows": int(len(dev)),
            "growth_rows": int(len(b)), "module": f"ml.{name}", "k": b31.k, "k_outbreak": b31.k_out,
            "climatology_rows": {r: int((ctrl & (region == r)).sum()) for r in clim if r != "all"}}
    art = {"model": model, "weights": json.load(open(f"{B}/event_weights_v0.json"))["weights"],
           "calib": json.load(open(f"{B}/v311c_calibration.json")), "climatology": clim, "meta": meta}
    joblib.dump(art, os.path.join(MODELS, f"{name}.pkl"), compress=3)
    sw = os.path.join(MODELS, "v4_shadow.json")  # a refit keeps the switch (live_from) and its notes
    old = json.load(open(sw)) if os.path.exists(sw) else {"since": str(dt.date.today())}
    json.dump({**old, "version": f"v4.0-{version}", "artifact": f"{name}.pkl", "refit": str(dt.date.today())}, open(sw, "w"), indent=1)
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
        main(sys.argv[sys.argv.index("--version") + 1] if "--version" in sys.argv else "dev.31")
