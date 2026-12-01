"""Fire-level structure-damage COUNTS for California fires before CAL FIRE's DINS point records (2013+).

No building locations exist for these fires; only incident-level totals. Two open sources:

1. ICS-209-PLUS v3 (St. Denis, Short, McConnell, Cook, Mietkiewicz, Buckland, Balch 2023,
   "All-hazards dataset mined from the US National Incident Management System 1999-2020",
   Scientific Data 10:112, doi:10.1038/s41597-023-01955-0; data: figshare 19858927 v3, CC BY 4.0,
   ics209plus-wildfire.zip -> ics209-plus-wf_incidents_1999to2020.csv).
   California (POO_STATE = CA) incidents that started 1999-2012 with STR_DESTROYED_TOTAL or
   STR_DAMAGED_TOTAL > 0. Counts are incident-report totals, not inspections.
2. CAL FIRE "Top 20 Most Destructive California Wildfires" (PDF dated 10/9/2025, structures
   destroyed), the rows before 2013, transcribed below.

  python -m data.structure_counts build --ics209-zip /path/to/ics209plus-wildfire.zip
"""
import argparse
import csv
import io
import json
import os
import zipfile

OUT = os.path.join(os.path.dirname(__file__), "structure_counts", "pre2013.json")
ICS_CSV = "ics209plus-wildfire/ics209-plus-wf_incidents_1999to2020.csv"
ICS_SOURCE = {
    "name": "ICS-209-PLUS (St. Denis et al. 2023, Scientific Data 10:112)",
    "url": "https://doi.org/10.6084/m9.figshare.19858927.v3",
    "license": "CC BY 4.0",
}
CALFIRE_SOURCE = {
    "name": "CAL FIRE, Top 20 Most Destructive California Wildfires (10/9/2025)",
    "url": "https://www.fire.ca.gov/our-impact/statistics",
}
# Rows from the CAL FIRE PDF with a start year before 2013 (name, month year, county, acres, structures destroyed).
CALFIRE_TOP20_PRE2013 = [
    ("TUNNEL", 1991, "Alameda", 1600, 2900),
    ("CEDAR", 2003, "San Diego", 273246, 2820),
    ("WITCH", 2007, "San Diego", 197990, 1650),
    ("OLD", 2003, "San Bernardino", 91281, 1003),
    ("JONES", 1999, "Shasta", 26200, 954),
]


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _float(v):
    try:
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


def build(ics_zip):
    fires = []
    with zipfile.ZipFile(ics_zip) as z, z.open(ICS_CSV) as raw:
        for r in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", errors="replace")):
            year = _int(r.get("START_YEAR"))
            destroyed, damaged = _int(r.get("STR_DESTROYED_TOTAL")), _int(r.get("STR_DAMAGED_TOTAL"))
            if r.get("POO_STATE") != "CA" or not (1999 <= year <= 2012) or destroyed + damaged == 0:
                continue
            fires.append({"name": (r.get("INCIDENT_NAME") or "").strip().upper(), "year": year,
                          "incident": r.get("INCIDENT_NUMBER") or None, "destroyed": destroyed, "damaged": damaged,
                          "lat": _float(r.get("POO_LATITUDE")), "lon": _float(r.get("POO_LONGITUDE")),
                          "acres": _int(r.get("FINAL_ACRES")) or None, "source": "ics209"})
    for name, year, county, acres, destroyed in CALFIRE_TOP20_PRE2013:
        fires.append({"name": name, "year": year, "county": county, "acres": acres, "destroyed": destroyed,
                      "damaged": None, "lat": None, "lon": None, "source": "calfire_top20"})
    fires.sort(key=lambda f: (f["year"], f["name"]))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"sources": {"ics209": ICS_SOURCE, "calfire_top20": CALFIRE_SOURCE},
                   "note": "Counts only: no building locations exist before CAL FIRE's 2013 DINS records.",
                   "fires": fires}, f, separators=(",", ":"))
    print(f"{len(fires)} fires -> {OUT} ({os.path.getsize(OUT)} bytes)")


def load():
    if not os.path.exists(OUT):
        return {"sources": {}, "fires": []}
    with open(OUT) as f:
        return json.load(f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--ics209-zip", required=True)
    a = ap.parse_args()
    build(a.ics209_zip)
