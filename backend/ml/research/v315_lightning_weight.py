"""Earned weight of v3.15's lightning part, measured like every other input (ml/v39_weights.py): ranking lost on the
development years out of fold when it is removed (v3.15 vs v3.10 scores, same rows), paired event-clustered
bootstrap, 90 % CI, overall and which-day. Writes v315_weights.json = v39_weights.json + lightning_risk.
  PYTHONPATH=. python -m ml.research.v315_lightning_weight
"""
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")

import json  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml import gates, train_ab as T  # noqa: E402
from ml.input_weights_oof import _load  # noqa: E402
from ml.v39_weights import _boot  # noqa: E402
from ml.v39g_check import PATHS  # noqa: E402

B = "/home/cohedo/firescope_backfill"


def main():
    dev, _ = _load(*PATHS)
    z = np.load(f"{B}/v315_oof.npz")
    assert (z["idx"] == dev.index.values).all()
    y, w = dev["large_start"].values, T._population_weights(dev)
    ct = dev["control_type"].fillna("").values
    ev = dev["acq_date"].astype(str).values + "|" + gates.region_of(dev["lat"].values, pd.to_numeric(dev["elevation"]).fillna(0).values)
    designs = {"overall": np.ones(len(dev), bool), "which_day": (dev["fire"].values == 1) | (ct == "same_place_day")}
    e = {k: _boot(z["p"][m], z["ph"][m], y[m], w[m], ev[m]) for k, m in designs.items()}
    vs = [e[k]["verdict"] for k in designs]
    e["verdict"] = "over-fitted" if "over-fitted" in vs else "earns its weight" if "earns its weight" in vs else "not yet proven"
    e["parts"] = ["lightning part"]
    wj = json.load(open(f"{B}/v39_weights.json"))
    wj["inputs"]["lightning_risk"] = e
    wj["model"] = "v3.15 (v3.10 inputs from the v3.9 study + lightning part measured on the 2026-locked split)"
    json.dump(wj, open(f"{B}/v315_weights.json", "w"), indent=1)
    print("lightning_risk", e, flush=True)


if __name__ == "__main__":
    main()
