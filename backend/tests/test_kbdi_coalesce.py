"""KBDI (triage 2026-12-16): parallel grid workers asked NASA POWER for the same 0.25° cell at once. One fetch per
cell; every caller gets the same value."""
import threading
import time

import data.live_kbdi as K
from data.live_kbdi_cached import get_kbdi_cached


def test_concurrent_tiles_in_one_cell_fetch_once(app, monkeypatch):
    calls = []

    def slow_power(lat, lon):
        calls.append((lat, lon))
        time.sleep(0.2)
        return 123.0, "nasa_power"
    monkeypatch.setattr(K, "get_kbdi_with_source", slow_power)
    out = []

    def worker(lat, lon):
        with app.app_context():
            out.append(get_kbdi_cached(lat, lon))
    # six 0.1° grid tiles that all round to the 34.25, -118.25 cell
    ts = [threading.Thread(target=worker, args=(34.2 + 0.05 * (i % 2), -118.3 + 0.05 * (i // 2))) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == [123.0] * 6
    assert len(calls) == 1


def test_rate_limit_waits_only_between_attempts(monkeypatch):
    import pytest
    from types import SimpleNamespace

    calls, waits = [], []

    def limited(*args, **kwargs):
        calls.append(kwargs["params"])
        return SimpleNamespace(status_code=429)

    monkeypatch.setattr(K.requests, "get", limited)
    monkeypatch.setattr(K.time, "sleep", waits.append)
    with pytest.raises(RuntimeError, match="429 rate limited"):
        K._fetch_30day_weather(37.25, -122.5)
    assert len(calls) == 3 and calls[0] == calls[1] == calls[2]
    assert waits == [5, 10]


def test_prewarm_workers_share_power_schedule_without_pacing_live_requests(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    clock = [100.]
    calls = []
    barrier = threading.Barrier(2)
    days = {str(i): 1 for i in range(30)}
    payload = {"properties": {"parameter": {"T2M_MAX": days, "PRECTOTCORR": days}}}

    def get(*args, **kwargs):
        calls.append(clock[0])
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: payload)

    def fetch():
        barrier.wait(timeout=5)
        return K._fetch_30day_weather(37, -122)

    monkeypatch.setattr(K.requests, "get", get)
    monkeypatch.setattr(K, "time", SimpleNamespace(monotonic=lambda: clock[0],
                                                  sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    with ThreadPoolExecutor(max_workers=2, initializer=K.prewarm_initializer()) as pool:
        a, b = pool.submit(fetch), pool.submit(fetch)
        assert a.result() == b.result() == K._fetch_30day_weather(37, -122)
    assert calls == [100, 104, 104]
