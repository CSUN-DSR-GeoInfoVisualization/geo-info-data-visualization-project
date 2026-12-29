"""Internal cron-triggered alert dispatcher.

Hit by GitHub Actions workflows on a schedule. Auth via the
INTERNAL_CRON_TOKEN env var compared against the X-Internal-Token request
header. Never exposed to end users.

Slice 1A: /high-risk (every 30 min)        — per-user/per-tier dedup
Slice 1C: /breaking-news (every 60 min)    — per-user/per-batch dedup
Slice 1C: /evacuation    (every 10 min)    — per-user/per-zone dedup
"""

import os
import math
import hashlib
import logging
from datetime import datetime, timedelta, timezone

import requests
from flask import Blueprint, request, jsonify

from models import db, User, UserLocation, NotificationPreference, AlertActivity, NewsArticle
from data.zone_resolver import _feature_contains
from data.zone_resolver import resolve_all
from routes.research import get_cached_zone_risk


_ZONE_LABEL = {"county": "County", "zip": "ZIP", "neighborhood": "City / neighborhood", "census_tract": "Census tract"}


def _zones_for_location(loc):
    """Return list of {'kind','zone_name','pct','label'} for the 4 zone types.

    Reads from the same cached zone-risk data the dashboard map uses — so
    the email's numbers always match what the user sees on firescope.dev
    for the same county/ZIP/neighborhood/tract. Skips a zone if PIP misses
    (point outside California) or the zone is somehow missing from the cache.
    """
    from routes.locations import _label_for
    zones = resolve_all(loc.lat, loc.lon)
    out = []
    for key in ("county", "zip", "neighborhood", "census_tract"):
        z = zones.get(key)
        if not z:
            continue
        cached = get_cached_zone_risk(key, z["id"])
        if not cached or cached.get("risk_score") is None:
            continue
        pct = float(cached["risk_score"])
        # Always re-derive the label from the live pct so the email
        # CANNOT disagree with what the user sees on the map. The cache
        # may hold a stale label string from before the 5-tier NFDRS
        # migration; the frontend re-derives from pct in lib/riskTiers.ts,
        # so we must do the same on the backend to stay in sync.
        out.append({
            "kind": _ZONE_LABEL[key],
            "zone_name": z["name"],
            "pct": pct,
            "label": _label_for(pct),
        })
    return out

logger = logging.getLogger(__name__)

internal_alerts_bp = Blueprint("internal_alerts", __name__)

HIGH_RISK_THRESHOLD = 0.40  # 5-tier NFDRS: 0.40 = "High" tier. Fire on any zone reaching High or above per Ido's spec.
HIGH_RISK_MAX_LOCATIONS_PER_EMAIL = 20  # cap so a user with 100 saved spots doesn't get a 100-card email; sorted by risk DESC, top 20 win
# Re-alert cadence: while a saved location stays at/above HIGH_RISK_THRESHOLD,
# re-send the (otherwise deduped) high-risk email every N hours so an ongoing
# situation keeps reminding the user instead of going silent after one alert.
HIGH_RISK_REALERT_HOURS = float(os.getenv("HIGH_RISK_REALERT_HOURS", "6"))


def _require_internal_token():
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return False, "INTERNAL_CRON_TOKEN not configured on server"
    got = request.headers.get("X-Internal-Token", "")
    if got != expected:
        return False, "invalid X-Internal-Token"
    return True, None


def _anti_gmail_trim_headers() -> dict:
    """Per-send unique X-Entity-Ref-ID + Message-ID-style headers that
    stop Gmail from collapsing repeated FireScope alerts into a single
    'trimmed content' affordance.

    Recipient confirmed on 2026-05-27 that Gmail (web + mobile) was
    hiding the body of repeated similar-subject FireScope alerts behind
    the '...' menu. The cause is Gmail's quoted-text detection treating
    near-identical layouts from the same sender as a duplicate thread.

    X-Entity-Ref-ID is the documented Gmail-specific header for opting
    out of conversation grouping. Pairing it with a unique
    In-Reply-To-style token ensures no two FireScope alerts ever share
    a thread fingerprint.
    """
    import uuid
    ref = uuid.uuid4().hex
    return {
        "X-Entity-Ref-ID": ref,
        # No real In-Reply-To target — using a synthetic ID that won't
        # match any other message in the user's mailbox. Gmail treats
        # this as a thread root, not a reply.
        "X-FireScope-Send-ID": ref,
    }


def _anti_gmail_trim_marker(ref: str | None = None) -> str:
    """A unique per-send token rendered as an HTML COMMENT. Guaranteed
    never to display visually in any email client (comments are not
    rendered by definition) yet still counts in Gmail's content-
    similarity hash, so consecutive FireScope alerts produce different
    fingerprints and Gmail stops collapsing them.

    The previous implementation used a <span> with display:none + CSS
    visibility hacks; Gmail dark mode + some mobile renderers ignore
    those properties and the marker leaked through as visible text in
    the body. Recipient called this out on 2026-05-28.
    """
    import uuid
    ref = ref or uuid.uuid4().hex
    return f"<!-- FireScope-send-uid:{ref} -->"


def _encode_polyline(coords: list) -> str:
    """Google polyline encoding algorithm — used by Mapbox Static Images
    API to compress polygon overlays into the URL.

    Input:  [(lat, lon), (lat, lon), ...]
    Output: ASCII-safe string per https://developers.google.com/maps/documentation/utilities/polylinealgorithm

    Inlined instead of `pip install polyline` to keep the email subsystem
    dependency-free.
    """
    result = []
    prev_lat = 0
    prev_lon = 0
    for lat, lon in coords:
        ilat = int(round(lat * 1e5))
        ilon = int(round(lon * 1e5))
        for delta in (ilat - prev_lat, ilon - prev_lon):
            value = delta << 1
            if delta < 0:
                value = ~value
            while value >= 0x20:
                result.append(chr((0x20 | (value & 0x1f)) + 63))
                value >>= 5
            result.append(chr(value + 63))
        prev_lat = ilat
        prev_lon = ilon
    return "".join(result)


# Match the live FireScope dashboard exactly — source of truth is
# frontend/src/components/shelter-evac-legend.tsx + evacuation-routes.tsx
# colorForZoneStatus. Keep these in sync if the dashboard changes.
_EVAC_STATUS_COLORS = {
    # status keyword -> (stroke_hex, fill_hex)  — Mapbox hex without `#`
    "order":     ("7f1d1d", "dc2626"),  # red-900 stroke / red-600 fill
    "warning":   ("d97706", "f97316"),  # amber-600 stroke / orange-500 fill
    "shelter":   ("6b21a8", "9333ea"),  # purple-800 stroke / purple-600 fill (shelter-in-place)
    "advisory":  ("ca8a04", "eab308"),  # yellow-600 stroke / yellow-500 fill
    "default":   ("4b5563", "6b7280"),  # grey-600 stroke / grey-500 fill
}
# Fill opacity 0.35 / stroke opacity 0.9 — matches the live deck.gl alphas
# of 90/255 and 230/255 from evacuation-routes.tsx.colorForZoneStatus.
_EVAC_FILL_OPACITY = 0.35
_EVAC_STROKE_OPACITY = 0.9

# Marker icons mirrored via jsDelivr CDN. Source of truth is the PNGs
# in frontend/public/email-icons/ — we point Mapbox at the jsDelivr
# mirror instead of firescope.dev because Netlify serves static assets
# with `cache-control: max-age=0, must-revalidate` and Mapbox's
# image-fetcher rejects that header and returns "Custom image not found"
# (verified 2026-05-27 against /email-icons/user-location-pin.png).
# jsDelivr serves with `max-age=604800` and works first try, plus it's
# globally CDN-cached and auto-purges on every commit.
_EMAIL_ICON_BASE = (
    "https://cdn.jsdelivr.net/gh/CSUN-DSR-GeoInfoVisualization/"
    "geo-info-data-visualization-project@main/frontend/public/email-icons"
)
_SHELTER_PIN_URLS = {
    "EVAC": f"{_EMAIL_ICON_BASE}/shelter-pin-EVAC.png",   # 🏃 over blue
    "POST": f"{_EMAIL_ICON_BASE}/shelter-pin-POST.png",   # 🏠 over green
    "BOTH": f"{_EMAIL_ICON_BASE}/shelter-pin-BOTH.png",   # 🏛️ over purple
}
_USER_LOC_PIN_URL = f"{_EMAIL_ICON_BASE}/user-location-pin.png"  # solid blue #2563eb circle


def _evac_status_colors(status: str) -> tuple[str, str]:
    """Pick (stroke_hex, fill_hex) from a CalOES STATUS string. Mirrors
    colorForZoneStatus in evacuation-routes.tsx."""
    s = (status or "").lower()
    for key in ("order", "warning", "shelter", "advisory"):
        if key in s:
            return _EVAC_STATUS_COLORS[key]
    return _EVAC_STATUS_COLORS["default"]


def _static_map_url(center_lat: float, center_lon: float,
                    zone_overlays: list | None = None,
                    shelter_pins: list | None = None,
                    zoom: int | str = 11,
                    width: int = 600, height: int = 300,
                    include_user_pin: bool = True,
                    county_lines: bool = False) -> str:
    """Build a Mapbox Static Images API URL matching the live FireScope
    dashboard pixel-by-pixel (zone colors, shelter emoji icons, blue
    user-location circle).

    zone_overlays: list of dicts {
        "rings": [[(lat, lon), ...], ...],   # polygon rings from _polygon_rings_from_feature
        "status": str,                        # CalOES STATUS string
    } — colors picked per-status to match the live colorForZoneStatus.

    shelter_pins: list of dicts {
        "lat": float, "lon": float,
        "usage_code": "EVAC" | "POST" | "BOTH",   # facility_usage_code
    } — rendered as the matching emoji icon (🏃 / 🏠 / 🏛️) over the same
    blue / green / purple disc the live legend uses. Hosted at
    https://firescope.dev/email-icons/shelter-pin-<CODE>.png.

    The user location is drawn as the same blue solid circle (#2563eb)
    the live Google Maps marker uses on the dashboard.

    Uses MAPBOX_PUBLIC_TOKEN env var (free 50k/mo). Visible placeholder
    when unset so the email still ships.

    URL cap: Mapbox limits to 8192 chars. Rings pre-downsampled by
    _polygon_rings_from_feature, shelter list capped at 3 by the caller —
    well under the cap for typical scenarios.
    """
    token = os.getenv("MAPBOX_PUBLIC_TOKEN", "")
    if not token:
        return (
            f"https://via.placeholder.com/{width}x{height}/eeeeee/666666"
            f"?text=Map+pending+(MAPBOX_PUBLIC_TOKEN+unset)"
        )

    from urllib.parse import quote
    overlays = []

    # County boundary lines (optional, no fill — stroke only). Drawn
    # FIRST so fire polygons + pins layer on top. Stroke is blue
    # (#2563eb @ 0.9 opacity, width 1.5) so the recipient can clearly
    # see county geography behind the fires — matches the dashboard's
    # blue saved-location marker convention for "your stuff" color.
    # Filtered by centroid distance to stay under Mapbox's 8KB URL cap.
    if county_lines:
        for ring in _ca_county_outline_rings(near_lat=center_lat, near_lon=center_lon):
            if len(ring) < 3:
                continue
            encoded = _encode_polyline(ring)
            overlays.append(f"path-1.5+2563eb-0.9({quote(encoded, safe='')})")

    # Zone polygons next so pins draw on top. Color per STATUS to match
    # the live colorForZoneStatus in evacuation-routes.tsx. Overlays
    # with `_outline_only`=True render as stroke-only (no fill) — used
    # by the fire-alert email for county boundary outlines.
    for zo in (zone_overlays or []):
        rings = zo.get("rings") or []
        if zo.get("_outline_only"):
            stroke_color   = zo.get("_outline_color", "2563eb")
            stroke_width   = zo.get("_outline_width", "1")
            stroke_opacity = zo.get("_outline_opacity", "0.9")
            for ring in rings:
                if len(ring) < 3:
                    continue
                encoded = _encode_polyline(ring)
                overlays.append(
                    f"path-{stroke_width}+{stroke_color}-{stroke_opacity}"
                    f"({quote(encoded, safe='')})"
                )
            continue
        stroke_hex, fill_hex = _evac_status_colors(zo.get("status", ""))
        for ring in rings:
            if len(ring) < 3:
                continue
            encoded = _encode_polyline(ring)
            overlays.append(
                f"path-2+{stroke_hex}-{_EVAC_STROKE_OPACITY}+{fill_hex}-{_EVAC_FILL_OPACITY}"
                f"({quote(encoded, safe='')})"
            )

    # Shelter pins — emoji-over-color PNG hosted on Netlify. Falls back
    # to BOTH (purple 🏛️) if usage_code is unknown so an unmapped row
    # still gets a meaningful marker instead of an ugly missing image.
    # Mapbox syntax: url-<URL-encoded-https-URL>(lon,lat)
    for sp in (shelter_pins or []):
        try:
            slat = float(sp["lat"]); slon = float(sp["lon"])
        except (TypeError, ValueError, KeyError):
            continue
        usage = str(sp.get("usage_code", "")).upper() or "BOTH"
        pin_url = _SHELTER_PIN_URLS.get(usage) or _SHELTER_PIN_URLS["BOTH"]
        overlays.append(f"url-{quote(pin_url, safe='')}({slon:.5f},{slat:.5f})")

    # User location LAST so it's on top: blue solid circle PNG matching
    # the live Google Maps marker. Suppressed when include_user_pin=False
    # so callers that auto-frame to just the overlays (e.g. fire-alert
    # bundle spanning multiple counties) can opt out when the user's
    # location is far outside the fire bounding box — keeps the map
    # tightly zoomed on the actual fires instead of spreading to cover
    # both the user and a fire 250km away.
    if include_user_pin:
        overlays.append(
            f"url-{quote(_USER_LOC_PIN_URL, safe='')}({center_lon:.5f},{center_lat:.5f})"
        )

    overlay_str = ",".join(overlays)
    # `auto` lets Mapbox compute the bounding box of every overlay (user
    # pin + every zone polygon + every shelter pin) and frame them ALL
    # into the visible map. Falls back to fixed center+zoom otherwise.
    # Used by the fire-alert email so multi-county bundles can show every
    # matched fire instead of cropping out the far ones.
    if zoom == "auto":
        position = "auto"
    else:
        position = f"{center_lon:.5f},{center_lat:.5f},{zoom}"
    return (
        f"https://api.mapbox.com/styles/v1/mapbox/streets-v12/static/"
        f"{overlay_str}/"
        f"{position}/"
        f"{width}x{height}@2x"
        f"?access_token={token}"
    )


def _polygon_rings_from_feature(feat: dict) -> list:
    """Extract polygon rings from a GeoJSON feature as [(lat, lon), ...] lists.

    Handles both Polygon and MultiPolygon. Returns a list of rings (outer
    rings only — Google Static Maps' &path= doesn't support holes).
    Coordinates are converted from GeoJSON's (lon, lat) order to (lat, lon)
    which is what Static Maps API expects in &path= params.
    """
    geom = (feat or {}).get("geometry") or {}
    gtype = geom.get("type")
    rings = []
    if gtype == "Polygon":
        coords_list = [geom.get("coordinates") or []]
    elif gtype == "MultiPolygon":
        coords_list = geom.get("coordinates") or []
    else:
        return rings
    for poly in coords_list:
        if not poly:
            continue
        outer = poly[0]  # outer ring only, skip holes
        # Downsample very dense rings so the URL stays under Google's 8KB cap.
        # Keep at most ~40 points per ring — plenty for an email-thumb map.
        step = max(1, len(outer) // 40)
        downsampled = outer[::step]
        rings.append([(float(lat), float(lon)) for lon, lat in downsampled])
    return rings


# ─────────────────────── Per-email unsubscribe ───────────────────────
# HMAC-signed one-click unsubscribe links + RFC 8058 List-Unsubscribe
# headers so Gmail / Apple Mail surface a native unsubscribe button
# at the top of every alert email AND we ship a fallback link in the
# footer for clients that don't honor List-Unsubscribe. The public
# endpoint that handles the click lives in routes/notifications.py
# (public_unsubscribe_get / public_unsubscribe_post).
_UNSUBSCRIBE_BASE_URL = os.getenv("PUBLIC_API_BASE", "https://firescope-api.onrender.com")
_CHANNEL_LABELS = {
    "high_risk":   "High Risk Wildfire alerts",
    "breaking":    "Breaking Fire News alerts",
    "evacuation":  "Evacuation alerts",
    "fire_alerts": "Wildfires-in-your-county alerts",
    "all":         "all FireScope alert emails",
}


def _unsubscribe_token(user_id: int, channel: str) -> str:
    import hmac as _hmac
    secret = (os.getenv("SECRET_KEY") or "dev-secret").encode("utf-8")
    msg = f"unsub:{user_id}:{channel}".encode("utf-8")
    return _hmac.new(secret, msg, hashlib.sha256).hexdigest()[:24]


def _unsubscribe_link(user_id: int, channel: str) -> str:
    return (
        f"{_UNSUBSCRIBE_BASE_URL}/api/notifications/unsubscribe"
        f"?u={user_id}&c={channel}&t={_unsubscribe_token(user_id, channel)}"
    )


def _unsubscribe_footer_html(user_id: int, channel: str) -> str:
    """Footer block: per-channel unsubscribe + all-channels unsubscribe
    + manage-preferences. Rendered as a single-row <table> for Gmail
    safety so it always appears below the existing footer text."""
    label = _CHANNEL_LABELS.get(channel, "this channel")
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="margin:14px 0 0 0;border-top:1px solid #eeeeee;padding-top:12px">'
        '<tr><td style="font-family:Arial,Helvetica,sans-serif;font-size:12px;color:#888888;text-align:center">'
        f'<a href="{html_escape(_unsubscribe_link(user_id, channel))}" '
        f'style="color:#888888;text-decoration:underline">Unsubscribe from {html_escape(label)}</a>'
        ' &nbsp;&middot;&nbsp; '
        f'<a href="{html_escape(_unsubscribe_link(user_id, "all"))}" '
        f'style="color:#888888;text-decoration:underline">Unsubscribe from all FireScope emails</a>'
        ' &nbsp;&middot;&nbsp; '
        '<a href="https://firescope.dev/?page=notifications" '
        'style="color:#888888;text-decoration:underline">Manage preferences</a>'
        '</td></tr></table>'
    )


def _unsubscribe_headers(user_id: int, channel: str) -> dict:
    """RFC 2369 + 8058 headers so Gmail / Apple Mail / etc. surface a
    native one-click unsubscribe button at the top of the email."""
    link = _unsubscribe_link(user_id, channel)
    return {
        "List-Unsubscribe": f"<{link}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def _email_shell(
    *,
    header_bg: str,
    header_label: str,
    header_title: str,
    header_subtitle: str = "",
    body_inner_html: str,
    footer_text: str,
    link_color: str = "#dc2626",
    unsubscribe_html: str = "",
) -> str:
    """Single Gmail-bulletproof email shell used by every alert channel.

    Why one shell: the high-risk email used to render blank in Gmail
    because the per-channel shells were copy-pasted from the same broken
    <body>+<div> template. Centralizing the wrapper means the next
    Gmail-compat fix lands in one place, not four.

    Bulletproof constraints (also enforced by tests/test_email_render.py):
      - Pure <table role="presentation"> layout — no <div> for structure
      - cellpadding/cellspacing/border explicit attrs on every table
      - Hex colors, no 'white' / 'black' shorthand
      - font-family inlined on every text cell (Gmail mobile drops
        inherited font-family and renders cells invisible)
      - No `background:` CSS shorthand on <td> — use background-color:
    """
    subtitle_row = ""
    if header_subtitle:
        subtitle_row = (
            f'<tr><td align="center" style="background-color:{header_bg};padding:0 22px 14px 22px;'
            f'font-size:13px;color:#ffffff;font-family:Arial,Helvetica,sans-serif;">{header_subtitle}</td></tr>'
        )
    # Hidden per-send unique token: breaks Gmail's content-similarity
    # hash so back-to-back FireScope alerts don't get collapsed under
    # the '...' trimmed-content affordance (recipient bug 2026-05-27).
    trim_buster = _anti_gmail_trim_marker()
    return (
        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        '<head>'
        '<meta http-equiv="Content-Type" content="text/html; charset=UTF-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0" />'
        f'<title>{header_title}</title>'
        '</head>'
        '<body style="margin:0;padding:0;background-color:#f7f7f8;font-family:Arial,Helvetica,sans-serif;">'
        f'{trim_buster}'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background-color:#f7f7f8;">'
        '<tr><td align="center" style="padding:24px 12px;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="600" '
        'style="max-width:600px;background-color:#ffffff;border:1px solid #eeeeee;">'
        f'<tr><td align="center" style="background-color:{header_bg};padding:18px 22px 8px 22px;">'
        '<img src="https://firescope.dev/firescope-logo.png" alt="FireScope" width="56" height="56" '
        'style="display:block;margin:0 auto 8px auto;border:0;background-color:#ffffff;padding:4px;" />'
        '</td></tr>'
        f'<tr><td align="center" style="background-color:{header_bg};padding:0 22px 4px 22px;'
        f'font-size:13px;letter-spacing:1px;color:#ffffff;font-family:Arial,Helvetica,sans-serif;">'
        f'FIRESCOPE &bull; {header_label}</td></tr>'
        f'<tr><td align="center" style="background-color:{header_bg};padding:0 22px {("12" if header_subtitle else "18")}px 22px;'
        f'font-size:22px;font-weight:bold;color:#ffffff;font-family:Arial,Helvetica,sans-serif;">'
        f'{header_title}</td></tr>'
        f'{subtitle_row}'
        '<tr><td style="padding:22px;font-family:Arial,Helvetica,sans-serif;color:#222222;font-size:14px;">'
        f'{body_inner_html}'
        f'<p style="margin:18px 0 0;font-size:13px;color:#555555;">Open <a href="https://firescope.dev" '
        f'style="color:{link_color};text-decoration:underline;">firescope.dev</a> for the live map.</p>'
        f'<p style="margin:14px 0 0;font-size:12px;color:#888888;">{footer_text}</p>'
        f'{unsubscribe_html}'
        '</td></tr>'
        '</table>'
        '</td></tr>'
        '</table>'
        '</body></html>'
    )


def _eligible_prefs(session):
    now = datetime.utcnow()
    q = (
        session.query(NotificationPreference, User)
        .join(User, User.id == NotificationPreference.user_id)
        .filter(
            NotificationPreference.opted_in == True,
            NotificationPreference.email_enabled == True,
            NotificationPreference.high_risk_enabled == True,
            NotificationPreference.unsubscribed_at.is_(None),
        )
    )
    rows = []
    for pref, user in q.all():
        if pref.paused_until and pref.paused_until > now:
            continue
        rows.append((pref, user))
    return rows


def _state_signature(tier_bucket: int, hits: list) -> str:
    """Stable hash of (tier_bucket, sorted_at_risk_location_ids).

    Two cron runs with the same tier max AND the same set of locations
    above threshold collapse to the same hash — we skip the send. A new
    location crossing 70%, an existing one dropping off, or a tier change
    all produce a new hash and re-fire the email.
    """
    loc_ids = sorted(int(h.get("location_id", 0)) for h in hits)
    raw = f"tier={tier_bucket}|locs={','.join(str(i) for i in loc_ids)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _last_alert_signature(session, user_id):
    """Most recent SENT alert for this user as (signature, created_at).

    Returns (None, None) if the user has never been alerted. The timestamp
    lets the caller re-fire an unchanged situation after a re-alert window
    instead of suppressing it forever.
    """
    row = (
        session.query(AlertActivity.state_signature, AlertActivity.created_at)
        .filter(
            AlertActivity.user_id == user_id,
            AlertActivity.delivery_status == "sent",
            # only high-risk sends: a news/fire/evac send in between must not reset this dedup (triage 2026-12-16)
            AlertActivity.reason.like("high_risk_cron%"),
        )
        .order_by(AlertActivity.created_at.desc())
        .first()
    )
    return (row[0], row[1]) if row else (None, None)


_TIER_BG = {
    "Extreme":   "#fee2e2",
    "Very High": "#fecaca",
    "High":      "#ffedd5",
    "Moderate":  "#fef9c3",
    "Low":       "#dcfce7",
}


def _location_block_html(loc_payload: dict) -> str:
    """One location's 4-zone table — Gmail-bulletproof layout.

    Why pure <table>: Gmail's HTML sanitizer strips the wrapping <body>
    AND any <div> styles it considers "structural", which previously
    collapsed our overflow:hidden + max-width:600px container down to
    zero visible height. Tables with explicit width=, cellpadding=,
    cellspacing=, border= attributes survive that sanitizer pass.

    Why `background-color:` (not `background:` shorthand): Gmail's CSS
    parser silently drops shorthand declarations when it can't resolve
    them against its allow-list, which previously knocked out the Tier
    cell entirely.

    See tests/test_email_render.py — those guards are what stop the
    next "improvement" from blanking the inbox.
    """
    title = html_escape(loc_payload["name"])
    rows = []
    for z in loc_payload["zones"]:
        bg = _TIER_BG.get(z["label"], "#f5f5f5")
        rows.append(
            "<tr>"
            f'<td style="padding:6px 10px;border-bottom:1px solid #eeeeee;font-size:12px;color:#555555;font-family:Arial,Helvetica,sans-serif">{html_escape(z["kind"])}</td>'
            f'<td style="padding:6px 10px;border-bottom:1px solid #eeeeee;font-size:12px;font-family:Arial,Helvetica,sans-serif">{html_escape(z["zone_name"])}</td>'
            f'<td style="padding:6px 10px;border-bottom:1px solid #eeeeee;font-weight:bold;font-size:12px;background-color:{bg};font-family:Arial,Helvetica,sans-serif">{html_escape(z["label"])}</td>'
            f'<td style="padding:6px 10px;border-bottom:1px solid #eeeeee;text-align:right;font-size:12px;font-family:Arial,Helvetica,sans-serif">{z["pct"]*100:.0f}%</td>'
            "</tr>"
        )
    rows_html = "".join(rows)
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="border-collapse:collapse;margin-top:14px;border:1px solid #eeeeee;background-color:#ffffff">'
        f'<tr><td style="background-color:#fafafa;padding:10px 12px;font-weight:bold;font-size:13px;'
        f'font-family:Arial,Helvetica,sans-serif;color:#222222">{title}</td></tr>'
        '<tr><td style="padding:0">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="border-collapse:collapse">'
        '<tr style="background-color:#ffffff">'
        '<th align="left" style="padding:6px 10px;font-size:11px;color:#888888;text-transform:uppercase;font-family:Arial,Helvetica,sans-serif">Zone</th>'
        '<th align="left" style="padding:6px 10px;font-size:11px;color:#888888;text-transform:uppercase;font-family:Arial,Helvetica,sans-serif">Area</th>'
        '<th align="left" style="padding:6px 10px;font-size:11px;color:#888888;text-transform:uppercase;font-family:Arial,Helvetica,sans-serif">Tier</th>'
        '<th align="right" style="padding:6px 10px;font-size:11px;color:#888888;text-transform:uppercase;font-family:Arial,Helvetica,sans-serif">Risk</th>'
        '</tr>'
        f'{rows_html}'
        '</table>'
        '</td></tr>'
        '</table>'
    )


def _send_high_risk_email(to_email: str, contact_name: str, locations_payload: list, user_id: int | None = None, total_qualifying: int | None = None):
    """Direct Resend SDK call. Bypasses the EmailSender/Renderer scaffolding
    in services/email/ because that machinery is wired to a duplicate ORM
    schema that was never integrated. Slice 1B will re-route through the
    proper renderer once those models are unified."""
    try:
        import resend
    except ImportError:
        logger.error("resend SDK not installed")
        return None, "resend SDK missing"

    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    name = (contact_name or "").strip() or to_email.split("@", 1)[0]
    blocks_html = "".join(_location_block_html(lp) for lp in locations_payload)
    # 5-tier NFDRS scale legend — always rendered so the recipient sees the
    # full risk scale even when their current data only spans 2-3 tiers.
    # Swatch is a <td>+background-color (not a <div>) for Gmail compat.
    legend_rows = (
        ("Extreme",   "#fee2e2", "80%+"),
        ("Very High", "#fecaca", "60-80%"),
        ("High",      "#ffedd5", "40-60%"),
        ("Moderate",  "#fef9c3", "20-40%"),
        ("Low",       "#dcfce7", "0-20%"),
    )
    legend_html = "".join(
        f'<tr>'
        f'<td width="14" height="14" style="background-color:{c};border:1px solid #cccccc;font-size:0;line-height:0">&nbsp;</td>'
        f'<td style="padding:4px 8px;font-size:12px;font-family:Arial,Helvetica,sans-serif;color:#222222;font-weight:bold">{l}</td>'
        f'<td style="padding:4px 8px;font-size:12px;font-family:Arial,Helvetica,sans-serif;color:#666666">{r}</td>'
        f'</tr>'
        for l, c, r in legend_rows
    )
    # Truncation note when more than HIGH_RISK_MAX_LOCATIONS_PER_EMAIL
    # qualifying locations exist for this user (cap is enforced upstream
    # in the cron loop; this is just the visible disclosure).
    truncation_note = ""
    if total_qualifying is not None and total_qualifying > len(locations_payload):
        truncation_note = (
            f'<p style="margin:0 0 8px;font-size:12px;color:#888888;line-height:1.45;font-style:italic;">'
            f'Showing the top {len(locations_payload)} highest-risk of {total_qualifying} '
            f'qualifying saved locations. See all on the dashboard.'
            f'</p>'
        )
    body_inner = (
        f'<p style="margin:0 0 14px;font-size:14px;">Hi {html_escape(name)},</p>'
        '<p style="margin:0 0 8px;font-size:14px;line-height:1.45;">One or more of your saved locations is at '
        '<strong>High</strong> risk or above on the NFDRS 5-tier scale. Below is the current risk by every '
        'zone type &mdash; county, ZIP code, neighborhood, and census tract &mdash; so you can see which '
        'scope is driving the alert.</p>'
        f'{truncation_note}'
        f'{blocks_html}'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="margin-top:18px;border-top:1px solid #eeeeee;">'
        '<tr><td style="padding:14px 0 8px 0;font-size:11px;color:#888888;text-transform:uppercase;'
        'letter-spacing:1px;font-family:Arial,Helvetica,sans-serif;font-weight:bold">NFDRS 5-Tier Risk Scale</td></tr>'
        '<tr><td>'
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0">{legend_html}</table>'
        '</td></tr>'
        '</table>'
    )
    html = _email_shell(
        header_bg="#dc2626",
        header_label="HIGH RISK ALERT",
        header_title="Wildfire risk alert for your saved locations",
        body_inner_html=body_inner,
        footer_text="You're receiving this because the High Risk channel is on in your alert settings. "
                    "Manage at firescope.dev &rarr; Alerts.",
        unsubscribe_html=(_unsubscribe_footer_html(user_id, "high_risk") if user_id else ""),
    )

    def _txt_block(lp):
        lines = [f"  {lp['name']}:"]
        for z in lp["zones"]:
            lines.append(f"    {z['kind']:<14} {z['zone_name']:<24} {z['label']:<12} {z['pct']*100:.0f}%")
        return "\n".join(lines)

    text = (
        "FireScope — high wildfire risk near your saved locations.\n\n"
        + "\n\n".join(_txt_block(lp) for lp in locations_payload)
        + "\n\nLive map: https://firescope.dev\n"
    )

    try:
        first_name = locations_payload[0]["name"]
        more = len(locations_payload) - 1
        # Append the worst tier label + max risk pct to the subject. Two
        # reasons: (a) the recipient sees the severity in the inbox snippet,
        # (b) it makes every subject unique enough that Gmail does NOT
        # thread/collapse repeated alerts and hide their bodies — that
        # collapse is what made the 16:49 send look "blank" in Gmail on
        # 2026-05-27 even though the HTML body was intact.
        worst_pct = max(z["pct"] for z in locations_payload[0]["zones"])
        worst_label = locations_payload[0]["zones"][0]["label"]  # already sorted by location risk
        for z in locations_payload[0]["zones"]:
            if z["pct"] >= worst_pct:
                worst_label = z["label"]
                worst_pct = z["pct"]
        subject = (
            f"FireScope: {worst_label} risk ({worst_pct*100:.0f}%) at {first_name}"
            + (f" + {more} more" if more else "")
        )
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [to_email],
            "subject": subject,
            "html": html,
            "text": text,
            "headers": {**_anti_gmail_trim_headers(), **(_unsubscribe_headers(user_id, "high_risk") if user_id else {})},
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("resend send failed: %s", e)
        return None, str(e)


def html_escape(s: str) -> str:
    if s is None:
        return ""
    return (str(s)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;"))


@internal_alerts_bp.route("/internal/alerts/high-risk", methods=["POST"])
def run_high_risk_alerts():
    ok, err = _require_internal_token()
    if not ok:
        return jsonify({"error": err}), 401

    session = db.session
    rows = _eligible_prefs(session)
    scanned_users = len(rows)
    sent = 0
    skipped_dedup = 0
    skipped_below = 0
    errors = 0
    sent_ids = []

    for pref, user in rows:
        # Read this user's saved locations.
        locations = (
            session.query(UserLocation)
            .filter(UserLocation.user_id == user.id)
            .all()
        )
        if not locations:
            continue

        # Score every location across all 4 zone types; a location is "at risk"
        # if the MAX of its 4 zones crosses threshold. The email body always
        # lists all 4 zones (county / zip / neighborhood / census tract) per
        # at-risk location so the user sees which scope is driving the alert.
        hits = []
        for loc in locations:
            zones = _zones_for_location(loc)
            if not zones:
                errors += 1
                continue
            max_pct = max(z["pct"] for z in zones)
            if max_pct >= HIGH_RISK_THRESHOLD:
                hits.append({
                    "location_id": loc.id,
                    "name": loc.name,
                    "risk": max_pct,         # used for sort + dedup bucket
                    "zones": zones,
                })

        if not hits:
            skipped_below += 1
            continue

        # Change-driven dedup with a re-alert window: signature is
        # (tier max, sorted at-risk location ids). A NEW signature always
        # fires. The SAME signature is suppressed only while the last send is
        # within HIGH_RISK_REALERT_HOURS — after that the ongoing situation
        # re-fires as a reminder instead of going silent forever.
        max_risk = max(h["risk"] for h in hits)
        bucket = int(max_risk * 100 // 10) * 10  # 70, 80, 90, 100
        sig = _state_signature(bucket, hits)
        last_sig, last_at = _last_alert_signature(session, user.id)
        if last_sig == sig and last_at is not None:
            age_hours = (datetime.utcnow() - last_at).total_seconds() / 3600.0
            if age_hours < HIGH_RISK_REALERT_HOURS:
                skipped_dedup += 1
                continue

        to_email = (pref.contact_email or user.email or "").strip()
        if not to_email:
            errors += 1
            continue

        # Sort all qualifying hits by risk DESC (highest first), then cap
        # at HIGH_RISK_MAX_LOCATIONS_PER_EMAIL so a user with dozens of
        # saved high-risk locations still gets a readable email. Each
        # included location ships with all 4 zone types
        # (county/zip/neighborhood/census tract) and their live tier
        # labels, per _zones_for_location().
        ranked = sorted(hits, key=lambda h: -h["risk"])
        capped = ranked[:HIGH_RISK_MAX_LOCATIONS_PER_EMAIL]
        msg_id, send_err = _send_high_risk_email(
            to_email=to_email,
            contact_name=getattr(user, "name", None) or "",
            locations_payload=capped,
            user_id=user.id,
            total_qualifying=len(ranked),
        )
        status = "sent" if msg_id else "failed"
        session.add(AlertActivity(
            user_id=user.id,
            risk_level=bucket,
            delivery_status=status,
            reason=("high_risk_cron" if msg_id else f"high_risk_cron_err:{(send_err or '')[:40]}"),
            state_signature=sig,
        ))
        if msg_id:
            sent += 1
            sent_ids.append(msg_id)
            pref.last_sent_at = datetime.utcnow()
        else:
            errors += 1

    try:
        session.commit()
    except Exception:
        session.rollback()

    return jsonify({
        "scanned_users": scanned_users,
        "sent": sent,
        "skipped_dedup": skipped_dedup,
        "skipped_below_threshold": skipped_below,
        "errors": errors,
        "sent_message_ids": sent_ids,
    })


# ───────────────────────── BREAKING NEWS (Slice 1C) ─────────────────────────

NEWS_LOOKBACK_HOURS = 24       # never alert on news older than this
NEWS_MAX_PER_EMAIL = 8         # cap per email body — older items dropped


def _last_news_send_at(session, user_id):
    """Most recent successful news send for this user (None if never)."""
    row = (
        session.query(AlertActivity.created_at)
        .filter(
            AlertActivity.user_id == user_id,
            AlertActivity.delivery_status == "sent",
            AlertActivity.reason.like("breaking_news%"),
        )
        .order_by(AlertActivity.created_at.desc())
        .first()
    )
    return row[0] if row else None


def _extract_ca_counties(text: str) -> set:
    """Return the normalized set of CA county names mentioned in `text`.

    Matches against the known list of 58 CA counties (loaded via
    _load_ca_counties) so vague substring matches like 'Lake Tahoe'
    don't get mistaken for 'Lake County'. Requires the literal ' County'
    suffix in the source text to avoid grabbing place names.

    For each '<TitleCase Words> County' match, walks each trailing
    sub-sequence of the matched prefix so direction modifiers like
    'Eastern Lassen County' also resolve to 'Lassen' (the real CA
    county), not 'Eastern Lassen' (no such county). NWS Atom titles
    use those qualifiers all the time.
    """
    if not text:
        return set()
    import re as _re
    known = {c["name_norm"] for c in _load_ca_counties()}
    out = set()
    for m in _re.findall(r"([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*)\s+County\b", text):
        # Try the full match first, then each trailing sub-sequence.
        # 'Eastern Lassen' -> ['Eastern Lassen', 'Lassen']
        # 'Southern San Diego' -> ['Southern San Diego', 'San Diego', 'Diego']
        words = m.split()
        for start in range(len(words)):
            candidate = " ".join(words[start:])
            norm = _norm_county_name(candidate)
            if norm in known:
                out.add(norm)
                break  # longest matching suffix wins per match
    return out


def _clean_nws_title(title: str, summary: str = "") -> str:
    """Rewrite an NWS Atom title into something an email recipient can
    scan in their inbox.

    Input examples:
      'Red Flag Warning issued May 25 at 1:44PM PDT until May 25 at 11:00PM PDT by NWS Medford OR'
      'Fire Weather Watch issued May 23 at 11:59PM PDT until May 25 at 11:00PM PDT by NWS Reno NV'
    Output examples:
      'Red Flag Warning — Lake County, Modoc County (until May 25 11:00PM PDT)'
      'Fire Weather Watch — Lassen County (until May 25 11:00PM PDT)'

    Falls back to the original title if the regex doesn't match — better
    to show the noisy NWS title than crash the email body.
    """
    if not title:
        return title or ""
    import re as _re
    # 1. Pull the alert-type prefix (everything before ' issued').
    m = _re.match(r"^\s*(.+?)\s+issued\b", title, _re.IGNORECASE)
    type_part = m.group(1).strip() if m else title.strip()

    # 2. Pull the 'until ...' expiration window if present.
    until_match = _re.search(r"\buntil\s+(.+?)\s+by\s+NWS\b", title, _re.IGNORECASE)
    until_text = until_match.group(1).strip() if until_match else ""

    # 3. Extract CA counties from title+summary (title rarely has them,
    #    summary almost always does — combine to catch both).
    counties = _extract_ca_counties(f"{title}\n{summary}")
    # Title-case for display, sorted for stability across resends.
    county_display = ", ".join(
        c.title() + " County" for c in sorted(counties)
    )

    # 4. Assemble.
    parts = [type_part]
    if county_display:
        parts.append(f" — {county_display}")
    if until_text:
        parts.append(f" (until {until_text})")
    cleaned = "".join(parts).strip()
    # Guard against a degenerate rewrite producing an empty string.
    return cleaned or title


def _extract_fire_key_from_title(title: str) -> str | None:
    """Return a normalized fire-match key for any fire name mentioned in
    `title` (matched by '<Title Cased Words> Fire' boundary), or None
    if no fire mention. Uses _fire_match_key so 'Bain Fire' and
    'Bain' collapse to the same key — same matching used for NIFC
    perimeter lookups in fire alerts."""
    if not title:
        return None
    import re as _re
    # Longest match wins so 'Santa Rosa Island Fire' beats 'Island Fire'.
    matches = _re.findall(r"([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*)\s+Fire\b", title)
    if not matches:
        return None
    longest = max(matches, key=len)
    return _fire_match_key(longest + " Fire") or None


def _dedupe_news_articles(articles: list) -> list:
    """Two-pass dedupe on a list of NewsArticle rows (already newest-
    first). Keeps the FIRST occurrence (= newest) of each dupe group.

    Pass 1 — exact (source_bucket, normalized_title) duplicates: same
    source writing the same headline twice (URL params differ but the
    article is the same content). Three live cases on 2026-05-28:
      - 3x 'More than 17,000 under evacuation orders...' from web_discovery
      - 2x 'Air Quality Alert issued May 19 at 9:37PM PDT...' from nws
      - 2x 'Air Quality Alert issued May 19 at 9:42PM PDT...' from nws

    Pass 2 — same-fire-different-source: extract '<X> Fire' from each
    title; if multiple articles point to the same fire from different
    sources (e.g. 'Bain Fire (Riverside County)' from cal_fire AND
    'California secures federal assistance to support response to
    Bain Fire in Riverside County' from emergency), keep only the
    newest. Articles with no extractable fire name pass through.
    """
    if not articles:
        return []
    out = []
    seen_exact = set()
    seen_fire_keys = set()
    for a in articles:
        title_norm = " ".join((a.title or "").lower().split())
        exact_key = (a.source_bucket or "", title_norm)
        if exact_key in seen_exact:
            continue
        fire_key = _extract_fire_key_from_title(a.title or "")
        if fire_key and fire_key in seen_fire_keys:
            continue
        seen_exact.add(exact_key)
        if fire_key:
            seen_fire_keys.add(fire_key)
        out.append(a)
    return out


def _build_fire_containment_lookup(active_fires: list | None = None) -> dict:
    """{fire_match_key: percent_contained} from active CAL FIRE incidents,
    so a news article that mentions a fire by name can be annotated
    with that fire's CURRENT containment status (instead of leaving
    the recipient to wonder if it's still burning)."""
    out = {}
    if active_fires is None:
        active_fires = _fetch_active_fires() or []
    for f in active_fires:
        key = _fire_match_key(f.get("Name", ""))
        pct = f.get("PercentContained")
        if not key or pct is None:
            continue
        try:
            out[key] = float(pct)
        except (TypeError, ValueError):
            continue
    return out


def _build_fire_status_lookup(active_fires: list | None = None) -> dict:
    """{fire_match_key: {"pct": float, "acres": float, "county": str}}
    snapshot of current CAL FIRE state. Used to overwrite article
    summaries with live numbers — the summary text was frozen at
    article-ingest time and quickly drifts from reality (e.g. CAL FIRE
    feed says Bain is 95% contained / 1473 acres, but the ingested
    article summary still reads '25% contained / 1374.7 acres' because
    it was scraped days earlier when those were the live values)."""
    out = {}
    if active_fires is None:
        active_fires = _fetch_active_fires() or []
    for f in active_fires:
        key = _fire_match_key(f.get("Name", ""))
        if not key:
            continue
        try:
            pct = float(f.get("PercentContained")) if f.get("PercentContained") is not None else None
        except (TypeError, ValueError):
            pct = None
        try:
            acres = float(f.get("AcresBurned")) if f.get("AcresBurned") is not None else None
        except (TypeError, ValueError):
            acres = None
        out[key] = {
            "pct":    pct,
            "acres":  acres,
            "county": (f.get("County") or "").strip(),
        }
    return out


def _live_summary_for(title: str, status_lookup: dict) -> str | None:
    """If `title` mentions a fire that's in `status_lookup`, return a
    freshly-built one-line summary using the live CAL FIRE numbers
    (overrides the stale ingested summary). Returns None when no match
    so callers can fall back to the article's original summary."""
    if not title or not status_lookup:
        return None
    key = _extract_fire_key_from_title(title)
    if key is None or key not in status_lookup:
        return None
    s = status_lookup[key]
    parts = []
    if s.get("county"):
        parts.append(f"{s['county']} County")
    if s.get("acres") is not None:
        parts.append(f"{int(s['acres']):,} acres")
    if s.get("pct") is not None:
        pct = s["pct"]
        parts.append("Fully contained" if pct >= 100 else f"{int(round(pct))}% contained")
    return " · ".join(parts) if parts else None


def _enrich_title_with_containment(title: str, containment: dict) -> str:
    """If the title mentions a fire that's in the containment lookup,
    append a status suffix:
      - 100% contained -> '— Fully contained'
      - else            -> '— XX% contained'
    Otherwise return the title unchanged."""
    if not title or not containment:
        return title or ""
    key = _extract_fire_key_from_title(title)
    if key is None or key not in containment:
        return title
    pct = containment[key]
    if pct >= 100:
        suffix = " — Fully contained"
    else:
        suffix = f" — {int(round(pct))}% contained"
    # Skip the suffix if the title already mentions containment in any
    # form ('is now contained', '95% contained', 'fully contained', etc.)
    # so we don't render redundant 'Santa Rosa Island Fire is now
    # contained — Fully contained'.
    if "contained" in title.lower():
        return title
    return title + suffix


def _send_breaking_news_email(to_email: str, contact_name: str, articles: list, user_id: int | None = None) -> tuple[str | None, str | None]:
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    name = (contact_name or "").strip() or to_email.split("@", 1)[0]
    # Link through firescope.dev/?page=news#article-<id> so the user lands on
    # our News page with our summary visible + the original source one click
    # away — not on the raw NWS/GNews JSON page.
    def _our_news_url(a):
        return f"https://firescope.dev/?page=news#article-{a['id']}"
    # Each article = one table row (header subtitle / title / summary).
    items_html = "".join(
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="margin-bottom:14px;padding-bottom:14px;border-bottom:1px solid #eeeeee;">'
        '<tr><td style="padding:0 0 4px 0;font-size:11px;text-transform:uppercase;color:#888888;'
        'letter-spacing:1px;font-family:Arial,Helvetica,sans-serif;">'
        f'{html_escape(a["source_label"])} &middot; {a["published_at"][:16].replace("T"," ")} UTC</td></tr>'
        '<tr><td style="padding:0 0 6px 0;font-size:15px;font-weight:bold;font-family:Arial,Helvetica,sans-serif;">'
        f'<a href="{html_escape(_our_news_url(a))}" style="color:#dc2626;text-decoration:none">'
        f'{html_escape(a["title"])}</a></td></tr>'
        '<tr><td style="font-size:13px;color:#444444;line-height:1.45;font-family:Arial,Helvetica,sans-serif;">'
        f'{html_escape((a.get("summary") or "")[:280])}{"&hellip;" if len(a.get("summary") or "") > 280 else ""}'
        '</td></tr>'
        '</table>'
        for a in articles
    )
    plural = "story" if len(articles) == 1 else "stories"
    body_inner = (
        f'<p style="margin:0 0 14px;font-size:14px;">Hi {html_escape(name)},</p>'
        f'{items_html}'
    )
    html = _email_shell(
        header_bg="#dc2626",
        header_label="BREAKING FIRE NEWS",
        header_title=f"{len(articles)} new {plural} you should see",
        body_inner_html=body_inner,
        footer_text="You're getting this because the Breaking Fire News channel is on. "
                    "Manage at firescope.dev &rarr; Alerts.",
        unsubscribe_html=(_unsubscribe_footer_html(user_id, "breaking") if user_id else ""),
    )
    text = (
        f"FireScope — {len(articles)} new breaking fire news {'story' if len(articles) == 1 else 'stories'}.\n\n"
        + "\n\n".join(
            f"  {a['title']}\n    {a['source_label']} · {a['published_at'][:16]}\n    {_our_news_url(a)}"
            for a in articles
        )
        + "\n\nSee all: https://firescope.dev/?page=news\n"
    )
    try:
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [to_email],
            "subject": f"FireScope: {len(articles)} new breaking fire {'story' if len(articles) == 1 else 'stories'}",
            "html": html,
            "text": text,
            "headers": {**_anti_gmail_trim_headers(), **(_unsubscribe_headers(user_id, "breaking") if user_id else {})},
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("resend send (news) failed: %s", e)
        return None, str(e)


@internal_alerts_bp.route("/internal/alerts/breaking-news", methods=["POST"])
def run_breaking_news_alerts():
    ok, err = _require_internal_token()
    if not ok:
        return jsonify({"error": err}), 401

    session = db.session
    now = datetime.utcnow()
    floor = now - timedelta(hours=NEWS_LOOKBACK_HOURS)

    # Eligible users: opted in, email on, breaking-news channel on.
    q = (
        session.query(NotificationPreference, User)
        .join(User, User.id == NotificationPreference.user_id)
        .filter(
            NotificationPreference.opted_in == True,
            NotificationPreference.email_enabled == True,
            NotificationPreference.breaking_news_enabled == True,
            NotificationPreference.unsubscribed_at.is_(None),
        )
    )
    scanned = 0
    sent = 0
    skipped_no_new = 0
    errors = 0
    sent_ids = []

    # Pre-compute per-article CA county set once across all users so we
    # don't re-extract per (user × article). Over-fetch limit so the
    # per-user county filter + dedupe still has enough rows after
    # exclusion (bumped to *8 because dedupe can drop ~half on busy days).
    raw_candidates = (
        session.query(NewsArticle)
        .filter(
            NewsArticle.is_breaking == True,
            NewsArticle.published_at > floor,
        )
        .order_by(NewsArticle.published_at.desc())
        .limit(NEWS_MAX_PER_EMAIL * 8)
        .all()
    )
    # Two-pass dedupe across sources: exact (source, title) duplicates +
    # cross-source same-fire duplicates. Newest of each group wins.
    candidates_global = _dedupe_news_articles(raw_candidates)
    # NWS items: only fire event types (rows saved before 2026-12-16 include cold/fog/surf advisories), and only
    # while the alert is still in force; if the active feed can't be read, hold them rather than send stale ones
    if any(a.source_bucket == "nws" for a in candidates_global):
        from services.fire_news.aggregator import NWS_FIRE_EVENTS, active_nws_links
        active = active_nws_links()
        candidates_global = [a for a in candidates_global if a.source_bucket != "nws" or (
            (a.title or "").startswith(NWS_FIRE_EVENTS) and active is not None and a.url in active)]
    article_counties = {
        a.id: _extract_ca_counties(f"{a.title or ''}\n{a.summary or ''}")
        for a in candidates_global
    }
    # Containment lookup: {fire_match_key: pct} built once from the
    # active CAL FIRE incidents cache. Used below to annotate any news
    # title that mentions a fire by name with that fire's CURRENT
    # containment status ('— 95% contained' / '— Fully contained').
    # Full status lookup also lets us overwrite the stale ingested
    # summary text with live county/acres/pct values.
    active_fires_cached = _fetch_active_fires() or []
    containment_lookup = _build_fire_containment_lookup(active_fires_cached)
    status_lookup = _build_fire_status_lookup(active_fires_cached)

    for pref, user in q.all():
        scanned += 1
        if pref.paused_until and pref.paused_until > now:
            continue

        # Articles published since this user's last news send (or 24h floor).
        cutoff = _last_news_send_at(session, user.id) or floor
        if cutoff < floor:
            cutoff = floor

        # Resolve this user's saved-location counties ONCE for the
        # per-article NWS filter below. Users with NO saved locations
        # bypass the county filter and get all CA-wide NWS items.
        locs = session.query(UserLocation).filter(UserLocation.user_id == user.id).all()
        user_counties = set()
        for loc in locs:
            try:
                z = resolve_all(loc.lat, loc.lon).get("county")
            except Exception:
                z = None
            if z:
                user_counties.add(_norm_county_name(z.get("name", "")))
        user_counties.discard("")

        # Per-user article filter:
        #   - drop anything older than this user's cutoff
        #   - drop NWS articles whose extracted counties don't overlap
        #     user_counties (only when the user actually has saved
        #     locations AND the article mentioned specific counties)
        # NewsArticle.published_at comes back from Postgres as tz-aware
        # (TIMESTAMPTZ column); cutoff is built from datetime.utcnow()
        # which is naive. Coerce cutoff to UTC-aware so the < comparison
        # below doesn't crash with TypeError ('can't compare offset-naive
        # and offset-aware datetimes').
        cutoff_aware = cutoff
        if cutoff_aware is not None and cutoff_aware.tzinfo is None:
            cutoff_aware = cutoff_aware.replace(tzinfo=timezone.utc)
        filtered = []
        for a in candidates_global:
            if a.published_at and cutoff_aware and a.published_at <= cutoff_aware:
                continue
            if a.source_bucket == "nws" and user_counties:
                a_counties = article_counties.get(a.id, set())
                # If the article mentions specific counties, require
                # overlap. If it mentions NONE (vague statewide warning),
                # we keep it as CA-wide context.
                if a_counties and not (a_counties & user_counties):
                    continue
            filtered.append(a)
            if len(filtered) >= NEWS_MAX_PER_EMAIL:
                break

        if not filtered:
            skipped_no_new += 1
            continue
        articles = filtered

        # Build the payload — rewrite NWS titles for inbox-readability,
        # enrich any fire-name mention with current containment in the
        # title, AND overwrite the stale ingested summary with live
        # CAL FIRE numbers when we can match the fire.
        def _display_title(a):
            t = _clean_nws_title(a.title or "", a.summary or "") if a.source_bucket == "nws" else (a.title or "")
            return _enrich_title_with_containment(t, containment_lookup)
        def _display_summary(a):
            live = _live_summary_for(a.title or "", status_lookup)
            return live if live else (a.summary or "")
        payload = [{
            "id": a.article_id,
            "title": _display_title(a),
            "summary": _display_summary(a),
            "url": a.url,
            "source_label": a.source_label,
            "published_at": a.published_at.isoformat() if a.published_at else "",
        } for a in articles]
        sig = hashlib.sha256(
            ("news:" + ",".join(sorted(p["id"] for p in payload))).encode("utf-8")
        ).hexdigest()[:32]

        to_email = (pref.contact_email or user.email or "").strip()
        if not to_email:
            errors += 1
            continue
        msg_id, send_err = _send_breaking_news_email(
            to_email=to_email,
            contact_name=getattr(user, "name", None) or "",
            articles=payload,
            user_id=user.id,
        )
        status = "sent" if msg_id else "failed"
        session.add(AlertActivity(
            user_id=user.id,
            risk_level=0,
            delivery_status=status,
            reason=("breaking_news" if msg_id else f"breaking_news_err:{(send_err or '')[:30]}"),
            state_signature=sig,
        ))
        if msg_id:
            sent += 1
            sent_ids.append(msg_id)
        else:
            errors += 1

    try:
        session.commit()
    except Exception:
        session.rollback()

    return jsonify({
        "scanned_users": scanned,
        "sent": sent,
        "skipped_no_new_articles": skipped_no_new,
        "errors": errors,
        "sent_message_ids": sent_ids,
    })


# ───────────────────────── EVACUATION (Slice 1C) ─────────────────────────

EVAC_NEAREST_SHELTERS = 3


def _haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(a))


def _fetch_active_evac_zones():
    """Direct in-process call to the same cache layer the HTTP endpoint uses.

    Self-calling /api/evacuation-zones over HTTP from within a gunicorn
    worker risks a self-deadlock (worker calls itself, hits its own
    request queue, times out at gunicorn's --timeout=90, dies). Pulling
    via the cache helper avoids the network hop entirely + still shares
    the 60s in-memory and 10min DB cache the public endpoint uses.
    """
    try:
        from services.cache import get_cached_data
        from routes.predict import _compute_evac_zones
        data = get_cached_data(
            cache_key='evac_zones',
            ttl_seconds=60,
            compute_fn=_compute_evac_zones,
            db_freshness_seconds=600,
        )
        return (data or {}).get("features", []) or []
    except Exception as e:
        logger.error("evac fetch failed: %s — alerts will skip this tick", e)
        return []


def _fetch_open_shelters():
    """Direct in-process call to the shelters cache helper. Same rationale
    as _fetch_active_evac_zones — no HTTP self-call from inside a gunicorn
    worker."""
    try:
        from services.cache import get_cached_data
        from routes.shelters import _compute_shelters, CACHE_TTL
        data = get_cached_data(
            cache_key='shelters_ca',
            ttl_seconds=CACHE_TTL,
            compute_fn=_compute_shelters,
            db_freshness_seconds=CACHE_TTL * 2,
        )
        if isinstance(data, dict) and data.get("source_status") == "down":
            logger.error("shelters fetch failed: all shelter sources down (%s) — shelter-opened alerts will skip this tick",
                         "; ".join(f"{s.get('name')}: {s.get('error')}" for s in data.get("sources") or []))
            return []
        # /api/shelters returns GeoJSON features OR a flat list depending on
        # the cache helper shape; handle both. Normalize to the flat row
        # format internal_alerts expects (lat/lon at top level).
        feats = (data or {}).get("features") if isinstance(data, dict) else None
        if feats is not None:
            rows = []
            for f in feats:
                p = (f.get("properties") or {}).copy()
                c = (f.get("geometry") or {}).get("coordinates") or []
                if len(c) >= 2:
                    p["latitude"], p["longitude"] = c[1], c[0]
                rows.append(p)
        else:
            rows = data if isinstance(data, list) else []
        return [s for s in rows
                if str(s.get("shelter_status_code", "")).upper() == "OPEN"
                and s.get("latitude") is not None and s.get("longitude") is not None]
    except Exception as e:
        logger.error("shelters fetch failed: %s — shelter-opened alerts will skip this tick", e)
        return []


def _evac_already_alerted(session, user_id, zone_id):
    sig = hashlib.sha256(f"evac:{zone_id}".encode("utf-8")).hexdigest()[:32]
    return session.query(AlertActivity).filter(
        AlertActivity.user_id == user_id,
        AlertActivity.delivery_status == "sent",
        AlertActivity.state_signature == sig,
    ).first() is not None, sig


def _evac_bundle_signature(sorted_zone_ids: list) -> str:
    """SHA-256 of the sorted zone-id set that triggered this bundled email.
    Same set of zones => same signature => dedup => no duplicate email."""
    joined = "|".join(str(z) for z in sorted_zone_ids)
    return hashlib.sha256(f"evac_bundle:{joined}".encode("utf-8")).hexdigest()[:32]


def _evac_bundle_already_alerted(session, user_id, sig: str) -> bool:
    return session.query(AlertActivity).filter(
        AlertActivity.user_id == user_id,
        AlertActivity.delivery_status == "sent",
        AlertActivity.state_signature == sig,
    ).first() is not None


def _send_multizone_evac_email(
    to_email: str,
    contact_name: str,
    location_name: str,
    location_lat: float,
    location_lon: float,
    county_name: str,
    zone_hits: list,           # [{"props":..., "feature":..., "match":"polygon|county"}]
    nearest_shelters: list,
    user_id: int | None = None,
) -> tuple[str | None, str | None]:
    """Send ONE consolidated evacuation alert listing every zone that
    triggered for this user in the current cron tick, with a static map
    showing the user's location + every zone polygon.

    Replaces the previous per-zone-per-email approach. Bundling is the
    user-requested behavior: 3 zones popping at the same time should
    arrive as 1 email, not 3."""
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    name = (contact_name or "").strip() or to_email.split("@", 1)[0]

    # Map overlays: per-zone polygons (colored by STATUS so warning vs
    # order matches the live legend) + nearest open shelter pins + user
    # location pin. Same coloring/icons the live dashboard uses.
    zone_overlays = [
        {
            "rings":  _polygon_rings_from_feature(zh.get("feature") or {}),
            "status": str((zh.get("props") or {}).get("STATUS", "")),
        }
        for zh in zone_hits
    ]
    shelter_pins = []
    for s in (nearest_shelters or []):
        if s.get("latitude") is None or s.get("longitude") is None:
            continue
        shelter_pins.append({
            "lat": float(s["latitude"]),
            "lon": float(s["longitude"]),
            # facility_usage_code drives the pin icon (EVAC blue 🏃,
            # POST green 🏠, BOTH purple 🏛️) — same as live dashboard.
            "usage_code": str(s.get("facility_usage_code", "")).upper(),
        })
    map_url = _static_map_url(
        location_lat, location_lon,
        zone_overlays=zone_overlays,
        shelter_pins=shelter_pins,
        zoom=10,
    )

    # Per-zone card: order vs warning, zone name, event, match reason.
    def _zone_card(zh):
        p = zh.get("props") or {}
        is_order = "ORDER" in str(p.get("STATUS", "")).upper()
        banner = "#7f1d1d" if is_order else "#d97706"
        label = "EVACUATION ORDER" if is_order else "EVACUATION WARNING"
        zone_name = p.get("ZONE_NAME") or p.get("ZONE_ID") or "Zone"
        event = p.get("EVENT") or p.get("HEADLINE") or ""
        match_text = ("contains your saved location (polygon match)"
                      if zh.get("match") == "polygon"
                      else f"adjacent zone in {county_name} County")
        return (
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
            f'style="margin:0 0 12px 0;border:1px solid #eeeeee;border-left:4px solid {banner};">'
            '<tr><td style="padding:10px 14px;font-family:Arial,Helvetica,sans-serif;">'
            f'<p style="margin:0;font-size:11px;font-weight:bold;color:{banner};letter-spacing:1px;text-transform:uppercase">{label}</p>'
            f'<p style="margin:4px 0 0;font-size:15px;font-weight:bold;color:#222222">{html_escape(zone_name)}</p>'
            f'<p style="margin:2px 0 0;font-size:13px;color:#555555">{html_escape(event)}</p>'
            f'<p style="margin:6px 0 0;font-size:12px;color:#888888">{html_escape(match_text)}</p>'
            '</td></tr></table>'
        )

    # Order: polygon matches first (most urgent), then county matches; orders before warnings.
    def _zone_sort_key(zh):
        p = zh.get("props") or {}
        polygon_first = 0 if zh.get("match") == "polygon" else 1
        order_first = 0 if "ORDER" in str(p.get("STATUS", "")).upper() else 1
        return (polygon_first, order_first)
    zone_hits = sorted(zone_hits, key=_zone_sort_key)
    zone_cards = "".join(_zone_card(zh) for zh in zone_hits)

    n_orders = sum(1 for zh in zone_hits if "ORDER" in str((zh.get("props") or {}).get("STATUS", "")).upper())
    n_warnings = len(zone_hits) - n_orders
    zone_count_summary = (
        f"{n_orders} order{'s' if n_orders != 1 else ''}, "
        f"{n_warnings} warning{'s' if n_warnings != 1 else ''}"
    )
    has_polygon_match = any(zh.get("match") == "polygon" for zh in zone_hits)

    critical = (
        "LEAVE NOW. Take pets, medications, and important documents. Do not return until evacuation orders are lifted."
        if has_polygon_match else
        "Active evacuation orders in your county. Stay alert — be prepared to evacuate if conditions change."
    )

    # Shelter rows
    shelter_rows = "".join(
        '<tr>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;font-family:Arial,Helvetica,sans-serif">{html_escape(s.get("shelter_name",""))}</td>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;font-size:12px;color:#666666;font-family:Arial,Helvetica,sans-serif">'
        f'{html_escape(s.get("address_1",""))}, {html_escape(s.get("city",""))}</td>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;text-align:right;font-size:12px;font-family:Arial,Helvetica,sans-serif">{s.get("_km",0):.1f} km</td>'
        '</tr>'
        for s in nearest_shelters
    ) or '<tr><td colspan="3" style="padding:10px;color:#888888;font-size:12px;font-family:Arial,Helvetica,sans-serif">No open shelters reported nearby right now &mdash; check CalOES.</td></tr>'

    intro_line = (
        f'<strong>{len(zone_hits)} evacuation zones</strong> active around your saved location '
        f'<strong>{html_escape(location_name)}</strong> ({zone_count_summary}).'
    ) if len(zone_hits) > 1 else (
        f'An <strong>evacuation zone</strong> is active around your saved location '
        f'<strong>{html_escape(location_name)}</strong> ({zone_count_summary}).'
    )

    body_inner = (
        f'<p style="margin:0 0 12px;font-size:14px;">Hi {html_escape(name)},</p>'
        f'<p style="margin:0 0 14px;font-size:15px;line-height:1.45;">{intro_line}</p>'

        # Map → links to live dashboard
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="margin:0 0 14px 0;border:1px solid #eeeeee;">'
        '<tr><td align="center" style="padding:0;line-height:0;">'
        '<a href="https://firescope.dev" style="text-decoration:none;display:block;">'
        f'<img src="{map_url}" alt="Live map: your location + evacuation zones — click to open dashboard" '
        f'width="600" height="300" style="display:block;width:100%;max-width:600px;height:auto;border:0;" />'
        '</a></td></tr>'
        '<tr><td style="padding:6px 12px;font-size:11px;color:#888888;background-color:#fafafa;font-family:Arial,Helvetica,sans-serif">'
        'Red marker = your saved location &middot; red shaded areas = active evacuation zones &middot; '
        '<a href="https://firescope.dev" style="color:#dc2626;text-decoration:underline">tap to open the live dashboard</a>'
        '</td></tr></table>'

        # Critical callout
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="margin:0 0 14px 0;background-color:#fef2f2;border-left:3px solid #dc2626">'
        '<tr><td style="padding:10px 14px;font-size:13px;color:#7f1d1d;font-family:Arial,Helvetica,sans-serif">'
        f'{html_escape(critical)}</td></tr></table>'

        '<p style="margin:8px 0 8px;font-size:13px;font-weight:bold;color:#555555;font-family:Arial,Helvetica,sans-serif">Active evacuation zones</p>'
        f'{zone_cards}'

        '<p style="margin:18px 0 6px;font-size:13px;font-weight:bold;color:#555555;font-family:Arial,Helvetica,sans-serif">Nearest open shelters</p>'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="border-collapse:collapse;border:1px solid #eeeeee;">'
        f'{shelter_rows}'
        '</table>'
    )

    header_label = (f"{len(zone_hits)} EVACUATION ZONES" if len(zone_hits) > 1
                    else ("EVACUATION ORDER" if n_orders else "EVACUATION WARNING"))
    header_bg = "#7f1d1d" if n_orders else "#d97706"

    html = _email_shell(
        header_bg=header_bg,
        header_label=header_label,
        header_title=f"{html_escape(county_name)} County",
        header_subtitle=zone_count_summary,
        body_inner_html=body_inner,
        footer_text="Manage the Evacuation channel at firescope.dev &rarr; Alerts.",
        unsubscribe_html=(_unsubscribe_footer_html(user_id, "evacuation") if user_id else ""),
    )

    # Plain-text fallback
    text_lines = [f"{len(zone_hits)} evacuation zone(s) active near {location_name} ({county_name} County).", ""]
    for zh in zone_hits:
        p = zh.get("props") or {}
        is_order = "ORDER" in str(p.get("STATUS", "")).upper()
        text_lines.append(f"  [{('ORDER' if is_order else 'WARNING')}] {p.get('ZONE_NAME','Zone')} — {p.get('EVENT','')}")
    text_lines.append("")
    text_lines.append(critical)
    text_lines.append("")
    text_lines.append("Nearest open shelters:")
    if nearest_shelters:
        for s in nearest_shelters:
            text_lines.append(f"  - {s.get('shelter_name','')} ({s.get('city','')}) — {s.get('_km',0):.1f} km")
    else:
        text_lines.append("  (none reported nearby)")
    text_lines.append("")
    text_lines.append("Live map: https://firescope.dev")
    text = "\n".join(text_lines)

    subject_zone_name = (zone_hits[0].get("props") or {}).get("ZONE_NAME") or "your area"
    if len(zone_hits) > 1:
        subject = f"FireScope: {len(zone_hits)} evacuation zones in {county_name} County ({zone_count_summary})"
    else:
        subject = f"FireScope: {('EVACUATION ORDER' if n_orders else 'EVACUATION WARNING')} — {subject_zone_name}"

    try:
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [to_email],
            "subject": subject,
            "html": html,
            "text": text,
            "headers": {**_anti_gmail_trim_headers(), **(_unsubscribe_headers(user_id, "evacuation") if user_id else {})},
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("resend send (multizone evac) failed: %s", e)
        return None, str(e)


# Kept as a thin alias for any external callers — production code uses the
# multizone path directly via run_evacuation_alerts.
def _send_evacuation_email(to_email, contact_name, location_name, zone_props, nearest_shelters, match_kind: str = "polygon", user_id: int | None = None) -> tuple[str | None, str | None]:
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    name = (contact_name or "").strip() or to_email.split("@", 1)[0]
    status = (zone_props.get("STATUS") or "").upper()
    event = zone_props.get("EVENT_TYPE") or "Evacuation"
    zone_name = zone_props.get("ZONE_NAME") or zone_props.get("ZONE_ID") or "Affected zone"
    county = zone_props.get("COUNTY") or ""
    critical = (zone_props.get("CRITICAL_INFO") or "").strip()
    public = (zone_props.get("PUBLIC_INFO") or "").strip()
    is_order = "ORDER" in status
    # County matches are broader awareness, not "you're in the polygon" —
    # word the body accordingly so the user knows the difference.
    in_polygon = match_kind == "polygon"
    proximity_line = (
        f"Your saved location <strong>{html_escape(location_name)}</strong> sits inside an active "
        f"{('evacuation order' if is_order else 'evacuation warning')} for <strong>{html_escape(zone_name)}</strong>."
        if in_polygon else
        f"An active {('evacuation order' if is_order else 'evacuation warning')} has been issued in "
        f"<strong>{html_escape(county)} County</strong>, which contains your saved location "
        f"<strong>{html_escape(location_name)}</strong>. The zone polygon doesn't overlap your saved point — "
        f"this is a heads-up so you know what's happening nearby."
    )

    shelter_rows = "".join(
        f'<tr>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;font-family:Arial,Helvetica,sans-serif">{html_escape(s.get("shelter_name",""))}</td>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;font-size:12px;color:#666666;font-family:Arial,Helvetica,sans-serif">'
        f'{html_escape(s.get("address_1",""))}, {html_escape(s.get("city",""))}</td>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;text-align:right;font-size:12px;font-family:Arial,Helvetica,sans-serif">{s.get("_km",0):.1f} km</td>'
        f'</tr>'
        for s in nearest_shelters
    ) or '<tr><td colspan="3" style="padding:10px;color:#888888;font-size:12px;font-family:Arial,Helvetica,sans-serif">No open shelters reported nearby right now &mdash; check CalOES.</td></tr>'

    banner_color = "#7f1d1d" if is_order else "#d97706"
    banner_label = "EVACUATION ORDER" if is_order else "EVACUATION WARNING"

    # Critical-info callout as a table row (not a div) for Gmail compat.
    critical_row = (
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        f'style="margin:0 0 14px 0;background-color:#fef2f2;border-left:3px solid #dc2626">'
        f'<tr><td style="padding:10px 14px;font-size:13px;color:#7f1d1d;font-family:Arial,Helvetica,sans-serif">'
        f'{html_escape(critical)}</td></tr></table>'
    ) if critical else ''
    public_row = (
        f'<p style="margin:0 0 18px 0;font-size:13px;color:#444444;">{html_escape(public)}</p>'
    ) if public else ''

    body_inner = (
        f'<p style="margin:0 0 12px;font-size:14px;">Hi {html_escape(name)},</p>'
        f'<p style="margin:0 0 14px;font-size:15px;">{proximity_line}</p>'
        f'{critical_row}'
        f'{public_row}'
        '<p style="margin:6px 0 6px;font-size:13px;font-weight:bold;color:#555555;">Nearest open shelters</p>'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="border-collapse:collapse;border:1px solid #eeeeee;">'
        f'{shelter_rows}'
        '</table>'
    )
    html = _email_shell(
        header_bg=banner_color,
        header_label=banner_label,
        header_title=f"{html_escape(zone_name)} ({html_escape(county)})",
        header_subtitle=html_escape(event),
        body_inner_html=body_inner,
        footer_text="Manage the Evacuation channel at firescope.dev &rarr; Alerts.",
        unsubscribe_html=(_unsubscribe_footer_html(user_id, "evacuation") if user_id else ""),
    )
    text = (
        f"{banner_label}\n"
        f"{zone_name} ({county}) — {event}\n"
        f"Your saved location \"{location_name}\" is inside this zone.\n\n"
        + (f"{critical}\n\n" if critical else "")
        + "Nearest open shelters:\n"
        + ("\n".join(f"  - {s.get('shelter_name','')} ({s.get('city','')}) — {s.get('_km',0):.1f} km"
                     for s in nearest_shelters) or "  (none reported nearby)")
        + "\n\nLive map: https://firescope.dev\n"
    )
    try:
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [to_email],
            "subject": f"FireScope: {banner_label} — {zone_name}",
            "html": html,
            "text": text,
            "headers": {**_anti_gmail_trim_headers(), **(_unsubscribe_headers(user_id, "evacuation") if user_id else {})},
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("resend send (evac) failed: %s", e)
        return None, str(e)


def _shelter_open_signature(shelter_id) -> str:
    return hashlib.sha256(f"shelter_opened:{shelter_id}".encode("utf-8")).hexdigest()[:32]


def _seen_shelter_ids_for_user(session, user_id) -> set:
    """Every shelter_id we've already alerted this user about."""
    rows = (
        session.query(AlertActivity.state_signature)
        .filter(
            AlertActivity.user_id == user_id,
            AlertActivity.delivery_status == "sent",
            AlertActivity.reason.like("shelter_opened%"),
        )
        .all()
    )
    return {r[0] for r in rows if r[0]}


def _send_shelter_opened_email(to_email, contact_name, location_county_pairs, shelters, user_id: int | None = None):
    """One email per cron-tick listing every newly-opened shelter in counties
    that contain the user's saved locations."""
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    name = (contact_name or "").strip() or to_email.split("@", 1)[0]
    rows = "".join(
        f'<tr>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;font-weight:bold;font-family:Arial,Helvetica,sans-serif">{html_escape(s.get("shelter_name",""))}</td>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;font-size:12px;color:#666666;font-family:Arial,Helvetica,sans-serif">'
        f'{html_escape(s.get("address_1",""))}, {html_escape(s.get("city",""))} ({html_escape(str(s.get("county_parish","")).title())} County)</td>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #eeeeee;text-align:right;font-size:12px;font-family:Arial,Helvetica,sans-serif">{s.get("evacuation_capacity") or "&mdash;"}</td>'
        f'</tr>'
        for s in shelters
    )
    county_list = ", ".join(sorted({c.title() for _, c in location_county_pairs}))
    n_unique_counties = len(set(c for _, c in location_county_pairs))
    n_unique_locations = len(set(loc for loc, _ in location_county_pairs))
    s_plural = "s" if len(shelters) != 1 else ""
    have_plural = "have" if len(shelters) != 1 else "has"
    contain_plural = "contain" if n_unique_counties > 1 else "contains"
    loc_plural = "s" if n_unique_locations > 1 else ""

    body_inner = (
        f'<p style="margin:0 0 12px;font-size:14px;">Hi {html_escape(name)},</p>'
        f'<p style="margin:0 0 14px;font-size:14px;line-height:1.45;">'
        f'{len(shelters)} shelter{s_plural} {have_plural} been reported open in '
        f'<strong>{html_escape(county_list)}</strong>, which {contain_plural} your saved '
        f'location{loc_plural}.</p>'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="border-collapse:collapse;border:1px solid #eeeeee;font-size:13px;">'
        '<tr style="background-color:#fafafa;">'
        '<th align="left" style="padding:8px 12px;font-size:11px;color:#888888;text-transform:uppercase;font-family:Arial,Helvetica,sans-serif">Shelter</th>'
        '<th align="left" style="padding:8px 12px;font-size:11px;color:#888888;text-transform:uppercase;font-family:Arial,Helvetica,sans-serif">Where</th>'
        '<th align="right" style="padding:8px 12px;font-size:11px;color:#888888;text-transform:uppercase;font-family:Arial,Helvetica,sans-serif">Capacity</th>'
        '</tr>'
        f'{rows}'
        '</table>'
    )
    html = _email_shell(
        header_bg="#16a34a",
        header_label="SHELTER UPDATE",
        header_title=f"{len(shelters)} open shelter{s_plural} near you",
        body_inner_html=body_inner,
        footer_text="You're getting this because the Evacuation channel is on (shelters travel with it). "
                    "Manage at firescope.dev &rarr; Alerts.",
        link_color="#16a34a",
        unsubscribe_html=(_unsubscribe_footer_html(user_id, "evacuation") if user_id else ""),
    )
    text = (
        f"FireScope — {len(shelters)} new open shelter{'s' if len(shelters) != 1 else ''} in {county_list}.\n\n"
        + "\n".join(
            f"  - {s.get('shelter_name','')} ({s.get('city','')}, {str(s.get('county_parish','')).title()})"
            for s in shelters
        )
        + "\n\nSee all: https://firescope.dev\n"
    )
    try:
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [to_email],
            "subject": f"FireScope: {len(shelters)} new open shelter{'s' if len(shelters) != 1 else ''} in {county_list}",
            "html": html,
            "text": text,
            "headers": {**_anti_gmail_trim_headers(), **(_unsubscribe_headers(user_id, "evacuation") if user_id else {})},
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("resend send (shelter-opened) failed: %s", e)
        return None, str(e)


@internal_alerts_bp.route("/internal/alerts/evacuation", methods=["POST"])
def run_evacuation_alerts():
    ok, err = _require_internal_token()
    if not ok:
        return jsonify({"error": err}), 401

    session = db.session
    now = datetime.utcnow()

    zones = _fetch_active_evac_zones()
    # We still fetch shelters even when no zones are active — they drive the
    # "newly opened shelter in your county" sub-alert which fires independently
    # of any active evacuation. Shelters cache is 6h on the server so this is
    # cheap on warm hits.
    shelters = _fetch_open_shelters()

    q = (
        session.query(NotificationPreference, User)
        .join(User, User.id == NotificationPreference.user_id)
        .filter(
            NotificationPreference.opted_in == True,
            NotificationPreference.email_enabled == True,
            NotificationPreference.evacuation_enabled == True,
            NotificationPreference.unsubscribed_at.is_(None),
        )
    )
    scanned = 0
    sent = 0
    skipped_dedup = 0
    skipped_no_overlap = 0
    shelter_alerts_sent = 0
    errors = 0
    sent_ids = []

    for pref, user in q.all():
        scanned += 1
        if pref.paused_until and pref.paused_until > now:
            continue
        locs = session.query(UserLocation).filter(UserLocation.user_id == user.id).all()
        if not locs:
            skipped_no_overlap += 1
            continue

        # ---- Sub-alert: newly-opened shelters in the user's saved-location counties.
        # Fires independently of any active evac zone — a shelter opening is
        # itself news-worthy when it's near you (Ido's spec). Per-(user,shelter)
        # dedup via state_signature so each shelter only fires once.
        if shelters:
            user_counties = {  # county_name(lower) -> first matching saved location
                str(zr["county"]["name"]).lower(): loc
                for loc in locs
                for zr in [resolve_all(loc.lat, loc.lon)]
                if zr.get("county")
            }
            already_seen = _seen_shelter_ids_for_user(session, user.id)
            new_shelters = []
            seen_pairs = []  # (location, county_name)
            for s in shelters:
                county = str(s.get("county_parish", "")).lower()
                if county not in user_counties:
                    continue
                sig = _shelter_open_signature(s.get("shelter_id"))
                if sig in already_seen:
                    continue
                new_shelters.append((s, sig))
                seen_pairs.append((user_counties[county], county))
                if len(new_shelters) >= 10:
                    break  # cap the email body; the rest get picked up on the next tick

            if new_shelters:
                to_email = (pref.contact_email or user.email or "").strip()
                if to_email:
                    msg_id, send_err = _send_shelter_opened_email(
                        to_email=to_email,
                        contact_name=getattr(user, "name", None) or "",
                        location_county_pairs=seen_pairs,
                        shelters=[s for s, _ in new_shelters],
                        user_id=user.id,
                    )
                    status = "sent" if msg_id else "failed"
                    # One AlertActivity row per shelter so dedup is per-shelter.
                    for s, sig in new_shelters:
                        session.add(AlertActivity(
                            user_id=user.id,
                            risk_level=10,
                            delivery_status=status,
                            reason=("shelter_opened" if msg_id else f"shelter_opened_err:{(send_err or '')[:18]}"),
                            state_signature=sig,
                        ))
                    if msg_id:
                        shelter_alerts_sent += 1
                        sent_ids.append(msg_id)

        if not zones:
            # No active evac zones — only the shelter sub-alert could have fired above.
            skipped_no_overlap += 1
            continue

        # Find every (location, zone) match — one alert per zone.
        # Match priority (highest first, both fire alerts):
        #   1. Polygon containment — saved location is literally inside the
        #      evac zone polygon. Life-safety, "your house is in this zone."
        #   2. County match — evac is active in a county that contains one
        #      of the user's saved locations. Broader situational awareness
        #      so you know about evacs in your county even if your specific
        #      address isn't in the polygon. Per Ido's spec.
        per_zone_hits = {}  # zone_id -> (location, zone_feature, match_kind)

        # Pre-resolve the county for each saved location once (PIP cached).
        loc_counties = []  # [(loc, county_name_lower)]
        for loc in locs:
            z = resolve_all(loc.lat, loc.lon).get("county")
            if z:
                loc_counties.append((loc, str(z["name"]).lower()))

        for feat in zones:
            props = (feat.get("properties") or {})
            zid = str(props.get("ZONE_ID") or props.get("ZONE_NAME") or "")
            if not zid:
                continue
            zone_county = str(props.get("COUNTY") or "").lower()

            # Pass 1: polygon containment — strongest match, win the spot.
            polygon_loc = None
            for loc in locs:
                if _feature_contains(feat, loc.lon, loc.lat):
                    polygon_loc = loc
                    break
            if polygon_loc:
                per_zone_hits[zid] = (polygon_loc, feat, "polygon")
                continue

            # Pass 2: county match — fire if any saved location is in this
            # zone's county. Falls back only if no polygon match was found.
            if zone_county:
                for loc, county in loc_counties:
                    if county == zone_county:
                        per_zone_hits[zid] = (loc, feat, "county")
                        break

        if not per_zone_hits:
            skipped_no_overlap += 1
            continue

        # ── Multi-zone bundling ───────────────────────────────────────────
        # Pick the primary location for this user's bundle: prefer a
        # polygon-match location (life-safety), otherwise the first county
        # match. The static map centers on this location.
        polygon_hit = next((h for h in per_zone_hits.values() if h[2] == "polygon"), None)
        primary_loc, _, _ = polygon_hit or list(per_zone_hits.values())[0]

        # Dedup signature is the SORTED set of zone IDs in this bundle. If
        # the user already got an email for this exact zone set, skip.
        bundle_sig = _evac_bundle_signature(sorted(per_zone_hits.keys()))
        if _evac_bundle_already_alerted(session, user.id, bundle_sig):
            skipped_dedup += 1
            continue

        # Three nearest open shelters to the primary location.
        ranked = []
        for s in shelters:
            try:
                d = _haversine_km(primary_loc.lat, primary_loc.lon,
                                  float(s["latitude"]), float(s["longitude"]))
            except (TypeError, ValueError):
                continue
            ranked.append({**s, "_km": d})
        ranked.sort(key=lambda r: r["_km"])
        nearest = ranked[:EVAC_NEAREST_SHELTERS]

        # County name for the email header (most common county across hits).
        from collections import Counter
        county_name = Counter(
            str((feat.get("properties") or {}).get("COUNTY", "")).title()
            for _, feat, _ in per_zone_hits.values()
        ).most_common(1)[0][0] or "your area"

        to_email = (pref.contact_email or user.email or "").strip()
        if not to_email:
            errors += 1
            continue

        zone_hits_payload = [
            {"props": feat.get("properties") or {}, "feature": feat, "match": match_kind}
            for _loc, feat, match_kind in per_zone_hits.values()
        ]
        msg_id, send_err = _send_multizone_evac_email(
            to_email=to_email,
            contact_name=getattr(user, "name", None) or "",
            location_name=primary_loc.name,
            location_lat=primary_loc.lat,
            location_lon=primary_loc.lon,
            county_name=county_name,
            zone_hits=zone_hits_payload,
            nearest_shelters=nearest,
            user_id=user.id,
        )
        status = "sent" if msg_id else "failed"
        has_order = any(
            "ORDER" in str((zh.get("props") or {}).get("STATUS", "")).upper()
            for zh in zone_hits_payload
        )
        session.add(AlertActivity(
            user_id=user.id,
            risk_level=99 if has_order else 80,
            delivery_status=status,
            reason=(f"evac_bundle:{len(per_zone_hits)}zones"
                    if msg_id else f"evac_bundle_err:{(send_err or '')[:24]}"),
            state_signature=bundle_sig,
        ))
        if msg_id:
            sent += 1
            sent_ids.append(msg_id)
        else:
            errors += 1

    try:
        session.commit()
    except Exception:
        session.rollback()

    return jsonify({
        "scanned_users": scanned,
        "active_zones": len(zones),
        "active_shelters": len(shelters),
        "sent": sent,
        "shelter_alerts_sent": shelter_alerts_sent,
        "skipped_dedup": skipped_dedup,
        "skipped_no_overlap": skipped_no_overlap,
        "errors": errors,
        "sent_message_ids": sent_ids,
    })


# ───────────────────────── WILDFIRES IN YOUR COUNTY (Slice 1D) ─────────────────────────
#
# Cron-driven alerts when an active CAL FIRE incident is in a county that
# contains one of the user's saved locations. Bundles every county-matching
# fire into ONE email per user per tick (like the multi-zone evac). Fires
# again whenever a fire's status / containment-bucket / acres-bucket changes
# (containment crosses 10/20/.../100%, acres grows past the next 100-acre
# bucket, or IsActive flips) — i.e. real "updates" that matter to the user,
# not every tiny acreage tick.
#
# Source: CAL FIRE incidents proxy at /api/calfire/incidents?inactive=false,
# already cached server-side via services.cache.serve_cached. We fetch
# in-process (not via HTTP self-call) to avoid the gunicorn-worker deadlock
# the same way the evac and high-risk channels do.

FIRE_NEAREST_PERIMETERS_ON_MAP = 5   # cap polygon overlays drawn on the map


def _norm_county(name: str) -> str:
    """Normalize a county name: lower, strip 'County', collapse whitespace.
    Lets 'Los Angeles', 'Los Angeles County', and 'LOS ANGELES' all match."""
    s = (name or "").strip().lower()
    if s.endswith(" county"):
        s = s[:-7].strip()
    return " ".join(s.split())


def _fetch_active_fires() -> list:
    """Return the cached list of active CAL FIRE incidents (in-process)."""
    from services.cache import get_cached_data
    from routes.predict import CalFireUnavailable, _compute_calfire
    try:
        cached = get_cached_data("calfire_incidents:v2:false", 300, lambda: _compute_calfire("false"),
                                 db_freshness_seconds=600)
        if isinstance(cached, list):
            return cached
    except CalFireUnavailable:
        # The cache already attempted a live fetch. Skip this alert pass.
        return []
    except Exception as e:
        logger.warning("calfire cache read failed: %s", e)
    # Fallback: live compute. Slower but keeps the cron functional even
    # if the cache hasn't been warmed yet on a fresh deploy.
    try:
        return _compute_calfire("false")
    except Exception as e:
        logger.warning("calfire live compute fallback failed: %s", e)
        return []


def _fetch_nifc_perimeters() -> dict:
    """Return cached NIFC fire-perimeters GeoJSON FeatureCollection so we
    can overlay each fire's real polygon on the static map (instead of
    falling back to an acreage-derived circle).

    Cache key matches the public /api/fire-perimeters endpoint in
    routes/predict.py (`cache_key='fire_perimeters'`). The fire-alert
    cron and the dashboard fire-perimeter overlay both read THIS row —
    same bytes, same polygons, same coordinates the dashboard renders.
    Previously used 'nifc_perimeters' which never existed; every fire
    silently fell back to the synthetic acreage circle, which is what
    the recipient saw in production (commit before 9e2e604).
    """
    from services.cache import get_cached_data
    try:
        from routes.predict import _compute_nifc_perimeters
        cached = get_cached_data("fire_perimeters", 180, _compute_nifc_perimeters,
                                 db_freshness_seconds=900)  # same settings as /api/fire-perimeters
        if cached and isinstance(cached, dict) and "features" in cached:
            return cached
    except Exception as e:
        logger.warning("fire_perimeters cache read failed: %s", e)
    # Fallback: live compute. Keeps the cron functional on a cold deploy.
    try:
        from routes.predict import _compute_nifc_perimeters
        return _compute_nifc_perimeters()
    except Exception as e:
        logger.warning("nifc perimeters live compute fallback failed: %s", e)
        return {"type": "FeatureCollection", "features": []}


_CA_COUNTY_CACHE: list | None = None


def _norm_county_name(name: str) -> str:
    """Identical to _norm_county but kept as a local alias so the
    counties.json loader doesn't depend on the alert pipeline's helper
    (avoids an import-ordering hazard if either gets refactored)."""
    s = (name or "").strip().lower()
    if s.endswith(" county"):
        s = s[:-7].strip()
    return " ".join(s.split())


def _douglas_peucker(points: list, tolerance: float) -> list:
    """Polyline simplification — keep only the points that contribute to
    the actual shape, drop the ones along straight runs. tolerance is
    in degrees (0.001 ≈ 110m at CA latitudes). Inlined so we don't add
    a `shapely` dependency just for this.
    """
    if len(points) < 3:
        return points[:]

    def _perp_distance(p, a, b):
        # Perpendicular distance from point p to line a-b.
        if a == b:
            return ((p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2) ** 0.5
        # Vector projection.
        dx = b[0] - a[0]; dy = b[1] - a[1]
        t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)
        if t < 0: t = 0
        elif t > 1: t = 1
        proj = (a[0] + t * dx, a[1] + t * dy)
        return ((p[0] - proj[0]) ** 2 + (p[1] - proj[1]) ** 2) ** 0.5

    # Iterative DP to avoid Python recursion limits on long rings.
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        max_d = -1.0; max_k = -1
        for k in range(i + 1, j):
            d = _perp_distance(points[k], points[i], points[j])
            if d > max_d:
                max_d = d; max_k = k
        if max_d > tolerance:
            keep[max_k] = True
            stack.append((i, max_k))
            stack.append((max_k, j))
    return [p for p, k in zip(points, keep) if k]


def _load_ca_counties() -> list:
    """Lazy-load + cache CA counties from backend/data/boundaries/counties.json
    at TWO levels of detail — both via Douglas-Peucker simplification on
    the FULL raw boundary, not naive every-Nth-point downsampling. That
    was producing zigzag chunks; DP keeps every real bend and drops only
    collinear/redundant points.

    Returns [{name_norm, name, ring_full, ring_low, bbox}, ...] — one per
    county. For MultiPolygon counties we keep only the longest outer ring
    (mainland). ring_full preserves every meaningful bend; ring_low is
    aggressively simplified for neighbor-context outlines."""
    global _CA_COUNTY_CACHE
    if _CA_COUNTY_CACHE is not None:
        return _CA_COUNTY_CACHE
    out = []
    try:
        import json
        from pathlib import Path
        here = Path(__file__).resolve().parent.parent  # backend/
        d = json.load(open(here / "data" / "boundaries" / "counties.json"))
        # DP tolerance in degrees. ~0.0015° = ~165m at CA latitudes —
        # tight enough that the boundary looks correct on a 600px map.
        # ~0.015° ≈ 1.65km — coarser, fine for the neighbor outlines.
        TOL_FULL = 0.0015
        TOL_LOW  = 0.015
        for f in d.get("features", []):
            p = f.get("properties") or {}
            name = p.get("name") or p.get("NAME") or p.get("County")
            if not name:
                continue
            g = f.get("geometry") or {}
            if g.get("type") == "Polygon":
                poly = g.get("coordinates") or []
            elif g.get("type") == "MultiPolygon":
                polys = g.get("coordinates") or []
                # Mainland = longest outer ring among the sub-polys.
                poly = max(polys, key=lambda pp: len(pp[0]) if pp else 0) if polys else []
            else:
                continue
            if not poly:
                continue
            outer_lonlat = poly[0]
            if len(outer_lonlat) < 4:
                continue
            raw_ring = [(float(lat), float(lon)) for lon, lat in outer_lonlat]
            ring_full = _douglas_peucker(raw_ring, TOL_FULL)
            ring_low  = _douglas_peucker(raw_ring, TOL_LOW)
            # Ensure closed
            if ring_full and ring_full[0] != ring_full[-1]:
                ring_full.append(ring_full[0])
            if ring_low and ring_low[0] != ring_low[-1]:
                ring_low.append(ring_low[0])
            lats = [p[0] for p in ring_full]
            lons = [p[1] for p in ring_full]
            out.append({
                "name_norm": _norm_county_name(name),
                "name": name,
                "ring_full": ring_full,
                "ring_low": ring_low,
                "bbox": (min(lats), min(lons), max(lats), max(lons)),
            })
    except Exception as e:
        logger.warning("CA counties load failed: %s", e)
    _CA_COUNTY_CACHE = out
    return out


def _county_for(name_norm: str) -> dict | None:
    for c in _load_ca_counties():
        if c["name_norm"] == name_norm:
            return c
    return None


def _ca_county_outline_rings(
    near_lat: float | None = None,
    near_lon: float | None = None,
    radius_deg: float = 2.5,
) -> list:
    """LEGACY helper — kept for any callers that still pass radius-based
    nearby-counties context. New code should use _county_for() + neighbor
    bbox checks for tighter control. Returns each county's LOW-detail
    ring (~10 pts) filtered by centroid distance."""
    counties = _load_ca_counties()
    if near_lat is None or near_lon is None:
        return [c["ring_low"] for c in counties]
    out = []
    for c in counties:
        cy = (c["bbox"][0] + c["bbox"][2]) / 2.0
        cx = (c["bbox"][1] + c["bbox"][3]) / 2.0
        if abs(cy - near_lat) <= radius_deg and abs(cx - near_lon) <= radius_deg:
            out.append(c["ring_low"])
    return out


def _fire_match_key(name: str) -> str:
    """Normalized lookup key for matching CAL FIRE incident names to NIFC
    perimeter `poly_IncidentName`.

    CAL FIRE consistently suffixes ' Fire' on incident names
    ('Santa Rosa Island Fire', 'Sandy Fire'), NIFC consistently does
    NOT ('Santa Rosa Island', 'Sandy'). Without stripping the suffix
    NONE of the active CAL FIRE incidents resolved to a NIFC polygon
    in production on 2026-05-27 — the map fell back to the synthetic
    circle for every fire.

    Strip:
      - all non-alphanumerics (case-insensitive)
      - a trailing 'fire' token if present on EITHER side
    Applied symmetrically to both feeds so the names collide.
    """
    from routes.predict import _norm_fire_name
    nm = _norm_fire_name(name)
    if nm.endswith("fire"):
        nm = nm[:-4]
    return nm


def _index_perimeters_by_name(perim_fc: dict) -> dict:
    """{match_key: perimeter_feature} lookup for fast CAL FIRE -> NIFC
    polygon matching. Uses _fire_match_key() symmetrically (see its
    docstring for why the trailing-'fire' suffix has to come off)."""
    idx = {}
    for f in (perim_fc.get("features") or []):
        p = f.get("properties") or {}
        # NIFC uses poly_IncidentName; legacy rows use IncidentName.
        name = p.get("poly_IncidentName") or p.get("IncidentName") or p.get("attr_IncidentName")
        if not name:
            continue
        key = _fire_match_key(name)
        if key and key not in idx:
            idx[key] = f
    return idx


def _matched_perimeter_for(fire: dict, perim_idx: dict):
    """Return the matching NIFC perimeter feature (or None) for a CAL
    FIRE incident, using the suffix-stripped match key."""
    key = _fire_match_key(fire.get("Name", ""))
    return perim_idx.get(key) if key else None


def _fire_bucket(pct, size):
    """Per-fire dedup tuple: (containment_10pct_bucket, acres_100_bucket).
    Buckets so we only re-alert on meaningful change, not every cron tick."""
    try:
        c = int(float(pct or 0) // 10) * 10
    except (TypeError, ValueError):
        c = 0
    try:
        a = int(float(size or 0) // 100) * 100
    except (TypeError, ValueError):
        a = 0
    return c, a


def _fire_per_alert_sig(fire: dict) -> str:
    """Per-fire fingerprint: id + status bucket + containment bucket + acres bucket.
    Two fires with the same fingerprint are 'the same alert state' — no resend."""
    uid = str(fire.get("UniqueId") or fire.get("Name") or "")
    active = bool(fire.get("IsActive", True))
    c_bucket, a_bucket = _fire_bucket(fire.get("PercentContained"), fire.get("AcresBurned"))
    raw = f"fire:{uid}:active={active}:c={c_bucket}:a={a_bucket}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _fire_bundle_sig(fires: list) -> str:
    """Bundle fingerprint = SHA-256 of every fire's per-alert sig sorted.
    If the same exact set of fires in the same state is bundled, dedup."""
    joined = "|".join(sorted(_fire_per_alert_sig(f) for f in fires))
    return hashlib.sha256(f"fire_bundle:{joined}".encode("utf-8")).hexdigest()[:32]


def _fire_bundle_already_alerted(session, user_id, sig: str) -> bool:
    return session.query(AlertActivity).filter(
        AlertActivity.user_id == user_id,
        AlertActivity.delivery_status == "sent",
        AlertActivity.state_signature == sig,
    ).first() is not None


def _fire_closed_marker_sig(fire_id: str) -> str:
    """A separate dedup signature recorded the FIRST time we send a
    bundled email containing a fire at 100% containment. Once present,
    that fire is permanently excluded from future bundles for the same
    user — the recipient gets one final 'fully contained' email then
    silence, even if the upstream feed keeps re-listing the fire."""
    return hashlib.sha256(f"fire_closed:{fire_id}".encode("utf-8")).hexdigest()[:32]


def _fires_already_closed_for_user(session, user_id) -> set:
    """Set of fire UniqueIds we've already sent a 'fully contained'
    closing email about for this user. These are filtered out of every
    future bundle."""
    rows = (
        session.query(AlertActivity.state_signature)
        .filter(
            AlertActivity.user_id == user_id,
            AlertActivity.delivery_status == "sent",
            AlertActivity.reason.like("fire_closed:%"),
        )
        .all()
    )
    return {r[0] for r in rows if r[0]}


def _send_fire_alert_email(
    to_email: str,
    contact_name: str,
    primary_location_name: str,
    primary_lat: float,
    primary_lon: float,
    county_label: str,
    fires: list,
    perim_idx: dict | None = None,
    other_major_fires: list | None = None,
    user_id: int | None = None,
) -> tuple[str | None, str | None]:
    """ONE consolidated email listing every active CAL FIRE incident in a
    county that contains one of the user's saved locations. Map shows
    the user's location pin + a fire-perimeter circle per incident.
    """
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    name = (contact_name or "").strip() or to_email.split("@", 1)[0]

    # Map overlays: prefer the REAL NIFC perimeter polygon for each fire
    # (matched by normalized name). Fall back to an acreage-derived
    # circle ONLY when no perimeter row exists for that fire (very new
    # incidents and out-of-state fires sometimes miss). Status color is
    # picked per-fire: red for active/uncontained, green for 100%
    # contained — same convention the live dashboard uses.
    perim_idx = perim_idx or {}
    zone_overlays = []
    for f in fires[:FIRE_NEAREST_PERIMETERS_ON_MAP]:
        try:
            pct = float(f.get("PercentContained") or 0)
        except (TypeError, ValueError):
            pct = 0
        # Contained fires use the same green styling as the live
        # post-impact shelter color so the recipient instantly reads
        # "fire is over."
        status_str = "ADVISORY" if pct >= 100 else "ORDER"

        # Try real perimeter first.
        perim_feat = _matched_perimeter_for(f, perim_idx)
        if perim_feat:
            rings = _polygon_rings_from_feature(perim_feat)
            if rings:
                zone_overlays.append({"rings": rings, "status": status_str})
                continue

        # Fallback: synthetic circle from acreage.
        lat = f.get("Latitude"); lon = f.get("Longitude")
        if lat is None or lon is None:
            continue
        acres = float(f.get("AcresBurned") or 0)
        radius_m = max(1000.0, min(20000.0, (acres * 4047.0 / 3.14159) ** 0.5))
        try:
            from routes.predict import _circle_polygon
            ring_lonlat = _circle_polygon(float(lat), float(lon), radius_m, n=32)
            ring = [(p[1], p[0]) for p in ring_lonlat]  # lon,lat -> lat,lon
            zone_overlays.append({"rings": [ring], "status": status_str})
        except Exception:
            continue
    # The static-map embed was producing inconsistent renders across
    # the various edge cases — different counties needing different
    # zooms, polygon overlays clipping, pin placement vs auto-frame
    # interactions, etc. Recipient asked to drop it entirely and
    # replace with a CTA button that opens the live dashboard's map
    # where the real interactive fire perimeters render perfectly.
    # zone_overlays is no longer used by this sender; kept on the
    # function signature for parity with evacuation alerts.
    _ = zone_overlays  # explicitly unused now; suppress lint warning

    # Per-fire card
    def _fire_card(f):
        fname = f.get("Name") or "Unnamed fire"
        county = f.get("County") or "—"
        acres = f.get("AcresBurned")
        pct = f.get("PercentContained")
        # Fallback: if CAL FIRE doesn't have containment but the matched
        # NIFC perimeter does, use that. Future-proofs for fires that
        # CAL FIRE drops from its active list while NIFC still tracks.
        if pct is None and perim_idx:
            perim = _matched_perimeter_for(f, perim_idx)
            if perim:
                np = (perim.get("properties") or {}).get("attr_PercentContained")
                if np is not None:
                    try:
                        pct = float(np)
                    except (TypeError, ValueError):
                        pct = None
        updated = (f.get("Updated") or "")[:16].replace("T", " ")
        url = f.get("Url") or "https://firescope.dev"
        active = bool(f.get("IsActive", True))
        banner = "#dc2626" if active and (pct is None or float(pct) < 100) else "#16a34a"
        status_label = "ACTIVE" if active else "INACTIVE"
        if pct is not None:
            try:
                if float(pct) >= 100:
                    status_label = "100% CONTAINED"
            except (TypeError, ValueError):
                pass
        acres_str = f"{int(acres):,} acres" if acres not in (None, 0) else "Size pending"
        pct_str = f"{int(float(pct))}% contained" if pct is not None else "Containment pending"
        return (
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
            f'style="margin:0 0 12px 0;border:1px solid #eeeeee;border-left:4px solid {banner};">'
            '<tr><td style="padding:10px 14px;font-family:Arial,Helvetica,sans-serif;">'
            f'<p style="margin:0;font-size:11px;font-weight:bold;color:{banner};letter-spacing:1px;text-transform:uppercase">{status_label}</p>'
            f'<p style="margin:4px 0 0;font-size:15px;font-weight:bold;color:#222222">'
            f'<a href="{html_escape(url)}" style="color:#222222;text-decoration:none">{html_escape(fname)}</a></p>'
            f'<p style="margin:2px 0 0;font-size:13px;color:#555555">{html_escape(acres_str)} &middot; {html_escape(pct_str)}</p>'
            f'<p style="margin:6px 0 0;font-size:12px;color:#888888">{html_escape(county)} County &middot; updated {html_escape(updated)} UTC</p>'
            '</td></tr></table>'
        )

    # Sort: active first, then by acres descending so the biggest is on top
    fires_sorted = sorted(
        fires,
        key=lambda f: (
            0 if f.get("IsActive", True) else 1,
            -(float(f.get("AcresBurned") or 0)),
        ),
    )
    cards = "".join(_fire_card(f) for f in fires_sorted)

    n = len(fires)
    n_active = sum(1 for f in fires if f.get("IsActive", True))
    # A "fully contained" fire = PercentContained >= 100. We tag the
    # bundle so the email header/subject can lead with the closing
    # message when this is the final alert for that fire.
    def _pct(f):
        try: return float(f.get("PercentContained") or 0)
        except (TypeError, ValueError): return 0
    n_contained = sum(1 for f in fires if _pct(f) >= 100)
    summary_parts = []
    if n_active: summary_parts.append(f"{n_active} active")
    if n_contained: summary_parts.append(f"{n_contained} fully contained")
    if not summary_parts: summary_parts.append(f"{n} fire" + ("s" if n != 1 else ""))
    summary = ", ".join(summary_parts)

    # Special-case copy when EVERY fire in this bundle is fully contained —
    # this is the recipient's final notification before we go silent.
    all_contained = n_contained == n and n > 0
    if all_contained:
        intro_line = (
            f'Good news — '
            f'{"all of " if n > 1 else ""}the wildfire{"s" if n > 1 else ""} we were tracking in '
            f'<strong>{html_escape(county_label)} County</strong> '
            f'{"have" if n > 1 else "has"} reached <strong>100% containment</strong>. '
            f'This is your final update — you will not receive further emails about '
            f'{"these fires" if n > 1 else "this fire"}.'
        )
    elif n > 1:
        intro_line = (
            f'<strong>{n} wildfires</strong> active in '
            f'<strong>{html_escape(county_label)} County</strong>, which contains your saved location '
            f'<strong>{html_escape(primary_location_name)}</strong> ({summary}).'
        )
    else:
        intro_line = (
            f'A wildfire is active in <strong>{html_escape(county_label)} County</strong>, '
            f'which contains your saved location <strong>{html_escape(primary_location_name)}</strong>.'
        )

    body_inner = (
        f'<p style="margin:0 0 12px;font-size:14px;">Hi {html_escape(name)},</p>'
        f'<p style="margin:0 0 14px;font-size:15px;line-height:1.45;">{intro_line}</p>'

        # CTA button — opens the live dashboard where the actual
        # interactive perimeters render cleanly. Bulletproof button
        # pattern: outer <table> for layout + inner <td bgcolor> + <a>
        # so it renders correctly across Gmail, Outlook, and Apple Mail.
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="margin:18px 0 8px 0;">'
        '<tr><td align="center">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0">'
        '<tr><td align="center" bgcolor="#dc2626" '
        'style="background-color:#dc2626;border-radius:6px;">'
        '<a href="https://firescope.dev" '
        'style="display:inline-block;padding:12px 26px;font-family:Arial,Helvetica,sans-serif;'
        'font-size:14px;font-weight:bold;color:#ffffff;text-decoration:none;border-radius:6px;">'
        'View updated fire perimeters on map &rarr;'
        '</a>'
        '</td></tr></table>'
        '</td></tr>'
        '<tr><td align="center" style="padding:8px 0 0 0;font-size:11px;color:#888888;'
        'font-family:Arial,Helvetica,sans-serif">'
        'Opens the live FireScope dashboard with the real-time fire perimeter overlay.'
        '</td></tr>'
        '</table>'

        '<p style="margin:8px 0 8px;font-size:13px;font-weight:bold;color:#555555;font-family:Arial,Helvetica,sans-serif">Active fires in your county</p>'
        f'{cards}'

        # "Other major fires elsewhere in CA" section — listed for
        # situational awareness when significant fires are active in
        # counties that DON'T contain any of the user's saved locations.
        # Explicitly labeled "Not near your saved locations" so the
        # reader isn't misled into thinking these are local.
        + (
            (
                '<p style="margin:24px 0 6px;font-size:13px;font-weight:bold;color:#555555;font-family:Arial,Helvetica,sans-serif;border-top:1px solid #eeeeee;padding-top:14px;">'
                'Other major active fires in California'
                '</p>'
                '<p style="margin:0 0 10px;font-size:12px;color:#888888;font-family:Arial,Helvetica,sans-serif;font-style:italic">'
                f'Not near your saved locations &mdash; included so you have full statewide context.'
                '</p>'
                + "".join(
                    '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
                    'style="margin:0 0 8px 0;border:1px solid #eeeeee;border-left:3px solid #888888;">'
                    '<tr><td style="padding:8px 12px;font-family:Arial,Helvetica,sans-serif;">'
                    f'<p style="margin:0;font-size:11px;font-weight:bold;color:#888888;letter-spacing:1px;text-transform:uppercase">NOT NEAR YOU &middot; {html_escape(of.get("County","Unknown") or "Unknown")} County</p>'
                    f'<p style="margin:3px 0 0;font-size:14px;font-weight:bold;color:#222222"><a href="{html_escape(of.get("Url") or "https://firescope.dev")}" style="color:#222222;text-decoration:none">{html_escape(of.get("Name") or "Unnamed fire")}</a></p>'
                    f'<p style="margin:2px 0 0;font-size:12px;color:#555555">{int(float(of.get("AcresBurned") or 0)):,} acres &middot; {int(float(of.get("PercentContained") or 0))}% contained</p>'
                    '</td></tr></table>'
                    for of in (other_major_fires or [])
                )
            )
            if (other_major_fires or []) else ''
        )
        +
        '<p style="margin:18px 0 0;font-size:12px;color:#888888;line-height:1.4;font-family:Arial,Helvetica,sans-serif">'
        "You'll get an update email when containment, status, or size meaningfully changes "
        "(every 10 percent containment, new 100-acre bracket, or status flip)."
        '</p>'
    )

    # Header: green + closing label when every fire is contained,
    # red + count when there are still active fires.
    if all_contained:
        header_bg = "#16a34a"
        header_label = (
            "FIRE FULLY CONTAINED" if n == 1
            else f"ALL {n} FIRES FULLY CONTAINED"
        )
    else:
        header_bg = "#dc2626"
        header_label = f"{n} FIRE{'S' if n != 1 else ''} IN YOUR COUNTY"

    html = _email_shell(
        header_bg=header_bg,
        header_label=header_label,
        header_title=f"{html_escape(county_label)} County",
        header_subtitle=summary,
        body_inner_html=body_inner,
        footer_text="Manage the Wildfires-in-your-county channel at firescope.dev &rarr; Alerts.",
        unsubscribe_html=(_unsubscribe_footer_html(user_id, "fire_alerts") if user_id else ""),
    )

    text_lines = [f"{n} active wildfire(s) in {county_label} County containing your saved location {primary_location_name}.", ""]
    for f in fires_sorted:
        nm = f.get("Name", "Unnamed")
        ac = f.get("AcresBurned"); pc = f.get("PercentContained")
        text_lines.append(f"  - {nm}: {int(ac) if ac else '?'} acres, {int(float(pc)) if pc is not None else '?'}% contained")
    text_lines.append("")
    text_lines.append("Live map: https://firescope.dev")
    text = "\n".join(text_lines)

    primary_fire_name = fires_sorted[0].get("Name", "your area") if fires_sorted else "your area"
    if all_contained:
        subject = (
            f"FireScope: {primary_fire_name} 100% contained — final update"
            if n == 1 else
            f"FireScope: All {n} fires in {county_label} County fully contained — final update"
        )
    elif n > 1:
        subject = f"FireScope: {n} active fires in {county_label} County ({primary_fire_name})"
    else:
        subject = f"FireScope: {primary_fire_name} active in {county_label} County"

    try:
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [to_email],
            "subject": subject,
            "html": html,
            "text": text,
            "headers": {**_anti_gmail_trim_headers(), **(_unsubscribe_headers(user_id, "fire_alerts") if user_id else {})},
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("resend send (fire alert) failed: %s", e)
        return None, str(e)


@internal_alerts_bp.route("/internal/alerts/fires", methods=["POST"])
def run_fire_alerts():
    """Cron-driven wildfires-in-your-county alerts. Bundles every active
    CAL FIRE incident in any county containing a user's saved location
    into one email per user per tick, with change-driven dedup."""
    ok, err = _require_internal_token()
    if not ok:
        return jsonify({"error": err}), 401

    session = db.session
    fires = _fetch_active_fires()
    # Pre-fetch + index NIFC perimeters once per cron tick so every user
    # in the loop reuses the same index instead of paying for it N times.
    perim_idx = _index_perimeters_by_name(_fetch_nifc_perimeters())
    scanned = 0
    sent = 0
    skipped_dedup = 0
    skipped_no_overlap = 0
    skipped_closed = 0
    errors = 0
    sent_ids = []

    if not fires:
        return jsonify({
            "scanned_users": 0,
            "active_fires": 0,
            "sent": 0,
            "skipped_dedup": 0,
            "skipped_no_overlap": 0,
            "skipped_closed": 0,
            "errors": 0,
            "sent_message_ids": [],
        })

    # Index fires by normalized county for O(1) per-user lookup.
    fires_by_county = {}
    for f in fires:
        county = _norm_county(f.get("County", ""))
        if not county:
            continue
        fires_by_county.setdefault(county, []).append(f)

    q = (
        session.query(NotificationPreference, User)
        .join(User, User.id == NotificationPreference.user_id)
        .filter(
            NotificationPreference.opted_in == True,
            NotificationPreference.email_enabled == True,
            NotificationPreference.fire_alerts_enabled == True,
            NotificationPreference.unsubscribed_at.is_(None),
        )
    )
    now = datetime.utcnow()

    for pref, user in q.all():
        scanned += 1
        if pref.paused_until and pref.paused_until > now:
            continue
        locs = session.query(UserLocation).filter(UserLocation.user_id == user.id).all()
        if not locs:
            skipped_no_overlap += 1
            continue

        # Resolve each saved location's county once. Drop duplicates.
        user_counties = {}  # county_norm -> (location, county_display_name)
        for loc in locs:
            try:
                z = resolve_all(loc.lat, loc.lon).get("county")
            except Exception:
                continue
            if not z:
                continue
            cnorm = _norm_county(z.get("name", ""))
            if cnorm and cnorm not in user_counties:
                user_counties[cnorm] = (loc, z["name"])

        # PER-COUNTY BUNDLING. One email per county containing fires —
        # never mix counties in a single email (recipient saw
        # 'Riverside County' subject with a Santa-Barbara fire in the
        # body and asked for the split). Dedup signature is per-county-
        # per-fire-bundle so each county's email fires independently
        # when ITS fire state changes.
        closed_sigs = _fires_already_closed_for_user(session, user.id)
        any_county_had_fires = False
        any_county_sent = False
        any_county_skipped_closed = False

        # Pre-compute the "other major fires" list once per user — every
        # county's email shares the same context section. Major = active
        # + >= 5000 acres, in a county the user does NOT have saved.
        OTHER_MAJOR_ACRES_THRESHOLD = 5000
        other_major_fires = [
            f for f in fires
            if _norm_county(f.get("County", "")) not in user_counties
            and f.get("IsActive", True)
            and (float(f.get("AcresBurned") or 0) >= OTHER_MAJOR_ACRES_THRESHOLD)
        ]
        # Cap so a big-fire-day doesn't blow up the email body.
        other_major_fires = other_major_fires[:5]

        for cnorm, (loc, display_name) in user_counties.items():
            county_fires = fires_by_county.get(cnorm, [])
            if not county_fires:
                continue
            any_county_had_fires = True

            # Drop fires we've already closed out (one final "fully
            # contained" email then silence).
            county_fires = [
                f for f in county_fires
                if _fire_closed_marker_sig(str(f.get("UniqueId") or f.get("Name") or "")) not in closed_sigs
            ]
            if not county_fires:
                any_county_skipped_closed = True
                continue

            # Per-county bundle signature — include county in the input
            # so the same fire ID in a different county (rare but
            # possible across the state) wouldn't collide.
            bundle_sig = hashlib.sha256(
                f"county:{cnorm}|{_fire_bundle_sig(county_fires)}".encode("utf-8")
            ).hexdigest()[:32]
            if _fire_bundle_already_alerted(session, user.id, bundle_sig):
                skipped_dedup += 1
                continue

            to_email = (pref.contact_email or user.email or "").strip()
            if not to_email:
                errors += 1
                continue

            msg_id, send_err = _send_fire_alert_email(
                to_email=to_email,
                contact_name=getattr(user, "name", None) or "",
                primary_location_name=loc.name,
                primary_lat=loc.lat,
                primary_lon=loc.lon,
                county_label=display_name,
                fires=county_fires,
                perim_idx=perim_idx,
                other_major_fires=other_major_fires,
                user_id=user.id,
            )
            status = "sent" if msg_id else "failed"
            session.add(AlertActivity(
                user_id=user.id,
                risk_level=90 if any(f.get("IsActive", True) for f in county_fires) else 60,
                delivery_status=status,
                reason=(f"fire_alert:{display_name}:{len(county_fires)}fires"
                        if msg_id else f"fire_alert_err:{(send_err or '')[:24]}"),
                state_signature=bundle_sig,
            ))
            if msg_id:
                sent += 1
                sent_ids.append(msg_id)
                any_county_sent = True
                # Record closing markers for fully-contained fires in
                # this county's bundle.
                for f in county_fires:
                    try:
                        pct = float(f.get("PercentContained") or 0)
                    except (TypeError, ValueError):
                        pct = 0
                    if pct >= 100:
                        fid = str(f.get("UniqueId") or f.get("Name") or "")
                        if fid:
                            session.add(AlertActivity(
                                user_id=user.id,
                                risk_level=10,
                                delivery_status="sent",
                                reason=f"fire_closed:{fid[:24]}",
                                state_signature=_fire_closed_marker_sig(fid),
                            ))
            else:
                errors += 1

        if not any_county_had_fires:
            skipped_no_overlap += 1
        elif not any_county_sent and any_county_skipped_closed:
            # Every matching county had only already-closed fires.
            skipped_closed += 1

    try:
        session.commit()
    except Exception:
        session.rollback()

    return jsonify({
        "scanned_users": scanned,
        "active_fires": len(fires),
        "sent": sent,
        "skipped_dedup": skipped_dedup,
        "skipped_no_overlap": skipped_no_overlap,
        "skipped_closed": skipped_closed,
        "errors": errors,
        "sent_message_ids": sent_ids,
    })


LOG_SIG_MAX_SKEW_S = 120


def log_signature(key: str, ts: int) -> str:
    """HMAC-SHA256 over a fixed label and a unix timestamp. Keyed by a secret the server and
    the owner's machine already share (FIRMS_MAP_KEY), so no new credential is provisioned;
    the key never travels, and a captured signature expires after LOG_SIG_MAX_SKEW_S."""
    import hmac
    return hmac.new(key.encode(), f"firescope-failure-log-v1|{ts}".encode(), hashlib.sha256).hexdigest()


def _log_request_ok() -> bool:
    import hmac
    import time as _t
    cron = os.getenv("INTERNAL_CRON_TOKEN", "")
    if cron and hmac.compare_digest(request.headers.get("X-Internal-Token", ""), cron):
        return True
    key = os.getenv("FIRMS_MAP_KEY", "")
    try:
        ts = int(request.headers.get("X-Log-Ts", ""))
    except ValueError:
        return False
    if not key or abs(_t.time() - ts) > LOG_SIG_MAX_SKEW_S:
        return False
    return hmac.compare_digest(request.headers.get("X-Log-Sig", ""), log_signature(key, ts))


@internal_alerts_bp.route("/internal/failure-log", methods=["GET"])
def failure_log():
    """Every logged failure/fallback since ?since=ISO-8601 (default: last 24 h), oldest first.
    The same records the hourly email digest sends, kept 30 days (services/failure_digest)."""
    from models import FailureLog
    if not _log_request_ok():
        # 404, not 401: an unauthenticated caller cannot tell this endpoint exists
        return jsonify({"error": "not found"}), 404
    try:
        since = datetime.fromisoformat(request.args.get("since", "").replace("Z", "+00:00"))
    except ValueError:
        since = datetime.now(timezone.utc) - timedelta(hours=24)
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    rows = (FailureLog.query.filter(FailureLog.at > since).order_by(FailureLog.at.asc()).limit(5000).all())
    resp = jsonify({"since": since.isoformat(), "count": len(rows), "items": [
        {"at": r.at.isoformat() if r.at else None, "level": r.level, "logger": r.logger,
         "pattern": r.pattern, "count": r.count, "sample": r.sample} for r in rows]})
    resp.headers["Cache-Control"] = "no-store"
    return resp
