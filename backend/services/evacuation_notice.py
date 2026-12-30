"""Interpret California evacuation notices once for delivery and deduplication."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
# Cal OES supplies EDIT_DATE, not an effective date. Only recognize explicit
# start clauses, never publication dates or a bare time elsewhere in NOTES.
_DAY = (r"(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?"
        r"(?:\d{1,2}/\d{1,2}(?:/\d{4})?|[a-z]{3,9}\.?\s+\d{1,2}"
        r"(?:st|nd|rd|th)?(?:,?\s+\d{4})?)")
_TIME = r"\d{1,2}(?::\d{2})?\s*[ap]m\b"
_BOUND = re.compile(
    rf"\b(starting|beginning|from|through|until)\s+"
    rf"(?:({_DAY}),?\s+(?:at\s+)?({_TIME})|({_TIME})\s+({_DAY})(?![\w/]))", re.I)


def _boundary(match, anchor):
    _, day, clock, first, last = match.groups()
    date = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", day or last, flags=re.I)
    date = re.sub(r"^[a-z]+day,?\s+", "", date, flags=re.I)
    date = date.replace(",", "").replace(".", "").replace("/", " ").split()
    month, number, *year = date
    month = int(month) if month.isdigit() else datetime.strptime(month[:3], "%b").month
    clock = (clock or first).replace(" ", "")
    t = datetime.strptime(clock, "%I:%M%p" if ":" in clock else "%I%p")
    # Resolve Dec/Jan using the edit year and proximity, never the machine clock.
    years = [int(year[0])] if year else range(anchor.year - 1, anchor.year + 2)
    candidates = [datetime(y, month, int(number), t.hour, t.minute, tzinfo=PACIFIC) for y in years]
    value = min(candidates, key=lambda d: abs(d - anchor))
    weekday = re.match(r"([a-z]+day)\b", day or last, re.I)
    if weekday and weekday[1].lower() != value.strftime("%A").lower():
        raise ValueError("weekday mismatch")
    if value.utcoffset() != value.replace(fold=1).utcoffset():
        raise ValueError("ambiguous or nonexistent local hour")
    return value


def timing(props, now):
    unknown = ("unknown", "timing unconfirmed")
    notes = " ".join(str(props.get("NOTES") or "").split())
    bounds = list(_BOUND.finditer(notes))
    if not bounds or len(bounds) > 2 or bounds[0][1].lower() in ("until", "through"):
        return unknown
    if len(bounds) == 2 and bounds[1][1].lower() not in ("until", "through"):
        return unknown
    # A weather forecast, conflicting timezone or unparsed end must never
    # turn an order into an immediate instruction.
    prefix = notes[:bounds[0].start()].strip()
    kinds = re.findall(r"\bevacuation (warning|order)\b", prefix.lower())
    if kinds and str(props.get("STATUS") or "").strip().lower() not in (kinds[-1], "evacuation " + kinds[-1]):
        return unknown
    if prefix and not re.search(
        r"(?:evacuation (?:warning|order)(?: for (?:this zone|possible debris flows|"
        r"[^.]{1,60}burn scar area|the [^.]{1,50}fire area))?(?: in effect)?|"
        r"issued [^.]{1,40},|in effect)$", prefix, re.I
    ):
        return unknown
    if any(re.match(r"\s*(?:[ECM][DS]?T|UTC|GMT)\b", notes[b.end():], re.I) for b in bounds):
        return unknown
    if re.search(r"\b(?:until|through|ends?|expires?)\b", notes[bounds[-1].end():], re.I):
        return unknown
    try:
        edit = props.get("EDIT_DATE")
        anchor = datetime.fromtimestamp(edit / 1000, PACIFIC) if edit else now.astimezone(PACIFIC)
        start = _boundary(bounds[0], anchor)
        end = _boundary(bounds[1], start) if len(bounds) == 2 else None
        if abs(start - anchor) > timedelta(days=31) or (end and end <= start):
            return unknown
    except (ValueError, TypeError, OverflowError, OSError):
        return unknown
    fmt = "%b %-d, %Y %-I:%M %p %Z"
    if end and now >= end:
        return "ended", "listed period ended " + end.strftime(fmt)
    future = now < start
    label = ("starts " if future else "reported in effect since ") + start.strftime(fmt)
    if end:
        label += " until " + end.strftime(fmt)
    return ("future" if future else "current"), label


def notice(props, match, location, now):
    status = str(props.get("STATUS") or "").strip().lower()
    severity = {"evacuation order": "order", "order": "order",
                "evacuation warning": "warning", "warning": "warning"}.get(status, "notice")
    phase, when = timing(props, now)
    scope = "saved location inside" if match == "polygon" else "county only"
    zone = str(props.get("ZONE_NAME") or props.get("ZONE_ID") or "Unnamed zone")
    county = str(props.get("COUNTY") or "").title()
    detail = f"{zone} — {scope} ({location})"
    if county:
        detail += f" — {county} County"
    if severity == "notice" and status:
        detail += f" — {status}"
    priority = (match != "polygon", phase in ("future", "ended"), severity != "order",
                phase != "current", when, zone)
    return dict(severity=severity, phase=phase, when=when, scope=scope,
                detail=detail, priority=priority)


def summary(hits):
    groups = {}
    for hit in hits:
        key = hit["severity"], hit["scope"], hit["when"]
        groups[key] = groups.get(key, 0) + 1
    return " | ".join(f"{n} {kind}{'s' if n != 1 else ''} — {scope} — {when}"
                      for (kind, scope, when), n in groups.items())


def guidance(hits):
    orders = [h for h in hits if h["match"] == "polygon" and h["severity"] == "order"]
    if any(h["phase"] == "current" for h in orders):
        action = "LEAVE NOW if you are in the listed current evacuation order zone."
    elif any(h["phase"] == "unknown" for h in orders):
        action = "Order reported for a saved location. Check immediately and leave immediately if it applies to you."
    elif any(h["match"] == "polygon" for h in hits):
        action = "Check the listed zones and times now. Be ready to evacuate."
    else:
        action = "County information only. No saved location matched a listed zone polygon."
    return action + " Follow local authorities and check your official zone."
