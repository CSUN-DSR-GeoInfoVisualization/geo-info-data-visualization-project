"""D41 / D42 (2026-11-30): cheap candidate inputs.

D41 ocean-climate state: NOAA ONI and MEI.v2 (ENSO) and ERSST v5 PDO, monthly, free (backend/data/climate_indices).
    Each row gets the PREVIOUS month's value (what was known at the time). Missing codes (-99.9, 99.99) are blank.
D42 human calendar: weekend, federal holiday +/- 1 day, and the July 3-6 fireworks window.
"""
import os

import numpy as np
import pandas as pd

_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "climate_indices")


def _table(fname, first_year):
    """Year x 12 table from a NOAA text file; values outside +/-9 (missing codes) become NaN."""
    rows = {}
    for line in open(os.path.join(_DIR, fname)):
        p = line.split()
        if len(p) == 13 and p[0].isdigit() and int(p[0]) >= first_year:
            v = np.array([float(x) for x in p[1:]])
            v[np.abs(v) > 9] = np.nan
            rows[int(p[0])] = v
    return rows


def climate_indices(df):
    dt = pd.to_datetime(df["acq_date"].astype(str), errors="coerce") - pd.DateOffset(months=1)
    y, m = dt.dt.year.values, dt.dt.month.values
    for name, fname, fy in (("enso_oni", "oni.data", 1950), ("enso_mei", "meiv2.data", 1979), ("pdo", "ersst.v5.pdo.dat", 1950)):
        t = _table(fname, fy)
        df[name] = [t[a][b - 1] if a in t else np.nan for a, b in zip(y, m)]
    return df


def human_calendar(df):
    from pandas.tseries.holiday import USFederalHolidayCalendar
    d = pd.to_datetime(df["acq_date"].astype(str), errors="coerce")
    hol = USFederalHolidayCalendar().holidays(start="1990-01-01", end="2030-12-31")
    near = set()
    for h in hol:
        near.update({h - pd.Timedelta(days=1), h, h + pd.Timedelta(days=1)})
    df["weekend"] = (d.dt.dayofweek >= 5).astype(float)
    df["holiday_window"] = d.isin(near).astype(float)
    df["july4_window"] = ((d.dt.month == 7) & d.dt.day.between(3, 6)).astype(float)
    return df


def moisture_extras(df):
    """D45 dew point (deg C) from the blended temperature and humidity (RTMA + ERA5 + MERRA-2), Magnus
    formula. D46 overnight humidity recovery = gridMET daily maximum RH (research only: one source)."""
    t = pd.to_numeric(df["air_temp_encoded"], errors="coerce") * 0.02 - 273.15
    rh = pd.to_numeric(df["humidity"], errors="coerce").clip(1, 100)
    a, b = 17.62, 243.12
    g = np.log(rh / 100) + a * t / (b + t)
    df["dewpoint"] = b * g / (a - g)
    if "gridmet_rmax" in df:
        df["rh_max_overnight"] = pd.to_numeric(df["gridmet_rmax"], errors="coerce")
    return df
