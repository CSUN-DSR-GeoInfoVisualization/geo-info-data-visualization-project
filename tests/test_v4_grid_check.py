from datetime import datetime, timezone

import pytest

from scripts.check_v4_grid import check


VERSION = "v4.0-dev.34"


@pytest.fixture
def grid():
    now = datetime(2026, 12, 22, 1, tzinfo=timezone.utc)
    status = dict(model="v4.0", tiles=1, built_at="2026-12-21T22:26:28+00:00", v39_shadow={"v4": dict(
        version=VERSION, tiles_scored=1, tiles_served=1, lightning=dict(spc_known=1, station_known=.5),
        night_thunder=dict(stations_known=.9))})
    row = dict(model="v4.0", v4_model=VERSION, lat="35", lon="-119", built_at=status["built_at"],
               probability="0.001", v4_probability="0.001", percentile="0", v4_percentile="0",
               slope="0", southness="0", fm100="1", fm1000="1", lightning_risk="0",
               night_thunder_150="0", official_erc="1", official_bi="1", rfw_event="none")
    return now, status, row


def test_previous_evening_still_current_before_morning_slot(grid):
    now, status, row = grid
    assert check(status, VERSION, now, [row]) == []
    assert "timestamp" in check(status, VERSION, now.replace(hour=14))[0]


def test_fallback_and_missing_sources_are_visible(grid):
    now, status, row = grid
    status.update(model="v3.18", v39_shadow=None)
    issues = " ".join(check(status, VERSION, now))
    for reason in ("fallback", "Incomplete", "station_known", "spc_known", "Overnight"):
        assert reason in issues


@pytest.mark.parametrize("key,value", [("v4_probability", "nan"), ("percentile", "101"),
                                       ("v4_model", "old"), ("built_at", "old"), ("probability", "0")])
def test_export_must_match_served_values(grid, key, value):
    now, status, row = grid
    row[key] = value
    assert "1 invalid" in check(status, VERSION, now, [row])[0]


def test_duplicate_tiles_and_blank_inputs(grid):
    now, status, row = grid
    row["fm100"] = ""
    issues = check(status, VERSION, now, [row, row])
    assert "distinct tiles" in issues[0] and "fm100" in issues[1]


@pytest.mark.parametrize("value,expected", [("", 0), ("nan", 0), ("0", 1)])
def test_report_vegetation_coverage_separately_from_alerts(grid, capsys, value, expected):
    now, status, row = grid
    row.update(evi="0.17", veg_anom=value)
    assert check(status, VERSION, now, [row]) == []
    output = capsys.readouterr().out
    assert "'evi': 1" in output
    assert f"'veg_anom': {expected}" in output
