"""Offline v4 replay. Run with PYTHONPATH=backend against one saved tile CSV or CSV.gz."""
import sys

import numpy as np
import pandas as pd

from ml import gates, v35, v4_dev31, v4_live
from ml.inference import risk_label


def compare(rows):
    """Recompute published values without fetching weather or mutating the caller's night cache."""
    artifact = v35._v4_artifact()
    model = artifact["model"]
    if (rows.empty or not rows["model"].eq("v4.0").fillna(False).all()
            or not rows.v4_model.eq(artifact["meta"]["version"]).fillna(False).all()):
        raise ValueError("Expected only tiles served by the configured v4 artifact")
    # Parse CSV decimals with Python float precision, including near tier boundaries.
    keys = ["lat", "lon"]
    rows = rows.astype({k: float for k in keys + ["probability", "percentile", "risk_score"]})
    if (rows.duplicated(keys).any() or not np.isfinite(rows[keys]).all().all()
            or any(rows[k].isna().any() or rows[k].nunique() != 1 for k in ("date", "built_at"))):
        raise ValueError("Expected unique coordinates from one build")
    data = rows[keys + v4_live.input_columns(model)].astype(float).assign(acq_date=rows.date)
    coords = list(zip(data.lat.round(4), data.lon.round(4), data.acq_date.str[:10]))
    if len(set(coords)) != len(data):
        raise ValueError("Overlapping night station keys")
    previous = v4_dev31._NIGHT
    try:
        v4_dev31._NIGHT = dict(zip(coords, zip(data.night_thunder, data.night_thunder_150)))
        p = model.predict(data)
    finally:
        v4_dev31._NIGHT = previous
    regions = gates.region_of(data.lat.values, data.elevation.values)
    clim = artifact["climatology"]
    pct = [round(float(np.interp(x, clim.get(r, clim["all"]), np.arange(101))), 1)
           for x, r in zip(p, regions)]
    display = [round(v35.display_score(x), 4) for x in pct]
    expected = pd.DataFrame(dict(probability=[float(f"{x:.4g}") for x in p], percentile=pct,
                                 risk_score=display, label=[risk_label(x) for x in display]), index=rows.index)
    return (expected != rows[expected.columns]).fillna(True).sum().to_dict()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Provide one local tile CSV or CSV.gz")
    from pathlib import Path
    frame = pd.read_csv(Path(sys.argv[1]), dtype=str)
    differences = compare(frame)
    print(len(frame), "tiles, mismatches", differences)
    raise SystemExit(int(any(differences.values())))
