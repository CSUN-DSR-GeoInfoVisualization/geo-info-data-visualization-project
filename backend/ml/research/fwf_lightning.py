"""NWS Fire Weather Planning Forecast (FWF) parser for the dev.41 lightning test (registry D.aj, owner 2026-12-06).

An FWF has one block per fire-weather zone group: a UGC line (e.g. CAZ264>266-268-070100-), the issuance line
("102 PM PST Sun Dec 6 2026"), then periods (.TODAY..., .TONIGHT..., .MONDAY...) with "* Field....value" lines.
Lightning fields seen: "Chance of thunder/lightning ... N percent" (current offices), "LAL ... N" (Lightning Activity
Level 1-6, older products), and "CWR ... N percent" (chance of wetting rain). Older tabular layouts are added after the
archived files are read (rules fixed before any row is scored).

Also "dry thunder(storms)" / "dry lightning" written anywhere in a period -> dry_text = 1.

parse(text) -> list of {zone, issued (local naive datetime), date, period, and one of thunder, lal, cwr, dry_text}
"""
import datetime as dt
import re

UGC = re.compile(r"^([A-Z]{2}Z\d{3}[0-9A-Z>\-\s]*?)-\d{6}-\s*$")
ISSUED = re.compile(r"^(\d{3,4}) (AM|PM) ([A-Z]{3}) \w{3} (\w{3}) (\d{1,2}) (\d{4})\s*$")
PERIOD = re.compile(r"^\.([A-Z][A-Z ]*?)\.\.\.")
NUM = re.compile(r"(\d+)")
DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
MONTHS = {m: i + 1 for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}


def zones(ugc):
    """'CAZ264>266-268' -> ['CAZ264', 'CAZ265', 'CAZ266', 'CAZ268']"""
    out, st = [], None
    for tok in ugc.replace(" ", "").split("-"):
        m = re.match(r"^([A-Z]{2}Z)?(\d{3})(?:>(\d{3}))?$", tok)
        if not m:
            continue
        st = m.group(1) or st
        a, b = int(m.group(2)), int(m.group(3) or m.group(2))
        out += [f"{st}{n:03d}" for n in range(a, b + 1)]
    return out


def period_date(name, issued):
    """Calendar date a named period refers to, from the issuance time."""
    d = issued.date()
    if name.startswith(("TODAY", "THIS AFTERNOON", "THIS MORNING", "REST OF TODAY", "TONIGHT", "THIS EVENING")):
        return d
    for i, day in enumerate(DAYS):
        if name.startswith(day):  # next date with that weekday (a product says TODAY for its own day)
            return d + dt.timedelta(days=(i - d.weekday()) % 7)
    return None


def _val(line):
    m = NUM.findall(line.split("...")[-1] if "..." in line else line)
    return float(m[0]) if m else None


def _lal(line):
    """Highest Lightning Activity Level (1-6) on the line: '2 increasing to 4 in the afternoon' -> 4. Clock times
    (1100 PDT) and rain amounts (0.25 IN) are not levels; text from a CWR field on the same line is dropped."""
    rest = line.split("LAL", 1)[1].split("CWR")[0]
    v = [int(x) for x in re.findall(r"(?<!\d)(?<!\d\.)([1-6])(?!\d|\.\d)", rest)]
    return float(max(v)) if v else None


def parse(text):
    recs, z, issued, period = [], [], None, None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if re.match(r"^[A-Z]{2}Z\d{3}", ln):  # UGC may wrap over lines until the -DDHHMM- end
            buf = ln
            while not re.search(r"-\d{6}-\s*$", buf) and i + 1 < len(lines) and re.match(r"^[0-9A-Z>\-]+", lines[i + 1]):
                i += 1
                buf += lines[i].strip()
            m = UGC.match(buf)
            z, issued, period = (zones(m.group(1)) if m else []), None, None
        elif ISSUED.match(ln) and z:
            hh, ap, _, mon, day, yr = ISSUED.match(ln).groups()
            h, mi = int(hh[:-2]) % 12 + (12 if ap == "PM" else 0), int(hh[-2:])
            issued = dt.datetime(int(yr), MONTHS[mon.upper()], int(day), h, mi)
        elif PERIOD.match(ln) and issued:
            period = PERIOD.match(ln).group(1).strip()
        elif period and issued and z:
            low = ln.lower()
            key = ("thunder" if ("chance of thunder" in low or "chance of lightning" in low) else
                   "lal" if re.search(r"\bLAL\b", ln) else "cwr" if re.search(r"\bCWR\b", ln) else None)
            if re.search(r"dry (thunder|lightning)", low):  # forecaster's own words; may sit in wrapped Sky/Weather text
                d = period_date(period, issued)
                if d is not None:
                    for zz in z:
                        recs.append({"zone": zz, "issued": issued, "date": d, "period": period, "dry_text": 1.0})
            if key:
                v = _lal(ln) if key == "lal" else _val(ln)
                d = period_date(period, issued)
                if v is not None and d is not None:
                    for zz in z:
                        recs.append({"zone": zz, "issued": issued, "date": d, "period": period, key: v})
        if ln.startswith("$$"):
            z, issued, period = [], None, None
        i += 1
    return recs


def morning(recs):
    """{(zone, date): {field: max value}} from the LATEST product issued before 06:00 local on that date (earlier days'
    products included: the previous afternoon's issuance counts when no morning one exists)."""
    best = {}
    for r in recs:
        if r["issued"] >= dt.datetime.combine(r["date"], dt.time(6)):
            continue
        k = (r["zone"], r["date"])
        if k not in best or r["issued"] > best[k][0]:
            best[k] = (r["issued"], {})
        if r["issued"] == best[k][0]:
            f = [x for x in ("thunder", "lal", "cwr", "dry_text") if x in r][0]
            best[k][1][f] = max(best[k][1].get(f, r[f]), r[f])
    return {k: v for k, (_, v) in best.items()}


def tile_zones(rfw_dir):
    """{tile: set of fire-weather zones} from the Red Flag tile files (zones the tile was warned under)."""
    import glob
    import json
    import os
    return {os.path.basename(f)[:-5]: {e["ugc"] for e in json.load(open(f))}
            for f in glob.glob(os.path.join(rfw_dir, "*.json")) if not os.path.basename(f).startswith("_")}  # skip state files


if __name__ == "__main__":  # self-check: python -m ml.research.fwf_lightning
    t = ("CAZ264>266-061500-\nMendocino-\n330 AM PDT Sun Aug 16 2020\n\n.TODAY...\n* Sky/Weather...Isolated dry thunderstorms.\n"
         "* LAL...6.\n* Chance of thunder...30 percent.\n* CWR...0 percent.\n\n.MONDAY...\n* Chance of lightning...20 percent.\n$$\n"
         "CAZ264-062300-\nMendocino-\n300 PM PDT Sun Aug 16 2020\n\n.MONDAY...\n* LAL...3.\n$$\n")
    m = morning(parse(t))
    d16, d17 = dt.date(2020, 8, 16), dt.date(2020, 8, 17)
    assert m[("CAZ265", d16)] == {"dry_text": 1.0, "lal": 6.0, "thunder": 30.0, "cwr": 0.0}, m[("CAZ265", d16)]
    assert m[("CAZ264", d17)] == {"lal": 3.0}  # the later (15:00) issuance wins for Monday
    assert m[("CAZ265", d17)] == {"thunder": 20.0}
    assert _lal("* LAL....2 increasing to 4 in the afternoon. ") == 4.0
    assert _lal("LAL.............1 until 1100 PDT...then 3.") == 3.0
    assert _lal("LAL..2. CWR (>0.25 IN)......10 percent. ") == 2.0
    assert _lal("* LAL....................1. ") == 1.0
    assert zones("CAZ264>266-268") == ["CAZ264", "CAZ265", "CAZ266", "CAZ268"]
    print("fwf_lightning self-check ok")


def build(fwf_dir, out):
    """{'ZONE|YYYY-MM-DD': lal_max} over every raw FWF file (registry D.aj), written once as JSON."""
    import glob
    import json
    tab = {}
    for f in sorted(glob.glob(f"{fwf_dir}/FWF*_*.txt")):
        for (z, d), v in morning(parse(open(f, errors="replace").read())).items():
            if "lal" in v:
                k = f"{z}|{d}"
                tab[k] = max(tab.get(k, 0.0), v["lal"])  # a zone on two offices' products: the higher level
    json.dump(tab, open(out, "w"))
    return tab
