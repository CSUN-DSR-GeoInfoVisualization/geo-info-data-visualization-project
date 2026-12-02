import logging

import pytest
import requests

from routes import shelters as sh
from services import cache


class _Resp:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error")

    def json(self):
        return self._body


def _pt(lon, lat, **props):
    return {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [lon, lat]}, 'properties': props}


FEMA_PAGE = [
    _pt(-118.2113, 34.0392, shelter_name='Roosevelt High School', state='CA',
        shelter_status_code='CLOSED', city='LOS ANGELES', evacuation_capacity=490),
    _pt(-118.4533, 34.0385, shelter_name='Stoner Recreation Center', state='CA',
        shelter_status_code='CLOSED', city='LOS ANGELES', wheelchair_accessible='YES'),
]
RED_CROSS = [
    # same shelter as FEMA's Stoner row, ~10 m away, now OPEN
    _pt(-118.45325, 34.03848, active_site_name='Stoner Recreation Center', active_state='CA',
        active_site_status='Open', active_county='Los Angeles', active_site_type='Emergency',
        active_site_address='1835 Stoner Ave, Los Angeles, CA 90025', active_shown_site_id=41499),
    _pt(-118.6148, 34.4861, active_site_name='Castaic Sports Complex Gymnasium', active_state='CA',
        active_site_status='Open', active_county='Los Angeles',
        active_site_address='31230 N Castaic Road, Castaic, CA 91384'),
]


def _fake_get(fema=True, red_cross=True):
    def get(url, params=None, **kw):
        assert kw.get('timeout'), "every source fetch must have a timeout"
        if url == sh.FEMA_NSS_URL:
            if not fema:
                return _Resp({'error': {'code': 400, 'message': 'Invalid URL'}}, 400)
            return _Resp({'features': FEMA_PAGE if params['resultOffset'] == 0 else []})
        if url == sh.RED_CROSS_URL:
            if not red_cross:
                raise requests.ConnectTimeout("read timed out")
            return _Resp({'features': [dict(f, properties=dict(f['properties'])) for f in RED_CROSS]})
        raise AssertionError(url)
    return get


@pytest.fixture(autouse=True)
def _clear_cache():
    cache._mem.pop('shelters_ca', None)
    yield
    cache._mem.pop('shelters_ca', None)


def _by_name(data):
    return {f['properties']['shelter_name']: f['properties'] for f in data['features']}


def test_all_sources_up_merges_and_dedupes(monkeypatch, client, caplog):
    monkeypatch.setattr(sh.http_requests, 'get', _fake_get())
    with caplog.at_level(logging.WARNING):
        data = client.get('/api/shelters?state=CA').get_json()
    assert data['type'] == 'FeatureCollection' and data['source_status'] == 'ok'
    assert {s['name']: (s['ok'], s['count'], s['error']) for s in data['sources']} == {
        'red_cross': (True, 2, None), 'fema_nss': (True, 2, None)}
    names = _by_name(data)
    assert len(data['features']) == 3  # Stoner appears in both sources -> one feature
    stoner = names['Stoner Recreation Center']
    assert stoner['source'] == 'red_cross,fema_nss'
    assert stoner['shelter_status_code'] == 'OPEN'            # Red Cross live status wins
    assert stoner['wheelchair_accessible'] == 'YES'           # FEMA fills missing fields
    assert names['Castaic Sports Complex Gymnasium']['city'] == 'Castaic'
    assert names['Castaic Sports Complex Gymnasium']['zip'] == '91384'
    assert names['Roosevelt High School']['source'] == 'fema_nss'
    assert all(f['properties']['state'] == 'CA' for f in data['features'])
    assert not [r for r in caplog.records if r.name == sh.logger.name and r.levelno >= logging.WARNING]


def test_one_source_down_is_flagged_and_others_served(monkeypatch, client, caplog):
    monkeypatch.setattr(sh.http_requests, 'get', _fake_get(fema=False))
    with caplog.at_level(logging.WARNING):
        data = client.get('/api/shelters?state=CA').get_json()
    assert data['source_status'] == 'degraded'
    fema = next(s for s in data['sources'] if s['name'] == 'fema_nss')
    assert fema['ok'] is False and fema['count'] == 0 and fema['error'].startswith('HTTPError')
    assert {f['properties']['source'] for f in data['features']} == {'red_cross'}
    warns = [r for r in caplog.records if r.name == sh.logger.name and r.levelno == logging.WARNING]
    assert len(warns) == 1 and 'shelter source fema_nss down: HTTPError' in warns[0].getMessage()


def test_down_source_reaches_failure_digest(monkeypatch):
    from services import failure_digest as fd
    fd.install()
    with fd._lock:
        fd._counts.clear()
        fd._log.clear()
    monkeypatch.setattr(sh.http_requests, 'get', _fake_get(fema=False))
    sh._compute_shelters()
    keys = list(fd._counts)
    assert any(k.startswith('WARNING [routes.shelters] shelter source fema_nss down: HTTPError') for k in keys)
    assert any('shelter source fema_nss down' in k for k in fd._log)  # -> failure_log table


def test_all_sources_down_is_error_not_fake_zero(monkeypatch, client, caplog):
    monkeypatch.setattr(sh.http_requests, 'get', _fake_get(fema=False, red_cross=False))
    with caplog.at_level(logging.WARNING):
        data = client.get('/api/shelters?state=CA').get_json()
    assert data['source_status'] == 'down' and data['features'] == []
    assert all(s['ok'] is False for s in data['sources'])
    errs = [r for r in caplog.records if r.name == sh.logger.name and r.levelno == logging.ERROR]
    assert len(errs) == 1
    msg = errs[0].getMessage()
    assert 'ALL shelter sources down' in msg and 'ConnectTimeout' in msg and 'HTTPError' in msg


def test_arcgis_error_body_and_empty_inventory_count_as_down(monkeypatch):
    def get(url, params=None, **kw):
        if url == sh.FEMA_NSS_URL:
            return _Resp({'features': []})  # inventory unexpectedly empty
        return _Resp({'error': {'code': 499, 'message': 'Token Required'}})  # HTTP 200 + error body
    monkeypatch.setattr(sh.http_requests, 'get', get)
    data = sh._compute_shelters()
    errs = {s['name']: s['error'] for s in data['sources']}
    assert errs['fema_nss'].startswith('EmptyResult') and 'Token Required' in errs['red_cross']
    assert data['source_status'] == 'down'


def test_dedupe_only_merges_across_sources():
    a = sh._feature({'shelter_name': 'Gym A'}, -118.0, 34.0, 'fema_nss')
    b = sh._feature({'shelter_name': 'GYM-A'}, -118.0005, 34.0, 'fema_nss')   # same source: kept
    c = sh._feature({'shelter_name': 'gym a'}, -118.0001, 34.0, 'red_cross')  # other source, ~9 m: merged
    d = sh._feature({'shelter_name': 'Gym A'}, -118.1, 34.0, 'red_cross')     # ~9 km away: kept
    out = sh._dedupe([a, b, c, d])
    assert len(out) == 3 and out[0]['properties']['source'] == 'fema_nss,red_cross'


def test_red_cross_zero_open_is_normal(monkeypatch):
    def get(url, params=None, **kw):
        if url == sh.FEMA_NSS_URL:
            return _Resp({'features': FEMA_PAGE if params['resultOffset'] == 0 else []})
        return _Resp({'features': []})
    monkeypatch.setattr(sh.http_requests, 'get', get)
    data = sh._compute_shelters()
    assert data['source_status'] == 'ok'
    assert next(s for s in data['sources'] if s['name'] == 'red_cross') == {
        'name': 'red_cross', 'label': 'American Red Cross', 'ok': True, 'count': 0, 'error': None}


def test_internal_alerts_uses_loader_and_skips_when_all_down(monkeypatch, caplog):
    from routes import internal_alerts as ia
    monkeypatch.setattr(sh.http_requests, 'get', _fake_get())
    rows = ia._fetch_open_shelters()
    assert {r['shelter_name'] for r in rows} == {'Stoner Recreation Center', 'Castaic Sports Complex Gymnasium'}
    assert all(r['latitude'] is not None for r in rows)

    cache._mem.pop('shelters_ca', None)
    cache.invalidate('shelters_ca')
    monkeypatch.setattr(sh.http_requests, 'get', _fake_get(fema=False, red_cross=False))
    with caplog.at_level(logging.ERROR):
        assert ia._fetch_open_shelters() == []
    assert any('all shelter sources down' in r.getMessage() for r in caplog.records if r.name == ia.logger.name)


def test_arcgis_get_retries_once_on_timeout(monkeypatch):
    """2026-12-01: a single FEMA timeout dropped the whole source; one retry now."""
    import requests
    from routes import shelters as S
    calls = {"n": 0}

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"features": [{"x": 1}]}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise requests.Timeout("read timed out")
        return R()
    monkeypatch.setattr(S.http_requests, "get", flaky)
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    assert S._arcgis_get("https://example", {}) == [{"x": 1}] and calls["n"] == 2


def test_arcgis_get_retries_once_on_a_gateway_error(monkeypatch):
    """2026-12-01: FEMA's gateway answered 502 three times in a day; one retry now."""
    from routes import shelters as S
    seq = [502, 200]

    class R:
        def __init__(self, code): self.status_code = code
        def raise_for_status(self):
            if self.status_code >= 400: raise RuntimeError(self.status_code)
        def json(self): return {"features": [{"ok": 1}]}
    monkeypatch.setattr(S.http_requests, "get", lambda *a, **k: R(seq.pop(0)))
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    assert S._arcgis_get("https://example", {}) == [{"ok": 1}] and seq == []
