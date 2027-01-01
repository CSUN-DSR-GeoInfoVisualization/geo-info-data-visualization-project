from datetime import datetime, timedelta, timezone
import time

import pytest

from models import EndpointCache, db
from services import cache, ops_layers


@pytest.mark.parametrize('age,expected', [(15, 'saved'), (90, 'fresh'), (480, 'fresh')])
def test_lightning_cache_restart(client, monkeypatch, age, expected):
    key = 'ops_lightning_1'
    monkeypatch.setattr(cache, '_mem', {})
    monkeypatch.setattr(cache, '_mem_size', {})
    monkeypatch.setattr(ops_layers, 'start_glm_warmer', lambda: None)
    monkeypatch.setattr(ops_layers, 'compute_lightning', lambda hours: {'status': 'ok', 'origin': 'fresh'})
    stamp = datetime.now(timezone.utc) - timedelta(seconds=age)
    db.session.add(EndpointCache(cache_key=key, body=b'{"status":"ok","origin":"saved"}',
                                 computed_at=stamp, etag='old', content_type='application/json'))
    db.session.commit()
    cache.warm_from_db_on_boot()
    response = client.get('/api/ops/lightning?hours=1')
    assert response.json['origin'] == expected
    if expected == 'saved':
        assert cache._mem[key]['expires'] <= stamp.timestamp() + 60.1
        assert 'stale-while-revalidate' not in response.headers['Cache-Control']


def test_source_catalog_separates_expired_from_live(client, monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(cache, '_mem', {
        'ops_smoke': {'meta': {'status': 'ok', 'fetched_at': (now - timedelta(hours=9)).isoformat()},
                      'expires': time.time() - 1},
        'ops_stations': {'data': {'status': 'ok', 'fetched_at': now.isoformat()},
                         'expires': time.time() + 300}})
    layers = {x['layer']: x for x in client.get('/api/ops/sources').json['features']}
    assert layers['smoke']['expired'] is True
    assert layers['stations']['expired'] is False
    assert layers['hotspots']['expired'] is None


def test_late_memory_hit_does_not_extend_edge_cache(client, monkeypatch):
    entry = cache._make_entry({'status': 'ok'}, 60)
    entry['expires'] = time.time() + 4
    monkeypatch.setattr(cache, '_mem', {'ops_lightning_1': entry})
    monkeypatch.setattr(ops_layers, 'start_glm_warmer', lambda: None)
    response = client.get('/api/ops/lightning?hours=1')
    assert response.cache_control.max_age <= 4
