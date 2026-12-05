"""Per-day History layers for the Play years view (owner 2026-12-03). Static files in the website
(frontend/public/history-data/, served by Netlify's CDN; owner: the data lives in the main repo and grows daily,
and data commits never redeploy the API, whose Render root is backend/).

  tiles.json:              the 0.1-degree FireScope tile list; every file below indexes tiles in this order.
  weather/meta.json:       per variable: label, unit, display range [lo, hi], levels.
  weather/<var>_<year>.png gridMET daily weather/fuel (2000 onward): 8-bit grayscale, row = day of year (row 0 = Jan 1),
                           column = tile; 0 = no data, 1..LEVELS = lo..hi. PNG's row filter stores each day as its change
                           from the day before, so a variable-year is ~0.3 MB.
  redflag/<year>.json:     NWS Red Flag Warnings per tile and day (IEM VTEC archive, 2006 onward; a tile counts on every
                           Pacific calendar day a warning covering it was in effect).

Build: python -m data.history_layers --rfw ~/firescope_backfill/rfw --gridmet ~/firescope_backfill/gridmet_daily
"""
import argparse
import datetime as dt
import glob
import json
import os
from zoneinfo import ZoneInfo

DIR = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "public", "history-data")
LEVELS = 32
PACIFIC = ZoneInfo("America/Los_Angeles")
# gridMET variable -> (label, unit, display range lo, hi). Ranges cover California's real spread; values outside clip.
GRIDMET = {"tmmx": ("Max temperature", "°F", -10, 120), "rmin": ("Min humidity", "%", 0, 100), "vs": ("Wind speed", "mph", 0, 45),
           "pr": ("Rain", "in", 0, 3), "vpd": ("Drying power (VPD)", "kPa", 0, 8), "fm100": ("100-hour fuel moisture", "%", 0, 35),
           "fm1000": ("1000-hour fuel moisture", "%", 0, 35), "erc": ("Energy Release Component", "", 0, 120), "bi": ("Burning Index", "", 0, 200)}
CONVERT = {"tmmx": lambda k: (k - 273.15) * 9 / 5 + 32, "vs": lambda v: v * 2.23694, "pr": lambda mm: mm / 25.4}


def tiles():
    t = json.load(open(os.path.join(os.path.dirname(__file__), "..", "ml", "models", "tile_fuel_v1.json")))
    return sorted(t.get("tiles", t))


def _write(name, obj):
    path = os.path.join(DIR, f"{name}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as g:
        json.dump(obj, g, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def build_redflag(rfw_dir):
    tl = tiles(); idx = {t: i for i, t in enumerate(tl)}
    per_year = {}
    for f in glob.glob(os.path.join(rfw_dir, "*.json")):
        t = os.path.basename(f)[:-5]
        if t not in idx:
            continue
        for ev in json.load(open(f)) or []:
            try:
                a = dt.datetime.fromisoformat(ev["issue"].replace("Z", "+00:00")).astimezone(PACIFIC).date()
                b = dt.datetime.fromisoformat(ev["expire"].replace("Z", "+00:00")).astimezone(PACIFIC).date()
            except (KeyError, ValueError, AttributeError):
                continue
            b = max(a, b)  # IEM lists expire < issue for some cancelled products: count the issue day only
            d = a
            while d <= b:
                per_year.setdefault(d.year, {}).setdefault(d.isoformat(), set()).add(idx[t])
                d += dt.timedelta(days=1)
    for y, days in sorted(per_year.items()):
        _write(f"redflag/{y}", {"layer": "redflag", "year": y, "days": {d: sorted(v) for d, v in sorted(days.items())}})
        print("redflag", y, "days with a warning", len(days), flush=True)


def build_gridmet(gm_dir):
    import numpy as np
    import pandas as pd
    from PIL import Image
    tl = tiles()
    _write("tiles", tl)
    _write("weather/meta", {"levels": LEVELS, "vars": {v: {"label": a, "unit": u, "range": [lo, hi]} for v, (a, u, lo, hi) in GRIDMET.items()}})
    by_year = {}
    for f in sorted(glob.glob(os.path.join(gm_dir, "????-??.csv"))):
        by_year.setdefault(int(os.path.basename(f)[:4]), []).append(f)
    os.makedirs(os.path.join(DIR, "weather"), exist_ok=True)
    for y, files in sorted(by_year.items()):
        m = pd.concat([pd.read_csv(f).set_index("tile") for f in files], axis=1).reindex(tl)
        n_days = (dt.date(y, 12, 31) - dt.date(y, 1, 1)).days + 1
        for var, (label, unit, lo, hi) in GRIDMET.items():
            img = np.zeros((n_days, len(tl)), dtype=np.uint8)
            last = -1
            for c in (c for c in m.columns if c.startswith(var + "_")):
                d = c.split("_")[1]; row = (dt.date(int(d[:4]), int(d[4:6]), int(d[6:])) - dt.date(y, 1, 1)).days
                v = CONVERT.get(var, lambda x: x)(pd.to_numeric(m[c], errors="coerce").astype(float))
                img[row] = (1 + ((v.clip(lo, hi) - lo) / (hi - lo) * (LEVELS - 1)).round()).fillna(0).astype(np.uint8).values
                last = max(last, row)
            if last < 0:
                continue
            out = os.path.join(DIR, "weather", f"{var}_{y}.png")
            Image.fromarray(img[: last + 1], mode="L").save(out + ".tmp.png", optimize=True)  # rows only up to the latest day
            os.replace(out + ".tmp.png", out)
        print("gridmet", y, "months", len(files), flush=True)


# Derived daily layers from the gridMET archive (owner 2026-12-04: every model input drawn in Play years).
DERIVED = {"rain7": ("Rain, last 7 days", "in", 0, 4), "wind7": ("Wind, 7-day mean", "mph", 0, 25),
           "offshore": ("Offshore wind push", "mph", 0, 30), "tanom": ("Temperature vs normal", "°F", -20, 20),
           "rhanom": ("Humidity vs normal", "points", -30, 30), "kbdi": ("Drought (KBDI)", "", 0, 800),
           "wetpct": ("Last winter's rain vs normal", "%", 0, 250)}
OFFSHORE_FROM_DEG = 45.0  # same as routes/ml_ingest: wind from the north-east (Santa Ana / Diablo)


def _daily_matrix(gm_dir, var):
    """days x tiles float32 for one raw gridMET variable across the whole archive, plus the day list."""
    import numpy as np
    import pandas as pd
    tl = tiles(); cols, mats = [], []
    for f in sorted(glob.glob(os.path.join(gm_dir, "????-??.csv"))):
        m = pd.read_csv(f).set_index("tile").reindex(tl)
        c = sorted(x for x in m.columns if x.startswith(var + "_"))
        cols += [x.split("_")[1] for x in c]; mats.append(m[c].apply(pd.to_numeric, errors="coerce").values.T.astype("float32"))
    days = [dt.date(int(x[:4]), int(x[4:6]), int(x[6:])) for x in cols]
    return days, np.vstack(mats)


def _png_years(name, days, mat, lo, hi):
    """Write <name>_<year>.png (row = day of year) from a days x tiles matrix, same encoding as the gridMET layers."""
    import numpy as np
    from PIL import Image
    years = sorted({d.year for d in days})
    for y in years:
        idx = [i for i, d in enumerate(days) if d.year == y]
        img = np.zeros(((dt.date(y, 12, 31) - dt.date(y, 1, 1)).days + 1, mat.shape[1]), dtype=np.uint8)
        last = -1
        for i in idx:
            row = (days[i] - dt.date(y, 1, 1)).days; v = mat[i]
            ok = np.isfinite(v)
            img[row] = np.where(ok, 1 + np.round((np.clip(np.nan_to_num(v), lo, hi) - lo) / (hi - lo) * (LEVELS - 1)), 0).astype(np.uint8)
            last = max(last, row)
        out = os.path.join(DIR, "weather", f"{name}_{y}.png")
        Image.fromarray(img[: last + 1], mode="L").save(out + ".tmp.png", optimize=True); os.replace(out + ".tmp.png", out)


def kbdi_series(tmax_f, rain_in, annual_in):
    """Keetch-Byram Drought Index (1968), daily, 0-800, per tile. tmax_f, rain_in: days x tiles; annual_in: tiles.
    The first 0.2 in of a rain spell wets the litter and does not reduce the index. Starts at 0 (Jan 2000 spin-up)."""
    import numpy as np
    q = np.zeros(tmax_f.shape[1], dtype="float64"); spell = np.zeros_like(q); out = np.empty_like(tmax_f, dtype="float32")
    den = 1 + 10.88 * np.exp(-0.0441 * annual_in)
    for i in range(tmax_f.shape[0]):
        r = np.nan_to_num(rain_in[i]); wet = r > 0
        net = np.where(wet, np.maximum(0, r - np.maximum(0, 0.2 - spell)), 0)  # what is left after the first 0.2 in of the spell
        spell = np.where(wet, spell + r, 0)
        q = np.maximum(0, q - 100 * net)
        t = np.nan_to_num(tmax_f[i], nan=50)
        dq = (800 - q) * (0.968 * np.exp(0.0486 * t) - 8.30) * 0.001 / den
        q = np.clip(q + np.maximum(0, dq), 0, 800); out[i] = q
    return out


def build_derived(gm_dir):
    import numpy as np
    meta_f = os.path.join(DIR, "weather", "meta.json"); meta = json.load(open(meta_f)) if os.path.exists(meta_f) else {"levels": LEVELS, "vars": {}}
    meta["vars"].update({v: {"label": a, "unit": u, "range": [lo, hi]} for v, (a, u, lo, hi) in {**GRIDMET, **DERIVED}.items()})
    _write("weather/meta", meta)
    days, pr = _daily_matrix(gm_dir, "pr"); pr_in = pr / 25.4
    roll = lambda m, n, f: np.vstack([f(m[max(0, i - n + 1): i + 1], axis=0) for i in range(len(m))]).astype("float32")
    _png_years("rain7", days, roll(pr_in, 7, np.nansum), *DERIVED["rain7"][2:])
    _, vs = _daily_matrix(gm_dir, "vs"); vs_mph = vs * 2.23694
    _png_years("wind7", days, roll(vs_mph, 7, np.nanmean), *DERIVED["wind7"][2:])
    _, th = _daily_matrix(gm_dir, "th")
    _png_years("offshore", days, np.maximum(0, vs_mph * np.cos(np.radians(th - OFFSHORE_FROM_DEG))).astype("float32"), *DERIVED["offshore"][2:])
    del th, vs
    doy = np.array([min(d.timetuple().tm_yday, 365) for d in days])
    base = np.array([d.year <= 2025 for d in days])

    def anomaly(m):  # vs this tile's 2000-2025 mean for the same time of year (+-7 days)
        clim = np.vstack([np.nanmean(m[base & (np.abs(((doy - k + 182) % 365) - 182) <= 7)], axis=0) for k in range(1, 366)])
        return (m - clim[doy - 1]).astype("float32")
    _, tx = _daily_matrix(gm_dir, "tmmx"); tx_f = (tx - 273.15) * 9 / 5 + 32
    _png_years("tanom", days, anomaly(tx_f), *DERIVED["tanom"][2:])
    _, rn = _daily_matrix(gm_dir, "rmin")
    _png_years("rhanom", days, anomaly(rn), *DERIVED["rhanom"][2:]); del rn
    annual = np.nansum(pr_in[base], axis=0) / (base.sum() / 365.25)
    _png_years("kbdi", days, kbdi_series(tx_f, pr_in, annual), *DERIVED["kbdi"][2:]); del tx, tx_f
    # last winter (Oct 1 - Mar 31 before this day's April-September; this season's to date in Oct-Mar) vs the 2000-2025 mean
    wy = np.array([d.year + (1 if d.month >= 10 else 0) for d in days]); winter = np.array([d.month >= 10 or d.month <= 3 for d in days])
    tot = {y: np.nansum(pr_in[(wy == y) & winter], axis=0) for y in sorted(set(wy))}
    normal = np.nanmean([tot[y] for y in tot if 2001 <= y <= 2025], axis=0)
    wet = np.vstack([100 * tot[wy[i] if days[i].month <= 3 or days[i].month >= 10 else days[i].year] / np.maximum(normal, 0.1) for i in range(len(days))]).astype("float32")
    _png_years("wetpct", days, wet, *DERIVED["wetpct"][2:])
    print("derived layers built:", list(DERIVED), flush=True)


def build_static(tile_log_csv, perim_dir):
    """Per-tile layers that do not change day to day: terrain, land use, people, infrastructure (current values from the
    live grid's tile log), fuel type (grass / shrub share), and years since the last mapped fire, per year (FRAP)."""
    import numpy as np
    import pandas as pd
    tl = tiles()
    t = pd.read_csv(tile_log_csv); t["tile"] = t["lat"].map(lambda v: f"{float(v):.1f}") + "," + t["lon"].map(lambda v: f"{float(v):.1f}")
    t = t.set_index("tile").reindex(tl)
    spec = {"elevation": ("Elevation", "m", 0, 3500), "slope": ("Slope", "°", 0, 35), "southness": ("Sun exposure (south-facing)", "", -1, 1),
            "wildland": ("Wildland share", "", 0, 1), "built": ("Built-up area", "", 0, 1), "pop_log": ("People within 1 km (log)", "", 0, 10),
            "road_m": ("Nearest road", "m", 0, 5000), "tline_m": ("Nearest transmission line", "m", 0, 30000), "tree_stress": ("Stressed or dying trees", "", 0, 1)}
    fuel = json.load(open(os.path.join(os.path.dirname(__file__), "..", "ml", "models", "tile_fuel_v1.json"))); fuel = fuel.get("tiles", fuel)
    out = {"tiles_from": os.path.basename(tile_log_csv), "vars": {}}
    for k, (label, unit, lo, hi) in spec.items():
        v = pd.to_numeric(t[k], errors="coerce").values
        out["vars"][k] = {"label": label, "unit": unit, "range": [lo, hi], "values": [None if not np.isfinite(x) else round(float(x), 3) for x in v]}
    for i, (k, label) in enumerate((("grass_share", "Grass share"), ("shrub_share", "Shrub share"))):
        out["vars"][k] = {"label": label, "unit": "", "range": [0, 1], "values": [round(float(fuel[x][i]), 3) if x in fuel else None for x in tl]}
    _write("static", out)
    # years since the last mapped fire, as of Jan 1 of each year (tile centre inside a FRAP perimeter)
    from shapely.geometry import Point, shape
    from shapely import STRtree
    pts = [Point(float(x.split(",")[1]), float(x.split(",")[0])) for x in tl]; tree = STRtree(pts)
    last = np.full(len(tl), -1)
    ysf = {}
    for y in range(1950, dt.date.today().year + 1):
        if y >= 2000:
            ysf[y] = [None if last[i] < 0 else int(y - last[i]) for i in range(len(tl))]
        f = os.path.join(perim_dir, f"perimeters_{y}.json")
        if os.path.exists(f):
            d = json.load(open(f)); feats = d["features"] if isinstance(d, dict) else d
            for ft in feats:
                if not ft.get("geometry"):
                    continue
                g = shape(ft["geometry"]).buffer(0)
                for j in tree.query(g):
                    if g.contains(pts[int(j)]):
                        last[int(j)] = y
    _write("years_since_fire", {"label": "Years since last fire", "unit": "years", "range": [0, 50], "years": ysf})
    print("static layers built:", list(out["vars"]), "+ years_since_fire", flush=True)


TILE_DAILY = {"rmax": ("Overnight humidity recovery (max humidity)", "%", 0, 100, 1.0), "soil": ("Soil moisture (top 7 cm)", "m³/m³", 0, 0.5, 1.0),
              "evi": ("Vegetation greenness (EVI)", "", 0, 0.8, 1e-4),
              "gust": ("Peak gust (NOAA RTMA)", "mph", 0, 80, 2.23694)}  # RTMA gusts: Feb 2014 on, gap Dec 2014-Mar 2015


def build_tile_daily(td_dir):
    """tile_daily_fetch.py raw CSVs -> weather/<rmax|soil|evi>_<year>.png and their entries in weather/meta.json.
    EVI is a 16-day composite: each day shows the latest composite that had started by that day."""
    import numpy as np
    import pandas as pd
    tl = tiles()
    meta_f = os.path.join(DIR, "weather", "meta.json"); meta = json.load(open(meta_f)) if os.path.exists(meta_f) else {"levels": LEVELS, "vars": {}}
    for name, (label, unit, lo, hi, scale) in TILE_DAILY.items():
        files = sorted(glob.glob(os.path.join(td_dir, f"{name}_*.csv")))
        if not files:
            continue
        cols, mats = [], []
        for f in files:
            m = pd.read_csv(f).set_index("tile").reindex(tl)
            c = sorted(x for x in m.columns if x[:1].isdigit())
            cols += c; mats.append(m[c].apply(pd.to_numeric, errors="coerce").values.T.astype("float32") * scale)
        days = [dt.date(int(x[:4]), int(x[4:6]), int(x[6:8])) for x in cols]; mat = np.vstack(mats)
        if name == "evi":  # forward-fill each composite across the days until the next one
            order = np.argsort(days); days_s = [days[i] for i in order]; mat_s = mat[order]
            out_days, out, j, d = [], [], 0, days_s[0]
            while d <= min(days_s[-1] + dt.timedelta(days=15), dt.date.today()):
                while j + 1 < len(days_s) and days_s[j + 1] <= d:
                    j += 1
                out_days.append(d); out.append(mat_s[j]); d += dt.timedelta(days=1)
            days, mat = out_days, np.vstack(out)
        _png_years(name, days, mat, lo, hi)
        meta["vars"][name] = {"label": label, "unit": unit, "range": [lo, hi]}
        print("tile daily", name, "years", len({x.year for x in days}), flush=True)
    _write("weather/meta", meta)


def build_stations(asos_dir):
    """stations/<year>.json = {"stations": [[lon, lat, name], ...], "days": {date: [[i, max_temp_f, min_rh, gust_mph], ...]}}
    from Iowa Environmental Mesonet daily summaries of every California ASOS station (2000 on). Blank values stay null."""
    import pandas as pd
    st = json.load(open(os.path.join(asos_dir, "stations.json")))
    idx = {s["id"]: i for i, s in enumerate(st)}
    per = {}
    num = lambda v: None if pd.isna(v) else round(float(v), 1)
    for s in st:
        f = os.path.join(asos_dir, f"{s['id']}.csv")
        if not os.path.exists(f):
            continue
        try:
            d = pd.read_csv(f, usecols=["day", "max_temp_f", "min_rh", "max_wind_gust_kts"])
        except (ValueError, pd.errors.EmptyDataError):
            continue
        for day, t, rh, g in zip(d["day"], d["max_temp_f"], d["min_rh"], d["max_wind_gust_kts"]):
            if pd.isna(t) and pd.isna(rh) and pd.isna(g):
                continue
            per.setdefault(int(str(day)[:4]), {}).setdefault(str(day)[:10], []).append([idx[s["id"]], num(t), num(rh), None if pd.isna(g) else round(float(g) * 1.15078, 1)])
    stations = [[round(s["lon"], 4), round(s["lat"], 4), s["name"]] for s in st]
    for y, days in sorted(per.items()):
        _write(f"stations/{y}", {"source": "IEM daily summaries, California ASOS", "stations": stations, "days": dict(sorted(days.items()))})
        print("stations", y, "days", len(days), flush=True)


def build_lightning(glm_dir, nexrad_dir):
    """lightning/<year>.json = {"source", "days": {date: [[lon, lat], ...]}}, thinned to one point per ~0.05 degree per day.
    2018 on: NOAA GOES GLM flashes. 2000-2017: NEXRAD storm cells with peak reflectivity >= 45 dBZ (a standard proxy for
    storms that produce lightning), labelled as radar thunderstorms, not lightning."""
    import numpy as np
    import pandas as pd
    per = {}
    thin = lambda lo, la: (round(lo * 20) / 20, round(la * 20) / 20)
    for f in sorted(glob.glob(os.path.join(nexrad_dir, "nx3structure_*.csv"))):
        try:
            d = pd.read_csv(f, usecols=["ZTIME", "MAX_REFLECT", "LAT", "LON"])
        except ValueError:  # an empty month is a 'summary, count' stub without these columns
            continue
        d = d[pd.to_numeric(d["MAX_REFLECT"], errors="coerce") >= 45]
        t = pd.to_datetime(d["ZTIME"], utc=True).dt.tz_convert("America/Los_Angeles").dt.date
        for day, lo, la in zip(t, d["LON"], d["LAT"]):
            if day.year < 2018:
                per.setdefault(day.year, {}).setdefault(day.isoformat(), set()).add(thin(lo, la))
    for f in sorted(glob.glob(os.path.join(glm_dir, "glm_????-??-??.npz"))):
        day = os.path.basename(f)[4:14]; z = np.load(f)
        if int(day[:4]) >= 2018:
            per.setdefault(int(day[:4]), {}).setdefault(day, set()).update(thin(float(lo), float(la)) for lo, la in zip(z["lon"], z["lat"]))
    for y, days in sorted(per.items()):
        _write(f"lightning/{y}", {"source": "NOAA GOES GLM lightning flashes" if y >= 2018 else "NEXRAD radar thunderstorm cells (>= 45 dBZ)",
                                  "days": {d: sorted(v) for d, v in sorted(days.items())}})
        print("lightning", y, "days", len(days), flush=True)


def build_smoke(hms_dir):
    """weather/smoke_<year>.png: NOAA HMS smoke over each tile centre per day, same encoding with levels 1 light,
    2 medium, 3 heavy (density recorded from 2008; earlier polygons count as light). 0 = none drawn or no analysis."""
    import io
    import zipfile
    import numpy as np
    import shapefile
    from PIL import Image
    from shapely.geometry import Point, shape
    from shapely import STRtree
    tl = tiles(); pts = [Point(float(t.split(",")[1]), float(t.split(",")[0])) for t in tl]; tree = STRtree(pts)
    lvl = lambda v: 3 if "heavy" in str(v).lower() else 2 if "medium" in str(v).lower() else 1
    by_year = {}
    for f in sorted(glob.glob(os.path.join(hms_dir, "hms_smoke????????.zip"))):
        k = os.path.basename(f)[9:17]; by_year.setdefault(int(k[:4]), []).append((dt.date(int(k[:4]), int(k[4:6]), int(k[6:])), f))
    for y, files in sorted(by_year.items()):
        img = np.zeros(((dt.date(y, 12, 31) - dt.date(y, 1, 1)).days + 1, len(tl)), dtype=np.uint8); last = -1
        for day, f in files:
            try:
                z = zipfile.ZipFile(f); names = {n.rsplit(".", 1)[-1].lower(): n for n in z.namelist()}
                r = shapefile.Reader(shp=io.BytesIO(z.read(names["shp"])), dbf=io.BytesIO(z.read(names["dbf"])), shx=io.BytesIO(z.read(names["shx"])))
                fields = [x[0] for x in r.fields[1:]]; di = fields.index("Density") if "Density" in fields else None
                row = (day - dt.date(y, 1, 1)).days
                for sr in r.iterShapeRecords():
                    g = shape(sr.shape.__geo_interface__)
                    if g.is_empty: continue
                    v = lvl(sr.record[di]) if di is not None else 1
                    for j in tree.query(g):
                        if g.contains(pts[int(j)]): img[row, int(j)] = max(img[row, int(j)], v)
                last = max(last, row)
            except Exception as e:
                print("smoke", day, "skipped:", str(e)[:80], flush=True)
        if last >= 0:
            out = os.path.join(DIR, "weather", f"smoke_{y}.png")
            Image.fromarray(img[: last + 1], mode="L").save(out + ".tmp.png", optimize=True); os.replace(out + ".tmp.png", out)
            print("smoke", y, "days", len(files), flush=True)
    meta_f = os.path.join(DIR, "weather", "meta.json"); meta = json.load(open(meta_f)) if os.path.exists(meta_f) else {"levels": LEVELS, "vars": {}}
    meta["vars"]["smoke"] = {"label": "Smoke", "unit": "light / medium / heavy", "range": [1, 3], "levels": 3}  # 3 levels, not LEVELS
    _write("weather/meta", meta)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--rfw"); ap.add_argument("--gridmet"); ap.add_argument("--derived")
    ap.add_argument("--static-tilelog"); ap.add_argument("--perims"); ap.add_argument("--glm"); ap.add_argument("--nexrad"); ap.add_argument("--hms"); ap.add_argument("--tile-daily"); ap.add_argument("--asos")
    a = ap.parse_args()
    if a.glm:
        build_lightning(a.glm, a.nexrad)
    if a.hms:
        build_smoke(a.hms)
    if a.tile_daily:
        build_tile_daily(a.tile_daily)
    if a.asos:
        build_stations(a.asos)
    if a.derived:
        build_derived(a.derived)
    if a.static_tilelog:
        build_static(a.static_tilelog, a.perims)
    if a.rfw:
        build_redflag(a.rfw)
    if a.gridmet:
        build_gridmet(a.gridmet)
