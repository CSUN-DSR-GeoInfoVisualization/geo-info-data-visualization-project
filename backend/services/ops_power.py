"""Power layers for /api/ops/*: transmission lines (static build) and current power outages.
Same envelope and multi-source rules as services/ops_layers.py."""
from __future__ import annotations

import json
import os

from services.ops_layers import DATA_DIR, _epoch_iso, _get, collect

# ---------------------------------------------------------------- transmission lines (static file)

TRANSMISSION_FILE = os.path.join(DATA_DIR, 'ops', 'transmission_ca.json')


def compute_transmission() -> dict:
    meta = {}

    def loader():
        with open(TRANSMISSION_FILE) as fh:
            meta['file'] = json.load(fh)
        return meta['file']['features']
    # Static payload served from memory only (never Postgres), so the 900 kB DB cap does not apply;
    # it is ~2.7 MB raw / ~0.35 MB gzipped.
    payload = collect('transmission-lines', [('static', 'backend/data/ops/transmission_ca.json', loader, True)],
                      'CEC California Electric Transmission Lines + DHS HIFLD Electric Power Transmission Lines (static build)',
                      _cap=False)
    f = meta.get('file') or {}
    payload['built'], payload['datasets'], payload['simplify_deg'] = f.get('built'), f.get('sources'), f.get('simplify_deg')
    return payload


# ---------------------------------------------------------------- power outages (live)

CALOES_OUTAGES = ('https://services.arcgis.com/BLN4oKB0N1YSgvY8/arcgis/rest/services/'
                  'Power_Outages_(View)/FeatureServer/0/query')
# PG&E's public outage-map ArcGIS service (no login): outage points, with PSPS in separate layers.
PGE_OUTAGES = 'https://ags.pge.esriemcs.com/arcgis/rest/services/43/outages/MapServer/{layer}/query'
PGE_LAYERS = [(4, False), (5, False), (2, True), (3, True)]  # (layer, is_psps): with / without polygons
PAGE = 1000


def _arcgis_points(url, params):
    out, off = [], 0
    while True:
        body = _get(url, params={'where': '1=1', 'outSR': 4326, 'f': 'geojson', 'resultOffset': off,
                                 'resultRecordCount': PAGE, **params}).json()
        if 'error' in body or 'features' not in body:
            raise RuntimeError(f"ArcGIS error: {body.get('error')}")
        out += body['features']
        if len(body['features']) < PAGE:
            return out
        off += PAGE


def _point(f):
    c = (f.get('geometry') or {}).get('coordinates') or []
    return (round(c[0], 5), round(c[1], 5)) if len(c) >= 2 else (None, None)


def _caloes():
    out = []
    for f in _arcgis_points(CALOES_OUTAGES, {'outFields': 'UtilityCompany,StartDate,EstimatedRestoreDate,Cause,'
                                                           'ImpactedCustomers,County,OutageStatus,OutageType,IncidentId'}):
        p, (lon, lat) = f.get('properties') or {}, _point(f)
        if lon is None:
            continue
        out.append({'utility': p.get('UtilityCompany'), 'id': p.get('IncidentId'), 'lat': lat, 'lon': lon,
                    'customers': p.get('ImpactedCustomers'), 'cause': p.get('Cause'), 'type': p.get('OutageType'),
                    'status': p.get('OutageStatus'), 'county': p.get('County'), 'start': _epoch_iso(p.get('StartDate')),
                    'est_restore': _epoch_iso(p.get('EstimatedRestoreDate')),
                    'is_psps': None,  # Cal OES does not mark PSPS; unknown, not "no"
                    'source': 'caloes'})
    return out


def _pge():
    out = []
    for layer, psps in PGE_LAYERS:
        for f in _arcgis_points(PGE_OUTAGES.format(layer=layer), {'outFields': '*'}):
            p, (lon, lat) = f.get('properties') or {}, _point(f)
            if lon is None:
                continue
            out.append({'utility': 'PGE', 'id': p.get('OUTAGE_ID') or p.get('F_OUTAGE_ID'), 'lat': lat, 'lon': lon,
                        'customers': p.get('EST_CUSTOMERS'), 'cause': p.get('OUTAGE_CAUSE'), 'type': 'PSPS' if psps else None,
                        'status': p.get('CREW_CURRENT_STATUS'), 'county': p.get('COUNTY'),
                        'start': _epoch_iso(p.get('OUTAGE_START')), 'est_restore': _epoch_iso(p.get('CURRENT_ETOR')),
                        'is_psps': psps, 'source': 'pge'})
    return out


def compute_power_outages() -> dict:
    payload = collect('power-outages', [('pge', "PG&E public outage map (ArcGIS)", _pge, False),
                                        ('caloes', 'Cal OES Statewide Power Outages (PG&E, SCE, SDG&E, SMUD)', _caloes, True)],
                      'Cal OES Statewide Power Outages + PG&E outage map', note='all causes; is_psps null = utility does not mark it')
    pge_ok = any(s['name'] == 'pge' and s['ok'] for s in payload['sources'])
    feats = payload['features']
    if pge_ok:  # PG&E direct is fresher and marks PSPS: drop Cal OES's copy of PG&E outages
        feats = [f for f in feats if not (f['source'] == 'caloes' and f['utility'] == 'PGE')]
    feats.sort(key=lambda f: -(f.get('customers') or 0))  # largest first: survives truncation
    payload['features'] = feats
    payload['customers_total'] = sum(f.get('customers') or 0 for f in feats)
    return payload
