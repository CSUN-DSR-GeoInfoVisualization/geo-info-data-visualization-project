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
