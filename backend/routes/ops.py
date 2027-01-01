"""/api/ops/* — firefighter operations layers for the Risk Map. Fetchers live in services/ops_layers.py;
docs in docs/ops-layers.md. Every response: {status: ok|degraded|down, fetched_at, source, sources, features}."""
from flask import Blueprint, jsonify, request

from services import ops_layers as ops
from services import ops_power

ops_bp = Blueprint('ops', __name__)

LIGHTNING_TTL_S = 60

# layer, path, cache key(s), ttl seconds, source, license, cadence
LAYERS = [
    ('hotspots', '/api/ops/hotspots?hours=6|24|48', ['ops_hotspots_6', 'ops_hotspots_24', 'ops_hotspots_48'], 600,
     'NASA FIRMS active fire files (VIIRS NOAA-20/21, S-NPP; MODIS)', 'NASA open data (no restrictions; cite FIRMS)',
     'satellite overpasses, files refresh ~hourly; cached 10 min'),
    ('fire-weather-alerts', '/api/ops/fire-weather-alerts', ['ops_fire_weather_alerts'], 300,
     'NWS api.weather.gov active alerts + zone shapes', 'US Government work, public domain',
     'as issued; cached 5 min, zone shapes 7 days'),
    ('lightning', '/api/ops/lightning?hours=1..6', [f'ops_lightning_{h}' for h in range(1, 7)], LIGHTNING_TTL_S,
     'NOAA GOES-18 GLM L2 (NOAA Open Data Dissemination, AWS S3)', 'NOAA open data, public domain',
     '20 s files, cached 1 min'),
    ('stations', '/api/ops/stations', ['ops_stations'], 600,
     'Iowa Environmental Mesonet currents: CA_ASOS, CA_DCP (HADS, incl. RAWS), CA_RWIS',
     'IEM open data (source networks are US/CA government)', 'obs every 5-60 min; cached 10 min'),
    ('smoke', '/api/ops/smoke', ['ops_smoke'], 900,
     'NOAA NESDIS Hazard Mapping System smoke polygons (KML)', 'US Government work, public domain',
     'several analyses per day; cached 15 min'),
    ('facilities', '/api/ops/facilities', ['ops_facilities'], 86400,
     'USGS National Structures Dataset fire stations + CAL FIRE air attack / helitack bases (static build)',
     'USGS: public domain; CAL FIRE: public dataset, no-warranty disclaimer', 'static, rebuilt manually'),
    ('psps', '/api/ops/psps', ['ops_psps'], 300,
     'SCE PSPS active outage areas (SCE EOC public ArcGIS layer); PG&E PSPS points are in power-outages',
     'Public unauthenticated layer, no stated license', 'live during PSPS events; cached 5 min'),
    ('transmission-lines', '/api/ops/transmission-lines', ['ops_transmission_lines'], 86400,
     'CEC California Electric Transmission Lines + DHS HIFLD Electric Power Transmission Lines (static build)',
     'CEC: free public use with credit, non-commercial (energy.ca.gov/conditions-of-use); HIFLD: public domain',
     'static, rebuilt manually'),
    ('power-outages', '/api/ops/power-outages', ['ops_power_outages'], 300,
     'Cal OES Statewide Power Outages (PG&E, SCE, SDG&E, SMUD; all causes) + PG&E public outage map (PSPS-marked)',
     'Cal OES: Public Use, unverified; PG&E: public unauthenticated map service, no stated license',
     'Cal OES every 15 min, PG&E live; cached 5 min'),
    ('forecast', '/api/ops/forecast', ['ops_forecast'], 3600,
     'Open-Meteo forecast API (NOAA HRRR blended with GFS, gfs_hrrr), 172-cell 0.5 deg CA grid, 13 hours',
     'Open-Meteo (CC BY 4.0 data; paid plan when OPEN_METEO_API_KEY is set)',
     'fetched at most once per clock hour, shared by all visitors'),
]


def _bad(msg):
    return jsonify({'status': 'error', 'error': msg}), 400


def _hours(default, allowed):
    raw = request.args.get('hours', str(default))
    try:
        h = int(raw)
    except ValueError:
        return None
    return h if h in allowed else None


def _serve(key, ttl, compute):
    from services.cache import serve_cached
    return serve_cached(cache_key=key, ttl_seconds=ttl, compute_fn=compute, db_freshness_seconds=ttl,
                        cache_control=f'public, max-age={min(ttl, 300)}')


@ops_bp.route('/ops/hotspots', methods=['GET'])
def hotspots():
    h = _hours(24, ops.HOTSPOT_HOURS)
    if h is None:
        return _bad(f'hours must be one of {list(ops.HOTSPOT_HOURS)}')
    return _serve(f'ops_hotspots_{h}', 600, lambda: ops.compute_hotspots(h))


@ops_bp.route('/ops/fire-weather-alerts', methods=['GET'])
def fire_weather_alerts():
    return _serve('ops_fire_weather_alerts', 300, ops.compute_fire_weather_alerts)


@ops_bp.route('/ops/lightning', methods=['GET'])
def lightning():
    h = _hours(3, range(1, ops.GLM_MAX_HOURS + 1))
    if h is None:
        return _bad(f'hours must be an integer 1-{ops.GLM_MAX_HOURS}')
    ops.start_glm_warmer()  # idempotent; also started at boot
    return _serve(f'ops_lightning_{h}', LIGHTNING_TTL_S, lambda: ops.compute_lightning(h))


@ops_bp.route('/ops/stations', methods=['GET'])
def stations():
    return _serve('ops_stations', 600, ops.compute_stations)


@ops_bp.route('/ops/smoke', methods=['GET'])
def smoke():
    return _serve('ops_smoke', 900, ops.compute_smoke)


_static_entries = {}


def _serve_static(key, compute):
    """Static files in the repo: memory-only cache (no Postgres row for data that ships with the code)."""
    from services.cache import _make_entry, _respond, _mem
    if key not in _static_entries:
        _static_entries[key] = _make_entry(compute(), 86400)
        _mem[key] = _static_entries[key]  # visible to /api/ops/sources
    return _respond(_static_entries[key], 'public, max-age=86400')


@ops_bp.route('/ops/facilities', methods=['GET'])
def facilities():
    return _serve_static('ops_facilities', ops.compute_facilities)


@ops_bp.route('/ops/transmission-lines', methods=['GET'])
def transmission_lines():
    return _serve_static('ops_transmission_lines', ops_power.compute_transmission)


@ops_bp.route('/ops/power-outages', methods=['GET'])
def power_outages():
    return _serve('ops_power_outages', 300, ops_power.compute_power_outages)


@ops_bp.route('/ops/psps', methods=['GET'])
def psps():
    return _serve('ops_psps', 300, ops.compute_psps)


@ops_bp.route('/ops/forecast', methods=['GET'])
def forecast():
    """Risk Map forecast shared by every visitor: one Open-Meteo fetch per clock hour. 503 (the
    browser then calls Open-Meteo itself) when the budget refuses or Open-Meteo fails."""
    from services import ops_forecast
    from services.cache import _respond
    try:
        entry = ops_forecast.current_entry()
    except ops_forecast.Unavailable as e:
        resp = jsonify({'status': 'down', 'fetched_at': ops.now_iso(), 'source': 'Open-Meteo forecast API',
                        'error': str(e), 'features': []})
        resp.headers['Cache-Control'] = 'no-store'
        return resp, 503
    return _respond(entry, 'public, max-age=300')


@ops_bp.route('/ops/sources', methods=['GET'])
def sources():
    """Layer catalog with the status of the last cached fetch (no upstream calls)."""
    from datetime import datetime, timezone
    from services.cache import _mem
    now = datetime.now(timezone.utc)
    out = []
    for layer, path, keys, ttl, source, lic, cadence in LAYERS:
        seen = [(_mem[k].get('data') or _mem[k].get('meta') or {}) for k in keys if k in _mem]  # served entries keep only meta (cache memory cap)
        seen = [d for d in seen if isinstance(d, dict) and d.get('status')]
        last = max(seen, key=lambda d: d.get('fetched_at') or '', default=None)
        expired = None
        if last and last.get('fetched_at') and layer not in ('facilities', 'transmission-lines'):
            try:
                age = (now - datetime.fromisoformat(last['fetched_at'])).total_seconds()
                expired = not 0 <= age < ttl
            except (TypeError, ValueError):
                pass
        out.append({'expired': expired, 'layer': layer, 'endpoint': path, 'source': source, 'license': lic, 'cadence': cadence,
                    'cache_ttl_s': ttl, 'status': last['status'] if last else 'unknown',
                    'fetched_at': last.get('fetched_at') if last else None})
    resp = jsonify({'status': 'ok', 'fetched_at': ops.now_iso(), 'source': 'FireScope', 'features': out})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


# ---------------------------------------------------------------- point weather (Dashboard)
# One Open-Meteo call per ~1 km location per 15 min, shared by every visitor, instead of each browser
# calling Open-Meteo itself (2026-12-01: a shared/home IP ran out of the free per-IP daily limit and
# the Dashboard's current conditions and 7-day chart went blank). Memory only: per-location rows would
# fill the small Postgres.
POINT_TTL_S = 900
POINT_MAX = 2000
_point_cache: dict = {}
_POINT_URL = 'https://api.open-meteo.com/v1/forecast'


@ops_bp.route('/ops/point-weather', methods=['GET'])
def point_weather():
    import time
    import requests
    from data.open_meteo import RateLimited, charge, note, prepare
    from services.failure_digest import redact
    try:
        lat, lon = round(float(request.args['lat']), 2), round(float(request.args['lon']), 2)
    except (KeyError, ValueError, TypeError):
        return _bad('lat and lon are required numbers')
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return _bad('lat/lon out of range')
    now = time.time()
    hit = _point_cache.get((lat, lon))
    if hit and hit[0] > now:
        resp = jsonify(hit[1])
    else:
        params = {'latitude': lat, 'longitude': lon,
                  'current': 'temperature_2m,relative_humidity_2m,wind_speed_10m,wind_gusts_10m',
                  'hourly': 'visibility', 'daily': 'temperature_2m_max,relative_humidity_2m_mean,wind_speed_10m_max',
                  'temperature_unit': 'fahrenheit', 'wind_speed_unit': 'mph', 'timezone': 'auto', 'forecast_days': 7}
        try:
            charge(params, 'live')
            r = requests.get(*prepare(_POINT_URL, params), timeout=12)
            note(r)
            r.raise_for_status()
            body = r.json()
        except RateLimited as e:
            return jsonify({'status': 'down', 'error': redact(str(e))}), 503
        except Exception as e:  # requests errors quote the URL (and, with a paid key, the apikey)
            logger.warning('point weather failed: %s', redact(f'{type(e).__name__}: {e}'))
            return jsonify({'status': 'down', 'error': 'weather source unavailable'}), 503
        if len(_point_cache) >= POINT_MAX:
            for k in sorted(_point_cache, key=lambda k: _point_cache[k][0])[:POINT_MAX // 10]:
                _point_cache.pop(k, None)
        _point_cache[(lat, lon)] = (now + POINT_TTL_S, body)
        resp = jsonify(body)
    resp.headers['Cache-Control'] = 'public, max-age=300'
    return resp
