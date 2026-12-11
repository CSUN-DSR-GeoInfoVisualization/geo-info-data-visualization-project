"""v4.0 removal test (registry D.bp, pre-registered 2026-12-10): dev.31 with one input blanked everywhere it enters.
The input comes from the env var FS_RM (night_thunder, night_thunder_150, grass_share or shrub_share)."""
import os

import numpy as np

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported

RM = os.environ["FS_RM"]
assert RM in ("night_thunder", "night_thunder_150", "grass_share", "shrub_share"), RM
# 2026-12-10 23:15 fix: the lightning part cannot fit an all-blank column, so the overnight-thunder inputs are also taken
# out of its input list (and out of the growth part's list); blanking still switches off the outbreak level band
base._V314.LIGHT = [(c, k) for c, k in base._V314.LIGHT if c != RM]
base.EXTRA = [(c, k) for c, k in base.EXTRA if c != RM]
_night = base.with_night


def with_night(rows):
    return _night(rows).assign(**{RM: np.nan})


base.with_night = with_night
fit = base.fit
