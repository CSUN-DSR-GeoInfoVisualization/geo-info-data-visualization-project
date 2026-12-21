import datetime as dt

from ml import v35


def test_display_score_maps_percentile_classes_onto_the_site_bands():
    from ml.inference import risk_label
    assert risk_label(v35.display_score(59.9)) == "Low"
    assert risk_label(v35.display_score(60)) == "Moderate"
    assert risk_label(v35.display_score(80)) == "High"
    assert risk_label(v35.display_score(90)) == "Very High"
    assert risk_label(v35.display_score(97)) == "Extreme"


def test_lookup_finds_nearest_tile_within_three_tenths():
    g = {"tiles": {"34.0,-118.0": {"label": "High"}}}
    assert v35.lookup(g, 34.04, -118.03)["label"] == "High"
    assert v35.lookup(g, 34.2, -118.2)["label"] == "High"
    assert v35.lookup(g, 35.0, -118.0) is None


def test_county_risk_serves_v35_grid_and_falls_back_when_stale(monkeypatch):
    from routes import research as R
    tiles = {f"{la / 10:.1f},{lo / 10:.1f}": {"risk_score": 0.5, "label": "High", "features": {"kbdi": 300.0}}
             for la in range(320, 425) for lo in range(-1245, -1135)}
    fresh = {"date": "2026-11-28", "built_at": dt.datetime.now(dt.timezone.utc).isoformat(), "tiles": tiles}
    monkeypatch.setattr(R, "_load_cache_from_db", lambda k: {"data": fresh})
    R._V35_MEM.clear()
    out = R._compute_county_risk()
    assert out["model"] == "v3.5" and all(c["label"] == "High" for c in out["counties"].values())
    stale = {**fresh, "built_at": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=40)).isoformat()}
    monkeypatch.setattr(R, "_load_cache_from_db", lambda k: {"data": stale})
    R._V35_MEM.clear()
    assert R._v35_grid() is None


def test_percentile_tier_gate_accepts_design_shares_and_rising_lift():
    import numpy as np
    from ml.train_ab import percentile_tier_failures
    rng = np.random.default_rng(0)
    ctrl = rng.uniform(0, 100, 5000)
    pos = np.clip(rng.normal(85, 12, 500), 0, 100)
    pct = np.r_[ctrl, pos]
    is_c = np.r_[np.ones(5000, bool), np.zeros(500, bool)]
    assert percentile_tier_failures(pct, is_c, ~is_c) == []
    assert percentile_tier_failures(np.r_[np.full(5000, 10.0), pos], is_c, ~is_c)  # everything Low fails


def test_shipped_v35_artifact_still_scores_with_new_class_code():
    import pandas as pd
    from ml import v35
    rows = pd.DataFrame({"lat": [34.2], "lon": [-117.9], "elevation": [500.0], "acq_date": ["2026-08-01"], "control_type": [""],
                         "evi": [0.3], "air_temp_encoded": [15000.0], "wind": [5.0], "humidity": [20.0], "kbdi": [500.0]})
    out = v35.score(rows)
    assert 0 <= out["percentile"].iloc[0] <= 100


def test_offset_logit_recovers_intercept_and_slope():
    import numpy as np
    from ml.train_ab import OffsetLogit
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, 20000); off = rng.normal(-3, 1, 20000)
    y = (rng.uniform(size=20000) < 1 / (1 + np.exp(-(0.5 + 1.5 * x + off)))).astype(float)
    m = OffsetLogit().fit(x, off, y, np.ones_like(y))
    assert abs(m.a - 0.5) < 0.1 and abs(m.b - 1.5) < 0.1


def test_power_line_upload_validates_and_stores(client, monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "t0ken")
    from routes import research as R
    saved = {}
    monkeypatch.setattr(R, "_save_cache_to_db", lambda k, v: saved.update({k: v}))
    tiles = {f"{32.5 + i // 100 / 10:.1f},{-124.0 + i % 100 / 10:.1f}": {"cec_tline_m": 1200.0, "hifld_tline_m": 3400.0} for i in range(1200)}
    h = {"X-Internal-Token": "t0ken"}
    assert client.post("/api/research/admin/power-lines", json={"tiles": tiles}).status_code == 404       # no token
    bad = dict(tiles); bad["32.5,-124.0"] = {"cec_tline_m": -5}
    assert client.post("/api/research/admin/power-lines", json={"tiles": bad}, headers=h).status_code == 400
    bad = dict(tiles); bad["x; drop"] = {"cec_tline_m": 1.0}
    assert client.post("/api/research/admin/power-lines", json={"tiles": bad}, headers=h).status_code == 400
    r = client.post("/api/research/admin/power-lines", json={"tiles": tiles, "sources": {"cec": 1, "evil": 2}}, headers=h)
    assert r.status_code == 200 and len(saved["power_tiles"]["tiles"]) == 1200 and "evil" not in saved["power_tiles"]["sources"]


def test_zone_cache_from_an_older_boundary_file_is_stale(monkeypatch):
    from routes import research as R
    sig = R._boundary_sig("neighborhoods")
    assert sig is not None
    assert not R._fresh_for_boundaries("neighborhoods", {"zones": {}, "total": 1504})          # pre-signature payload
    assert not R._fresh_for_boundaries("neighborhoods", {"boundaries_sig": "123"})            # other file
    assert R._fresh_for_boundaries("neighborhoods", {"boundaries_sig": sig})


def test_temperature_keeps_ranking_and_old_artifacts_load():
    import numpy as np
    from ml.train_ab import OffsetLogit, _Combined

    class Const:
        def __init__(self, v): self.v = v
        def predict_proba(self, X): return np.c_[1 - self.v[:len(X)], self.v[:len(X)]]
        def transform(self, X): return X
    v = np.linspace(0.001, 0.2, 50)
    cal = OffsetLogit(); cal.a, cal.b = -1.0, 1.9
    c = _Combined(Const(v), Const(v), ["x"], Const(np.ones(50)), Const(v), ["x"], ["x"], cal, pi_ref=0.001)
    old = c.predict_proba(np.zeros((50, 1)), pi=np.full(50, 0.001))[:, 1]   # no .temp: v3.5/3.6 path
    t = OffsetLogit(); t.a, t.b = -4.5, 0.5
    c.temp = t
    new = c.predict_proba(np.zeros((50, 1)), pi=np.full(50, 0.001))[:, 1]
    assert (np.argsort(old) == np.argsort(new)).all()
    lg = lambda q: np.log(q / (1 - q))
    assert lg(new).std() < lg(old).std()  # narrower on the logit scale (the level may move either way)


def test_day_controls_never_land_near_a_recorded_fire():
    from ml.backfill_matched import _fire_near
    by_date = {"2020-09-07": [(34.10, -118.20)]}
    assert _fire_near(by_date, 34.105, -118.205, "2020-09-05")      # 2 days, ~0.6 km: excluded
    assert not _fire_near(by_date, 34.10, -118.20, "2020-08-31")    # 7 days earlier: fine
    assert not _fire_near(by_date, 34.20, -118.20, "2020-09-07")    # ~11 km away: fine


def test_pair_day_maps_each_control_to_its_fire():
    import pandas as pd
    from ml.train_ab import _pair_day
    d = pd.DataFrame({"acq_date": ["2020-09-07", "2019-09-07", "2020-08-31", "2018-09-07", "2020-09-07"],
                      "control_type": ["", "same_place", "same_place_day", "same_place_day", "spatial"],
                      "fire": [1, 0, 0, 0, 0], "pair_of": ["fpa:1", "fpa:1", "fpa:1", "fpa:1", "fpa:1"]})
    got = [str(x.date()) for x in _pair_day(d)]
    assert got == ["2020-09-07", "2020-09-07", "2020-09-07", "2020-09-07", "2020-09-07"]


def test_what_if_route_validates_and_scores(client):
    import datetime as dt
    from ml import v35
    r = client.get("/api/research/what-if/inputs")
    # every input of the model serving the map: 28 for v3.9 (live switch), 24 for the v3.7 artifact
    if v35.v4_serves(dt.date.today()):  # v4.0: its inputs that have a slider
        m = v35._v4_artifact()["model"]
        m = getattr(m, "base", m)  # dev.34 wraps a dev.31 model
        expect = len({k for k, *_ in v35.WHAT_IF_INPUTS} & (set(m.cc.cols) | set(m.light.cols)))
    elif v35.live_model(dt.date.today()) in v35.CASE_CROSSOVER:
        from ml import v39
        a39 = v39.load()
        expect = len(set(a39["model"].cols) - set(a39["meta"].get("dropped_inputs") or [])
                     | set((a39.get("lightning") or {}).get("cols", [])))  # v3.9: 28, v3.10: 27, v3.15: 28 (+ lightning risk)
    else:
        expect = 24
    assert r.status_code == 200 and len(r.get_json()["inputs"]) == expect
    ok = client.post("/api/research/what-if", json={"lat": 34.2, "inputs": {"gust_event": 20, "rh_min_event": 8}})
    assert ok.status_code == 200 and ok.get_json()["label"] in ("Low", "Moderate", "High", "Very High", "Extreme")
    assert client.post("/api/research/what-if", json={"lat": 34.2, "inputs": {"gust_event": 999}}).status_code == 400
    assert client.post("/api/research/what-if", json={"lat": 34.2, "inputs": {"password": 1}}).status_code == 400
    assert client.post("/api/research/what-if", json={"lat": 55, "inputs": {"gust_event": 5}}).status_code == 400


def test_what_if_inputs_names_the_live_model(client):
    # the label follows the model serving the map (live switch: v3.9), not the A x B artifact's own v3.7 meta
    import datetime as dt
    from ml import v35
    expect = v35.serving_model(dt.date.today()) or v35.load()["meta"].get("version")
    assert client.get("/api/research/what-if/inputs").get_json()["model"] == expect
    if expect == "v3.9":
        assert v35.load()["meta"].get("version") != "v3.9"  # the old label was the artifact's, which is why it was wrong


def test_override_saves_all_model_inputs(client):
    from ml import v35
    client.post('/api/register', json={'email': 'wi@example.com', 'password': 'Password123!', 'name': 'WI'})
    token = client.post('/api/login', json={'email': 'wi@example.com', 'password': 'Password123!'}).get_json()['token']
    auth_headers = {'Authorization': f'Bearer {token}'}
    full = {m["key"]: (m["min"] + m["max"]) / 2 for m in v35.what_if_meta()}
    r = client.post("/api/overrides", headers=auth_headers,
                    json={"scope": "county", "zone_id": "Alameda", "zone_name": "Alameda", "lat": 37.6, "inputs": full,
                          "features": {"evi": 0.2, "air_temp_encoded": 14300, "wind": 3, "humidity": 40, "elevation": 100, "kbdi": 300}})
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["inputs"]["gust_event"] == full["gust_event"] and body["lat"] == 37.6
    bad = client.post("/api/overrides", headers=auth_headers,
                      json={"scope": "county", "zone_id": "Alameda", "lat": 37.6, "inputs": {**full, "gust_event": 999}})
    assert bad.status_code == 400


def test_cache_write_retries_a_dropped_connection(app, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from models import db
    from models import ZoneRiskCache
    from routes import research as R
    real = db.session.commit
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("SELECT 1", {}, Exception("SSL error: bad record mac"))
        return real()
    with app.app_context():
        monkeypatch.setattr(db.session, "commit", flaky)
        R._save_cache_to_db("retry_test", {"ok": 1})
        monkeypatch.setattr(db.session, "commit", real)
        assert calls["n"] == 2 and ZoneRiskCache.query.get("retry_test").payload == {"ok": 1}


def test_grid_csv_has_every_input_per_tile():
    import csv, io
    from ml import v35
    grid = {"date": "2026-11-29", "built_at": "2026-11-29T14:39:10+00:00", "model": "v3.7", "tiles": {
        "34.1,-118.2": {"label": "Low", "probability": 1e-6, "percentile": 12.0, "risk_score": 0.04, "inputs_filled": 1.0,
                        "features": {"evi": 0.3, "kbdi": 50}, "inputs": {"gust_event": 7.1, "built": 0.2},
                        "official": {"erc": 20, "bi": 30, "fm100": 15, "fm1000": 18}}}}
    rows = list(csv.DictReader(io.StringIO(v35.grid_to_csv(grid))))
    assert len(rows) == 1 and rows[0]["gust_event"] == "7.1" and rows[0]["evi"] == "0.3" and rows[0]["official_erc"] == "20"
    assert all(k in rows[0] for k, *_ in v35.WHAT_IF_INPUTS)  # all 24 columns present, blank when missing


def test_grid_export_requires_the_internal_token(client):
    assert client.get("/api/research/admin/v35-grid-export").status_code == 401


def test_raws_hourly_to_daily_definitions():
    from ml.station_daily import raws_daily
    def hour(h, t, rh, ws, az, g, p):
        return {"StationId": "45607", "DateTime": f"2026-11-28T{h:02d}:00:00Z", "Temperature(F)": str(t),
                "RelativeHumidity(%)": str(rh), "WindSpeed(mph)": str(ws), "WindAzimuth(degrees)": str(az),
                "GustSpeed(mph)": str(g), "Precipitation(in)": str(p)}
    # a 24-hour day: a sustained hot, dry, offshore afternoon (hours 12-15), mild otherwise, one wet hour
    rows = [hour(h, 86 if 12 <= h <= 15 else 50 + h % 4, 10 if 12 <= h <= 15 else 60, 20 if 12 <= h <= 15 else 5,
                 45 if 12 <= h <= 15 else 225, 40 if 12 <= h <= 15 else "", 0.1 if h == 3 else 0) for h in range(24)]
    d = raws_daily(rows, "2026-11-28")[0]
    assert d["tmax_c"] == 30.0 and d["tmin_c"] == 10.0 and d["rh_min"] == 10.0 and d["n_obs"] == 24
    assert d["gust_max_ms"] == round(40 * 0.44704, 2) and d["precip_mm"] == 2.54
    assert d["offshore_max_ms"] > 0 and d["vpd_max_kpa"] > 3.5 and d["qc_dropped"] == 0


def test_station_qc_drops_a_biased_station_and_spikes():
    from ml.station_daily import qc_daily, raws_daily
    near = lambda i, t: {"station": str(i), "lat": 41.7 + i * 0.01, "lon": -123.8, "elev_m": 900.0, "tmax_c": t,
                         "tmin_c": 2.0, "rh_min": 50.0, "gust_max_ms": 8.0, "precip_mm": 0.0}
    rows = [near(i, 15.0 + i * 0.3) for i in range(5)] + [dict(near(9, 36.7), tmin_c=31.1)]
    qc_daily(rows)
    assert rows[-1]["tmax_c"] is None and "tmax_c" in rows[-1]["qc_flags"] and rows[0]["tmax_c"] == 15.0
    hourly = [{"StationId": "1", "DateTime": f"2026-11-28T{h:02d}:00:00Z", "Temperature(F)": "60", "RelativeHumidity(%)": str(40 + h % 3),
               "WindSpeed(mph)": "5", "WindAzimuth(degrees)": "0", "GustSpeed(mph)": "", "Precipitation(in)": "0"} for h in range(24)]
    hourly[10]["Temperature(F)"] = "130"   # a single-hour spike
    hourly[11]["Temperature(F)"] = "61"
    d = raws_daily(hourly, "2026-11-28")[0]
    assert d["tmax_c"] < 17 and d["qc_dropped"] >= 1


def test_grid_build_retries_once_on_db_connection_fault(client, monkeypatch):
    """2026-12-01: a transient Postgres SSL fault ("bad record mac") failed the whole build; it now retries once."""
    import time
    from sqlalchemy.exc import OperationalError
    from routes import research as R
    from ml import v35
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "t0ken")
    calls = {"n": 0}

    def flaky_build(date, get_feature, fuel=None, power=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("SELECT 1", {}, Exception("SSL error: ssl/tls alert bad record mac"))
        return {"tiles": {}, "inputs_filled_mean": 1.0, "date": str(date)}, {}
    monkeypatch.setattr(v35, "build_grid", flaky_build)
    monkeypatch.setattr(R, "_save_cache_to_db", lambda *a, **k: None)
    monkeypatch.setattr(R, "_load_cache_from_db", lambda *a, **k: None)
    monkeypatch.setattr(R, "_compute_zone_risk", lambda *a, **k: None)
    monkeypatch.setattr(R, "_compute_county_risk", lambda *a, **k: {})
    v35.PROGRESS.clear()
    r = client.post("/api/research/admin/build-v35-grid", headers={"X-Internal-Token": "t0ken"})
    assert r.status_code == 202
    for _ in range(100):
        if v35.PROGRESS.get("stage") in ("done", "failed"):
            break
        time.sleep(0.05)
    assert calls["n"] == 2 and v35.PROGRESS.get("stage") == "done", v35.PROGRESS


def test_risk_tiles_public_compact(monkeypatch, client):
    """2026-12-01: per-tile tier + percentile for the model heat map; no inputs exposed."""
    from routes import research as R
    grid = {'built_at': '2026-12-01T14:00:00+00:00', 'date': '2026-12-01', 'model': 'v3.7',
            'tiles': {'32.6,-117.1': {'label': 'High', 'percentile': 85.0, 'inputs': {'secret': 1}},
                      '40.0,-122.0': {'label': 'Low', 'percentile': 10.0}}}
    monkeypatch.setattr(R, '_v35_grid', lambda: grid)
    R._TILES_MEM.clear()
    d = client.get('/api/research/risk-tiles').get_json()
    assert d['status'] == 'ok' and d['model'] == 'v3.7' and len(d['tiles']) == 2
    assert [32.6, -117.1, 85.0, 2] in d['tiles'] and 'inputs' not in str(d)


def test_paced_get_retries_a_transient_timeout(monkeypatch):
    """2026-12-01: a single Open-Meteo read timeout failed the whole grid build."""
    import requests
    from ml import live_features as L
    calls = {"n": 0}

    class R:
        status_code = 200
        headers = {}
        def raise_for_status(self): pass
        def json(self): return [{"daily": {}}]

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise requests.Timeout("read timed out")
        return R()
    monkeypatch.setattr(L.requests, "get", flaky)
    monkeypatch.setattr(L.time if hasattr(L, "time") else __import__("time"), "sleep", lambda s: None)
    monkeypatch.setattr("data.open_meteo.charge", lambda p, pr: None)
    monkeypatch.setattr("data.open_meteo.note", lambda r: None)
    assert L._paced_get({"latitude": "1", "longitude": "2"}, 1, {}) == [{"daily": {}}] and calls["n"] == 2


def test_live_switch_names_v310_and_its_artifact(tmp_path, monkeypatch):
    """2026-12-01: v3.10 = the v3.9 case-crossover code path with its own artifact; v3.9's file stays for rollback."""
    import json, datetime as dt
    from ml import v35, v39
    sw = tmp_path / "live_model.json"
    sw.write_text(json.dumps({"model": "v3.10", "from": "2026-12-01", "artifact": "v310_ab.pkl"}))
    monkeypatch.setattr(v35, "LIVE_SWITCH", str(sw))
    assert v35.live_model(dt.date(2026, 12, 2)) == "v3.10" and v35.live_model(dt.date(2026, 11, 30)) is None
    seen = {}
    monkeypatch.setattr(v39.joblib, "load", lambda p: seen.setdefault("path", p) and {"meta": {"version": "v3.10"}})
    v39._loaded.clear()
    assert v39.load()["meta"]["version"] == "v3.10" and seen["path"].endswith("v310_ab.pkl")
    v39._loaded.clear()
    sw.write_text(json.dumps({"model": "v3.9", "from": "2026-12-01"}))
    seen.clear(); v39.load()
    assert seen["path"].endswith("v39_ab.pkl")
    v39._loaded.clear()


def test_v315_lightning_risk_raises_what_if_risk():
    """v3.15: the lightning part combines as 1 - (1 - P_v3.10)(1 - P_L); more lightning risk never lowers risk."""
    import datetime as dt
    from ml import v35, v39
    if v35.live_model(dt.date.today()) not in ("v3.15", "v3.16", "v3.17", "v3.18") or "lightning" not in v39.load():
        return
    base = {"rh_min_event": 12, "kbdi": 500, "fm1000": 8, "elevation": 1500, "evi": 0.2}
    lo = v35.what_if(39.5, {**base, "lightning_risk": 0.0})
    hi = v35.what_if(39.5, {**base, "lightning_risk": 0.9})
    assert hi["probability"] >= lo["probability"] and hi["model"] == v35.serving_model(dt.date.today())
    assert any(m["key"] == "lightning_risk" and m["direction"] == 1 for m in v35.what_if_meta())


def test_grid_scorer_uses_the_switch_artifact(monkeypatch):
    """2026-12-02: v39.score loaded v39_ab.pkl directly; it must score with the artifact the live switch names."""
    import pandas as pd
    import pytest
    from ml import v39
    monkeypatch.setattr(v39, "load", lambda: {"sentinel": True})
    with pytest.raises(KeyError, match="model"):
        v39.score(pd.DataFrame({"lat": [37.0], "lon": [-120.0]}), "2026-12-02")


def test_tile_log_carries_the_shadow_candidate():
    """F1: the daily tile log must record the shadow candidate's probability for the prospective comparison."""
    from ml import v35
    g = {"date": "2026-12-03", "built_at": "x", "model": "v3.18", "candidate": {"version": "v3.18f"},
         "tiles": {"37.0,-120.0": {"label": "Low", "probability": 1e-4, "percentile": 40, "cand": [2e-4, 55.0]},
                   "37.1,-120.0": {"label": "Low", "probability": 1e-4, "percentile": 40}}}
    lines = v35.grid_to_csv(g).strip().splitlines()
    head = lines[0].split(",")
    i = head.index("cand_model")
    assert head[i:i + 3] == ["cand_model", "cand_probability", "cand_percentile"]
    assert lines[1].split(",")[i:i + 3] == ["v3.18f", "0.0002", "55.0"] and lines[2].split(",")[i:i + 3] == ["", "", ""]


def test_tile_log_carries_the_v4_shadow():
    """v4.0 shadow (owner 2026-12-05): the tile log records dev.31's probability + overnight regional thunder per tile."""
    from ml import v35
    g = {"date": "2026-12-06", "built_at": "x", "model": "v3.18", "v4_shadow": {"version": "v4.0-dev.31"},
         "tiles": {"37.0,-120.0": {"label": "Low", "probability": 1e-4, "percentile": 40, "v4": [3e-4, 61.5, 0.25]},
                   "37.1,-120.0": {"label": "Low", "probability": 1e-4, "percentile": 40}}}
    lines = v35.grid_to_csv(g).strip().splitlines()
    head = lines[0].split(",")
    i = head.index("v4_model")
    assert head[i:] == ["v4_model", "v4_probability", "v4_percentile", "v4_night_thunder_150"]
    assert lines[1].split(",")[i:] == ["v4.0-dev.31", "0.0003", "61.5", "0.25"] and lines[2].split(",")[i:] == ["", "", "", ""]


def test_tile_log_records_red_flag_coverage():
    """Ido 2026-12-03: the tile log records which NWS alert covered each tile at build time; unknown stays blank."""
    from ml import v35
    sq = {"type": "Polygon", "coordinates": [[[-120.05, 36.95], [-119.95, 36.95], [-119.95, 37.05], [-120.05, 37.05], [-120.05, 36.95]]]}
    alert = {"event": "Red Flag Warning", "onset": "2026-12-03T10:00:00-08:00", "ends": "2026-12-04T18:00:00-08:00", "geometry": sq}
    tiles = {"37.0,-120.0": {}, "38.0,-121.0": {}}
    rec = v35.red_flag_record(tiles, {"status": "ok", "features": [alert]})
    assert rec["status"] == "ok" and rec["tiles_covered"] == 1
    assert tiles["37.0,-120.0"]["rfw"] == ["Red Flag Warning", alert["onset"], alert["ends"]]
    assert tiles["38.0,-121.0"]["rfw"] == ["none", "", ""]
    g = {"date": "d", "built_at": "x", "model": "v3.18", "tiles": tiles}
    head, row = (l.split(",") for l in v35.grid_to_csv(g).strip().splitlines()[:2])
    i = head.index("rfw_event")
    assert head[i:i + 3] == ["rfw_event", "rfw_onset", "rfw_ends"] and row[i] == "Red Flag Warning"
    t2 = {"37.0,-120.0": {}}  # an alert without a resolved polygon: uncovered tiles are unknown, not "none"
    assert v35.red_flag_record(t2, {"status": "degraded", "features": [dict(alert, geometry=None)]})["status"] == "partial"
    assert "rfw" not in t2["37.0,-120.0"]
    t3 = {"37.0,-120.0": {}}
    assert v35.red_flag_record(t3, {"status": "down", "features": []})["status"] == "down" and "rfw" not in t3["37.0,-120.0"]


def test_live_station_night_window_and_rules(monkeypatch, tmp_path):
    """v4 shadow: only reports in [D-1 12:00, D 12:00) UTC count (known before 06:00 Pacific); a station needs >= 12
    reports; the value is the share of thunder-capable stations within km. IEM is mocked."""
    import types
    import pandas as pd
    from ml import night_lightning as N, thunder_risk
    st = {"AAA": [37.0, -120.0], "BBB": [37.1, -120.0], "CCC": [37.0, -120.1]}
    import json
    (tmp_path / "s.json").write_text(json.dumps({"stations": st}))
    monkeypatch.setattr(N, "LIVE_STATIONS", str(tmp_path / "s.json"))
    rows = []
    for h in range(13, 24):  # AAA: thunder in the window, D-1 13:00-23:00 + D 00:00 -> 12 reports
        rows.append(("AAA", f"2026-07-01 {h:02d}:00", "TS" if h == 20 else ""))
    rows.append(("AAA", "2026-07-02 00:00", ""))
    for h in range(13, 24):  # BBB: 12 quiet reports in the window, thunder only AFTER 12:00 UTC on D (must not count)
        rows.append(("BBB", f"2026-07-01 {h:02d}:00", ""))
    rows.append(("BBB", "2026-07-02 01:00", ""))
    rows.append(("BBB", "2026-07-02 13:00", "TS"))
    for h in range(13, 18):  # CCC: thunder but only 5 reports -> not counted
        rows.append(("CCC", f"2026-07-01 {h:02d}:00", "TS"))
    body = "station,valid,wxcodes\n" + "\n".join(",".join(r) for r in rows)
    monkeypatch.setattr(thunder_risk, "_get", lambda url, timeout: types.SimpleNamespace(text=body))
    out = N.live_station_night(pd.DataFrame({"lat": [37.05, 30.0], "lon": [-120.0, -120.0]}), "2026-07-02")
    import numpy as np
    assert out[50.0][0] == 0.5 and np.isnan(out[50.0][1])  # AAA thunder, BBB quiet (late TS excluded), CCC too few


def test_v4_live_switch(tmp_path, monkeypatch):
    """v4.0 serves from the switch's live_from date; no date (or no file) keeps the previous live model."""
    import datetime as dt
    import json
    from ml import v35
    sw = tmp_path / "v4_shadow.json"
    monkeypatch.setattr(v35, "V4_SWITCH", str(sw))
    assert not v35.v4_serves(dt.date(2026, 12, 6))
    sw.write_text(json.dumps({"artifact": "v4_dev31.pkl"}))
    assert not v35.v4_serves(dt.date(2026, 12, 6))
    sw.write_text(json.dumps({"artifact": "v4_dev31.pkl", "live_from": "2026-12-06"}))
    assert v35.v4_serves(dt.date(2026, 12, 6)) and not v35.v4_serves(dt.date(2026, 12, 5))
    assert v35.serving_model(dt.date(2026, 12, 6)) == "v4.0"


def test_v4_percentile_is_finite_in_every_region():
    """2026-12-06: south-high had no development controls, its NaN percentile made the grid JSON invalid for Postgres
    and the save failed. Every live region must get a finite percentile (pooled 'all' climatology as fallback)."""
    import json
    import os
    import joblib
    import numpy as np
    from ml import gates
    art = joblib.load(os.path.join(os.path.dirname(gates.__file__), "models", "v4_dev31.pkl"))
    clim = art["climatology"]
    regions = set(gates.region_of(np.array([33.0, 33.0, 33.0, 40.0, 40.0, 40.0]), np.array([0.0, 1000.0, 2500.0, 0.0, 1000.0, 2500.0])))
    pct = [float(np.interp(1e-4, clim.get(r, clim["all"]), np.arange(101))) for r in regions]
    assert "south-high" in regions and all(np.isfinite(pct))
    json.dumps({"v4": pct}, allow_nan=False)


def test_serve_v4_swaps_scored_tiles_and_keeps_the_previous_values():
    """2026-12-06: the first live v4 build failed ('module' object is not callable: build_grid's `from ml import v4_live`
    shadowed the date check). The swap is now its own function, tested here; build_grid imports both by distinct names."""
    import inspect
    from ml import v35
    tiles = {"34.0,-118.0": {"probability": 1e-4, "percentile": 50.0, "risk_score": 0.1, "label": "Low", "inputs": {"fm100": 9.0},
                             "v4": [3e-4, 95.0, 0.6], "v4_inputs": {"grass_share": 0.4, "night_thunder": None}},
             "40.0,-122.0": {"probability": 2e-4, "percentile": 70.0, "risk_score": 0.3, "label": "Moderate"}}
    payload = {"model": "v3.18", "v4_shadow": {"tiles_scored": 1}}
    assert v35.serve_v4(tiles, payload) == 1
    a, b = tiles["34.0,-118.0"], tiles["40.0,-122.0"]
    assert a["probability"] == 3e-4 and a["percentile"] == 95.0 and a["label"] == "Very High"
    assert a["prev"] == [1e-4, 50.0, 0.1, "Low"] and a["inputs"] == {"fm100": 9.0, "grass_share": 0.4, "night_thunder": None}
    assert b["label"] == "Moderate" and "prev" not in b  # not scored by v4: keeps the previous model
    assert payload["model"] == "v4.0" and payload["rollback"] == "v3.18" and payload["v4_shadow"]["tiles_served"] == 1
    src = inspect.getsource(v35.build_grid)
    assert "v4_serves(date)" in src and "serve_v4(tiles, payload)" in src and "v4_live(date)" not in src


def test_late_gridmet_keeps_terrain(monkeypatch):
    # 2026-12-21: gridMET 4 days late blanked slope/aspect (17% of inputs) because terrain rode on the gridMET call
    import datetime as dt
    from ml import fire_danger as fd, v35
    def no_gridmet(s, p):
        raise RuntimeError("no gridMET image")
    monkeypatch.setattr(fd, "gridmet_at", no_gridmet)
    monkeypatch.setattr(fd, "terrain_at", lambda p: {str(k): {"slope": 12.0, "aspect": 180.0} for k, _, _ in p})
    out = v35._gridmet_or_terrain(dt.date(2026, 12, 21), [(0, 37.0, -120.0), (1, 38.0, -121.0)])
    assert out == {"0": {"slope": 12.0, "aspect": 180.0}, "1": {"slope": 12.0, "aspect": 180.0}}
    monkeypatch.setattr(fd, "gridmet_at", lambda s, p: {str(k): {"gridmet_fm100": 9.0, "slope": 5.0} for k, _, _ in p})
    assert v35._gridmet_or_terrain(dt.date(2026, 12, 21), [(0, 37.0, -120.0)])["0"]["gridmet_fm100"] == 9.0
