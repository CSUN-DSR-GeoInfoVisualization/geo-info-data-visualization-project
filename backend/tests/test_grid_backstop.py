"""2026-12-04: the in-app backstop uses the same half-day slots as risk-grid.yml."""
from datetime import datetime, timezone


def test_grid_slot_start_matches_the_workflow_rule():
    from routes.research import grid_slot_start
    u = lambda *a: datetime(*a, tzinfo=timezone.utc)
    assert grid_slot_start(u(2026, 12, 4, 15, 35)) == u(2026, 12, 4, 14)   # morning slot
    assert grid_slot_start(u(2026, 12, 4, 22, 50)) == u(2026, 12, 4, 22)   # afternoon slot
    assert grid_slot_start(u(2026, 12, 4, 1, 58)) == u(2026, 12, 3, 22)    # after midnight UTC: yesterday's 22:00
    assert grid_slot_start(u(2026, 12, 1, 3, 0)) == u(2026, 11, 30, 22)    # across a month boundary


def test_build_route_still_requires_the_token(client):
    assert client.post("/api/research/admin/build-v35-grid").status_code == 401


def test_backstop_starts_once_per_process(app, monkeypatch):
    import routes.research as R
    monkeypatch.setattr(R, "_BACKSTOP_PID", [None])
    started = []
    monkeypatch.setattr(R.threading, "Thread", lambda *a, **k: type("T", (), {"start": lambda self: started.append(1)})())
    R.start_grid_backstop(app); R.start_grid_backstop(app)
    assert started == [1]
