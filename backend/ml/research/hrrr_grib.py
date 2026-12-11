"""HRRR 06Z morning forecasts from the GRIB2 archive (registry D.ap), for fire days before the Zarr archive (2018-07-14).

Source: NOAA HRRR on AWS open data (noaa-hrrr-bdp-pds, GRIB2 from 2014-07-30), no key, not IEM. Only the needed fields
are fetched with byte ranges from the .idx files. Old runs are shorter (06Z: 15 h to 2016, 18 h in 2017), so fire-day
hours after the last lead stay blank (morning_eval skips them: the old window can only be harder for FireScope).
No 2 m RH in old files: RH from 2 m temperature and dewpoint (Magnus). Decoder: GRIB2 data template 5.3 (complex packing
with spatial differencing), the only packing these fields use; checked against the Zarr archive (`check`).
Output: the same {cell: {local hour: (gust, speed, dir_from, rh, t_c)}} as ml.research.hrrr_morning.run, so its build() writes
the same files. Written to a SEPARATE cache (morning_cache_h06g) so the frozen 2018-20 H06b window is unchanged.
  PYTHONPATH=. python -m ml.research.hrrr_grib check          # decoder vs Zarr, 2018-08-01 06Z
  PYTHONPATH=. python -m ml.research.hrrr_grib build --start 2015-01-01 --end 2017-12-31
"""
import datetime as dt
import math
import struct
import sys

import numpy as np

from ml.research import hrrr_morning as H

GRIB = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{d}/conus/hrrr.t06z.wrfsfcf{f:02d}.grib2"
FIELDS = {"gust": ":GUST:surface:", "u": ":UGRD:10 m above ground:", "v": ":VGRD:10 m above ground:",
          "t": ":TMP:2 m above ground:", "dpt": ":DPT:2 m above ground:"}
NY, NX = 1059, 1799


def _sm(b):  # sign-magnitude integer (GRIB2 convention for signed octets)
    v = int.from_bytes(b, "big")
    top = 1 << (8 * len(b) - 1)
    return -(v & (top - 1)) if v & top else v


def _bits(buf, off, w):
    """Unsigned integers of bit widths w (array, <= 32) starting at bit offsets off (array) in buf."""
    a = np.frombuffer(buf + b"\0" * 8, np.uint8)
    b = (off // 8).astype(np.int64)
    word = np.zeros(len(off), np.uint64)
    for k in range(5):
        word = (word << np.uint64(8)) | a[b + k].astype(np.uint64)
    sh = (np.uint64(40) - (off % 8).astype(np.uint64) - w.astype(np.uint64))
    return ((word >> sh) & ((np.uint64(1) << w.astype(np.uint64)) - np.uint64(1))).astype(np.int64)


def _packed(buf, pos, n, w):
    """n values of one width w from bit position pos; returns (values, next byte-aligned bit position)."""
    v = _bits(buf, pos + np.arange(n, dtype=np.int64) * w, np.full(n, w)) if w else np.zeros(n, np.int64)
    end = pos + n * w
    return v, (end + 7) // 8 * 8


def decode(msg):
    """Values (NY, NX) of one GRIB2 message packed with data template 5.3, no bitmap."""
    i, sec = 16, {}
    while i < len(msg) - 4 and msg[i:i + 4] != b"7777":
        L = int.from_bytes(msg[i:i + 4], "big")
        sec[msg[i + 4]] = msg[i:i + L]
        i += L
    s5, s6, s7 = sec[5], sec[6], sec[7]
    assert int.from_bytes(s5[9:11], "big") == 3 and s6[5] == 255, "only template 5.3 without bitmap"
    n = int.from_bytes(s5[5:9], "big")
    R = struct.unpack(">f", s5[11:15])[0]
    E, D = _sm(s5[15:17]), _sm(s5[17:19])
    nb, ng = s5[19], int.from_bytes(s5[31:35], "big")
    wref, wbits = s5[35], s5[36]
    lref, linc, llast, lbits = int.from_bytes(s5[37:41], "big"), s5[41], int.from_bytes(s5[42:46], "big"), s5[46]
    order, nod = s5[47], s5[48]
    assert s5[22] == 0, "missing-value management not supported"
    d = s7[5:]
    ivals = [_sm(d[k * nod:(k + 1) * nod]) for k in range(order)]
    minsd = _sm(d[order * nod:(order + 1) * nod])
    pos = (order + 1) * nod * 8
    gref, pos = _packed(d, pos, ng, nb)
    gw, pos = _packed(d, pos, ng, wbits)
    gl, pos = _packed(d, pos, ng, lbits)
    gw, gl = gw + wref, lref + gl * linc
    gl[-1] = llast
    assert gl.sum() == n, (gl.sum(), n)
    w = np.repeat(gw, gl)
    off = pos + np.concatenate([[0], np.cumsum(w)[:-1]])
    x = _bits(d, off, w) + np.repeat(gref, gl)
    x[order:] += minsd
    x[:order] = ivals
    if order == 1:
        v = np.cumsum(x)
    else:  # order 2: x[k] = v[k] - 2 v[k-1] + v[k-2]
        dlt = np.concatenate([[x[0]], np.cumsum(np.concatenate([[x[1] - x[0]], x[2:]]))])
        v = np.cumsum(dlt)
    return ((R + v * 2.0 ** E) / 10.0 ** D).reshape(NY, NX)


def _ranges(idx):
    lines = idx.decode().strip().split("\n")
    out = {}
    for k, ln in enumerate(lines):
        for name, pat in FIELDS.items():
            if pat in ln and ("fcst" in ln or "anl" in ln):
                a = int(ln.split(":")[1])
                b = int(lines[k + 1].split(":")[1]) - 1 if k + 1 < len(lines) else ""
                out[name] = (a, b)
    return out


def _rh(t_c, td_c):
    es = lambda x: math.exp(17.625 * x / (243.04 + x))  # noqa: E731
    return max(0.0, min(100.0, 100.0 * es(td_c) / es(t_c)))


def run(day, cells, vars=None):
    """ml.research.hrrr_morning.run's output from the GRIB2 archive; None if the run is missing."""
    pos = {c: H.ij(*c) for c in cells}
    t0 = dt.datetime.combine(day, dt.time(6), dt.timezone.utc)
    out, got = {c: {} for c in cells}, 0
    for f in range(1, 26):
        url = GRIB.format(d=day.strftime("%Y%m%d"), f=f)
        idx = H._get(url + ".idx")
        if idx is None:
            continue  # beyond this run's last lead (15 h to 2016, 18 h in 2017)
        rg = _ranges(idx)
        if set(rg) != set(FIELDS):
            continue
        g = {}
        for k, (a, b) in rg.items():
            for tries in range(4):  # AWS read timeouts happen (2026-12-07 18:20 crash); then the lead stays blank
                try:
                    r = H.S.get(url, headers={"Range": f"bytes={a}-{b}"}, timeout=120)
                    r.raise_for_status()
                    g[k] = decode(r.content)
                    break
                except H.requests.RequestException:
                    pass
        if set(g) != set(FIELDS):
            continue
        got += 1
        when = (t0 + dt.timedelta(hours=f)).astimezone(H.LA).strftime("%Y-%m-%dT%H:00")
        for c, (i, j) in pos.items():
            a = math.radians(H.CONE * (c[1] + 97.5))
            u, v = g["u"][i, j], g["v"][i, j]
            ue, ve = math.cos(a) * u + math.sin(a) * v, -math.sin(a) * u + math.cos(a) * v
            tc, td = g["t"][i, j] - 273.15, g["dpt"][i, j] - 273.15
            out[c][when] = (round(float(g["gust"][i, j]), 2), round(math.hypot(ue, ve), 2),
                            round(math.degrees(math.atan2(-ue, -ve)) % 360, 2), round(_rh(tc, td), 2), round(tc, 2))
    return out if got else None


def check():
    """Decoder vs the Zarr archive at the same run and cells: gust, wind, temperature must match; daily minimum RH (what morning_eval
    uses) within 3 points. Measured 2026-12-07: 8 cell-days in Aug and Oct 2018, daily-min RH within 2.1 (mean -0.4)."""
    day, cells = dt.date(2018, 8, 1), [(38.5, -122.5), (34.25, -118.25), (40.75, -121.0)]
    z, g = H.run(day, cells), run(day, cells)
    worst = {}
    for c in cells:
        for t, zv in z[c].items():
            if t in g[c]:
                for n, name in enumerate(("gust", "speed", "dir", "rh", "t")):
                    if zv[n] is not None and name != "rh":  # RH: daily minimum below (what morning_eval uses)
                        dv = abs(zv[n] - g[c][t][n])
                        if name == "dir":
                            dv = min(dv, 360 - dv) if zv[1] > 1 else 0
                        worst[name] = max(worst.get(name, 0), dv)
        ks = [t for t in z[c] if t in g[c] and t[:10] == str(day)]
        worst["rh daily min"] = max(worst.get("rh daily min", 0), abs(min(z[c][t][3] for t in ks) - min(g[c][t][3] for t in ks)))
    print("max |GRIB - Zarr|:", {k: round(v, 3) for k, v in worst.items()}, "| hours compared", sum(len(g[c]) for c in cells))
    # t: the 2018 Zarr stores float16 (0.25 K steps near 300 K), so +-0.125 is its own rounding
    assert worst["gust"] < 0.1 and worst["speed"] < 0.1 and worst["t"] < 0.13 and worst["dir"] < 2 and worst["rh daily min"] < 3, worst


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check()
    else:
        import argparse
        p = argparse.ArgumentParser()
        p.add_argument("cmd")
        p.add_argument("--start", required=True)
        p.add_argument("--end", required=True)
        p.add_argument("--cache", default=f"{H.__dict__.get('B', '/home/cohedo/firescope_backfill')}/morning_cache_h06g")
        p.add_argument("--data", default="/home/cohedo/firescope_backfill/merged_v38.csv")
        a = p.parse_args()
        H.run = run  # build() writes the same file shape from these runs
        H.build(a.data, a.cache, dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end), workers=3)
