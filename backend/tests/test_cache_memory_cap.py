"""2026-12-03 OOM: the in-memory endpoint cache must stay under its cap and served entries keep bytes only."""
import time


def test_served_entries_keep_bytes_only_and_memory_is_capped(app, monkeypatch):
    from services import cache
    monkeypatch.setattr(cache, "_MEM_CAP_BYTES", 3_000_000)
    monkeypatch.setattr(cache, "_save_to_db", lambda *a, **k: None)
    monkeypatch.setattr(cache, "_load_from_db", lambda *a, **k: None)
    big = {"features": ["x" * 1000] * 1000}  # ~1 MB of JSON
    for i in range(10):
        with app.test_request_context("/"):
            r = cache.serve_cached(f"cap_test_{i}", 1800, lambda: big)
            assert r.status_code == 200
    keys = [k for k in cache._mem if k.startswith("cap_test_")]
    assert all("data" not in cache._mem[k] for k in keys)                       # bytes only
    assert sum(cache._mem_size[k] for k in cache._mem) <= 3_000_000             # capped
    assert "cap_test_9" in cache._mem and "cap_test_0" not in cache._mem         # newest kept, oldest evicted
    with app.test_request_context("/"):                                          # an evicted key still serves (recomputed)
        assert cache.serve_cached("cap_test_0", 1800, lambda: big).status_code == 200


def test_get_cached_data_keeps_data(app, monkeypatch):
    from services import cache
    monkeypatch.setattr(cache, "_save_to_db", lambda *a, **k: None)
    monkeypatch.setattr(cache, "_load_from_db", lambda *a, **k: None)
    with app.app_context():
        assert cache.get_cached_data("cap_data_test", 60, lambda: {"a": 1}) == {"a": 1}
        assert cache._mem["cap_data_test"]["data"] == {"a": 1}


def test_ops_sources_status_survives_a_restart(app, monkeypatch):
    """After boot the cache holds bytes only; /api/ops/sources must still read each layer's last status."""
    import json
    from services import cache
    body = json.dumps({"status": "ok", "fetched_at": "2026-12-04T06:00:00Z", "features": []}).encode()
    cache._mem.pop("ops_fire_weather_alerts", None)
    cache._remember("ops_fire_weather_alerts", {"body": body, "body_br": None, "etag": '"x"', "content_type": "application/json",
                                                 "expires": 9e12, "meta": cache._status_meta(body)})
    with app.test_client() as c:
        by = {x["layer"]: x["status"] for x in c.get("/api/ops/sources").get_json()["features"]}
    assert by["fire-weather-alerts"] == "ok"


def test_public_cached_responses_opt_in_to_the_edge_cache(app, monkeypatch):
    from services import cache
    monkeypatch.setattr(cache, "_save_to_db", lambda *a, **k: None)
    monkeypatch.setattr(cache, "_load_from_db", lambda *a, **k: None)
    with app.test_request_context("/", headers={"Accept-Encoding": "br"}):
        r = cache.serve_cached("edge_test_pub", 60, lambda: {"a": 1}, cache_control="public, max-age=300")
        assert r.headers["Netlify-CDN-Cache-Control"] == "public, durable, max-age=300" and r.headers["Vary"] == "Accept-Encoding"
    with app.test_request_context("/"):
        r = cache.serve_cached("edge_test_priv", 60, lambda: {"a": 1}, cache_control="private, no-store")
        assert "Netlify-CDN-Cache-Control" not in r.headers  # private data never goes to the CDN


def test_every_response_keys_the_edge_cache_on_origin(app):
    # flask-cors echoes Origin; Netlify's edge must key on it or one site's CORS header is served to another
    with app.test_client() as c:
        r = c.get("/health", headers={"Origin": "https://idocohen.dev"})
    assert r.headers["Netlify-Vary"] == "query,header=Origin"
    assert r.headers["Access-Control-Allow-Origin"] == "https://idocohen.dev"
