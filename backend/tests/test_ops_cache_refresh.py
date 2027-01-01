import logging
import time

import pytest

from models import EndpointCache, db
from services import cache, failure_digest


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(cache, '_mem', cache._mem.copy())
    monkeypatch.setattr(cache, '_mem_size', cache._mem_size.copy())
    cache._mem.clear()
    cache._mem_size.clear()


@pytest.mark.parametrize('key,age,fresh', [
    ('ops_fire_weather_alerts', 818687, 600),
    ('ops_lightning_1', 1730427, 120),
    ('ops_hotspots_24', 1731627, 1200),
])
def test_refresh_digest(app, monkeypatch, key, age, fresh):
    import routes.ml_ingest as ml
    bodies = []
    monkeypatch.setattr(ml, '_send_alert_email', lambda _, body: (bodies.append(body), None))
    monkeypatch.setattr(cache, '_load_from_db', lambda k: {'computed_at': time.time() - age})
    failure_digest.install(app)
    with app.test_request_context('/'):
        r = cache.serve_cached(key, fresh // 2, lambda: {'status': 'ok'}, db_freshness_seconds=fresh)
        assert r.json == {'status': 'ok'}
        assert cache.serve_cached(key, fresh // 2, lambda: pytest.fail('warm miss')).data == r.data
    assert EndpointCache.query.filter_by(cache_key=key).one().computed_at
    failure_digest.flush()
    assert 'Confirmed on-demand cache refreshes (1)' in bodies[0]
    assert key in bodies[0] and str(age) in bodies[0]


@pytest.mark.parametrize('case,section', [
    ('down', 'Failures and timeouts'), ('degraded', 'Degraded or cached inputs'),
    ('exception', 'Failures and timeouts'), ('write', 'Failures and timeouts'),
    ('unknown', 'Other warnings'), ('waiter', 'Other warnings'),
])
def test_unconfirmed(app, monkeypatch, caplog, case, section):
    key = 'ops_lightning_1'
    monkeypatch.setattr(cache, '_load_from_db', lambda k: {'computed_at': 1})
    if case == 'write':
        monkeypatch.setattr(db.session, 'commit', lambda: 1 / 0)
    if case == 'waiter':
        lock = cache._get_lock(key)

        def populate(k):
            cache._mem[k] = cache._make_entry({'status': 'ok'}, 60, 'application/json')
            return lock

        monkeypatch.setattr(cache, '_get_lock', populate)
    with app.test_request_context('/'):
        if case == 'exception':
            with pytest.raises(ZeroDivisionError):
                cache.serve_cached(key, 60, lambda: 1 / 0)
        else:
            status = 'ok' if case == 'write' else case
            r = cache.serve_cached(key, 60, lambda: {'status': status})
            assert r.json['status'] == ('ok' if case == 'waiter' else status)
    messages = [r.getMessage() for r in caplog.records if key in r.getMessage()]
    assert len(messages) == 1 + (case == 'write')
    assert section == failure_digest._section('WARNING [services.cache] ' + messages[-1])
    assert 'refresh confirmed' not in caplog.text


def test_fresh_db_and_unrelated_stale_key(app, monkeypatch, caplog):
    entry = cache._make_entry({'status': 'ok'}, 60)
    entry['computed_at'] = time.time() - 100
    monkeypatch.setattr(cache, '_load_from_db', lambda k: entry)
    with app.test_request_context('/'):
        r = cache.serve_cached('ops_lightning_1', 60, lambda: pytest.fail('fresh DB miss'),
                               db_freshness_seconds=120)
        assert r.json == {'status': 'ok'}
        assert 'ops_lightning_1' not in caplog.text
        entry['computed_at'] = 1
        cache.serve_cached('unrelated_stations', 600, lambda: {'status': 'ok'})
        assert 'forcing recompute' in caplog.text
        assert 'refresh confirmed' not in caplog.text


def test_lightning_catalog_matches_route(client, monkeypatch):
    from services import ops_layers
    monkeypatch.setattr(ops_layers, 'start_glm_warmer', lambda: None)
    monkeypatch.setattr(ops_layers, 'compute_lightning', lambda hours: {'status': 'ok'})
    response = client.get('/api/ops/lightning?hours=1')
    assert response.cache_control.max_age == 60
    layers = client.get('/api/ops/sources').json['features']
    lightning = next(layer for layer in layers if layer['layer'] == 'lightning')
    assert lightning['cache_ttl_s'] == response.cache_control.max_age
    assert 'cached 1 min' in lightning['cadence']


def test_seven_idle_layers_report_actual_outcome(app, monkeypatch):
    from routes import ml_ingest
    sent = []
    monkeypatch.setattr(ml_ingest, '_send_alert_email', lambda s, b: (sent.append((s, b)), None))
    monkeypatch.setattr(cache, '_load_from_db', lambda key: {'computed_at': 1})
    failure_digest.install(app)
    failure_digest._counts.clear()
    with app.test_request_context('/'):
        for key in ['hotspots_24', 'stations', 'fire_weather_alerts', 'lightning_1', 'psps', 'power_outages', 'smoke']:
            status = 'degraded' if key == 'smoke' else 'ok'
            cache.serve_cached('ops_' + key, 60, lambda: {'status': status})
    failure_digest.flush(shutdown=True)
    subject, body = sent.pop()
    assert '6 confirmed refreshes' in subject and '1 failure/fallback' in subject
    assert 'Confirmed on-demand cache refreshes (6)' in body
    assert 'Degraded or cached inputs (1)' in body and 'ops_smoke refresh degraded' in body
    assert body.count('previous age=') == 14


def test_warming_does_not_count_as_success_or_failure(app, monkeypatch):
    from routes import ml_ingest
    sent = []
    monkeypatch.setattr(ml_ingest, '_send_alert_email', lambda s, b: (sent.append((s, b)), None))
    failure_digest.install(app)
    failure_digest._counts.clear()
    logging.getLogger('services.cache').warning(
        'endpoint_cache ops_lightning_1 refresh pending (previous age=5400s, freshness=60s)')
    failure_digest.flush()
    subject, body = sent.pop()
    assert subject.startswith('1 pending refresh')
    assert 'Recovery started (outcome unconfirmed) (1)' in body
