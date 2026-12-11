"""Live NEXRAD storm cells (v3.11 live gate, 2026-12-02): the same fields as the SWDI archive (ml/research/nexrad.py), built
from NOAA Level-3 products on the public AWS bucket unidata-nexrad-level3 (minutes old, free).

Per volume scan: NST (58) storm cells at (x, y) km from the radar; NCR (37) composite reflectivity, 1 km grid, sampled
in a 3 x 3 km box at the cell; DVL (134) digital VIL, polar 1 deg x 1 km, sampled +-1 deg / +-2 km. Cells with peak
reflectivity >= 45 dBZ are kept, the rule the SWDI archive applies (its minimum MAX_REFLECT is 45).
"""
import numpy as np


def scan_cells(nst, ncr, dvl, min_dbz=45):
    """Three metpy Level3File objects of one scan -> list of (lat, lon, max_dbz, vil, id) for cells >= 45 dBZ
    (min_dbz=None keeps every cell, for parity checks)."""
    out = []
    if not getattr(nst, "sym_block", None):  # MetPy omits the block when a scan has no storms
        return out
    g = ncr.sym_block[0][0]; R = ncr.map_data(np.asarray(g["data"]))
    v = dvl.sym_block[0][0]; V = dvl.map_data(np.asarray(v["data"]))
    half = R.shape[0] // 2
    for e in nst.sym_block[0]:
        if not (isinstance(e, dict) and e.get("type") == "Storm ID"):
            continue
        x, y = float(e["x"]), float(e["y"])
        r, c = int(round(half - y)), int(round(half + x))
        box = R[max(r - 1, 0):r + 2, max(c - 1, 0):c + 2]
        dbz = np.nanmax(box) if box.size and np.isfinite(box).any() else np.nan
        if min_dbz is not None and not dbz >= min_dbz:
            continue
        az = int(np.degrees(np.arctan2(x, y)) % 360); rng = int(round(np.hypot(x, y)))
        rows = [(az + d) % 360 for d in (-1, 0, 1)]
        vb = V[rows][:, max(rng - 2, 0):rng + 3]
        vil = float(np.nanmax(vb)) if vb.size and np.isfinite(vb).any() else 0.0
        lat = nst.lat + y / 111.0
        lon = nst.lon + x / (111.0 * np.cos(np.radians(nst.lat)))
        out.append((lat, lon, float(dbz), vil, e["id"]))
    return out
