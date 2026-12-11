"""v4.0-dev.37b RESEARCH (2026-12-06, registry D.af): dev.37 with the HRRR gust mapped onto the model's blended-column
scale (forecast_correction_h06_blend.json) instead of ERA5's."""
import json

import ml.research.v4_dev37 as base

base.CORR = json.load(open(f"{base.B}/forecast_correction_h06_blend.json"))  # hrrr_gust reads it at call time
fit = base.fit
