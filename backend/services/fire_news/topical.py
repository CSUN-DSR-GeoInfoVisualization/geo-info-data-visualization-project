"""Topical items for the News page's Research and Safety tabs (the incident feeds rarely fill them).

Research = what FireScope is: wildfire risk / ignition prediction and machine learning, fire danger
rating, fire-weather forecasting, satellite fire detection, fire growth, California wildfire science.
Safety = what helps California residents and firefighters: evacuation readiness, defensible space and
home hardening, smoke and health, PSPS preparedness.

Sources (free, no key): Google News RSS search, OpenAlex (scholarly works, CC0 metadata), arXiv API,
plus a short list of official guidance pages (evergreen). Items are ranked by topic-vocabulary
score (title + summary; below MIN_SCORE dropped), then recency, deduped by URL and title, cached 6 h.
A failed source keeps its last good items; nothing here raises to the route.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import current_app, has_app_context
import feedparser
import requests

from . import provider_state

logger = logging.getLogger(__name__)

CACHE_TTL_S = 6 * 3600
TIMEOUT = 20
UA = {"User-Agent": "FireScope/1.0 (https://firescope.dev)"}
WINDOW_DAYS = {"research": 730, "safety": 365}
MIN_SCORE = {"research": 5.0, "safety": 4.0}  # 2026-12-01 live run: research items at 4 were weather stories
SCORE_CAP = 8.0  # above this an item is "fully on topic": ties are then ordered by recency
# California items rank above out-of-state ones at equal topic score (bonus added after the cap)
CA_WORDS = ("california", "cal fire", "calfire", "socal", "norcal", "los angeles", "san diego", "bay area",
            "sacramento", "sierra nevada", "santa ana", "sonoma", "napa", "orange county", "riverside",
            "san bernardino", "ventura", "fresno", "malibu", "pacific palisades", "altadena")
CA_BONUS = 3.0
MAX_ITEMS = 60

GNEWS_RSS = "https://news.google.com/rss/search"
OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"

# term -> weight; matched case-insensitively on word boundaries in title + summary
FIRE_WORDS = ("wildfire", "wildfires", "wildland fire", "bushfire", "forest fire", "fire weather", "fire danger",
              "red flag", "fire season", "burned area", "fire spread", "fire risk", "evacuation", "smoke")
TERMS = {
    "research": {
        "machine learning": 3, "deep learning": 3, "neural network": 2, "artificial intelligence": 2, "ai": 1,
        "prediction": 2, "predict": 2, "forecast": 2, "forecasting": 2, "model": 1, "risk": 1, "ignition": 3,
        "fire danger rating": 4, "nfdrs": 4, "energy release component": 4, "burning index": 3, "fuel moisture": 3,
        "hot-dry-windy": 4, "hot dry windy": 4, "fosberg": 4, "hrrr": 4, "red flag warning": 2, "verification": 2,
        "satellite": 2, "firms": 3, "viirs": 4, "modis": 3, "goes-16": 3, "goes-18": 3, "remote sensing": 3, "active fire": 3,
        "fire growth": 3, "fire spread": 3, "large fire": 2, "california": 1, "study": 1, "research": 1,
        "scientists": 1, "dataset": 2, "lightning": 1, "santa ana": 2, "diablo wind": 2,
    },
    "safety": {
        "evacuation": 3, "evacuate": 3, "ready, set, go": 4, "ready set go": 4, "go bag": 4, "go-bag": 4,
        "emergency kit": 3, "escape plan": 3, "evacuation plan": 4, "defensible space": 4, "home hardening": 4,
        "harden": 2, "ember": 2, "embers": 2, "vents": 1, "smoke": 2, "air quality": 3, "airnow": 3, "n95": 3,
        "health": 2, "masks": 1, "public safety power shutoff": 4, "psps": 4, "power shutoff": 3, "prepare": 2,
        "preparedness": 3, "safety": 2, "tips": 1, "residents": 1, "alert": 1, "california": 1, "red cross": 2,
    },
}
QUERIES = {
    "research": [
        'wildfire "machine learning" OR "artificial intelligence" prediction',
        'wildfire risk forecasting model California',
        '"fire danger" OR "fuel moisture" OR "Hot-Dry-Windy" research',
        'wildfire satellite detection VIIRS OR GOES OR FIRMS',
        '"red flag warning" forecast verification OR HRRR wildfire',
    ],
    "safety": [
        'California wildfire evacuation preparedness "Ready, Set, Go"',
        '"defensible space" OR "home hardening" wildfire California',
        'California wildfire smoke health air quality tips',
        '"public safety power shutoff" preparedness',
        'California wildfire "go bag" OR "evacuation plan" OR "wildfire preparedness"',
    ],
}
OPENALEX_SEARCHES = ["wildfire machine learning prediction", "wildfire risk forecasting",
                     "fire danger rating fuel moisture", "satellite active fire detection", "wildfire spread prediction"]
# Official guidance pages: link-checked (HTTP 200) on REVIEWED; published_at = that review date.
REVIEWED = "2026-12-01"
EVERGREEN = [
    ("Wildfire safety: before, during and after a fire", "https://www.weather.gov/safety/wildfire", "National Weather Service",
     "How to prepare for wildfire, what Red Flag Warnings mean, and what to do when fire threatens."),
    ("Wildfire smoke and your health", "https://www.airnow.gov/wildfires/", "AirNow (EPA)",
     "Protect yourself from wildfire smoke: air quality index, masks, indoor air and sensitive groups."),
    ("Fire and Smoke Map", "https://fire.airnow.gov/", "AirNow (EPA, USFS)",
     "Current smoke and air quality near you, from monitors, sensors and satellite fire detections."),
    ("Wildfire Smoke-Ready Toolbox", "https://www.epa.gov/smoke-ready-toolbox-wildfires", "US EPA",
     "Prepare your home and family for wildfire smoke: air cleaners, filters, masks and health guidance."),
    ("How to prepare for a wildfire", "https://www.redcross.org/get-help/how-to-prepare-for-emergencies/types-of-emergencies/wildfire.html",
     "American Red Cross", "Make an evacuation plan, build an emergency kit, and keep embers out of your home."),
    ("Public Safety Power Shutoffs (PSPS)", "https://www.cpuc.ca.gov/psps/", "California Public Utilities Commission",
     "What a utility power shutoff in fire weather means, how you are notified, and how to prepare."),
]

_cache: dict[str, dict[str, Any]] = {}  # category -> {"at": epoch, "items": [...]}
_last_good: dict[str, list] = {}         # source key -> last successful items
_lock = threading.Lock()


def _article_id(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]


def _plain(text: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def score(text: str, category: str) -> float:
    """Topic score; 0 unless the text is about wildfire at all."""
    t = " " + text.lower() + " "
    if not any(w in t for w in FIRE_WORDS):
        return 0.0
    return float(sum(w for term, w in TERMS[category].items() if re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", t)))


def _item(category, title, url, published, source_label, summary, provenance):
    return {"id": _article_id(url), "title": title.strip(), "summary": _plain(summary)[:600], "url": url,
            "published_at": (published or datetime.now(timezone.utc)).isoformat(), "category": category,
            "source_bucket": "web_discovery", "source_label": source_label or "News", "is_breaking": False,
            "provenance": provenance}


def _gnews(category, query):
    days = WINDOW_DAYS[category]
    r = requests.get(GNEWS_RSS, params={"q": f"{query} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"},
                     headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries:
        src = (e.get("source") or {}).get("title") or ""
        title = e.get("title") or ""
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        pub = datetime(*e.published_parsed[:6], tzinfo=timezone.utc) if e.get("published_parsed") else None
        if e.get("link") and title:
            out.append(_item(category, title, e["link"], pub, src or "Google News", e.get("summary"), "google_news"))
    return out


def _abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    words = sorted((p, w) for w, ps in inv.items() for p in ps)
    return " ".join(w for _, w in words[:120])


def _openalex(search):
    since = (datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS["research"])).date()
    r = requests.get(OPENALEX, params={"search": search, "filter": f"from_publication_date:{since}",
                                       "sort": "relevance_score:desc", "per-page": 15,
                                       "select": "id,doi,title,publication_date,primary_location,abstract_inverted_index"},
                     headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for w in r.json().get("results", []):
        url = w.get("doi") or (w.get("primary_location") or {}).get("landing_page_url") or w.get("id")
        venue = ((w.get("primary_location") or {}).get("source") or {}).get("display_name")
        pub = datetime.fromisoformat(w["publication_date"]).replace(tzinfo=timezone.utc) if w.get("publication_date") else None
        if url and w.get("title"):
            out.append(_item("research", w["title"], url, pub, venue or "OpenAlex", _abstract(w.get("abstract_inverted_index")),
                             "openalex"))
    return out


def _crossref(search):
    """Second paper source (2026-12-01: OpenAlex answers HTTP 429 to the server's shared IP). Free, no key."""
    since = (datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS["research"])).date()
    r = requests.get(CROSSREF, params={"query": search, "filter": f"from-pub-date:{since},type:journal-article",
                                       "rows": 15, "sort": "relevance",
                                       "select": "DOI,title,issued,container-title,abstract"}, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for w in r.json().get("message", {}).get("items", []):
        title = (w.get("title") or [""])[0]
        parts = ((w.get("issued") or {}).get("date-parts") or [[None]])[0]
        pub = datetime(parts[0], (parts[1] if len(parts) > 1 else 1), (parts[2] if len(parts) > 2 else 1), tzinfo=timezone.utc) if parts and parts[0] else None
        if w.get("DOI") and title:
            out.append(_item("research", title, f"https://doi.org/{w['DOI']}", pub, (w.get("container-title") or ["Crossref"])[0],
                             w.get("abstract"), "crossref"))  # _item strips the JATS tags from the abstract
    return out


def _evergreen():
    pub = datetime.fromisoformat(REVIEWED).replace(tzinfo=timezone.utc)
    items = []
    for title, url, src, summary in EVERGREEN:
        it = _item("safety", title, url, pub, src, summary, "evergreen")
        it["evergreen"] = True  # official guide; published_at is the date the link was last reviewed
        items.append(it)
    return items


def _sources(category):
    srcs = [(f"gnews:{category}:{q}", (lambda q=q: _gnews(category, q))) for q in QUERIES[category]]
    if category == "research":
        srcs += [(f"openalex:{s}", (lambda s=s: _openalex(s))) for s in OPENALEX_SEARCHES]
        srcs += [(f"crossref:{s}", (lambda s=s: _crossref(s))) for s in OPENALEX_SEARCHES]
        # no arXiv: it answers HTTP 403 to our server (11 failures 2026-12-01); OpenAlex already indexes arXiv preprints
    return srcs


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower())[:80]


def rank(items: list[dict], category: str, now: datetime | None = None, always: set | None = None) -> list[dict]:
    """Drop off-topic and too-old items (evergreen exempt), dedupe by URL and title, order by capped
    score then recency. `always`: ids kept regardless of score (feed items already in this category)."""
    now = now or datetime.now(timezone.utc)
    oldest = now - timedelta(days=WINDOW_DAYS[category])
    always = always or set()
    seen_u, seen_t, scored = set(), set(), []
    for a in items:
        text = f"{a.get('title', '')} {a.get('summary', '')}"
        s = score(text, category)
        if s < MIN_SCORE[category] and not a.get("evergreen") and a.get("id") not in always:
            continue
        try:
            pub = datetime.fromisoformat(a["published_at"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if pub.tzinfo is None:
            pub = pub.replace(tzinfo=timezone.utc)
        if pub < oldest and not a.get("evergreen"):
            continue
        u, t = a["url"].split("?")[0].rstrip("/").lower(), _norm_title(a.get("title", ""))
        if u in seen_u or t in seen_t:
            continue
        seen_u.add(u)
        seen_t.add(t)
        ca = CA_BONUS if any(w in text.lower() for w in CA_WORDS) else 0.0
        scored.append((min(s, SCORE_CAP) + ca, pub, a))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [a for _, _, a in scored[:MAX_ITEMS]]


_provider_locks = {name: threading.Lock() for name in ("gnews", "openalex", "crossref")}
_cooldown: dict = {}  # provider -> epoch until which a rate-limited source is not asked again
COOLDOWN_S = 6 * 3600


def _run(src, app=None):
    key, fn = src
    provider = key.split(":", 1)[0]
    # Check the cooldown after the previous request to this provider has finished.
    with _provider_locks[provider]:
        return _fetch_source(provider, key, fn, app)


def _fetch_source(provider, key, fn, app):
    if time.time() < _cooldown.get(provider, 0):  # rate-limited earlier: serve its last good items, don't ask again yet
        return _last_good.get(key, []), key
    for attempt in (1, 2):
        try:
            items = fn()
            _last_good[key] = items
            return items, None
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if attempt == 1 and code in (500, 502, 503, 504):  # retry transient gateway failures once
                time.sleep(3)
                continue
            # the status code says whether it is a rate limit (429), a block (403) or an outage (5xx): 2026-12-01
            # OpenAlex failed from the server only and the log could not tell which
            if code == 429:
                _cooldown[provider] = time.time() + COOLDOWN_S
                provider_state.save("pause_" + provider, {"until": _cooldown[provider]}, COOLDOWN_S, app)
            state = "serving its last good items" if _last_good.get(key) else "no saved items for this query"
            logger.warning("topical news source %s failed: %s%s (%s%s)", key, type(e).__name__,
                           f" {code}" if code else "", state, "; paused 6 h" if code == 429 else "")
            return _last_good.get(key, []), key


def get_topical(category: str, force: bool = False) -> list[dict]:
    """Ranked research/safety items, cached 6 h. Never raises. force: refresh now (the boot/background
    warmer), while visitors keep getting the previous list."""
    if category not in WINDOW_DAYS:
        return []
    c = _cache.get(category) or _from_db(category)  # a restart reloads the list instead of re-fetching every source
    if c and not force and time.time() - c["at"] < CACHE_TTL_S:
        return c["items"]
    with _lock:
        c = _cache.get(category)
        if c and not force and time.time() - c["at"] < CACHE_TTL_S:
            return c["items"]
        try:
            # Read even if the previous refresh had no articles. Persist a 429 in its worker
            # immediately, so a slow sibling or a restart cannot discard the pause.
            app = current_app._get_current_object() if has_app_context() else None
            now = time.time()
            for provider in _provider_locks:
                until = provider_state.read("pause_" + provider).get("until")
                if isinstance(until, (float, int)) and now < until <= now + COOLDOWN_S:
                    _cooldown[provider] = max(until, _cooldown.get(provider, 0))
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda src: _run(src, app), _sources(category)))
            raw = [a for items, _ in results for a in items] + (_evergreen() if category == "safety" else [])
            failed = [k for _, k in results if k]
            items = rank(raw, category)
        except Exception:
            logger.exception("topical news %s failed; serving the previous list", category)
            return (c or {}).get("items", [])
        # all sources down: retry in 10 min; some down (e.g. OpenAlex 429): retry in 30 min, not 6 h (2026-12-01: a
        # partial list saved to the DB was pinned for 6 h)
        all_down = failed and len(failed) == len(_sources(category))
        if all_down and c and c.get("items"):
            items = rank(c["items"], category)  # after restart only the ranked list survives
        # back-date so the warmer (refreshes at age > TTL - 1800) retries all-down lists in 10 min and partial ones in
        # 30 min. 2026-12-01: back-dating by TTL - 1800 made the list look due at once and the warmer re-fetched every 90 s.
        at = time.time() - (CACHE_TTL_S - 2400 if all_down else CACHE_TTL_S - 3600 if failed else 0)
        _cache[category] = {"at": at, "items": items}
        _to_db(category, _cache[category])
        return items


def _from_db(category):
    """2026-12-01: every deploy re-fetched all sources at once from the server's shared IP and got HTTP 429 from
    OpenAlex and Google News; the last good list now survives restarts in the endpoint cache table."""
    try:
        from services.cache import _load_from_db
        e = _load_from_db(f"topical_v2_{category}")
        d = (e or {}).get("data")
        if d and d.get("items"):
            # Restore only this category's queries. Older rows have only the ranked list.
            for key, _ in _sources(category):
                saved = d.get("queries", {}).get(key)
                if saved:
                    _last_good.setdefault(key, rank(saved, category))
            _cache[category] = {"at": float(d["at"]), "items": d["items"]}
            return _cache[category]
    except Exception:  # no app context (tests, scripts) or DB down: fetch as before
        pass
    return None


def _to_db(category, entry):
    try:
        from services.cache import _make_entry, _save_to_db
        queries = {key: _last_good[key] for key, _ in _sources(category) if _last_good.get(key)}
        _save_to_db(f"topical_v2_{category}", _make_entry(dict(entry, queries=queries), CACHE_TTL_S))
    except Exception:
        pass


def clear_cache_for_tests() -> None:
    _cache.clear()
    _last_good.clear()
    _cooldown.clear()
