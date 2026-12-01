"""Shared Risk Map forecast (/api/ops/forecast): the exact grid and variables of
frontend/src/lib/opsWeather.ts, fetched from Open-Meteo at most once per clock hour for every
visitor (instead of one browser request per visitor). Cells come from data/ops/ops_grid_cells.json,
dumped from the frontend's caGrid() so both sides use the identical 172 cells."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone

import requests

from services.ops_layers import DATA_DIR

FORECAST_URL = 'https://api.open-meteo.com/v1/forecast'
MODEL = 'gfs_hrrr'
HOURS = 13
HOURLY = ('temperature_2m', 'relative_humidity_2m', 'vapour_pressure_deficit', 'wind_speed_10m',
          'wind_direction_10m', 'wind_gusts_10m')
FIELDS = {'temp': 'temperature_2m', 'rh': 'relative_humidity_2m', 'vpd': 'vapour_pressure_deficit',
          'wind': 'wind_speed_10m', 'dir': 'wind_direction_10m', 'gust': 'wind_gusts_10m'}
CACHE_KEY = 'ops_forecast'
FAIL_BACKOFF_S = 120  # after a failed fetch, answer 503 at once for 2 min instead of retrying per request
_fail = {'until': 0.0, 'error': None}
_lock = threading.Lock()

with open(os.path.join(DATA_DIR, 'ops', 'ops_grid_cells.json')) as _fh:
    CELLS = [{'lat': la, 'lon': lo} for la, lo in json.load(_fh)['cells']]


class Unavailable(RuntimeError):
    """The forecast cannot be served now (budget refused or upstream failed): the route answers 503."""


def params() -> dict:
    return {'latitude': ','.join(str(c['lat']) for c in CELLS), 'longitude': ','.join(str(c['lon']) for c in CELLS),
            'hourly': ','.join(HOURLY), 'forecast_hours': HOURS, 'timezone': 'America/Los_Angeles',
            'wind_speed_unit': 'mph', 'temperature_unit': 'fahrenheit', 'models': MODEL}


def hour_key(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime('%Y-%m-%dT%HZ')


def fetch(hour: str) -> dict:
    """One Open-Meteo request for all cells -> the frontend's OpsForecast shape (fetchedAt in epoch ms)."""
    from data.open_meteo import RateLimited, charge, note, prepare, _key
    p = params()
    try:
        charge(p, 'live')
    except RateLimited as e:
        raise Unavailable(f'Open-Meteo budget refused the shared forecast: {e}') from e
    r = requests.get(*prepare(FORECAST_URL, p), timeout=30)
    try:
        note(r)
    except RateLimited as e:
        raise Unavailable(str(e)) from e
    r.raise_for_status()
    rows = r.json()
    rows = rows if isinstance(rows, list) else [rows]
    if len(rows) != len(CELLS):
        raise ValueError(f'Open-Meteo returned {len(rows)} locations for {len(CELLS)} cells')
    pick = lambda k: [[0 if v is None else v for v in (d.get('hourly') or {}).get(k, [])] for d in rows]  # noqa: E731
    now = datetime.now(timezone.utc)
    return {'status': 'ok', 'hour': hour, 'fetched_at': now.isoformat(timespec='seconds'),
            'source': 'Open-Meteo forecast API', 'model': MODEL, 'mode': 'paid' if _key() else 'free',
            'cells': CELLS, 'times': (rows[0].get('hourly') or {}).get('time', []),
            **{name: pick(var) for name, var in FIELDS.items()}, 'fetchedAt': int(now.timestamp() * 1000)}


def current_entry():
    """Cache entry for this clock hour: memory, then the DB copy (survives restarts), then one shared
    fetch under a lock. Raises Unavailable."""
    from services import cache
    hour = hour_key()
    fresh = lambda e: e is not None and (e.get('data') or {}).get('hour') == hour  # noqa: E731
    e = cache._mem.get(CACHE_KEY)
    if fresh(e):
        return e
    with _lock:  # one fetch per hour across all concurrent requests in this process
        e = cache._mem.get(CACHE_KEY)
        if fresh(e):
            return e
        e = cache._load_from_db(CACHE_KEY)
        if fresh(e):
            e['expires'] = time.time() + 3600
            cache._mem[CACHE_KEY] = e
            return e
        if time.time() < _fail['until']:
            raise Unavailable(_fail['error'])
        try:
            data = fetch(hour)
        except Exception as ex:
            from services.failure_digest import redact  # requests errors carry the URL, i.e. the paid apikey
            msg = redact(str(ex) if isinstance(ex, Unavailable) else f'Open-Meteo fetch failed: {type(ex).__name__}: {ex}')
            _fail.update(until=time.time() + FAIL_BACKOFF_S, error=msg)
            import logging
            logging.getLogger(__name__).warning('ops forecast unavailable: %s', msg)
            raise Unavailable(msg) from ex
        e = cache._make_entry(data, 3600)
        cache._mem[CACHE_KEY] = e
        cache._save_to_db(CACHE_KEY, e)  # one ~70 kB row, overwritten each hour
        return e
