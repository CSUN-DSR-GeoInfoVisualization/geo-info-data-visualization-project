"""/api/ops/transmission-lines and /api/ops/power-outages (HTTP mocked)."""
import gzip
import logging

import requests

from services import cache, ops_power
from tests.test_ops_layers import _Resp, _route, _clear  # noqa: F401  (_clear: autouse cache wipe)


def _caloes_feat(util, cust, iid):
    return {'geometry': {'type': 'Point', 'coordinates': [-121.5, 38.5]},
            'properties': {'UtilityCompany': util, 'ImpactedCustomers': cust, 'IncidentId': iid, 'Cause': 'Rain',
                           'OutageType': 'Not Planned', 'OutageStatus': 'Active', 'County': 'SACRAMENTO',
                           'StartDate': 1796152440000, 'EstimatedRestoreDate': 1796164200000}}


def _pge_feat(oid, cust):
    return {'geometry': {'type': 'Point', 'coordinates': [-122.4, 37.7]},
            'properties': {'OUTAGE_ID': oid, 'EST_CUSTOMERS': cust, 'OUTAGE_CAUSE': 'TREE CONTACT',
                           'CREW_CURRENT_STATUS': 'Crew Dispatched', 'OUTAGE_START': 1796084696000,
                           'CURRENT_ETOR': 1796176800000}}


def _outages(monkeypatch, pge=True, caloes=True):
    pge_layers = {4: [_pge_feat('1', 40)], 5: [], 2: [_pge_feat('9', 900)], 3: []}
    table = [(f'MapServer/{n}/query', _Resp({'features': feats}) if pge else requests.ConnectTimeout('pge'))
             for n, feats in pge_layers.items()]
    table.append(('Power_Outages_(View)', _Resp({'features': [_caloes_feat('PGE', 40, 'x'), _caloes_feat('SCE', 300, 'y')]})
                  if caloes else _Resp({'error': {'code': 500, 'message': 'boom'}})))
    _route(monkeypatch, table)


def test_power_outages_ok_marks_psps_and_dedupes_pge(monkeypatch, client):
    _outages(monkeypatch)
    d = client.get('/api/ops/power-outages').get_json()
    assert d['status'] == 'ok'
    rows = [(f['utility'], f['source'], f['customers'], f['is_psps']) for f in d['features']]
    # PG&E direct replaces Cal OES's PG&E copy; largest outage first; Cal OES PSPS is unknown, not False
    assert rows == [('PGE', 'pge', 900, True), ('SCE', 'caloes', 300, None), ('PGE', 'pge', 40, False)]
    assert d['customers_total'] == 1240
    f = d['features'][0]
    assert f['start'].endswith('Z') and f['est_restore'].endswith('Z') and f['cause'] == 'TREE CONTACT'


def test_power_outages_degraded_keeps_caloes_pge_rows(monkeypatch, client, caplog):
    _outages(monkeypatch, pge=False)
    with caplog.at_level(logging.WARNING):
        d = client.get('/api/ops/power-outages').get_json()
    assert d['status'] == 'degraded'
    assert {(f['utility'], f['source']) for f in d['features']} == {('PGE', 'caloes'), ('SCE', 'caloes')}
    assert any('pge' in r.message for r in caplog.records)


def test_power_outages_down(monkeypatch, client):
    _outages(monkeypatch, pge=False, caloes=False)
    d = client.get('/api/ops/power-outages').get_json()
    assert d['status'] == 'down' and d['features'] == []


def test_caloes_empty_counts_as_down(monkeypatch, client):
    _route(monkeypatch, [('MapServer', _Resp({'features': []})), ('Power_Outages_(View)', _Resp({'features': []}))])
    d = client.get('/api/ops/power-outages').get_json()
    assert d['status'] == 'degraded'  # statewide outages are never zero: Cal OES empty = broken


def test_transmission_lines_static_file(client):
    r = client.get('/api/ops/transmission-lines')
    d = r.get_json()
    assert d['status'] == 'ok' and d['built'] and set(d['datasets']) == {'cec', 'hifld'}
    assert len(d['features']) > 5000
    f = d['features'][0]
    assert {'owner', 'kv', 'volt_class', 'source', 'geometry'} <= set(f)
    assert f['geometry']['type'] in ('LineString', 'MultiLineString')
    assert len(gzip.compress(r.data)) < 1_000_000  # owner target: < 1 MB compressed
    assert 'ops_transmission_lines' in cache._mem


def test_transmission_lines_down_when_file_missing(monkeypatch, client):
    monkeypatch.setattr(ops_power, 'TRANSMISSION_FILE', '/nonexistent/t.json')
    assert client.get('/api/ops/transmission-lines').get_json()['status'] == 'down'
