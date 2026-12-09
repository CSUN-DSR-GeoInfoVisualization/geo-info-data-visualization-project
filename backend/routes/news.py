import logging
from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from services.fire_news import topical
from services.fire_news.aggregator import get_articles_cached
from services.fire_news.persistence import load_primary_and_fallback, sync_from_feeds
from services.fire_news.web_discovery import get_fallback_articles_cached, normalize_url_key

logger = logging.getLogger(__name__)

news_bp = Blueprint("news", __name__)

# First page size; client may request smaller for “load more” chunks.
DEFAULT_PAGE_SIZE = 15
MAX_PAGE_SIZE = 500  # the News page loads the whole 30 days in one background request


def _parse_pub(iso: str) -> datetime:
    s = iso.replace("Z", "+00:00") if iso.endswith("Z") else iso
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def _category_ok(a: dict, category: str) -> bool:
    if category == "all":
        return True
    return a.get("category") == category


def _merge_fire_news_90d(
    primary: list[dict],
    fallback: list[dict],
    now: datetime,
    day90: datetime,
) -> list[dict]:
    """
    Single timeline: allowlisted feeds + web discovery, deduped by URL,
    published_at within [day90, now], newest first.
    """
    seen: set[str] = set()
    out: list[dict] = []

    for a in primary:
        pub = _parse_pub(a["published_at"])
        if pub > now:
            pub = now
        if pub < day90:
            continue
        k = normalize_url_key(a["url"])
        if k in seen:
            continue
        seen.add(k)
        out.append(a)

    for a in fallback:
        pub = _parse_pub(a["published_at"])
        if pub > now:
            pub = now
        if pub < day90:
            continue
        k = normalize_url_key(a["url"])
        if k in seen:
            continue
        seen.add(k)
        out.append(a)

    out.sort(key=lambda x: x["published_at"], reverse=True)
    return out


def _topical_tab(category: str, merged: list[dict], now: datetime) -> list[dict]:
    """Research/Safety: services/fire_news/topical.py items only (up to 730 / 365 days), ranked by topic
    score then recency. `merged` is unused here; the signature matches the other tabs' path."""
    # topical sources only: incident alerts (even evacuation ones) belong in Breaking/Updates, not Safety/Research
    # (2026-12-01: an LASD evacuation alert kept topping Safety even after the relevance bar)
    return topical.rank(topical.get_topical(category), category, now)


@news_bp.route("/news", methods=["GET"])
@jwt_required(optional=True)
def list_news():
    category = (request.args.get("category") or "all").lower().strip()
    segment = (request.args.get("segment") or "recent").lower().strip()
    if category not in ("all", "breaking", "updates", "safety", "research"):
        return jsonify({"error": "Invalid category"}), 400
    if segment not in ("recent", "older"):
        return jsonify({"error": "Invalid segment"}), 400

    try:
        limit = int(request.args.get("limit") or DEFAULT_PAGE_SIZE)
    except (TypeError, ValueError):
        limit = DEFAULT_PAGE_SIZE
    limit = max(1, min(limit, MAX_PAGE_SIZE))

    try:
        offset = int(request.args.get("offset") or 0)
    except (TypeError, ValueError):
        offset = 0
    offset = max(0, offset)

    now = datetime.now(timezone.utc)
    merged = _merged_news(now)
    if category in ("research", "safety"):
        # Topical tabs: ranked by relevance, not a 90-day timeline. 'all' stays the news timeline
        # and does not include these topical items.
        merged_cat = _topical_tab(category, merged, now)
    else:
        merged_cat = [a for a in merged if _category_ok(a, category)]

    page = merged_cat[offset : offset + limit]
    has_more = offset + len(page) < len(merged_cat)

    return jsonify({"items": page, "has_more": has_more})


_NEWS_MEM: dict = {"t": 0.0, "merged": None}
NEWS_MERGE_TTL_S = 120  # every request used to re-run the DB sync + merge (~0.5 s); the list changes slowly


def _merged_news(now, force=False):
    import time as _t
    if not force and _NEWS_MEM["merged"] is not None and _t.time() - _NEWS_MEM["t"] < NEWS_MERGE_TTL_S:
        return _NEWS_MEM["merged"]
    primary_live = get_articles_cached()
    fallback_raw = get_fallback_articles_cached()
    try:
        sync_from_feeds(primary_live, fallback_raw)
        primary, fallback = load_primary_and_fallback()
    except Exception:
        logger.exception("news DB sync failed; using live feeds only")
        primary = primary_live
        primary_urls = {normalize_url_key(a["url"]) for a in primary}
        fallback = [a for a in fallback_raw if normalize_url_key(a["url"]) not in primary_urls]

    day90 = now - timedelta(days=90)
    merged = _merge_fire_news_90d(primary, fallback, now, day90)
    _NEWS_MEM.update(t=_t.time(), merged=merged)
    return merged


_NEWS_WARMER = {"started": False}
_NEWS_WARMER_START = __import__("threading").Lock()


def start_news_warmer(app):
    """No cold News page (owner, 2026-12-01): build the merged list and the Research/Safety lists at boot and
    refresh them before they expire, so a visitor never waits on the DB sync or the outside sources."""
    import os
    import threading
    import time as _t
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    with _NEWS_WARMER_START:  # called per request (app.before_request): start exactly once per process
        if _NEWS_WARMER["started"]:
            return
        _NEWS_WARMER["started"] = True

    def loop():
        while True:
            try:
                with app.app_context():
                    _merged_news(datetime.now(timezone.utc), force=True)
                    for cat in ("research", "safety"):  # app context: the topical lists persist in the DB cache
                        c = topical._cache.get(cat) or topical._from_db(cat)
                        if not c or _t.time() - c["at"] > topical.CACHE_TTL_S - 1800:
                            topical.get_topical(cat, force=True)
            except Exception as e:  # never let the warmer die
                logger.warning("news warmer pass failed: %s", e)
            _t.sleep(90)
    threading.Thread(target=loop, daemon=True, name="news-warmer").start()
