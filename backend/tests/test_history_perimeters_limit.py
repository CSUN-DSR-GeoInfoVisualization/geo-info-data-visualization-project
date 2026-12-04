"""2026-12-03 OOM: uncached perimeter years must compute at most two at a time."""
import threading
import time


def test_perimeter_computes_run_at_most_two_at_a_time(app, monkeypatch):
    from routes import history
    live, peak, lock = [0], [0], threading.Lock()

    class FakeResp:
        def raise_for_status(self): pass
        def json(self): return {"type": "FeatureCollection", "features": []}

    def fake_get(*a, **k):
        with lock:
            live[0] += 1; peak[0] = max(peak[0], live[0])
        time.sleep(0.2)
        with lock:
            live[0] -= 1
        return FakeResp()

    monkeypatch.setattr(history.http_requests, "get", fake_get)
    monkeypatch.setattr("services.cache.serve_cached", lambda cache_key, ttl_seconds, compute_fn, **k: compute_fn(), raising=False)
    threads = []
    for y in range(1990, 2000):
        def hit(y=y):
            with app.test_request_context(f"/api/history/perimeters?year={y}"):
                history.history_perimeters()
        threads.append(threading.Thread(target=hit))
    [t.start() for t in threads]; [t.join() for t in threads]
    assert peak[0] <= 2, peak[0]
