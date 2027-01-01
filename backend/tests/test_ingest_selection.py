import pytest
from flask import Flask

from routes import ml_ingest as mi


def test_thinning_keeps_one_detection_per_cell_per_day_and_is_deterministic():
    fires = [(34.001, -118.001, "2026-11-10"), (34.002, -118.002, "2026-11-10"),  # same fire
             (34.001, -118.001, "2026-11-11"),                                     # same spot, next day
             (36.5, -119.5, "2026-11-10")]
    a = mi._thin_detections(fires, 10, seed="2026-11-10")
    assert len(a) == 3
    assert a == mi._thin_detections(fires, 10, seed="2026-11-10")


def test_static_source_screen_includes_neighbour_cells(monkeypatch):
    monkeypatch.setattr(mi, "_STATIC_SOURCES", {(33.77, -118.24)})
    assert mi._is_static_source(33.771, -118.239)
    assert mi._is_static_source(33.781, -118.249)   # neighbouring cell
    assert not mi._is_static_source(34.5, -118.24)


def test_ingest_keeps_complete_pairs_only(monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "t")
    fires = [(36.1, -119.1, "2026-11-10"), (37.2, -120.2, "2026-11-10")]
    monkeypatch.setattr(mi, "_latest_aqua", lambda: None)
    monkeypatch.setattr(mi, "_fetch_firms", lambda days, date="": (fires, 0))
    monkeypatch.setattr(mi, "on_ca_land", lambda la, lo: True)
    monkeypatch.setattr(mi, "_county_features", lambda: [1])
    monkeypatch.setattr(mi, "_STATIC_SOURCES", set())
    feats = {"evi": 0.3, "air_temp_encoded": 14600.0, "wind": 3.0, "humidity": 40.0, "elevation": 100.0, "kbdi": 50.0}

    def fake(lat, lon, date, raw=None, *, deadline=None, evi_product=None):
        if lat == 37.2 and date.startswith("2025"):
            raise RuntimeError("control failed")  # this fire's control can't be built
        return dict(feats), 3
    monkeypatch.setattr(mi, "_features_for_historical", fake)
    app = Flask(__name__)
    app.register_blueprint(mi.ml_ingest_bp, url_prefix="/api")
    d = app.test_client().post("/api/internal/ml/ingest?days=1&date=2026-11-10", headers={"X-Internal-Token": "t"}).get_json()
    assert d["fire_rows"] == 1 and d["nofire_rows"] == 1
    assert {(r["lat"], r["fire"]) for r in d["rows"]} == {(36.1, 1), (36.1, 0)}
    # rows carry what the Weather App Plan trainer requires (ml.retrain_and_gate.check_skill_weighted)
    assert all(r["weather_method"] == mi.WEATHER_METHOD and r["n_weather_sources"] == 3 for r in d["rows"])
    assert set(mi.WEATHERAPP_COLS) <= set(d["columns"])


@pytest.mark.parametrize("today,d,prior", [
    ("2027-01-01", "2026-12-24", "2025-12-24"),
    ("2026-07-20", "2026-07-12", "2025-07-12"),
    ("2024-03-08", "2024-02-29", "2023-02-28"),
])
def test_dataset_gate_flags_unpaired_recent_fires(tmp_path, monkeypatch, today, d, prior):
    import datetime as dt
    from types import SimpleNamespace
    from ml import weather_skill

    class FixedDate(dt.date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(today)

    monkeypatch.setattr(weather_skill, "dt", SimpleNamespace(date=FixedDate, timedelta=dt.timedelta))
    p = tmp_path / "m.csv"
    lines = ["lat,lon,acq_date,evi,air_temp_encoded,wind,humidity,elevation,kbdi,fire,source"]
    lines += [f"3{i}.0,-118.0,{d},0,0,0,0,0,0,1,firms_viirs" for i in range(5)]
    lines += [f"30.0,-118.0,{prior},0,0,0,0,0,0,0,matched_control"]   # only 1 of 5 fires paired
    p.write_text("\n".join(lines) + "\n")
    r = weather_skill.dataset_report(str(p))
    assert r["recent_fires"] == 5 and r["unpaired_fires"] == 4 and r["problems"]


def test_weather_report_accounts_for_every_station(monkeypatch):
    from ml import weather_skill as ws

    monkeypatch.setattr(ws, "ASOS", {"GOOD": (1, 0), "EMPTY": (2, 0), "OFF": (3, 0), "BAD": (4, 0)})
    monkeypatch.setattr(ws, "USCRN", ["timeout"])
    truth = {"temperature_celsius": 20, "humidity": 40, "wind_speed": 3}
    monkeypatch.setattr(ws, "asos_truth", lambda sid, d: None if sid == "EMPTY" else truth)

    def timeout(site, date):
        raise TimeoutError("private request details")

    monkeypatch.setattr(ws, "uscrn_truth", timeout)
    monkeypatch.setattr(mi, "_weather_for_date", lambda *args: None)
    monkeypatch.setattr(mi, "_rtma_weather_for_date",
                        lambda lat, *_: None if lat == 3 else dict(truth, temperature_celsius=19))
    monkeypatch.setattr(mi, "_power_weather_for_date",
                        lambda lat, *_: dict(truth, wind_speed=12) if lat == 4 else None)

    report = ws.skill_report("2026-12-14")
    assert report["sites"] == 3
    assert report["truth_unavailable"] == {"asos:EMPTY": "insufficient observations", "uscrn:timeout": "TimeoutError"}
    assert report["blend_dropped"] == {"asos:OFF": "no sources", "asos:BAD": "source mismatch"}
    assert report["blend_temperature_error_c_by_site"] == {"asos:GOOD": -1}
    assert report["mae"]["blend"]["temperature_celsius"] == 1


def test_weather_temperature_cutoff_with_four_missing_stations(monkeypatch):
    from ml import weather_skill as ws

    truth = {"temperature_celsius": 20, "humidity": 40, "wind_speed": 3}
    monkeypatch.setattr(ws, "asos_truth", lambda *_: truth)
    monkeypatch.setattr(ws, "uscrn_truth",
                        lambda site, _: (truth if site in ws.USCRN[:3] else None, 35, -119))
    monkeypatch.setattr(mi, "_power_weather_for_date", lambda *_: dict(truth, temperature_celsius=22))
    monkeypatch.setattr(mi, "_weather_for_date",
                        lambda *_: {"air_temp_encoded": (21 + 273.15) / .02, "humidity": 40, "wind": 3})
    for error, healthy in [(0.884, True), (0.885, True), (0.886, False), (0.921, False)]:
        monkeypatch.setattr(mi, "_rtma_weather_for_date", lambda *_: dict(truth, temperature_celsius=20 + error))
        report = ws.skill_report("2026-12-14")
        assert report["sites"] == len(report["blend_temperature_error_c_by_site"]) == 18
        assert len(report["truth_unavailable"]) == 4 and report["blend_dropped"] == {}
        assert report["mae"]["blend"]["temperature_celsius"] == error
        assert report["healthy"] is healthy
