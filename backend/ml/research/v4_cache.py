"""v4.0 autoresearch: one frozen cache of every development row with every candidate input precomputed, so each
experiment loads in seconds. Development rows = FS_LOCKED_YEARS=2026 split (the 2026 season + south-high stay out).
Inputs: the v3.9-family construction (ml.v39.training_add_fn), fuel type (F1), lightning risk, dry thunder.
  FS_LOCKED_YEARS=2026 PYTHONPATH=. python -m ml.research.v4_cache     -> ~/firescope_backfill/v4/cache_{dev,growth}.pkl
"""
import os

os.environ.setdefault("FS_LOCKED_YEARS", "2026")
os.environ["V318F"] = "1"  # applies the fuel-type patch to ml.v39 (training_add_fn, NEW, PARTS)

import pandas as pd  # noqa: E402

import ml.v314 as V  # noqa: E402
from ml import train_ab as T, v39  # noqa: E402
from ml.input_weights_oof import _load  # noqa: E402
from ml.v312_check import lightning_risk  # noqa: E402
from ml.v39g_check import PATHS  # noqa: E402

OUT = "/home/cohedo/firescope_backfill/v4"


def main():
    assert T.LOCKED_YEARS == (2026,)
    add = v39.training_add_fn()
    _bi = T.build_inputs
    T.build_inputs = lambda d, w: add(_bi(d, w))
    try:
        dev, b = _load(*PATHS)
    finally:
        T.build_inputs = _bi
    for t in (dev, b):
        t["lightning_risk"] = lightning_risk(t)
        V.add_dry(t)
    dev.to_pickle(f"{OUT}/cache_dev.pkl"); b.to_pickle(f"{OUT}/cache_growth.pkl")
    print("dev", dev.shape, "| growth", b.shape, "| inputs present:",
          [c for c in ("grass_share", "shrub_share", "lightning_risk", "spc_dry_thunder", "own_dry_thunder") if c in dev], flush=True)


if __name__ == "__main__":
    main()
