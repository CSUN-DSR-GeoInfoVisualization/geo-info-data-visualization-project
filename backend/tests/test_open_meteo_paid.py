"""Open-Meteo paid mode (dummy key): customer hosts, monthly allowance, persistence, backfill ledger."""
import datetime as dt
import json
import logging
import subprocess
import sys
from unittest import mock

import pytest

from data import open_meteo as om

P = {"latitude": 1, "daily": "x"}  # weight 1


@pytest.fixture(autouse=True)
def paid(monkeypatch):
    monkeypatch.setenv("OPEN_METEO_API_KEY", "dummy-test-key")
    monkeypatch.delenv("OM_LEDGER", raising=False)
    om._budget.update(day=None, used=0.0, exhausted=None, by={}, warned=[])
    om._month.update(month=None, used=0.0, by={}, warned=[])
    yield
    om._month.update(month=None, used=0.0, by={}, warned=[])


def _month():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")


@pytest.mark.parametrize("free,customer", [
    ("https://api.open-meteo.com/v1/forecast", "https://customer-api.open-meteo.com/v1/forecast"),
    ("https://api.open-meteo.com/v1/elevation", "https://customer-api.open-meteo.com/v1/elevation"),
    ("https://archive-api.open-meteo.com/v1/archive", "https://customer-archive-api.open-meteo.com/v1/archive"),
    ("https://historical-forecast-api.open-meteo.com/v1/forecast",
     "https://customer-historical-forecast-api.open-meteo.com/v1/forecast"),
    ("https://previous-runs-api.open-meteo.com/v1/forecast", "https://customer-previous-runs-api.open-meteo.com/v1/forecast"),
    ("https://customer-api.open-meteo.com/v1/forecast", "https://customer-api.open-meteo.com/v1/forecast"),
])
def test_prepare_routes_every_host_to_customer(free, customer):
    url, params = om.prepare(free, {"a": 1})
    assert url == customer and params == {"a": 1, "apikey": "dummy-test-key"}


def test_prepare_without_key_is_untouched_and_uncharged(monkeypatch):
    monkeypatch.delenv("OPEN_METEO_API_KEY")
    assert om.prepare("https://api.open-meteo.com/v1/forecast", {"a": 1}, "ingest") == \
        ("https://api.open-meteo.com/v1/forecast", {"a": 1})
    assert om.snapshot()["used"] == 0 and om.snapshot()["mode"] == "free"


def test_paid_calls_are_counted_not_free(caplog):
    om.charge(P, "live")
    om.prepare("https://api.open-meteo.com/v1/forecast", P, "ingest")  # sites without charge() count via prepare
    s = om.snapshot()
    assert s["mode"] == "paid" and s["used"] == 2 and s["month"] == _month() and s["month_used"] == 2
    assert s["month_by"] == {"live": 1, "ingest": 1}


def test_paid_priority_ceilings_and_warnings(caplog):
    om._month.update(month=_month(), used=om.PAID_MONTHLY * 0.6 - 0.5)
    with pytest.raises(om.RateLimited):
        om.charge(P, "fallback")  # fallback stops at 60%
    om.charge(P, "ingest")
    om._month["used"] = om.PAID_MONTHLY * 0.9 - 0.5
    with caplog.at_level(logging.WARNING, logger="data.open_meteo"):
        om.charge(P, "live")
    assert any("90%" in r.message for r in caplog.records) and any("70%" in r.message for r in caplog.records)
    with pytest.raises(om.RateLimited):
        om.charge(P, "grid")  # grid stops at 90%
    om._month["used"] = om.PAID_MONTHLY - 0.5
    with pytest.raises(om.RateLimited):
        om.charge(P, "live")  # live stops at 100%


def test_paid_monthly_is_env_overridable():
    # a fresh interpreter: reloading the module here would leave other modules holding an old RateLimited class
    out = subprocess.run([sys.executable, "-c", "from data import open_meteo as om; print(om.PAID_MONTHLY)"],
                         capture_output=True, text=True, env={"OM_PAID_MONTHLY": "10", "PATH": "/usr/bin:/bin"},
                         cwd=str(__import__("pathlib").Path(om.__file__).parents[1]))
    assert out.stdout.strip() == "10", out.stderr


def test_month_survives_restart_and_new_month_resets():
    om.charge(P, "grid")
    saved = json.loads(json.dumps(om.snapshot()))  # what failure_digest writes to the DB
    om._month.update(month=None, used=0.0, by={}, warned=[])
    om.restore(saved)
    assert om.snapshot()["month_used"] == 1 and om.snapshot()["month_by"] == {"grid": 1}
    om._month.update(month=None, used=0.0, by={}, warned=[])
    om.restore(dict(saved, month="2000-01", month_used=999))
    assert om.snapshot()["month_used"] == 0


def test_archive_with_key_uses_customer_host_and_counts():
    resp = mock.Mock(status_code=200)
    with mock.patch("data.open_meteo.requests.get", return_value=resp) as g:
        om.archive(P)
    assert g.call_args.args[0] == "https://customer-archive-api.open-meteo.com/v1/archive"
    assert g.call_args.kwargs["params"]["apikey"] == "dummy-test-key"
    assert om.snapshot()["month_used"] == 1


def test_backfill_ledger_counts_refuses_and_summarizes(tmp_path, monkeypatch):
    led = tmp_path / "om_ledger.jsonl"
    monkeypatch.setenv("OM_LEDGER", str(led))
    monkeypatch.setenv("OM_MONTHLY_CAP", "3")
    monkeypatch.setenv("OM_JOB", "morning_eval")
    om.charge(P, "ingest")
    om.charge({"latitude": "1,2", "daily": "x"}, "ingest")
    with pytest.raises(om.RateLimited, match="ledger cap"):
        om.charge(P, "ingest")
    rows = [json.loads(x) for x in led.read_text().splitlines()]
    assert [r["w"] for r in rows] == [1, 2] and rows[0]["job"] == "morning_eval"
    assert om.snapshot()["month_used"] == 0  # the ledger, not the server allowance, governs the backfill machine
    s = om.ledger_summary(str(led))[_month()]
    assert s["total"] == 3 and s["by_job"] == {"morning_eval": 3}
    out = subprocess.run([sys.executable, "-m", "data.open_meteo", "--ledger-summary"], capture_output=True, text=True,
                         env={"OM_LEDGER": str(led), "OM_MONTHLY_CAP": "3", "PATH": "/usr/bin:/bin"},
                         cwd=str(__import__("pathlib").Path(om.__file__).parents[1]))
    assert f"{_month()}: 3 of 3 (100.0%)" in out.stdout, out.stderr


def test_ledger_is_shared_between_processes(tmp_path, monkeypatch):
    led = tmp_path / "l.jsonl"
    monkeypatch.setenv("OM_LEDGER", str(led))
    code = "from data import open_meteo as om\nfor _ in range(50): om.charge({'latitude': 1, 'daily': 'x'}, 'ingest')"
    env = {"OM_LEDGER": str(led), "OPEN_METEO_API_KEY": "dummy", "PATH": "/usr/bin:/bin"}
    cwd = str(__import__("pathlib").Path(om.__file__).parents[1])
    procs = [subprocess.Popen([sys.executable, "-c", code], env=env, cwd=cwd) for _ in range(4)]
    assert all(p.wait() == 0 for p in procs)
    assert len(led.read_text().splitlines()) == 200
    assert json.loads((tmp_path / "l.jsonl.month").read_text())[_month()] == 200  # no lost updates under the lock
