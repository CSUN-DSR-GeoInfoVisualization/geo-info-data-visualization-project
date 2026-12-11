"""NEXRAD storm cells as the lightning proxy before GOES GLM (LTG2, 2026-12-01).

Source: NOAA NCEI SWDI, public NEXRAD Level-3 storm-cell structure (nx3structure: VIL, max reflectivity) and hail
signatures (nx3hail) over California, one raw CSV per month (scripts_local/nexrad_backfill.py). Same footprint as
ml.glm.lightning_event: everything within `km` of each row's point on its UTC day, so the two lightning sources share
one definition and the input exists for every year (lesson 19: no blank-before-2018 column).

  PYTHONPATH=. python -m ml.research.nexrad check   # 2018+ rows: how well storm cells track GLM flashes (calibration)
"""
import os

import numpy as np
import pandas as pd

DIR = "/home/cohedo/firescope_backfill/nexrad_monthly"
_month: dict = {}


def _load(kind, month):
    key = (kind, month)
    if key not in _month:
        f = os.path.join(DIR, f"{kind}_{month}.csv")
        d = pd.read_csv(f, comment="#") if os.path.exists(f) and os.path.getsize(f) > 0 else pd.DataFrame()
        if d.empty or "ZTIME" not in d:  # SWDI returns a 'summary / count,0' stub for a month with no records
            d = pd.DataFrame(columns=["day", "LAT", "LON", "VIL"])
        else:
            d = d[d["ZTIME"].astype(str).str.match(r"\d{4}-\d{2}-\d{2}T")].copy()  # drop the trailing summary lines
            d["day"] = d["ZTIME"].astype(str).str[:10]
            for c in ("LAT", "LON", "VIL"):
                if c in d:
                    d[c] = pd.to_numeric(d[c], errors="coerce")
        _month[key] = d
    return _month[key]


def storm_event(rows, km=25.0):
    """Per row (lat, lon, acq_date): storm cells and hail signatures within `km` on the row's UTC day, and the
    strongest cell's VIL (kg/m2). Months that were never downloaded give NaN (unknown), not 0."""
    out = np.full((len(rows), 3), np.nan)
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    day = rows["acq_date"].astype(str).str[:10].values
    for d in np.unique(day):
        idx = np.flatnonzero(day == d)
        m = d[:7]
        if not os.path.exists(os.path.join(DIR, f"nx3structure_{m}.csv")):
            continue
        cells = _load("nx3structure", m)
        if cells.empty:  # no storm cells anywhere in California for a whole month = an archive gap, not calm: blank
            continue
        hail = _load("nx3hail", m)  # zero hail in a month is normal
        c = cells[cells["day"] == d]
        h = hail[hail["day"] == d]
        for i in idx:
            def near(t):
                if t.empty:
                    return np.zeros(0, bool)
                dy = (t["LAT"].values - lat[i]) * 111.0
                dx = (t["LON"].values - lon[i]) * 111.0 * np.cos(np.radians(lat[i]))
                return dx * dx + dy * dy <= km * km
            nc, nh = near(c), near(h)
            out[i] = (nc.sum(), nh.sum(), c["VIL"].values[nc].max() if nc.any() else 0.0)
    return pd.DataFrame(out, columns=["nexrad_cells", "nexrad_hail", "nexrad_vil_max"], index=rows.index)


def check():
    """Calibration evidence on 2018+: do NEXRAD storm cells near a row track GLM flashes near it?"""
    from ml import glm
    d = pd.read_csv("/home/cohedo/firescope_backfill/merged_v38.csv", usecols=["lat", "lon", "acq_date", "fire"], low_memory=False)
    d = d[(d["acq_date"] >= "2018-02-13") & (d["acq_date"] < "2023-06-01")].sample(6000, random_state=0)
    g = pd.Series(np.asarray(glm.lightning_event(d, "/home/cohedo/firescope_backfill/glm_daily"), float), index=d.index)
    s = storm_event(d)
    ok = g.notna() & s["nexrad_cells"].notna()
    a, b = (g[ok] > 0), (s.loc[ok, "nexrad_cells"] > 0)
    print("rows", int(ok.sum()), "| GLM lightning days", int(a.sum()), "| NEXRAD storm days", int(b.sum()))
    print("agreement: both", int((a & b).sum()), "GLM only", int((a & ~b).sum()), "NEXRAD only", int((~a & b).sum()))
    print("spearman(log1p GLM, log1p cells) =", round(float(pd.Series(np.log1p(g[ok].values)).corr(pd.Series(np.log1p(s.loc[ok, 'nexrad_cells'].values)), method="spearman")), 3))


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["check"]:
        check()
