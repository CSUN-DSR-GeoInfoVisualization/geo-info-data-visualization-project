"""Universal endpoint response cache.

Three-tier read-through cache with single-flight on misses:
    1. Per-process in-memory dict (fastest, lost on restart)
    2. Postgres endpoint_cache table (survives redeploys)
    3. compute_fn() — the expensive live path

Call sites:
    from services.cache import serve_cached
    return serve_cached(
        cache_key='fire_perimeters',
        ttl_seconds=180,
        compute_fn=fetch_nifc_perimeters,  # returns a dict
    )

Behavior:
    - First request after deploy: in-memory miss → DB read → ~50ms response
    - First request ever (DB empty): single-flight lock → compute_fn() → write
      both layers → respond; concurrent waiters share the result
    - All cache hits: pre-serialized body + ETag + 304-Not-Modified on
      If-None-Match → typical browser revalidation costs ~0 bytes after first
"""
from __future__ import annotations

import hashlib
import json  # used by _load_from_db even when orjson is present (2026-12-01: DB hits were silently dropped)
import logging
import threading
import time as _time
from typing import Callable

from flask import Response, request

try:
    import orjson as _orjson
    def _dumps(obj) -> bytes:
        return _orjson.dumps(obj)
except ImportError:
    import json
    def _dumps(obj) -> bytes:
        return json.dumps(obj, separators=(',', ':')).encode('utf-8')

try:
    import brotli as _brotli  # type: ignore
    def _brotli_compress(b: bytes) -> bytes:
        return _brotli.compress(b, quality=5)  # quality 5: ~10x faster than 11, negligible size diff for JSON
except ImportError:
    _brotli = None
    def _brotli_compress(b: bytes) -> bytes:
        return b  # no-op fallback; Flask-Compress will still compress on the fly

logger = logging.getLogger(__name__)

# Per-key in-memory cache. Each entry: {body, etag, expires}
_mem: dict[str, dict] = {}
# Memory bound (2026-12-03: the API was OOM-killed at 2 GiB). Entries were never evicted, and served entries kept the
# parsed JSON too (several times the size of its text): every History year ever requested stayed in RAM. Now every write
# goes through _remember(): served entries keep bytes only, and past the cap expired entries go first, then the oldest.
# shortcut: recency = last write, not last read; switch to a read-time LRU if hot keys ever get evicted under load.
_MEM_CAP_BYTES = 512 * 1024 * 1024
_mem_size: dict[str, int] = {}
_mem_guard = threading.Lock()


def _entry_size(entry: dict) -> int:
    n = len(entry.get('body') or b'') + len(entry.get('body_br') or b'')
    return n + (4 * len(entry.get('body') or b'') if entry.get('data') is not None else 0)  # parsed JSON: rough upper share


def _remember(cache_key: str, entry: dict, keep_data: bool = True) -> None:
    if not keep_data:
        data = entry.pop('data', None)  # serve_cached only sends bytes; get_cached_data reloads data from the DB tier when it needs it
        if isinstance(data, dict) and 'status' in data:  # the few fields /api/ops/sources reads
            entry['meta'] = {'status': data.get('status'), 'fetched_at': data.get('fetched_at')}
    with _mem_guard:
        _mem.pop(cache_key, None)
        _mem[cache_key] = entry  # re-insert: newest last
        _mem_size[cache_key] = _entry_size(entry)
        total = sum(_mem_size.get(k, 0) for k in _mem)
        if total <= _MEM_CAP_BYTES:
            return
        now = _time.time()
        for k in [k for k, e in _mem.items() if k != cache_key and e.get('expires', 0) <= now] + [k for k in _mem if k != cache_key]:
            if total <= _MEM_CAP_BYTES:
                break
            if k in _mem:
                _mem.pop(k)
                total -= _mem_size.pop(k, 0)
        logger.info('endpoint_cache memory cap: %d entries, ~%d MB kept', len(_mem), total // (1024 * 1024))
# Per-key locks for single-flight compute
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _get_lock(cache_key: str) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(cache_key)
        if lock is None:
            lock = threading.Lock()
            _locks[cache_key] = lock
        return lock


def _normalize_etag(raw: str) -> str:
    s = (raw or '').strip()
    if s.startswith('W/'):
        s = s[2:]
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        if ':' in inner:
            inner = inner.rsplit(':', 1)[0]
        return inner
    return s


def _make_entry(data, ttl_seconds: int, content_type: str = 'application/json') -> dict:
    body = _dumps(data)
    etag = hashlib.md5(body).hexdigest()
    body_br = _brotli_compress(body) if _brotli is not None else None
    return {
        'body': body,
        'body_br': body_br,
        'etag': '"' + etag + '"',
        'content_type': content_type,
        'expires': _time.time() + ttl_seconds,
        'data': data,  # raw payload so get_cached_data() can serve from cache
    }


def _edge(resp: Response, cc: str) -> Response:
    """2026-12-03 edge cache: firescope.dev proxies GET /api/* through Netlify; public cached data opts in to Netlify's
    CDN with the same lifetime the browser gets (proxied responses are never edge-cached without this header)."""
    if cc.startswith('public'):
        resp.headers['Netlify-CDN-Cache-Control'] = cc.replace('public', 'public, durable', 1)  # durable: one cache shared by every edge node
    resp.headers['Vary'] = 'Accept-Encoding'
    return resp


def _respond(entry: dict, cache_control: str | None = None) -> Response:
    cc = cache_control or 'public, max-age=60, stale-while-revalidate=600'
    inm_raw = request.headers.get('If-None-Match', '')
    if inm_raw and _normalize_etag(inm_raw) == _normalize_etag(entry['etag']):
        resp = Response(status=304)
        resp.headers['ETag'] = entry['etag']
        resp.headers['Cache-Control'] = cc
        return _edge(resp, cc)

    # Pre-compressed body fast path: if client accepts br AND we have a cached
    # br body, ship it directly with Content-Encoding: br. Eliminates the per-
    # request Brotli compression cost (was 100-300ms on the 1.4MB DINS payload).
    accept_enc = request.headers.get('Accept-Encoding', '')
    body_br = entry.get('body_br')
    if body_br and 'br' in accept_enc:
        resp = Response(body_br, mimetype=entry.get('content_type', 'application/json'))
        resp.headers['ETag'] = entry['etag']
        resp.headers['Cache-Control'] = cc
        resp.headers['Content-Encoding'] = 'br'
        return _edge(resp, cc)

    resp = Response(entry['body'], mimetype=entry.get('content_type', 'application/json'))
    resp.headers['ETag'] = entry['etag']
    resp.headers['Cache-Control'] = cc
    return _edge(resp, cc)


def _load_from_db(cache_key: str) -> dict | None:
    """Read the DB row directly into an entry shape. Returns None on miss or error."""
    try:
        from models import db, EndpointCache  # noqa: F401
        row = EndpointCache.query.filter_by(cache_key=cache_key).first()
        if not row:
            return None
        body = bytes(row.body)
        body_br = bytes(row.body_br) if getattr(row, 'body_br', None) else None
        try:
            data = json.loads(body)  # so get_cached_data() can serve DB hits
        except Exception:
            data = None
        return {
            'body': body,
            'body_br': body_br,
            'etag': '"' + hashlib.md5(body).hexdigest() + '"',
            'content_type': row.content_type,
            'expires': 0.0,
            'computed_at': _ts(row.computed_at),
            'data': data,
        }
    except Exception as e:
        logger.warning('endpoint_cache DB read failed for %s: %s', cache_key, e)
        try:
            from models import db
            db.session.rollback()
        except Exception:
            pass
        return None


def _save_to_db(cache_key: str, entry: dict) -> bool:
    try:
        from datetime import datetime, timezone
        from models import db, EndpointCache
        # Clear any failed/dirty transaction left by an earlier query on this
        # session, otherwise the commit below silently rolls back and the cache
        # never persists (root-caused 2026-06-03: calfire_incidents never saved).
        try:
            db.session.rollback()
        except Exception:
            pass
        now_dt = datetime.now(timezone.utc)
        row = EndpointCache.query.filter_by(cache_key=cache_key).first()
        if row is None:
            row = EndpointCache(
                cache_key=cache_key,
                body=entry['body'],
                body_br=entry.get('body_br'),
                etag=entry['etag'].strip('"'),
                content_type=entry.get('content_type', 'application/json'),
                computed_at=now_dt,
            )
            db.session.add(row)
        else:
            row.body = entry['body']
            row.body_br = entry.get('body_br')
            row.etag = entry['etag'].strip('"')
            row.content_type = entry.get('content_type', 'application/json')
            # CRITICAL: advance computed_at on every write. Without this the
            # timestamp stayed frozen at first-insert, so freshness checks saw an
            # ever-growing age and recomputed on EVERY request (no cache benefit),
            # which also masked staleness. (Root-caused 2026-06-03.)
            row.computed_at = now_dt
        db.session.commit()
        return True
    except Exception as e:
        logger.warning('endpoint_cache DB write failed for %s: %s', cache_key, e)
        try:
            from models import db
            db.session.rollback()
        except Exception:
            pass
        return False


def serve_cached(
    cache_key: str,
    ttl_seconds: int,
    compute_fn: Callable[[], object],
    *,
    db_freshness_seconds: int | None = None,
    content_type: str = 'application/json',
    cache_control: str | None = None,
) -> Response:
    """Serve a JSON response via the 3-tier cache.

    cache_key: globally unique identifier; rows in endpoint_cache share this key.
    ttl_seconds: how long the in-memory copy is considered fresh.
    db_freshness_seconds: optional — how long the Postgres copy is considered
        fresh. If None, defaults to ttl_seconds * 5 (DB layer outlives memory).
        Set to a large number for effectively-permanent data (historical files).
    compute_fn: zero-arg function that returns the data dict to cache.
    """
    db_freshness = db_freshness_seconds if db_freshness_seconds is not None else ttl_seconds * 5
    now = _time.time()

    ops_layer = cache_key.startswith('ops_')

    def hit(entry):
        # Cap browser and CDN reuse at the remaining lifetime on the origin.
        if ops_layer and cache_control and cache_control.startswith('public'):
            remaining = max(0, int(entry['expires'] - _time.time()))
            return _respond(entry, f'public, max-age={min(300, remaining)}, must-revalidate')
        return _respond(entry, cache_control)

    # Tier 0
    cached = _mem.get(cache_key)
    if cached and cached['expires'] > now:
        return hit(cached)

    # Tier 1
    report_refresh = False
    db_entry = _load_from_db(cache_key)
    if db_entry is not None:
        age = now - (db_entry.get('computed_at') or 0)
        # Observability backstop: if a row's age is wildly past its freshness
        # window, the timestamp is likely frozen — log it loudly so a stuck cache
        # is visible instead of silent, then fall through to recompute regardless.
        if age > max(db_freshness * 4, 3600):
            # On-demand layers can sit idle for days. Report the outcome once.
            report_refresh = ops_layer
            if not report_refresh:
                logger.warning('endpoint_cache %s is %.0fs old (freshness=%ds) — forcing recompute',
                               cache_key, age, db_freshness)
        elif (0 <= age < db_freshness if ops_layer else age <= db_freshness):
            # A database hit must not restart the operations layer's freshness clock.
            if ops_layer:
                db_entry['expires'] = min(now + ttl_seconds, db_entry['computed_at'] + db_freshness)
                _remember(cache_key, db_entry, keep_data=False)
                return hit(db_entry)
            db_entry['expires'] = now + ttl_seconds
            _remember(cache_key, db_entry, keep_data=False)
            return _respond(db_entry)

    # Tier 2: single-flight compute
    outcome = 'refresh failed'
    try:
        with _get_lock(cache_key):
            cached = _mem.get(cache_key)
            if cached and cached['expires'] > now:
                outcome = 'concurrent cache hit'
                return hit(cached)
            data = compute_fn()
            if cache_key.startswith('ops_lightning_') and isinstance(data, dict) and data.get('warming'):
                outcome = 'refresh pending'
                return Response(_dumps(data), status=202, mimetype='application/json',
                                headers={'Cache-Control': 'no-store', 'Retry-After': '5'})
            entry = _make_entry(data, ttl_seconds, content_type)
            _remember(cache_key, entry, keep_data=False)
            saved = _save_to_db(cache_key, entry)
            if report_refresh:
                status = data.get('status') if isinstance(data, dict) else None
                if not saved:
                    outcome = 'refresh persistence failed'
                elif status == 'ok':
                    outcome = 'refresh confirmed'
                elif status == 'degraded':
                    outcome = 'refresh degraded'
                elif status != 'down':
                    outcome = 'refresh status unknown'
    finally:
        if report_refresh:
            logger.warning('endpoint_cache %s %s (previous age=%.0fs, freshness=%ds)',
                           cache_key, outcome, age, db_freshness)
    return _respond(entry, cache_control)


def get_cached_data(
    cache_key: str,
    ttl_seconds: int,
    compute_fn: Callable[[], object],
    *,
    db_freshness_seconds: int | None = None,
):
    """Same 3-tier cache as serve_cached, but returns the raw data dict
    instead of a Flask Response. Use from background jobs / cron endpoints
    that need to consume the cached payload internally without doing an
    HTTP self-call (which would deadlock the gunicorn worker)."""
    db_freshness = db_freshness_seconds if db_freshness_seconds is not None else ttl_seconds * 5
    now = _time.time()

    cached = _mem.get(cache_key)
    if cached and cached['expires'] > now and 'data' in cached:
        return cached['data']

    db_entry = _load_from_db(cache_key)
    if db_entry is not None and 'data' in db_entry:
        age = now - (db_entry.get('computed_at') or 0)
        if age <= db_freshness:
            db_entry['expires'] = now + ttl_seconds
            _remember(cache_key, db_entry)
            return db_entry['data']

    lock = _get_lock(cache_key)
    with lock:
        cached = _mem.get(cache_key)
        if cached and cached['expires'] > now and 'data' in cached:
            return cached['data']
        data = compute_fn()
        entry = _make_entry(data, ttl_seconds)
        _remember(cache_key, entry)
        _save_to_db(cache_key, entry)
    return data


def invalidate(cache_key: str) -> None:
    """Force-evict from both tiers. Used by admin endpoints or migrations."""
    _mem.pop(cache_key, None)
    try:
        from models import db, EndpointCache
        EndpointCache.query.filter_by(cache_key=cache_key).delete()
        db.session.commit()
    except Exception as e:
        logger.warning('endpoint_cache invalidate failed for %s: %s', cache_key, e)
        try:
            from models import db
            db.session.rollback()
        except Exception:
            pass


def _ts(dt) -> float:
    """Epoch seconds; a timezone-less datetime (SQLite) is UTC, like Postgres' timestamptz."""
    import datetime as _dt
    if dt is None:
        return 0.0
    return (dt.replace(tzinfo=_dt.timezone.utc) if dt.tzinfo is None else dt).timestamp()


def _status_meta(body: bytes) -> dict | None:
    try:
        d = json.loads(body)
        return {'status': d.get('status'), 'fetched_at': d.get('fetched_at')} if isinstance(d, dict) else None
    except Exception:
        return None


def warm_from_db_on_boot() -> int:
    """Hydrate in-memory cache from Postgres at app startup. Returns row count."""
    try:
        from models import EndpointCache
        # Skip the per-year fire-history blobs (several MB each, rarely viewed): they
        # load one row at a time on first request (tier 1). Reading every row at
        # boot, with old + new instances overlapping during a deploy, OOM-killed the
        # 256 MB database 11 times (2026-11-20, 2026-11-25).
        rows = EndpointCache.query.filter(~EndpointCache.cache_key.startswith('history_')).all()
        now = _time.time()
        for row in rows:
            body = bytes(row.body)
            body_br = bytes(row.body_br) if getattr(row, 'body_br', None) else None
            _remember(row.cache_key, {
                'body': body,
                'body_br': body_br,
                'etag': '"' + hashlib.md5(body).hexdigest() + '"',
                'content_type': row.content_type,
                # Hot start for recent rows only. 2026-11-30: every row got now+3600, so after a
                # restart an old row (old response shape, e.g. shelters) was served for an hour no
                # matter its age. Rows older than 10 min now go through tier 1's per-route freshness.
                # Operations routes check their individual TTL on first access.
                'expires': 0 if row.cache_key.startswith('ops_') else min(now + 3600, _ts(row.computed_at) + 600),
                **({'meta': _status_meta(body)} if row.cache_key.startswith('ops_') else {}),  # /api/ops/sources after a restart
            })
        logger.info('endpoint_cache: %d rows warmed into memory at boot', len(rows))
        return len(rows)
    except Exception as e:
        logger.warning('endpoint_cache warm-on-boot failed: %s', e)
        return 0
