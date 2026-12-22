"""Station truth (2026-12-17): a FEMS (RAWS) outage threw away the day's IEM stations too. They are kept now."""
import pytest

import ml.station_daily as sd


def _row(net):
    return {"network": net, "station": "X", "qc_flags": ""}


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(sd.time, "sleep", lambda s: None)
    monkeypatch.setattr(sd, "qc_daily", lambda rows: None)
    monkeypatch.setattr(sd, "iem_network", lambda net, day: [_row(net)])


def test_fems_down_keeps_iem_rows(monkeypatch, no_sleep, capsys):
    def down(day):
        raise RuntimeError("https://fems... failed after 6 tries: HTTP 504")
    monkeypatch.setattr(sd, "fems_raws", down)
    rows, counts = sd.collect("2026-12-16", ("CA_ASOS", "RAWS"))
    assert [r["network"] for r in rows] == ["CA_ASOS"] and counts["RAWS"] == 0
    assert "::warning::RAWS (FEMS) unavailable" in capsys.readouterr().out


def test_fems_up_unchanged(monkeypatch, no_sleep):
    monkeypatch.setattr(sd, "fems_raws", lambda day: [_row("RAWS"), _row("RAWS")])
    rows, counts = sd.collect("2026-12-16", ("CA_ASOS", "RAWS"))
    assert counts == {"CA_ASOS": 1, "RAWS": 2, "values_blanked_by_qc": 0}


@pytest.mark.parametrize("day,hours", [("2026-12-16", 24), ("2026-03-08", 23), ("2026-11-01", 25)])
def test_fems_excludes_next_pacific_midnight(day, hours, monkeypatch, no_sleep):
    from datetime import datetime, timedelta

    def hourly(url, params):
        start = datetime.fromisoformat(params["startDate"])
        assert datetime.fromisoformat(params["endDate"]) - start == timedelta(hours=hours)
        return "StationId,DateTime,Precipitation(in)\n" + "".join(
            f"40101,{start + timedelta(hours=i):%Y-%m-%dT%H:%M:%SZ},{int(i == hours)}\n"
            for i in range(hours + 1)
        )

    monkeypatch.setattr(sd, "_get", hourly)
    result, = sd.fems_raws(day, batch=1000)
    assert result["n_obs"] == hours
    assert result["precip_mm"] == 0
