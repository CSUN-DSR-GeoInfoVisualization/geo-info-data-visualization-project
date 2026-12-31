import csv
import datetime as dt
import sys

import pytest

from ml import iem_gate, station_truth as truth
from ml.station_truth import daily


def _rows(day, temps, rh=50.0, wind=4.0):
    return [{"valid": f"{day} {h:02d}:53", "tmpf": str(t), "relh": str(rh), "sknt": str(wind)}
            for h, t in enumerate(temps)]


def test_daily_means_spike_and_flatline():
    temps = [50 + (h % 5) for h in range(24)]
    temps[10] = 120  # one-reading spike: dropped, not averaged in
    d = daily(_rows("2020-07-01", temps))["2020-07-01"]
    assert d["qc_dropped"] == 1 and d["n_temp"] == 23
    assert abs(d["temperature_celsius"] - ((sum(temps) - 120) / 23 - 32) / 1.8) < 1e-3
    assert d["humidity"] == ""              # constant all day: stuck sensor
    assert d["wind_speed"] == round(4 * 0.5144, 3)  # constant wind is allowed (calm is real)


def test_daily_needs_enough_readings():
    d = daily(_rows("2020-07-01", [60.0 + h for h in range(10)]))["2020-07-01"]
    assert d["temperature_celsius"] == "" and d["n_temp"] == 10


def test_iem_stop_mid_refresh_switches_once_without_overwriting(tmp_path, monkeypatch):
    import csv
    import datetime as dt
    import sys
    from ml import ghcnh, iem_gate, station_truth as truth

    year = str(dt.date.today().year)
    day = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    out = tmp_path / "weather.csv"
    with out.open("w") as f:
        writer = csv.DictWriter(f, truth.COLS)
        writer.writeheader()
        writer.writerow(dict(station="B", date=day, n_temp=19))
    stations = [dict(station=k, lat=35, lon=-120, elevation=1, county="", wfo="", begin=year, end=year)
                for k in "ABC"]
    calls = []

    def fetch(sid, *args):
        calls.append(sid)
        if sid == "B":
            raise SystemExit("IEM gate: IEM answered 429")
        return _rows(day, [60] * 24)

    monkeypatch.setattr(sys, "argv", ["truth", "--refresh", "--start", year, "--out", str(out)])
    monkeypatch.setattr(truth, "stations", lambda: stations)
    monkeypatch.setattr(truth, "fetch_year", fetch)
    monkeypatch.setattr(iem_gate, "stopped", lambda: ("until", "429") if "B" in calls else None)
    monkeypatch.setattr(ghcnh, "rows", lambda sid, *_: _rows(day, [55] * 24) + _rows("2000-01-02", [55] * 12))
    truth.main()
    assert calls == ["A", "B"]
    with out.open() as f:
        assert [(r["station"], r["n_temp"]) for r in csv.DictReader(f)] == [("B", "19"), ("A", "24"), ("C", "24")]


def test_unrelated_exit_and_historical_fetch_still_stop(monkeypatch):
    import pytest
    from ml import iem_gate, station_truth as truth

    monkeypatch.setattr(iem_gate, "stopped", lambda: ("until", "429"))
    for message, refresh in [("other exit", True), ("IEM gate: stopped", False)]:
        with pytest.raises(SystemExit, match=message):
            truth._refresh_stop(SystemExit(message), refresh)


@pytest.mark.parametrize("torn", [b"\0" * 73, b"B,2026-12-2", b"B,2026-12-2\0\0\0"])
def test_refresh_survives_a_tail_torn_by_a_hard_shutdown(tmp_path, monkeypatch, torn):
    year = str(dt.date.today().year)
    day = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    out = tmp_path / "weather.csv"
    good = (",".join(truth.COLS) + "\r\n" + f"A,{day}" + "," * (len(truth.COLS) - 2) + "\r\n").encode()
    out.write_bytes(good + torn)
    monkeypatch.setattr(sys, "argv", ["truth", "--refresh", "--start", year, "--out", str(out)])
    monkeypatch.setattr(truth, "stations", lambda: [
        dict(station=k, lat=35, lon=-120, elevation=1, county="", wfo="", begin=year, end=year) for k in "AB"])
    monkeypatch.setattr(truth, "fetch_year", lambda *_: _rows(day, [60] * 24))
    monkeypatch.setattr(iem_gate, "stopped", lambda: None)
    truth.main()
    assert out.read_bytes().startswith(good)
    with out.open(newline="") as f:
        assert [(r["station"], r["date"]) for r in csv.DictReader(f)] == [("A", day), ("B", day)]
