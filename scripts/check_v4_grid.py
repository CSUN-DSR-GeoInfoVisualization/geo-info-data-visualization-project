"""Read-only monitoring of the published grid. No labels, rebuilds or notification POSTs."""
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path


def check(status, expected, now, rows=None):
    issues = []
    v4 = (status.get("v39_shadow") or {}).get("v4") or {}
    total = status.get("tiles", 0)
    print("Grid", status.get("built_at"), status.get("model"), v4.get("version"),
          "served", v4.get("tiles_served"), "of", total, "mean input fill", status.get("inputs_filled_mean"))
    if status.get("model") != "v4.0" or v4.get("version") != expected:
        issues.append(f"Expected v4.0 grid from {expected}. Check fallback or release mismatch.")
    if not total or v4.get("tiles_served") != total or v4.get("tiles_scored") != total:
        issues.append("Incomplete v4 scoring or serving coverage.")
    # Same UTC slots as risk-grid.yml, including the previous evening before 14 UTC.
    slot = now.replace(hour=22 if now.hour >= 22 or now.hour < 14 else 14, minute=0, second=0, microsecond=0)
    if now.hour < 14:
        slot -= timedelta(days=1)
    built = datetime.fromisoformat(status["built_at"]) if status.get("built_at") else None
    if not built or not slot <= built <= now:
        issues.append("Grid timestamp outside the current build slot.")
    lightning = v4.get("lightning") or {}
    for key in ("spc_known", "station_known"):
        if not lightning.get(key):
            issues.append(f"No lightning coverage reported for {key}.")
    night = v4.get("night_thunder") or {}
    if night.get("error") or not night.get("stations_known"):
        issues.append("Overnight station thunder unavailable.")
    if rows is None:
        return issues

    required = ("slope", "southness", "fm100", "fm1000", "lightning_risk", "night_thunder_150",
              "official_erc", "official_bi", "rfw_event")
    # Report satellite coverage separately from the existing warning policy.
    fields = required + ("evi", "veg_anom")
    seen, filled = set(), Counter()
    bad = count = 0
    for row in rows:
        count += 1
        seen.add((row["lat"], row["lon"]))
        filled.update(k for k in fields if row.get(k) not in (None, "", "nan"))
        try:
            p, pct = float(row["probability"]), float(row["percentile"])
            valid = (row["built_at"] == status.get("built_at") and row["model"] == "v4.0"
                     and row["v4_model"] == expected and 0 <= p <= 1 and 0 <= pct <= 100
                     and p == float(row["v4_probability"]) and pct == float(row["v4_percentile"]))
        except (ValueError, TypeError, KeyError):
            valid = False
        bad += not valid
    if len(seen) != total or count != total or bad:
        issues.append(f"Grid/export mismatch: {count} rows, {len(seen)} distinct tiles, {bad} invalid or mismatched.")
    print("Nonblank tiles", {k: filled[k] for k in fields})
    missing = [k for k in required if not filled[k]]
    if missing:
        issues.append("No tile values for " + ", ".join(missing))
    return issues


if __name__ == "__main__":
    switch = Path(__file__).resolve().parents[1] / "backend/ml/models/v4_shadow.json"
    expected = json.loads(switch.read_text())["version"]
    status = json.load(sys.stdin)
    now = datetime.now(timezone.utc)
    if len(sys.argv) > 1:
        with open(sys.argv[1], newline="") as f:
            issues = check(status, expected, now, csv.DictReader(f))
    else:
        issues = check(status, expected, now)
    for issue in issues:
        print("::warning::" + issue)
