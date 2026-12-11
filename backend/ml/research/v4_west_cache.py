"""v4.0 West pilot cache (Option A, 2026-12-05): the same construction as ml.research.v4_cache, run on the Oregon + Nevada FPA
FOD rows, so ml.research.v4_west can add them to TRAINING. Every California-only file path is pointed at its West twin; no
shared code changes. Known difference: no West IDS mortality file, so tree_stress = LCMS alone on West rows.

  FS_LOCKED_YEARS=2026 PYTHONPATH=. python -m ml.research.v4_west_cache   -> v4/cache_west_{dev,growth}.pkl
Needs (west/): pilot_rows.csv, x_danger/bench/human/veg/rfw/rhmax/wetseason/lcms.csv, x_fuel_type_west.csv,
x_fuel_evc_west.csv; spc_daily_west/; station thunder per state in thunder_{daily,night}_{or,nv}/ (2026-12-06: each row
uses only its own state's stations; California's folders are never read for West rows); perimeter_cache_west/.
"""
import os
import subprocess
import sys

os.environ.setdefault("FS_LOCKED_YEARS", "2026")
os.environ["V318F"] = "1"

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

B = "/home/cohedo/firescope_backfill"
FOLDERS = {"daily": {s: f"{B}/thunder_daily_{s}" for s in ("or", "nv")}, "night": {s: f"{B}/thunder_night_{s}" for s in ("or", "nv")}}


def state_of(rows):
    """West pilot rows are Oregon or Nevada fires; their border is the 42nd parallel. A few Oregon-reported fires sit just
    south of it inside California (41.99x N, west of -120 E, where Nevada never reaches), so those count as Oregon."""
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    return np.where((lat >= 42.0) | ((lat >= 41.9) & (lon < -120.0)), "or", "nv")


def by_state(fn, folders, set_dir):
    """fn(rows, **kw) run once per state with that state's station folder (set_dir(folder) points the reader at it)."""
    def run(rows, **kw):
        out, st = np.full(len(rows), np.nan), state_of(rows)
        for s in ("or", "nv"):
            m = st == s
            if m.any():
                set_dir(folders[s])
                out[m] = fn(rows[m], **kw)
        return out
    return run
W = f"{B}/west"
OUT = f"{B}/v4"


def merged():
    """West training file via the standard merge (extra-column files are additive)."""
    out = f"{W}/merged_west.csv"
    danger = [f"{W}/x_{k}.csv" for k in ("danger", "bench", "human", "veg", "rfw", "gust", "power")]
    subprocess.run([sys.executable, "-m", "ml.backfill_matched", "merge", "--inp", f"{W}/pilot_rows.csv",
                    "--danger", *danger, "--out", out], check=True)
    growth = f"{W}/growth_west.csv"  # West growth rows = its FPA fires only (_load adds them); header-only file
    pd.read_csv(f"{B}/growth_merged.csv", nrows=0).to_csv(growth, index=False)
    return out, growth


def west_dir():
    """v39.training_add_fn reads fixed names from its B: give it a West directory with those names."""
    d = f"{W}/v39_inputs"
    os.makedirs(d, exist_ok=True)
    for name, src in (("x_rhmax", "x_rhmax"), ("x_wet", "x_wetseason"), ("x_lcms", "x_lcms")):
        f = f"{d}/{name}.csv"
        if not os.path.exists(f):
            os.symlink(f"{W}/{src}.csv", f)
        g = pd.read_csv(f"{W}/{src}.csv", nrows=0)
        g.to_csv(f"{d}/{name}_growth.csv", index=False)
    pd.DataFrame(columns=["lat", "lon", "acq_date", "ids_mortality_5y"]).to_csv(f"{d}/x_ids.csv", index=False)
    pd.DataFrame(columns=["lat", "lon", "acq_date", "ids_mortality_5y"]).to_csv(f"{d}/x_ids_growth.csv", index=False)
    if not os.path.exists(f"{d}/v311c_calibration.json"):
        os.symlink(f"{B}/v311c_calibration.json", f"{d}/v311c_calibration.json")
    return d


def fuel_map():
    """grass/shrub share = mean of NLCD (epoch <= row year) and LANDFIRE EVC, as x_fuel_type_v2.csv."""
    n = pd.read_csv(f"{W}/x_fuel_type_west.csv")
    e = pd.read_csv(f"{W}/x_fuel_evc_west.csv").drop(columns=[c for c in ("nlcd_grass", "nlcd_shrub", "nlcd_tree", "year")
                                                            if c in pd.read_csv(f"{W}/x_fuel_evc_west.csv", nrows=0)])
    for t in (n, e):
        t["lat"], t["lon"] = t["lat"].round(4), t["lon"].round(4)
    m = n.drop(columns=[c for c in ("evc_grass", "evc_shrub", "evc_tree") if c in n]).merge(
        e.drop_duplicates(["lat", "lon"]), on=["lat", "lon"], how="left")
    m["grass_share"] = m[["nlcd_grass", "evc_grass"]].mean(axis=1)
    m["shrub_share"] = m[["nlcd_shrub", "evc_shrub"]].mean(axis=1)
    return {(a, b, int(c)): (g, s) for a, b, c, g, s in zip(m.lat, m.lon, m.year, m.grass_share, m.shrub_share)}


def main():
    from ml import fire_history, thunder_risk, v39, v312_check
    from ml.research import v311c_trial
    import ml.v314 as V
    from ml import train_ab as T
    from ml.input_weights_oof import _load

    assert T.LOCKED_YEARS == (2026,)
    data, growth = merged()
    d = west_dir()
    thunder_risk.SPC = f"{B}/spc_daily_west"
    from ml import thunder
    def _day_dir(folder):
        thunder.DIR = folder
        thunder._T.pop("t", None)
    thunder.station_thunder = by_state(thunder.station_thunder, FOLDERS["daily"], _day_dir)  # before features(): prior_thunder per state
    v311c_trial.features(data, f"{d}/x_v311c_merged.csv")
    v39.B, v312_check.B, V.B = d, d, d  # V.B: add_dry reads x_v311c_merged.csv (own_dry_thunder) from it
    V._FK = fuel_map()
    _ysf = fire_history.years_since_fire
    fire_history.years_since_fire = lambda df, cache_dir=f"{B}/perimeter_cache_west": _ysf(df, cache_dir)

    add = v39.training_add_fn()
    _bi = T.build_inputs
    T.build_inputs = lambda x, w: add(_bi(x, w))
    try:
        dev, b = _load(data, growth, f"{B}/event_weights_v0.json")
    finally:
        T.build_inputs = _bi
    for t in (dev, b):
        t["lightning_risk"] = v312_check.lightning_risk(t)
        V.add_dry(t)
        # blocks exactly as California's: the row's FIRE year (pair year) // 5 (train_ab), not its own date's year
        assert (t["_grp"].values == T._pair_day(t).dt.year.values // 5).all(), "West blocks must be pair_year // 5"
    dev.to_pickle(f"{OUT}/cache_west_dev.pkl"); b.to_pickle(f"{OUT}/cache_west_growth.pkl")
    ca = pd.read_pickle(f"{OUT}/cache_dev.pkl")
    miss = {c: f"{dev[c].isna().mean():.0%}" for c in ca.columns if c in dev and dev[c].isna().mean() > ca[c].isna().mean() + 0.2}
    print("west dev", dev.shape, "| growth", b.shape, "| large fires", int(dev["large_start"].sum()),
          "| columns missing in CA cache:", sorted(set(ca.columns) - set(dev.columns)),
          "| much blanker than CA:", miss, flush=True)


if __name__ == "__main__":
    main()
