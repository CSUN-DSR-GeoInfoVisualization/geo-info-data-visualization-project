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


def test_map_new_zones_from_outline(tmp_path):
    """An unseen California zone is mapped to the tiles inside its NWS outline; other states' zones are ignored."""
    import json
    from data.history_daily import map_new_zones, zone_tiles
    d = str(tmp_path)
    sq = {"type": "Polygon", "coordinates": [[[-118.9, 33.95], [-118.65, 33.95], [-118.65, 34.15], [-118.9, 34.15], [-118.9, 33.95]]]}
    calls = []
    get = lambda z: calls.append(z) or {"geometry": sq}
    map_new_zones(d, ["CAZ362", "NVZ423"], tiles=["34.0,-118.8", "34.1,-118.7", "36.0,-119.0"], get=get)
    assert calls == ["CAZ362"]
    assert zone_tiles(d)["CAZ362"] == {"34.0,-118.8", "34.1,-118.7"}
    map_new_zones(d, ["CAZ362"], tiles=[], get=get)  # already mapped: no second request
    assert calls == ["CAZ362"]


def test_thin_zone_uses_overlapping_tiles(tmp_path):
    """A coastal strip with no tile centre inside maps to the tiles its outline overlaps."""
    from data.history_daily import map_new_zones, zone_tiles
    strip = {"type": "Polygon", "coordinates": [[[-118.84, 34.02], [-118.76, 34.02], [-118.76, 34.04], [-118.84, 34.04], [-118.84, 34.02]]]}
    map_new_zones(str(tmp_path), ["CAZ362"], tiles=["34.0,-118.8", "34.2,-118.8"], get=lambda z: {"geometry": strip})
    assert zone_tiles(str(tmp_path))["CAZ362"] == {"34.0,-118.8"}
