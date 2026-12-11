"""v4.0-dev.55 RESEARCH (registry D.bm, pre-registered 2026-12-10 before scoring): dev.53 with lfmc_anom (live fuel
moisture anomaly) in the PLACE and day parts instead of the day part only."""
import ml.research.v4_dev53 as d53
from ml.research.v4_dev53 import base

base.PARTS = {**base.PARTS, "lfmc_anom": ("place", "day")}
fit = d53.fit
