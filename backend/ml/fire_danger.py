"""Fire-danger inputs (Weather App Plan, "Fire-danger inputs + reference benchmark").

Stored raw per source, blended at training time like the weather:
  gridmet_*  USFS-style dead fuel moisture (100 h, 1000 h), precipitation, solar
             radiation, min/max RH from gridMET (4 km, 1979+, Earth Engine)
  era5_fm*   the same fuel moisture computed by us (ml.fuel_moisture, NFDRS 1978)
             from ERA5 daily weather: the second source for the two-source rule
  slope, aspect  USGS 3DEP 10 m (static)
The reference systems (ERC, Burning Index, Red Flag Warnings) are benchmarks only
and are never stored here as inputs.
"""
import datetime as dt
import logging

from ml.fuel_moisture import dead_fuel_moisture

GRIDMET_BANDS = ("fm100", "fm1000", "pr", "srad", "rmin", "rmax")
logger = logging.getLogger(__name__)
DANGER_COLS = [f"gridmet_{b}" for b in GRIDMET_BANDS] + ["era5_fm100", "era5_fm1000", "slope", "aspect"]
# Reference systems, stored for the benchmark gate ONLY (never model inputs; ml.train_ab enforces it):
# USFS NFDRS Energy Release Component and Burning Index from gridMET.
BENCH_COLS = ["bench_erc", "bench_bi"]


def _ee():
    from data.live_evi_gee import _ensure_ee_initialized
    _ensure_ee_initialized()
    import ee
    return ee


def _terrain(ee):
    return ee.Terrain.products(ee.ImageCollection("USGS/3DEP/10m_collection").mosaic().setDefaultProjection("EPSG:4269", None, 10))


def terrain_at(points):
    """points: [(key, lat, lon)] -> {key: {slope, aspect}}. Static terrain on its own, for days gridMET
    has not published (2026-12-21: gridMET 4 days late blanked slope and aspect with it)."""
    ee = _ee()
    fc = ee.FeatureCollection([ee.Feature(ee.Geometry.Point(lon, lat), {"k": str(k)}) for k, lat, lon in points])
    feats = _terrain(ee).select(["slope", "aspect"]).reduceRegions(fc, ee.Reducer.first(), 30).getInfo()["features"]
    return {f["properties"]["k"]: {"slope": f["properties"].get("slope"), "aspect": f["properties"].get("aspect")} for f in feats}


def gridmet_at(date_str, points):
    """points: [(key, lat, lon)] sharing one date -> {key: {col: value}} (gridMET + terrain),
    one Earth Engine call for all of them."""
    ee = _ee()
    t = dt.date.fromisoformat(date_str)
    gm = ee.ImageCollection("IDAHO_EPSCOR/GRIDMET").filterDate(date_str, str(t + dt.timedelta(days=1))).first()
    terrain = _terrain(ee)
    img = gm.select(list(GRIDMET_BANDS) + ["erc", "bi"]).addBands(terrain.select(["slope", "aspect"]))
    fc = ee.FeatureCollection([ee.Feature(ee.Geometry.Point(lon, lat), {"k": str(k)}) for k, lat, lon in points])
    out = {}
    for f in img.reduceRegions(fc, ee.Reducer.first(), 30).getInfo()["features"]:
        p = f["properties"]
        out[p["k"]] = {**{f"gridmet_{b}": p.get(b) for b in GRIDMET_BANDS}, "slope": p.get("slope"), "aspect": p.get("aspect"),
                       "bench_erc": p.get("erc"), "bench_bi": p.get("bi")}
    return out


def era5_fuel(lat, lon, date_str):
    """Our NFDRS 100 h / 1000 h fuel moisture from 90 days of ERA5 daily weather."""
    from data.open_meteo import archive
    t = dt.date.fromisoformat(date_str)
    x = archive({"latitude": lat, "longitude": lon, "start_date": str(t - dt.timedelta(days=89)), "end_date": date_str,
                 "daily": "temperature_2m_max,temperature_2m_min,relative_humidity_2m_max,"
                          "relative_humidity_2m_min,precipitation_hours",
                 "timezone": "America/Los_Angeles"}, timeout=60).json()["daily"]
    days = [(dt.date.fromisoformat(d).timetuple().tm_yday, a, b, c, e, p) for d, a, b, c, e, p in
            zip(x["time"], x["temperature_2m_max"], x["temperature_2m_min"], x["relative_humidity_2m_max"],
                x["relative_humidity_2m_min"], x["precipitation_hours"]) if None not in (a, b, c, e, p)]
    if len(days) < 60:  # 1000-hour moisture needs the spin-up
        return {}
    mc100, mc1000 = dead_fuel_moisture(days, lat)
    return {"era5_fm100": mc100, "era5_fm1000": mc1000}


def danger_sources(lat, lon, date_str):
    """Every fire-danger column for one point (daily ingest). Missing sources are absent."""
    out = {}
    try:
        out.update(gridmet_at(date_str, [("p", lat, lon)]).get("p", {}))
    except Exception as e:  # logged (reaches the failure digest); the ERA5 source still answers
        logger.warning("gridMET fire-danger failed @ %.3f,%.3f %s: %s", lat, lon, date_str, e)
    out.update(era5_fuel(lat, lon, date_str))  # RateLimited propagates
    for name, fn in (("normals", lambda: normals_at(int(date_str[5:7]), [("p", lat, lon)])),
                     ("soil", lambda: soil_at(date_str, [("p", lat, lon)])),
                     ("gldas", lambda: gldas_at(date_str, [("p", lat, lon)]))):
        try:
            out.update(fn().get("p", {}))
        except Exception as e:  # logged to the failure digest; other columns still land
            logger.warning("%s failed @ %.3f,%.3f %s: %s", name, lat, lon, date_str, e)
    return {k: v for k, v in out.items() if v is not None}


# Temperature vs normal (B4): monthly 1991-2020 normals from two sources.
NORMAL_COLS = ["era5l_tnorm", "era5l_rhnorm", "prism_tnorm", "prism_rhnorm"]
# Soil moisture (B1): ERA5-Land layers 1-2 (2001+) and SMAP L4 surface (2015-04+).
SOIL_COLS = ["era5l_sm1", "era5l_sm2", "smap_sm", "gldas_sm"]
# G-SM gap fill (Data Coverage plan): NASA GLDAS-2.1 Noah 0-10 cm, 2000-01+, the second
# soil source for 2001-2015 before SMAP. kg/m2 over 10 cm / 100 = volumetric m3/m3.
GLDAS_COLS = ["gldas_sm"]


def _rh(t, td):
    import math
    return 100 * math.exp(17.625 * td / (243.04 + td)) / math.exp(17.625 * t / (243.04 + t))


def _reduce(img, points, scale):
    ee = _ee()
    fc = ee.FeatureCollection([ee.Feature(ee.Geometry.Point(lon, lat), {"k": str(k)}) for k, lat, lon in points])
    # A one-band image comes back as property "first", not its band name; name it.
    red = ee.Reducer.first().setOutputs(img.bandNames()) if img.bandNames().size().getInfo() == 1 else ee.Reducer.first()
    return {f["properties"]["k"]: f["properties"] for f in img.reduceRegions(fc, red, scale).getInfo()["features"]}


def normals_at(month, points):
    """points: [(key, lat, lon)] -> {key: NORMAL_COLS}; one call per source for all points."""
    ee = _ee()
    era = (ee.ImageCollection("ECMWF/ERA5_LAND/MONTHLY_AGGR").filter(ee.Filter.calendarRange(1991, 2020, "year"))
           .filter(ee.Filter.calendarRange(month, month, "month")).select(["temperature_2m", "dewpoint_temperature_2m"]).mean())
    prism = ee.ImageCollection("OREGONSTATE/PRISM/Norm91m").filter(ee.Filter.eq("system:index", f"{month:02d}")).first()
    a, b = _reduce(era, points, 11132), _reduce(prism.select(["tmean", "tdmean"]), points, 800)
    out = {}
    for k, _, _ in points:
        k = str(k)
        e, p = a.get(k, {}), b.get(k, {})
        r = {}
        if e.get("temperature_2m") is not None and e.get("dewpoint_temperature_2m") is not None:
            t, td = e["temperature_2m"] - 273.15, e["dewpoint_temperature_2m"] - 273.15
            r.update(era5l_tnorm=round(t, 3), era5l_rhnorm=round(_rh(t, td), 2))
        if p.get("tmean") is not None and p.get("tdmean") is not None:
            r.update(prism_tnorm=round(p["tmean"], 3), prism_rhnorm=round(_rh(p["tmean"], p["tdmean"]), 2))
        out[k] = r
    return out


def gldas_at(date_str, points):
    ee = _ee()
    nxt = str(dt.date.fromisoformat(date_str) + dt.timedelta(days=1))
    col = ee.ImageCollection("NASA/GLDAS/V021/NOAH/G025/T3H").filterDate(date_str, nxt)
    if not col.size().getInfo():  # GLDAS lags weeks behind real time
        return {str(k): {} for k, _, _ in points}
    res = _reduce(col.select("SoilMoi0_10cm_inst").mean(), points, 27830)
    return {str(k): ({"gldas_sm": round(res[str(k)]["SoilMoi0_10cm_inst"] / 100, 4)}
                     if res.get(str(k), {}).get("SoilMoi0_10cm_inst") is not None else {}) for k, _, _ in points}


def soil_at(date_str, points):
    ee = _ee()
    t = dt.date.fromisoformat(date_str)
    nxt = str(t + dt.timedelta(days=1))
    # products publish days late: an empty day is "not yet", not an error (digest 2026-11-28)
    era_c = ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR").filterDate(date_str, nxt)
    a = (_reduce(era_c.first().select(["volumetric_soil_water_layer_1", "volumetric_soil_water_layer_2"]), points, 11132)
         if era_c.size().getInfo() else {})
    b = {}
    if date_str >= "2015-04-01":
        smap_c = ee.ImageCollection("NASA/SMAP/SPL4SMGP/008").filterDate(date_str, nxt)
        b = _reduce(smap_c.select("sm_surface").mean(), points, 11000) if smap_c.size().getInfo() else {}
    return {str(k): {c: v for c, v in (("era5l_sm1", a.get(str(k), {}).get("volumetric_soil_water_layer_1")),
                                       ("era5l_sm2", a.get(str(k), {}).get("volumetric_soil_water_layer_2")),
                                       ("smap_sm", b.get(str(k), {}).get("sm_surface"))) if v is not None}
            for k, _, _ in points}


# Reference systems for the benchmark gate, from gridMET daily (never model inputs):
# Fosberg Fire Weather Index (max temp, min RH, wind) and a Hot-Dry-Windy proxy (VPD x wind).
BENCH2_COLS = ["bench_ffwi", "bench_hdw"]


def _ffwi(tmax_c, rh, wind_ms):
    t, u = tmax_c * 1.8 + 32, wind_ms * 2.237
    m = (0.03229 + 0.281073 * rh - 0.000578 * rh * t if rh < 10 else
         2.22749 + 0.160107 * rh - 0.01478 * t if rh < 50 else
         21.0606 + 0.005565 * rh ** 2 - 0.00035 * rh * t - 0.483199 * rh)
    eta = 1 - 2 * (m / 30) + 1.5 * (m / 30) ** 2 - 0.5 * (m / 30) ** 3
    return eta * (1 + u ** 2) ** 0.5 / 0.3002


def bench_at(date_str, points):
    ee = _ee()
    t = dt.date.fromisoformat(date_str)
    gm = ee.ImageCollection("IDAHO_EPSCOR/GRIDMET").filterDate(date_str, str(t + dt.timedelta(days=1))).first()
    res = _reduce(gm.select(["tmmx", "rmin", "vs", "vpd"]), points, 4000)
    out = {}
    for k, _, _ in points:
        p = res.get(str(k), {})
        if all(p.get(b) is not None for b in ("tmmx", "rmin", "vs", "vpd")):
            out[str(k)] = {"bench_ffwi": round(_ffwi(p["tmmx"] - 273.15, p["rmin"], p["vs"]), 3),
                           "bench_hdw": round(p["vpd"] * p["vs"], 4)}
        else:
            out[str(k)] = {}
    return out


# B2 human footprint and vegetation type (v3.6). Every time-varying layer uses the newest
# edition BEFORE the row's year (gate 3: a post-fire map shows the fire's own scar, so
# LANDFIRE 2022 fuels are not used for training). Two sources per input:
#   land cover: NLCD (2001-2019 editions) + MODIS MCD12Q1 (yearly, 2001+)
#   built-up:   GHSL built surface (5-year epochs) + NLCD impervious, mean within 1 km
#   population: WorldPop 100 m (2000-2020) + GHSL population (5-year epochs), sum within 1 km
#   roads:      distance (m, capped 5 km) to TIGER 2016 and GRIP4 roads (static: fires do not make roads)
HUMAN_COLS = ["nlcd_lc", "modis_lc", "ghsl_built_1km", "nlcd_imperv_1km", "worldpop_1km", "ghsl_pop_1km",
              "tiger_road_m", "grip_road_m"]
_NLCD_EDITIONS = (2001, 2004, 2006, 2008, 2011, 2013, 2016, 2019)


def human_at(year, points):
    """points: [(key, lat, lon)] sharing a year -> {key: HUMAN_COLS}."""
    ee = _ee()
    y = int(year)
    prior = y - 1
    nlcd_y = max([e for e in _NLCD_EDITIONS if e <= prior] or [_NLCD_EDITIONS[0]])
    nlcd = ee.ImageCollection("USGS/NLCD_RELEASES/2019_REL/NLCD").filter(ee.Filter.eq("system:index", str(nlcd_y))).first()
    # newest edition at or before the prior year (MODIS publishes ~1-2 years late; gate 3b still holds)
    # per pixel, the newest edition that HAS a value (MODIS publishes ~1-2 years late and new
    # editions arrive partly empty: 2025's had no California pixels on 2026-11-28); gate 3b holds
    modis = (ee.ImageCollection("MODIS/061/MCD12Q1").filterDate("2001-01-01", f"{max(prior, 2001)}-12-31")
             .select("LC_Type1").sort("system:time_start", False).reduce(ee.Reducer.firstNonNull()))
    epoch = str(min(max(5 * (y // 5), 1975), 2030))
    ghsl_b = ee.ImageCollection("JRC/GHSL/P2023A/GHS_BUILT_S").filter(ee.Filter.eq("system:index", epoch)).first().select("built_surface")
    ghsl_p = ee.ImageCollection("JRC/GHSL/P2023A/GHS_POP").filter(ee.Filter.eq("system:index", epoch)).first().select("population_count")
    wp = (ee.ImageCollection("WorldPop/GP/100m/pop").filter(ee.Filter.eq("country", "USA"))
          .filter(ee.Filter.eq("year", min(max(prior, 2000), 2020))).first().select("population"))
    pts = ee.FeatureCollection([ee.Feature(ee.Geometry.Point(lon, lat), {"k": str(k)}) for k, lat, lon in points])
    buf = pts.map(lambda f: f.buffer(1000))
    lc = ee.Image.cat(nlcd.select("landcover").rename("nlcd_lc"), modis.rename("modis_lc"))
    a = {f["properties"]["k"]: f["properties"] for f in lc.reduceRegions(pts, ee.Reducer.first(), 30).getInfo()["features"]}
    dens = ee.Image.cat(ghsl_b.rename("ghsl_built_1km"), nlcd.select("impervious").rename("nlcd_imperv_1km"))
    b = {f["properties"]["k"]: f["properties"] for f in dens.reduceRegions(buf, ee.Reducer.mean(), 100).getInfo()["features"]}
    pop = ee.Image.cat(wp.rename("worldpop_1km"), ghsl_p.rename("ghsl_pop_1km"))
    c = {f["properties"]["k"]: f["properties"] for f in pop.reduceRegions(buf, ee.Reducer.sum(), 100).getInfo()["features"]}
    region = pts.geometry().bounds().buffer(6000)
    roads = ee.Image.cat(
        ee.FeatureCollection("TIGER/2016/Roads").filterBounds(region).distance(5000).rename("tiger_road_m"),
        ee.FeatureCollection("projects/sat-io/open-datasets/GRIP4/North-America").filterBounds(region).distance(5000).rename("grip_road_m"))
    d = {f["properties"]["k"]: f["properties"] for f in roads.unmask(5000).reduceRegions(pts, ee.Reducer.first(), 30).getInfo()["features"]}
    out = {}
    for k, _, _ in points:
        k = str(k)
        r = {}
        for src in (a.get(k, {}), b.get(k, {}), c.get(k, {}), d.get(k, {})):
            r.update({c_: v for c_, v in src.items() if c_ in HUMAN_COLS and v is not None})
        out[k] = r
    return out


# B5 vegetation curing (v3.7): NDVI vs its normal from two MODIS satellites, Terra (MOD13Q1)
# and Aqua (MYD13Q1). Each uses its latest 16-day composite that ENDED before the row's 16-day
# period started (a composite overlapping the fire would show its burn scar: gate 3b). Normal =
# 2003-2020 mean of the same composite period. NDVI scale 1e-4.
VEG_COLS = ["terra_ndvi_anom", "aqua_ndvi_anom"]

RHMAX_COLS = ["era5l_rhmax_night"]


def rhmax_at(date_str, points):
    """D46b (2026-12-01): second source for overnight humidity recovery (gridMET rmax is the first). ERA5-Land
    hourly 2 m temperature + dew point -> RH (Magnus), max over 08-15 UTC = 00-07 PST on the row's date."""
    ee = _ee()
    col = ee.ImageCollection("ECMWF/ERA5_LAND/HOURLY").filterDate(f"{date_str}T08:00:00", f"{date_str}T15:00:01") \
        .select(["temperature_2m", "dewpoint_temperature_2m"])
    if col.size().getInfo() < 8:  # an incomplete night is blank, never a partial maximum
        return {str(k): {} for k, _, _ in points}

    def rh(img):
        t, td = img.select("temperature_2m").subtract(273.15), img.select("dewpoint_temperature_2m").subtract(273.15)
        a, b = 17.625, 243.04
        return td.multiply(a).divide(td.add(b)).subtract(t.multiply(a).divide(t.add(b))).exp().multiply(100).rename("rh")
    res = _reduce(col.map(rh).max().rename("era5l_rhmax_night"), points, 11132)
    return {str(k): ({"era5l_rhmax_night": round(min(res[str(k)]["era5l_rhmax_night"], 100.0), 1)}
                     if res.get(str(k), {}).get("era5l_rhmax_night") is not None else {}) for k, _, _ in points}


SNOW_COLS = ["era5l_swe_pct"]
SNOW_MIN_MM = 10.0  # normal April 1 SWE below this = not a snowpack area -> blank, never "0 % of normal"


def snow_year(date_str):
    """Year of the most recent April 1 strictly before this date (the season in progress never leaks in)."""
    y, md = int(date_str[:4]), date_str[5:10]
    return y if md > "04-01" else y - 1


def snow_at(year, points):
    """D40 (2026-12-01): April 1 snow water equivalent as % of the 2001-2020 April 1 normal, ERA5-Land (research,
    ONE source). Checked vs DWR statewide April 1 (2015 5 %, 2017 ~164 %, 2021 ~59 %, 2023 ~237 %): ERA5-Land
    0-25 / 160-238 / 60-79 / 238-292 at 4 Sierra/Cascade sites; GLDAS-2.1 (565 % in 2017, 39 % in 2023) and
    Daymet V4 (2017 69-122 %, 2021 99-137 %) failed, so neither is a second source. Next 2nd source: CDEC
    April 1 snow courses (station truth). Snow-free areas are blank."""
    ee = _ee()
    y = int(year)
    era = ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR").select("snow_depth_water_equivalent")  # metres
    def apr1(col, yy, scale):
        return col.filterDate(f"{yy}-04-01", f"{yy}-04-02").mean().multiply(scale)
    def norm(col, scale):
        return ee.ImageCollection([apr1(col, yy, scale) for yy in range(2001, 2021)]).mean()
    out_imgs = []
    for col, scale, name in ((era, 1000.0, "era5l_swe_pct"),):
        nrm = norm(col, scale)
        cur = apr1(col, y, scale)
        out_imgs.append(cur.divide(nrm).multiply(100).updateMask(nrm.gte(SNOW_MIN_MM)).rename(name))
    have = [era.filterDate(f"{y}-04-01", f"{y}-04-02").size().getInfo()]
    res = _reduce(ee.Image.cat(out_imgs), points, 11132)
    o = {}
    for k, _, _ in points:
        r = res.get(str(k), {})
        o[str(k)] = {c: round(r[c], 1) for i, c in enumerate(SNOW_COLS) if have[i] and r.get(c) is not None}
    return o


LCMS_COLS = ["lcms_stress_5y"]


def lcms_stress_at(year, points):
    """D43 (2026-12-01): share of the 1 km around each point that USFS LCMS (v2024-10, 30 m) classed as
    "Insect, Disease, or Drought Stress" (Change class 12) in any of the 5 years BEFORE the row's year (past only).
    Checked: southern Sierra die-off rises 2012 -> 2019 (Shaver Lake 0.01 -> 0.29), LA basin / coast 0.
    A row whose 5 prior years are not all published is blank. Second source (2021+ only): USFS IDS mortality polygons."""
    ee = _ee()
    y = int(year)
    col = ee.ImageCollection("USFS/GTAC/LCMS/v2024-10").filter(ee.Filter.eq("study_area", "CONUS")).select("Change") \
        .filter(ee.Filter.rangeContains("year", y - 5, y - 1))
    if col.size().getInfo() < 5:
        return {str(k): {} for k, _, _ in points}
    fc = ee.FeatureCollection([ee.Feature(ee.Geometry.Point(lon, lat).buffer(1000), {"k": str(k)}) for k, lat, lon in points])
    res = col.map(lambda i: i.eq(12)).max().reduceRegions(fc, ee.Reducer.mean(), 30).getInfo()["features"]
    out = {str(k): {} for k, _, _ in points}
    for f in res:
        v = f["properties"].get("mean")
        if v is not None:
            out[f["properties"]["k"]] = {"lcms_stress_5y": round(v, 4)}
    return out


WETSEASON_COLS = ["gridmet_wet_pct", "prism_wet_pct"]
WET_MONTHS = (10, 11, 12, 1, 2, 3, 4)


def wet_season(date_str):
    """End year of the most recent COMPLETED Oct-Apr wet season before this date (never the season in
    progress, so no same-season rain leaks in): May-Dec -> season ending April this year; Jan-Apr -> last year."""
    y, m = int(date_str[:4]), int(date_str[5:7])
    return y if m >= 5 else y - 1


def wetseason_at(end_year, points):
    """D39 (2026-12-01): prior wet-season (Oct-Apr) precipitation as % of each source's own 1991-2020 normal.
    gridMET daily pr summed; PRISM monthly ppt summed vs PRISM's 1991-2020 monthly normals."""
    ee = _ee()
    y = int(end_year)
    gm = ee.ImageCollection("IDAHO_EPSCOR/GRIDMET").select("pr")
    gm_c = gm.filterDate(f"{y - 1}-10-01", f"{y}-05-01")
    gm_season = gm_c.sum()
    gm_norm = gm.filterDate("1990-10-01", "2020-05-01").filter(ee.Filter.Or(
        ee.Filter.calendarRange(10, 12, "month"), ee.Filter.calendarRange(1, 4, "month"))).sum().divide(30)
    # ANm, not the deprecated AN81m: AN81m stops at 2020-12 and summed 3 of 7 months for 2020-21 (13 % "of normal")
    pr_c = ee.ImageCollection("OREGONSTATE/PRISM/ANm").select("ppt").filterDate(f"{y - 1}-10-01", f"{y}-05-01")
    pr_season = pr_c.sum()
    import datetime as _d
    want_days = (_d.date(y, 5, 1) - _d.date(y - 1, 10, 1)).days
    have_gm, have_pr = gm_c.size().getInfo(), pr_c.size().getInfo()
    pr_norm = (ee.ImageCollection("OREGONSTATE/PRISM/Norm91m")
               .filter(ee.Filter.inList("system:index", [f"{m:02d}" for m in WET_MONTHS])).select("ppt").sum())
    # a season missing any day/month is left blank, never summed short
    a = _reduce(gm_season.divide(gm_norm).multiply(100).rename("g"), points, 4000) if have_gm >= want_days - 1 else {}
    b = _reduce(pr_season.divide(pr_norm).multiply(100).rename("p"), points, 4000) if have_pr == 7 else {}
    out = {}
    for k, _, _ in points:
        k = str(k)
        r = {}
        if a.get(k, {}).get("g") is not None:
            r["gridmet_wet_pct"] = round(a[k]["g"], 1)
        if b.get(k, {}).get("p") is not None:
            r["prism_wet_pct"] = round(b[k]["p"], 1)
        out[k] = r
    return out


def veg_period(date_str):
    """(year, 16-day period index 0..22) of the MODIS Terra calendar containing date_str."""
    t = dt.date.fromisoformat(date_str)
    return t.year, (t.timetuple().tm_yday - 1) // 16


def veg_at(key, points):
    """key 'YYYY-PP' (veg_period) -> {point key: terra/aqua NDVI anomaly} for the previous
    completed composite of each satellite."""
    ee = _ee()
    y, p = map(int, key.split("-"))
    start = dt.date(y, 1, 1) + dt.timedelta(days=16 * p)  # this period's first day; composites must end before it
    out = {}
    for name, coll in (("terra_ndvi_anom", "MODIS/061/MOD13Q1"), ("aqua_ndvi_anom", "MODIS/061/MYD13Q1")):
        c = ee.ImageCollection(coll).select("NDVI")
        recent = c.filterDate(str(start - dt.timedelta(days=40)), str(start - dt.timedelta(days=16)))
        if not recent.size().getInfo():  # satellite not flying yet (Aqua starts 2002-07) or gap: skip it
            continue
        cur = recent.sort("system:time_start", False).first()
        doy = ee.Date(cur.get("system:time_start")).getRelative("day", "year").add(1)  # 0-based -> calendarRange's 1-based
        normal = (c.filter(ee.Filter.calendarRange(2003, 2020, "year"))
                  .filter(ee.Filter.calendarRange(doy, doy, "day_of_year")).mean())
        anom = cur.subtract(normal).multiply(1e-4).rename(name)
        res = _reduce(anom, points, 250)
        for k, _, _ in points:
            v = res.get(str(k), {}).get(name)
            if v is not None:
                out.setdefault(str(k), {})[name] = round(v, 4)
    return {str(k): out.get(str(k), {}) for k, _, _ in points}
