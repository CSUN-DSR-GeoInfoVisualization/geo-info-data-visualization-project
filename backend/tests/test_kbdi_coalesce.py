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
        return 123.0
    monkeypatch.setattr(K, "get_kbdi", slow_power)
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
