"""Masked EVI pixels (water, triage 2026-12-16) were re-asked from Earth Engine on every request; the fallback value
must not change, only the repeat calls stop."""
import datetime as dt

import data.live_evi_gee as G
from data.features import get_feature, _idw


def test_masked_tile_asks_earth_engine_once(monkeypatch):
    calls = []

    def masked(lat, lon, as_of, newest_valid=False):
        calls.append((lat, lon))
        raise G.NoValidEvi("no valid EVI")
    monkeypatch.setattr(G, "_evi_composite", masked)
    first, second = get_feature(39.09, -120.04, "evi"), get_feature(39.09, -120.04, "evi")
    assert first == second == _idw(39.09, -120.04, "evi")  # same fallback as before the cache
    assert len(calls) == 1


def test_valid_tile_still_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(G, "_evi_composite",
                        lambda lat, lon, as_of, newest_valid=False: calls.append(1) or (0.327, dt.date.today()))
    assert get_feature(34.25, -118.2, "evi") == get_feature(34.25, -118.2, "evi") == 0.327
    assert len(calls) == 1


def test_transient_error_not_cached(monkeypatch):
    calls = []

    def flaky(lat, lon, as_of, newest_valid=False):
        calls.append(1)
        raise RuntimeError("HTTP 429: Too Many Requests")
    monkeypatch.setattr(G, "_evi_composite", flaky)
    get_feature(36.0, -119.0, "evi"), get_feature(36.0, -119.0, "evi")
    assert len(calls) == 2  # a rate limit is retried on the next request, never remembered as "no data"


def test_old_empty_pixel_rechecks_live_sources_once(monkeypatch):
    from models import db, FeatureCacheEvi
    now = dt.datetime.now(dt.timezone.utc)
    db.session.add(FeatureCacheEvi(tile_lat=32.6, tile_lon=-117.1, evi=0, source=G.NO_VALID,
                                  composite_date=dt.date.today() - dt.timedelta(days=14),
                                  fetched_at=now - dt.timedelta(days=14)))
    db.session.commit()
    calls = []
    monkeypatch.setattr(G, "_evi_composite", lambda *a, **kw: calls.append(kw) or (.31, dt.date.today()))
    assert G.get_evi_live(32.6, -117.1) == G.get_evi_live(32.6, -117.1) == .31
    assert calls == [{"newest_valid": True}]


def test_expired_mask_timeout_does_not_renew_negative_cache(monkeypatch):
    import pytest
    from models import db, FeatureCacheEvi
    now = dt.datetime.now(dt.timezone.utc)
    db.session.add(FeatureCacheEvi(tile_lat=36, tile_lon=-120, evi=0, source=G.NO_VALID,
                                  composite_date=dt.date.today() - dt.timedelta(days=1),
                                  fetched_at=now - dt.timedelta(hours=24)))
    db.session.commit()

    def timeout(*args, **kwargs):
        raise TimeoutError()

    monkeypatch.setattr(G, "_evi_composite", timeout)
    with pytest.raises(TimeoutError):
        G.get_evi_live(36, -120)
    monkeypatch.setattr(G, "_evi_composite", lambda *a, **kw: (.27, dt.date.today()))
    assert G.get_evi_live(36, -120) == .27
