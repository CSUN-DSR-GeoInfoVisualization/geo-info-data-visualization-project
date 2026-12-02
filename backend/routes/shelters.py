import re
import math
import logging
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import time

import requests as http_requests
from flask import Blueprint, request, jsonify

logger = logging.getLogger(__name__)

shelters_bp = Blueprint('shelters', __name__)

# Two independent, key-less public sources (2026-11-30). The old CalOES
# CA_Shelter_system mirror was removed upstream (HTTP 400 "Invalid URL").
#
# 1. FEMA ESF#6 Shelter System (formerly National Shelter System), layer 5
#    "Shelter Locations": the full CA inventory (~6.9k) with live status.
FEMA_NSS_URL = (
    "https://gis.fema.gov/arcgis/rest/services/NSS/FEMA_NSS/FeatureServer/5/query"
)
# 2. American Red Cross National Sheltering System public view: currently
#    active Red Cross shelters only (updated ~every 60 s; often 0 in CA).
RED_CROSS_URL = (
    "https://services.arcgis.com/pGfbNJoYypmNq86F/arcgis/rest/services/"
    "Shelters_Prod_EA_view/FeatureServer/0/query"
)
PAGE_SIZE = 2000
TIMEOUT = 20
HEADERS = {'User-Agent': 'FireScopeProxy/1.0'}
DEDUP_METERS = 250

# Output fields (original FEMA NSS names) the frontend expects.
FEMA_FIELDS = [
    'state', 'shelter_status_code', 'shelter_name', 'address_1', 'city', 'zip',
    'county_parish', 'evacuation_capacity', 'post_impact_capacity',
    'wheelchair_accessible', 'generator_onsite', 'facility_usage_code',
    'facility_type', 'shelter_id', 'latitude', 'longitude',
]

CACHE_TTL = 300  # 5 min: Red Cross status is live; shared by internal_alerts


def _arcgis_get(url: str, params: dict) -> list:
    # one retry on a timeout / dropped connection (2026-12-01: FEMA's server timed out twice in a day, dropping
    # 6,895 shelters for a cache period); HTTP and ArcGIS errors still fail at once
    for attempt in (1, 2):
        try:
            r = http_requests.get(url, params={**params, 'f': 'geojson', 'outSR': '4326'},
                                  timeout=TIMEOUT, headers=HEADERS)
            if r.status_code in (502, 503, 504) and attempt == 1:  # FEMA's gateway blips (3x 502 on 2026-12-01)
                time.sleep(2)
                continue
            break
        except (http_requests.Timeout, http_requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(2)
    r.raise_for_status()
    body = r.json() or {}
    if 'error' in body:  # ArcGIS reports errors with HTTP 200
        raise RuntimeError(f"ArcGIS error {body['error'].get('code')}: {body['error'].get('message')}")
    return body.get('features', []) or []


def _feature(props: dict, lon, lat, source: str) -> dict:
    props = {k: v for k, v in props.items() if v is not None and v != ' '}
    props['source'] = source
    return {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
            'properties': props}


def _load_fema() -> list:
    def page(offset):
        return _arcgis_get(FEMA_NSS_URL, {
            'where': "state='CA'", 'outFields': ','.join(FEMA_FIELDS),
            'orderByFields': 'objectid',
            'resultRecordCount': PAGE_SIZE, 'resultOffset': offset,
        })
    with ThreadPoolExecutor(max_workers=6) as pool:
        pages = list(pool.map(page, range(0, 12000, PAGE_SIZE)))
    out = []
    for feats in pages:
        for f in feats:
            c = (f.get('geometry') or {}).get('coordinates') or []
            if len(c) >= 2:
                out.append(_feature(dict(f.get('properties') or {}), c[0], c[1], 'fema_nss'))
    return out


def _load_red_cross() -> list:
    out = []
    for f in _arcgis_get(RED_CROSS_URL, {'where': "active_state='CA'", 'outFields': '*'}):
        p = f.get('properties') or {}
        c = (f.get('geometry') or {}).get('coordinates') or []
        if len(c) < 2:
            continue
        # "611 E Sierra Madre Boulevard, Sierra Madre, CA  91024"
        parts = [s.strip() for s in str(p.get('active_site_address') or '').split(',')]
        zip_m = re.search(r'\b(\d{5})\b', parts[-1]) if len(parts) >= 3 else None
        out.append(_feature({
            'state': p.get('active_state'),
            'shelter_status_code': str(p.get('active_site_status') or '').upper() or None,
            'shelter_name': p.get('active_site_name'),
            'address_1': parts[0] if parts and parts[0] else None,
            'city': p.get('active_city') or (parts[1] if len(parts) >= 3 else None),
            'zip': p.get('active_zip') or (zip_m.group(1) if zip_m else None),
            'county_parish': p.get('active_county'),
            'facility_type': p.get('active_site_type'),
            'pet_accommodations_desc': p.get('active_site_pet_shelter_type'),
            'shelter_id': p.get('active_shown_site_id'),
            'latitude': c[1], 'longitude': c[0],
        }, c[0], c[1], 'red_cross'))
    return out


# name, label, loader, whether 0 records means the source is broken
SOURCES = [
    ('red_cross', 'American Red Cross', _load_red_cross, False),  # 0 open shelters is normal
    ('fema_nss', 'FEMA ESF#6 Shelter System', _load_fema, True),  # inventory is never empty
]


def _norm_name(n) -> str:
    return re.sub(r'[^a-z0-9]', '', str(n or '').lower())


def _meters(a, b) -> float:
    (lon1, lat1), (lon2, lat2) = a, b
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371000 * math.hypot(x, math.radians(lat2 - lat1))


def _dedupe(features: list) -> list:
    """Across sources, same normalized name within DEDUP_METERS = one shelter.
    The first source wins (Red Cross: freshest status); the duplicate fills in
    missing fields. Rows within one source are never merged."""
    by_name = {}
    out = []
    for f in features:
        key = _norm_name(f['properties'].get('shelter_name'))
        src = f['properties']['source']
        match = next((g for g in by_name.get(key, [])
                      if src not in g['properties']['source'].split(',')
                      and _meters(g['geometry']['coordinates'], f['geometry']['coordinates']) <= DEDUP_METERS),
                     None) if key else None
        if match is None:
            by_name.setdefault(key, []).append(f)
            out.append(f)
            continue
        mp = match['properties']
        for k, v in f['properties'].items():
            if k != 'source':
                mp.setdefault(k, v)
        if f['properties']['source'] not in mp['source'].split(','):
            mp['source'] += ',' + f['properties']['source']
    return out


def _run(source):
    name, label, loader, expect_records = source
    try:
        feats = loader()
    except Exception as e:
        return name, label, None, f"{type(e).__name__}: {e}"
    if expect_records and not feats:
        return name, label, None, "EmptyResult: 0 records (expected the CA inventory)"
    return name, label, feats, None


def _compute_shelters() -> dict:
    """Load every shelter source independently, merge, de-duplicate, and report
    per-source status. A down source is logged WARNING (ERROR when all are
    down) so it reaches the failure digest / failure_log maintainer emails."""
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
        results = list(pool.map(_run, SOURCES))
    features, sources = [], []
    for name, label, feats, err in results:
        sources.append({'name': name, 'label': label, 'ok': err is None,
                        'count': len(feats or []), 'error': err})
        if err is None:
            features.extend(feats)
    down = [s for s in sources if not s['ok']]
    if len(down) == len(sources):
        logger.error("ALL shelter sources down (%s); /api/shelters has no shelter data",
                     "; ".join(f"{s['name']}: {s['error']}" for s in down))
        status = 'down'
    else:
        for s in down:
            logger.warning("shelter source %s down: %s (serving the other sources)", s['name'], s['error'])
        status = 'degraded' if down else 'ok'
    features = _dedupe(features)
    logger.info("Loaded %d CA shelters (%s)", len(features),
                ", ".join(f"{s['name']}={s['count'] if s['ok'] else 'DOWN'}" for s in sources))
    return {'type': 'FeatureCollection', 'features': features,
            'source_status': status, 'sources': sources,
            'fetched_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}


@shelters_bp.route('/shelters', methods=['GET'])
def get_shelters():
    state = request.args.get('state', 'CA').upper()
    if state != 'CA':
        return jsonify({'type': 'FeatureCollection', 'features': []})

    from services.cache import serve_cached
    return serve_cached(
        cache_key='shelters_ca',
        ttl_seconds=CACHE_TTL,           # 5min in-memory
        compute_fn=_compute_shelters,
        db_freshness_seconds=600,        # 10min DB freshness per request
    )
