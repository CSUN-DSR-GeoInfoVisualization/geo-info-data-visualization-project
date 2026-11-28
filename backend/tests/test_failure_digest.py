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
