"""High-risk alert repeat sends (triage 2026-12-16): an unchanged risk state must not re-send just because a
different alert type (breaking news, fire, evacuation) was sent in between."""
from datetime import timedelta

import pytest

from models import db, User, Role, NotificationPreference, AlertActivity, UserLocation
import routes.internal_alerts as ia

TOKEN = "test-token"
COUNTY_HIGH_LOCAL_LOW = [
    {"kind": "County", "zone_name": "Los Angeles", "pct": 0.43, "label": "High"},
    {"kind": "ZIP", "zone_name": "90210", "pct": 0.12, "label": "Low"},
    {"kind": "Census tract", "zone_name": "6037", "pct": 0.10, "label": "Low"},
]


@pytest.fixture()
def alert_user(monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", TOKEN)
    role = Role.query.filter_by(name="Resident").first()
    u = User(email="risk@example.com", password_hash=User.hash_password("Password123!"), role_id=role.id)
    db.session.add(u)
    db.session.commit()
    db.session.add(NotificationPreference(user_id=u.id, opted_in=True, email_enabled=True, high_risk_enabled=True))
    for i in range(3):  # three saved spots in the same county
        db.session.add(UserLocation(user_id=u.id, name=f"spot {i}", lat=34.0 + i / 100, lon=-118.3))
    db.session.commit()
    sent = []
    monkeypatch.setattr(ia, "_zones_for_location", lambda loc: [dict(z) for z in COUNTY_HIGH_LOCAL_LOW])
    monkeypatch.setattr(ia, "_send_high_risk_email", lambda **kw: (sent.append(kw) or f"msg{len(sent)}", None))
    return u, sent


def run(client):
    r = client.post("/api/internal/alerts/high-risk", headers={"X-Internal-Token": TOKEN})
    assert r.status_code == 200
    # SQLite keeps whole seconds: age this run's rows so anything written next is strictly newer, as in Postgres
    for a in AlertActivity.query.all():
        a.created_at = a.created_at - timedelta(minutes=30)
    db.session.commit()
    return r.get_json()


def test_unchanged_state_sends_once(client, alert_user):
    _, sent = alert_user
    assert run(client)["sent"] == 1
    assert run(client)["sent"] == 0  # same state inside the re-alert window
    assert len(sent) == 1


def test_other_alert_type_does_not_reset_dedup(client, alert_user):
    u, sent = alert_user
    assert run(client)["sent"] == 1
    for reason in ("breaking_news", "fire_alert:LA:1fires", "fire_closed:abc", "evac_bundle:1zones"):
        db.session.add(AlertActivity(user_id=u.id, risk_level=0, delivery_status="sent", reason=reason,
                                     state_signature="other-" + reason))
        db.session.commit()
        assert run(client)["sent"] == 0, f"a {reason} send re-triggered an unchanged high-risk email"
    assert len(sent) == 1


def test_escalation_sends_once(client, alert_user, monkeypatch):
    _, sent = alert_user
    assert run(client)["sent"] == 1
    worse = [dict(z, pct=0.82, label="Extreme") if z["kind"] == "ZIP" else dict(z) for z in COUNTY_HIGH_LOCAL_LOW]
    monkeypatch.setattr(ia, "_zones_for_location", lambda loc: [dict(z) for z in worse])
    assert run(client)["sent"] == 1
    assert run(client)["sent"] == 0
    assert len(sent) == 2
