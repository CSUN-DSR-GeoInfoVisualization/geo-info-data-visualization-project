"""Ground truth of each input's DATA (Ido 2026-11-29): do the independent sources behind every input
agree on the same training rows? Pearson r and median absolute difference between each source pair;
station error where measured (event_weights_v0.json: 738 fire-day samples, 161 CA ASOS stations;
ml_ingest WEATHER_WEIGHTS: 212 samples, 22 stations).

  python -m ml.research.input_truth --data merged_v37.csv --weights event_weights_v0.json --out input_truth.json
"""
import argparse
import itertools
import json

import numpy as np
import pandas as pd

SOURCES = {  # input -> its independent source columns (as blended in train_ab.build_inputs)
    "air_temp_encoded": ["rtma_temperature_celsius", "era5_temperature_celsius", "merra2_temperature_celsius"],
    "humidity": ["rtma_humidity", "era5_humidity", "merra2_humidity"],
    "wind": ["rtma_wind_speed", "era5_wind_speed", "merra2_wind_speed"],
    "gust_event": ["rtma_gust_event", "era5_gust_event", "asos_gust_event"],
    "offshore_event": ["rtma_offshore_event", "era5_offshore_event", "merra2_offshore_event"],
    "rh_min_event": ["rtma_rh_min_event", "era5_rh_min_event", "merra2_rh_min_event"],
    "vpd_max_event": ["rtma_vpd_max_event", "era5_vpd_max_event", "merra2_vpd_max_event"],
    "rain_7d": ["era5_rain_7d", "merra2_rain_7d"],
    "fm100": ["gridmet_fm100", "era5_fm100"],
    "fm1000": ["gridmet_fm1000", "era5_fm1000"],
    "temp_anom": ["era5l_tnorm", "prism_tnorm"],      # the two normals the anomaly is measured against
    "rh_anom": ["era5l_rhnorm", "prism_rhnorm"],
    "soil": ["era5l_sm1", "smap_sm", "gldas_sm"],
    "veg_anom": ["terra_ndvi_anom", "aqua_ndvi_anom"],
    "built": ["ghsl_built_1km", "nlcd_imperv_1km"],
    "pop_log": ["worldpop_1km", "ghsl_pop_1km"],
    "road_m": ["tiger_road_m", "grip_road_m"],
    "tline_m": ["cec_tline_m", "hifld_tline_m"],
    "wildland": ["nlcd_lc", "modis_lc"],
}
SINGLE = {"evi": "MODIS MOD13Q1 (one product; ORNL backup is the same MODIS)", "elevation": "USGS 3DEP (a DEM is a measurement)",
          "slope": "derived from USGS 3DEP", "southness": "derived from USGS 3DEP aspect",
          "kbdi": "computed from daily temperature and rain (NASA POWER), not a separate measurement"}
SCALE = {"ghsl_built_1km": 1e-4, "nlcd_imperv_1km": 1e-2}


def main(data, weights_path, out):
    d = pd.read_csv(data, low_memory=False)
    ev = json.load(open(weights_path))
    res = {}
    for inp, cols in SOURCES.items():
        cols = [c for c in cols if c in d]
        r = {"sources": cols, "pairs": []}
        if inp == "wildland":
            from ml.train_ab import NLCD_WILDLAND
            a = pd.to_numeric(d["nlcd_lc"], errors="coerce").map(lambda v: np.nan if pd.isna(v) else float(str(int(v)) in NLCD_WILDLAND))
            b = pd.to_numeric(d["modis_lc"], errors="coerce").map(lambda v: np.nan if pd.isna(v) else float(1 <= v <= 11))
            m = a.notna() & b.notna()
            r["pairs"].append({"pair": "nlcd vs modis (wildland yes/no)", "n": int(m.sum()), "agreement": round(float((a[m] == b[m]).mean()), 3)})
        else:
            for x, y in itertools.combinations(cols, 2):
                a = pd.to_numeric(d[x], errors="coerce") * SCALE.get(x, 1)
                b = pd.to_numeric(d[y], errors="coerce") * SCALE.get(y, 1)
                m = a.notna() & b.notna()
                if m.sum() < 50:
                    continue
                r["pairs"].append({"pair": f"{x} vs {y}", "n": int(m.sum()), "r": round(float(np.corrcoef(a[m], b[m])[0, 1]), 3),
                                   "median_abs_diff": round(float((a[m] - b[m]).abs().median()), 3)})
        if inp in ev.get("mae", {}):
            r["station_mae"] = {"truth": "161 CA ASOS stations, 738 fire-day samples", **ev["mae"][inp]}
        res[inp] = r
    for inp, why in SINGLE.items():
        res[inp] = {"sources": why}
    res["_station_base_weather"] = "air temp / humidity / wind source weights: 212 samples at 22 stations (15 ASOS + 7 USCRN); RTMA best for temperature and wind, a 3-source blend best for humidity (routes/ml_ingest.py)"
    json.dump(res, open(out, "w"), indent=1)
    for k, v in res.items():
        if isinstance(v, dict) and v.get("pairs"):
            print(k, [(p["pair"].split(" vs ")[0][:12], p.get("r", p.get("agreement"))) for p in v["pairs"]])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("--data", "--weights", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    main(a.data, a.weights, a.out)
