import logging
from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import requests

from data import live_kbdi as power
from services import failure_digest as digest, ops_layers as ops
from services.fire_news import topical


def test_shutdown_digest_identifies_release_and_event_range(monkeypatch):
    from routes import ml_ingest
    sent = []
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc12345" * 5)
    monkeypatch.setattr(ml_ingest, "_send_alert_email", lambda s, b: (sent.append((s, b)), None))
    for field in ("_counts", "_samples", "_log", "_log_samples"):
        monkeypatch.setattr(digest, field, Counter() if field in ("_counts", "_log") else {})
    handler = digest._Collector()
    for minute in (3, 1):
        record = logging.LogRecord("app", logging.WARNING, __file__, 1, "fetch failed", (), None)
        record.created = datetime(2026, 12, 27, 15, minute, tzinfo=timezone.utc).timestamp()
        handler.emit(record)
    digest.flush(shutdown=True)
    digest.flush()
    (subject, body), = sent
    assert "shutdown" in subject and "abc12345" in subject
    assert "2026-12-27 15:01:00" in body and "2026-12-27 15:03:00" in body
    assert "UTC" in body and "x2  WARNING" in body


def test_google_limit_pauses_other_queries(monkeypatch):
    monkeypatch.setattr(topical, "_cooldown", {})
    monkeypatch.setattr(topical, "_last_good", {"gnews:research:y": ["saved"]})

    def limited():
        raise requests.HTTPError(response=SimpleNamespace(status_code=429))

    topical._run(("gnews:research:x", limited))
    assert topical._run(("gnews:research:y", lambda: pytest.fail("sent again"))) == (["saved"], "gnews:research:y")
    assert topical._run(("crossref:x", lambda: ["ok"])) == (["ok"], None)


@pytest.mark.parametrize("code,expected", [(500, 2), (403, 1)])
def test_glm_listing_retry_is_bounded(monkeypatch, code, expected):
    calls = []

    def fail(*args, **kwargs):
        calls.append(kwargs["params"])
        raise requests.HTTPError(response=SimpleNamespace(status_code=code))

    monkeypatch.setattr(ops, "_get", fail)
    monkeypatch.setattr(ops.time, "sleep", lambda _: None)
    now = datetime.now(timezone.utc)
    with pytest.raises(requests.HTTPError):
        ops._glm_list(now, now)
    assert calls == [calls[0]] * expected


def test_power_retry_after_applies_across_background_workers(monkeypatch):
    clock = [100.]
    monkeypatch.setattr(power, "time", SimpleNamespace(monotonic=lambda: clock[0],
                        sleep=lambda n: clock.__setitem__(0, clock[0] + n)))
    monkeypatch.setattr(power, "_worker", SimpleNamespace())
    initialize = power.prewarm_initializer()
    initialize()
    calls = []

    def limited(*args, **kwargs):
        calls.append(clock[0])
        return SimpleNamespace(status_code=429, headers={"Retry-After": "12"})

    monkeypatch.setattr(power.requests, "get", limited)
    with pytest.raises(RuntimeError, match="429"):
        power._fetch_30day_weather(37, -122)
    initialize()
    power._worker.pace()
    assert calls == [100, 112, 124] and clock[0] == 136


def test_long_power_pause_stops_background_batch(monkeypatch):
    import threading
    stop = threading.Event()
    monkeypatch.setattr(power, "_worker", SimpleNamespace())
    power.prewarm_initializer(stop)()
    monkeypatch.setattr(power, "time", SimpleNamespace(monotonic=lambda: 1,
                        sleep=lambda _: pytest.fail("unbounded wait")))
    monkeypatch.setattr(power.requests, "get", lambda *a, **k: SimpleNamespace(
        status_code=429, headers={"Retry-After": "3600"}))
    with pytest.raises(RuntimeError, match="429"):
        power._fetch_30day_weather(37, -122)
    assert stop.is_set()


def test_glm_retries_same_page_and_reports_recovery(monkeypatch, caplog):
    pages = []
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    key = "GLM_s20260010000000_e.nc"

    def get(url, params, **kwargs):
        pages.append(params.get("continuation-token"))
        if len(pages) == 1:
            return SimpleNamespace(text="<NextContinuationToken>page2</NextContinuationToken>")
        if len(pages) == 2:
            raise requests.HTTPError(response=SimpleNamespace(status_code=503))
        return SimpleNamespace(text=f"<Key>{key}</Key>")

    monkeypatch.setattr(ops, "_get", get)
    monkeypatch.setattr(ops.time, "sleep", lambda _: None)
    assert ops._glm_list(now, now) == [key]
    assert pages == [None, "page2", "page2"]
    assert "GLM listing recovered" in caplog.text


def test_digest_installs_one_shutdown_flush(monkeypatch):
    hooks = []
    monkeypatch.setattr(digest, "_installed", False)
    monkeypatch.setattr(digest.atexit, "register", lambda fn, **kw: hooks.append((fn, kw)))
    monkeypatch.setattr(digest.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(logging.getLogger(), "addHandler", lambda handler: None)
    digest.install()
    digest.install()
    assert [kw for fn, kw in hooks if fn == digest.flush] == [{"shutdown": True}]


def test_power_pause_preserves_resume_point(client, monkeypatch):
    from ml import live_features
    from routes import research
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    monkeypatch.setattr(live_features, "land_tiles", lambda: [(35, -120), (36, -120)])
    monkeypatch.setattr(research, "_PREWARM_BATCH", 1)

    def feature(lat, lon, key):
        if lat == 35 and key == "kbdi":
            power._worker.pause(3600)
        return 1

    monkeypatch.setattr(research, "get_feature", feature)
    route = "/api/research/admin/prewarm-tiles"
    first = client.post(route, headers={"X-Internal-Token": "test"}).get_json()
    assert first["power_paused"] and first["next"] == 1 and not first["timed_out"]
    second = client.post(route, headers={"X-Internal-Token": "test"}).get_json()
    assert second["start"] == 1


def test_cooldown_after_restart_preserves_ranked_cache(monkeypatch):
    saved = [{"title": "retained"}]
    monkeypatch.setattr(topical, "_cache", {"research": {"items": saved, "at": 0}})
    monkeypatch.setattr(topical, "_cooldown", {"gnews": float("inf")})
    monkeypatch.setattr(topical, "_last_good", {})
    monkeypatch.setattr(topical, "_sources", lambda _: [("gnews:research:q", lambda: [])])
    monkeypatch.setattr(topical, "rank", lambda items, category: items)
    assert topical.get_topical("research", force=True) == saved
