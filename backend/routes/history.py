"""Historical fire data proxies.

Current implementation (option 2 — live proxy):
  GET /api/history/perimeters?year_from=2000&year_to=2024
  GET /api/history/dins?year=2024

Both hit CAL FIRE's public ArcGIS FeatureServers and return GeoJSON ready for
the frontend's history page to render. 1-hour in-memory cache keyed by query.

Planned option 3 — in-house ML training snapshots (future work):
  * Add SQLAlchemy model ActiveFireSnapshot with columns:
      date (UTC timestamp), latitude, longitude,
      evi, ta (MODIS thermal anomalies level), lst, wind, elevation,
      ndvi (vegetation cover), fire (binary outcome), incident_name, irwin_id,
      acres, contained_pct.
  * APScheduler job (hourly): iterate NIFC perimeter centroids, interpolate
    the feature grid values, snapshot one row per active fire.
  * GET /api/history/snapshots endpoint and a training pipeline that pulls
    this table, joins FIRMS hotspot points (positive "fire=1" samples) and
    random non-fire control points (fire=0), and retrains the scikit-learn
    model with the expanded feature set (adds TA and NDVI).
"""
import json
import os
import time
import logging
import threading
import requests as http_requests
from flask import Blueprint, Response, current_app, request, jsonify

logger = logging.getLogger(__name__)
history_bp = Blueprint('history', __name__)

PERIMETERS_URL = (
    "https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/ArcGIS/rest/services/"
    "California_Historic_Fire_Perimeters/FeatureServer/0/query"
)
# CAL FIRE DINS (Damage Inspection Program) — statewide consolidated layer.
# The previous CALFIRE_Damage_INSpection_DINS_data layer was retired; the
# authoritative endpoint is now POSTFIRE_MASTER_DATA_SHARE on services1
# (132k+ structures, 2013→present, INCIDENTSTARTDATE for year filtering).
DINS_DEFAULT_URL = (
    "https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/"
    "POSTFIRE_MASTER_DATA_SHARE/FeatureServer/0/query"
)
DINS_PAGE_SIZE = 2000  # ArcGIS hosted-FS hard cap

_cache: dict = {}
CACHE_TTL = 3600  # 1 hour


def _cached_fetch(cache_key: str, url: str, params: dict):
    now = time.time()
    hit = _cache.get(cache_key)
    if hit and (now - hit[0]) < CACHE_TTL:
        return hit[1]
    try:
        r = http_requests.get(url, params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        logger.warning('history upstream fetch failed (%s): %s', cache_key, e)
        data = {'type': 'FeatureCollection', 'features': []}
    _cache[cache_key] = (now, data)
    return data


@history_bp.route('/perimeters/years', methods=['GET'])
def history_perimeter_years():
    """Distinct years present in CAL FIRE's historic perimeter dataset (1878-present).

    Uses outStatistics (min/max) so we only hit ArcGIS once, then fill the range.
    """
    cache_key = "perimeters-years"
    now = time.time()
    hit = _cache.get(cache_key)
    if hit and (now - hit[0]) < 24 * 3600:
        return jsonify(hit[1])
    params = {
        'where': '1=1',
        'outStatistics': (
            '[{"statisticType":"min","onStatisticField":"YEAR_","outStatisticFieldName":"minY"},'
            '{"statisticType":"max","onStatisticField":"YEAR_","outStatisticFieldName":"maxY"}]'
        ),
        'f': 'json',
    }
    try:
        r = http_requests.get(PERIMETERS_URL, params=params, timeout=20)
        r.raise_for_status()
        stats = r.json().get('features', [{}])[0].get('attributes', {})
        min_y = int(stats.get('minY') or 1900)
        max_y = int(stats.get('maxY') or time.gmtime().tm_year)
    except Exception as e:
        logger.warning('history years stat failed: %s', e)
        min_y, max_y = 1950, time.gmtime().tm_year
    years = list(range(max_y, min_y - 1, -1))  # newest first
    from data import fire_history_archive
    sup = fire_history_archive.load() or {}
    payload = {'min': min_y, 'max': max_y, 'years': years,
               'empty_years': sup.get('empty_years', []), 'undated_count': len(sup.get('undated', []))}
    _cache[cache_key] = (now, payload)
    return jsonify(payload)


@history_bp.route('/perimeters', methods=['GET'])
def history_perimeters():
    """Return California historic fire perimeters.

    Query params (choose one):
      year (int)                 — single year.
      year_from/year_to (ints)   — inclusive range.
      If neither is given, defaults to the last 5 years so the page loads fast.

      simplify (1)               — Douglas-Peucker at ~0.002 deg (~200 m), 4 dp coordinates:
                                     the History 3D view's state/region payload (~5-10x smaller).

      min_acres (int, default 0) — optional size floor. Defaults to every fire:
                                     a 100-acre floor hid ~70% of each year's fires
                                     (2025: 113 of 521), including small fires that
                                     destroyed homes. All sizes is ~1.5x the payload.
    """
    y = request.args.get('year')
    if y:
        try:
            y = int(y)
            year_from, year_to = y, y
        except Exception:
            year_from, year_to = None, None
    else:
        try:
            year_from = int(request.args.get('year_from') or (time.gmtime().tm_year - 4))
        except Exception:
            year_from = time.gmtime().tm_year - 4
        try:
            year_to = int(request.args.get('year_to') or time.gmtime().tm_year)
        except Exception:
            year_to = time.gmtime().tm_year
    try:
        min_acres = int(request.args.get('min_acres') or 0)
    except Exception:
        min_acres = 0

    where = f"YEAR_ >= {year_from} AND YEAR_ <= {year_to} AND GIS_ACRES >= {min_acres}"
    params = {
        'where': where,
        'outFields': 'OBJECTID,YEAR_,FIRE_NAME,INC_NUM,ALARM_DATE,CONT_DATE,CAUSE,AGENCY,UNIT_ID,GIS_ACRES,COMPLEX_NAME,IRWINID',
        'f': 'geojson',
        'resultRecordCount': 4000,
        'orderByFields': 'GIS_ACRES DESC',
    }
    # Past years never expire in the DB cache, so the key carries a fingerprint of
    # this range's supplement records: a weekly sync that changes them changes the key.
    import hashlib
    from data import fire_history_archive
    sup_ids = sorted(str(f['properties'].get('SOURCE_ID')) for f in fire_history_archive.features_for(year_from, year_to, min_acres))
    sig = hashlib.sha1('|'.join(sup_ids).encode()).hexdigest()[:10]
    cache_key = f"history_perimeters:v2:{sig}:{year_from}:{year_to}:{min_acres}"
    simplify = (request.args.get('simplify') or '').lower() in ('1', 'true')
    if simplify:
        cache_key += ':s002'

    def _compute():
        with PERIM_COMPUTE_SLOTS:  # 2026-12-03: ~10 uncached years at once (Compare, Add a year) ran the API out of 2 GiB
            return _compute_one()

    def _compute_one():
        try:
            r = http_requests.get(PERIMETERS_URL, params=params, timeout=30)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            logger.warning('history perimeters fetch failed (%s): %s', cache_key, e)
            return {'type': 'FeatureCollection', 'features': []}
        # Coord truncation to 5 decimals (~1.1m precision) — drops payload ~30% on
        # 12MB-class GeoJSONs without any visible loss at state-zoom display.
        def _trunc(coords):
            if isinstance(coords, (list, tuple)):
                if coords and isinstance(coords[0], (int, float)):
                    return [round(c, 5) if isinstance(c, float) else c for c in coords]
                return [_trunc(c) for c in coords]
            return coords
        for f in data.get('features', []) or []:
            geom = f.get('geometry') or {}
            if 'coordinates' in geom:
                geom['coordinates'] = _trunc(geom['coordinates'])
            f.setdefault('properties', {})['SOURCE'] = 'CAL FIRE FRAP'
        data.setdefault('features', []).extend(fire_history_archive.features_for(year_from, year_to, min_acres))
        sup = fire_history_archive.load() or {}
        empty = [y for y in sup.get('empty_years', []) if year_from <= y <= year_to]
        if empty and not data['features']:
            data['note'] = 'No mapped fire perimeters exist for this year in any source (CAL FIRE or NIFC).'
        if simplify:
            for f in data['features']:
                f['geometry'] = _simplify_geometry(f.get('geometry'), PERIM_SIMPLIFY_DEG)
            data['simplified'] = PERIM_SIMPLIFY_DEG
        return data

    from services.cache import serve_cached
    # Historical perimeters are immutable; tell browsers to keep them forever.
    return serve_cached(
        cache_key=cache_key,
        ttl_seconds=1800,
        compute_fn=_compute,
        db_freshness_seconds=_freshness(year_to),
        cache_control='public, max-age=86400, stale-while-revalidate=604800, immutable',
    )


PERIM_SIMPLIFY_DEG = 0.002
# Each uncached year parses a 12 MB-class GeoJSON in memory; at most two at a time, the rest wait (cache hits never wait).
PERIM_COMPUTE_SLOTS = threading.BoundedSemaphore(2)


def _dp(points, tol):
    """Douglas-Peucker on one ring/line (iterative), keeping the endpoints."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = points[a][:2], points[b][:2]
        dx, dy = bx - ax, by - ay
        norm = (dx * dx + dy * dy) ** 0.5
        best, idx = -1.0, -1
        for i in range(a + 1, b):
            px, py = points[i][:2]
            d = abs(dy * px - dx * py + bx * ay - by * ax) / norm if norm else ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            if d > best:
                best, idx = d, i
        if best > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(points, keep) if k]


def _simplify_geometry(geom, tol):
    """Simplify a GeoJSON Polygon/MultiPolygon; rings that collapse below 4 points are dropped
    (a polygon whose outer ring collapses keeps its original outer ring, so no fire disappears)."""
    if not geom or geom.get('type') not in ('Polygon', 'MultiPolygon'):
        return geom
    def ring(r):
        out = [[round(x, 4), round(y, 4)] for x, y in (pt[:2] for pt in _dp(r, tol))]
        return out if len(out) >= 4 else None
    def poly(rings):
        outer = ring(rings[0]) or [[round(x, 4), round(y, 4)] for x, y in (pt[:2] for pt in rings[0])]
        return [outer] + [r for r in (ring(h) for h in rings[1:]) if r]
    if geom['type'] == 'Polygon':
        return {'type': 'Polygon', 'coordinates': poly(geom['coordinates'])}
    return {'type': 'MultiPolygon', 'coordinates': [poly(p) for p in geom['coordinates'] if p]}


_DINS_MEMO = {}


@history_bp.route('/dins', methods=['GET'])
def history_dins():
    """Fire-damaged structures (CAL FIRE DINS) for one incident year, 2013 on.

    Served from the validated per-year archive in data/dins/ (data.dins_archive,
    refreshed daily by .github/workflows/dins-sync.yml): only HAZARDTYPE=Fire
    with recorded damage (Destroyed/Major/Minor/Affected); undamaged and
    inaccessible inspections are tallied per incident in `inspection_summary`.
    A year with no archive file falls back to a live, identically filtered fetch.

    Query params: year (int, required); summary=1 returns only the per-incident inspection tally
    (no structure points: what the History 3D view's fire card needs).
    """
    from data import dins_archive
    try:
        year = int(request.args.get('year')) if request.args.get('year') else None
    except Exception:
        year = None
    if year is None:
        return jsonify({'type': 'FeatureCollection', 'features': [],
                        'error': 'year query param is required'}), 400
    if year < dins_archive.FIRST_YEAR:
        return jsonify({'type': 'FeatureCollection', 'features': [], 'inspection_summary': {},
                        'note': 'CAL FIRE structure-damage inspections start in 2013'})

    path = dins_archive.path_for(year)
    mtime = os.path.getmtime(path) if os.path.exists(path) else None
    hit = _DINS_MEMO.get(year)
    if hit is None or hit[0] != mtime:
        if mtime is not None:
            data = dins_archive.load_year(year)
        else:
            try:
                data = dins_archive.fetch_year(year)
            except Exception as e:
                logger.warning('DINS live fallback failed (year=%s): %s', year, e)
                return jsonify({'type': 'FeatureCollection', 'features': [], 'inspection_summary': {},
                                'error': 'structure damage temporarily unavailable'}), 503
        hit = (mtime, json.dumps(data, separators=(',', ':')).encode(),
               json.dumps({'year': year, 'inspection_summary': data.get('inspection_summary', {}), 'features': []},
                          separators=(',', ':')).encode())
        _DINS_MEMO[year] = hit
    body = hit[2] if (request.args.get('summary') or '') == '1' else hit[1]
    return Response(body, mimetype='application/json',
                    headers={'Cache-Control': 'public, max-age=3600, stale-while-revalidate=86400'})


_FOOTPRINT_MEMO = {}


def _footprint_index():
    """The footprint index, memoised on the file's mtime like the DINS archive."""
    from data import footprints
    path = footprints.INDEX_PATH
    mtime = os.path.getmtime(path) if os.path.exists(path) else None
    hit = _FOOTPRINT_MEMO.get('index')
    if hit is None or hit[0] != mtime:
        data = footprints.load_index() if mtime is not None else {'fires': []}
        hit = (mtime, data, json.dumps(data, separators=(',', ':')).encode())
        _FOOTPRINT_MEMO['index'] = hit
    return hit


@history_bp.route('/footprints/index', methods=['GET'])
def history_footprints_index():
    """Fires that have a 3D building-damage file (Overture footprints + CAL FIRE DINS)."""
    return Response(_footprint_index()[2], mimetype='application/json',
                    headers={'Cache-Control': 'public, max-age=3600, stale-while-revalidate=86400'})


@history_bp.route('/footprints', methods=['GET'])
def history_footprints():
    """One fire's 3D damage file, served as the precomputed gzip (data/footprints/).

    Query params: fire (id from the index), year (int). Only (fire, year) pairs listed
    in the index are served, so the request never names a path.
    """
    from data import footprints
    fire = request.args.get('fire') or ''
    try:
        year = int(request.args.get('year') or '')
    except ValueError:
        return jsonify({'error': 'year must be an integer'}), 400
    entry = next((f for f in _footprint_index()[1].get('fires', [])
                  if f.get('id') == fire and f.get('year') == year), None)
    if entry is None:
        return jsonify({'error': 'no 3D building data for this fire'}), 404
    path = footprints.path_for(entry['year'], entry['id'])
    if not os.path.exists(path):
        return jsonify({'error': 'no 3D building data for this fire'}), 404
    with open(path, 'rb') as f:
        body = f.read()
    return Response(body, mimetype='application/json',
                    headers={'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding',
                             'Cache-Control': 'public, max-age=86400, stale-while-revalidate=604800'})


@history_bp.route('/growth', methods=['GET'])
def history_growth():
    """Day-by-day fire growth for one year (data/fire_growth/, built from NASA FIRMS detections, 2000 onward).
    404 with a reason for years without a satellite record; the page then plays each fire from start to containment."""
    from data import fire_growth
    try:
        year = int(request.args.get('year') or '')
    except ValueError:
        return jsonify({'error': 'year must be an integer'}), 400
    body = fire_growth.load(year)
    if body is None:
        return jsonify({'error': 'no daily growth for this year', 'reason': 'satellite fire detections start in November 2000'}), 404
    cc = 'public, max-age=86400, stale-while-revalidate=604800'
    return Response(body, mimetype='application/json',
                    headers={'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding', 'Cache-Control': cc,
                             'Netlify-CDN-Cache-Control': 'public, durable, max-age=86400, stale-while-revalidate=604800'})


@history_bp.route('/layer', methods=['GET'])
def history_layer():
    """One per-day History layer for one year (data/history_layers/): name = redflag or a gridMET variable."""
    from data import history_layers
    name = request.args.get('name') or ''
    if name != 'redflag' and name not in history_layers.GRIDMET:  # whitelist: the request never names a path
        return jsonify({'error': 'unknown layer'}), 400
    try:
        year = int(request.args.get('year') or '')
    except ValueError:
        return jsonify({'error': 'year must be an integer'}), 400
    body = history_layers.load(f'{name}_{year}')
    if body is None:
        start = 2006 if name == 'redflag' else 2000
        return jsonify({'error': 'no data for this year', 'reason': f'this record starts in {start}' if year < start else 'not built yet'}), 404
    return Response(body, mimetype='application/json',
                    headers={'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding', 'Cache-Control': 'public, max-age=86400, stale-while-revalidate=604800',
                             'Netlify-CDN-Cache-Control': 'public, durable, max-age=86400, stale-while-revalidate=604800'})


@history_bp.route('/footprints/year', methods=['GET'])
def history_footprints_year():
    """Every 3D damage file of one year merged into one gzip body ("All fires" in the 3D view).
    Built from the per-fire files and memoised per (year, index mtime); ~2 MB gzip for the largest year."""
    from data import footprints
    try:
        year = int(request.args.get('year') or '')
    except ValueError:
        return jsonify({'error': 'year must be an integer'}), 400
    mtime, index, _ = _footprint_index()
    if not any(f.get('year') == year for f in index.get('fires', [])):
        return jsonify({'error': 'no 3D building data for this year'}), 404
    key = ('year', year)
    hit = _FOOTPRINT_MEMO.get(key)
    if hit is None or hit[0] != mtime:
        hit = (mtime, footprints.combine_year(year, index))
        _FOOTPRINT_MEMO[key] = hit
    return Response(hit[1], mimetype='application/json',
                    headers={'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding',
                             'Cache-Control': 'public, max-age=86400, stale-while-revalidate=604800'})


@history_bp.route('/footprints/year-points', methods=['GET'])
def history_footprints_year_points():
    """The 3D view's first load: every inspected building of the year as a point (lon, lat, damage, fire),
    ~10x smaller than the merged footprints (2025: 169 KB vs 2.2 MB gzip). Polygons load per fire when zoomed in."""
    from data import footprints
    try:
        year = int(request.args.get('year') or '')
    except ValueError:
        return jsonify({'error': 'year must be an integer'}), 400
    mtime, index, _ = _footprint_index()
    if not any(f.get('year') == year for f in index.get('fires', [])):
        return jsonify({'error': 'no 3D building data for this year'}), 404
    key = ('points', year)
    hit = _FOOTPRINT_MEMO.get(key)
    if hit is None or hit[0] != mtime:
        hit = (mtime, footprints.year_points(year, index))
        _FOOTPRINT_MEMO[key] = hit
    return Response(hit[1], mimetype='application/json',
                    headers={'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding',
                             'Cache-Control': 'public, max-age=86400, stale-while-revalidate=604800'})


_COUNTS_MEMO = {}


@history_bp.route('/structure-counts', methods=['GET'])
def history_structure_counts():
    """Fire-level structures destroyed/damaged before DINS (pre-2013): ICS-209-PLUS 1999-2012 and
    CAL FIRE's Top 20 Most Destructive list. Counts only; no building locations. See data/structure_counts.py."""
    from data import structure_counts
    path = structure_counts.OUT
    mtime = os.path.getmtime(path) if os.path.exists(path) else None
    hit = _COUNTS_MEMO.get('all')
    if hit is None or hit[0] != mtime:
        hit = (mtime, json.dumps(structure_counts.load(), separators=(',', ':')).encode())
        _COUNTS_MEMO['all'] = hit
    return Response(hit[1], mimetype='application/json',
                    headers={'Cache-Control': 'public, max-age=86400, stale-while-revalidate=604800'})


def _freshness(last_year):
    """Past years never change, so their cached rows never expire. Recomputing one
    rewrites a multi-MB row, and that write OOM-killed the 256 MB Postgres
    (2026-11-25 11:26 UTC). Only ranges reaching the current year refresh monthly."""
    if last_year is not None and last_year < time.gmtime().tm_year:
        return 100 * 365 * 86400
    return 30 * 86400


@history_bp.route('/admin/backfill-years', methods=['POST'])
def backfill_history_years():
    """One-time-then-forever backfill of historical perimeters + DINS into endpoint_cache.

    Iterates years in [from_year, to_year] inclusive. For each year, computes
    and caches both perimeters and DINS (if applicable — DINS starts 2013).
    Skips years already cached unless force=true. Chunkable so each call fits
    under gunicorn's 90s worker budget — pass small ranges from the cron.

    Query params:
      from_year (int, default 1950)
      to_year   (int, default current year)
      type      ('perimeters' | 'dins' | 'both', default 'both')
      force     ('true' to recompute even if cache row exists)

    Returns: {wrote, skipped, failed, total, elapsed_s, years_done}
    """
    import hmac, os
    if not hmac.compare_digest(request.headers.get('X-Internal-Token', ''), os.getenv('INTERNAL_CRON_TOKEN') or '\0'):
        return jsonify({'error': 'invalid X-Internal-Token'}), 401
    import time as _time
    from sqlalchemy import select
    from models import db, EndpointCache

    now_y = _time.gmtime().tm_year
    try:
        y_from = int(request.args.get('from_year') or 1950)
        y_to   = int(request.args.get('to_year')   or now_y)
    except Exception:
        return jsonify({'error': 'from_year and to_year must be integers'}), 400
    kind  = (request.args.get('type') or 'both').lower()
    force = (request.args.get('force') or 'false').lower() == 'true'
    if y_from > y_to:
        return jsonify({'error': 'from_year must be <= to_year'}), 400

    start = _time.time()
    wrote = 0
    skipped = 0
    failed = 0
    years_done: list[int] = []

    def _cache_has(key: str) -> bool:
        try:
            return db.session.execute(
                select(EndpointCache.cache_key).where(EndpointCache.cache_key == key)
            ).first() is not None
        except Exception:
            return False

    with current_app.test_request_context():
        for year in range(y_from, y_to + 1):
            # Each iteration calls existing route handlers which use serve_cached.
            # We piggyback on serve_cached's write-through so endpoint_cache fills naturally.
            try:
                if kind in ('both', 'perimeters'):
                    key = f"history_perimeters:{year}:{year}:100"
                    if force or not _cache_has(key):
                        with current_app.test_request_context(
                            path=f"/api/history/perimeters?year={year}",
                            method='GET',
                        ):
                            resp = history_perimeters()
                            if resp.status_code == 200:
                                wrote += 1
                            else:
                                failed += 1
                    else:
                        skipped += 1
                if kind in ('both', 'dins') and year >= 2013:
                    key = f"history_dins:{DINS_DEFAULT_URL}:{year}"
                    if force or not _cache_has(key):
                        with current_app.test_request_context(
                            path=f"/api/history/dins?year={year}",
                            method='GET',
                        ):
                            resp = history_dins()
                            # history_dins returns tuple on bad year — skip
                            if hasattr(resp, 'status_code') and resp.status_code == 200:
                                wrote += 1
                            else:
                                failed += 1
                    else:
                        skipped += 1
                years_done.append(year)
            except Exception as e:
                logger.warning("backfill year %s failed: %s", year, e)
                failed += 1
            # Soft cap: stop if approaching gunicorn budget
            if _time.time() - start > 75:
                break

    elapsed = round(_time.time() - start, 1)
    logger.info("backfill: wrote=%d skipped=%d failed=%d done=%s elapsed=%ss",
                wrote, skipped, failed, years_done, elapsed)
    return jsonify({
        'wrote': wrote,
        'skipped': skipped,
        'failed': failed,
        'years_done': years_done,
        'last_year_processed': years_done[-1] if years_done else None,
        'requested_range': [y_from, y_to],
        'elapsed_s': elapsed,
    })
