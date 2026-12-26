"""Daily ingest runner. The workflow commits both datasets and retry dates together."""
import csv
import datetime as dt
import json
import os
from pathlib import Path
import urllib.request

QUEUE = Path(".github/ingest-retries.txt")
BASE = "https://firescope-api.onrender.com/api/internal/ml"


def post(path, body=None):
    request = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body else None,
        method="POST", headers={"X-Internal-Token": os.environ["INGEST_TOKEN"], "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=300))


def alert(subject, details):
    try:
        post("/alert", {"subject": subject, "message": json.dumps(details, indent=2)})
    except Exception as exc:
        print("alert send failed", type(exc).__name__)


def describe(data):
    # Only report controlled failure categories. Raw upstream URLs can contain credentials.
    summary = {k: data.get(k) for k in ("fires_seen", "count", "candidates", "dropped",
               "cross_source_dropped", "quality_ok", "fetch_failed", "truncated")}
    failures = data.get("fetch_failed_detail") or []
    if failures:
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


def run():
    scheduled = os.environ.get("GITHUB_EVENT_NAME") == "schedule"
    start = os.environ.get("INGEST_DATE", "")
    base = int(os.environ.get("INGEST_DAYS", "2"))
    suffix = f"&date={dt.date.fromisoformat(start)}" if start else ""
    attempts = []
    data = None
    missed = set()
    for days in [base] + [d for d in (3, 4) if d > base]:
        try:
            data = post(f"/ingest?days={days}{suffix}")
        except Exception as exc:
            attempts.append({"days": days, "error": type(exc).__name__, "status": getattr(exc, "code", None)})
            continue
        attempts.append({"days": days, **describe(data)})
        missed.update(data.get("retry_dates", []))
        if data.get("rows"):
            break

    print("Ingest attempts", json.dumps(attempts))
    if data is None:
        alert("daily ingest: all FIRMS attempts errored", attempts)
        # Same six-day observation lag as routes.ml_ingest.INGEST_LAG_DAYS.
        missed.add(str(dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=6)))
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
    pending = [d for d in QUEUE.read_text().splitlines() if d and d not in recovered]
    # Retry one earlier date. Rotate failures so a persistent gap cannot block later ones.
    providers_available = data is not None and (data.get("rows") or not data.get("fetch_failed"))
    if pending and providers_available:
        day = pending.pop(0)
        try:
            retry = post(f"/ingest?days=1&date={dt.date.fromisoformat(day)}")
        except Exception as exc:
            print("::warning::Ingest retry failed", day, type(exc).__name__)
            retry = {}
        if complete_days(retry) == {day} and retry.get("fire_rows") == retry.get("nofire_rows"):
            store(retry)
            recovered.add(day)
            print("Recovered", day)
        else:
            print("::warning::Still pending", day, json.dumps(describe(retry)))
            pending.append(day)
    pending.extend(sorted(missed - recovered - set(pending)))
    QUEUE.write_text("".join(day + "\n" for day in pending))


if __name__ == "__main__":
    run()
