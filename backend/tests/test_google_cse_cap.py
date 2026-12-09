"""Owner 2026-12-09: Google Custom Search capped at the free tier (100/day), never above 10,000/day."""
import pytest
from services.fire_news import web_discovery as W


def test_cap_never_above_google_daily_max():
    assert W.GOOGLE_CSE_DAILY_CAP <= 10_000


def test_reserve_stops_at_cap_and_counts_only_sent(app, monkeypatch):
    monkeypatch.setattr(W, "GOOGLE_CSE_DAILY_CAP", 3)
    with app.app_context():
        assert [W._reserve_cse_call() for _ in range(5)] == [True, True, True, False, False]
        from models import GoogleCseUsage
        assert [r.n for r in GoogleCseUsage.query.all()] == [3]  # refused requests are not counted


def test_no_http_request_past_cap(app, monkeypatch):
    monkeypatch.setattr(W, "GOOGLE_CSE_DAILY_CAP", 0)
    monkeypatch.setattr(W.requests, "get", lambda *a, **k: pytest.fail("request sent past the cap"))
    with app.app_context(), pytest.raises(RuntimeError, match="cap"):
        W._fetch_google_cse_page("q", "k", "cx")


def test_fails_closed_when_count_fails(app, monkeypatch):
    from models import db
    with app.app_context():
        monkeypatch.setattr(type(db.engine), "begin", lambda self: (_ for _ in ()).throw(RuntimeError("db down")))
        assert W._reserve_cse_call() is False


def test_refresh_spaced_and_empty_result_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(W, "_collect_fallback_raw", lambda: calls.append(1) or [])
    monkeypatch.setattr(W, "_fallback_cache", {"expires": 0.0, "articles": []})
    W.get_fallback_articles_cached(); W.get_fallback_articles_cached()
    assert calls == [1] and W._fallback_cache["expires"] - W.time.time() > W.FALLBACK_MIN_REFRESH_S - 5
