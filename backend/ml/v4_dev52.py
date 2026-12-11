"""v4.0-dev.52 RESEARCH (registry D.bj, pre-registered 2026-12-10 before scoring): frozen dev.31 + dry_x_drought =
clip((40 - humidity) / 40, 0, 1) * kbdi / 800 in the DAY part, rising (D.bi: the population top 1 % over-ranks dry-air
days without deep drought)."""
import numpy as np
import pandas as pd

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported

base.EXTRA = list(base.EXTRA) + [("dry_x_drought", 1)]
base.PARTS = {**base.PARTS, "dry_x_drought": ("day",)}
_night = base.with_night


def dry_x_drought(rows):
    rh = pd.to_numeric(rows["humidity"], errors="coerce").values
    kb = pd.to_numeric(rows["kbdi"], errors="coerce").values
    return np.clip((40.0 - rh) / 40.0, 0.0, 1.0) * kb / 800.0


def with_night(rows):
    rows = _night(rows)
    return rows.assign(dry_x_drought=dry_x_drought(rows))


base.with_night = with_night
fit = base.fit
