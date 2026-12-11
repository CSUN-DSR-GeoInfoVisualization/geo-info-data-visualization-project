"""D22: D19 candidate + gust_extreme = max(0, fire-day peak gust - 15.6 m/s) (35 mph, the NWS Red Flag
gust criterion), monotone +1. 20-year out-of-fold scoreboard vs every official system."""
import pandas as pd
from ml import train_ab as T
from ml.research.d18_parts import wind_people
_bi = T.build_inputs
def build_inputs(d, w):
    d = _bi(d, w)
    d["wind_people"] = wind_people(d)
    d["gust_extreme"] = (pd.to_numeric(d["gust_event"], errors="coerce") - 15.6).clip(lower=0)
    return d
T.build_inputs = build_inputs
T.COLS += ["wind_people", "gust_extreme"]; T.CST += [1, 1]
B = "/home/cohedo/firescope_backfill"
from ml.measure_audit import oof_scoreboard
oof_scoreboard(f"{B}/merged_v38.csv", f"{B}/growth_merged.csv", f"{B}/event_weights_v0.json", f"{B}/oof_scoreboard_d22.json")
