"""Offline regressions for worker replacement and temporary NWS outages."""
from types import SimpleNamespace

import pytest
import requests

from services.fire_news import aggregator as news, topical


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(news, "_gnews", {"at": 0., "items": []})
    for name in ("_cache", "_last_good", "_cooldown"):
        monkeypatch.setattr(topical, name, {})


@pytest.mark.parametrize("provider", ["crossref", "openalex", "gnews"])
def test_pause_survives_restart_and_expires_on_original_deadline(monkeypatch, provider):
    calls = []
    clock = [1000000.]
    monkeypatch.setattr(topical, "time", SimpleNamespace(time=lambda: clock[0]))

    def limited():
        calls.append(clock[0])
        raise requests.HTTPError(response=SimpleNamespace(status_code=429))

    monkeypatch.setattr(topical, "_sources", lambda cat: [(provider + ":" + cat, limited)])
    topical.get_topical("research", force=True)
    topical.clear_cache_for_tests()
    clock[0] += topical.COOLDOWN_S - 1
    category = "safety" if provider == "gnews" else "research"
    topical.get_topical(category, force=True)
    assert len(calls) == 1
    clock[0] += 1
    topical.get_topical(category, force=True)
    assert len(calls) == 2


def test_gnews_quota_and_items_survive_restart(monkeypatch):
    monkeypatch.setenv("GNEWS_API_KEY", "fake")
    clock = [1000000.]
    monkeypatch.setattr(news, "time", SimpleNamespace(time=lambda: clock[0]))
    calls = []

    def get(*args, **kwargs):
        calls.append(clock[0])
        if len(calls) > 1:
            raise requests.HTTPError(response=SimpleNamespace(status_code=429))
        article = {"title": "California wildfire", "url": "https://example.org/news"}
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"articles": [article]})

    monkeypatch.setattr(news.requests, "get", get)
    items = news._fetch_gnews()
    assert items
    for expected in (1, 2):
        news._gnews.update(at=0., items=[])
        clock[0] += 3599
        assert news._fetch_gnews() == items and len(calls) == expected
        clock[0] += 1
        assert news._fetch_gnews() == items and len(calls) == expected + 1


FEED = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Red Flag Warning</title><link href="https://example.org/active"/></entry>
</feed>"""


@pytest.mark.parametrize("reader", [news._fetch_nws_atom, news.active_nws_links])
def test_nws_retry_uses_live_alternate_atom_route(monkeypatch, reader):
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        r = requests.Response()
        r.status_code = 503 if url == news.NWS_CA_ALERTS_ATOM else 200
        assert r.status_code == 503 or kwargs["headers"]["Accept"] == "application/atom+xml"
        r._content = FEED
        return r

    monkeypatch.setattr(news.requests, "get", get)
    monkeypatch.setattr(news.time, "sleep", lambda _: None)
    result = reader()
    assert calls == [news.NWS_CA_ALERTS_ATOM, "https://api.weather.gov/alerts/active?area=CA"]
    links = result if isinstance(result, set) else {a["url"] for a in result}
    assert links == {"https://example.org/active"}


@pytest.mark.parametrize("code", [403, 429, 503])
def test_unconfirmed_active_alerts_held(monkeypatch, code):
    calls = []

    def get(*a, **kw):
        calls.append(1)
        r = requests.Response()
        r.status_code = code
        return r

    monkeypatch.setattr(news.requests, "get", get)
    monkeypatch.setattr(news.time, "sleep", lambda _: None)
    assert news.active_nws_links() is None
    assert len(calls) == (2 if code == 503 else 1)


def test_invalid_response_does_not_certify_active_alerts(monkeypatch):
    r = requests.Response()
    r.status_code = 200
    r._content = b"<html>maintenance</html>"
    monkeypatch.setattr(news.requests, "get", lambda *a, **kw: r)
    monkeypatch.setattr(news.time, "sleep", lambda _: None)
    assert news.active_nws_links() is None


def test_expired_entry_does_not_confirm_a_live_alert(monkeypatch):
    r = requests.Response()
    r.status_code = 200
    r._content = FEED.replace(b"<entry>", b'<entry xmlns:cap="urn:oasis:names:tc:emergency:cap:1.2">'
                              b'<cap:expires>2020-01-01T00:00:00Z</cap:expires>')
    monkeypatch.setattr(news.requests, "get", lambda *a, **kw: r)
    assert news.active_nws_links() == set()
    assert news._fetch_nws_atom() == []


def test_limit_is_durable_before_batch_finishes(monkeypatch):
    from services.fire_news import provider_state
    from flask import current_app
    app = current_app._get_current_object()
    observed = []

    def limited():
        raise requests.HTTPError(response=SimpleNamespace(status_code=429))

    def sibling():
        with app.app_context():
            observed.append(provider_state.read("pause_crossref").get("until"))
        return []

    monkeypatch.setattr(topical, "_sources", lambda _: [("crossref:a", limited), ("openalex:b", sibling)])
    # Run each task in the same pool thread so the sibling starts right after the first response.
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(topical, "ThreadPoolExecutor", lambda **kw: ThreadPoolExecutor(max_workers=1))
    topical.get_topical("research", force=True)
    assert observed == [topical._cooldown["crossref"]]


@pytest.mark.parametrize("cap", ["<cap:status>Test</cap:status>", "<cap:msgType>Cancel</cap:msgType>"])
def test_test_or_cancelled_entry_cannot_confirm_a_stored_warning(monkeypatch, cap):
    r = requests.Response()
    r.status_code = 200
    r._content = FEED.replace(b"<entry>", b'<entry xmlns:cap="urn:oasis:names:tc:emergency:cap:1.2">' + cap.encode())
    monkeypatch.setattr(news.requests, "get", lambda *a, **kw: r)
    assert news.active_nws_links() == set()


def test_partial_refresh_restores_specific_query_after_restart(monkeypatch, caplog):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    def article(n):
        return topical._item("research", f"California wildfire prediction machine learning study {n}",
                             f"https://example.org/{n}", now, "Journal", "", "openalex")
    key = "openalex:satellite active fire detection"
    monkeypatch.setattr(topical, "_sources", lambda cat: [(key, lambda: [article(1)])])
    assert topical.get_topical("research") == [article(1)]
    topical.clear_cache_for_tests()

    def limited():
        raise requests.HTTPError(response=SimpleNamespace(status_code=429))

    monkeypatch.setattr(topical, "_sources", lambda cat: [(key, limited), ("crossref:other", lambda: [article(2)])])
    items = topical.get_topical("research", force=True)
    assert {i["id"] for i in items} == {article(1)["id"], article(2)["id"]}
    assert "serving its last good items" in caplog.text
    assert topical._last_good[key] == [article(1)]
    assert topical._last_good["crossref:other"] == [article(2)]
