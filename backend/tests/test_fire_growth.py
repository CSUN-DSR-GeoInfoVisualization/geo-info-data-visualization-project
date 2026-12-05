"""Day-by-day growth: detections grow the burned area inside the real perimeter only, in date order."""
import datetime as dt
import pandas as pd


def test_growth_steps_stay_inside_the_perimeter_and_grow_by_day():
    from shapely.geometry import shape
    from data.fire_growth import build_year
    ms = lambda d: int(dt.datetime(2020, 8, d, tzinfo=dt.timezone.utc).timestamp() * 1000)
    sq = {"type": "Polygon", "coordinates": [[[-120.1, 37.0], [-120.0, 37.0], [-120.0, 37.1], [-120.1, 37.1], [-120.1, 37.0]]]}
    perims = [{"geometry": sq, "properties": {"OBJECTID": 1, "FIRE_NAME": "TEST", "GIS_ACRES": 1000, "ALARM_DATE": ms(10), "CONT_DATE": ms(20)}},
              {"geometry": {"type": "Polygon", "coordinates": [[[-119.1, 37.0], [-119.0, 37.0], [-119.0, 37.1], [-119.1, 37.1], [-119.1, 37.0]]]},
               "properties": {"OBJECTID": 2, "FIRE_NAME": "NO DETECTIONS", "GIS_ACRES": 50, "ALARM_DATE": ms(5), "CONT_DATE": None}}]
    det = pd.DataFrame({"lat": [37.05, 37.06, 37.099, 37.5], "lon": [-120.05, -120.04, -120.001, -120.05],
                        "acq_date": [dt.date(2020, 8, 11), dt.date(2020, 8, 12), dt.date(2020, 8, 12), dt.date(2020, 8, 12)],
                        "sensor": ["viirs", "viirs", "modis", "viirs"]})  # the last one is outside every perimeter
    out = build_year(2020, perims, det)
    f = {x["name"]: x for x in out["fires"]}
    t = f["TEST"]
    assert t["growth"] and t["start"] == "2020-08-10" and t["end"] == "2020-08-20"
    assert [s["d"] for s in t["steps"]] == ["2020-08-11", "2020-08-12"]
    a1, a2 = shape(t["steps"][0]["area"]), shape(t["steps"][1]["area"])
    assert a2.area > a1.area and shape(sq).buffer(1e-6).contains(a2)  # grows, never outside the real perimeter
    assert len(t["steps"][1]["active"]) == 2  # only that day's detections inside the fire
    n = f["NO DETECTIONS"]
    assert not n["growth"] and n["steps"] == [] and n["start"] == "2020-08-05"



def test_kbdi_rises_in_heat_and_drops_after_real_rain():
    import numpy as np
    from data.history_layers import kbdi_series
    days = 60
    t = np.full((days, 1), 95.0); r = np.zeros((days, 1)); r[40, 0] = 1.0  # 1 inch of rain on day 40
    k = kbdi_series(t, r, np.array([15.0]))[:, 0]
    assert all(np.diff(k[:40]) > 0) and 0 < k[39] <= 800       # dry hot days build drought
    assert k[40] < k[39] - 70                                  # 1 in of rain (0.8 in after the first 0.2) removes ~80 points
    r2 = np.zeros((days, 1)); r2[40, 0] = 0.15
    assert kbdi_series(t, r2, np.array([15.0]))[40, 0] >= k[39]  # under 0.2 in: no reduction


def test_wfigs_fallback_maps_current_year(tmp_path):
    """FRAP has no current-year file yet: WFIGS perimeters for that year are used, mapped to FRAP fields, deduplicated."""
    import json
    from data.fire_growth import _wfigs_year
    sq = {"type": "Polygon", "coordinates": [[[-120, 38], [-119.9, 38], [-119.9, 38.1], [-120, 38.1], [-120, 38]]]}
    ft = lambda uid, ms: {"type": "Feature", "geometry": sq, "properties": {"attr_UniqueFireIdentifier": uid, "poly_IncidentName": "OAK",
                                                                          "poly_GISAcres": 1500, "attr_FireDiscoveryDateTime": ms, "attr_ContainmentDateTime": None}}
    json.dump({"features": [ft("a", 1780000000000), ft("a", 1780000000000), ft("b", 1740000000000)]}, open(tmp_path / "wfigs_ca_x.json", "w"))
    out = _wfigs_year(str(tmp_path), 2026)
    assert [f["properties"]["OBJECTID"] for f in out] == ["a"]  # 2026 only, duplicate dropped, 2025 fire excluded
    assert out[0]["properties"]["FIRE_NAME"] == "Oak" and out[0]["properties"]["GIS_ACRES"] == 1500


def test_outlines_only_when_asked():
    """WFIGS fallback years carry final outlines for fires without detections (the site has no perimeter API for them)."""
    import pandas as pd
    from data.fire_growth import build_year
    sq = {"type": "Polygon", "coordinates": [[[-120, 38], [-119.9, 38], [-119.9, 38.1], [-120, 38.1], [-120, 38]]]}
    perims = [{"type": "Feature", "geometry": sq, "properties": {"OBJECTID": "x", "FIRE_NAME": "Oak", "GIS_ACRES": 10, "ALARM_DATE": 1780000000000, "CONT_DATE": None}}]
    none = pd.DataFrame(columns=["lat", "lon", "acq_date", "sensor"])
    assert "outline" not in build_year(2026, perims, none)["fires"][0]
    assert build_year(2026, perims, none, outlines=True)["fires"][0]["outline"]["type"] == "Polygon"
