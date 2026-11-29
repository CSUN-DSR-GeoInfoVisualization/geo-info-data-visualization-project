"""Open-Meteo historical archive. With OPEN_METEO_API_KEY set (paid plan: no daily
cap) requests go to the customer endpoint; otherwise the free one (10,000/day)."""
import datetime as _dt
import math
import os
import threading

import requests


class RateLimited(RuntimeError):
    """The source refused us for volume. Callers that write datasets must stop,
    not carry on with fewer sources."""


# Shared free-tier budget (2026-11-28: grid builds + KBDI fallbacks spent the server's whole
# 10,000/day). Every free-tier request is charged its Open-Meteo weight; each priority stops at
# its own ceiling, so fallbacks can never starve the live map; a "Daily API request limit
# exceeded" reply stops every caller until 00:00 UTC instead of retrying into it.
LIMITS = {"live": 9500, "grid": 8500, "ingest": 7500, "fallback": 6000}
DAILY_CAP = 10000
WARN_AT = (0.7, 0.9)   # shares of DAILY_CAP that log a WARNING (reaches the failure log + digest)
_budget = {"day": None, "used": 0.0, "exhausted": None, "by": {}, "warned": []}
_log = __import__("logging").getLogger(__name__)
_budget_lock = threading.Lock()


def weight(params):
    """Open-Meteo's weighting: per location, x(days / 14) beyond two weeks, x(variables / 10)."""
    n = len(str(params.get("latitude", "")).split(","))
    if params.get("start_date") and params.get("end_date"):
        days = (_dt.date.fromisoformat(params["end_date"]) - _dt.date.fromisoformat(params["start_date"])).days + 1
    else:
        days = int(params.get("past_days", 0) or 0) + int(params.get("forecast_days", 7) or 7)
    nvars = sum(len(str(params.get(k, "")).split(",")) for k in ("daily", "hourly", "current") if params.get(k))
    return n * max(1.0, days / 14) * max(1.0, nvars / 10)


def charge(params, priority):
    """Reserve this request's weight or raise RateLimited. No-op with a paid key."""
    if os.environ.get("OPEN_METEO_API_KEY"):
        return
    w = weight(params)
    today = _dt.datetime.now(_dt.timezone.utc).date()
    with _budget_lock:
        if _budget["day"] != today:
            _budget.update(day=today, used=0.0, exhausted=None, by={}, warned=[])
        if _budget["exhausted"] == today:
            raise RateLimited("Open-Meteo daily limit already reached today (stopped until 00:00 UTC)")
        if _budget["used"] + w > LIMITS[priority]:
            raise RateLimited(f"Open-Meteo budget for '{priority}' spent ({_budget['used']:.0f} of {LIMITS[priority]})")
        _budget["used"] += w
        _budget["by"][priority] = _budget["by"].get(priority, 0.0) + w
        for share in WARN_AT:
            if _budget["used"] >= share * DAILY_CAP and share not in _budget["warned"]:
                _budget["warned"].append(share)
                _log.warning("Open-Meteo free tier at %d%% of today's %d (by priority: %s)", share * 100,
                             DAILY_CAP, {k: round(v) for k, v in _budget["by"].items()})


def snapshot():
    """Today's usage, for /admin/v35-status and the DB copy that survives redeploys."""
    with _budget_lock:
        return {"day": str(_budget["day"]) if _budget["day"] else None, "used": round(_budget["used"], 1),
                "by": {k: round(v, 1) for k, v in _budget["by"].items()}, "cap": DAILY_CAP,
                "exhausted": str(_budget["exhausted"]) if _budget["exhausted"] else None}


def restore(saved):
    """Seed today's counter from the DB copy after a redeploy (a fresh counter forgot the spend, 2026-11-28)."""
    today = str(_dt.datetime.now(_dt.timezone.utc).date())
    if not saved or saved.get("day") != today:
        return
    with _budget_lock:
        _budget.update(day=_dt.date.fromisoformat(today), used=float(saved.get("used", 0.0)),
                       by=dict(saved.get("by") or {}), warned=[s for s in WARN_AT if saved.get("used", 0) >= s * DAILY_CAP],
                       exhausted=_dt.date.fromisoformat(today) if saved.get("exhausted") == today else None)


def note(response):
    """Call on every free-tier response: a daily-limit 429 stops all callers until tomorrow."""
    if response.status_code == 429 and "Daily API request limit" in response.text:
        today = _dt.datetime.now(_dt.timezone.utc).date()
        with _budget_lock:
            if _budget["day"] != today:  # keep the counter's day in step, or charge() would reset it
                _budget.update(day=today, used=0.0)
            _budget["exhausted"] = today
        raise RateLimited(f"Open-Meteo daily limit exceeded: {response.text[:120]}")


def archive(params, timeout=15, priority="ingest"):
    key = os.environ.get("OPEN_METEO_API_KEY")
    url = ("https://customer-archive-api.open-meteo.com/v1/archive" if key
           else "https://archive-api.open-meteo.com/v1/archive")
    charge(params, priority)
    r = requests.get(url, params={**params, **({"apikey": key} if key else {})}, timeout=timeout)
    if not key:
        note(r)
    if r.status_code == 429:
        raise RateLimited(f"Open-Meteo archive 429: {r.text[:120]}")
    r.raise_for_status()
    return r
