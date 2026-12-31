"""No live provider calls. Exercise the real route with delayed and unavailable imagery."""
import threading
import time

import pytest
import requests
from flask import Flask

from data import live_evi as ornl, live_evi_gee as gee, live_elevation, live_kbdi
from ml import fire_danger
from routes import ml_ingest as mi

DAY = "2026-12-20"


def _response(status, entries=()):
    import json
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps({"subset": entries}).encode()
    return response


def test_ornl_retries_transient_and_rejects_invalid_dates(monkeypatch):
    entries = [{"calendar_date": d, "data": [v]} for d, v in [
        ("2026-11-01", 5000), ("2026-12-19", 2100), (DAY, None), (DAY, -3000), ("2026-12-21", 9000)]]
    calls = []

    def get(url, params, timeout):
        calls.append(timeout)
        return _response(503) if len(calls) == 1 else _response(200, entries)

    monkeypatch.setattr(ornl.requests, "get", get)
    monkeypatch.setattr(ornl.time, "sleep", lambda _: None)
    assert ornl.get_evi_at_ornl(37, -120, DAY, quick=True) == pytest.approx(0.21)
    assert calls == [2, 2]
    entries.pop(1)
    with pytest.raises(ValueError):
        ornl.get_evi_at_ornl(37, -120, DAY, quick=True)


@pytest.mark.parametrize("status", [400, 429])
def test_no_immediate_retry_for_client_errors(monkeypatch, status):
    calls = []

    def get(*args, **kwargs):
        calls.append(status)
        return _response(status)

    monkeypatch.setattr(ornl.requests, "get", get)
    with pytest.raises(requests.HTTPError):
        ornl.get_evi_at_ornl(37, -120, DAY, quick=True)
    assert calls == [status]


def test_slow_primary_can_use_historical_backup(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(mi, "_EVI_WAIT", 0.1)
    monkeypatch.setattr(gee, "get_evi_at", lambda *a, **kw: release.wait(3))
    monkeypatch.setattr(ornl, "get_evi_at_ornl", lambda lat, lon, date, quick, product: 0.31 if date == DAY and quick else None)
    try:
        assert mi._ingest_evi(37, -120, DAY, time.monotonic() + 1) == 0.31
    finally:
        release.set()


def test_first_pixel_outage_still_allows_a_complete_pair(monkeypatch):
    release = threading.Event()
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    fires = [(36., -119., DAY), (37., -120., DAY)]
    monkeypatch.setattr(mi, "_latest_aqua", lambda: None)
    monkeypatch.setattr(mi, "_fetch_firms", lambda *a: (fires, 0))
    monkeypatch.setattr(mi, "_thin_detections", lambda *a, **kw: fires)
    monkeypatch.setattr(mi, "_county_features", lambda: [1])
    monkeypatch.setattr(mi, "on_ca_land", lambda *a: True)
    monkeypatch.setattr(mi, "_STATIC_SOURCES", set())
    monkeypatch.setattr(mi, "_EVI_WAIT", 0.1)
    monkeypatch.setattr(gee, "get_evi_at", lambda lat, *a, **kw: release.wait(4) if lat == 36 else 0.3)
    monkeypatch.setattr(ornl, "get_evi_at_ornl", lambda *a, **kw: _response(503).raise_for_status())
    monkeypatch.setattr(live_kbdi, "get_kbdi_at", lambda *a: 50.)
    monkeypatch.setattr(live_elevation, "get_elevation", lambda *a: 100.)
    monkeypatch.setattr(fire_danger, "danger_sources", lambda *a: {})
    monkeypatch.setattr(mi, "_event_sources", lambda *a: {})
    weather = dict(temperature_celsius=20., wind_speed=3., humidity=40.)
    monkeypatch.setattr(mi, "_weather_sources", lambda *a: {"rtma": weather, "era5": weather})
    app = Flask(__name__)
    app.register_blueprint(mi.ml_ingest_bp)
    try:
        start = time.monotonic()
        result = app.test_client().post("/internal/ml/ingest?days=1&date=" + DAY,
                                        headers={"X-Internal-Token": "test"}).get_json()
        assert time.monotonic() - start < 2
        assert result["fetch_failed_detail"][0]["category"] == "Historical EVI unavailable: Earth Engine timeout, ORNL HTTP 503"
        assert result["quality_ok"] and result["count"] == 2 and not result["truncated"]
        assert [(r["lat"], r["acq_date"]) for r in result["rows"]] == [(37., DAY), (37., "2025-12-20")]
    finally:
        release.set()


def test_no_queued_calls_when_both_providers_stall(monkeypatch):
    release = threading.Event()
    calls = []

    def hang(*a, **kw):
        calls.append(a)
        release.wait(4)

    monkeypatch.setattr(gee, "get_evi_at", hang)
    monkeypatch.setattr(ornl, "get_evi_at_ornl", hang)
    monkeypatch.setattr(mi, "_EVI_WAIT", 0.05)
    try:
        for _ in range(2):
            with pytest.raises(mi.VegetationUnavailable, match="Earth Engine timeout, ORNL timeout"):
                mi._ingest_evi(37, -120, DAY, time.monotonic() + 2)
        with pytest.raises(mi.VegetationUnavailable, match="Earth Engine busy, ORNL busy"):
            mi._ingest_evi(37, -120, DAY, time.monotonic() + 2)
        assert len(calls) == 4
    finally:
        release.set()
