"""Small restart-safe news snapshots. Keep cache commits out of the caller's transaction."""
from flask import current_app, has_app_context

from services.cache import _load_from_db, _make_entry, _save_to_db


def read(key):
    if not has_app_context():
        return {}
    with current_app.app_context():
        data = (_load_from_db("news_" + key) or {}).get("data")
        return data if isinstance(data, dict) else {}


def save(key, data, ttl, app=None):
    if app is not None or has_app_context():
        with (app or current_app).app_context():
            _save_to_db("news_" + key, _make_entry(data, ttl))
