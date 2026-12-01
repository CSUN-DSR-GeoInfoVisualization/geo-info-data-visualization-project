"""v3.9 live inputs that change at most once a year, precomputed per California land tile (4,142) so the
twice-daily grid build reads a small file instead of recomputing them:
  years_since_fire  - CAL FIRE + NIFC perimeters from EARLIER years (ml.fire_history)
  wet_pct           - last completed Oct-Apr precipitation % of 1991-2020 normal, mean of gridMET + PRISM
  tree_stress       - mean of USFS LCMS class-12 share (latest 5 PUBLISHED years: LCMS lags ~1 year) and the
                      USFS aerial-survey mortality share (5 prior years)
  python scripts/v39_static_tiles.py --year 2026 --date 2026-12-01
Writes backend/data/v39_static/tiles_<year>.json. Re-run each January and when LCMS / IDS / PRISM publish."""
import argparse, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import numpy as np, pandas as pd
from ml import fire_danger as fd
from ml.fire_history import years_since_fire
from ml.live_features import land_tiles
from ml.tree_mortality import ids_share

ap = argparse.ArgumentParser(); ap.add_argument("--year", type=int, required=True); ap.add_argument("--date", required=True)
a = ap.parse_args()
tiles = land_tiles()
df = pd.DataFrame(tiles, columns=["lat", "lon"]); df["acq_date"] = a.date
pts = [(i, la, lo) for i, (la, lo) in enumerate(tiles)]
chunk = lambda fn: {k: v for c0 in range(0, len(pts), 500) for k, v in fn(pts[c0:c0 + 500]).items()}
ysf = years_since_fire(df)
wet = chunk(lambda p: fd.wetseason_at(fd.wet_season(a.date), p))
lcms_year = a.year
while True:  # latest year whose 5 prior LCMS years are all published
    r = fd.lcms_stress_at(lcms_year, pts[:1])
    if r["0"] or lcms_year < a.year - 3:
        break
    lcms_year -= 1
lc = chunk(lambda p: fd.lcms_stress_at(lcms_year, p))
ids = ids_share(df)
out = {}
for i, (la, lo) in enumerate(tiles):
    w = [v for v in (wet[str(i)].get("gridmet_wet_pct"), wet[str(i)].get("prism_wet_pct")) if v is not None]
    t = [v for v in (lc[str(i)].get("lcms_stress_5y"), None if np.isnan(ids[i]) else float(ids[i])) if v is not None]
    out[f"{la},{lo}"] = {"years_since_fire": None if np.isnan(ysf[i]) else float(ysf[i]),
                         "wet_pct": round(float(np.mean(w)), 1) if w else None,
                         "tree_stress": round(float(np.mean(t)), 4) if t else None}
meta = {"year": a.year, "date": a.date, "wet_season_end": fd.wet_season(a.date), "lcms_window": [lcms_year - 5, lcms_year - 1],
        "ids_window": [a.year - 5, a.year - 1], "tiles": len(out)}
p = os.path.join(os.path.dirname(__file__), "..", "backend", "data", "v39_static", f"tiles_{a.year}.json")
json.dump({"meta": meta, "tiles": out}, open(p, "w"), separators=(",", ":"))
filled = {k: sum(1 for v in out.values() if v[k] is not None) / len(out) for k in ("years_since_fire", "wet_pct", "tree_stress")}
print(meta, {k: round(v, 3) for k, v in filled.items()}, round(os.path.getsize(p) / 1e3), "KB")
