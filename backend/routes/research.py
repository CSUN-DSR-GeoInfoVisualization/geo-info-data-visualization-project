"""Research data endpoint — FIRMS hotspots and risk predictions for the researcher map."""

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError
from datetime import datetime, timedelta, timezone

import threading

import hashlib
import json as _json
import requests
from flask import Blueprint, Response, current_app, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt

from ml.inference import predict_from_features, predict_batch_features
from data.sample_locations import SAMPLE_LOCATIONS
from data.live_weather import get_weather_daily
from data.features import get_feature, _idw
from models import db, ZoneRiskCache

research_bp = Blueprint('research', __name__)
logger = logging.getLogger(__name__)

_BOUNDARIES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'boundaries')
_VALID_BOUNDARIES = {'zip-codes', 'census-tracts', 'neighborhoods'}

# Risk grid cache (expensive computation)
_grid_cache: dict = {"expires": 0.0, "data": None, "params": None}
_GRID_CACHE_TTL = 900  # 15 minutes

FIRMS_MAP_KEY = os.getenv('FIRMS_MAP_KEY', '')
FIRMS_BASE = 'https://firms.modaps.eosdis.nasa.gov/api/area/csv'


@research_bp.route('/boundaries/<name>', methods=['GET'])
def get_boundaries(name):
    """Serve simplified GeoJSON boundary files (public, no auth).

    Boundary files only change on redeploy, so we send a 24h browser cache.
    Cuts a 1-3MB re-download to a 304/from-cache hit when users navigate
    between pages or toggle overlays.
    """
    if name not in _VALID_BOUNDARIES:
        return jsonify({'error': 'Invalid boundary type'}), 404
    filepath = os.path.join(_BOUNDARIES_DIR, f'{name}.json')
    if not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404
    import json as json_mod
    with open(filepath) as f:
        data = json_mod.load(f)
    resp = jsonify(data)
    resp.headers['Cache-Control'] = 'public, max-age=86400, stale-while-revalidate=604800, immutable'
    return resp


def _get_centroid(coords):
    """Calculate centroid from GeoJSON coordinates."""
    lat_sum, lon_sum, count = 0.0, 0.0, 0
    def _flatten(c):
        nonlocal lat_sum, lon_sum, count
        if isinstance(c[0], (int, float)):
            lon_sum += c[0]; lat_sum += c[1]; count += 1
        else:
            for sub in c:
                _flatten(sub)
    _flatten(coords)
    return (lat_sum / count, lon_sum / count) if count > 0 else None


_zone_risk_cache: dict = {}

# Locks so two simultaneous requests don't both kick off the same recompute.
_zone_recompute_locks: dict[str, threading.Lock] = {}
_zone_recompute_locks_guard = threading.Lock()


def _lock_for(cache_key: str) -> threading.Lock:
    with _zone_recompute_locks_guard:
        lock = _zone_recompute_locks.get(cache_key)
        if lock is None:
            lock = threading.Lock()
            _zone_recompute_locks[cache_key] = lock
        return lock


def _build_cache_entry(data: dict, expires_at: float) -> dict:
    """Pre-serialize the payload so cache-hit requests skip jsonify().

    Stores {data, body, etag, expires} so cache-hit responses are a memcpy +
    304 check instead of re-serializing 1.8MB of JSON every call. The biggest
    single win for census-tracts under concurrent load.
    """
    body = _json.dumps(data, separators=(',', ':')).encode('utf-8')
    etag = '"' + hashlib.md5(body).hexdigest() + '"'
    return {'data': data, 'body': body, 'etag': etag, 'expires': expires_at}


def _normalize_etag(raw: str) -> str:
    """Strip W/ prefix and any encoding suffix the edge layer may add.

    Flask-Compress / Cloudflare / Render's edge can rewrite our strong ETag
    into a weak one with a `:br` suffix (Brotli) for content negotiation,
    breaking direct string comparison on revalidation requests.
    """
    s = (raw or '').strip()
    if s.startswith('W/'):
        s = s[2:]
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        if ':' in inner:
            inner = inner.rsplit(':', 1)[0]
        return inner
    return s


def _serve_from_entry(entry: dict):
    """Return a Flask Response from a pre-serialized cache entry, honoring If-None-Match.

    Uses weak ETag matching so 304 still fires after the edge layer munges the header.

    Self-heals legacy {data, expires}-shape entries by rebuilding the body/etag
    in place — and logs once so we can find whatever wrote the old shape.
    """
    if 'body' not in entry:
        if 'data' in entry:
            logger.warning(
                "legacy cache entry shape — rebuilding body/etag (keys=%s); "
                "find the writer and add _build_cache_entry()", list(entry.keys())
            )
            built = _build_cache_entry(entry['data'], entry.get('expires', time.time() + _GRID_CACHE_TTL))
            entry['body'] = built['body']
            entry['etag'] = built['etag']
        else:
            raise RuntimeError(f"cache entry missing both 'body' and 'data': keys={list(entry.keys())}")
    inm_raw = request.headers.get('If-None-Match', '')
    if inm_raw and _normalize_etag(inm_raw) == _normalize_etag(entry.get('etag', '')):
        resp = Response(status=304)
        resp.headers['ETag'] = entry['etag']
        resp.headers['Cache-Control'] = 'public, max-age=60'
        return resp
    resp = Response(entry['body'], mimetype='application/json')
    resp.headers['ETag'] = entry['etag']
    resp.headers['Cache-Control'] = 'public, max-age=60, stale-while-revalidate=600'
    return resp


def _load_cache_from_db(cache_key: str) -> dict | None:
    """Read a previously-computed payload out of Postgres. Never raises."""
    try:
        row = ZoneRiskCache.query.get(cache_key)
        if not row:
            return None
        return {
            "data": row.payload,
            "computed_at": row.computed_at.timestamp() if row.computed_at else 0.0,
        }
    except Exception as e:
        logger.warning("zone_risk_cache DB read failed for %s: %s", cache_key, e)
        try:
            db.session.rollback()
        except Exception:
            pass
        return None


def _save_cache_to_db(cache_key: str, payload: dict) -> None:
    """Persist a payload so it survives Render redeploys. Never raises. One retry when the
    database connection itself dropped (2026-11-29: an SSL "bad record mac" lost the day's fuel
    cache, so the next grid build re-fetched ~1,300 Open-Meteo calls)."""
    from sqlalchemy.exc import OperationalError
    for attempt in (1, 2):
        try:
            row = ZoneRiskCache.query.get(cache_key)
            if row is None:
                row = ZoneRiskCache(cache_key=cache_key, payload=payload)
                db.session.add(row)
            else:
                row.payload = payload
            db.session.commit()
            return
        except Exception as e:
            try:
                db.session.rollback()
            except Exception:
                pass
            if attempt == 1 and isinstance(e, OperationalError):
                continue  # dropped connection: the pool hands out a fresh one
            logger.warning("zone_risk_cache DB write failed for %s: %s", cache_key, e)
            return


def _spawn_background_refresh(app, cache_key: str, recompute_fn) -> None:
    """Recompute a stale cache entry off the request thread."""
    lock = _lock_for(cache_key)
    if not lock.acquire(blocking=False):
        return  # someone else is already refreshing this key

    def _runner():
        try:
            with app.app_context():
                fresh = recompute_fn()
                if fresh is not None:
                    _zone_risk_cache[cache_key] = _build_cache_entry(
                        fresh, time.time() + _GRID_CACHE_TTL
                    )
                    _save_cache_to_db(cache_key, fresh)
        except Exception as e:
            logger.warning("background refresh failed for %s: %s", cache_key, e)
        finally:
            lock.release()

    threading.Thread(target=_runner, name=f"zone-refresh-{cache_key}", daemon=True).start()


_ZONE_TYPE_TO_CACHE_KEY = {
    "county":       "counties",
    "zip":          "zip-codes",
    "neighborhood": "neighborhoods",
    "census_tract": "census-tracts",
}


def get_cached_zone_risk(zone_type: str, zone_id: str) -> dict | None:
    """Look up a single zone's risk from the SAME cache the map serves.

    Returns the dict {risk_score, label, features, data_quality} or None if
    the zone isn't represented. Uses the established three-tier fallback:
    in-memory → Postgres endpoint_cache → fresh compute. So this is always
    consistent with what `/api/research/risk-by-county` and
    `/api/research/risk-by-zone/<type>` would return for the same key.

    Internal use only — call from inside an app context.
    """
    cache_key = _ZONE_TYPE_TO_CACHE_KEY.get(zone_type)
    if not cache_key:
        return None

    now = time.time()
    entry = _zone_risk_cache.get(cache_key)
    data = None
    fresh = lambda d: zone_type == "county" or _fresh_for_boundaries(cache_key, d)
    if entry and entry.get("expires", 0) > now and entry.get("data") is not None and fresh(entry["data"]):
        data = entry["data"]
    else:
        # Memory miss — try the Postgres-backed cache (survives redeploys).
        db_cached = _load_cache_from_db(cache_key)
        if db_cached and fresh(db_cached["data"]):
            data = db_cached["data"]
            _zone_risk_cache[cache_key] = _build_cache_entry(data, now + _GRID_CACHE_TTL)
        else:
            # Cold everywhere — synchronous compute. Rare; only happens on a fresh
            # DB or a never-warmed zone type.
            data = _compute_county_risk() if zone_type == "county" else _compute_zone_risk(cache_key)
            if data is not None:
                entry = _build_cache_entry(data, now + _GRID_CACHE_TTL)
                _zone_risk_cache[cache_key] = entry
                _save_cache_to_db(cache_key, data)

    if not data:
        return None
    bucket_key = "counties" if zone_type == "county" else "zones"
    bucket = data.get(bucket_key) or {}
    return bucket.get(zone_id)


@__import__("functools").lru_cache(maxsize=None)
def _boundary_sig(zone_type: str):
    """Signature of a zone level's boundary file (byte size). A cached zone payload built from a
    different file is stale whatever its age (2026-11-29: the Cities & neighborhoods swap kept
    serving the old 1,504 zones from the cache)."""
    path = os.path.join(_BOUNDARIES_DIR, f'{zone_type}.json')
    return str(os.path.getsize(path)) if os.path.exists(path) else None


def _fresh_for_boundaries(zone_type: str, data) -> bool:
    sig = _boundary_sig(zone_type)
    return sig is None or (isinstance(data, dict) and data.get("boundaries_sig") == sig)


_V35_MEM: dict = {}  # {"grid": payload, "loaded": epoch}; reloaded from the DB hourly (multi-worker)


def _v35_grid() -> dict | None:
    """Latest v3.5 tile grid if built within GRID_MAX_AGE_H, else None so v3.4 serves (a model
    is always live). Never raises."""
    try:
        from ml import v35
        if not _V35_MEM.get("grid") or time.time() - _V35_MEM.get("loaded", 0) > 3600:
            row = _load_cache_from_db(v35.GRID_KEY)
            if row and row.get("data"):
                _V35_MEM.update(grid=row["data"], loaded=time.time())
        g = _V35_MEM.get("grid")
        if not g:
            return None
        age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(g["built_at"])).total_seconds() / 3600
        return g if age_h <= v35.GRID_MAX_AGE_H else None  # any A x B release (v3.5, v3.6, ...)
    except Exception as e:
        logger.warning("v3.5 grid unavailable, serving v3.4: %s", e)
        return None


def _v35_point(grid: dict, lat: float, lon: float) -> dict | None:
    from ml import v35
    hit = v35.lookup(grid, lat, lon)
    return {**hit, "data_quality": "live", "model": grid.get("model", "v3.5"), "grid_date": grid.get("date")} if hit else None


def _compute_zone_risk(zone_type: str) -> dict | None:
    """Heavy path: load boundaries, fetch live weather, batch-predict per centroid."""
    filepath = os.path.join(_BOUNDARIES_DIR, f'{zone_type}.json')
    if not os.path.exists(filepath):
        return None

    import json as json_mod
    with open(filepath) as f:
        geo = json_mod.load(f)

    # 'Cities & neighborhoods' (zone type 'neighborhoods') keys by its unique 'zone' name (2026-11-29)
    name_key = 'zip' if zone_type == 'zip-codes' else 'zone' if zone_type == 'neighborhoods' else 'tract'

    features_list = geo.get('features', [])
    max_samples = 120 if zone_type == 'census-tracts' else 200
    step = max(1, len(features_list) // max_samples)

    # Collect sampled centroids
    sampled = []  # (name, lat, lon)
    for i in range(0, len(features_list), step):
        f = features_list[i]
        name = f.get('properties', {}).get(name_key, str(i))
        coords = f.get('geometry', {}).get('coordinates')
        if not coords:
            continue
        centroid = _get_centroid(coords)
        if not centroid:
            continue
        sampled.append((name, centroid[0], centroid[1]))

    grid = _v35_grid()
    if grid:
        v35_risk = {name: _v35_point(grid, lat, lon) for name, lat, lon in sampled}
        if sum(v is not None for v in v35_risk.values()) >= 0.9 * len(sampled):
            results = {}
            for i, f in enumerate(features_list):
                name = f.get('properties', {}).get(name_key, str(i))
                sampled_idx = (i // step) * step
                sampled_name = features_list[sampled_idx].get('properties', {}).get(name_key, str(sampled_idx)) if sampled_idx < len(features_list) else ""
                results[name] = v35_risk.get(sampled_name) or {"risk_score": 0, "label": "Low"}
            return {"zones": results, "zone_type": zone_type, "total": len(results), "model": grid.get("model", "v3.5"),
                    "boundaries_sig": _boundary_sig(zone_type)}

    # Fetch live weather for all centroids in parallel.
    # If Open-Meteo rate-limits or stalls, keep whatever returned and fall through
    # to the interpolated path for the rest — never 500 the whole map overlay.
    live_weather: dict[str, dict | None] = {}
    executor = ThreadPoolExecutor(max_workers=_WEATHER_WORKERS)
    try:
        futures = {executor.submit(_fetch_live_weather, lat, lon): name for name, lat, lon in sampled}
        try:
            for future in as_completed(futures, timeout=20):
                try:
                    live_weather[futures[future]] = future.result()
                except Exception:
                    live_weather[futures[future]] = None
        except Exception as e:
            logger.warning("zone weather fetch partial (%s): kept %d/%d", e, len(live_weather), len(futures))
            for fut, name in futures.items():
                if not fut.done():
                    fut.cancel()
    finally:
        executor.shutdown(wait=False)

    # Parallel-fetch EVI / elevation / KBDI for every centroid so a batch of
    # cold cache misses doesn't blow gunicorn's request timeout. Worker
    # threads need Flask app context to use db.session — pass it explicitly.
    static_features: dict[str, dict] = {}
    app_obj = current_app._get_current_object()
    feat_executor = ThreadPoolExecutor(max_workers=_WEATHER_WORKERS)
    try:
        def _load_static(lat_lon):
            lat_, lon_ = lat_lon
            with app_obj.app_context():
                return {
                    "evi":  get_feature(lat_, lon_, "evi"),
                    "elev": get_feature(lat_, lon_, "elevation"),
                    "kbdi": get_feature(lat_, lon_, "kbdi"),
                }
        futures = {feat_executor.submit(_load_static, (lat, lon)): name for name, lat, lon in sampled}
        try:
            for fut in as_completed(futures, timeout=45):
                try:
                    static_features[futures[fut]] = fut.result()
                except Exception:
                    static_features[futures[fut]] = {"evi": 0.0, "elev": 0.0, "kbdi": 200.0}
        except (TimeoutError, FuturesTimeoutError):
            # Whatever finished, ship. Unfinished centroids will use the in-loop
            # IDW fallback below — progressive cache warming over future requests.
            logger.warning("zone feature fetch partial: %d/%d finished within budget",
                           len(static_features), len(futures))
            for fut, name in futures.items():
                if not fut.done():
                    fut.cancel()
    finally:
        feat_executor.shutdown(wait=False)

    sampled_names = []
    sampled_inputs = []  # (evi, air_temp_encoded, wind, humidity, elevation, kbdi) tuples
    sampled_quality = []  # 'live' | 'default' per centroid
    for name, lat, lon in sampled:
        sf_present = name in static_features
        sf = static_features.get(name, {"evi": 0.0, "elev": 0.0, "kbdi": 200.0})
        evi, elev, kbdi = sf["evi"], sf["elev"], sf["kbdi"]
        wx = live_weather.get(name)
        if wx:
            air_temp_encoded = wx["air_temp_encoded"]
            wind             = wx["wind"]
            humidity         = wx["humidity"]
        else:
            # Batch weather already failed (usually a 429 on the shared Render IP).
            # Interpolate directly: three more get_feature calls x 3 retries each
            # per zone burned the Open-Meteo quota for every other caller.
            air_temp_encoded = _idw(lat, lon, "air_temp_encoded")
            wind             = _idw(lat, lon, "wind")
            humidity         = _idw(lat, lon, "humidity")
        # 'live' means all 3 static + weather came from real sources.
        # 'default' means the parallel feature future didn't finish OR weather fell back.
        sampled_quality.append("live" if (sf_present and wx) else "default")
        sampled_names.append(name)
        sampled_inputs.append((evi, air_temp_encoded, wind, humidity, elev, kbdi))

    # Single batch prediction call (loads model once, predicts all at once via numpy)
    try:
        batch_results = predict_batch_features(sampled_inputs)
    except Exception as e:
        logger.warning("Batch prediction failed: %s", e)
        batch_results = [{"risk_score": 0, "label": "Low"}] * len(sampled_inputs)

    sampled_risk = {
        name: {**risk, "features": {"evi": evi, "air_temp_encoded": air_temp_encoded, "wind": wind, "humidity": humidity, "elevation": elev, "kbdi": kbdi}, "data_quality": q}
        for name, risk, (evi, air_temp_encoded, wind, humidity, elev, kbdi), q in zip(sampled_names, batch_results, sampled_inputs, sampled_quality)
    }

    # Propagate to all zones
    results = {}
    for i, f in enumerate(features_list):
        name = f.get('properties', {}).get(name_key, str(i))
        sampled_idx = (i // step) * step
        sampled_name = features_list[sampled_idx].get('properties', {}).get(name_key, str(sampled_idx)) if sampled_idx < len(features_list) else ""
        results[name] = sampled_risk.get(sampled_name, {"risk_score": 0, "label": "Low"})

    return {"zones": results, "zone_type": zone_type, "total": len(results), "boundaries_sig": _boundary_sig(zone_type)}


@research_bp.route('/risk-by-zone/<zone_type>', methods=['GET'])
def risk_by_zone(zone_type):
    """Serve ML risk per zone with three-tier caching: in-memory > Postgres > recompute."""
    if zone_type not in _VALID_BOUNDARIES:
        return jsonify({'error': 'Invalid zone type'}), 404

    now = time.time()
    cache_key = zone_type
    cached = _zone_risk_cache.get(cache_key)
    if cached and cached['expires'] > now and _fresh_for_boundaries(zone_type, cached['data']):
        return _serve_from_entry(cached)

    # In-memory cold (process restart, redeploy) — try Postgres before doing the heavy compute.
    db_cached = _load_cache_from_db(cache_key)
    if db_cached and _fresh_for_boundaries(zone_type, db_cached['data']):
        age = now - db_cached['computed_at']
        entry = _build_cache_entry(db_cached['data'], now + _GRID_CACHE_TTL)
        _zone_risk_cache[cache_key] = entry
        if age > _GRID_CACHE_TTL:
            _spawn_background_refresh(current_app._get_current_object(), cache_key, lambda: _compute_zone_risk(zone_type))
        return _serve_from_entry(entry)

    # No cache anywhere — single-flight compute so concurrent requests for the
    # same zone_type share one computation instead of stampeding.
    lock = _lock_for(cache_key)
    with lock:
        cached = _zone_risk_cache.get(cache_key)
        if cached and cached['expires'] > now and _fresh_for_boundaries(zone_type, cached['data']):
            return _serve_from_entry(cached)
        data = _compute_zone_risk(zone_type)
        if data is None:
            return jsonify({'error': 'Boundary data not found'}), 404
        entry = _build_cache_entry(data, now + _GRID_CACHE_TTL)
        _zone_risk_cache[cache_key] = entry
        _save_cache_to_db(cache_key, data)
    return _serve_from_entry(entry)


def _require_researcher_or_admin():
    role = get_jwt().get('role', '')
    return role in ('Researcher', 'Admin')


@research_bp.route('/fire-data', methods=['GET'])
@jwt_required()
def fire_data():
    if not _require_researcher_or_admin():
        return jsonify({'error': 'Researcher or Admin access required'}), 403

    days = min(int(request.args.get('days', '7')), 30)
    confidence_min = int(request.args.get('confidence_min', '0'))
    frp_min = float(request.args.get('frp_min', '0'))

    features = []

    # Fetch FIRMS VIIRS data for California bounding box
    if FIRMS_MAP_KEY:
        try:
            # FIRMS's area API takes 1-5 days per request (it rejects more since Nov 2026), so
            # longer windows come in 5-day chunks. NOAA-20: the S-NPP NRT feed went dark Nov 2026.
            import datetime as _dt
            want, back, lines = min(days, 10), 0, []
            while want > 0:
                n = min(want, 5)
                url = f"{FIRMS_BASE}/{FIRMS_MAP_KEY}/VIIRS_NOAA20_NRT/-124,32,-114,42/{n}"
                if back:  # older chunk: n days starting `back + n - 1` days ago
                    url += f"/{_dt.datetime.utcnow().date() - _dt.timedelta(days=back + n - 1)}"
                r = requests.get(url, timeout=30)
                r.raise_for_status()
                chunk = r.text.strip().split('\n')
                lines += chunk if not lines else chunk[1:]
                want, back = want - n, back + n
            if len(lines) > 1:
                headers = lines[0].split(',')
                lat_i = headers.index('latitude') if 'latitude' in headers else None
                lon_i = headers.index('longitude') if 'longitude' in headers else None
                conf_i = headers.index('confidence') if 'confidence' in headers else None
                frp_i = headers.index('frp') if 'frp' in headers else None
                date_i = headers.index('acq_date') if 'acq_date' in headers else None

                for line in lines[1:]:
                    cols = line.split(',')
                    if lat_i is None or lon_i is None:
                        continue
                    try:
                        lat = float(cols[lat_i])
                        lon = float(cols[lon_i])
                        conf = cols[conf_i] if conf_i is not None else 'n'
                        frp = float(cols[frp_i]) if frp_i is not None else 0
                        acq_date = cols[date_i] if date_i is not None else ''
                    except (ValueError, IndexError):
                        continue

                    # Map confidence letters to numbers
                    conf_num = {'l': 30, 'n': 50, 'h': 80}.get(conf.lower(), 50)
                    if conf_num < confidence_min or frp < frp_min:
                        continue

                    features.append({
                        'type': 'Feature',
                        'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
                        'properties': {
                            'confidence': conf_num,
                            'frp': frp,
                            'acq_date': acq_date,
                            'layer': 'firms',
                        },
                    })
        except Exception as e:
            logger.warning('FIRMS fetch failed: %s', e)

    return jsonify({
        'type': 'FeatureCollection',
        'features': features,
        'meta': {'days': days, 'confidence_min': confidence_min, 'frp_min': frp_min},
    })


_WEATHER_WORKERS = 16


def _fetch_live_weather(lat: float, lon: float) -> dict | None:
    """Fetch today's wind, humidity, and air_temp_encoded from Open-Meteo as daily
    aggregates — the definition the model was trained on. Returns None on failure."""
    try:
        w = get_weather_daily(lat, lon)
        return {
            "wind":             w["wind_speed"],
            "humidity":         w["humidity"],
            "air_temp_encoded": (w["temperature_celsius"] + 273.15) / 0.02,
        }
    except Exception:
        return None


# Former _interpolate_feature replaced by data.features.get_feature (imported above).
# The IDW logic now lives in data/features.py as the safety-net fallback.


def _build_risk_grid(evi_ov, air_temp_encoded_ov, wind_ov, humidity_ov, elev_ov, kbdi_ov=None):
    """Generate a grid of risk predictions across California."""
    features = []
    # Grid: lat 32.5-42, lon -124 to -114, step ~0.8 degrees = ~150 points
    lat_start, lat_end, lat_step = 32.5, 42.0, 0.8
    lon_start, lon_end, lon_step = -124.0, -114.0, 0.8

    lat = lat_start
    while lat <= lat_end:
        lon = lon_start
        while lon <= lon_end:
            # Use overrides if provided, otherwise route through get_feature
            evi              = evi_ov if evi_ov is not None else get_feature(lat, lon, "evi")
            air_temp_encoded = air_temp_encoded_ov if air_temp_encoded_ov is not None else get_feature(lat, lon, "air_temp_encoded")
            wind             = wind_ov if wind_ov is not None else get_feature(lat, lon, "wind")
            humidity         = humidity_ov if humidity_ov is not None else get_feature(lat, lon, "humidity")
            elev             = elev_ov if elev_ov is not None else get_feature(lat, lon, "elevation")
            kbdi             = kbdi_ov if kbdi_ov is not None else get_feature(lat, lon, "kbdi")

            try:
                result = predict_from_features(evi, air_temp_encoded, wind, humidity, elev, kbdi)
                features.append({
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {
                        "risk_score": result["risk_score"],
                        "label": result["label"],
                        "evi": round(evi, 1),
                        "air_temp_encoded": round(air_temp_encoded, 1),
                        "wind": round(wind, 1),
                        "humidity": round(humidity, 1),
                        "elevation": round(elev, 1),
                        "kbdi": round(kbdi, 1),
                        "layer": "risk_grid",
                    },
                })
            except Exception as e:
                logger.debug("Grid point (%s,%s) failed: %s", lat, lon, e)
            lon += lon_step
        lat += lat_step

    return features


# California county centroids for risk prediction
CA_COUNTY_CENTROIDS = [
    ("Alameda", 37.65, -121.89), ("Alpine", 38.60, -119.82), ("Amador", 38.45, -120.65),
    ("Butte", 39.67, -121.60), ("Calaveras", 38.20, -120.55), ("Colusa", 39.18, -122.24),
    ("Contra Costa", 37.92, -121.95), ("Del Norte", 41.74, -123.90), ("El Dorado", 38.78, -120.52),
    ("Fresno", 36.95, -119.65), ("Glenn", 39.60, -122.39), ("Humboldt", 40.70, -123.87),
    ("Imperial", 33.04, -115.36), ("Inyo", 36.54, -117.99), ("Kern", 35.35, -118.73),
    ("Kings", 36.07, -119.82), ("Lake", 39.10, -122.75), ("Lassen", 40.67, -120.73),
    ("Los Angeles", 34.32, -118.22), ("Madera", 37.22, -119.76), ("Marin", 38.08, -122.72),
    ("Mariposa", 37.58, -119.97), ("Mendocino", 39.44, -123.39), ("Merced", 37.19, -120.72),
    ("Modoc", 41.59, -120.72), ("Mono", 37.94, -118.89), ("Monterey", 36.24, -121.31),
    ("Napa", 38.50, -122.33), ("Nevada", 39.30, -120.77), ("Orange", 33.72, -117.78),
    ("Placer", 39.06, -120.72), ("Plumas", 40.01, -120.84), ("Riverside", 33.74, -115.99),
    ("Sacramento", 38.45, -121.34), ("San Benito", 36.61, -121.08), ("San Bernardino", 34.84, -116.18),
    ("San Diego", 33.03, -116.74), ("San Francisco", 37.78, -122.42), ("San Joaquin", 37.93, -121.27),
    ("San Luis Obispo", 35.38, -120.45), ("San Mateo", 37.43, -122.36), ("Santa Barbara", 34.74, -119.80),
    ("Santa Clara", 37.23, -121.70), ("Santa Cruz", 37.06, -122.01), ("Shasta", 40.76, -122.04),
    ("Sierra", 39.58, -120.52), ("Siskiyou", 41.59, -122.54), ("Solano", 38.27, -121.93),
    ("Sonoma", 38.53, -122.93), ("Stanislaus", 37.56, -121.00), ("Sutter", 39.03, -121.69),
    ("Tehama", 40.13, -122.24), ("Trinity", 40.81, -123.01), ("Tulare", 36.23, -118.78),
    ("Tuolumne", 38.03, -119.97), ("Ventura", 34.36, -119.13), ("Yolo", 38.69, -121.90),
    ("Yuba", 39.29, -121.35),
]

_county_cache: dict = {"expires": 0.0, "data": None, "params": None}


def _compute_county_risk(evi_ov=None, air_temp_encoded_ov=None, wind_ov=None,
                         humidity_ov=None, elev_ov=None, kbdi_ov=None) -> dict:
    """Heavy path for /risk-by-county. Honors per-feature overrides."""
    overridden = any(v is not None for v in (evi_ov, air_temp_encoded_ov, wind_ov, humidity_ov, elev_ov, kbdi_ov))
    grid = None if overridden else _v35_grid()  # researcher sliders are v3.4's six inputs
    if grid:
        v35_risk = {name: _v35_point(grid, lat, lon) for name, lat, lon in CA_COUNTY_CENTROIDS}
        if sum(v is not None for v in v35_risk.values()) >= 0.9 * len(v35_risk):
            return {"counties": {n: r or {"risk_score": 0, "label": "Low"} for n, r in v35_risk.items()},
                    "overrides": {}, "model": grid.get("model", "v3.5")}
    # Fetch live weather in parallel for all counties (skip if all weather fields are overridden).
    # Same timeout-safe pattern as risk-by-zone: never let a stalled Open-Meteo call 500 the route.
    need_live = air_temp_encoded_ov is None or wind_ov is None or humidity_ov is None
    live_weather: dict[str, dict | None] = {}
    if need_live:
        executor = ThreadPoolExecutor(max_workers=_WEATHER_WORKERS)
        try:
            futures = {executor.submit(_fetch_live_weather, lat, lon): name for name, lat, lon in CA_COUNTY_CENTROIDS}
            try:
                for future in as_completed(futures, timeout=20):
                    try:
                        live_weather[futures[future]] = future.result()
                    except Exception:
                        live_weather[futures[future]] = None
            except Exception as e:
                logger.warning("county weather fetch partial (%s): kept %d/%d", e, len(live_weather), len(futures))
                for fut, name in futures.items():
                    if not fut.done():
                        fut.cancel()
        finally:
            executor.shutdown(wait=False)

    # Parallel-fetch EVI/elevation/KBDI across all 58 county centroids. Worker
    # threads need Flask app context for db.session — pass it explicitly.
    static_features: dict[str, dict] = {}
    need_static = (evi_ov is None) or (elev_ov is None) or (kbdi_ov is None)
    if need_static:
        app_obj = current_app._get_current_object()
        cf_exec = ThreadPoolExecutor(max_workers=_WEATHER_WORKERS)
        try:
            def _load_static(args):
                lat_, lon_ = args
                with app_obj.app_context():
                    return {
                        "evi":  evi_ov  if evi_ov  is not None else get_feature(lat_, lon_, "evi"),
                        "elev": elev_ov if elev_ov is not None else get_feature(lat_, lon_, "elevation"),
                        "kbdi": kbdi_ov if kbdi_ov is not None else get_feature(lat_, lon_, "kbdi"),
                    }
            futures = {cf_exec.submit(_load_static, (lat, lon)): name for name, lat, lon in CA_COUNTY_CENTROIDS}
            try:
                for fut in as_completed(futures, timeout=45):
                    try:
                        static_features[futures[fut]] = fut.result()
                    except Exception:
                        static_features[futures[fut]] = {"evi": 0.0, "elev": 0.0, "kbdi": 200.0}
            except (TimeoutError, FuturesTimeoutError):
                logger.warning("county feature fetch partial: %d/%d finished within budget",
                               len(static_features), len(futures))
                for fut, name in futures.items():
                    if not fut.done():
                        fut.cancel()
        finally:
            cf_exec.shutdown(wait=False)

    names = []
    inputs = []
    quality = []  # 'live' | 'default' per county
    for name, lat, lon in CA_COUNTY_CENTROIDS:
        sf_present = name in static_features
        sf = static_features.get(name, {"evi": evi_ov or 0.0, "elev": elev_ov or 0.0, "kbdi": kbdi_ov if kbdi_ov is not None else 200.0})
        evi, elev, kbdi = sf["evi"], sf["elev"], sf["kbdi"]
        wx   = live_weather.get(name)
        # Batch weather failed for this county (usually a 429): interpolate directly
        # rather than 3 more get_feature calls x 3 retries against the same limit.
        air_temp_encoded = air_temp_encoded_ov if air_temp_encoded_ov is not None else (wx["air_temp_encoded"] if wx else _idw(lat, lon, "air_temp_encoded"))
        wind             = wind_ov             if wind_ov             is not None else (wx["wind"]             if wx else _idw(lat, lon, "wind"))
        humidity         = humidity_ov         if humidity_ov         is not None else (wx["humidity"]         if wx else _idw(lat, lon, "humidity"))
        quality.append("live" if (sf_present and wx) else "default")
        names.append(name)
        inputs.append((evi, air_temp_encoded, wind, humidity, elev, kbdi))
    try:
        batch = predict_batch_features(inputs)
    except Exception:
        batch = [{"risk_score": 0, "label": "Low"}] * len(inputs)
    results = {
        name: {
            **risk,
            "features": {"evi": evi, "air_temp_encoded": air_temp_encoded, "wind": wind, "humidity": humidity, "elevation": elev, "kbdi": kbdi},
            "data_quality": q,
        }
        for name, risk, (evi, air_temp_encoded, wind, humidity, elev, kbdi), q in zip(names, batch, inputs, quality)
    }

    return {"counties": results, "overrides": {"evi": evi_ov, "air_temp_encoded": air_temp_encoded_ov, "wind": wind_ov, "humidity": humidity_ov, "elevation": elev_ov, "kbdi": kbdi_ov}}


@research_bp.route('/risk-by-county', methods=['GET'])
def risk_by_county():
    """Return risk scores per California county — public endpoint, no auth required.

    Three-tier cache (in-memory > Postgres > recompute) only kicks in for the no-overrides
    dashboard case; override requests bypass the persistent cache and recompute every time.
    """
    evi_ov              = request.args.get('evi')
    air_temp_encoded_ov = request.args.get('air_temp_encoded')
    wind_ov             = request.args.get('wind')
    humidity_ov         = request.args.get('humidity')
    elev_ov             = request.args.get('elevation')
    kbdi_ov             = request.args.get('kbdi')

    evi_ov              = float(evi_ov) if evi_ov is not None else None
    air_temp_encoded_ov = float(air_temp_encoded_ov) if air_temp_encoded_ov is not None else None
    wind_ov             = float(wind_ov) if wind_ov is not None else None
    humidity_ov         = float(humidity_ov) if humidity_ov is not None else None
    elev_ov             = float(elev_ov) if elev_ov is not None else None
    kbdi_ov             = float(kbdi_ov) if kbdi_ov is not None else None

    params_key = (evi_ov, air_temp_encoded_ov, wind_ov, humidity_ov, elev_ov, kbdi_ov)
    is_default = params_key == (None, None, None, None, None, None)
    now = time.time()

    if is_default:
        cache_key = 'counties'
        cached = _zone_risk_cache.get(cache_key)
        if cached and cached['expires'] > now:
            return _serve_from_entry(cached)
        db_cached = _load_cache_from_db(cache_key)
        if db_cached:
            age = now - db_cached['computed_at']
            entry = _build_cache_entry(db_cached['data'], now + _GRID_CACHE_TTL)
            _zone_risk_cache[cache_key] = entry
            if age > _GRID_CACHE_TTL:
                _spawn_background_refresh(current_app._get_current_object(), cache_key, _compute_county_risk)
            return _serve_from_entry(entry)
        # Single-flight to prevent cache stampede.
        lock = _lock_for(cache_key)
        with lock:
            cached = _zone_risk_cache.get(cache_key)
            if cached and cached['expires'] > now:
                return _serve_from_entry(cached)
            data = _compute_county_risk()
            entry = _build_cache_entry(data, now + _GRID_CACHE_TTL)
            _zone_risk_cache[cache_key] = entry
            _save_cache_to_db(cache_key, data)
        return _serve_from_entry(entry)

    # Override path — keep the legacy params-keyed in-memory cache, no DB persistence.
    if (_county_cache["data"] is not None
            and _county_cache["expires"] > now
            and _county_cache["params"] == params_key):
        return jsonify(_county_cache["data"])
    data = _compute_county_risk(evi_ov, air_temp_encoded_ov, wind_ov, humidity_ov, elev_ov, kbdi_ov)
    _county_cache["data"] = data
    _county_cache["expires"] = now + _GRID_CACHE_TTL
    _county_cache["params"] = params_key
    return jsonify(data)


@research_bp.route('/risk-grid', methods=['GET'])
@jwt_required()
def risk_grid():
    if not _require_researcher_or_admin():
        return jsonify({'error': 'Researcher or Admin access required'}), 403

    # Optional overrides — None means use interpolated real data
    evi_ov              = request.args.get('evi')
    air_temp_encoded_ov = request.args.get('air_temp_encoded')
    wind_ov             = request.args.get('wind')
    humidity_ov         = request.args.get('humidity')
    elev_ov             = request.args.get('elevation')
    kbdi_ov             = request.args.get('kbdi')

    evi_ov              = float(evi_ov) if evi_ov is not None else None
    air_temp_encoded_ov = float(air_temp_encoded_ov) if air_temp_encoded_ov is not None else None
    wind_ov             = float(wind_ov) if wind_ov is not None else None
    humidity_ov         = float(humidity_ov) if humidity_ov is not None else None
    elev_ov             = float(elev_ov) if elev_ov is not None else None
    kbdi_ov             = float(kbdi_ov) if kbdi_ov is not None else None

    params_key = (evi_ov, air_temp_encoded_ov, wind_ov, humidity_ov, elev_ov, kbdi_ov)

    now = time.time()
    if (_grid_cache["data"] is not None
            and _grid_cache["expires"] > now
            and _grid_cache["params"] == params_key):
        features = _grid_cache["data"]
    else:
        features = _build_risk_grid(evi_ov, air_temp_encoded_ov, wind_ov, humidity_ov, elev_ov, kbdi_ov)
        _grid_cache["data"] = features
        _grid_cache["expires"] = now + _GRID_CACHE_TTL
        _grid_cache["params"] = params_key

    return jsonify({
        "type": "FeatureCollection",
        "features": features,
        "meta": {
            "grid_points": len(features),
            "overrides": {
                "evi": evi_ov, "air_temp_encoded": air_temp_encoded_ov,
                "wind": wind_ov, "humidity": humidity_ov, "elevation": elev_ov,
                "kbdi": kbdi_ov,
            },
        },
    })


_V35_BUILD_LOCK = threading.Lock()


@research_bp.route('/admin/build-v35-grid', methods=['POST'])
def build_v35_grid():
    """Build today's v3.5 grid (every CA land tile) in the background, then refresh the four zone
    caches from it. Called by .github/workflows/risk-grid.yml; returns 202 at once (the build
    takes minutes, beyond gunicorn's 90 s request timeout)."""
    import hmac
    if not hmac.compare_digest(request.headers.get('X-Internal-Token', ''), os.getenv('INTERNAL_CRON_TOKEN') or '\0'):
        return jsonify({'error': 'invalid X-Internal-Token'}), 401
    if not start_v35_build(current_app._get_current_object()):
        return jsonify({'status': 'already running'}), 409
    return jsonify({'status': 'started'}), 202


def start_v35_build(app_obj) -> bool:
    """Start the grid build in a background thread; False when one is already running. Used by the route above
    (GitHub workflow) and by the in-app backstop (start_grid_backstop)."""
    if not _V35_BUILD_LOCK.acquire(blocking=False):
        return False

    def _build_once():
        with app_obj.app_context():
            from zoneinfo import ZoneInfo
            from ml import v35
            t0 = time.time()
            today = datetime.now(ZoneInfo("America/Los_Angeles")).date()

            def feature_in_ctx(lat, lon, name):  # grid worker threads need their own app context
                with app_obj.app_context():
                    return get_feature(lat, lon, name)
            fuel_key = f"v35_fuel_{today}"  # the 90-day fuel request runs once a day
            cached_fuel = (_load_cache_from_db(fuel_key) or {}).get("data")
            power = ((_load_cache_from_db("power_tiles") or {}).get("data") or {}).get("tiles")
            grid, fuel = v35.build_grid(today, feature_in_ctx, cached_fuel, power)
            if not cached_fuel and fuel:
                _save_cache_to_db(fuel_key, fuel)
            _save_cache_to_db(v35.GRID_KEY, grid)
            _V35_MEM.update(grid=grid, loaded=time.time())
            for key in ("zip-codes", "neighborhoods", "census-tracts"):
                data = _compute_zone_risk(key)
                if data is not None:
                    _zone_risk_cache[key] = _build_cache_entry(data, time.time() + _GRID_CACHE_TTL)
                    _save_cache_to_db(key, data)
            data = _compute_county_risk()
            _zone_risk_cache["counties"] = _build_cache_entry(data, time.time() + _GRID_CACHE_TTL)
            _save_cache_to_db("counties", data)
            v35._progress("done")
            logger.info("v3.5 grid built: %d tiles, inputs filled %.2f, %.0fs",
                        len(grid["tiles"]), grid["inputs_filled_mean"], time.time() - t0)

    def _run():
        from sqlalchemy.exc import OperationalError
        try:
            for attempt in (1, 2):
                try:
                    _build_once()
                    break
                except OperationalError as e:
                    # transient Postgres SSL fault ("bad record mac", 2026-11-29 and 2026-12-01): drop the broken pooled
                    # connections and retry the build once; day-cached inputs make the retry cheap
                    if attempt == 2:
                        raise
                    logger.warning("grid build: DB connection fault (%s); disposing the pool and retrying once", str(e).splitlines()[0][:160])
                    with app_obj.app_context():
                        db.session.remove()
                        db.engine.dispose()
        except Exception as e:
            from ml import v35
            # the message too (2026-12-01): a DB error can also stop the failure log, so this status is the only record
            v35.PROGRESS.update(stage="failed", error=f"{type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
            logger.error("grid build failed (the previous grid keeps serving): %s", e, exc_info=True)
        finally:
            _V35_BUILD_LOCK.release()

    threading.Thread(target=_run, name="v35-grid", daemon=True).start()
    return True


def grid_slot_start(now_utc):
    """Start of the current half-day build slot (14:00 or 22:00 UTC = 06:00 / 14:00 PST), same rule as risk-grid.yml."""
    from datetime import timedelta
    day = now_utc.replace(minute=0, second=0, microsecond=0)
    if now_utc.hour >= 22:
        return day.replace(hour=22)
    if now_utc.hour >= 14:
        return day.replace(hour=14)
    return (day - timedelta(days=1)).replace(hour=22)


_BACKSTOP_START, _BACKSTOP_PID = threading.Lock(), [None]


def start_grid_backstop(app, grace_min=10, every_s=300):
    """2026-12-04: GitHub's scheduler ran the 06:00 PST build 2-2.5 h late on consecutive days. 10 min into each slot
    (45 until 2026-12-09, when GitHub was dropping most scheduled runs),
    if the slot still has no grid, the app starts the same build itself; the workflow stays the primary trigger (it
    skips a built slot) and archives whichever build exists.
    Called on every request, starts once per process: Render forks gunicorn workers after create_app, and a thread
    started before the fork never ran (found 2026-12-09; Render runs one worker, so one backstop)."""
    from datetime import datetime, timedelta, timezone
    with _BACKSTOP_START:
        if _BACKSTOP_PID[0] == os.getpid():
            return
        _BACKSTOP_PID[0] = os.getpid()
    from services.job_timers import STATE
    STATE["grid_backstop"] = f"on in pid {os.getpid()}"

    def loop():
        time.sleep(every_s)
        while True:
            try:
                now = datetime.now(timezone.utc); slot = grid_slot_start(now)
                if now - slot >= timedelta(minutes=grace_min):
                    with app.app_context():
                        g = _v35_grid()
                    built = datetime.fromisoformat(g["built_at"]) if g and g.get("built_at") else None
                    if (built is None or built < slot) and start_v35_build(app):
                        logger.warning("grid backstop: slot %s had no build at %s; started one", slot.isoformat(), now.isoformat(timespec="minutes"))
            except Exception as e:
                logger.warning("grid backstop check failed: %s", e)
            time.sleep(every_s)

    threading.Thread(target=loop, name="grid-backstop", daemon=True).start()


_POWER_TILE_RE = __import__("re").compile(r"^-?\d{1,3}\.\d,-?\d{1,3}\.\d$")


@research_bp.route('/admin/power-lines', methods=['POST'])
def upload_power_lines():
    """Daily power-line distances per tile from .github/workflows/power-lines.yml (B2b).
    Validated at the boundary: tile keys, known columns, finite metres within [0, 20 km]."""
    import hmac
    import math
    from ml.power_lines import COLS, CAP_M
    if not hmac.compare_digest(request.headers.get('X-Internal-Token', ''), os.getenv('INTERNAL_CRON_TOKEN') or '\0'):
        return jsonify({'error': 'not found'}), 404
    body = request.get_json(silent=True) or {}
    tiles = body.get("tiles")
    allowed = set(COLS.values())
    if not isinstance(tiles, dict) or not 1000 <= len(tiles) <= 5000:
        return jsonify({'error': 'tiles must be an object of 1000-5000 entries'}), 400
    clean = {}
    for k, v in tiles.items():
        if not isinstance(k, str) or not _POWER_TILE_RE.match(k) or not isinstance(v, dict):
            return jsonify({'error': f'bad tile key {str(k)[:20]}'}), 400
        row = {}
        for c, x in v.items():
            if c not in allowed or not isinstance(x, (int, float)) or not math.isfinite(x) or not 0 <= x <= CAP_M:
                return jsonify({'error': f'bad value at {k}.{str(c)[:20]}'}), 400
            row[c] = float(x)
        clean[k] = row
    sources = {s: int(t) for s, t in (body.get("sources") or {}).items() if s in ("cec", "hifld") and isinstance(t, int)}
    _save_cache_to_db("power_tiles", {"built": str(body.get("built", ""))[:10], "sources": sources, "tiles": clean})
    return jsonify({'stored': len(clean)}), 200


@research_bp.route('/admin/v35-status', methods=['GET'])
def v35_status():
    """Public health check: which model serves the map, grid date, tier spread (gate 12)."""
    from ml import v35
    g = _v35_grid()
    build = {k: v35.PROGRESS.get(k) for k in ("stage", "done", "total", "started_at", "updated_at", "error")} \
        if v35.PROGRESS else None
    from data import open_meteo
    if not g:
        return jsonify({'model': 'v3.4', 'v35_grid': None, 'build': build,
                        'artifact': os.path.basename(v35.ARTIFACT), 'open_meteo_today': open_meteo.snapshot()})
    labels = [t["label"] for t in g["tiles"].values()]
    # v3.9 shadow (scored alongside the live model until promotion): coverage + tier spread from its percentile
    def tier(p):
        return 'Low' if p < 60 else 'Moderate' if p < 80 else 'High' if p < 90 else 'Very High' if p < 97 else 'Extreme'
    sh = [t["v39"][1] for t in g["tiles"].values() if t.get("v39")]
    live_pct = [t.get("percentile") for t in g["tiles"].values() if t.get("v39") and t.get("percentile") is not None]
    shadow = {'tiles_scored': len(sh), 'tiers': {k: sum(1 for p in sh if tier(p) == k) for k in ("Low", "Moderate", "High", "Very High", "Extreme")},
              'mean_abs_pct_diff_vs_live': round(sum(abs(a - b) for a, b in zip(sh, live_pct)) / len(sh), 1) if sh and len(live_pct) == len(sh) else None}
    shadow['artifact_version'] = (g.get('v39_shadow') or {}).get('version')  # which artifact scored this grid (gate 12)
    shadow['lightning'] = (g.get('v39_shadow') or {}).get('lightning')
    shadow['candidate'] = g.get('candidate')  # F1 shadow candidate coverage (never shown)
    shadow['red_flag'] = g.get('red_flag')  # per-tile NWS alert record in the tile log (Ido 2026-12-03)
    shadow['v4'] = g.get('v4_shadow')  # v4.0 shadow coverage (2026-12-05; never shown; probabilities only in the tile log)
    return jsonify({'model': g.get('model', 'v3.5'), 'date': g['date'], 'built_at': g['built_at'], 'tiles': len(labels), 'v39_shadow': shadow,
                    'inputs_filled_mean': g['inputs_filled_mean'],
                    'tiers': {k: labels.count(k) for k in ("Low", "Moderate", "High", "Very High", "Extreme")},
                    'build': build, 'artifact': os.path.basename(v35.ARTIFACT), 'open_meteo_today': open_meteo.snapshot()})


_PREWARM_SECONDS = 90 * 60
_PREWARM_BATCH = 64
_PREWARM_KEY = "prewarm_progress"


@research_bp.route('/admin/prewarm-tiles', methods=['POST'])
def prewarm_tiles():
    """Backfill feature_cache_elevation/_evi/_kbdi for a coarse CA grid.

    Scheduled in-process by services.job_timers. Each call fetches only cache misses.
    """
    import hmac, os
    if not hmac.compare_digest(request.headers.get('X-Internal-Token', ''), os.getenv('INTERNAL_CRON_TOKEN') or '\0'):
        return jsonify({'error': 'invalid X-Internal-Token'}), 401
    from data.live_kbdi import prewarm_initializer
    from data.prewarm_timing import samples
    from ml.live_features import land_tiles

    start = time.monotonic()
    deadline = start + _PREWARM_SECONDS
    app_obj = current_app._get_current_object()
    points = land_tiles()
    if not points:
        return jsonify(error="empty land grid"), 503
    previous = (_load_cache_from_db(_PREWARM_KEY) or {}).get("data") or {}
    db.session.remove()  # avoid holding a connection during provider calls
    offset = previous.get("next", 0) if previous.get("total") == len(points) else 0
    points = points[offset:] + points[:offset]
    evi_slot = threading.Lock()
    power_paused = threading.Event()

    def _warm(point):
        if power_paused.is_set() or time.monotonic() >= deadline:
            return None
        timings = []
        token = samples.set(timings)
        try:
            with app_obj.app_context():
                # Wait before opening a DB connection. Only one background
                # vegetation lookup at a time while Earth Engine is restricted.
                waiting = time.monotonic()
                with evi_slot:
                    timings.append(("evi_queue", time.monotonic() - waiting))
                    if time.monotonic() >= deadline:
                        return None
                    get_feature(*point, "evi")
                get_feature(*point, "elevation")
                get_feature(*point, "kbdi")
            return True, timings
        except Exception:
            logger.exception("prewarm tile failed at %s", point)
            return False, timings
        finally:
            samples.reset(token)

    wrote = failed = 0
    totals = {}
    # Save only a contiguous prefix. After a restart at most one batch is
    # repeated. Wrap around so even a resumed pass refreshes older entries.
    with ThreadPoolExecutor(max_workers=4, initializer=prewarm_initializer(power_paused)) as pool:
        for i in range(0, len(points), _PREWARM_BATCH):
            batch = points[i:i + _PREWARM_BATCH]
            results = list(pool.map(_warm, batch))
            for result in results:
                if result is None:
                    break
                ok, timings = result
                wrote += int(ok)
                failed += int(not ok)
                for provider, seconds in timings:
                    metric = totals.setdefault(provider, {"calls": 0, "seconds": 0.0})
                    metric["calls"] += 1
                    metric["seconds"] += seconds
            done = wrote + failed
            timed_out = done < len(points) and time.monotonic() >= deadline
            report = dict(wrote=wrote, failed=failed, total=len(points), start=offset,
                          next=(offset + done) % len(points) if done < len(points) else 0,
                          timed_out=timed_out, power_paused=power_paused.is_set(), elapsed_s=round(time.monotonic() - start, 1),
                          timings={k: dict(calls=v["calls"], seconds=round(v["seconds"], 2))
                                   for k, v in totals.items()})
            _save_cache_to_db(_PREWARM_KEY, report)
            if power_paused.is_set():
                logger.warning("prewarm tile cache: POWER rate limited after %d/%d tiles, resume at %d",
                               done, len(points), report["next"])
                break
            if timed_out:
                logger.warning("prewarm tile cache: timed out after %d/%d tiles, resume at %d, timings %s",
                               done, len(points), report["next"], report["timings"])
                break
    logger.info("prewarm-tiles: %s", report)
    return jsonify(report)


@research_bp.route('/what-if/inputs', methods=['GET'])
def what_if_inputs():
    """Slider metadata for the live model: every input it uses, grouped by factor."""
    from ml import v35
    # the model that serves the map today (v3.9 via the live switch), not the A x B artifact's own version (v3.7)
    live = v35.serving_model(datetime.now().date()) or v35.load()["meta"].get("version")
    return jsonify({"model": live, "inputs": v35.what_if_meta()})


from services.rate_limit import rate_limited as _rate_limited


@research_bp.route('/what-if', methods=['POST'])
@_rate_limited('what-if', 120, 60)
def what_if():
    """Score the live model on a zone's inputs with any of them changed (researcher sliders).
    Body: {lat, inputs: {key: number|null}, date?}. Every value is validated against its slider range."""
    from ml import v35
    data = request.get_json(silent=True) or {}
    lat, inputs, err = v35.clean_what_if(data.get("lat"), data.get("inputs"))
    if err:
        return jsonify({"error": err}), 400
    date = data.get("date")
    if date is not None:
        try:
            date = datetime.strptime(str(date)[:10], "%Y-%m-%d").date()
        except ValueError:
            return jsonify({"error": "date must be YYYY-MM-DD"}), 400
    return jsonify(v35.what_if(lat, inputs, date))


@research_bp.route('/admin/v35-grid-export', methods=['GET'])
def v35_grid_export():
    """Daily tile log (D13a): today's grid as CSV, every input per tile. Internal token only."""
    import hmac
    from ml import v35
    if not hmac.compare_digest(request.headers.get('X-Internal-Token', ''), os.getenv('INTERNAL_CRON_TOKEN') or '\0'):
        return jsonify({'error': 'invalid X-Internal-Token'}), 401
    grid = _v35_grid()
    if not grid:
        return jsonify({'error': 'no current grid'}), 404
    return Response(v35.grid_to_csv(grid), mimetype='text/csv',
                    headers={'Content-Disposition': f'attachment; filename="tiles_{grid.get("date")}.csv"'})


_TILES_MEM: dict = {}


@research_bp.route('/risk-tiles', methods=['GET'])
def risk_tiles():
    """Model risk per 0.1-degree tile for the Risk Map's model heat map (2026-12-01): tier + percentile only
    (the same facts every zone map already shows), rebuilt once per grid build."""
    g = _v35_grid()
    if not g:
        return jsonify({'status': 'down', 'error': 'no current grid', 'tiles': []}), 503
    if _TILES_MEM.get('built_at') != g['built_at']:
        tiers = ['Low', 'Moderate', 'High', 'Very High', 'Extreme']
        rows = []
        for k, t in g['tiles'].items():
            lat, lon = (float(x) for x in k.split(','))
            rows.append([lat, lon, t.get('percentile'), tiers.index(t['label']) if t.get('label') in tiers else None])
        _TILES_MEM.update(built_at=g['built_at'], body={
            'status': 'ok', 'date': g['date'], 'built_at': g['built_at'], 'model': g.get('model'), 'step': 0.1,
            'tiers': tiers, 'fields': ['lat', 'lon', 'percentile', 'tier_index'], 'tiles': rows})
    resp = jsonify(_TILES_MEM['body'])
    resp.headers['Cache-Control'] = 'public, max-age=600'
    return resp
