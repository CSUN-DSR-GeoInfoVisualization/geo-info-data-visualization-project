"""
Live Keetch-Byram Drought Index for the inference path.

Fetches the past ~30 days of daily max temperature and precipitation from
NASA POWER's daily endpoint (the same source used to enrich the training
set), looks up the location's mean annual rainfall (R) from the on-disk
cache populated by `ml/build_r_cache.py`, and runs the KBDI iteration.
R cache misses are computed on the fly and written back so the cache
warms naturally as new locations are queried.

Using POWER for both training enrichment and live inference avoids a
training/inference data-source mismatch -- POWER (MERRA-2) and ERA5
report measurably different daily precip and T_max in CA's complex
terrain, and KBDI's 30-day cumulative integral compounds those differences.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone

import logging

import requests

from ml.kbdi import kbdi_final, c_to_f, mm_to_in
from ml.build_r_cache import fetch_30yr_precip_inches, _key as r_key

from data.prewarm_timing import measured

logger = logging.getLogger(__name__)


_R_CACHE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "ml", "training_data", "r_cache.json",
)

_POWER_DAILY_URL  = "https://power.larc.nasa.gov/api/temporal/daily/point"
_POWER_FILL       = -999.0
_POWER_LAG_DAYS   = 3      # POWER daily data is reliably available with ~2-3 day lag
_KBDI_SPINUP_DAYS = 30
_R_FALLBACK_IN    = 18.0   # CA-wide median; only used if R fetch fails entirely

_r_cache_lock = threading.Lock()
_r_cache_mem: dict[str, float] | None = None


# ---------------------------------------------------------------------------
# R cache (on-disk + in-memory, lazy-loaded, write-through on miss)
# ---------------------------------------------------------------------------

def _load_r_cache() -> dict[str, float]:
    """Lazy-load the on-disk R cache into memory. Thread-safe via double-check."""
    global _r_cache_mem
    if _r_cache_mem is not None:
        return _r_cache_mem
    with _r_cache_lock:
        if _r_cache_mem is None:
            try:
                with open(_R_CACHE_PATH) as f:
                    _r_cache_mem = json.load(f)
            except (OSError, json.JSONDecodeError):
                _r_cache_mem = {}
    return _r_cache_mem


def _persist_r_cache() -> None:
    """Atomic write of the in-memory cache to disk. Caller holds _r_cache_lock."""
    cache = _r_cache_mem if _r_cache_mem is not None else {}
    tmp = _R_CACHE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f, indent=2, sort_keys=True)
    os.replace(tmp, _R_CACHE_PATH)


def _r_for(lat: float, lon: float) -> float:
    """Look up R for a location; compute and cache on miss."""
    cache = _load_r_cache()
    key   = r_key(lat, lon)
    r     = cache.get(key)
    if r is not None:
        return r

    r = fetch_30yr_precip_inches(lat, lon)
    if r is None:
        return _R_FALLBACK_IN

    with _r_cache_lock:
        cache[key] = round(r, 3)
        try:
            _persist_r_cache()
        except OSError:
            pass  # in-memory write still succeeded; disk persistence will retry later
    return r


# ---------------------------------------------------------------------------
# 30-day weather window
# ---------------------------------------------------------------------------

_worker = threading.local()


def prewarm_initializer(stop=None):
    """One POWER schedule shared only by workers in this background pool."""
    lock = threading.Lock()
    next_start = 0.0
    stop = stop or threading.Event()

    def pace():
        nonlocal next_start
        while True:
            with lock:
                if stop.is_set():
                    return False
                now = time.monotonic()
                delay = next_start - now
                if delay <= 0:
                    next_start = now + 4.0
                    return True
            time.sleep(delay)  # another worker may extend the pause while we wait

    def pause(seconds):
        nonlocal next_start
        with lock:
            if seconds > 30:  # avoid blocking the pool or moving the whole grid to the paid backup
                stop.set()
            else:
                next_start = max(next_start, time.monotonic() + seconds)

    def initialize():
        _worker.pace = pace
        _worker.pause = pause

    return initialize


def _fetch_30day_weather(lat: float, lon: float) -> list[tuple[float, float]]:
    """
    Fetch the past _KBDI_SPINUP_DAYS days of daily max temperature and
    precipitation from NASA POWER. Returns a chronological list of
    (T_max_F, precip_inches).

    The window ends `_POWER_LAG_DAYS` before today because POWER's daily
    endpoint backfills with a 2-3 day delay. KBDI is a 30-day cumulative
    index, so a few-day shift on the trailing edge is immaterial.
    """
    end   = datetime.now(timezone.utc).date() - timedelta(days=_POWER_LAG_DAYS)
    start = end - timedelta(days=_KBDI_SPINUP_DAYS - 1)

    params = {
        "parameters": "T2M_MAX,PRECTOTCORR",
        "community":  "AG",
        "latitude":   lat,
        "longitude":  lon,
        "start":      start.strftime("%Y%m%d"),
        "end":        end.strftime("%Y%m%d"),
        "format":     "JSON",
    }

    last_err: Exception | None = None
    for attempt in range(3):
        try:
            pace = getattr(_worker, "pace", None)
            if pace and not pace():
                last_err = RuntimeError("429 rate limited, prewarm paused")
                break
            resp = requests.get(_POWER_DAILY_URL, params=params, timeout=20)
            if resp.status_code == 429:
                last_err = RuntimeError("429 rate limited")
                delay = 5 * min(attempt + 1, 2)
                if pace:
                    hint = getattr(resp, "headers", {}).get("Retry-After", "")
                    if hint.isdecimal() and len(hint) <= 9:
                        delay = max(delay, int(hint))
                    _worker.pause(delay)
                elif attempt < 2:
                    time.sleep(delay)
                continue
            resp.raise_for_status()
            payload = resp.json() or {}
            param   = payload.get("properties", {}).get("parameter", {})
            tmax_d  = param.get("T2M_MAX")     or {}
            prec_d  = param.get("PRECTOTCORR") or {}
            if not tmax_d or not prec_d:
                raise ValueError("incomplete POWER payload")

            series: list[tuple[float, float]] = []
            for ymd in sorted(tmax_d.keys()):
                t_c = tmax_d.get(ymd)
                p_mm = prec_d.get(ymd)
                if t_c is None or p_mm is None:
                    continue
                if t_c == _POWER_FILL or p_mm == _POWER_FILL:
                    continue
                series.append((c_to_f(float(t_c)), mm_to_in(float(p_mm))))

            if len(series) < _KBDI_SPINUP_DAYS // 2:
                raise ValueError(f"too few valid days returned ({len(series)})")
            return series

        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            last_err = e
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
        except Exception as e:
            last_err = e
            if attempt < 2:
                time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"NASA POWER 30-day fetch failed: {last_err}")


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------

def get_kbdi(lat: float, lon: float) -> float:
    """Current Keetch-Byram Drought Index (0-800)."""
    return get_kbdi_with_source(lat, lon)[0]


def get_kbdi_with_source(lat: float, lon: float) -> tuple[float, str]:
    """Return the index and the provider of its 30-day weather window."""
    try:
        series = measured("power_window", _fetch_30day_weather, lat, lon)
        source = "nasa_power"
    except Exception as e:
        # Same backup as get_kbdi_at; a measured value beats IDW from sample points.
        try:
            series = measured("open_meteo_archive", _spinup_open_meteo, lat, lon, datetime.utcnow().strftime("%Y-%m-%d"))
        except Exception:
            logger.warning("POWER 30-day fetch failed @ %.3f,%.3f, archive also failed: %s", lat, lon, e)
            raise
        logger.warning("POWER 30-day fetch failed @ %.3f,%.3f, recovered via Open-Meteo archive: %s", lat, lon, e)
        source = "open_meteo"
    r = _r_for(lat, lon)
    return float(kbdi_final(series, r_annual_in=r, initial_kbdi=100.0)), source


def get_kbdi_at(lat: float, lon: float, date_str: str) -> float:
    """KBDI as of a PAST date, from the 30 days of weather preceding it.

    Needed so a matched control row (same point, earlier date) carries the
    drought state of ITS date. Pairing a historical wind with today's KBDI would
    produce a row that never existed — the same class of defect as the
    instantaneous-vs-daily weather mismatch fixed on 2026-07-28.

    Same spinup window and iteration as ml.enrich_kbdi, which is how the
    committed training rows were built, so the values are comparable.
    """
    from ml.enrich_kbdi import fetch_spinup_window

    from data.open_meteo import RateLimited
    try:
        series = fetch_spinup_window(lat, lon, date_str)        # NASA POWER
    except RateLimited:
        raise  # throttled, not down: the backup would change the measurement
    except Exception as e:
        logger.warning("POWER spinup failed @ %.3f,%.3f, using Open-Meteo archive: %s", lat, lon, e)
        series = _spinup_open_meteo(lat, lon, date_str)
    r = _r_for(lat, lon)
    return float(kbdi_final(series, r_annual_in=r, initial_kbdi=100.0))


def _spinup_open_meteo(lat: float, lon: float, date_str: str) -> list[tuple[float, float]]:
    """Backup for ml.enrich_kbdi.fetch_spinup_window: the same 30-day window and the
    same inputs (daily max temperature, daily precipitation) from Open-Meteo's
    archive, returned in the same (T_max_F, precip_in) form."""
    from ml.enrich_kbdi import SPINUP_DAYS
    end = datetime.strptime(date_str, "%Y-%m-%d")
    from data.open_meteo import archive
    r = archive({
        "latitude": lat, "longitude": lon, "timezone": "America/Los_Angeles",
        "start_date": (end - timedelta(days=SPINUP_DAYS - 1)).strftime("%Y-%m-%d"),
        "end_date": end.strftime("%Y-%m-%d"),
        "daily": "temperature_2m_max,precipitation_sum",
    }, timeout=20, priority="fallback")
    r.raise_for_status()
    d = r.json()["daily"]
    series = [(c_to_f(t), mm_to_in(p)) for t, p in zip(d["temperature_2m_max"], d["precipitation_sum"])
              if t is not None and p is not None]
    if len(series) < SPINUP_DAYS // 2:
        raise ValueError(f"too few valid Open-Meteo days ({len(series)})")
    return series
