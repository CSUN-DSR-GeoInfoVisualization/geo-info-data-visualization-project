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


def test_growth_route_serves_built_years_and_explains_missing_ones(client, monkeypatch):
    import gzip, json
    from data import fire_growth
    monkeypatch.setattr(fire_growth, "load", lambda y: gzip.compress(json.dumps({"year": y, "fires": []}).encode()) if y >= 2000 else None)
    r = client.get("/api/history/growth?year=2020")
    assert r.status_code == 200 and r.headers["Content-Encoding"] == "gzip" and "durable" in r.headers["Netlify-CDN-Cache-Control"]
    assert json.loads(gzip.decompress(r.data))["year"] == 2020
    r = client.get("/api/history/growth?year=1987")
    assert r.status_code == 404 and "November 2000" in r.get_json()["reason"]
    assert client.get("/api/history/growth?year=abc").status_code == 400


def test_history_layer_route_whitelists_names_and_explains_gaps(client):
    import gzip, json
    r = client.get("/api/history/layer?name=redflag&year=2020")
    assert r.status_code == 200 and json.loads(gzip.decompress(r.data))["layer"] == "redflag"
    assert client.get("/api/history/layer?name=../../etc&year=2020").status_code == 400
    r = client.get("/api/history/layer?name=redflag&year=2001")
    assert r.status_code == 404 and "2006" in r.get_json()["reason"]
