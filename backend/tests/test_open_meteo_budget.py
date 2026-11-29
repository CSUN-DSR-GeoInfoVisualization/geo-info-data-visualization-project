import pytest

from data import open_meteo as om


@pytest.fixture(autouse=True)
def fresh_budget(monkeypatch):
    monkeypatch.delenv("OPEN_METEO_API_KEY", raising=False)
    om._budget.update(day=None, used=0.0, exhausted=None)


def test_weight_matches_open_meteo_rules():
    assert om.weight({"latitude": "1,2", "daily": "a,b", "start_date": "2026-01-01", "end_date": "2026-01-11"}) == 2
    assert round(om.weight({"latitude": 1, "daily": "a,b,c,d,e", "start_date": "2026-01-01", "end_date": "2026-03-31"}), 1) == 6.4


def test_fallbacks_stop_before_the_live_map():
    om._budget.update(day=__import__("datetime").datetime.now(__import__("datetime").timezone.utc).date(), used=6000)
    with pytest.raises(om.RateLimited):
        om.charge({"latitude": 1, "daily": "x"}, "fallback")
    om.charge({"latitude": 1, "daily": "x"}, "live")  # live still allowed


def test_daily_limit_reply_stops_every_caller():
    class R:
        status_code, text = 429, '{"reason":"Daily API request limit exceeded. Please try again tomorrow."}'
    with pytest.raises(om.RateLimited):
        om.note(R())
    with pytest.raises(om.RateLimited):
        om.charge({"latitude": 1, "daily": "x"}, "live")


def test_paid_key_skips_the_budget(monkeypatch):
    monkeypatch.setenv("OPEN_METEO_API_KEY", "x")
    om._budget.update(exhausted=__import__("datetime").datetime.now(__import__("datetime").timezone.utc).date())
    om.charge({"latitude": 1, "daily": "x"}, "live")


def test_budget_survives_a_redeploy_and_warns_at_70_percent(caplog):
    import datetime as dt
    import logging
    today = str(dt.datetime.now(dt.timezone.utc).date())
    om.restore({"day": today, "used": 6990, "by": {"grid": 6990}})
    assert om.snapshot()["used"] == 6990  # a fresh process continues the day's count
    with caplog.at_level(logging.WARNING, logger="data.open_meteo"):
        om.charge({"latitude": "1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20", "daily": "x"}, "live")
    assert any("70%" in r.getMessage() for r in caplog.records)
    om.restore({"day": "2000-01-01", "used": 9999})  # a stale day is ignored
    assert om.snapshot()["used"] > 6990
