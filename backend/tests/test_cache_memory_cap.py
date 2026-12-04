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
