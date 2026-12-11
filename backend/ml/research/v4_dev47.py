"""v4.0-dev.47 RESEARCH (registry D.ao, pre-registered 2026-12-07 before scoring): frozen dev.31 + thunder_fade =
observed overnight thunder at the place over the 7 days before, halving per day back:
  sum_{k=1..7} 0.5**(k-1) * night_thunder(D-k) / sum of the weights present (blank if no day has a value).
night_thunder(d) = ml.night_lightning.station_night (ASOS thunder share within 50 km, 24 h ending 12:00 UTC on d):
known before 06:00, 2001+, and live (IEM ASOS). Replaces the NWS LAL input, which NWS stopped issuing after 2024.
Holdover literature: most lightning fires are found within 1-3 days, few after 3 (gamma-shaped). Day part (rising):
the lightning part was inert for the 06:00 alarm list three times (D.ag, D.ak, D.an)."""
import datetime as dt

import numpy as np

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported

base.EXTRA = list(base.EXTRA) + [("thunder_fade", 1)]
base.PARTS = {**base.PARTS, "thunder_fade": ("day",)}
_night = base.with_night
W = [0.5 ** k for k in range(7)]


def with_night(rows):
    rows = _night(rows)
    d0 = rows["acq_date"].astype(str).str[:10].map(dt.date.fromisoformat)
    num, den = np.zeros(len(rows)), np.zeros(len(rows))
    for k, w in enumerate(W, 1):
        v = _night(rows.assign(acq_date=(d0 - dt.timedelta(days=k)).astype(str).values))["night_thunder"].values.astype(float)
        ok = ~np.isnan(v)
        num[ok] += w * v[ok]
        den[ok] += w
    return rows.assign(thunder_fade=np.where(den > 0, num / np.where(den > 0, den, 1), np.nan))


base.with_night = with_night
fit = base.fit

if __name__ == "__main__":  # self-check on a known outbreak: Aug 16-17 2020 Bay Area dry lightning -> high fade on Aug 19
    import pandas as pd
    r = pd.DataFrame({"lat": [37.4, 37.4], "lon": [-122.2, -122.2], "acq_date": ["2020-08-19", "2020-07-10"]})
    f = with_night(r)["thunder_fade"].values
    print("fade Aug-19-2020", f[0], "| Jul-10-2020", f[1])
    assert f[0] > f[1], f
