"""Research/Safety topical news (services/fire_news/topical.py) and the /news tabs. All network mocked."""
import logging
from datetime import datetime, timedelta, timezone

import pytest
import requests

import routes.news as news_routes
from services.fire_news import topical

NOW = datetime.now(timezone.utc)


def _rss(*items):
    body = "".join(
        f"<item><title>{t} - {src}</title><link>{u}</link><pubDate>{d.strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate>"
        f"<description>{t}</description><source url='https://x'>{src}</source></item>" for t, u, d, src in items)
    return f"<?xml version='1.0'?><rss version='2.0'><channel>{body}</channel></rss>".encode()


class _R:
    def __init__(self, content=b"", body=None, status=200):
        self.content, self._b, self.status_code = content, body, status

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


GN_RESEARCH = _rss(("Machine learning model improves wildfire ignition prediction in California", "https://n.example/ml",
                    NOW - timedelta(days=20), "Phys.org"),
                   ("Wildfire burns 200 acres near Fresno", "https://n.example/incident", NOW - timedelta(days=1), "KSEE"))
GN_SAFETY = _rss(("CAL FIRE urges California residents to create defensible space and an evacuation plan",
                  "https://n.example/ds", NOW - timedelta(days=40), "ABC7"),
                 ("Wildfire smoke health tips: N95 masks and air quality in Oregon", "https://n.example/or",
                  NOW - timedelta(days=5), "KATU"),
                 ("Wildfire smoke health tips: N95 masks and air quality in Oregon", "https://n.example/or-dup",
                  NOW - timedelta(days=5), "KATU"),
                 ("Old evacuation preparedness story for wildfire", "https://n.example/old", NOW - timedelta(days=500), "X"))
OPENALEX = {"results": [{"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/abc",
                         "title": "Deep learning for wildfire danger forecasting with fuel moisture and VIIRS",
                         "publication_date": str((NOW - timedelta(days=100)).date()),
                         "primary_location": {"source": {"display_name": "Remote Sensing"}},
                         "abstract_inverted_index": {"We": [0], "predict": [1], "wildfire": [2]}}]}


def _mock(monkeypatch, gnews=True, openalex=True):
    calls = []

    def get(url, params=None, headers=None, timeout=None, **kw):
        assert timeout and headers and "firescope" in headers["User-Agent"].lower()
        calls.append(url)
        if url == topical.GNEWS_RSS:
            if not gnews:
                raise requests.ConnectionError("down")
            return _R(GN_SAFETY if "evacuation" in params["q"] or "smoke" in params["q"] or "defensible" in params["q"]
                      else GN_RESEARCH)
        if url == topical.OPENALEX:
            if not openalex:
                raise requests.ConnectionError("down")
            return _R(body=OPENALEX)
        raise AssertionError(url)
    monkeypatch.setattr(topical.requests, "get", get)
    return calls


@pytest.fixture(autouse=True)
def _clear(monkeypatch):
    topical.clear_cache_for_tests()
    news_routes._NEWS_MEM.update(t=0.0, merged=None)
    monkeypatch.setattr(news_routes, "get_fallback_articles_cached", lambda: [])
    monkeypatch.setattr(news_routes, "get_articles_cached", lambda: [])
    yield
    topical.clear_cache_for_tests()
    news_routes._NEWS_MEM.update(t=0.0, merged=None)


def test_score_needs_wildfire_and_topic_words():
    assert topical.score("Machine learning predicts stock prices", "research") == 0  # not about wildfire
    assert topical.score("Wildfire burns 200 acres near Fresno", "research") < topical.MIN_SCORE["research"]
    assert topical.score("Machine learning wildfire ignition prediction", "research") >= topical.MIN_SCORE["research"]
    assert topical.score("Wildfire update: crews say the fire goes on", "research") == 0  # 'goes' is not GOES


def test_research_ranks_topical_items_and_drops_incidents(monkeypatch, caplog):
    _mock(monkeypatch)
    with caplog.at_level(logging.WARNING):
        items = topical.get_topical("research")
    titles = [i["title"] for i in items]
    assert "Wildfire burns 200 acres near Fresno" not in titles
    assert titles[0].startswith("Machine learning model improves")  # California bonus ranks it first
    assert any(i["provenance"] == "openalex" and i["url"] == "https://doi.org/10.1/abc" for i in items)
    keys = {"id", "title", "summary", "url", "published_at", "category", "source_bucket", "source_label", "is_breaking"}
    assert all(keys <= set(i) and i["category"] == "research" for i in items)
    assert items[0]["source_label"] == "Phys.org" and not items[0]["title"].endswith("Phys.org")


def test_safety_window_dedupe_california_first_and_evergreen(monkeypatch):
    _mock(monkeypatch)
    items = topical.get_topical("safety")
    titles = [i["title"] for i in items]
    assert "Old evacuation preparedness story for wildfire" not in titles  # 500 days > 365-day window
    assert titles.count("Wildfire smoke health tips: N95 masks and air quality in Oregon") == 1
    ca = titles.index("CAL FIRE urges California residents to create defensible space and an evacuation plan")
    assert ca < titles.index("Wildfire smoke health tips: N95 masks and air quality in Oregon")
    ever = [i for i in items if i.get("evergreen")]
    assert len(ever) == len(topical.EVERGREEN) and all(i["published_at"].startswith(topical.REVIEWED) for i in ever)


def test_evergreen_exempt_from_window():
    old = topical._evergreen()
    later = datetime.fromisoformat(topical.REVIEWED).replace(tzinfo=timezone.utc) + timedelta(days=900)
    assert len(topical.rank(old, "safety", later)) == len(topical.EVERGREEN)


def test_cache_six_hours_and_last_good_on_failure(monkeypatch):
    calls = _mock(monkeypatch)
    first = topical.get_topical("research")
    n = len(calls)
    assert topical.get_topical("research") == first and len(calls) == n  # cached
    topical._cache["research"]["at"] -= topical.CACHE_TTL_S + 1
    _mock(monkeypatch, gnews=False, openalex=False)
    again = topical.get_topical("research")
    assert [i["url"] for i in again] == [i["url"] for i in first]  # every source down: last good items


def test_everything_down_from_cold_returns_empty_and_retries_soon(monkeypatch):
    _mock(monkeypatch, gnews=False, openalex=False)
    assert topical.get_topical("research") == []
    age = topical.time.time() - topical._cache["research"]["at"]
    assert 500 <= (topical.CACHE_TTL_S - 1800) - age <= 601  # the warmer (age > TTL - 1800) retries in ~10 min, not every 90 s


def test_news_research_tab_ranks_feed_items_by_the_same_bar(monkeypatch, client):
    _mock(monkeypatch)
    feed = {"id": "feed1", "title": "NOAA study of fire weather", "summary": "", "url": "https://feed.example/r",
            "published_at": (NOW - timedelta(days=60)).isoformat(), "category": "research",
            "source_bucket": "nws", "source_label": "NOAA", "is_breaking": False}
    monkeypatch.setattr(news_routes, "load_primary_and_fallback", lambda: ([feed], []))
    monkeypatch.setattr(news_routes, "sync_from_feeds", lambda *a: None)
    d = client.get("/api/news?category=research&limit=50").get_json()
    urls = [i["url"] for i in d["items"]]
    assert "https://feed.example/r" not in urls  # 2026-12-01: feed items must meet the same relevance bar (no incident alerts topping Safety)
    assert "https://doi.org/10.1/abc" in urls and all(i["category"] == "research" for i in d["items"])


def test_news_all_tab_does_not_include_topical(monkeypatch, client):
    calls = _mock(monkeypatch)
    d = client.get("/api/news?category=all").get_json()
    assert d["items"] == [] and calls == []  # 'all' stays the incident timeline


def test_news_safety_tab_never_500s(monkeypatch, client):
    monkeypatch.setattr(topical, "_sources", lambda c: (_ for _ in ()).throw(RuntimeError("boom")))
    r = client.get("/api/news?category=safety")
    assert r.status_code == 200 and r.get_json()["items"] == []


def test_get_topical_force_refreshes_while_cache_is_fresh(monkeypatch):
    """2026-12-01: the news warmer refreshes before expiry; visitors never pay the outside fetch."""
    calls = _mock(monkeypatch)
    topical._cache.clear()
    topical.get_topical("research"); n = len(calls)
    topical.get_topical("research"); assert len(calls) == n          # cached
    topical.get_topical("research", force=True); assert len(calls) > n  # forced refresh


def test_a_failed_source_is_logged_and_the_rest_served(monkeypatch, caplog):
    _mock(monkeypatch, openalex=False)
    topical._cache.clear()
    items = topical.get_topical("research")
    assert items and all(i["provenance"] != "openalex" for i in items)
    assert any("openalex" in r.message for r in caplog.records)


def test_topical_list_survives_a_restart_via_the_db(monkeypatch):
    """2026-12-01: deploys re-fetched every source and hit HTTP 429; a restart now reloads the stored list."""
    import time as _t
    from services import cache as C
    calls = _mock(monkeypatch)
    store = {}
    monkeypatch.setattr(C, "_save_to_db", lambda k, e: store.__setitem__(k, e))
    monkeypatch.setattr(C, "_load_from_db", lambda k: {"data": __import__("json").loads(store[k]["body"])} if k in store else None)
    topical._cache.clear()
    first = topical.get_topical("research"); n = len(calls)
    topical._cache.clear()                     # simulate a restart: memory gone, DB row kept
    again = topical.get_topical("research")
    assert again == first and len(calls) == n   # no outside fetch after the restart


def test_partial_failure_retries_in_30_minutes(monkeypatch):
    import time as _t
    _mock(monkeypatch, openalex=False)
    topical._cache.clear()
    topical.get_topical("research")
    age = _t.time() - topical._cache["research"]["at"]
    assert topical.CACHE_TTL_S - 3700 < age < topical.CACHE_TTL_S - 3500  # the warmer (age > TTL - 1800) retries in ~30 min


def test_a_429_source_is_paused_not_hammered(monkeypatch):
    """2026-12-01: OpenAlex answered 429 and the warmer asked again every 90 s."""
    import requests
    calls = {"n": 0}

    class R429:
        status_code = 429

    def fn():
        calls["n"] += 1
        e = requests.HTTPError("429"); e.response = R429(); raise e
    monkeypatch.setattr(topical.time, "sleep", lambda s: None)
    monkeypatch.setattr(topical, "_cooldown", {})
    monkeypatch.setattr(topical, "_last_good", {"openalex:y": ["saved"]})
    topical._run(("openalex:x", fn))
    assert topical._run(("openalex:y", fn)) == (["saved"], "openalex:y")
    assert calls["n"] == 1
    assert topical._run(("crossref:y", lambda: ["new"])) == (["new"], None)
    topical._cooldown["openalex"] = 0
    assert topical._run(("openalex:y", lambda: ["fresh"])) == (["fresh"], None)
