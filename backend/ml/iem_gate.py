"""One gate for every request this machine sends to IEM (mesonet.agron.iastate.edu), 2026-12-06.

Why: IEM answered "429 Too Many Requests" 15 times on 2026-12-06 while four of our jobs hit it at once, the scripts kept
retrying, and by ~11:30 the campus firewall dropped our traffic. Every local script now goes through this gate, installed
for the whole local venv by its sitecustomize.py (Render and GitHub runners do not load it):

  * one request at a time across all processes and threads (file lock), at least MIN_GAP seconds apart;
  * at most DAILY_MAX requests a day;
  * a 429 or 403, or 3 connection failures in a row, STOPS all IEM requests until the next 09:00 Pacific;
  * every request is logged (ledger.jsonl), like the Open-Meteo ledger.

A stopped gate ends the calling script (SystemExit, which retry loops do not catch) so nothing retries against a block.
Scripts with a fallback check stopped() first (ml.station_truth -> NOAA GHCN-hourly, Red Flag -> NWS API).

  python -m ml.iem_gate status | stop "reason" | clear
"""
import datetime as dt
import fcntl
import json
import os
import time
from zoneinfo import ZoneInfo

HOST = "mesonet.agron.iastate.edu"
DIR = os.path.expanduser("~/firescope_backfill/iem_gate")
MIN_GAP, DAILY_MAX, MAX_FAILS = 15.0, 2000, 3  # 15 s since 2026-12-13: IEM 429s on 12-11, 12-12, 12-13 at 5 s
PACIFIC = ZoneInfo("America/Los_Angeles")


def _p(name):
    return os.path.join(DIR, name)


def _now():
    return dt.datetime.now(PACIFIC)


def _read(name, default):
    try:
        return json.load(open(_p(name)))
    except (OSError, ValueError):
        return default


def stopped():
    """(until, reason) while IEM requests are stopped, else None."""
    s = _read("stop.json", None)
    if s and _now() < dt.datetime.fromisoformat(s["until"]):
        return s["until"], s["reason"]
    return None


def stop(reason, until=None):
    """Stop all IEM requests until `until` (default: the next 09:00 Pacific, before the daily job)."""
    if until is None:
        n = _now()
        until = n.replace(hour=9, minute=0, second=0, microsecond=0)
        if until <= n:
            until += dt.timedelta(days=1)
    os.makedirs(DIR, exist_ok=True)
    json.dump({"until": until.isoformat(), "reason": reason, "set": _now().isoformat(timespec="seconds")}, open(_p("stop.json"), "w"))
    print(f"!! IEM gate STOPPED until {until:%Y-%m-%d %H:%M} Pacific: {reason}", flush=True)


def _log(rec):
    with open(_p("ledger.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")


def _today_count():
    n, day = 0, str(_now().date())
    try:
        for line in open(_p("ledger.jsonl")):
            n += line.startswith('{"t": "' + day)
    except OSError:
        pass
    return n


def _guard(send, method, url, **kw):
    import requests
    if HOST not in str(url):
        return send(method, url, **kw)
    s = stopped()
    if s:
        raise SystemExit(f"IEM gate: stopped until {s[0][:16]} ({s[1]}); no IEM request sent")
    os.makedirs(DIR, exist_ok=True)
    with open(_p("lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)  # one IEM request at a time on this machine
        if stopped():  # another process may have stopped it while we waited
            raise SystemExit("IEM gate: stopped while waiting; no IEM request sent")
        if _today_count() >= DAILY_MAX:
            raise SystemExit(f"IEM gate: daily limit {DAILY_MAX} reached; no IEM request sent")
        wait = MIN_GAP - (time.time() - _read("last.json", {"t": 0})["t"])
        if wait > 0:
            time.sleep(wait)
        t0 = time.time()
        json.dump({"t": t0}, open(_p("last.json"), "w"))
        rec = {"t": _now().isoformat(timespec="seconds"), "path": str(url).split(HOST, 1)[-1][:120], "pid": os.getpid()}
        try:
            r = send(method, url, **kw)
        except (requests.ConnectionError, requests.Timeout) as e:
            fails = _read("fails.json", {"n": 0})["n"] + 1
            json.dump({"n": fails}, open(_p("fails.json"), "w"))
            _log({**rec, "status": type(e).__name__, "s": round(time.time() - t0, 1)})
            if fails >= MAX_FAILS:
                stop(f"{fails} connection failures in a row ({type(e).__name__})")
                raise SystemExit("IEM gate: stopped after repeated connection failures") from e
            raise
        json.dump({"n": 0}, open(_p("fails.json"), "w"))
        _log({**rec, "status": r.status_code, "s": round(time.time() - t0, 1)})
        if r.status_code in (429, 403):
            stop(f"IEM answered {r.status_code}")
            raise SystemExit(f"IEM gate: IEM answered {r.status_code}; all IEM requests stopped")
        return r


def install():
    """Route every requests call through the gate (idempotent)."""
    import requests.sessions as S
    if getattr(S.Session.request, "_iem_gate", False):
        return
    orig = S.Session.request

    def request(self, method, url, *a, **kw):
        return _guard(lambda m, u, **k: orig(self, m, u, *a, **k), method, url, **kw)
    request._iem_gate = True
    S.Session.request = request


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "stop":
        stop(sys.argv[2] if len(sys.argv) > 2 else "manual stop")
    elif cmd == "clear":
        os.path.exists(_p("stop.json")) and os.rename(_p("stop.json"), _p(f"stop_cleared_{int(time.time())}.json"))
        json.dump({"n": 0}, open(_p("fails.json"), "w")) if os.path.isdir(DIR) else None
        print("IEM gate cleared")
    s = stopped()
    print(f"IEM gate: {'STOPPED until ' + s[0][:16] + ' (' + s[1] + ')' if s else 'open'}; requests today {_today_count()}"
          f" of {DAILY_MAX}; gap {MIN_GAP:.0f} s")
