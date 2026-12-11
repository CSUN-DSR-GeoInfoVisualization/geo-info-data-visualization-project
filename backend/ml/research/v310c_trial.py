"""v3.10c (pre-registered 2026-12-01 21:05 PST, BI diagnosis; built 2026-12-02): v3.10 inputs + 10-hour dead fuel
moisture. Burning Index-only catches were September grass / light-brush fires; BI uses 1-h/10-h fine dead fuel,
FireScope only 100-h/1000-h. fm10 = NFDRS-1978 10-hour moisture without fuel sticks (Cohen & Deeming 1985:
1.28 x EMC at the afternoon humidity minimum), computed per independent source (RTMA, ERA5, MERRA-2 temperature +
day's minimum RH) and averaged (>= 2 sources required, else blank). Monotone: wetter fine fuel = lower risk (-1).
Morning availability (lesson 21): same as the live day-of weather inputs (forecast at scoring time).
  OMP_NUM_THREADS=4 PYTHONPATH=. python -m ml.research.v310c_trial
"""
import numpy as np
import pandas as pd

from ml import v39, train_ab as T
from ml.fuel_moisture import emc
from ml.input_trial import B, trial

SRC = (("rtma_temperature_celsius", "rtma_rh_min_event"), ("era5_temperature_celsius", "era5_rh_min_event"),
       ("merra2_temperature_celsius", "merra2_rh_min_event"))
_emc = np.vectorize(lambda t, rh: emc(t, rh) if np.isfinite(t) and np.isfinite(rh) else np.nan)


def fm10(df):
    vals = []
    for tc, rc in SRC:
        t = pd.to_numeric(df[tc], errors="coerce").values if tc in df else np.full(len(df), np.nan)
        rh = pd.to_numeric(df[rc], errors="coerce").clip(0, 100).values if rc in df else np.full(len(df), np.nan)
        vals.append(1.28 * _emc(t, rh))
    v = np.vstack(vals)
    n = np.isfinite(v).sum(0)
    with np.errstate(invalid="ignore"):
        out = np.nanmean(np.where(np.isfinite(v), v, np.nan), axis=0)
    return np.where(n >= 2, out, np.nan)


def main():
    def add_fn(df, _v39=v39.training_add_fn()):
        df = _v39(df)
        df["fm10"] = fm10(df)
        return df

    keep = [i for i, c in enumerate(T.COLS) if c != "road_m"]  # the live v3.10 inputs in both arms
    T.COLS[:] = [T.COLS[i] for i in keep] + [c for c in v39.NEW if c not in T.COLS]
    T.CST[:] = [T.CST[i] for i in keep] + list(v39.NEW_CST)
    res = trial("v3.10c (pre-registered): v3.10 + 10-hour dead fuel moisture (NFDRS-1978, mean of RTMA/ERA5/MERRA-2)",
                add_fn, ["fm10"], [-1], f"{B}/v310c.json")
    print("DECISION v3.10c:", res.get("decision"), flush=True)


if __name__ == "__main__":
    main()
