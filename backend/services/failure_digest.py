"""Email the owner every failure the API logs, as one digest per hour.

Every data-source failure, fallback (backup source, IDW interpolation), rate limit
and unhandled exception in this codebase is already logged at WARNING or ERROR.
This collects those records, groups repeats (numbers normalised, so 96 identical
429s become one "x96" line), and emails the group once an hour, plus once more on
shutdown so a redeploy doesn't lose the buffer. One process (gunicorn runs a
single worker with threads), so one flusher.
"""
import atexit
import collections
import logging
import os
import re
import threading
import time

DIGEST_SECONDS = 3600
PERSIST_SECONDS = 300   # failure_log rows land every 5 minutes (readable via /api/internal/failure-log)
RETAIN_DAYS = 30

_lock = threading.Lock()
_counts = collections.Counter()
_samples = {}
_ranges = {}
_masked_tiles = set()
_mask_checks = set()
_MASK_KEY = "WARNING [data.features] cached EVI mask — falling back to IDW"
_MASKED = "Cached EVI fallbacks"
_FRESH = "Fresh EVI lookup failures"
# Only the negative-cache message carries a check date. Match before number normalization.
_MASK_HIT = re.compile(
    r"live evi lookup failed at (-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?): "
    r"no valid EVI at \1,\2 \(known masked tile, checked (\d{4}-\d{2}-\d{2})\) — falling back to IDW"
)
_since = time.time()
_log = collections.Counter()   # same records, drained into the failure_log table
_log_samples = {}
_installed = False
_worker = None
_app = None


# Credentials that upstream error messages embed in URLs (query keys, FIRMS'
# 32-character path key) must never reach an email.
_SECRET = re.compile(r"((?:api_?key|key|token|access_token|map_key|password|secret)=)[^&\s'\"]+", re.I)
_PATH_KEY = re.compile(r"/[0-9a-f]{32}/")
# Also stored in failure_log (2026-11-28): strip anything that would help an attacker even
# if the log leaked: credentials in DB URLs, bearer tokens, JWTs, email addresses, long tokens.
_DB_URL = re.compile(r"\b([a-z][a-z0-9+]*://)[^/\s:@]+:[^@\s]+@", re.I)
_BEARER = re.compile(r"\b(bearer\s+)[A-Za-z0-9._~+/=-]+", re.I)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_LONG = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b")


def redact(msg):
    msg = _PATH_KEY.sub("/***/", _SECRET.sub(r"\1***", msg))
    msg = _DB_URL.sub(r"\1***@", msg)
    msg = _BEARER.sub(r"\1***", msg)
    msg = _JWT.sub("***", msg)
    msg = _EMAIL.sub("***@***", msg)
    return _LONG.sub("***", msg)


class _Collector(logging.Handler):
    def emit(self, record):
        if record.name == __name__:
            return  # never digest our own send failures (would loop)
        if record.name == "googleapiclient.http" and "before retry" in record.getMessage():
            return  # a retry in progress; if every retry fails, our own code logs the failure
        if record.name == "urllib3.connectionpool" and "Connection pool is full" in record.getMessage():
            return  # not a failure: the request succeeded, its connection just isn't kept for reuse
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        if record.exc_info and record.exc_info[1] is not None:  # logger.exception: say what actually failed
            msg += f" ({type(record.exc_info[1]).__name__}: {record.exc_info[1]})"
        msg = redact(msg)
        key = f"{record.levelname} [{record.name}] " + re.sub(r"-?\d+(\.\d+)?", "N", msg)[:180]
        hit = (record.name == "data.features" and record.levelno == logging.WARNING
               and _MASK_HIT.fullmatch(msg))
        if hit:
            from data.live_evi_gee import _tile
            tile = _tile(float(hit[1]), float(hit[2]))
        with _lock:
            _log[key] += 1
            _log_samples.setdefault(key, msg[:500])
            if hit:
                _masked_tiles.add(tile)
                _mask_checks.add(hit[3])
                key = _MASK_KEY
            first, last = _ranges.get(key, (record.created, record.created))
            _ranges[key] = min(first, record.created), max(last, record.created)
            _counts[key] += 1
            _samples.setdefault(key, msg[:500])


def _section(key):
    if key.startswith("ERROR ") or key.startswith("CRITICAL "):
        return "Failures and timeouts"
    if key.startswith("WARNING [services.cache] endpoint_cache ops_"):
        if " refresh pending (" in key:
            return "Recovery started (outcome unconfirmed)"
        if " refresh confirmed (" in key:
            return "Confirmed on-demand cache refreshes"
        if " refresh degraded (" in key:
            return "Degraded or cached inputs"
    if key == _MASK_KEY:
        return _MASKED
    if key.startswith("WARNING [data.features] live evi lookup failed") and "known masked tile" not in key:
        return _FRESH
    if "GLM listing recovered" in key:
        return "Confirmed retry recoveries"
    if "recovered via Open-Meteo archive" in key:
        return "Confirmed backup retrievals"
    if "grid backstop:" in key or "using ORNL" in key or "using Open-Meteo archive" in key:
        return "Recovery started (outcome unconfirmed)"
    if any(term in key for term in ("falling back to IDW", "using cached value", "serving its last good",
                                    "terrain only", "known masked tile")):
        return "Degraded or cached inputs"
    if any(term in key for term in ("failed", "timed out", "unavailable", "POWER rate limited")):
        return "Failures and timeouts"
    return "Other warnings"


def _utc(timestamp):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(timestamp))


def flush(shutdown=False):
    """Send whatever has been collected; no-op when nothing failed."""
    global _since
    with _lock:
        start, end = _since, time.time()
        _since = end
        ranges = dict(_ranges)
        _ranges.clear()
        tiles = len(_masked_tiles)
        checks = sorted(_mask_checks)
        _masked_tiles.clear()
        _mask_checks.clear()
        items = _counts.most_common()
        samples = dict(_samples)
        _counts.clear()
        _samples.clear()
    if not items:
        return
    total = sum(n for _, n in items)
    groups = collections.defaultdict(list)
    for key, count in items:
        groups[_section(key)].append((key, count))
    commit = os.getenv("RENDER_GIT_COMMIT", "")
    release = commit[:8] if re.fullmatch("[0-9a-fA-F]{7,40}", commit) else "unknown"
    reason = "worker shutdown" if shutdown else "scheduled"
    sections = [f"Worker report ({reason}) · release {release}\n"
                f"Reporting period (UTC)  {_utc(start)} to {_utc(end)}\n"
                "Times below show the first and last events in each group (UTC)."]
    if shutdown:
        sections.append("This worker is exiting. These events occurred before it stopped.")
    for title in ("Failures and timeouts", _FRESH, _MASKED, "Degraded or cached inputs", "Recovery started (outcome unconfirmed)",
                  "Confirmed backup retrievals", "Confirmed retry recoveries",
                  "Confirmed on-demand cache refreshes", "Other warnings"):
        group = groups.get(title)
        if not group:
            continue
        count = sum(n for _, n in group)
        lines = []
        if title == _MASKED and checks:
            dates = checks[0] if len(checks) == 1 else f"{checks[0]} to {checks[-1]}"
            lines.append(f"{tiles} distinct tile{'s' if tiles != 1 else ''} · checked {dates}\n"
                         "Each fallback reused a cached empty pixel with no new provider request.")
        for k, n in group:
            first, last = ranges[k]
            lines.append(f"x{n}  {k}\n    {_utc(first)} to {_utc(last)}\n    e.g. {samples[k]}")
        sections.append(f"{title} ({count})\n" + "\n\n".join(lines))
    body = "\n\n".join(sections)
    from routes.ml_ingest import _send_alert_email
    cached = sum(n for _, n in groups.get(_MASKED, ()))
    subject = f"{total} failures/fallbacks ({len(items)} kinds) since the last report"
    refreshed = sum(n for _, n in groups.get("Confirmed on-demand cache refreshes", ()))
    pending = sum(n for key, n in groups.get("Recovery started (outcome unconfirmed)", ())
                  if " refresh pending (" in key)
    if refreshed or cached or pending:
        other = total - refreshed - cached - pending
        parts = []
        if other:
            parts.append(f"{other} failure/fallback{'s' if other != 1 else ''}")
        if cached:
            parts.append(f"{cached} cached EVI fallback{'s' if cached != 1 else ''}")
        if pending:
            parts.append(f"{pending} pending refresh{'es' if pending != 1 else ''}")
        if refreshed:
            parts.append(f"{refreshed} confirmed refresh{'es' if refreshed != 1 else ''}")
        subject = ", ".join(parts)
    _, err = _send_alert_email(f"{subject} ({reason}, {release})", body)
    if err:
        logging.getLogger(__name__).error("failure digest email failed: %s", err)


def persist():
    """Write the records collected since the last call to failure_log; prune past RETAIN_DAYS."""
    if _app is None:
        return
    with _lock:
        items = list(_log.items())
        samples = dict(_log_samples)
        _log.clear()
        _log_samples.clear()
    if not items:
        return
    import datetime as dt
    from models import db, FailureLog
    with _app.app_context():
        try:
            for key, n in items:
                level, rest = key.split(" ", 1)
                logger_name = rest[1:rest.index("]")] if rest.startswith("[") and "]" in rest else ""
                db.session.add(FailureLog(level=level, logger=logger_name[:80], pattern=key[:200],
                                          sample=samples.get(key, ""), count=n))
            cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=RETAIN_DAYS)
            FailureLog.query.filter(FailureLog.at < cutoff).delete()
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logging.getLogger(__name__).error("failure log write failed: %s", e)


def save_open_meteo_budget():
    """Keep today's Open-Meteo spend in the DB so a redeploy does not reset it."""
    if _app is None:
        return
    from data import open_meteo
    snap = open_meteo.snapshot()
    if not snap["day"]:
        return
    with _app.app_context():
        try:
            from routes.research import _save_cache_to_db
            _save_cache_to_db("om_budget", snap)
        except Exception as e:
            logging.getLogger(__name__).error("open-meteo budget save failed: %s", e)


def _loop():
    last_mail = time.time()
    while True:
        time.sleep(PERSIST_SECONDS)
        try:
            persist()
            save_open_meteo_budget()
            if time.time() - last_mail >= DIGEST_SECONDS:
                last_mail = time.time()
                flush()
        except Exception as e:  # the digest itself must never die silently
            logging.getLogger(__name__).error("failure digest flush crashed: %s", e)


def _ensure_worker():
    """A fork inherits the installed handler but loses background threads."""
    global _worker
    pid = os.getpid()
    try:
        with _lock:
            if _worker and _worker[0] == pid and _worker[1].is_alive():
                return
            thread = threading.Thread(target=_loop, daemon=True, name="failure-digest")
            thread.start()
            _worker = pid, thread
    except RuntimeError:
        logging.getLogger(__name__).exception("could not start digest worker")
        return
    logging.getLogger(__name__).info("failure digest running in worker %s", pid)


def install(app=None):
    global _installed, _app
    if _installed:
        return
    _installed = True
    _app = app
    logging.getLogger().addHandler(_Collector(level=logging.WARNING))
    if app is not None and app.testing:
        return  # Tests collect warnings and explicitly flush to a stubbed sender.
    if app is None:
        _ensure_worker()
    else:
        app.before_request(_ensure_worker)
    atexit.register(flush, shutdown=True)
    atexit.register(persist)  # LIFO: the shutdown buffer is written to failure_log, then emailed
    atexit.register(save_open_meteo_budget)
    if app is not None:  # a redeploy continues today's Open-Meteo count instead of starting at 0
        try:
            with app.app_context():
                from routes.research import _load_cache_from_db
                from data import open_meteo
                open_meteo.restore((_load_cache_from_db("om_budget") or {}).get("data"))
        except Exception as e:
            logging.getLogger(__name__).error("open-meteo budget restore failed: %s", e)
