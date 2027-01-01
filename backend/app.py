import os
import re

from flask import Flask, jsonify
from flask_compress import Compress
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from models import db, migrate
from config import Config
from routes.auth import auth_bp
from routes.admin import admin_bp
from routes.me import me_bp
from routes.notifications import notifications_bp
from routes.predict import predict_bp
from routes.locations import locations_bp
from routes.news import news_bp
from routes.research import research_bp
from routes.shelters import shelters_bp
from routes.history import history_bp
from routes.internal_alerts import internal_alerts_bp
from routes.overrides import overrides_bp
from routes.ml_ingest import ml_ingest_bp
from routes.ops import ops_bp


def _ensure_notification_pref_schema(app):
    """Idempotent column backfill for notification_preferences.

    The ORM model gained contact_email, contact_phone, paused_until,
    blackout_start/end, last_sent_at, and unsubscribed_at after the initial
    table was created in prod. Without a migration step, SELECTs against the
    live table raise UndefinedColumn and every /api/me/notifications call
    returns 500. This ALTER-if-missing runs on boot so Render picks it up
    automatically."""
    required_cols = {
        'contact_email': 'VARCHAR(255)',
        'contact_phone': 'VARCHAR(32)',
        'paused_until': 'TIMESTAMP',
        'blackout_start': 'TIMESTAMP',
        'blackout_end': 'TIMESTAMP',
        'last_sent_at': 'TIMESTAMP',
        'unsubscribed_at': 'TIMESTAMP',
        # Per-channel toggles (older deploys won't have these columns yet).
        # All BOOLEAN NOT NULL with safe defaults — the existing channels
        # default to their model-level default, fire_alerts_enabled is the
        # new opt-in channel added for the wildfire-in-your-county pipeline.
        'breaking_news_enabled': 'BOOLEAN NOT NULL DEFAULT FALSE',
        'high_risk_enabled':     'BOOLEAN NOT NULL DEFAULT TRUE',
        'evacuation_enabled':    'BOOLEAN NOT NULL DEFAULT TRUE',
        'fire_alerts_enabled':   'BOOLEAN NOT NULL DEFAULT FALSE',
    }
    try:
        from sqlalchemy import inspect, text
        with app.app_context():
            db.create_all()  # no-op if tables exist; creates them on a fresh DB
            insp = inspect(db.engine)
            if 'notification_preferences' not in insp.get_table_names():
                return
            existing = {c['name'] for c in insp.get_columns('notification_preferences')}
            missing = [(c, ddl) for c, ddl in required_cols.items() if c not in existing]
            if not missing:
                return
            with db.engine.begin() as conn:
                for col, ddl in missing:
                    conn.execute(text(
                        f'ALTER TABLE notification_preferences '
                        f'ADD COLUMN IF NOT EXISTS {col} {ddl}'
                    ))
            app.logger.info(
                'notification_preferences: added missing columns %s',
                [c for c, _ in missing],
            )
    except Exception as e:
        app.logger.warning('notification_preferences schema check failed: %s', e)


def _warm_zone_risk_cache_on_boot(app):
    """Hydrate the in-memory zone risk cache from Postgres at startup.

    The DB row may be older than the in-memory TTL — that's fine, the route
    will serve it instantly and kick off a background refresh. The point is
    that no user ever waits 20+ seconds on a cold Render boot.
    """
    try:
        with app.app_context():
            from models import ZoneRiskCache
            from routes import research as research_module
            import time as _time
            now = _time.time()
            for row in ZoneRiskCache.query.all():
                research_module._zone_risk_cache[row.cache_key] = research_module._build_cache_entry(
                    row.payload, now + research_module._GRID_CACHE_TTL,
                )
            app.logger.info(
                'zone_risk_cache warmed: %d keys', len(research_module._zone_risk_cache)
            )
    except Exception as e:
        app.logger.warning('zone_risk_cache warm failed: %s', e)


def create_app(config_class=Config):
    # config.py falls back to published 'dev' secrets; with those anyone could forge
    # login tokens, so production refuses to start without real ones.
    if os.getenv('FLASK_ENV') == 'production' and not (os.getenv('SECRET_KEY') and os.getenv('JWT_SECRET_KEY')):
        raise RuntimeError('SECRET_KEY and JWT_SECRET_KEY must be set in production')
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    migrations_dir = os.path.join(repo_root, 'migrations')
    migrate.init_app(app, db, directory=migrations_dir)
    CORS(app)
    JWTManager(app)

    # Gzip every response. Boundary GeoJSON (1.3MB), zone-risk JSON (up to
    # 1.6MB), and fire-perimeters were going out uncompressed; gzip drops
    # them ~6-8x and is the single biggest wire-time win on the site.
    app.config['COMPRESS_MIMETYPES'] = ['application/json', 'application/geo+json', 'text/html', 'text/css', 'application/javascript']
    app.config['COMPRESS_LEVEL'] = 6
    app.config['COMPRESS_MIN_SIZE'] = 500
    Compress(app)

    # Register blueprints
    app.register_blueprint(auth_bp, url_prefix='/api')
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    app.register_blueprint(me_bp, url_prefix='/api')
    app.register_blueprint(notifications_bp, url_prefix='/api')
    app.register_blueprint(predict_bp, url_prefix='/api')
    app.register_blueprint(locations_bp, url_prefix='/api')
    app.register_blueprint(news_bp, url_prefix='/api')
    app.register_blueprint(research_bp, url_prefix='/api/research')
    app.register_blueprint(shelters_bp, url_prefix='/api')
    app.register_blueprint(history_bp, url_prefix='/api/history')
    app.register_blueprint(internal_alerts_bp, url_prefix='/api')
    app.register_blueprint(overrides_bp, url_prefix='/api')
    app.register_blueprint(ml_ingest_bp, url_prefix='/api')
    app.register_blueprint(ops_bp, url_prefix='/api')

    # Ensure notification_preferences has every column the ORM model expects.
    # Render has no migration step, so new columns added to the model after the
    # initial db.create_all() aren't present in prod and cause 500s on /me/notifications.
    _ensure_notification_pref_schema(app)

    # Warm zone/county risk cache from Postgres on boot so the first request
    # after a Render redeploy serves in <1s instead of triggering the 20s+
    # live Open-Meteo recompute path.
    _warm_zone_risk_cache_on_boot(app)

    # Hydrate the universal endpoint_cache from Postgres on boot so first
    # requests for fire-perimeters / evac-zones / shelters / history are
    # served from memory in <50ms instead of going to ArcGIS upstreams.
    try:
        with app.app_context():
            from services.cache import warm_from_db_on_boot
            n = warm_from_db_on_boot()
            app.logger.info('endpoint_cache warmed: %d rows', n)
    except Exception as e:
        app.logger.warning('endpoint_cache warm failed: %s', e)

    # services/email is NOT initialised (security fix 2026-11-25). Its blueprint
    # had no authentication: /api/admin/alerts/send-test relayed branded email to
    # any address, /api/admin/alerts/trigger pushed arbitrary alerts to users, and
    # the user routes trusted a user_id parameter. Its scheduler jobs crashed on a
    # schema the live table never had. Nothing called it; live alerts go through
    # the token-protected /internal/alerts/* routes.

    # Lightning: read GOES GLM files in the background so /api/ops/lightning never downloads in-request.
    if not app.config.get('TESTING'):
        from services.ops_layers import start_glm_warmer
        # in the worker, on its first request: Render forks gunicorn workers after create_app, and a thread started
        # here never ran there (2026-12-09); the 'started' flag came across the fork without its thread
        app.before_request(start_glm_warmer)
        from routes.news import start_news_warmer
        app.before_request(lambda: start_news_warmer(app))  # no cold News page after a deploy; in the worker (see GLM above)
        from routes.research import start_grid_backstop
        app.before_request(lambda: start_grid_backstop(app))  # 06:00 / 14:00 PST map even when GitHub's scheduler runs late
        from services.job_timers import start_job_timers
        # alerts + daily prewarm in-app (GitHub's scheduler drops most runs); started in the worker, not here: see the docstring
        app.before_request(lambda: start_job_timers(app))

    # Safety net: no response body may carry a secret query parameter (the paid Open-Meteo key travels as
    # ?apikey=; an error string that quotes a request URL would publish it).
    import re as _re
    _secret_param = _re.compile(rb'((?:apikey|api_key|key|token|MAP_KEY)=)[^&\s"\'<]+', _re.I)

    # firescope.dev proxies /api/* through Netlify's CDN, which keys its cache on the query string only. flask-cors
    # echoes the request's Origin, so without this one site's cached copy (with its Access-Control-Allow-Origin) is
    # served to another and the browser blocks it (seen on idocohen.dev, 2026-12-10).
    @app.after_request
    def _edge_key_on_origin(resp):
        resp.headers['Netlify-Vary'] = 'query,header=Origin'
        return resp

    @app.after_request
    def _mask_secret_params(resp):
        # skip pre-compressed bodies (cache br / history gzip): regex on compressed bytes could corrupt them
        if resp.direct_passthrough or resp.headers.get('Content-Encoding') or not resp.mimetype or 'json' not in resp.mimetype:
            return resp
        body = resp.get_data()
        if b'=' in body and _secret_param.search(body):
            resp.set_data(_secret_param.sub(rb'\1***', body))
        return resp

    @app.route('/health')
    def health():
        from services.job_timers import LAST, STATE
        commit = os.getenv('RENDER_GIT_COMMIT', '')
        revision = commit if re.fullmatch(r'[0-9a-fA-F]{40}', commit) else None
        return jsonify({'status': 'ok', 'jobs': LAST, **STATE, 'revision': revision})

    # Every logged failure/fallback is emailed to the owner as an hourly digest.
    from services.failure_digest import install as install_failure_digest
    install_failure_digest(app)

    return app

if __name__ == '__main__':
    app = create_app()
    app.run(host='0.0.0.0', port=5000)
