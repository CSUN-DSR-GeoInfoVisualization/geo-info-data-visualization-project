"""Light payloads for the History 3D view: simplified perimeters and the DINS summary-only response."""
import gzip
import json
import math

from flask import Flask

from data import dins_archive as da
from routes import history
from routes.history import _simplify_geometry


def _circle(n, r=0.1, cx=-120.0, cy=37.0):
    pts = [[cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)] for i in range(n)]
    return pts + [pts[0]]


def test_simplify_drops_points_but_keeps_closed_rings():
    g = _simplify_geometry({"type": "Polygon", "coordinates": [_circle(2000)]}, 0.002)
    ring = g["coordinates"][0]
    assert 4 <= len(ring) < 200 and ring[0] == ring[-1]


def test_simplify_keeps_tiny_fires_and_drops_collapsed_holes():
    tiny = _circle(50, r=0.0005)                      # ~50 m fire: would collapse below 4 points
    hole = _circle(30, r=0.0004, cx=-120.05)
    g = _simplify_geometry({"type": "MultiPolygon", "coordinates": [[_circle(500), hole], [tiny]]}, 0.002)
    assert len(g["coordinates"]) == 2                 # the tiny fire is still there
    assert len(g["coordinates"][0]) == 1              # its collapsed hole is gone
    assert len(g["coordinates"][1][0]) >= 4


def test_simplify_passes_other_geometries_through():
    pt = {"type": "Point", "coordinates": [-120, 37]}
    assert _simplify_geometry(pt, 0.002) is pt and _simplify_geometry(None, 0.002) is None


def test_dins_summary_only_has_the_tally_and_no_points(tmp_path, monkeypatch):
    monkeypatch.setattr(da, "ARCHIVE_DIR", str(tmp_path))
    with gzip.open(tmp_path / "dins_2025.json.gz", "wt") as f:
        json.dump({"type": "FeatureCollection", "year": 2025, "features": [{"type": "Feature", "properties": {}}] * 3,
                   "inspection_summary": {"X": {"name": "Eaton", "counts": {"Destroyed (>50%)": 3}}}}, f)
    history._DINS_MEMO.clear()
    app = Flask(__name__)
    app.register_blueprint(history.history_bp, url_prefix="/api/history")
    c = app.test_client()
    s = c.get("/api/history/dins?year=2025&summary=1").get_json()
    assert s["features"] == [] and s["inspection_summary"]["X"]["counts"]["Destroyed (>50%)"] == 3
    assert len(c.get("/api/history/dins?year=2025").get_json()["features"]) == 3  # full response unchanged
