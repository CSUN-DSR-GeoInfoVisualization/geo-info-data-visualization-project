"""/api/ops/* layers: ok / degraded / down per endpoint, input validation, payload cap (HTTP mocked)."""
import logging
from datetime import datetime, timedelta, timezone

import pytest
import requests

from routes import ops as ops_routes
from services import cache
from services import ops_layers as ops

NOW = datetime.now(timezone.utc)


class _Resp:
    def __init__(self, body=None, status=200, text=None):
        self._body, self.status_code = body, status
        self.text = text if text is not None else ''
        self.content = self.text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code} Error')

    def json(self):
        return self._body


def _route(monkeypatch, table):
    """table: list of (url substring, response or exception). First match wins."""
    def get(url, params=None, headers=None, timeout=None, **kw):
        assert timeout, 'every upstream fetch needs a timeout'
        for frag, resp in table:
            if frag in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp
        raise AssertionError(f'unexpected URL {url}')
    monkeypatch.setattr(ops.http_requests, 'get', get)


@pytest.fixture(autouse=True)
def _clear():
    def wipe():
        for k in [k for k in cache._mem if k.startswith(('ops_', 'nws_zone_'))]:
            cache._mem.pop(k)
        ops_routes._static_entries.clear()
        ops._glm_memo.clear()
    wipe()
    yield
    wipe()


# ---------------------------------------------------------------- hotspots

HDR = 'latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,confidence,version,bright_ti5,frp,daynight\n'


def _row(lat, lon, t, sat='N20'):
    return f'{lat},{lon},330,0.4,0.4,{t:%Y-%m-%d},{t:%H%M},{sat},nominal,2.0NRT,290,5.5,D\n'


def _firms(n20=True, others=True):
    csv_n20 = HDR + _row(38.5, -121.5, NOW - timedelta(hours=2)) + _row(21.0, -97.8, NOW - timedelta(hours=1)) \
        + _row(36.0, -119.0, NOW - timedelta(hours=10))
    t = [('J1_VIIRS', _Resp(text=csv_n20) if n20 else requests.ConnectionError('down'))]
    t += [(p, _Resp(text=HDR) if others else requests.ConnectTimeout('timeout')) for p in ('J2_VIIRS', 'SUOMI', 'MODIS')]
    return t


def test_hotspots_ok_filters_to_ca_and_window(monkeypatch, client):
    _route(monkeypatch, _firms())
    d = client.get('/api/ops/hotspots?hours=6').get_json()
    assert d['status'] == 'ok' and d['hours'] == 6 and d['fetched_at'] and d['source']
    assert len(d['features']) == 1  # Mexico row and the 10 h-old row are dropped
    f = d['features'][0]
    assert (f['lat'], f['lon'], f['satellite'], f['frp'], f['confidence']) == (38.5, -121.5, 'N20', 5.5, 'nominal')
    assert f['acq_utc'].endswith('Z') and f['acq_pacific'] and 1.9 <= f['age_h'] <= 2.1


def test_hotspots_degraded_when_one_satellite_down(monkeypatch, client, caplog):
    _route(monkeypatch, _firms(n20=False))
    with caplog.at_level(logging.WARNING):
        d = client.get('/api/ops/hotspots?hours=24').get_json()
    assert d['status'] == 'degraded'
    assert {s['name']: s['ok'] for s in d['sources']}['viirs_noaa20'] is False
    assert any('viirs_noaa20' in r.message and r.levelno == logging.WARNING for r in caplog.records)


def test_hotspots_down_is_not_empty_ok(monkeypatch, client, caplog):
    _route(monkeypatch, _firms(n20=False, others=False))
    with caplog.at_level(logging.WARNING):
        d = client.get('/api/ops/hotspots').get_json()
    assert d['status'] == 'down' and d['features'] == []
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_hotspots_html_error_page_counts_as_down(monkeypatch, client):
    _route(monkeypatch, [('firms', _Resp(text='<html>maintenance</html>'))])
    assert client.get('/api/ops/hotspots').get_json()['status'] == 'down'


@pytest.mark.parametrize('q', ['hours=5', 'hours=72', 'hours=abc', 'hours=-1', 'hours=0'])
def test_hotspots_hours_validation(client, q):
    r = client.get('/api/ops/hotspots?' + q)
    assert r.status_code == 400 and r.get_json()['status'] == 'error'


# ---------------------------------------------------------------- fire-weather alerts

ZONE_URL = 'https://api.weather.gov/zones/fire/CAZ288'
SQUARE = {'type': 'Polygon', 'coordinates': [[[-118.0, 34.0], [-117.0, 34.0], [-117.0, 35.0], [-118.0, 35.0], [-118.0, 34.0]]]}


def _alerts(zone_ok=True, api_ok=True):
    feats = [{'geometry': None, 'properties': {'id': 'a1', 'event': 'Red Flag Warning', 'headline': 'RFW',
                                               'onset': '2026-12-01T10:00:00-08:00', 'expires': '2026-12-02T10:00:00-08:00',
                                               'areaDesc': 'LA County Mountains', 'affectedZones': [ZONE_URL]}},
             {'geometry': SQUARE, 'properties': {'id': 'a2', 'event': 'Flood Watch', 'affectedZones': []}}]
    return [('/alerts/active', _Resp({'features': feats}) if api_ok else requests.HTTPError('503')),
            (ZONE_URL, _Resp({'geometry': SQUARE}) if zone_ok else requests.ConnectionError('zone down'))]


def test_alerts_ok_resolves_zone_geometry_and_filters_events(monkeypatch, client):
    _route(monkeypatch, _alerts())
    d = client.get('/api/ops/fire-weather-alerts').get_json()
    assert d['status'] == 'ok' and len(d['features']) == 1
    a = d['features'][0]
    assert a['event'] == 'Red Flag Warning' and a['areas'] == 'LA County Mountains' and a['zones'] == ['CAZ288']
    assert a['geometry']['type'] == 'MultiPolygon' and a['geometry']['coordinates'][0] == SQUARE['coordinates']


def test_alerts_degraded_when_zone_unresolved(monkeypatch, client, caplog):
    _route(monkeypatch, _alerts(zone_ok=False))
    with caplog.at_level(logging.WARNING):
        d = client.get('/api/ops/fire-weather-alerts').get_json()
    assert d['status'] == 'degraded' and d['features'][0]['zones_unresolved'] == ['CAZ288']
    assert any('CAZ288' in r.message for r in caplog.records)


def test_alerts_down(monkeypatch, client):
    _route(monkeypatch, _alerts(api_ok=False))
    d = client.get('/api/ops/fire-weather-alerts').get_json()
    assert d['status'] == 'down' and d['features'] == []


def test_zone_url_must_be_nws():
    with pytest.raises(ValueError):
        ops._zone_shape('https://evil.example/zones/x')


# ---------------------------------------------------------------- lightning

def _glm_key(t):
    return f'GLM-L2-LCFA/x/OR_GLM-L2-LCFA_G18_s{t:%Y}{t.timetuple().tm_yday:03d}{t:%H%M%S}0_e.nc'


def _fake_glm(monkeypatch, keys, readable):
    monkeypatch.setattr(ops, '_glm_list', lambda since, now: keys)

    def read(key):
        if key in readable:
            ops._glm_memo[key] = {'t': ops._glm_start(key).timestamp(), 'cells': {(38.5, -121.0): 3}}
    monkeypatch.setattr(ops, '_glm_read', read)


def test_lightning_ok_aggregates_cells(monkeypatch, client):
    keys = [_glm_key(NOW - timedelta(minutes=m)) for m in (5, 30)]
    _fake_glm(monkeypatch, keys, set(keys))
    d = client.get('/api/ops/lightning?hours=1').get_json()
    assert d['status'] == 'ok' and d['coverage'] == {'files_read': 2, 'files_expected': 2}
    assert d['features'] == [{'lat': 38.55, 'lon': -120.95, 'count': 6,
                              'latest_utc': ops._glm_start(keys[0]).isoformat().replace('+00:00', 'Z')}]


def test_lightning_partial_window_is_degraded(monkeypatch, client):
    keys = [_glm_key(NOW - timedelta(minutes=m)) for m in (5, 30)]
    _fake_glm(monkeypatch, keys, {keys[0]})
    d = client.get('/api/ops/lightning?hours=3').get_json()
    assert d['status'] == 'degraded' and d['coverage'] == {'files_read': 1, 'files_expected': 2}


def test_lightning_down_when_listing_fails(monkeypatch, client):
    _route(monkeypatch, [('noaa-goes18', requests.ConnectionError('s3 down'))])
    d = client.get('/api/ops/lightning?hours=1').get_json()
    assert d['status'] == 'down' and d['features'] == []


@pytest.mark.parametrize('q', ['hours=0', 'hours=7', 'hours=1.5', 'hours='])
def test_lightning_hours_validation(client, q):
    assert client.get('/api/ops/lightning?' + q).status_code == 400


# ---------------------------------------------------------------- stations

def _obs(sid, net, minutes_ago, **kw):
    t = NOW - timedelta(minutes=minutes_ago)
    return {'station': sid, 'name': sid, 'network': net, 'lat': 34.08, 'lon': -118.8,
            'utc_valid': t.strftime('%Y-%m-%dT%H:%M:00Z'), 'tmpf': 70.0, 'relh': 12.4, 'sknt': 20.0,
            'drct': 40.0, 'gust': 35.0, **kw}


def _iem(monkeypatch, up=('CA_ASOS', 'CA_DCP', 'CA_RWIS')):
    rows = {'CA_ASOS': [_obs('LAX', 'CA_ASOS', 20), _obs('OLD', 'CA_ASOS', 600)],
            'CA_DCP': [_obs('PPEC1', 'CA_DCP', 30), _obs('HYDRO', 'CA_DCP', 30, relh=None, sknt=None)],
            'CA_RWIS': [_obs('R1', 'CA_RWIS', 10)]}

    def get(url, params=None, headers=None, timeout=None, **kw):
        assert timeout
        n = params['network']
        if n not in up:
            raise requests.ConnectionError('iem down')
        return _Resp({'data': rows[n]})
    monkeypatch.setattr(ops.http_requests, 'get', get)
    monkeypatch.setattr(ops, '_raws_points', lambda: [(34.08, -118.8)])


def test_stations_ok_drops_stale_and_non_fire_weather(monkeypatch, client):
    _iem(monkeypatch)
    d = client.get('/api/ops/stations').get_json()
    assert d['status'] == 'ok'
    by = {f['id']: f for f in d['features']}
    assert set(by) == {'LAX', 'PPEC1', 'R1'}
    p = by['PPEC1']
    assert p['raws'] is True and p['rh'] == 12 and p['wind_mph'] == 23.0 and p['gust_mph'] == 40.3 and p['wind_dir'] == 40.0
    assert by['LAX']['raws'] is False


def test_stations_degraded_and_down(monkeypatch, client):
    _iem(monkeypatch, up=('CA_ASOS', 'CA_RWIS'))
    assert client.get('/api/ops/stations').get_json()['status'] == 'degraded'
    cache.invalidate('ops_stations')
    _iem(monkeypatch, up=())
    d = client.get('/api/ops/stations').get_json()
    assert d['status'] == 'down' and d['features'] == []


# ---------------------------------------------------------------- smoke

KML = """<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><Folder>
<Placemark><description><![CDATA[Start Time: 2026335 1300UTC<br>End Time: 2026335 1600UTC<br>Density: Heavy<br>Satellite: GOES-WEST</div>]]></description>
<Polygon><outerBoundaryIs><LinearRing><coordinates>-126,36,0 -120,36,0 -120,38,0 -126,38,0 -126,36,0</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>
<Placemark><description><![CDATA[Density: Light]]></description>
<Polygon><outerBoundaryIs><LinearRing><coordinates>-90,30,0 -80,30,0 -80,35,0 -90,30,0</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>
</Folder></Document></kml>"""


def _hms_name(day):
    return f'hms_smoke{day:%Y%m%d}.kml'


def test_smoke_ok_clips_to_ca(monkeypatch, client):
    _route(monkeypatch, [(_hms_name(NOW.date()), _Resp(text=KML))])
    d = client.get('/api/ops/smoke').get_json()
    assert d['status'] == 'ok' and d['analysis_date'] == NOW.date().isoformat()
    assert len(d['features']) == 1  # the Gulf-coast polygon is outside the CA box
    f = d['features'][0]
    assert f['density'] == 'heavy' and f['start_utc'] == '2026-12-01T13:00:00Z' and f['satellite'] == 'GOES-WEST'
    assert min(x for x, _ in f['geometry']['coordinates'][0]) == ops.CA_BBOX[0]  # clipped at the box edge


def test_smoke_degraded_on_yesterday_and_down_on_none(monkeypatch, client):
    y = NOW.date() - timedelta(days=1)
    _route(monkeypatch, [(_hms_name(NOW.date()), _Resp(status=404)), (_hms_name(y), _Resp(text=KML))])
    d = client.get('/api/ops/smoke').get_json()
    assert d['status'] == 'degraded' and d['analysis_date'] == y.isoformat()
    cache.invalidate('ops_smoke')
    _route(monkeypatch, [('hms_smoke', _Resp(status=404))])
    assert client.get('/api/ops/smoke').get_json()['status'] == 'down'


# ---------------------------------------------------------------- facilities, psps, sources

def test_facilities_ok_from_static_file(client):
    d = client.get('/api/ops/facilities').get_json()
    assert d['status'] == 'ok' and len(d['features']) > 3000 and d['built']
    assert {'fire_station', 'air_attack_base', 'helitack_base'} <= {f['kind'] for f in d['features']}


def test_facilities_down_when_file_missing(monkeypatch, client):
    monkeypatch.setattr(ops, 'FACILITIES_FILE', '/nonexistent/facilities.json')
    assert client.get('/api/ops/facilities').get_json()['status'] == 'down'


def test_psps_ok_and_down(monkeypatch, client):
    feat = {'geometry': SQUARE, 'properties': {'COUNTY': 'Ventura', 'PSPS': 1200, 'StartDate': 1796147511000}}
    _route(monkeypatch, [('SCE_PSPS', _Resp({'features': [feat]}))])
    d = client.get('/api/ops/psps').get_json()
    assert d['status'] == 'ok' and d['features'][0]['county'] == 'Ventura' and d['features'][0]['start'].endswith('Z')
    cache.invalidate('ops_psps')
    _route(monkeypatch, [('SCE_PSPS', _Resp({'error': {'code': 400, 'message': 'Invalid URL'}}))])
    assert client.get('/api/ops/psps').get_json()['status'] == 'down'


def test_sources_lists_every_layer_with_last_status(monkeypatch, client):
    _route(monkeypatch, _firms())
    client.get('/api/ops/hotspots?hours=24')
    d = client.get('/api/ops/sources').get_json()
    by = {s['layer']: s for s in d['features']}
    assert set(by) == {'hotspots', 'fire-weather-alerts', 'lightning', 'stations', 'smoke', 'facilities', 'psps',
                       'transmission-lines', 'power-outages', 'forecast'}
    assert by['hotspots']['status'] == 'ok' and by['smoke']['status'] == 'unknown'
    assert all(s['license'] and s['source'] and s['cadence'] for s in d['features'])


# ---------------------------------------------------------------- payload cap

def test_payload_cap_truncates_and_degrades():
    payload = {'status': 'ok', 'fetched_at': 'x', 'source': 's', 'features': [{'i': i, 'pad': 'x' * 100} for i in range(500)]}
    out = ops.cap_payload(payload, limit=10_000)
    import json
    assert len(json.dumps(out, separators=(',', ':'))) <= 10_000
    assert out['status'] == 'degraded' and out['truncated']['total'] == 500 and out['features'][0]['i'] == 0


def test_live_sized_payloads_stay_under_cap(client):
    assert len(client.get('/api/ops/facilities').data) < ops.MAX_PAYLOAD_BYTES


def test_lightning_warm_path_reads_memory_only(monkeypatch):
    """2026-12-01: requests aggregate what the background warmer read; no S3 calls in the request."""
    from datetime import datetime, timedelta, timezone
    from services import ops_layers as ops
    now = datetime.now(timezone.utc)
    def key(dt):
        return f"GLM-L2-LCFA/x/OR_GLM-L2-LCFA_G18_s{dt.year}{dt.timetuple().tm_yday:03d}{dt.hour:02d}{dt.minute:02d}{dt.second:02d}0_e.nc"
    k_new, k_old, k_unread = key(now - timedelta(minutes=10)), key(now - timedelta(hours=5)), key(now - timedelta(minutes=5))
    monkeypatch.setattr(ops, "_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network in request path")))
    monkeypatch.setitem(ops._glm_warm, "keys", [k_new, k_old, k_unread])
    monkeypatch.setattr(ops, "_glm_memo", {k_new: {"t": ops._glm_start(k_new).timestamp(), "cells": {(34.0, -118.0): 3}},
                                           k_old: {"t": ops._glm_start(k_old).timestamp(), "cells": {(36.0, -120.0): 2}}})
    feats, n_read, n_files = ops._glm_cells_warm(1)
    assert (n_read, n_files) == (1, 2) and feats[0]["count"] == 3          # 1 h window: the 5 h-old file is excluded
    p = ops.compute_lightning(1)
    assert p["status"] == "degraded" and p["coverage"] == {"files_read": 1, "files_expected": 2}


def test_point_weather_shared_cache_and_validation(monkeypatch, client):
    """2026-12-01: Dashboard weather goes through the server, one Open-Meteo call per ~1 km per 15 min."""
    from routes import ops as R
    calls = {"n": 0}

    class Resp:
        status_code = 200
        headers = {}
        def raise_for_status(self): pass
        def json(self): return {"current": {"temperature_2m": 70, "time": "2026-12-01T15:00"}, "daily": {"time": ["2026-12-01"]}}

    def fake_get(url, params=None, **k):
        calls["n"] += 1
        return Resp()
    import requests
    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr("data.open_meteo.note", lambda r: None)
    R._point_cache.clear()
    a = client.get("/api/ops/point-weather?lat=34.1501&lon=-118.7611")
    b = client.get("/api/ops/point-weather?lat=34.149&lon=-118.76")   # same ~1 km cell
    assert a.status_code == 200 and b.status_code == 200 and calls["n"] == 1
    assert a.get_json()["current"]["temperature_2m"] == 70
    assert client.get("/api/ops/point-weather?lat=abc&lon=1").status_code == 400
    assert client.get("/api/ops/point-weather?lat=95&lon=1").status_code == 400


def test_lightning_startup_no_request_download_or_cached_empty(monkeypatch, client):
    warm = {'started': True, 'keys': [], 'ok_at': None}
    monkeypatch.setattr(ops, '_glm_warm', warm)
    monkeypatch.setattr(ops, '_glm_cells', lambda h: pytest.fail("duplicate download"))
    for keys in [[], [_glm_key(NOW - timedelta(minutes=2))]]:
        warm.update(keys=keys, ok_at=ops.time.time() if keys else None)
        r = client.get('/api/ops/lightning?hours=1')
        assert r.status_code == 202 and r.json['warming'] and r.cache_control.no_store
        assert 'ops_lightning_1' not in cache._mem
    ops._glm_memo[keys[0]] = {'t': ops._glm_start(keys[0]).timestamp(), 'cells': {}}
    r = client.get('/api/ops/lightning?hours=1')
    assert r.status_code == 200 and r.json['status'] == 'ok'
    assert r.json['features'] == [] and r.json['coverage']['files_read'] == 1


def test_lightning_old_listing_cannot_certify_current_window(monkeypatch):
    key = _glm_key(NOW - timedelta(minutes=10))
    monkeypatch.setattr(ops, '_glm_warm', {'started': True, 'keys': [key], 'ok_at': ops.time.time() - 900})
    monkeypatch.setattr(ops, '_glm_memo', {key: {'t': ops._glm_start(key).timestamp(), 'cells': {}}})
    assert ops.compute_lightning(1)['status'] == 'degraded'
