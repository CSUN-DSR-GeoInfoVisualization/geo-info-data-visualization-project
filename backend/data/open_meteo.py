"""Open-Meteo access and budget. With OPEN_METEO_API_KEY set (paid plan) every host is routed to its
customer-* twin with the key (prepare()) and spend counts against a monthly allowance; otherwise the
free endpoints and the free tier's 10,000/day budget apply.

  python -m data.open_meteo --ledger-summary      # backfill machine: monthly spend from OM_LEDGER
"""
import datetime as _dt
import json
import math
import os
import re
import sys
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


# Paid plan (owner, 2026-12-01): 5M weighted calls/month shared by the server (1M), the backfill
# machine (3.5M, OM_LEDGER) and a 0.5M spare. With a key every call is still counted: the server
# enforces its monthly allowance with per-priority ceilings (shares), the backfill machine its ledger.
PAID_MONTHLY = int(os.environ.get("OM_PAID_MONTHLY", 1_000_000))
PAID_SHARES = {"live": 1.0, "grid": 0.9, "ingest": 0.8, "fallback": 0.6}
_month = {"month": None, "used": 0.0, "by": {}, "warned": []}


def _key():
    return os.environ.get("OPEN_METEO_API_KEY")


def prepare(url, params, priority=None):
    """(url, params) for a request: with a key, the customer-* host plus apikey. Pass priority only at
    call sites that do not already call charge(): it then charges the paid budget (free tier untouched)."""
    key = _key()
    if not key:
        return url, params
    url = re.sub(r"^https://(?!customer-)([a-z-]+)\.open-meteo\.com", r"https://customer-\1.open-meteo.com", url)
    if priority:
        charge(params, priority)
    return url, {**params, "apikey": key}


def _charge_paid(w, priority, now):
    month = now.strftime("%Y-%m")
    with _budget_lock:
        if _budget["day"] != now.date():  # the day counter is kept in paid mode too, for snapshot()
            _budget.update(day=now.date(), used=0.0, exhausted=None, by={}, warned=[])
        _budget["used"] += w
        _budget["by"][priority] = _budget["by"].get(priority, 0.0) + w
    if os.environ.get("OM_LEDGER"):  # backfill machine: the shared ledger is the budget
        _ledger_charge(os.environ["OM_LEDGER"], w, priority, month, now)
        return
    with _budget_lock:
        if _month["month"] != month:
            _month.update(month=month, used=0.0, by={}, warned=[])
        ceiling = PAID_MONTHLY * PAID_SHARES[priority]
        if _month["used"] + w > ceiling:
            raise RateLimited(f"Open-Meteo paid allowance for '{priority}' spent this month "
                              f"({_month['used']:.0f} of {ceiling:.0f})")
        _month["used"] += w
        _month["by"][priority] = _month["by"].get(priority, 0.0) + w
        for share in WARN_AT:
            if _month["used"] >= share * PAID_MONTHLY and share not in _month["warned"]:
                _month["warned"].append(share)
                _log.warning("Open-Meteo paid plan at %d%% of the server's monthly %d (by priority: %s)", share * 100,
                             PAID_MONTHLY, {k: round(v) for k, v in _month["by"].items()})


def _ledger_charge(path, w, priority, month, now):
    """Append to the shared backfill ledger under a file lock; refuse above OM_MONTHLY_CAP. Month
    totals live in a small side file so a check never rereads the whole log."""
    import fcntl
    cap = float(os.environ.get("OM_MONTHLY_CAP", 3_500_000))
    job = os.environ.get("OM_JOB") or os.path.basename(sys.argv[0] or "python")
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            totals = {}
            if os.path.exists(path + ".month"):
                with open(path + ".month") as fh:
                    totals = json.load(fh)
            used = float(totals.get(month, 0.0))
            if used + w > cap:
                raise RateLimited(f"Open-Meteo backfill ledger cap reached for {month} ({used:.0f} of {cap:.0f})")
            totals[month] = used + w
            with open(path, "a") as fh:
                fh.write(json.dumps({"t": now.isoformat(timespec="seconds"), "w": round(w, 3),
                                     "priority": priority, "job": job}) + "\n")
            with open(path + ".month.tmp", "w") as fh:
                json.dump(totals, fh)
            os.replace(path + ".month.tmp", path + ".month")
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def ledger_summary(path):
    """{month: {'total', 'by_job', 'by_priority'}} from the ledger log."""
    out = {}
    with open(path) as fh:
        for line in fh:
            r = json.loads(line)
            m = out.setdefault(r["t"][:7], {"total": 0.0, "by_job": {}, "by_priority": {}})
            m["total"] += r["w"]
            m["by_job"][r["job"]] = m["by_job"].get(r["job"], 0.0) + r["w"]
            m["by_priority"][r["priority"]] = m["by_priority"].get(r["priority"], 0.0) + r["w"]
    return out


def charge(params, priority):
    """Reserve this request's weight or raise RateLimited. Free tier: the daily budget below. With a
    key: counted against the paid monthly allowance (or the backfill ledger when OM_LEDGER is set)."""
    w = weight(params)
    if _key():
        _charge_paid(w, priority, _dt.datetime.now(_dt.timezone.utc))
        return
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
    """Today's (and, paid, this month's) usage, for /admin/v35-status and the DB copy that survives redeploys."""
    with _budget_lock:
        return {"mode": "paid" if _key() else "free",
                "day": str(_budget["day"]) if _budget["day"] else None, "used": round(_budget["used"], 1),
                "by": {k: round(v, 1) for k, v in _budget["by"].items()}, "cap": DAILY_CAP,
                "exhausted": str(_budget["exhausted"]) if _budget["exhausted"] else None,
                "month": _month["month"], "month_used": round(_month["used"], 1),
                "month_by": {k: round(v, 1) for k, v in _month["by"].items()}, "month_cap": PAID_MONTHLY}


def restore(saved):
    """Seed today's (and this month's) counters from the DB copy after a redeploy (a fresh counter
    forgot the spend, 2026-11-28)."""
    now = _dt.datetime.now(_dt.timezone.utc)
    if saved and saved.get("month") == now.strftime("%Y-%m"):
        used = float(saved.get("month_used", 0.0))
        with _budget_lock:
            _month.update(month=saved["month"], used=used, by=dict(saved.get("month_by") or {}),
                          warned=[s for s in WARN_AT if used >= s * PAID_MONTHLY])
    today = str(now.date())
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
    key = _key()
    charge(params, priority)
    url, params = prepare("https://archive-api.open-meteo.com/v1/archive", params)
    r = requests.get(url, params=params, timeout=timeout)
    if not key:
        note(r)
    if r.status_code == 429:
        raise RateLimited(f"Open-Meteo archive 429: {r.text[:120]}")
    r.raise_for_status()
    return r


if __name__ == "__main__":
    if "--ledger-summary" in sys.argv and os.environ.get("OM_LEDGER"):
        cap = float(os.environ.get("OM_MONTHLY_CAP", 3_500_000))
        for m, v in sorted(ledger_summary(os.environ["OM_LEDGER"]).items()):
            print(f"{m}: {v['total']:.0f} of {cap:.0f} ({100 * v['total'] / cap:.1f}%)"
                  f"  by job {({k: round(x) for k, x in v['by_job'].items()})}"
                  f"  by priority {({k: round(x) for k, x in v['by_priority'].items()})}")
    else:
        print("usage: OM_LEDGER=/path/ledger.jsonl python -m data.open_meteo --ledger-summary")
