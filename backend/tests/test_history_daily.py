"""Daily History job (2026-12-04): Red Flag merge by zone, and the no-shrink gate."""
import json
import os
import subprocess


def test_merge_events_maps_zones_updates_and_reports(tmp_path):
    from data.history_daily import merge_events, zone_tiles
    d = str(tmp_path)
    json.dump([{"issue": "2025-07-01T12:00:00Z", "expire": "2025-07-02T03:00:00Z", "ugc": "CAZ211"}], open(f"{d}/38.5,-121.5.json", "w"))
    json.dump([{"issue": "2025-08-01T12:00:00Z", "expire": "2025-08-02T03:00:00Z", "ugc": "CAZ211"}], open(f"{d}/38.6,-121.5.json", "w"))
    json.dump([], open(f"{d}/34.0,-118.0.json", "w"))
    zt = zone_tiles(d)
    assert zt == {"CAZ211": {"38.5,-121.5", "38.6,-121.5"}}
    new = [{"issue": "2026-11-07T10:00:00Z", "expire": "2026-11-08T02:00:00Z", "ugc": "CAZ211"},
           {"issue": "2026-11-07T10:00:00Z", "expire": "2026-11-08T02:00:00Z", "ugc": "CAZ999"}]
    changed, unmapped = merge_events(d, new, zt)
    assert changed == 2 and unmapped == ["CAZ999"]
    # same warning again with a later expiry: updated in place, not duplicated
    changed, _ = merge_events(d, [{"issue": "2026-11-07T10:00:00Z", "expire": "2026-11-09T02:00:00Z", "ugc": "CAZ211"}], zt)
    ev = json.load(open(f"{d}/38.5,-121.5.json"))
    assert changed == 2 and len(ev) == 2 and ev[-1]["expire"] == "2026-11-09T02:00:00Z"
    assert json.load(open(f"{d}/34.0,-118.0.json")) == []


def test_shrink_gate(tmp_path):
    from data.history_daily import shrink_gate
    r = str(tmp_path); git = lambda *a: subprocess.run(["git", "-C", r, *a], check=True, capture_output=True)
    git("init", "-q"); os.makedirs(f"{r}/frontend/public/history-data")
    for n in ("a.json", "b.json"):
        open(f"{r}/frontend/public/history-data/{n}", "w").write("x" * 1000)
    git("add", "."); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
    open(f"{r}/frontend/public/history-data/a.json", "w").write("x" * 1200)  # grew: fine
    open(f"{r}/frontend/public/history-data/b.json", "w").write("x" * 100)   # shrank: blocked
    open(f"{r}/frontend/public/history-data/c.json", "w").write("x")         # new: fine
    bad = shrink_gate(r)
    assert len(bad) == 1 and bad[0].startswith("frontend/public/history-data/b.json")
