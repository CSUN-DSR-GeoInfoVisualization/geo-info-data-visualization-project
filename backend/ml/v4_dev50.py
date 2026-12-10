"""v4.0-dev.50 RESEARCH (registry D.bb, pre-registered 2026-12-10 before scoring): frozen dev.31 + the same-day
dry-thunder inputs own_dry_thunder and lightning_risk in the case-crossover DAY part, rising. D.bb: dev.31's lightning
part separates the warning-only lightning fires (6x the population level) but tops out near 8e-5, a fifth of the alarm
cut, so the signal never reaches the ranking; boosting that part lost (dev.17-19), night thunder in the day part cut
PR-AUC (dev.25/26). Nothing else changes."""
import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported

base.EXTRA = list(base.EXTRA) + [("own_dry_thunder", 1), ("lightning_risk", 1)]
base.PARTS = {**base.PARTS, "own_dry_thunder": ("day",), "lightning_risk": ("day",)}
fit = base.fit
