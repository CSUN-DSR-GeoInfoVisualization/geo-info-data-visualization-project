"""In-app timers for the alert and prewarm jobs (owner 2026-12-09).

GitHub's scheduler ran the 10-minute alert workflows 1-8 times a day (Oct-Dec 2026) and the daily prewarm 8-13 h
late, so the API runs them itself, through the same token-protected routes (Flask test client, in-process: no
HTTP self-call). Clock-aligned slots like cron, so a deploy does not reset them; a Postgres advisory lock keeps
two overlapping instances (deploys) from running one job at the same time, and each route dedupes what it sends.
Render only (Render sets RENDER): local scripts also call create_app. The GitHub workflows stay as manual backups.
"""
import logging
import os
import threading
import time
import zlib

logger = logging.getLogger(__name__)
LAST = {}  # name -> last run {at, s, ok}; shown on /health so a deploy can be checked from outside
STATE = {"timers": "not started"}  # also on /health

_PREWARM_GETS = ["/api/fire-perimeters", "/api/evacuation-zones", "/api/news", "/api/calfire/incidents?inactive=false",
                 "/api/history/perimeters/years", "/api/research/boundaries/zip-codes",
                 "/api/research/boundaries/neighborhoods", "/api/research/boundaries/census-tracts",
                 "/api/research/risk-by-county", "/api/research/risk-by-zone/zip-codes",
                 "/api/research/risk-by-zone/neighborhoods", "/api/research/risk-by-zone/census-tracts"]

# name, every (s), phase (s after the UTC epoch slot start), requests
JOBS = [
    ("evacuation", 600, 0, [("POST", "/api/internal/alerts/evacuation")]),
    ("fires", 600, 300, [("POST", "/api/internal/alerts/fires")]),
    ("high-risk", 1800, 0, [("POST", "/api/internal/alerts/high-risk")]),
    # 3 h, not the workflow's hourly: breaking articles land in 14-16 separate hours a day (owner 2026-12-09)
    ("breaking-news", 10800, 0, [("POST", "/api/internal/alerts/breaking-news")]),
    ("prewarm", 86400, 6 * 3600, [("POST", "/api/research/admin/prewarm-tiles")] + [("GET", p) for p in _PREWARM_GETS]),
]


def slot_of(now, every, phase):
    """Index of the slot `now` (epoch seconds) falls in; a job runs once when this changes."""
    return int((now - phase) // every)


def _run(app, name, reqs, token):
    from models import db
    from sqlalchemy import text
    now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    LAST[name] = {"at": now(), "stage": "connecting"}
    with app.app_context(), db.engine.connect() as conn:
        pg = conn.dialect.name == "postgresql"
        LAST[name]["stage"] = "locking"
        key = zlib.crc32(f"job_timers:{name}".encode())
        if pg and not conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar():
            LAST[name]["stage"] = "skipped: lock held"
            logger.info("job %s: another instance is running it; skipped", name)
            return
        LAST[name]["stage"] = "running"
        try:
            client, t0, ok = app.test_client(), time.time(), True
            details = {}
            for method, path in reqs:
                r = client.open(path, method=method, headers={"X-Internal-Token": token})
                if path == "/api/research/admin/prewarm-tiles" and r.status_code == 200:
                    tiles = r.get_json()
                    details["tiles"] = tiles
                    if tiles.get("timed_out") or tiles.get("power_paused") or tiles.get("failed"):
                        ok = False
                if r.status_code >= 500 or (method == "POST" and r.status_code != 200):
                    ok = False
                    logger.warning("job %s: %s %s -> %s %s", name, method, path, r.status_code, r.get_data(as_text=True)[:200])
            LAST[name] = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "s": round(time.time() - t0, 1), "ok": ok, **details}
            logger.info("job %s done in %.1fs", name, time.time() - t0)
        finally:
            if pg:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})


_START = threading.Lock()
_PID = [None]


def start_job_timers(app, tick_s=30):
    """Called on every request; starts once per process. Render's gunicorn forks workers after create_app, and a
    thread started before the fork does not exist in the worker (2026-12-09: timers said "on", nothing ran)."""
    if _PID[0] == os.getpid():
        return
    with _START:
        if _PID[0] == os.getpid():
            return
        _PID[0] = os.getpid()
    token = os.getenv("INTERNAL_CRON_TOKEN")
    missing = [k for k in ("RENDER", "INTERNAL_CRON_TOKEN") if not os.getenv(k)]  # names only, never values
    if missing:
        STATE["timers"] = "off: missing " + ", ".join(missing)
        logger.info("job timers %s", STATE["timers"])
        return
    STATE["timers"] = f"on since {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} in pid {os.getpid()}"
    last = {name: slot_of(time.time(), every, phase) for name, every, phase, _ in JOBS}  # first run at the next boundary

    def loop():
        while True:
            time.sleep(tick_s)
            for name, every, phase, reqs in JOBS:
                s = slot_of(time.time(), every, phase)
                if s == last[name]:
                    continue
                last[name] = s
                # own thread: the prewarm takes minutes and must not delay a 10-minute alert check
                threading.Thread(target=_safe_run, args=(app, name, reqs, token), name=f"job-{name}", daemon=True).start()

    threading.Thread(target=loop, name="job-timers", daemon=True).start()


def _safe_run(app, name, reqs, token):
    try:
        _run(app, name, reqs, token)
    except Exception as e:  # type only on /health: a DB error message can carry a host name
        LAST[name] = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "ok": False, "error": type(e).__name__}
        logger.warning("job %s failed: %s", name, e)
