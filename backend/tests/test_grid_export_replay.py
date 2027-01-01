"""Grid exports must preserve scoring inputs across JSON storage and CSV download."""
import csv
import datetime as dt
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml import night_lightning, thunder_risk, train_ab, v35, v39, v4_dev31, v4_live


def test_served_inputs_survive_export(monkeypatch):
    day = dt.date(2027, 1, 1)
    model = v35._v4_artifact()["model"]
    cols = set(model.base.cc.cols) | set(model.base.m37.cols) | set(model.base.light.cols)
    values = {k: (lo + hi) / 2 for k, _, _, lo, hi, *_ in v35.WHAT_IF_INPUTS}
    values.update(lat=35., lon=-119., wind=1.23456789, road_m=0., veg_anom=np.nan)
    raw = pd.DataFrame([values, dict(values, lat=36.)])
    monkeypatch.setattr(v35, "raw_grid", lambda *args: (raw, {}))
    monkeypatch.setattr(v35, "score", lambda data: pd.DataFrame(dict(
        risk_score=[.1]*2, label=["Low"]*2, probability=[.01]*2, percentile=[20.]*2)))
    monkeypatch.setattr(v35, "_MODELS", "/missing")
    monkeypatch.setattr(v35, "v4_serves", lambda date: True)
    monkeypatch.setattr(v35, "red_flag_record", lambda tiles: {})
    monkeypatch.setattr(v39, "ARTIFACT", "/missing")
    monkeypatch.setattr(v39, "live_columns", lambda data, date: (data, "fixture"))
    monkeypatch.setattr(train_ab, "build_inputs", lambda data, weights: data)
    monkeypatch.setattr(night_lightning, "live_station_night",
                        lambda *a: {50.: [.123456]*2, 150.: [.499999]*2})
    monkeypatch.setattr(thunder_risk, "live_lightning_risk", lambda *a, **kw: ([.000123]*2, {}))
    monkeypatch.setattr(v4_dev31, "_NIGHT", {})
    score = v4_live.score

    def mixed(data, date):
        frame, info = score(data, date, art=v35._v4_artifact())
        frame.loc[1, "probability"] = np.nan
        return frame, info

    monkeypatch.setattr(v4_live, "score", mixed)
    grid, _ = v35.build_grid(day, None)
    from routes import research
    research._save_cache_to_db("replay", grid)
    saved = research._load_cache_from_db("replay")["data"]
    assert saved == json.loads(json.dumps(grid, allow_nan=False))
    first, fallback = csv.DictReader(io.StringIO(v35.grid_to_csv(saved)))
    assert first["model"] == "v4.0"
    assert first["wind"] == "1.23456789" and first["veg_anom"] == ""
    assert float(first["road_m"]) == 0 and float(first["lightning_risk"]) == .000123
    assert fallback["model"] == grid["rollback"] and not fallback["v4_probability"]
    assert float(first["inputs_filled"]) == round(sum(bool(first[k]) for k in cols) / len(cols), 2)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts.replay_v4_grid import compare

    exported = pd.read_csv(io.StringIO(v35.grid_to_csv(saved)), dtype=str)
    served = exported.iloc[:1].copy()
    original = v4_dev31._NIGHT
    assert not any(compare(served).values())
    assert v4_dev31._NIGHT is original
    served.loc[0, "label"] = "incorrect"
    assert compare(served)["label"] == 1
    with pytest.raises(ValueError, match="configured v4"):
        compare(exported)
    with pytest.raises(ValueError, match="unique coordinates"):
        compare(pd.concat([served, served]))

    monkeypatch.setattr(v35, "v4_serves", lambda date: False)
    rollback, _ = v35.build_grid(day, None)
    rows = list(csv.DictReader(io.StringIO(v35.grid_to_csv(rollback))))
    assert rows[0]["v4_probability"]
    assert all(r["model"] == rollback["model"] != "v4.0" for r in rows)
    assert all(float(r["probability"]) == .01 for r in rows)
