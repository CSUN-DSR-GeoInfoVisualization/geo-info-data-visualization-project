"""Build backend/data/ops/transmission_ca.json once, offline (served by /api/ops/transmission-lines).

The same two transmission sources the model's power-line input uses (backend/ml/power_lines.py):
  cec    California Energy Commission, California Electric Transmission Lines (state);
         terms: https://www.energy.ca.gov/conditions-of-use
  hifld  DHS HIFLD Electric Power Transmission Lines (federal, public domain; HIFLD Open closed
         2025-08-26, layer still served; frozen copy DataLumos DOI 10.3886/E240591V1)

Geometry is generalized on the server (maxAllowableOffset ~110 m) and rounded to 4 decimals (~10 m):
web display only.

  python scripts/build_ops_transmission.py
"""
import datetime as dt
import gzip
import json
import os
import sys

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ml.power_lines import ARCGIS, CA_BBOX  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "..", "backend", "data", "ops", "transmission_ca.json")
OFFSET_DEG = 0.001
FIELDS = {"cec": "Name,kV,Owner,Status,Type", "hifld": "OWNER,VOLTAGE,VOLT_CLASS,STATUS,TYPE"}
LICENSE = {"cec": "California Energy Commission conditions of use (https://www.energy.ca.gov/conditions-of-use)",
           "hifld": "US Government work, public domain (DHS HIFLD)"}


def volt_class(kv):
    """HIFLD's voltage classes, applied to a kV number."""
    if kv is None or kv <= 0:
        return "NOT AVAILABLE"
    return ("UNDER 100" if kv < 100 else "100-161" if kv <= 161 else "220-287" if kv <= 287
            else "345" if kv <= 345 else "500" if kv <= 500 else "735 AND ABOVE")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _lines(geom):
    if not geom:
        return []
    parts = [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]
    out = []
    for part in parts:
        pts = []
        for x, y in part:
            p = [round(x, 4), round(y, 4)]
            if not pts or p != pts[-1]:
                pts.append(p)
        if len(pts) >= 2:
            out.append(pts)
    return out


def fetch(name):
    feats, off = [], 0
    while True:
        r = requests.get(f"{ARCGIS[name]}/query", timeout=120, params={
            "where": "1=1", "geometry": ",".join(map(str, CA_BBOX)), "geometryType": "esriGeometryEnvelope",
            "inSR": 4326, "outSR": 4326, "spatialRel": "esriSpatialRelIntersects", "outFields": FIELDS[name],
            "maxAllowableOffset": OFFSET_DEG, "returnGeometry": "true", "resultOffset": off,
            "resultRecordCount": 2000, "f": "geojson"})
        r.raise_for_status()
        page = r.json().get("features", [])
        for f in page:
            p, parts = f.get("properties") or {}, _lines(f.get("geometry"))
            if not parts:
                continue
            if name == "cec":
                kv = _num(p.get("kV"))
                row = {"name": p.get("Name"), "owner": p.get("Owner"), "kv": kv, "volt_class": volt_class(kv),
                       "status": p.get("Status"), "type": p.get("Type")}
            else:
                kv = _num(p.get("VOLTAGE"))
                kv = kv if kv and kv > 0 else None  # HIFLD uses -999999 for unknown
                row = {"name": None, "owner": p.get("OWNER"), "kv": kv, "volt_class": p.get("VOLT_CLASS") or volt_class(kv),
                       "status": p.get("STATUS"), "type": p.get("TYPE")}
            row["source"] = name
            row["geometry"] = {"type": "LineString", "coordinates": parts[0]} if len(parts) == 1 else \
                {"type": "MultiLineString", "coordinates": parts}
            feats.append(row)
        if len(page) < 2000:
            return feats
        off += len(page)


def main():
    out = {"built": dt.date.today().isoformat(), "simplify_deg": OFFSET_DEG, "sources": {}, "features": []}
    for name in ("cec", "hifld"):
        feats = fetch(name)
        out["sources"][name] = {"url": ARCGIS[name], "license": LICENSE[name], "count": len(feats)}
        out["features"] += feats
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    body = json.dumps(out, separators=(",", ":"))
    with open(OUT, "w") as fh:
        fh.write(body)
    print(f"{len(out['features'])} lines {out['sources']} -> {OUT}: {len(body)} bytes, "
          f"{len(gzip.compress(body.encode()))} gzipped")


if __name__ == "__main__":
    main()
