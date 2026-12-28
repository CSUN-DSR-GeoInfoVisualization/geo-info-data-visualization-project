import logging

from services import failure_digest


def test_digest_groups_repeats_and_emails_once(monkeypatch):
    sent = []
    import routes.ml_ingest as ml
    monkeypatch.setattr(ml, "_send_alert_email", lambda subject, body: sent.append((subject, body)) or ("id", None))
    failure_digest.install()
    failure_digest.install()  # idempotent: a second call must not double-count
    with failure_digest._lock:
        failure_digest._counts.clear()
        failure_digest._samples.clear()
    log = logging.getLogger("data.live_weather")
    for lat in (34.1, 35.2, 36.3):
        log.warning("live wind lookup failed at %s,-118: 429 Too Many Requests", lat)
    log.error("NASA POWER fetch failed: timeout")
    log.info("not a failure")
    failure_digest.flush()
    assert len(sent) == 1
    subject, body = sent[0]
    assert subject.startswith("4 failures") and "(2 kinds)" in subject and "since the last report" in subject
    assert "x3  WARNING [data.live_weather] live wind lookup failed" in body
    assert "NASA POWER fetch failed" in body
    failure_digest.flush()
    assert len(sent) == 1  # nothing new -> no email


def test_secrets_in_urls_never_reach_the_email():
    fake_key = "0" * 32  # placeholder with the shape of a FIRMS key; not a credential
    leaked = f"GNews fetch failed: 429 Too Many Requests for url: https://gnews.io/api/v4/search?q=fire&apikey={fake_key}"
    assert fake_key not in failure_digest.redact(leaked) and "apikey=***" in failure_digest.redact(leaked)
    firms = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{fake_key}/VIIRS_NOAA20_NRT/x"
    assert fake_key not in failure_digest.redact(firms)


def test_library_retry_in_progress_is_not_a_failure(monkeypatch):
    sent = []
    import routes.ml_ingest as ml
    monkeypatch.setattr(ml, "_send_alert_email", lambda s, b: sent.append(s) or ("id", None))
    failure_digest.install()
    with failure_digest._lock:
        failure_digest._counts.clear()
    logging.getLogger("googleapiclient.http").warning("Sleeping 1.84 seconds before retry 1 of 5 for request: POST x, after 503")
    failure_digest.flush()
    assert sent == []


def test_connection_pool_full_is_not_a_failure():
    import logging
    from services import failure_digest as fd
    h = fd._Collector()
    rec = logging.LogRecord("urllib3.connectionpool", logging.WARNING, __file__, 1,
                            "Connection pool is full, discarding connection: %s. Connection pool size: %s",
                            ("earthengine.googleapis.com", 10), None)
    before = sum(fd._counts.values())
    h.emit(rec)
    assert sum(fd._counts.values()) == before


def test_failures_are_persisted_and_readable_with_the_derived_token(app, client, monkeypatch):
    import logging
    from services import failure_digest as F
    import time
    from routes.internal_alerts import log_signature
    monkeypatch.setenv("FIRMS_MAP_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setattr(F, "_app", app)
    handler = F._Collector(level=logging.WARNING)
    logging.getLogger("data.live_kbdi_cached").addHandler(handler)
    try:
        logging.getLogger("data.live_kbdi_cached").warning("KBDI cache write failed at 32.7,-116.2: duplicate key")
    finally:
        logging.getLogger("data.live_kbdi_cached").removeHandler(handler)
    F.persist()
    key = "0123456789abcdef0123456789abcdef"
    now = int(time.time())
    assert client.get("/api/internal/failure-log").status_code == 404                     # no signature
    old = now - 600                                                                        # replayed signature
    assert client.get("/api/internal/failure-log", headers={"X-Log-Ts": str(old), "X-Log-Sig": log_signature(key, old)}).status_code == 404
    assert client.get("/api/internal/failure-log", headers={"X-Log-Ts": str(now), "X-Log-Sig": log_signature("wrong", now)}).status_code == 404
    r = client.get("/api/internal/failure-log", headers={"X-Log-Ts": str(now), "X-Log-Sig": log_signature(key, now)})
    assert r.headers["Cache-Control"] == "no-store"
    items = r.get_json()["items"]
    assert r.status_code == 200 and any("KBDI cache write failed at N,N" in i["pattern"] for i in items)
    assert items[-1]["logger"] == "data.live_kbdi_cached" and items[-1]["count"] >= 1


def test_redaction_strips_credentials_before_storage():
    from services.failure_digest import redact
    out = redact("db postgresql://fire:hunter2@db.render.com/x Bearer abc.def ghi eyJhbGciOi.eyJzdWIi.sig9 "
                 "to ido@example.com key=SECRET123 /api/area/csv/0123456789abcdef0123456789abcdef/VIIRS "
                 "tok A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7")
    for leak in ("hunter2", "abc.def", "eyJhbGciOi", "ido@example.com", "SECRET123", "0123456789abcdef0123456789abcdef", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7"):
        assert leak not in out, leak


def _capture_evi_digest(monkeypatch):
    from collections import Counter
    from data import features
    from routes import ml_ingest

    sent = []
    monkeypatch.setattr(ml_ingest, "_send_alert_email", lambda s, b: (sent.append((s, b)), None))
    for field in ("_counts", "_samples", "_ranges", "_log", "_log_samples"):
        monkeypatch.setattr(failure_digest, field, Counter() if field in ("_counts", "_log") else {})
    monkeypatch.setattr(failure_digest, "_masked_tiles", set())
    monkeypatch.setattr(failure_digest, "_mask_checks", set())
    handler = failure_digest._Collector()
    monkeypatch.setattr(features.logger, "propagate", False)
    monkeypatch.setattr(features.logger, "handlers", [handler])
    return sent


def test_cached_evi_counts_tiles_and_keeps_fresh_failures(monkeypatch):
    from data import features, live_evi_gee

    sent = _capture_evi_digest(monkeypatch)

    def lookup(lat, lon):
        if lat == 35:
            raise TimeoutError("provider timeout")
        checked = "2026-12-17" if lat < 33 else "2026-12-20"
        raise live_evi_gee.NoValidEvi(f"no valid EVI at {lat},{lon} (known masked tile, checked {checked})")

    monkeypatch.setattr(live_evi_gee, "get_evi_live", lookup)
    for lat in [32.6] * 29 + [32.601, 34.1, 35]:
        assert features.get_feature(lat, -117.1, "evi") == features._idw(lat, -117.1, "evi")
    failure_digest.flush()
    subject, body = sent.pop()
    assert "31 cached EVI fallbacks" in subject
    assert "Cached EVI fallbacks (31)" in body
    assert "2 distinct tiles" in body and "2026-12-17 to 2026-12-20" in body
    assert "Fresh EVI lookup failures (1)" in body and "provider timeout" in body
    assert sum(failure_digest._log.values()) == 32

    features.get_feature(32.6, -117.1, "evi")
    failure_digest.flush(shutdown=True)
    subject, body = sent.pop()
    assert subject.startswith("1 cached EVI fallback (worker shutdown")
    assert "1 distinct tile" in body and "2026-12-20" not in body
    assert "no new provider request" in body


def test_cached_digest_matches_real_cache_and_preserves_errors(monkeypatch):
    from data import features, live_evi_gee

    sent = _capture_evi_digest(monkeypatch)
    calls = []

    def masked(*args, **kwargs):
        calls.append(1)
        raise live_evi_gee.NoValidEvi("no valid EVI")

    monkeypatch.setattr(live_evi_gee, "_evi_composite", masked)
    for _ in range(3):
        features.get_feature(32.6, -117.1, "evi")
    features.logger.error("live evi lookup failed at 32.6,-117.1: known masked tile api_key=hidden")
    failure_digest.flush()
    subject, body = sent.pop()
    assert calls == [1]
    assert "2 cached EVI fallbacks" in subject and "Fresh EVI lookup failures (1)" in body
    assert "Failures and timeouts (1)" in body and "hidden" not in body
    assert any("known masked tile" in key and n == 2 for key, n in failure_digest._log.items())


def test_testing_app_collects_without_background_delivery(app, monkeypatch):
    from types import SimpleNamespace

    hooks = []
    handlers = []
    monkeypatch.setattr(failure_digest, "_installed", False)
    monkeypatch.setattr(logging.getLogger(), "addHandler", handlers.append)
    monkeypatch.setattr(failure_digest.atexit, "register", lambda fn, **kw: hooks.append(fn))
    monkeypatch.setattr(failure_digest.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: hooks.append("thread")))
    failure_digest.install(app)
    assert len(handlers) == 1 and isinstance(handlers[0], failure_digest._Collector)
    assert hooks == []


def test_request_restarts_missing_digest_once_per_worker(monkeypatch):
    from types import SimpleNamespace
    from flask import Flask
    app = Flask(__name__)
    starts = []
    pid = [10]
    active = [True]
    monkeypatch.setattr(failure_digest, "_installed", False)
    monkeypatch.setattr(failure_digest, "_app", None)
    monkeypatch.setattr(failure_digest, "_worker", None, raising=False)
    monkeypatch.setattr(failure_digest, "os", SimpleNamespace(getpid=lambda: pid[0]))
    monkeypatch.setattr(failure_digest.atexit, "register", lambda *a, **k: None)
    monkeypatch.setattr(logging.getLogger(), "addHandler", lambda h: None)

    def thread(**kw):
        assert kw["target"] is failure_digest._loop
        def start():
            active[0] = True
            starts.append(pid[0])
        return SimpleNamespace(start=start, is_alive=lambda: active[0])

    monkeypatch.setattr(failure_digest.threading, "Thread", thread)
    failure_digest.install(app)
    with app.test_request_context():
        app.preprocess_request()
        app.preprocess_request()
        assert starts == [10]
        pid[0] = 11
        app.preprocess_request()
        app.preprocess_request()
        assert starts == [10, 11]
        active[0] = False
        app.preprocess_request()
        assert starts == [10, 11, 11]


def test_worker_start_failure_does_not_break_requests(monkeypatch, caplog):
    monkeypatch.setattr(failure_digest, "_worker", None)

    def unavailable(**kwargs):
        raise RuntimeError("unable to start thread")

    monkeypatch.setattr(failure_digest.threading, "Thread", unavailable)
    assert failure_digest._ensure_worker() is None
    assert failure_digest._worker is None and "digest worker" in caplog.text
