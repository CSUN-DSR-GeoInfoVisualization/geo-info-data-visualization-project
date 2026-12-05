"""West pilot 2026-12-04: the generalised land check used to draw random comparison spots in other states."""


def test_on_state_land_known_points():
    from ml.geo_checks import on_state_land
    assert on_state_land(45.52, -122.68, ["OR", "NV"])      # Portland, OR
    assert on_state_land(39.53, -119.81, ["OR", "NV"])      # Reno, NV
    assert not on_state_land(38.58, -121.49, ["OR", "NV"])  # Sacramento, CA: not in the pilot states
    assert not on_state_land(44.0, -126.0, ["OR", "NV"])    # Pacific Ocean
    assert on_state_land(38.58, -121.49, ["CA"])


def test_quality_gate_region_box():
    """The quality gate rejects points outside California by default and accepts the pilot region's box when given."""
    from routes.ml_ingest import _row_quality_issue
    row = {"lat": 45.0, "lon": -119.0}  # eastern Oregon
    assert "outside CA bbox" in _row_quality_issue(row)
    assert "outside" not in (_row_quality_issue(row, (-125.0, 34.5, -114.0, 46.8)) or "")
