"""Breaking-fire emails (triage 2026-12-16): cold, fog, wind and surf advisories were sent as breaking fire news
("ember" matched November/December), and an advisory whose time had passed was still sent."""
from datetime import datetime, timedelta, timezone

import pytest

from models import db, User, Role, NotificationPreference, NewsArticle
import routes.internal_alerts as ia
import services.fire_news.aggregator as agg
from services.fire_news.aggregator import is_fire_related, nws_entry_is_fire_related

TOKEN = "test-token"


def entry(event, title_rest=" issued December 15 at 2:05PM PST until December 16 at 9:00AM PST by NWS Los Angeles CA",
          **cap):
    return {"title": event + title_rest, "summary": "", "cap_event": event, "cap_status": "Actual",
            "cap_msgtype": "Alert", **cap}


@pytest.mark.parametrize("event", ["Cold Weather Advisory", "Dense Fog Advisory", "High Surf Advisory",
                                   "Wind Advisory", "High Wind Watch", "Beach Hazards Statement"])
def test_non_fire_advisories_excluded(event):
    assert not nws_entry_is_fire_related(entry(event))
    assert not nws_entry_is_fire_related(entry(event, " issued November 14 at 3:00AM PST until November 15"))


@pytest.mark.parametrize("event", ["Red Flag Warning", "Fire Weather Watch", "Fire Warning", "Extreme Fire Danger",
                                   "Evacuation Immediate"])
def test_fire_events_kept(event):
    assert nws_entry_is_fire_related(entry(event))


def test_cancellations_and_tests_excluded():
    assert not nws_entry_is_fire_related(entry("Red Flag Warning", cap_msgtype="Cancel"))
    assert not nws_entry_is_fire_related(entry("Red Flag Warning", cap_status="Test"))
    assert nws_entry_is_fire_related(entry("Red Flag Warning", cap_msgtype="Update"))


def test_month_names_are_not_fire_words():
    assert not is_fire_related("Cold Weather Advisory until December 16", "")
    assert is_fire_related("Crews fight embers near homes", "")


@pytest.fixture()
def news_user(monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", TOKEN)
    role = Role.query.filter_by(name="Resident").first()
    u = User(email="news@example.com", password_hash=User.hash_password("Password123!"), role_id=role.id)
    db.session.add(u)
    db.session.commit()
    db.session.add(NotificationPreference(user_id=u.id, opted_in=True, email_enabled=True, breaking_news_enabled=True))
    now = datetime.now(timezone.utc)
    for i, (title, url) in enumerate([
        ("Cold Weather Advisory issued December 15 until December 16 by NWS Los Angeles CA", "https://nws/cold"),
        ("Red Flag Warning issued December 16 until December 17 by NWS Los Angeles CA", "https://nws/rfw-active"),
        ("Red Flag Warning issued December 14 until December 15 by NWS San Diego CA", "https://nws/rfw-expired"),
    ]):
        db.session.add(NewsArticle(url_hash=f"h{i}", article_id=f"a{i}", title=title, summary="", url=url,
                                   published_at=now - timedelta(hours=1 + i), category="breaking",
                                   source_bucket="nws", source_label="National Weather Service", is_breaking=True))
    db.session.commit()
    sent = []
    dedupe = ia._dedupe_news_articles  # SQLite returns naive datetimes; Postgres (production) returns UTC-aware ones
    monkeypatch.setattr(ia, "_dedupe_news_articles", lambda rows: [
        setattr(a, "published_at", a.published_at.replace(tzinfo=timezone.utc)) or a for a in dedupe(rows)])
    monkeypatch.setattr(ia, "_fetch_active_fires", lambda *a, **k: [])
    monkeypatch.setattr(ia, "_send_breaking_news_email",
                        lambda **kw: (sent.append([a["url"] for a in kw["articles"]]) or f"m{len(sent)}", None))
    return sent


def run(client):
    r = client.post("/api/internal/alerts/breaking-news", headers={"X-Internal-Token": TOKEN})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def test_only_active_fire_alerts_are_sent(client, news_user, monkeypatch):
    monkeypatch.setattr(agg, "active_nws_links", lambda: {"https://nws/cold", "https://nws/rfw-active"})
    run(client)
    assert news_user == [["https://nws/rfw-active"]]


def test_feed_down_holds_nws_items(client, news_user, monkeypatch):
    monkeypatch.setattr(agg, "active_nws_links", lambda: None)
    assert run(client)["sent"] == 0
    assert news_user == []
