"""2026-12-09: alert and prewarm jobs run in-app (services/job_timers.py) on cron-like slots."""
from datetime import datetime, timezone

from services import job_timers as J


def _t(*a):
    return datetime(*a, tzinfo=timezone.utc).timestamp()


def test_slots_change_once_per_period_at_the_phase():
    ev = dict(every=600, phase=0)
    assert J.slot_of(_t(2026, 12, 9, 6, 9, 59), **ev) == J.slot_of(_t(2026, 12, 9, 6, 0), **ev)
    assert J.slot_of(_t(2026, 12, 9, 6, 10), **ev) == J.slot_of(_t(2026, 12, 9, 6, 0), **ev) + 1
    daily = dict(every=86400, phase=6 * 3600)  # prewarm at 06:00 UTC, as daily-prewarm.yml was
    assert J.slot_of(_t(2026, 12, 9, 5, 59), **daily) == J.slot_of(_t(2026, 12, 8, 6, 0), **daily)
    assert J.slot_of(_t(2026, 12, 9, 6, 0), **daily) == J.slot_of(_t(2026, 12, 8, 6, 0), **daily) + 1


def test_every_job_route_exists_and_alerts_need_the_token(client):
    urls = client.application.url_map.bind("localhost")
    for _, _, _, reqs in J.JOBS:
        for method, p in reqs:
            urls.match(p.split("?")[0], method=method)  # raises NotFound / MethodNotAllowed
    for name, _, _, reqs in J.JOBS:
        for method, path in reqs:
            if method == "POST":
                assert client.post(path).status_code == 401, path  # no token -> refused


def test_run_sends_the_token(app, monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "t0k")
    seen = []
    app.test_client = lambda: type("C", (), {"open": lambda self, p, method, headers: (
        seen.append((method, p, headers["X-Internal-Token"])) or type("R", (), {"status_code": 200})())})()
    J._run(app, "evacuation", [("POST", "/api/internal/alerts/evacuation")], "t0k")
    assert seen == [("POST", "/api/internal/alerts/evacuation", "t0k")]
    assert J.LAST["evacuation"]["ok"] is True


def test_timers_stay_off_outside_render(app, monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(J, "_PID", [None])
    started = []
    monkeypatch.setattr(J.threading, "Thread", lambda *a, **k: started.append(1))
    J.start_job_timers(app)
    assert started == []


def test_timers_start_once_per_process(app, monkeypatch):
    monkeypatch.setenv("RENDER", "true"); monkeypatch.setenv("INTERNAL_CRON_TOKEN", "t0k")
    monkeypatch.setattr(J, "_PID", [None])
    started = []
    monkeypatch.setattr(J.threading, "Thread", lambda *a, **k: type("T", (), {"start": lambda self: started.append(1)})())
    J.start_job_timers(app); J.start_job_timers(app)
    assert started == [1]
