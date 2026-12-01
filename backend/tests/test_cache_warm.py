"""Boot warm-up must not keep stale rows hot (2026-11-30: an old shelters row was served for an hour after deploy)."""
import time
from datetime import datetime, timezone, timedelta


def test_boot_warm_expires_old_rows(app):
    from models import db, EndpointCache
    from services import cache
    with app.app_context():
        old = EndpointCache(cache_key="t_old", body=b'{"a":1}', etag="x1", content_type="application/json",
                            computed_at=datetime.now(timezone.utc) - timedelta(hours=3))
        new = EndpointCache(cache_key="t_new", body=b'{"b":2}', etag="x2", content_type="application/json",
                            computed_at=datetime.now(timezone.utc))
        db.session.add_all([old, new]); db.session.commit()
        cache._mem.clear()
        cache.warm_from_db_on_boot()
        now = time.time()
        assert cache._mem["t_old"]["expires"] <= now      # stale row is not served from memory
        assert cache._mem["t_new"]["expires"] > now + 500  # fresh row still hot
