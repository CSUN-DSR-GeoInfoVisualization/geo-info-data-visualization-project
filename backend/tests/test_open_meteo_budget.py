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
