"""Exercise publication lag, restart and reporting paths with local data only."""
import datetime as dt
import logging
from types import SimpleNamespace

import pytest

from data import live_evi_gee as evi, live_kbdi as kbdi, prewarm_timing
from ml import live_features
from models import FeatureCacheEvi, db
from routes import research, ml_ingest
from services import failure_digest, job_timers


def test_publication_lag_does_not_relabel_image_or_repeat_read(monkeypatch):
    day = dt.date.today() - dt.timedelta(days=39)
    calls = []
    monkeypatch.setattr(evi, "_evi_composite", lambda *a, **kw: calls.append(kw) or (.27, day))
    assert evi.get_evi_live(36, -120) == evi.get_evi_live(36, -120) == .27
    row = FeatureCacheEvi.query.one()
    assert row.composite_date == day and len(calls) == 1
    row.fetched_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)
    db.session.commit()
    assert evi.get_evi_live(36, -120) == evi.get_evi_live(36, -120) == .27
    assert row.composite_date == day and len(calls) == 2
    # A historical request never reads a more recent live result.
    evi.get_evi_at(36, -120, "2024-04-01")
    assert calls == [{"newest_valid": True}, {"newest_valid": True}, {"product": "MOD13Q1"}]


@pytest.mark.parametrize("age", [65, -1])
def test_recent_check_never_extends_collection_window(monkeypatch, age):
    now = dt.datetime.now(dt.timezone.utc)
    day = dt.date.today() - dt.timedelta(days=age)
    db.session.add(FeatureCacheEvi(tile_lat=36, tile_lon=-120, fetched_at=now,
                                   source="gee_mod13q1", composite_date=day, evi=.1))
    db.session.commit()
    monkeypatch.setattr(evi, "_evi_composite", lambda *a, **kw: (.38, dt.date.today()))
    assert evi.get_evi_live(36, -120) == .38


def test_partial_warmup_persists_cursor_and_wraps_on_next_pass(client, monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    points = [(35, -120), (36, -120), (37, -120)]
    monkeypatch.setattr(live_features, "land_tiles", lambda: points)
    monkeypatch.setattr(research, "_PREWARM_BATCH", 1)
    clock = [0]
    monkeypatch.setattr(research, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    visits = []

    def feature(lat, lon, key):
        if key == "evi":
            visits.append(lat)
            if len(visits) == 1:
                clock[0] += research._PREWARM_SECONDS
            return prewarm_timing.measured("ee_evi", lambda: .31)
        return 1

    monkeypatch.setattr(research, "get_feature", feature)

    def run():
        return client.post("/api/research/admin/prewarm-tiles", headers={"X-Internal-Token": "test"}).get_json()

    first = run()
    assert first["timed_out"] and first["wrote"] == first["next"] == 1
    assert first["timings"]["ee_evi"]["calls"] == 1
    db.session.remove()
    second = run()
    assert second["start"] == 1 and second["next"] == 0 and not second["timed_out"]
    assert second["wrote"] == 3 and visits == [35, 36, 37, 35]


@pytest.mark.parametrize("reason", ["timed_out", "power_paused"])
def test_partial_http_success_visible_in_health(app, monkeypatch, reason):
    report = {reason: True, "wrote": 1350, "total": 4142}
    reply = SimpleNamespace(status_code=200, get_json=lambda: report)
    monkeypatch.setattr(app, "test_client", lambda: SimpleNamespace(open=lambda *a, **kw: reply))
    monkeypatch.setattr(job_timers, "LAST", {})
    job_timers._run(app, "prewarm", [("POST", "/api/research/admin/prewarm-tiles")], "test")
    assert job_timers.LAST["prewarm"]["ok"] is False
    assert job_timers.LAST["prewarm"]["tiles"] == report


def test_retrieval_report_requires_success(monkeypatch, caplog):
    monkeypatch.setattr(kbdi, "_fetch_30day_weather", lambda *a: 1 / 0)
    monkeypatch.setattr(kbdi, "_spinup_open_meteo", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        kbdi.get_kbdi_with_source(36, -120)
    assert "archive also failed" in caplog.text and "recovered via" not in caplog.text
    monkeypatch.setattr(kbdi, "_spinup_open_meteo", lambda *a: [(80, 0)] * 30)
    monkeypatch.setattr(kbdi, "_r_for", lambda *a: 20.)
    calls = []
    token = prewarm_timing.samples.set(calls)
    try:
        assert kbdi.get_kbdi_with_source(36, -120)[1] == "open_meteo"
    finally:
        prewarm_timing.samples.reset(token)
    assert [c[0] for c in calls] == ["power_window", "open_meteo_archive"]
    assert "recovered via" in caplog.text


def test_digest_keeps_every_group_and_distinguishes_attempts(monkeypatch):
    from collections import Counter
    for field in ("_counts", "_samples", "_log", "_log_samples"):
        monkeypatch.setattr(failure_digest, field, Counter() if field in ("_counts", "_log") else {})
    sent = []
    monkeypatch.setattr(ml_ingest, "_send_alert_email", lambda s, b: (sent.append((s, b)), None))
    handler = failure_digest._Collector()
    for msg in ["grid backstop: slot late", "POWER failed, recovered via Open-Meteo archive",
                "evi failed, falling back to IDW", "prewarm timed out", "other api_key=private"]:
        handler.emit(logging.LogRecord("app", logging.WARNING, __file__, 1, msg, (), None))
    failure_digest.flush()
    subject, body = sent.pop()
    assert subject.startswith("5 failures") and "private" not in body
    for title in ("Failures and timeouts", "Degraded or cached inputs", "Recovery started (outcome unconfirmed)",
                  "Confirmed backup retrievals", "Other warnings"):
        assert title + " (1)" in body


def test_elevation_provider_order_and_cached_value(monkeypatch):
    from data import live_elevation as elevation

    calls = []
    for name, value in (("_fetch_usgs", None), ("_fetch_ee_3dep", None), ("_fetch_open_elevation", 100.0)):
        monkeypatch.setattr(elevation, name, lambda *a, n=name, v=value: calls.append(n) or v)
    assert prewarm_timing.samples.get() is None
    assert elevation.get_elevation(36, -120) == elevation.get_elevation(36, -120) == 100.0
    assert calls == ["_fetch_usgs", "_fetch_ee_3dep", "_fetch_open_elevation"]


def test_primary_drought_result_needs_no_fallback(monkeypatch):
    series = [(80, 0)] * 30
    monkeypatch.setattr(kbdi, "_fetch_30day_weather", lambda *a: series)
    monkeypatch.setattr(kbdi, "_spinup_open_meteo", lambda *a: pytest.fail("unexpected fallback"))
    monkeypatch.setattr(kbdi, "_r_for", lambda *a: 20.)
    expected = kbdi.kbdi_final(series, r_annual_in=20., initial_kbdi=100.)
    assert kbdi.get_kbdi_with_source(36, -120) == (expected, "nasa_power")
