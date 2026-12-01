"""USFS Insect & Disease Survey (IDS) mortality polygons, California (region 5), 2021+ (the open EDW service
holds no earlier years). One request at a time, paged, 1 s apart; resumable per year."""
import json, os, sys, time, urllib.parse, urllib.request
U = "https://apps.fs.usda.gov/arcx/rest/services/EDW/EDW_InsectandDiseaseSurvey_01/MapServer/1/query"
for y in range(2021, 2027):
    out = f"ids/ids_mortality_{y}.geojson"
    if os.path.exists(out):
        continue
    feats, off = [], 0
    while True:
        q = {"where": f"region_id=5 AND damage_type LIKE 'Mortality%' AND survey_year={y}", "outFields": "survey_year,damage_type,host,dca_common_name,acres",
             "returnGeometry": "true", "outSR": 4326, "f": "geojson", "resultOffset": off, "resultRecordCount": 2000}
        for attempt in range(5):
            try:
                d = json.load(urllib.request.urlopen(U + "?" + urllib.parse.urlencode(q), timeout=180)); break
            except Exception as e:
                print(y, off, "retry", attempt, str(e)[:80], flush=True); time.sleep(10 * (attempt + 1))
        else:
            sys.exit(f"{y} offset {off}: failed 5 times; not writing a partial year")
        f = d.get("features", [])
        feats += f; off += len(f)
        print(y, off, flush=True)
        if len(f) < 2000:
            break
        time.sleep(1)
    json.dump({"type": "FeatureCollection", "features": feats}, open(out + ".tmp", "w"))
    os.replace(out + ".tmp", out)
    print(y, "saved", len(feats), flush=True)
