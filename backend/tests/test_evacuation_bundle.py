"""Exercise the scheduled bundle with in-memory SQLite and a fake transport."""
from datetime import datetime, timezone

import pytest
import resend

from models import db, NotificationPreference, Role, User, UserLocation
from routes import internal_alerts as ia


def zone(key="Z1", status="Warning", inside=False, notes=""):
    return {"inside": inside, "properties": {
        "COUNTY": "LOS ANGELES", "ZONE_NAME": None, "ZONE_ID": key,
        "STATUS": "Evacuation " + status, "NOTES": notes,
        "EDIT_DATE": 1798567974000,
    }}


@pytest.fixture
def tick(client, monkeypatch):
    user = User(email="test@example.invalid", password_hash="unused",
                role_id=Role.query.filter_by(name="Resident").one().id)
    db.session.add(user)
    db.session.flush()
    db.session.add(NotificationPreference(user_id=user.id, opted_in=True,
                                          email_enabled=True, evacuation_enabled=True))
    db.session.add(UserLocation(user_id=user.id, name="Home", lat=34, lon=-118))
    db.session.commit()
    monkeypatch.setenv("RESEND_API_KEY", "fake")
    monkeypatch.setattr(resend, "api_key", "fake")
    monkeypatch.setattr(ia, "_require_internal_token", lambda: (True, None))
    monkeypatch.setattr(ia, "_fetch_open_shelters", lambda: [])
    monkeypatch.setattr(ia, "_static_map_url", lambda *a, **kw: "https://example.invalid")
    monkeypatch.setattr(ia, "resolve_all", lambda *a: {"county": {"name": "Los Angeles"}})
    monkeypatch.setattr(ia, "_feature_contains", lambda f, *a: f["inside"])
    messages = []
    monkeypatch.setattr(resend.Emails, "send", lambda m: messages.append(m) or {"id": "fake"})

    def run(*zones, now="2026-12-29T22:00:00+00:00"):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromisoformat(now).astimezone(tz or timezone.utc)
        monkeypatch.setattr(ia, "datetime", Clock)
        monkeypatch.setattr(ia, "_fetch_active_evac_zones", lambda: zones)
        messages.clear()
        assert client.post("/api/internal/alerts/evacuation").status_code == 200
        assert len(messages) <= 1
        return messages[0] if messages else None
    return run


def check(msg, *terms, leave=False):
    for key in ("subject", "text", "html"):
        for term in terms:
            assert term.lower() in msg[key].lower()
        assert "active evacuation orders" not in msg[key].lower()
        assert "None" not in msg[key]
    for key in ("text", "html"):
        assert ("LEAVE NOW" in msg[key]) == leave
        assert "Z1" in msg[key]
        assert "genasysprotect.com" in msg[key]


def test_county_only(tick):
    m = tick(*(zone(f"Z{i}") for i in range(66)))
    check(m, "66 warnings", "county only", "timing unconfirmed")
    assert "Z65" in m["text"] and "Z65" in m["html"]


def test_escalation_and_overlap(tick):
    check(tick(zone()), "county only")
    check(tick(zone(inside=True)), "warning", "inside")
    order = zone(status="Order", inside=True)
    check(tick(order), "order", "inside")
    assert tick(order) is None


def test_mixed(tick):
    a, b = zone(inside=True), zone("Z2", "Order")
    check(tick(a, b), "warning", "inside", "order", "county only")
    assert tick(b, a) is None


@pytest.mark.parametrize("start", ["starting Wednesday 12/30 at 6 PM.",
                                   "starting Wednesday, December 30th 6PM",
                                   "beginning Wednesday, December 30, 2026, at 6:00 PM"])
def test_future_order(tick, start):
    z = zone(status="Order", inside=True, notes="Issued 12/29 at noon, " + start)
    check(tick(z), "inside", "starts Dec 30", "6:00 PM PST")
    check(tick(z, now="2026-12-31T02:00:00+00:00"), "inside", "order", "in effect", leave=True)


def test_distinct_schedules(tick):
    a = zone(notes="from 8 AM Wednesday, Dec. 30 through 8 AM Saturday, Jan. 2.")
    b = zone("Z2", notes="starting December 30 6PM")
    check(tick(a,b), "county only", "8:00 AM PST", "6:00 PM PST")


def test_mixed_current_order_county_only(tick):
    start = "starting Wednesday 12/30 at 6 PM"
    now = "2026-12-31T03:00:00+00:00"
    a = zone(inside=True, notes=start)
    b = zone("Z2", "Order", notes=start)
    check(tick(a, b, now=now), "inside", "warning", "county only", "order", "in effect")
    b["inside"] = True
    check(tick(a, b, now=now), "inside", "order", leave=True)


@pytest.mark.parametrize("notes", [
    "Issued 12/29/26 12PM. Heavy rain starting Wednesday 12/30 at 6PM.",
    "Evacuation order starting Tuesday 12/30 at 6 PM.",
    "Evacuation order starting Wednesday 12/30 at 6 PM until further notice tomorrow at 8 AM.",
    "Evacuation order starting 12/30 at 6 PM EST",
    "Evacuation order starting 12/34 at 6 PM",
])
def test_unclear_timing(tick, notes):
    check(tick(zone(status="Order", inside=True, notes=notes),
               now="2026-12-31T04:00:00+00:00"), "timing unconfirmed", "order")


def test_ended_period_and_repeat_escalation(tick):
    a = zone(inside=True, notes="from 8 AM Wednesday, Dec. 30 through 8 AM Saturday, Jan. 2.")
    now = "2027-01-02T16:00:00+00:00"
    check(tick(a, now=now), "period ended", "warning")
    for status in ("Order", "Warning", "Order"):
        a["properties"]["STATUS"] = "Evacuation " + status
        check(tick(a, now=now), "period ended", status)


def test_mountain_name_is_not_time_zone(tick):
    z = zone(notes="Evacuation Warning for BRIDGE FIRE burn scar area starting Wednesday "
                   "December 30 at 6PM due to possible mud or debris flows near Mt. Baldy.")
    check(tick(z), "county only", "starts Dec 30", "6:00 PM PST")


def test_order_does_not_inherit_warning_schedule(tick):
    a = zone(inside=True, notes="Evacuation Warning starting Wednesday 12/30 at 6 PM")
    check(tick(a), "warning", "starts Dec 30")
    a["properties"]["STATUS"] = "Evacuation Order"
    check(tick(a), "order", "inside", "timing unconfirmed")
