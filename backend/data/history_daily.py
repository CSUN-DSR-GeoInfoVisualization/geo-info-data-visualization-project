"""Daily History update (owner 2026-12-04: the History data grows every day). Run by ~/firescope_backfill/run_history_daily.sh
on the PC (Earth Engine credentials live there, not on GitHub); these are the pieces that need new logic:

  rfw     NWS Red Flag Warnings issued this year (IEM, a few requests a day instead of re-querying all 4,142 tiles):
          each warning's zones (UGC) are mapped to tiles through the zones already recorded in the per-tile archive,
          then added to those tile files (same warning + zone = updated in place). Zones never seen before are reported.
  wfigs   this year's and last year's California fire perimeters from NIFC WFIGS -> perimeter_cache/wfigs_ca_live.json
          (used by data.fire_growth until CAL FIRE publishes the year).
  glm     the lightning days still missing, as a dates file for `python -m ml.glm backfill`.
  gate    before committing: no History data file may shrink by more than 10 % (a failed fetch must never erase data).
"""
import argparse
import datetime as dt
import glob
import json
import os
import subprocess
import time

import requests

UA = {"User-Agent": "FireScope-research/1.0"}
IEM = "https://mesonet.agron.iastate.edu/json"
WFIGS = "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Interagency_Perimeters/FeatureServer/0/query"
HISTORY = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "public", "history-data")


def _get(url, params, tries=4):
    for a in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=120)
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if a == tries - 1:
                raise
            time.sleep(15 * (a + 1))


def zone_tiles(rfw_dir):
    """UGC zone -> tile names, from every warning already recorded per tile, plus zones mapped from their NWS outline."""
    zf = os.path.join(rfw_dir, "_zones.json")
    out = {k: set(v) for k, v in (json.load(open(zf)) if os.path.exists(zf) else {}).items()}
    for f in glob.glob(os.path.join(rfw_dir, "*,*.json")):
        t = os.path.basename(f)[:-5]
        for e in json.load(open(f)) or []:
            if e.get("ugc"):
                out.setdefault(e["ugc"], set()).add(t)
    return out


def merge_events(rfw_dir, new, zt):
    """new: [{"issue", "expire", "ugc"}]. Adds or updates them in each mapped tile file. Returns (tiles changed, unmapped zones)."""
    by_tile, unmapped = {}, set()
    for e in new:
        tiles = zt.get(e["ugc"])
        if not tiles:
            unmapped.add(e["ugc"])
            continue
        for t in tiles:
            by_tile.setdefault(t, []).append(e)
    changed = 0
    for t, evs in by_tile.items():
        p = os.path.join(rfw_dir, f"{t}.json")
        cur = json.load(open(p)) if os.path.exists(p) else []
        key = lambda e: (e.get("ugc"), str(e["issue"])[:16])
        idx = {key(e): i for i, e in enumerate(cur)}
        before = json.dumps(cur)
        for e in evs:
            if key(e) in idx:
                cur[idx[key(e)]]["expire"] = e["expire"]  # warnings get extended or cut short
            else:
                idx[key(e)] = len(cur); cur.append({"issue": e["issue"], "expire": e["expire"], "ugc": e["ugc"]})
        if json.dumps(cur) != before:
            json.dump(cur, open(p + ".tmp", "w")); os.replace(p + ".tmp", p)
            changed += 1
    return changed, sorted(unmapped)


def map_new_zones(rfw_dir, zones, tiles=None, get=None):
    """California zones never seen in the archive (NWS redraws zones, e.g. CAZ362 Malibu Coast, April 2026): fetch each
    outline from api.weather.gov and map it to the tiles whose centre lies inside; saved in rfw/_zones.json."""
    from shapely.geometry import Point, box, shape
    from data.history_layers import tiles as all_tiles
    get = get or (lambda z: _get(f"https://api.weather.gov/zones/fire/{z}", {}))
    zf = os.path.join(rfw_dir, "_zones.json")
    saved = json.load(open(zf)) if os.path.exists(zf) else {}
    tl = tiles or all_tiles()
    for z in zones:
        if not z.startswith("CAZ") or z in saved:
            continue  # other states' zones: outside the map
        g = (get(z) or {}).get("geometry")
        if not g:
            print(f"rfw: no NWS outline for {z}", flush=True); continue
        poly = shape(g)
        saved[z] = sorted(t for t in tl if poly.contains(Point(float(t.split(",")[1]), float(t.split(",")[0]))))
        if not saved[z]:  # a thin zone (e.g. a coastal strip) holds no tile centre: take the tiles its outline overlaps
            sq = lambda t: box(float(t.split(",")[1]) - 0.05, float(t.split(",")[0]) - 0.05, float(t.split(",")[1]) + 0.05, float(t.split(",")[0]) + 0.05)
            saved[z] = sorted(t for t in tl if poly.intersects(sq(t)))
        print(f"rfw: mapped new zone {z} to {len(saved[z])} tiles", flush=True)
    json.dump(saved, open(zf + ".tmp", "w")); os.replace(zf + ".tmp", zf)


def update_rfw(rfw_dir, year=None, days_back=21, state="CA"):
    """Fetch this year's Red Flag Warnings for one state and merge the ones issued in the last `days_back` days, or not yet
    merged, into that state's per-tile archive (one folder per state since 2026-12-06: rfw/ is California, rfw_or/,
    rfw_nv/)."""
    from ml import iem_gate
    if iem_gate.stopped():  # IEM stopped (2026-12-06): the NWS API, which keeps about the last 6 days of alerts
        return update_rfw_nws(rfw_dir, state)
    year = year or dt.date.today().year
    state_f = os.path.join(rfw_dir, "_daily_state.json")  # not a tile name: data.history_layers skips it
    seen = json.load(open(state_f)) if os.path.exists(state_f) else {}
    evs = _get(f"{IEM}/vtec_events_bystate.py", {"state": state, "year": year, "phenomena": "FW", "significance": "W"}).get("events", [])
    since = (dt.datetime.utcnow() - dt.timedelta(days=days_back)).strftime("%Y-%m-%dT%H:%M")
    new = []
    for e in evs:
        wfo = (e.get("uri") or "").split("wfo=")[-1].split("&")[0]
        k = f"{wfo}-{e['eventid']}"
        if k in seen and str(e.get("issue")) < since:
            continue
        d = _get(f"{IEM}/vtec_event.py", {"wfo": wfo, "year": year, "phenomena": "FW", "significance": "W", "etn": e["eventid"]})
        new += [{"issue": u["utc_issue"], "expire": u["utc_expire"], "ugc": u["ugc"]} for u in d.get("ugcs", []) if u.get("utc_issue")]
        seen[k] = e.get("expire")
        time.sleep(1.0)  # polite to a free academic service
    changed, unmapped = merge_events(rfw_dir, new, zone_tiles(rfw_dir))
    if state == "CA" and any(z.startswith("CAZ") for z in unmapped):  # the map's tile list is California's  # newly drawn California zones: map them, then merge their warnings
        map_new_zones(rfw_dir, unmapped)
        c2, unmapped = merge_events(rfw_dir, [e for e in new if e["ugc"] in set(unmapped)], zone_tiles(rfw_dir))
        changed += c2
    json.dump(seen, open(state_f, "w"))
    print(f"rfw {year}: {len(evs)} warnings this year, {len(new)} zone records merged, {changed} tile files changed, "
          f"unmapped zones: {unmapped or 'none'}", flush=True)
    return unmapped


NWS_ALERTS = "https://api.weather.gov/alerts"


def _vtec_time(s):
    return None if s.startswith("000000") else dt.datetime.strptime(s, "%y%m%dT%H%MZ").strftime("%Y-%m-%dT%H:%M:00Z")


def nws_records(features):
    """NWS alert features -> Red Flag zone records in IEM's shape ({issue, expire, ugc}, issue = the warning's VTEC
    start), so IEM's own records replace these (same zone + issue minute) once IEM is back. Per warning (office + ETN)
    and zone: start from the first product that states one, end from the last product (a cancel or upgrade ends it at
    its send time). A warning whose start NWS no longer holds (issued > ~6 days ago) is left for IEM."""
    prods = {}
    for ft in features:
        p = ft["properties"]
        for v in (p.get("parameters") or {}).get("VTEC", []):
            x = v.strip("/").split(".")
            if len(x) == 7 and x[3:5] == ["FW", "W"]:
                b, e = x[6].split("-")
                for ugc in (p.get("geocode") or {}).get("UGC", []):
                    prods.setdefault((x[2], x[5], ugc), []).append((p["sent"], x[1], _vtec_time(b), _vtec_time(e)))
    out = []
    for (_, _, ugc), ps in prods.items():
        ps.sort()
        start = next((b for _, _, b, _ in ps if b), None)
        sent, act, _, end = ps[-1]
        if act in ("CAN", "UPG"):
            end = dt.datetime.fromisoformat(sent).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")
        if start and end:
            out.append({"issue": start, "expire": end, "ugc": ugc})
    return out


def update_rfw_nws(rfw_dir, state="CA"):
    """Fallback for update_rfw while IEM is stopped: this state's Red Flag Warnings from the NWS API (last ~6 days)."""
    feats, url, params = [], NWS_ALERTS, {"event": "Red Flag Warning", "area": state, "limit": 500,
                                           "start": (dt.datetime.utcnow() - dt.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    while url:
        js = _get(url, params)
        feats += js.get("features", [])
        url, params = (js.get("pagination") or {}).get("next"), None
    new = nws_records(feats)
    changed, unmapped = merge_events(rfw_dir, new, zone_tiles(rfw_dir))
    print(f"rfw (NWS API, IEM stopped) {state}: {len(feats)} alert products, {len(new)} zone records merged, "
          f"{changed} tile files changed, unmapped zones: {unmapped or 'none'}", flush=True)
    return unmapped


def fetch_wfigs(out):
    """This year's and last year's California WFIGS perimeters (whole set or nothing)."""
    since = f"{dt.date.today().year - 1}-01-01"
    feats, off = [], 0
    while True:
        js = _get(WFIGS, {"where": f"attr_POOState='US-CA' AND attr_FireDiscoveryDateTime >= date '{since}'",
                          "outFields": "poly_IncidentName,poly_GISAcres,attr_FireDiscoveryDateTime,attr_ContainmentDateTime,attr_IncidentSize,attr_UniqueFireIdentifier",
                          "outSR": 4326, "f": "geojson", "resultOffset": off, "resultRecordCount": 500})
        fs = js.get("features", []); feats += fs; off += len(fs)
        if len(fs) < 500:
            break
        time.sleep(2)
    if not feats:
        raise SystemExit("wfigs: 0 perimeters returned; keeping the previous file")
    json.dump({"type": "FeatureCollection", "features": feats}, open(out + ".tmp", "w")); os.replace(out + ".tmp", out)
    print(f"wfigs: {len(feats)} California perimeters since {since}", flush=True)


def glm_dates(glm_dir, out):
    """Days (UTC) after the newest saved lightning day up to yesterday, as a one-column acq_date CSV for ml.glm backfill."""
    have = sorted(os.path.basename(f)[4:14] for f in glob.glob(os.path.join(glm_dir, "glm_????-??-??.npz")))
    d = dt.date.fromisoformat(have[-1]) + dt.timedelta(days=1) if have else dt.date.today() - dt.timedelta(days=7)
    days = []
    while d < dt.datetime.utcnow().date():
        days.append(str(d)); d += dt.timedelta(days=1)
    open(out, "w").write("acq_date\n" + "".join(x + "\n" for x in days))
    print(f"glm: {len(days)} days to fetch", flush=True)


def shrink_gate(repo, path="frontend/public/history-data", tol=0.10):
    """Changed or deleted files under `path` that are more than `tol` smaller than in HEAD. Empty list = safe to commit."""
    run = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True).stdout
    bad = []
    for line in run("status", "--porcelain", "--", path).splitlines():
        f = line[3:].strip()
        if line[:2].strip() == "??":
            continue  # new file
        old = run("ls-tree", "-l", "HEAD", "--", f).split()
        if len(old) < 4:
            continue
        new_size = os.path.getsize(os.path.join(repo, f)) if os.path.exists(os.path.join(repo, f)) else 0
        if new_size < int(old[3]) * (1 - tol):
            bad.append(f"{f}: {old[3]} -> {new_size} bytes")
    return bad


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("rfw"); a.add_argument("--dir", required=True); a.add_argument("--state", default="CA")
    w = sub.add_parser("wfigs"); w.add_argument("--out", required=True)
    g = sub.add_parser("glm-dates"); g.add_argument("--dir", required=True); g.add_argument("--out", required=True)
    s = sub.add_parser("gate"); s.add_argument("--repo", required=True)
    x = ap.parse_args()
    if x.cmd == "rfw":
        update_rfw(x.dir, state=x.state)
    elif x.cmd == "wfigs":
        fetch_wfigs(x.out)
    elif x.cmd == "glm-dates":
        glm_dates(x.dir, x.out)
    else:
        bad = shrink_gate(x.repo)
        print("gate:", "PASS" if not bad else "FAIL " + "; ".join(bad[:10]), flush=True)
        raise SystemExit(1 if bad else 0)
