"""Firefighter operations layers for the Risk Map (/api/ops/*). Free, key-less public sources only.

Every layer is a list of independent sources run through `collect()`, the routes/shelters.py
pattern: each source is fetched on its own, a failure is logged WARNING (ERROR when every source
is down) and reported per source, and the envelope status is ok / degraded / down. A down source
never looks like "nothing there": its features are absent AND the status says so.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests as http_requests

logger = logging.getLogger(__name__)

TIMEOUT = 25
UA = {'User-Agent': 'FireScope/1.0 (https://firescope.dev)'}
PACIFIC = ZoneInfo('America/Los_Angeles')
# California bounding box (lon_min, lat_min, lon_max, lat_max). Box, not border: it also takes in
# slivers of NV, OR and Baja California.
CA_BBOX = (-124.5, 32.5, -114.1, 42.05)
MAX_PAYLOAD_BYTES = 900_000  # each cached payload stays well under 1 MB (256 MB Postgres)
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data')


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _in_ca(lon, lat) -> bool:
    return CA_BBOX[0] <= lon <= CA_BBOX[2] and CA_BBOX[1] <= lat <= CA_BBOX[3]


def _get(url, params=None, headers=None, timeout=TIMEOUT):
    r = http_requests.get(url, params=params, headers=headers or UA, timeout=timeout)
    r.raise_for_status()
    return r


def collect(layer: str, sources: list, source_label: str, _cap: bool = True, **extra) -> dict:
    """Run (name, label, loader, expect_records) sources in parallel and build the envelope.
    _cap=False only for static files served from memory (never written to Postgres)."""
    def run(src):
        name, label, loader, expect = src
        try:
            feats = loader()
        except Exception as e:
            return name, label, None, f'{type(e).__name__}: {e}'[:300]
        if expect and not feats:
            return name, label, None, 'EmptyResult: 0 records (this source is never empty)'
        return name, label, feats, None

    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        results = list(pool.map(run, sources))
    features, per = [], []
    for name, label, feats, err in results:
        per.append({'name': name, 'label': label, 'ok': err is None, 'count': len(feats or []), 'error': err})
        features.extend(feats or [])
    down = [s for s in per if not s['ok']]
    if down and len(down) == len(per):
        logger.error('ops layer %s: ALL sources down (%s)', layer, '; '.join(f"{s['name']}: {s['error']}" for s in down))
        status = 'down'
    else:
        for s in down:
            logger.warning('ops layer %s: source %s down: %s (serving the other sources)', layer, s['name'], s['error'])
        status = 'degraded' if down else 'ok'
    payload = {'status': status, 'fetched_at': now_iso(), 'source': source_label,
               'sources': per, **extra, 'features': features}
    return cap_payload(payload) if _cap else payload


def cap_payload(payload: dict, limit: int = MAX_PAYLOAD_BYTES) -> dict:
    """Drop trailing features until the JSON fits `limit`; a cut payload is 'degraded' + truncated.
    Callers order features most-important-first."""
    size = len(json.dumps(payload, separators=(',', ':')))
    if size <= limit:
        return payload
    feats = payload['features']
    keep = max(0, int(len(feats) * limit / size * 0.95))
    while keep and len(json.dumps(dict(payload, features=feats[:keep]), separators=(',', ':'))) > limit:
        keep = int(keep * 0.9)
    logger.warning('ops payload over %d bytes (%d): kept %d of %d features', limit, size, keep, len(feats))
    return dict(payload, features=feats[:keep], truncated={'kept': keep, 'total': len(feats)},
                status='down' if payload['status'] == 'down' else 'degraded')


# ---------------------------------------------------------------- geometry helpers (no shapely)

def _clean_ring(ring, nd):
    out = []
    for x, y in ring:
        p = [round(x, nd), round(y, nd)]
        if not out or p != out[-1]:
            out.append(p)
    if len(out) >= 3 and out[0] != out[-1]:
        out.append(out[0])
    return out if len(out) >= 4 else None


def simplify(geom, nd=2):
    """Round coordinates to `nd` decimals (2 = ~1 km) and drop repeated points: display-grade."""
    if not geom:
        return None
    polys = [geom['coordinates']] if geom['type'] == 'Polygon' else geom['coordinates'] if geom['type'] == 'MultiPolygon' else []
    out = []
    for poly in polys:
        outer = _clean_ring(poly[0], nd) if poly else None
        if outer:  # holes that collapse are dropped; a collapsed outer ring drops the polygon
            out.append([outer] + [r for r in (_clean_ring(h, nd) for h in poly[1:]) if r])
    if not out:
        return None
    return {'type': 'Polygon', 'coordinates': out[0]} if len(out) == 1 else {'type': 'MultiPolygon', 'coordinates': out}


def clip_ring(ring, box=CA_BBOX):
    """Sutherland-Hodgman clip of one ring to an axis-aligned box."""
    x0, y0, x1, y1 = box
    edges = [(lambda p: p[0] >= x0, lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[0] <= x1, lambda a, b: (x1, a[1] + (b[1] - a[1]) * (x1 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[1] >= y0, lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1]) / (b[1] - a[1]), y0)),
             (lambda p: p[1] <= y1, lambda a, b: (a[0] + (b[0] - a[0]) * (y1 - a[1]) / (b[1] - a[1]), y1))]
    pts = [tuple(p) for p in ring]
    for inside, cross in edges:
        if not pts:
            break
        src, pts = pts, []
        for i, cur in enumerate(src):
            prev = src[i - 1]
            if inside(cur):
                if not inside(prev):
                    pts.append(cross(prev, cur))
                pts.append(cur)
            elif inside(prev):
                pts.append(cross(prev, cur))
    return pts


# ---------------------------------------------------------------- 1. FIRMS hotspots

# FIRMS public "active fire" files: no MAP_KEY, so these never spend the server key's transaction
# quota (shared with the research endpoints). Same detections as the area API.
FIRMS_FILE = 'https://firms.modaps.eosdis.nasa.gov/data/active_fire/{dir}/csv/{prefix}_USA_contiguous_and_Hawaii_{win}.csv'
FIRMS_SATS = [  # name, label, dir, prefix
    ('viirs_noaa20', 'VIIRS NOAA-20', 'noaa-20-viirs-c2', 'J1_VIIRS_C2'),
    ('viirs_noaa21', 'VIIRS NOAA-21', 'noaa-21-viirs-c2', 'J2_VIIRS_C2'),
    ('viirs_snpp', 'VIIRS S-NPP', 'suomi-npp-viirs-c2', 'SUOMI_VIIRS_C2'),
    ('modis', 'MODIS Aqua/Terra', 'modis-c6.1', 'MODIS_C6_1'),
]
HOTSPOT_HOURS = (6, 24, 48)


def parse_firms_csv(text: str, hours: int, now: datetime | None = None) -> list:
    now = now or datetime.now(timezone.utc)
    if not text.lstrip().startswith('latitude'):
        raise ValueError('not a FIRMS CSV (no header)')
    rows = list(csv.DictReader(io.StringIO(text)))
    out = []
    for r in rows:
        try:
            lat, lon = float(r['latitude']), float(r['longitude'])
            t = datetime.strptime(r['acq_date'] + r['acq_time'].zfill(4), '%Y-%m-%d%H%M').replace(tzinfo=timezone.utc)
        except (KeyError, ValueError):
            continue
        age = (now - t).total_seconds() / 3600
        if not _in_ca(lon, lat) or age > hours:
            continue
        frp = r.get('frp')
        out.append({'lat': lat, 'lon': lon, 'acq_utc': t.isoformat().replace('+00:00', 'Z'),
                    'acq_pacific': t.astimezone(PACIFIC).isoformat(timespec='minutes'),
                    'satellite': r.get('satellite'), 'instrument': r.get('instrument') or ('MODIS' if 'brightness' in r else 'VIIRS'),
                    'frp': float(frp) if frp not in (None, '') else None, 'confidence': r.get('confidence'),
                    'daynight': r.get('daynight'), 'age_h': round(max(age, 0.0), 2)})
    return out


def compute_hotspots(hours: int) -> dict:
    win = '24h' if hours <= 24 else '48h'

    def loader(d, p):
        return lambda: parse_firms_csv(_get(FIRMS_FILE.format(dir=d, prefix=p, win=win)).text, hours)
    srcs = [(n, lbl, loader(d, p), False) for n, lbl, d, p in FIRMS_SATS]  # 0 fires in CA is normal
    payload = collect('hotspots', srcs, 'NASA FIRMS (LANCE NRT active fire files)', hours=hours)
    payload['features'].sort(key=lambda f: f['age_h'])  # newest first: survives truncation
    return payload


# ---------------------------------------------------------------- 2. NWS fire-weather alerts

NWS_ALERTS = 'https://api.weather.gov/alerts/active'
NWS_ZONE_PREFIX = 'https://api.weather.gov/zones/'
FIRE_EVENTS = {'Red Flag Warning', 'Fire Weather Watch', 'Extreme Fire Behavior'}
ZONE_TTL = 7 * 86400


def _zone_shape(url: str):
    """Simplified zone polygon, cached long-term (zone shapes change about once a year)."""
    if not url.startswith(NWS_ZONE_PREFIX):
        raise ValueError(f'unexpected zone URL {url!r}')
    from services.cache import get_cached_data
    key = 'nws_zone_' + re.sub(r'[^A-Za-z0-9]+', '_', url[len(NWS_ZONE_PREFIX):])
    return get_cached_data(key, ZONE_TTL, lambda: {'geometry': simplify(_get(url).json().get('geometry'))},
                           db_freshness_seconds=30 * 86400)['geometry']


def _nws_alerts():
    body = _get(NWS_ALERTS, params={'area': 'CA'}, headers={**UA, 'Accept': 'application/geo+json'}).json()
    if 'features' not in body:
        raise ValueError('NWS alerts response has no features')
    out = []
    for f in body['features']:
        p = f.get('properties') or {}
        if p.get('event') not in FIRE_EVENTS:
            continue
        geom, unresolved = simplify(f.get('geometry'), 3), []
        if geom is None:
            polys = []
            for z in p.get('affectedZones') or []:
                try:
                    g = _zone_shape(z)
                except Exception as e:
                    logger.warning('NWS zone %s unresolved: %s', z, e)
                    g = None
                if g is None:
                    unresolved.append(z.rsplit('/', 1)[-1])
                    continue
                polys += [g['coordinates']] if g['type'] == 'Polygon' else g['coordinates']
            geom = {'type': 'MultiPolygon', 'coordinates': polys} if polys else None
        out.append({'id': p.get('id'), 'event': p.get('event'), 'headline': p.get('headline'),
                    'severity': p.get('severity'), 'onset': p.get('onset'), 'expires': p.get('expires'),
                    'ends': p.get('ends'), 'areas': p.get('areaDesc'), 'sender': p.get('senderName'),
                    'zones': [z.rsplit('/', 1)[-1] for z in p.get('affectedZones') or []],
                    'zones_unresolved': unresolved, 'geometry': geom})
    return out


def compute_fire_weather_alerts() -> dict:
    payload = collect('fire-weather-alerts', [('nws', 'NWS api.weather.gov', _nws_alerts, False)],
                      'NWS active alerts (api.weather.gov)')
    if payload['status'] == 'ok' and any(a['zones_unresolved'] for a in payload['features']):
        payload['status'] = 'degraded'  # an alert without its full polygon must not look complete
    return payload


# ---------------------------------------------------------------- 3. GOES-18 GLM lightning

GLM_BUCKET = 'https://noaa-goes18.s3.amazonaws.com/'
GLM_CELL = 0.1
GLM_BUDGET_S = 40       # gunicorn timeout is 90 s; whatever is not read now is read on the next call
GLM_MAX_HOURS = 6
_glm_memo: dict = {}    # file key -> {'t': start epoch, 'cells': {(lat, lon): n}}; CA flashes only, tiny
_glm_lock = threading.Lock()
_nc_lock = threading.Lock()
_glm_pool = ThreadPoolExecutor(max_workers=16)


def _glm_start(key: str) -> datetime:
    s = re.search(r'_s(\d{4})(\d{3})(\d{2})(\d{2})(\d{2})', key).groups()
    return datetime(int(s[0]), 1, 1, int(s[2]), int(s[3]), int(s[4]), tzinfo=timezone.utc) + timedelta(days=int(s[1]) - 1)


def _glm_list(since: datetime, now: datetime) -> list:
    keys, h = [], since.replace(minute=0, second=0, microsecond=0)
    while h <= now:
        prefix = f'GLM-L2-LCFA/{h.year}/{h.timetuple().tm_yday:03d}/{h.hour:02d}/'
        token = None
        while True:
            params = {'list-type': 2, 'prefix': prefix, **({'continuation-token': token} if token else {})}
            try:
                text = _get(GLM_BUCKET, params=params).text
            except http_requests.HTTPError as exc:
                code = getattr(exc.response, 'status_code', None)
                if code not in (500, 502, 503, 504):
                    raise
                time.sleep(1)
                text = _get(GLM_BUCKET, params=params, timeout=5).text
                logger.warning('GLM listing recovered on retry after HTTP %s', code)
            keys += re.findall(r'<Key>([^<]+\.nc)</Key>', text)
            m = re.search(r'<NextContinuationToken>([^<]+)</NextContinuationToken>', text)
            if not m:
                break
            token = m.group(1)
        h += timedelta(hours=1)
    return [k for k in keys if _glm_start(k) >= since]


def _glm_read(key: str) -> None:
    # Downloads run in parallel; parsing is serialized: netCDF4/HDF5 is not thread-safe (concurrent
    # Dataset() calls crashed the process in testing), so ml.glm.flashes cannot be used from threads.
    import netCDF4  # lazy: only this layer needs it
    import numpy as np
    from ml.glm import CA
    try:
        body = _get(GLM_BUCKET + key, timeout=30).content
    except Exception as e:
        logger.info('GLM file %s failed: %s', key, e)
        return  # failed file: unknown, not zero lightning; retried on the next call
    with _nc_lock, netCDF4.Dataset('mem.nc', memory=body) as ds:
        la, lo = ds['flash_lat'][:].filled(np.nan), ds['flash_lon'][:].filled(np.nan)
    m = (la >= CA[0]) & (la <= CA[1]) & (lo >= CA[2]) & (lo <= CA[3])
    la, lo = la[m], lo[m]
    cells: dict = {}
    for a, b in zip(la, lo):
        c = (round(math.floor(float(a) / GLM_CELL) * GLM_CELL, 1), round(math.floor(float(b) / GLM_CELL) * GLM_CELL, 1))
        cells[c] = cells.get(c, 0) + 1
    with _glm_lock:
        _glm_memo[key] = {'t': _glm_start(key).timestamp(), 'cells': cells}


def _glm_cells(hours: int):
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=hours)
    keys = _glm_list(since, now)
    if not keys:
        raise RuntimeError('S3 listing returned no GLM files for the window')
    with _glm_lock:
        cutoff = (now - timedelta(hours=GLM_MAX_HOURS + 1)).timestamp()
        for k in [k for k, v in _glm_memo.items() if v['t'] < cutoff]:
            del _glm_memo[k]
        todo = [k for k in keys if k not in _glm_memo]
    # newest first so a partial read still covers the most recent minutes
    wait([_glm_pool.submit(_glm_read, k) for k in sorted(todo, reverse=True)], timeout=GLM_BUDGET_S)
    agg: dict = {}
    with _glm_lock:
        read = [_glm_memo[k] for k in keys if k in _glm_memo]
    for v in read:
        for c, n in v['cells'].items():
            cur = agg.setdefault(c, [0, 0.0])
            cur[0] += n
            cur[1] = max(cur[1], v['t'])
    feats = [{'lat': round(c[0] + GLM_CELL / 2, 2), 'lon': round(c[1] + GLM_CELL / 2, 2), 'count': n,
              'latest_utc': datetime.fromtimestamp(t, timezone.utc).isoformat().replace('+00:00', 'Z')}
             for c, (n, t) in agg.items()]
    feats.sort(key=lambda f: f['latest_utc'], reverse=True)
    return feats, len(read), len(keys)


GLM_WARM_EVERY_S = 60
_glm_warm = {'started': False, 'keys': [], 'ok_at': None}


def _glm_warm_loop():
    """Keep the last GLM_MAX_HOURS of files read in the background, newest first, so a request
    never downloads files (2026-12-01: a cold 6 h request took 29.6 s reading files on demand)."""
    while True:
        try:
            now = datetime.now(timezone.utc)
            keys = _glm_list(now - timedelta(hours=GLM_MAX_HOURS), now)
            if not keys:
                raise RuntimeError('No files in GLM listing')
            # Share the inventory immediately. Only the warmer downloads files.
            _glm_warm.update(keys=keys, ok_at=now.timestamp())
            with _glm_lock:
                cutoff = (now - timedelta(hours=GLM_MAX_HOURS + 1)).timestamp()
                for k in [k for k, v in _glm_memo.items() if v['t'] < cutoff]:
                    del _glm_memo[k]
                todo = [k for k in keys if k not in _glm_memo]
            wait([_glm_pool.submit(_glm_read, k) for k in sorted(todo, reverse=True)], timeout=GLM_BUDGET_S)
        except Exception as e:  # never let the warmer die; the next pass retries
            logger.warning('lightning warmer pass failed: %s', e)
        time.sleep(GLM_WARM_EVERY_S)


_glm_start_lock = threading.Lock()


def start_glm_warmer():
    if os.environ.get('PYTEST_CURRENT_TEST'):
        return  # tests drive the functions directly; no background S3 thread
    with _glm_start_lock:  # called per request (app.before_request + the lightning route): start exactly once
        if not _glm_warm['started']:
            _glm_warm['started'] = True
            threading.Thread(target=_glm_warm_loop, daemon=True, name='glm-warmer').start()


def _glm_cells_warm(hours: int):
    """Aggregate from what the warmer already read: no downloads in the request path."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).timestamp()
    keys = [k for k in _glm_warm['keys'] if _glm_start(k).timestamp() >= since]
    agg: dict = {}
    with _glm_lock:
        read = [_glm_memo[k] for k in keys if k in _glm_memo]
    for v in read:
        for c, n in v['cells'].items():
            cur = agg.setdefault(c, [0, 0.0])
            cur[0] += n
            cur[1] = max(cur[1], v['t'])
    feats = [{'lat': round(c[0] + GLM_CELL / 2, 2), 'lon': round(c[1] + GLM_CELL / 2, 2), 'count': n,
              'latest_utc': datetime.fromtimestamp(t, timezone.utc).isoformat().replace('+00:00', 'Z')}
             for c, (n, t) in agg.items()]
    feats.sort(key=lambda f: f['latest_utc'], reverse=True)
    return feats, len(read), len(keys)


def compute_lightning(hours: int) -> dict:
    cov = {}
    if _glm_warm['started'] and not _glm_warm['keys']:
        return {'status': 'down', 'warming': True, 'features': [], 'coverage': {},
                'source': 'NOAA GOES-18 GLM L2 flashes', 'hours': hours}

    def loader():
        feats, n_read, n_files = _glm_cells_warm(hours) if _glm_warm['keys'] else _glm_cells(hours)
        cov.update(files_read=n_read, files_expected=n_files)
        return feats
    payload = collect('lightning', [('glm_goes18', 'GOES-18 GLM (NOAA open data, S3)', loader, False)],
                      'NOAA GOES-18 GLM L2 flashes', hours=hours, cell_deg=GLM_CELL)
    payload['coverage'] = cov
    if _glm_warm['started'] and not cov.get('files_read'):
        payload.update(status='down', warming=True)
    listed = _glm_warm['ok_at']
    if listed and time.time() - listed > 2 * GLM_WARM_EVERY_S and payload['status'] == 'ok':
        payload.update(status='degraded', listing_stale=True)
    if payload['status'] == 'ok' and cov.get('files_read', 0) < cov.get('files_expected', 0):
        payload['status'] = 'degraded'  # partial window: counts are a lower bound until the backlog is read
        logger.warning('lightning: read %d of %d GLM files (backlog continues on the next call)',
                       cov['files_read'], cov['files_expected'])
    return payload


# ---------------------------------------------------------------- 4. station observations

IEM_CURRENTS = 'https://mesonet.agron.iastate.edu/api/1/currents.json'
IEM_NETWORKS = [('CA_ASOS', 'IEM CA_ASOS (airport ASOS/AWOS)'),
                ('CA_DCP', 'IEM CA_DCP (NOAA HADS: RAWS and other GOES-DCP stations)'),
                ('CA_RWIS', 'IEM CA_RWIS (Caltrans road weather)')]
STATION_MAX_AGE_H = 3
KT_TO_MPH = 1.150779


def _raws_points():
    with open(os.path.join(DATA_DIR, 'stations', 'ca_raws.csv')) as fh:
        return [(float(r['latitude']), float(r['longitude'])) for r in csv.DictReader(fh)]


def _near_raws(lat, lon, pts, km=1.5) -> bool:
    c = math.cos(math.radians(lat))
    return any(math.hypot((lat - a) * 111.0, (lon - b) * 111.0 * c) <= km for a, b in pts)


def _iem(network, now=None):
    now = now or datetime.now(timezone.utc)
    rows = _get(IEM_CURRENTS, params={'network': network}).json().get('data')
    if rows is None:
        raise ValueError('IEM currents response has no data')
    raws = _raws_points() if network == 'CA_DCP' else []
    out = []
    for r in rows:
        try:
            t = datetime.fromisoformat(str(r['utc_valid']).replace('Z', '+00:00'))
            lat, lon = float(r['lat']), float(r['lon'])
        except (KeyError, TypeError, ValueError):
            continue
        if (now - t).total_seconds() > STATION_MAX_AGE_H * 3600:
            continue
        rh, sknt = r.get('relh'), r.get('sknt')
        if rh is None and sknt is None:
            continue  # temperature-only gauges (most HADS hydro sites) are not fire-weather stations
        gust = r.get('gust')
        mph = lambda k: None if k is None else round(float(k) * KT_TO_MPH, 1)  # noqa: E731
        out.append({'id': r.get('station'), 'name': r.get('name'), 'network': network,
                    'raws': network == 'CA_DCP' and _near_raws(lat, lon, raws), 'lat': lat, 'lon': lon,
                    'time_utc': t.isoformat().replace('+00:00', 'Z'), 'temp_f': r.get('tmpf'),
                    'rh': None if rh is None else round(float(rh)), 'wind_mph': mph(sknt),
                    'wind_dir': r.get('drct'), 'gust_mph': mph(gust)})
    return out


def compute_stations() -> dict:
    srcs = [(n, lbl, (lambda n=n: _iem(n)), True) for n, lbl in IEM_NETWORKS]
    return collect('stations', srcs, 'Iowa Environmental Mesonet current observations', max_age_h=STATION_MAX_AGE_H)


# ---------------------------------------------------------------- 5. HMS smoke

HMS_KML = 'https://satepsanone.nesdis.noaa.gov/pub/FIRE/web/HMS/Smoke_Polygons/KML/{y}/{m:02d}/hms_smoke{y}{m:02d}{d:02d}.kml'
KML_NS = {'k': 'http://www.opengis.net/kml/2.2'}


def _hms_time(v):
    """'2026335 1300UTC' (year + day-of-year) -> ISO UTC; unparseable -> raw text."""
    m = re.match(r'\s*(\d{4})(\d{3})\s+(\d{2})(\d{2})', v or '')
    if not m:
        return (v or '').strip() or None
    y, doy, hh, mm = map(int, m.groups())
    return (datetime(y, 1, 1, hh, mm, tzinfo=timezone.utc) + timedelta(days=doy - 1)).isoformat().replace('+00:00', 'Z')


def parse_hms_kml(text: str) -> list:
    root = ET.fromstring(text.encode() if isinstance(text, str) else text)
    out = []
    for pm in root.iter('{http://www.opengis.net/kml/2.2}Placemark'):
        desc = pm.findtext('k:description', default='', namespaces=KML_NS)
        dens = re.search(r'Density:\s*(\w+)', desc)
        if not dens:
            continue
        for coords in pm.iterfind('.//k:outerBoundaryIs/k:LinearRing/k:coordinates', KML_NS):
            ring = [tuple(float(v) for v in p.split(',')[:2]) for p in coords.text.split()]
            clipped = _clean_ring(clip_ring(ring), 3)
            if not clipped:
                continue
            g = lambda k: (re.search(k + r':\s*([^<]+)', desc) or [None, None])[1]  # noqa: E731
            out.append({'density': dens.group(1).lower(), 'start_utc': _hms_time(g('Start Time')),
                        'end_utc': _hms_time(g('End Time')), 'satellite': (g('Satellite') or '').strip() or None,
                        'geometry': {'type': 'Polygon', 'coordinates': [clipped]}})
    order = {'heavy': 0, 'medium': 1, 'light': 2}
    out.sort(key=lambda f: order.get(f['density'], 3))
    return out


def compute_smoke() -> dict:
    meta = {}

    def loader():
        today = datetime.now(timezone.utc).date()
        for day in (today, today - timedelta(days=1)):
            r = http_requests.get(HMS_KML.format(y=day.year, m=day.month, d=day.day), headers=UA, timeout=TIMEOUT)
            if r.status_code == 404:
                continue  # today's analysis is published during the UTC day
            r.raise_for_status()
            meta['analysis_date'] = day.isoformat()
            return parse_hms_kml(r.text)
        raise RuntimeError("no HMS smoke analysis for today or yesterday (HTTP 404)")
    payload = collect('smoke', [('hms', 'NOAA NESDIS HMS smoke (KML)', loader, False)], 'NOAA NESDIS Hazard Mapping System')
    payload['analysis_date'] = meta.get('analysis_date')
    if payload['status'] == 'ok' and meta.get('analysis_date') != datetime.now(timezone.utc).date().isoformat():
        payload['status'] = 'degraded'  # serving yesterday's analysis
    return payload


# ---------------------------------------------------------------- 6. facilities (static file)

FACILITIES_FILE = os.path.join(DATA_DIR, 'ops', 'facilities_ca.json')


def compute_facilities() -> dict:
    meta = {}

    def loader():
        with open(FACILITIES_FILE) as fh:
            meta['file'] = json.load(fh)
        return meta['file']['features']
    payload = collect('facilities', [('static', 'backend/data/ops/facilities_ca.json', loader, True)],
                      'USGS National Structures Dataset + CAL FIRE facilities (static build)')
    f = meta.get('file') or {}
    payload['built'], payload['datasets'] = f.get('built'), f.get('sources')
    return payload


# ---------------------------------------------------------------- 7. PSPS (SCE only)

SCE_PSPS = ('https://services5.arcgis.com/z6hI6KRjKHvhNO0r/arcgis/rest/services/'
            'SCE_PSPS_Monitor_and_Planned_Outage_Areas_Active_P/FeatureServer/0/query')


def _epoch_iso(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat().replace('+00:00', 'Z')
    except (TypeError, ValueError):
        return None


def _sce_psps():
    body = _get(SCE_PSPS, params={'where': '1=1', 'outFields': 'COUNTY,PSPS,GrandTotal,StartDate,EndDate,ERT',
                                  'outSR': 4326, 'maxAllowableOffset': 0.002, 'f': 'geojson'}).json()
    if 'error' in body or 'features' not in body:
        raise RuntimeError(f"ArcGIS error: {body.get('error')}")
    out = []
    for f in body['features']:
        p = f.get('properties') or {}
        out.append({'utility': 'SCE', 'county': p.get('COUNTY'), 'customers_psps': p.get('PSPS'),
                    'customers_total': p.get('GrandTotal'), 'start': _epoch_iso(p.get('StartDate')),
                    'end': _epoch_iso(p.get('EndDate')), 'est_restore': p.get('ERT'),
                    'geometry': simplify(f.get('geometry'), 3)})
    return out


def compute_psps() -> dict:
    return collect('psps', [('sce', 'SCE PSPS active outage areas (SCE EOC public layer)', _sce_psps, False)],
                   'Southern California Edison PSPS', coverage_note='SCE territory only: PG&E and SDG&E publish no open PSPS feed')
