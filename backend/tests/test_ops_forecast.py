"""/api/ops/forecast: one Open-Meteo fetch per clock hour shared by all requests (Open-Meteo mocked)."""
import threading

import pytest
import requests

from data import open_meteo as om
from services import cache, ops_forecast as of


class _R:
    def __init__(self, body, status=200, text=''):
        self._b, self.status_code, self.text = body, status, text

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _rows(n=None):
    row = {'hourly': {'time': [f'2026-12-01T{h:02d}:00' for h in range(11, 24)], 'temperature_2m': [70] * 13,
                      'relative_humidity_2m': [10] * 13, 'vapour_pressure_deficit': [2.5] * 13,
                      'wind_speed_10m': [20] * 13, 'wind_direction_10m': [45] * 13, 'wind_gusts_10m': [None] + [40] * 12}}
    return [row] * (len(of.CELLS) if n is None else n)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.delenv('OPEN_METEO_API_KEY', raising=False)
    om._budget.update(day=None, used=0.0, exhausted=None, by={}, warned=[])
    cache.invalidate(of.CACHE_KEY)
    of._fail.update(until=0.0, error=None)
    yield
    cache.invalidate(of.CACHE_KEY)


def _mock(monkeypatch, resp, calls):
    def get(url, params=None, timeout=None, **kw):
        assert timeout
        calls.append((url, params))
        return resp() if callable(resp) else resp
    monkeypatch.setattr(of.requests, 'get', get)


def test_grid_matches_the_frontend():
    assert len(of.CELLS) == 172
    p = of.params()
    assert p['models'] == 'gfs_hrrr' and p['forecast_hours'] == 13 and p['wind_speed_unit'] == 'mph'
    assert p['temperature_unit'] == 'fahrenheit' and p['timezone'] == 'America/Los_Angeles'
    assert p['hourly'].split(',') == list(of.HOURLY)
    assert om.weight(p) == 172  # 172 locations x 6 variables x 13 hours: one weighted call each


def test_one_fetch_per_hour_shared_by_concurrent_requests(monkeypatch, client):
    calls = []
    _mock(monkeypatch, lambda: _R(_rows()), calls)
    results = []
    ts = [threading.Thread(target=lambda: results.append(client.get('/api/ops/forecast'))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls) == 1 and all(r.status_code == 200 for r in results)
    d = client.get('/api/ops/forecast').get_json()
    assert len(calls) == 1
    assert calls[0][0] == 'https://api.open-meteo.com/v1/forecast'
    assert d['status'] == 'ok' and d['mode'] == 'free' and d['model'] == 'gfs_hrrr' and d['hour'] == of.hour_key()
    assert len(d['cells']) == 172 and len(d['temp']) == 172 and len(d['times']) == 13
    assert d['gust'][0][0] == 0 and d['gust'][0][1] == 40 and isinstance(d['fetchedAt'], int)
    assert om.snapshot()['by'] == {'live': 172}


def test_restart_reuses_the_db_copy_for_the_same_hour(monkeypatch, client):
    calls = []
    _mock(monkeypatch, lambda: _R(_rows()), calls)
    client.get('/api/ops/forecast')
    cache._mem.pop(of.CACHE_KEY)  # a restart loses memory; the DB row stays
    assert client.get('/api/ops/forecast').status_code == 200 and len(calls) == 1


def test_new_hour_refetches(monkeypatch, client):
    calls = []
    _mock(monkeypatch, lambda: _R(_rows()), calls)
    client.get('/api/ops/forecast')
    monkeypatch.setattr(of, 'hour_key', lambda now=None: '2999-01-01T00Z')
    client.get('/api/ops/forecast')
    assert len(calls) == 2


def test_paid_key_uses_customer_host_and_counts_monthly(monkeypatch, client):
    monkeypatch.setenv('OPEN_METEO_API_KEY', 'dummy-test-key')
    om._month.update(month=None, used=0.0, by={}, warned=[])
    calls = []
    _mock(monkeypatch, lambda: _R(_rows()), calls)
    d = client.get('/api/ops/forecast').get_json()
    assert calls[0][0] == 'https://customer-api.open-meteo.com/v1/forecast' and calls[0][1]['apikey'] == 'dummy-test-key'
    assert d['mode'] == 'paid' and 'dummy-test-key' not in str(d)
    assert om.snapshot()['month_by'] == {'live': 172}
    om._month.update(month=None, used=0.0, by={}, warned=[])


def test_free_budget_refusal_is_503_without_fetching(monkeypatch, client):
    import datetime as dt
    om._budget.update(day=dt.datetime.now(dt.timezone.utc).date(), used=om.LIMITS['live'] - 100)
    calls = []
    _mock(monkeypatch, lambda: _R(_rows()), calls)
    r = client.get('/api/ops/forecast')
    assert r.status_code == 503 and r.get_json()['status'] == 'down' and 'budget' in r.get_json()['error']
    assert calls == []


def test_upstream_failure_is_503_then_backs_off(monkeypatch, client, caplog):
    calls = []
    _mock(monkeypatch, lambda: _R({'error': True}, 502), calls)
    assert client.get('/api/ops/forecast').status_code == 503
    assert client.get('/api/ops/forecast').status_code == 503
    assert len(calls) == 1  # second request answered from the back-off, no second upstream call
    assert any('ops forecast unavailable' in r.message for r in caplog.records)


def test_wrong_location_count_is_503(monkeypatch, client):
    _mock(monkeypatch, lambda: _R(_rows(3)), [])
    assert client.get('/api/ops/forecast').status_code == 503


def test_payload_is_small(monkeypatch, client):
    _mock(monkeypatch, lambda: _R(_rows()), [])
    assert len(client.get('/api/ops/forecast').data) < 200_000


def test_forecast_error_never_publishes_the_apikey(monkeypatch, client):
    """2026-12-01: a failed paid request's error text quotes the URL (with apikey=); the 503 must not."""
    import requests
    from services import ops_forecast, cache
    monkeypatch.setenv("OPEN_METEO_API_KEY", "SECRETKEY123456")
    cache._mem.pop(ops_forecast.CACHE_KEY, None)
    monkeypatch.setattr(cache, "_load_from_db", lambda k: None)
    monkeypatch.setitem(ops_forecast._fail, "until", 0)
    def boom(url, params=None, **k):
        raise requests.HTTPError(f"500 Server Error for url: {url}?apikey={params['apikey']}")
    monkeypatch.setattr(ops_forecast.requests, "get", boom)
    r = client.get("/api/ops/forecast")
    assert r.status_code == 503 and b"SECRETKEY123456" not in r.data and b"apikey=***" in r.data


def test_any_json_response_masks_secret_params(client, app):
    @app.route("/api/_leak_probe")
    def _leak_probe():
        from flask import jsonify
        return jsonify({"error": "failed for url: https://x/forecast?latitude=1&apikey=SECRETKEY123456&y=2"})
    r = client.get("/api/_leak_probe")
    assert b"SECRETKEY123456" not in r.data and b"apikey=***" in r.data


def test_secret_mask_leaves_compressed_bodies_untouched(client, app):
    import gzip
    raw = gzip.compress(b'{"u": "https://x/?apikey=SECRET"}')
    @app.route("/api/_gz_probe")
    def _gz_probe():
        from flask import Response
        return Response(raw, mimetype="application/json", headers={"Content-Encoding": "gzip"})
    assert client.get("/api/_gz_probe").data == raw
