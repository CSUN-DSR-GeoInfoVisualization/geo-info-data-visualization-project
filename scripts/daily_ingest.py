"""Daily ingest runner. The workflow commits both datasets and retry dates together."""
import csv
import datetime as dt
import json
import os
import sys
from pathlib import Path
import urllib.request

QUEUE = Path(".github/ingest-retries.txt")
STATUS = QUEUE.with_name("ingest-retry-status.json")
BASE = "https://firescope-api.onrender.com/api/internal/ml"


def post(path, body=None):
    request = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body else None,
        method="POST", headers={"X-Internal-Token": os.environ["INGEST_TOKEN"], "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=300))


def alert(subject, details):
    if os.environ.get("INGEST_NOTICE"):
        with Path(os.environ["INGEST_NOTICE"]).open("a") as f:
            print(json.dumps({"subject": subject, "details": details}), file=f)
        return
    try:
        post("/alert", {"subject": subject, "message": json.dumps(details, indent=2)})
    except Exception as exc:
        print("alert send failed", type(exc).__name__)


def report(age):
    """Send one incident after the dataset commit, including any staleness alarm."""
    path = Path(os.environ["INGEST_NOTICE"])
    notices = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    if age >= 2:
        notices.insert(0, {"subject": f"training data stalled {age} days",
                           "details": f"california_matched.csv has not grown in {age} calendar days."})
    if not notices:
        return
    details = {"incidents": notices, "pending_dates": QUEUE.read_text().splitlines()}
    if os.environ.get("GITHUB_RUN_ID"):
        details["run"] = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    # A send failure must fail this step so the separate failure notifier takes over.
    post("/alert", {"subject": notices[0]["subject"], "message": json.dumps(details, indent=2)})


def describe(data):
    # Only report controlled failure categories. Raw upstream URLs can contain credentials.
    summary = {k: data.get(k) for k in ("fires_seen", "count", "candidates", "dropped",
               "cross_source_dropped", "quality_ok", "fetch_failed", "truncated")}
    failures = data.get("fetch_failed_detail") or []
    if data.get("blocked_dates"):
        summary.update(latest_imagery=data["latest_imagery"], blocked_dates=data["blocked_dates"])
    if data.get("imagery_blocked"):
        summary["reason"] = "No Aqua composite within 32 days in either catalog. Dates queued for retry."
    elif failures:
        summary["reason"] = next((f["category"] for f in failures if f.get("category")), "feature fetch failed")
    elif not data.get("rows"):
        summary["reason"] = ("no detections" if not data.get("fires_seen") else
                             "no eligible detections" if data.get("candidates") == 0 else
                             "weather sources disagreed" if data.get("cross_source_dropped") else
                             "row quality checks failed" if data.get("dropped") else "no complete pairs")
    return summary


def store(data):
    rows, cols = data.get("rows", []), data.get("columns", [])
    dropped = (data.get("dropped_detail") or []) + (data.get("cross_source_detail") or [])
    if dropped:
        path = Path("backend/ml/training_data/quarantine.csv")
        new = not path.exists()
        with path.open("a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["lat", "lon", "reason"])
            if new:
                writer.writeheader()
            writer.writerows(dropped)
    if not rows:
        return
    # Daily rows go to both datasets: the original matched set and the Weather
    # App Plan set. Each is de-duplicated on its own (lat, lon, acq_date): a
    # >=2-day FIRMS window re-returns detections already captured.
    for path in ("backend/ml/training_data/california_matched.csv",
                 "backend/ml/training_data/weather_app_plan/california_weatherapp.csv"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        exists = os.path.exists(path)
        seen = set()
        if exists:
            with open(path, newline="") as f:
                for r in csv.DictReader(f):
                    seen.add((r.get("lat"), r.get("lon"), r.get("acq_date")))
        new_rows = []
        for r in rows:
            key = (str(r.get("lat")), str(r.get("lon")), str(r.get("acq_date")))
            if key not in seen:
                seen.add(key)
                new_rows.append(r)
        # Each file keeps its own header: the matched set has no provenance columns.
        fields = cols
        if exists:
            with open(path, newline="") as f:
                fields = next(csv.reader(f))
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            if not exists:
                w.writeheader()
            for r in new_rows:
                w.writerow({c: r.get(c) for c in fields})
        print(f"ingest returned {len(rows)} rows; appended {len(new_rows)} new -> {path}")


def complete_days(data):
    """Require a prior-year control at the exact coordinates before clearing a retry."""
    if data.get("quality_ok") is not True or not data.get("rows"):
        return set()
    controls = {(r["lat"], r["lon"], r["acq_date"]) for r in data["rows"] if r["fire"] == 0}
    days = set()
    for r in data["rows"]:
        if r["fire"] != 1:
            continue
        day = dt.date.fromisoformat(r["acq_date"])
        try:
            prior = day.replace(year=day.year - 1)
        except ValueError:
            prior = day.replace(year=day.year - 1, day=28)
        if (r["lat"], r["lon"], str(prior)) in controls:
            days.add(str(day))
        else:
            return set()
    return days


def retry_status(data, day):
    if day in data.get("blocked_dates", []) or data.get("imagery_blocked"):
        return "imagery_unavailable"
    if data.get("fetch_failed"):
        return "fetch_failed"
    if data.get("truncated"):
        return "budget_exhausted"
    return "incomplete"


def check_freshness(today):
    """A backfill commit can be new while the newest usable observation is old."""
    def keys(path):
        with open(path, newline="") as f:
            return {(r["lat"], r["lon"], r["acq_date"], r["fire"]) for r in csv.DictReader(f)}

    root = Path("backend/ml/training_data")
    shared = keys(root / "california_matched.csv") & keys(root / "weather_app_plan/california_weatherapp.csv")
    dates = []
    for lat, lon, stamp, label in shared:
        if label != "1":
            continue
        day = dt.date.fromisoformat(stamp)
        prior = day.replace(year=day.year - 1, day=28 if stamp.endswith("-02-29") else day.day)
        if day <= today and (lat, lon, str(prior), "0") in shared:
            dates.append(day)
    latest = max(dates, default=None)
    print("Latest matched fire and control in both datasets:", latest, "UTC check date:", today)
    # Six-day archival lag, then the same two missed days as the growth watchdog.
    if latest is None or (today - latest).days >= 8:
        print("::error::No recent matched observation shared by both training datasets")
        return False
    return True


def run():
    scheduled = os.environ.get("GITHUB_EVENT_NAME") == "schedule"
    start = os.environ.get("INGEST_DATE", "")
    base = int(os.environ.get("INGEST_DAYS", "2"))
    suffix = f"&date={dt.date.fromisoformat(start)}" if start else ""
    attempts = []
    data = None
    # Store controlled categories only. Upstream exception text can contain URLs and keys.
    missed = {}
    for days in [base] + [d for d in (3, 4) if d > base]:
        try:
            data = post(f"/ingest?days={days}{suffix}")
        except Exception as exc:
            attempts.append({"days": days, "error": type(exc).__name__, "status": getattr(exc, "code", None)})
            continue
        attempts.append({"days": days, **describe(data)})
        for day in data.get("retry_dates", []):
            missed[day] = retry_status(data, day)
        if data.get("rows") or data.get("imagery_blocked"):
            break

    print("Ingest attempts", json.dumps(attempts))
    if data is None:
        alert("daily ingest: all FIRMS attempts errored", attempts)
        # Same six-day observation lag as routes.ml_ingest.INGEST_LAG_DAYS.
        missed[str(dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=6))] = "transport_error"
    else:
        rows = data.get("rows", [])
        if rows and (not data.get("fire_rows") or not data.get("nofire_rows")):
            alert("daily ingest: only one class returned", attempts)
        if not rows or data.get("quality_ok") is False:
            alert("daily ingest produced no usable data" if not rows else "daily ingest quality_ok=false", attempts)
        store(data)

    if not scheduled:
        return
    recovered = complete_days(data or {})
    if data and (data.get("fetch_failed") or data.get("truncated")):
        recovered.difference_update(data.get("retry_dates", []))
    pending = [d for d in QUEUE.read_text().splitlines() if d and d not in recovered]
    status = json.loads(STATUS.read_text()) if STATUS.exists() else {}
    status.update(missed)
    # Catch up a second date only after a successful recovery. Stop at the first failure.
    providers_available = data is not None and (data.get("rows") or not data.get("fetch_failed"))
    # Older dates may be ready even while today's whole window is unavailable.
    latest = (data or {}).get("latest_imagery")
    limit = dt.date.fromisoformat(latest) + dt.timedelta(days=32) if latest else None
    if limit is not None:
        for d in pending:
            if dt.date.fromisoformat(d) > limit:
                status[d] = "imagery_unavailable"
            elif status.get(d) == "imagery_unavailable" and d not in missed:
                status[d] = "awaiting_retry"
    eligible = [d for d in pending if d not in missed and (limit is None or dt.date.fromisoformat(d) <= limit)]
    for day in eligible[:2] if providers_available else []:
        pending.remove(day)
        try:
            retry = post(f"/ingest?days=1&date={dt.date.fromisoformat(day)}")
        except Exception as exc:
            print("::warning::Ingest retry failed", day, type(exc).__name__)
            retry = {}
            status[day] = "transport_error"
        else:
            status[day] = retry_status(retry, day)
        if complete_days(retry) == {day} and retry.get("fire_rows") == retry.get("nofire_rows"):
            # Retain validated pairs even if a later lookup ran out of time.
            # Both files deduplicate the same pairs when this date returns.
            store(retry)
            if not retry.get("fetch_failed") and not retry.get("truncated"):
                recovered.add(day)
                print("Recovered", day)
                continue
        print("::warning::Still pending", day, json.dumps(describe(retry)))
        pending.append(day)
        break
    pending.extend(sorted(missed.keys() - recovered - set(pending)))
    backlog = {d: status.get(d, "awaiting_retry") for d in pending}
    STATUS.write_text(json.dumps(backlog, indent=2, sort_keys=True) + "\n")
    print("Pending ingest dates", json.dumps(backlog))
    QUEUE.write_text("".join(day + "\n" for day in pending))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--freshness"]:
        sys.exit(0 if check_freshness(dt.datetime.now(dt.timezone.utc).date()) else 1)
    if sys.argv[1:2] == ["--report"]:
        report(int(sys.argv[2]))
    else:
        run()
