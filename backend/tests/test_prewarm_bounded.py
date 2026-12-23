"""Tile prewarm (triage 2026-12-16): it stopped at ~318 of 4,122 tiles every day under a 70 s cap sized for a request
timeout it no longer has, with 24 parallel Earth Engine calls. It must finish the grid with a bounded pool."""
from collections import Counter
import threading
import time

import routes.research as R

TOKEN = "test-token"


def test_prewarm_finishes_all_tiles_with_bounded_concurrency(client, monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", TOKEN)
    lock, live, peak = threading.Lock(), [0], [0]
    evi_live, evi_peak = [0], [0]
    visits = Counter()

    def slow_feature(lat, lon, key):
        with lock:
            visits[lat, lon, key] += 1
            live[0] += 1
            if key == "evi":
                evi_live[0] += 1
                evi_peak[0] = max(evi_peak[0], evi_live[0])
            peak[0] = max(peak[0], live[0])
        time.sleep(0.0005)
        with lock:
            live[0] -= 1
            if key == "evi":
                evi_live[0] -= 1
        return 1.0
    monkeypatch.setattr(R, "get_feature", slow_feature)
    r = client.post("/api/research/admin/prewarm-tiles", headers={"X-Internal-Token": TOKEN})
    d = r.get_json()
    assert r.status_code == 200 and d["total"] > 3000
    assert d["wrote"] == d["total"] and d["failed"] == 0
    from ml.live_features import land_tiles
    points = land_tiles()
    assert any(lat == 42 for lat, _ in points)
    assert visits == Counter((lat, lon, key) for lat, lon in points for key in ("elevation", "evi", "kbdi"))
    assert peak[0] <= 4
    assert evi_peak[0] == 1
