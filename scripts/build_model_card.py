"""Model card data for the About page: the LIVE model only (A1).

Inputs: the live model's locked-test evaluation vs every official system (ml.train_ab output),
its earned weights (ml.input_weights output) and the shipped artifact (for shipped weights:
percentile points the tile's risk moves when one input sweeps its 5th -> 95th percentile on real
no-fire rows). Output: frontend/src/Data/model_card.json (numbers only; text lives in the page).

  python scripts/build_model_card.py --eval train_v36_live.json --earned earned_weights_v36.json \
      --data merged_v36r.csv --artifact backend/ml/models/v36_ab.pkl --version v3.6
  python scripts/build_model_card.py --v39 ~/firescope_backfill      # v3.9 (live 2026-12-01) from its result files
"""
import argparse
import json
import os
import sys

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ml import gates, train_ab as T  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "..", "frontend", "src", "Data", "model_card.json")
# Every measure of the verification scoreboard (ml.gates.scoreboard; Ido 2026-11-29: show them all)
MEASURES = ["AUROC", "PR-AUC", "precision top 1%", "fire capture top 20%", "fire capture top 10%", "fire capture top 3%",
            "Brier skill", "log loss", "FAR top 10%", "CSI top 10%", "Heidke top 10%", "lift top 10%"]
LOWER_BETTER = {"log loss", "FAR top 10%"}


def shipped_weights(art, data):
    comb, cols = art["model"], art["model"].cols
    d = T.build_inputs(pd.read_csv(data, low_memory=False), art["weights"])
    ctrl = d[d["fire"] == 0]
    clim = np.percentile(comb.predict_proba(ctrl[cols].values, pi=T._row_pi(ctrl))[:, 1], np.arange(101))
    pm = T._PercentileModel(comb, clim)
    X = ctrl.sample(400, random_state=0)[cols].values.astype(float)
    out = {}
    for i, c in enumerate(cols):
        lo, hi = np.nanpercentile(d[c], [5, 95])
        r = []
        for v in np.linspace(lo, hi, 9):
            Xv = X.copy()
            Xv[:, i] = v
            r.append(np.nanmean(pm.predict_proba(Xv)[:, 1]))
        out[c] = round((max(r) - min(r)) * 100, 1)
    return out


RESULTS = os.path.join(os.path.dirname(__file__), "..", "docs", "research", "results")


def beats(board):
    """Straight yes/no per official system (Ido 2026-11-29): Yes only if FireScope wins EVERY measure.
    Probability and ranking measures: the locked-test paired bootstrap (after the calibration fix when
    available, calib_exp.json); a locked-test tie falls back to 20 years out-of-fold (oof_scoreboard.json).
    A tie on both is an open gap, so No. Capture: the card's locked scoreboard; Red Flag: morning time
    (morning_eval.json, the owner's definition)."""
    r = lambda f: json.load(open(os.path.join(RESULTS, f)))
    audit, oof, calib, morning = r("measure_audit.json"), r("oof_scoreboard.json"), r("calib_exp.json"), r("morning_eval.json")
    fs = board["FireScope"]
    out = {}
    for sys_name in [k for k in board if k != "FireScope"]:
        verdict, open_ = {}, []
        for m in ("AUROC", "PR-AUC", "precision top 1%", "Brier skill", "log loss"):
            v = (calib.get("temperature", {}).get(sys_name, {}).get(m) or [None])[0] or audit.get(sys_name, {}).get(m, {}).get("verdict")
            if v is None or v == "tie":  # precision top 1% (added 2026-11-30) is judged on 20 years, event-clustered
                v = oof.get(sys_name, {}).get(m, {}).get("verdict", "tie")
            verdict[m] = v
        ref = board[sys_name]
        same = ref.get("fs_same_rows", fs)
        if sys_name == "NWS Red Flag Warning":
            # a yes/no product: compared at its own alarm rate (morning time decides capture, the owner's
            # definition); CSI at its own rate from the locked evaluation
            lo, hi = morning["FireScope minus Red Flag, 90 % CI"]
            verdict["capture (morning time)"] = "win" if lo > 0 else "loss" if hi < 0 else "tie"
            o = ref.get("own_rate", {})
            if o:
                verdict["CSI at its alarm rate"] = "win" if o["FireScope CSI"] > o["reference CSI"] else "loss"
        else:
            for k in ("fire capture top 20%", "fire capture top 10%", "fire capture top 3%",
                      "CSI top 10%", "Heidke top 10%", "lift top 10%"):
                if k in ref and k in same:
                    better = same[k] < ref[k] if k in LOWER_BETTER else same[k] > ref[k]
                    verdict[k.replace("fire ", "")] = "win" if better else "loss"
            # FAR is stored to 4 significant figures and reads 0.9999 for every system at this rarity, so
            # it is decided by lift: on the same rows and alarm level, FAR = 1 - lift x base rate.
            if "lift top 10%" in ref and "lift top 10%" in same:
                verdict["FAR top 10%"] = "win" if same["lift top 10%"] > ref["lift top 10%"] else "loss"
        open_ = [m for m, v in verdict.items() if v != "win"]
        out[sys_name] = {"yes": not open_, "open": open_, "verdicts": verdict}
    return out


def main(eval_path, earned_path, data, artifact, version):
    ev = json.load(open(eval_path))["Combined A x B (large wildfire starts)"]
    t = ev["LOCKED TEST"]
    board = {}
    for name, m in t["scoreboard"].items():
        row = {k: m[k] for k in MEASURES if k in m}
        if "_FireScope_same_rows" in m:  # FireScope on exactly this system's rows: the fair comparison
            row["fs_same_rows"] = {k: m["_FireScope_same_rows"][k] for k in MEASURES if k in m["_FireScope_same_rows"]}
        if "_own_rate" in m:
            row["own_rate"] = m["_own_rate"]
        board[name] = row
    earned = json.load(open(earned_path))
    art = joblib.load(artifact)
    shipped = shipped_weights(art, data)
    group_of = {c: g for g, cs in gates.INPUT_GROUPS.items() for c in cs}
    twin_of = {c: g for g, cs in __import__("ml.input_weights", fromlist=["TWINS"]).TWINS.items() for c in cs}
    inputs = []
    oof = "groups" in earned  # ml.input_weights_oof: 20 years of unseen fires, two measures, explicit verdicts
    for c in art["model"].cols:
        e = earned["inputs"].get(c, {})
        if oof:
            m = (e.get("decided_by") or ["overall"])[0]
            inputs.append({"key": c, "group": group_of.get(c), "shipped_pct_points": shipped.get(c),
                           "verdict": e.get("verdict"), "decided_by": e.get("decided_by"),
                           "earned_auroc": e.get(m, {}).get("auroc_loss"), "earned_ci90": e.get(m, {}).get("ci90"),
                           "overall": e.get("overall"), "which_day": e.get("which_day"), "twin_group": e.get("group")})
            continue
        tw = earned["twin_groups"].get(twin_of.get(c, ""), {})
        inputs.append({"key": c, "group": group_of.get(c), "shipped_pct_points": shipped.get(c),
                       "earned_auroc": e.get("auroc_loss"), "earned_ci90": e.get("auroc_loss_ci90"),
                       "earned_significant": e.get("significant"),
                       "twin_group": twin_of.get(c), "twin_earned_auroc": tw.get("auroc_loss"),
                       "twin_significant": tw.get("significant")})
    card_beats = beats(board)
    card = {"version": version, "beats": card_beats, "test": {"years": "2024–2025", "region": "south-high", "rows": ev["rows"]},
            "scoreboard": board, "failures": t["failures"], "group_effects_pct": ev["group effects on A x B (gate 5)"],
            "inputs": inputs, "twin_groups": earned.get("groups") if oof else earned["twin_groups"],
            "weights_evidence": ({"source": "20 years of unseen fires (5-year groups, out-of-fold)",
                                  "large_fires": earned["large_fires"], "same_place_controls": earned["same_place_controls"]}
                                 if oof else {"source": "locked test 2024-2025"})}
    json.dump(card, open(OUT, "w"), indent=1)
    print(f"model card {version}: {len(board)} systems, {len(inputs)} inputs -> {OUT}")


# ---- v3.9 (live 2026-12-01): built from the release's result files, no artifact needed ---------------------------------
# Plain-language description and sources per input (sources: ml/train_ab.py build_inputs, ml/v35.py, ml/v39.py, README).
WEATHER_BLEND = "NOAA RTMA, ERA5 and MERRA-2, skill-weighted"
V39_INPUTS = {
    "evi": ("Vegetation greenness (EVI)", "How much live, green vegetation there is: more green plants means more fuel that can carry a fire once it cures.", "MODIS MOD13Q1 EVI (Google Earth Engine; NASA ORNL DAAC backup)"),
    "air_temp_encoded": ("Air temperature", "How hot it is; heat dries fuels and lowers the energy needed to ignite them.", WEATHER_BLEND),
    "wind": ("Wind (7-day)", "Average wind over the past week; steady wind dries fuels and pushes fire.", WEATHER_BLEND),
    "humidity": ("Humidity (7-day)", "Average humidity over the past week; moist air slows how fast dead fuels dry.", WEATHER_BLEND),
    "elevation": ("Elevation", "Height above sea level, which shapes local climate, vegetation and how often people are nearby.", "USGS 3DEP (Open-Elevation backup)"),
    "kbdi": ("Drought (KBDI)", "Keetch-Byram Drought Index, 0 (saturated) to 800 (severe): how deep the drought has dried the soil and duff.", "NASA POWER (MERRA-2), Open-Meteo backup"),
    "gust_event": ("Peak gust (fire day)", "Strongest gust today and yesterday; gusts throw embers and drive the fastest fire runs.", WEATHER_BLEND + "; nearby stations before RTMA gusts existed"),
    "offshore_event": ("Offshore wind push", "Wind blowing from land toward the ocean (Santa Ana and Diablo direction); above 0 means offshore, the setup of California's worst fires.", WEATHER_BLEND),
    "rh_min_event": ("Lowest humidity (fire day)", "Driest hour today and yesterday; very dry air lets dead fuels lose moisture within hours.", WEATHER_BLEND),
    "vpd_max_event": ("Peak drying power (VPD)", "Vapor pressure deficit at its daily peak: how hard the air pulls water out of plants and dead fuel.", WEATHER_BLEND),
    "rain_7d": ("Rain, last 7 days", "Recent rain wets fuels and soil; a dry week after rain lets them dry out again.", "MERRA-2 and gridMET"),
    "fm100": ("100-hour fuel moisture", "Water content of dead branches 1 to 3 inches thick; lower means drier and easier to burn.", "gridMET and ERA5"),
    "fm1000": ("1000-hour fuel moisture", "Water content of logs 3 to 8 inches thick; the slow, seasonal drying that feeds long-burning fires.", "gridMET and ERA5"),
    "temp_anom": ("Temperature vs normal", "How much warmer or cooler than the 1991-2020 normal for this place and month.", "ERA5-Land and PRISM normals"),
    "rh_anom": ("Humidity vs normal", "How much drier or more humid than the 1991-2020 normal for this place and month.", "ERA5-Land and PRISM normals"),
    "soil": ("Soil moisture", "Water in the top soil layer; dry soil means stressed plants and drier fuel.", "ERA5-Land, NASA SMAP and GLDAS"),
    "slope": ("Slope", "How steep the ground is; fire runs faster uphill because flames preheat the fuel above them.", "USGS 3DEP"),
    "southness": ("Sun exposure (aspect)", "Which way the slope faces; south-facing slopes get more sun and dry out first.", "USGS 3DEP"),
    "built": ("Built-up area", "Share of the ground covered by buildings and pavement, where people and ignitions are.", "GHSL built-up and NLCD impervious surface"),
    "pop_log": ("People within 1 km", "How many people live nearby; most California fires are started by people.", "WorldPop and GHSL population"),
    "road_m": ("Nearest road", "Distance to the nearest road; roadsides are among the most common ignition points.", "U.S. Census TIGER and GRIP roads"),
    "tline_m": ("Nearest transmission line", "Distance to the nearest high-voltage line; power lines started several of the state's most destructive fires.", "California Energy Commission and DHS HIFLD lines"),
    "wildland": ("Wildland share", "Share of burnable land cover (forest, shrub, grass) versus developed land or farmland.", "NLCD and MODIS land cover"),
    "veg_anom": ("Greenness vs normal (NDVI)", "Vegetation greenness compared with 2003-2020; below 0 means drier, cured fuel than usual.", "MODIS NDVI, Terra and Aqua"),
    "years_since_fire": ("Years since last fire", "Time since a mapped fire last burned here; long-unburned places hold more fuel.", "CAL FIRE and NIFC perimeters, earlier years only"),
    "rh_max_overnight": ("Overnight humidity recovery", "How damp the air got overnight; when it stays dry, fuels never recover before the next afternoon.", "gridMET and ERA5-Land (training); NOAA RTMA and Open-Meteo (live)"),
    "wet_pct": ("Last winter's rain vs normal", "October to April rain compared with normal; a wet winter grows grass that becomes fuel, a dry one leaves shrubs stressed.", "gridMET and PRISM"),
    "lightning_risk": ("Lightning risk today", "Chance of lightning near the spot today, known by 6 AM: the NOAA Storm Prediction Center's morning thunderstorm outlook plus thunder reported by nearby airport stations in the 3 days before. Drives v3.15's separate lightning part, trained only on lightning-caused large fires.", "NOAA SPC Day-1 outlook and IEM ASOS station thunder (Iowa Environmental Mesonet), calibrated to GOES GLM lightning"),
    "spc_dry_thunder": ("Dry thunderstorms forecast", "The NOAA Storm Prediction Center's morning fire-weather outlook: none, isolated or scattered dry thunderstorms at the spot (lightning with little rain, the case Red Flag Warnings flag). Exists from 2014; blank before. Weight measured together with the next input.", "NOAA SPC Day-1 fire weather outlook (Iowa Environmental Mesonet), issued before 14:00 UTC"),
    "own_dry_thunder": ("Thunder on a dry day", "Our own dry-thunder signal: the morning thunderstorm-outlook level times how dry the day's lowest humidity is (full at 10 % or below, none at 40 % or above). Weight measured together with the previous input.", "NOAA SPC Day-1 thunderstorm outlook x lowest humidity (RTMA, ERA5, MERRA-2)"),
    "tree_stress": ("Stressed or dying trees", "Share of forest within 1 km hit by insects, disease or drought over the past 5 years; dead trees are dry fuel.", "USFS LCMS and USFS aerial detection survey"),
}
PROB_MEASURES = ("AUROC", "PR-AUC", "precision top 1%", "Brier skill", "log loss")
CAPTURE_MEASURES = ("fire capture top 20%", "fire capture top 10%", "fire capture top 3%", "CSI top 10%", "Heidke top 10%", "lift top 10%")


def _red_flag_own_rate(gates_json, board):
    """Red Flag at its own alarm rate, from the release's blend gate result (the shipped model); falls back to the
    locked scoreboard's own-rate block only if the gate lines are missing."""
    import re
    out = {}
    for line in gates_json.get("V39g blend gates 1-9 failures (gate 10 listed separately)", []):
        m = re.search(r"Red Flag Warning: (capture|CSI) at its own alarm rate \(([\d.]+)%\) ([\d.e-]+) <= reference ([\d.e-]+)", line)
        if m:
            out["alarm share"] = float(m.group(2)) / 100
            out[f"FireScope {m.group(1)}"], out[f"reference {m.group(1)}"] = float(m.group(3)), float(m.group(4))
    if not out and board.get("NWS Red Flag Warning", {}).get("own_rate"):
        o = board["NWS Red Flag Warning"]["own_rate"]
        out = {"alarm share": o["alarm share"], "FireScope capture": o["FireScope capture"], "reference capture": o["reference capture"],
               "FireScope CSI": o["FireScope CSI"], "reference CSI": o["reference CSI"]}
    return out


def build_v39(src_dir, out_path=OUT, version="v3.9", systems_file="v39g_systems.json", gates_file="v39g_gates.json", drop=(),
              weights_file="v39_weights.json"):
    """Case-crossover model card (v3.9, v3.10) from <src_dir>/v39_weights.json + the release's systems and gates files.
    drop: inputs the release removed (v3.10: road_m); the other inputs keep v3.9's measured weights."""
    J = lambda f: json.load(open(os.path.join(src_dir, f)))
    weights, systems_all, gates_json = J(weights_file), J(systems_file), J(gates_file)
    weights = {**weights, "inputs": {k: v for k, v in weights["inputs"].items() if k not in drop}}
    summary = systems_all.get("summary", {})
    systems = {k: v for k, v in systems_all.items() if k != "summary"}
    locked = gates_json["scoreboard (v3.9, locked)"]
    board = {}
    for name, m in locked.items():
        row = {k: m[k] for k in MEASURES if k in m}
        if "_FireScope_same_rows" in m:
            row["fs_same_rows"] = {k: m["_FireScope_same_rows"][k] for k in MEASURES if k in m["_FireScope_same_rows"]}
        board[name] = row
    # the shipped model is the blend: its own locked scoreboard when the release saved it, never the pre-blend block
    blend_board = gates_json.get("scoreboard (blend, locked)") or locked
    rf = _red_flag_own_rate(gates_json, {k: {"own_rate": v.get("_own_rate")} for k, v in blend_board.items()})
    beats_out = {}
    for sys_name in [k for k in board if k != "FireScope"]:
        verdict = {m: systems.get(sys_name, {}).get(m, {}).get("verdict", "tie") for m in PROB_MEASURES}  # 20 years out of fold
        if sys_name == "NWS Red Flag Warning":
            for what in ("capture", "CSI"):
                if f"FireScope {what}" in rf:
                    verdict[f"{what} at its alarm rate"] = "win" if rf[f"FireScope {what}"] > rf[f"reference {what}"] else "loss"
            verdict["capture (morning time)"] = "pending"  # 2021-23 morning re-score not done (lightning trial D36 rejected)
        else:
            ref, same = board[sys_name], board[sys_name].get("fs_same_rows", board["FireScope"])
            for k in CAPTURE_MEASURES:
                if k in ref and k in same:
                    verdict[k.replace("fire ", "")] = "win" if same[k] > ref[k] else "loss"
            if "lift top 10%" in ref and "lift top 10%" in same:  # FAR = 1 - lift x base rate at a fixed alarm level
                verdict["FAR top 10%"] = "win" if same["lift top 10%"] > ref["lift top 10%"] else "loss"
        open_ = [m for m, v in verdict.items() if v != "win"]
        beats_out[sys_name] = {"yes": not open_, "open": open_, "verdicts": verdict}
    group_of = {c: g for g, cs in gates.INPUT_GROUPS.items() for c in cs}
    group_of.update({"rh_max_overnight": "moisture", "wet_pct": "moisture", "tree_stress": "vegetation", "years_since_fire": "fire history",
                     "lightning_risk": "lightning", "spc_dry_thunder": "lightning", "own_dry_thunder": "lightning"})
    inputs = []
    for c, e in weights["inputs"].items():
        name, desc, src = V39_INPUTS[c]
        inputs.append({"key": c, "name": name, "description": desc, "sources": src, "group": group_of.get(c), "parts": e.get("parts"),
                       "verdict": e.get("verdict"), "overall": e.get("overall"), "which_day": e.get("which_day")})
    wins = sum(v.get("verdict") == "win" for s in systems.values() for v in s.values() if isinstance(v, dict))
    total = sum(isinstance(v, dict) for s in systems.values() for v in s.values())
    ties = [f"{s} {m}" for s, ms in systems.items() for m, v in ms.items() if isinstance(v, dict) and v.get("verdict") != "win"]
    if summary and (summary.get("wins"), summary.get("of")) != (wins, total):
        raise SystemExit(f"systems summary {summary} disagrees with the per-system verdicts ({wins}/{total})")
    rows = gates_json.get("rows", {})
    card = {
        "version": version, "beats": beats_out, "scoreboard": board,
        "test": {"years": gates_json.get("locked years", "2024–2025"), "rows": rows.get("locked"), "large_starts": rows.get("large starts (locked)")},
        "oof": {"large_fires": weights.get("large_fires"), "rows": weights.get("rows"), "wins": wins, "total": total, "open": ties,
                "fs": {m: next(iter(systems.values()))[m]["FireScope"] for m in PROB_MEASURES},
                "best_system_auroc": max(s["AUROC"]["system"] for s in systems.values())},
        "red_flag": {**rf, "morning": ("Fires caught before 06:00 (F3, v3.16 differences): 2021-2023 tie, 3.5 % vs Red Flag 7.7 % (event-resampled 90 % CI "
                                  "-10.5 to 0.0 points; was a loss at 0.7 %); 2024-2025 tie, 14.0 % vs 11.7 % (-4.2 to +7.1). Ten of Red Flag's 19 extra "
                                  "2021-23 catches came on one dry-lightning day (2023-08-15).")},
        "beats_note": ("Probability and ranking measures (AUROC, PR-AUC, precision at the riskiest 1 %, Brier skill, log loss) are judged "
                       "on 20 years of fires the model never trained on, the release's primary evidence; capture, CSI, Heidke skill, lift and "
                       "false-alarm ratio on the locked test (the 2026 season since v3.15); Red Flag Warnings at their own alarm rate on the locked test, plus the "
                       "morning-time comparison (still pending, so open)."),
        "inputs": inputs,
        # F2 (2026-12-02): each family removed together, Bonferroni over the families; heat removed in v3.16
        "families": [{"name": n_, "members": [V39_INPUTS[m][0] for m in f_["members"] if m in V39_INPUTS],
                      "overall": f_["overall"], "which_day": f_["which_day"], "verdict": f_["verdict"],
                      "removed": not any(m in weights["inputs"] for m in f_["members"])}
                     for n_, f_ in (weights.get("families") or {}).items()]
                    + ([{"name": "lightning", "members": [V39_INPUTS["lightning_risk"][0]],
                         "overall": weights["inputs"]["lightning_risk"]["overall"], "which_day": weights["inputs"]["lightning_risk"]["which_day"],
                         "verdict": weights["inputs"]["lightning_risk"]["verdict"], "removed": False}]
                       if weights.get("families") and "lightning_risk" in weights["inputs"] else []),
        "family_correction": weights.get("family_correction"),
        "weights_evidence": {"source": "20 years of unseen fires, out-of-fold", "large_fires": weights.get("large_fires"),
                             "rows": weights.get("rows"), "baseline_auroc": weights.get("baseline_auroc"), "model": weights.get("model")},
    }
    json.dump(card, open(out_path, "w"), indent=1)
    print(f"model card {version}: {len(board)} systems, {len(inputs)} inputs, beats " +
          ", ".join(f"{k}={'Yes' if v['yes'] else 'No'}" for k, v in beats_out.items()) + f" -> {out_path}")
    return card


def build_v4(src_dir, out_path=OUT):
    """v4.0 card (live 2026-12-06): search folds (5-year blocks, audit block excluded) as the out-of-fold evidence, the
    2008-2014 audit block (scored once) as the scoreboard, the pooled 06:00 Red Flag test, and the v3.18 input weights
    for the 27 inputs v4.0 shares (its four new inputs are not yet measured one by one)."""
    from ml.v4_eval import AUDIT
    S = ("USFS ERC", "USFS Burning Index", "100h fuel moisture", "1000h fuel moisture", "Fosberg FFWI", "Hot-Dry-Windy",
         "NWS Red Flag Warning")
    search = json.load(open(os.path.join(src_dir, "systems_dev.31.json")))
    audit = json.load(open(os.path.join(src_dir, "systems_audit.dev31ca.json")))  # 2026-12-06 re-run, California-only stations
    # registry D.aq (2026-12-08): Red Flag credited for every warning PUBLISHED by 06:00 (the m1820 file counted only
    # warnings already in effect, which under-credited Red Flag), 2015-2025 pooled
    morning = json.load(open(os.path.join(src_dir, "morning_pooled_dev.31pub.json")))
    bi_am = json.load(open(os.path.join(src_dir, "d_as.json")))["POOLED"]["BI known at 06:00 (t-1)"]  # registry D.as
    at = json.load(open(os.path.join(src_dir, "d_at.json")))  # registry D.at: the other five indices at 06:00
    won_am = [k for k in S if k in at and at[k]["POOLED"]["verdict"].startswith("win")]
    dev = pd.read_pickle(os.path.join(src_dir, "cache_dev.pkl"))
    aud = (dev["_grp"] == AUDIT).values
    yrs = T._pair_day(dev).dt.year
    old = json.load(open(out_path))
    m5 = ("AUROC", "PR-AUC", "precision top 1%", "Brier skill", "log loss")
    board = {"FireScope": {m: audit[S[0]][m][1] for m in m5}, **{k: {m: audit[k][m][2] for m in m5} for k in S}}
    # capture / CSI / Heidke / lift on the same audit rows and weights (owner 2026-12-09: show them, not a dash). Shown, not
    # judged: "Beats it?" stays on the five measures scored once with intervals; these have no interval.
    pa = np.load(os.path.join(src_dir, "runs_audit.dev31ca.npz"))["p"][aud]
    A, ext = dev[aud], ("fire capture top 20%", "fire capture top 10%", "fire capture top 3%", "CSI top 10%", "Heidke top 10%", "lift top 10%")
    y, w, refs, ok = A["large_start"].values, T._population_weights(A), T._refs(A), ~np.isnan(pa)
    fs12 = gates._skill(pa[ok], y[ok], None, w[ok])
    assert (fs12["AUROC"], fs12["PR-AUC"]) == (audit[S[0]]["AUROC"][1], audit[S[0]]["PR-AUC"][1]), "audit rows do not reproduce"
    board["FireScope"].update({m: fs12[m] for m in ext})
    for k in S[:-1]:  # Red Flag is a yes/no warning: no riskiest-X % alarm level; judged at 06:00 instead
        m_ = ok & ~np.isnan(np.asarray(refs[k], float))
        board[k].update({m: gates._skill(np.asarray(refs[k], float)[m_], y[m_], None, w[m_])[m] for m in ext})
    rf_m = {"tie": "tie", "win": "win"}.get(morning["verdict"], "loss")
    beats_out = {k: {"yes": all(audit[k][m][0] == "win" for m in m5) and (k != S[-1] or rf_m == "win"),
                     "open": ([] if k != S[-1] or rf_m == "win" else ["capture (morning time)"]),
                     "verdicts": {**{m: audit[k][m][0] for m in m5}, **({"capture (morning time)": rf_m} if k == S[-1] else {})}}
                 for k in S}
    won = [(k, m) for k in S for m in m5 if search[k][m][0] == "win"]
    new = [
        {"key": "night_thunder", "name": "Thunder overnight, 50 km", "group": "lightning", "parts": ["lightning"],
         "description": "Share of thunder-capable airport stations within 50 km that reported thunder in the 24 hours ending 4 am.",
         "sources": "NOAA ASOS via the Iowa Environmental Mesonet"},
        {"key": "night_thunder_150", "name": "Thunder overnight, 150 km", "group": "lightning", "parts": ["growth", "lightning"],
         "description": "The same share within 150 km: how widespread the night's storms were. Half or more marks an outbreak night, which gets its own level because it starts many fires at once.",
         "sources": "NOAA ASOS via the Iowa Environmental Mesonet"},
        {"key": "grass_share", "name": "Grass fuel share", "group": "vegetation", "parts": ["place", "day", "growth"],
         "description": "Share of grass cover in the tile; grass ignites and spreads fastest.", "sources": "NLCD and LANDFIRE EVC, averaged"},
        {"key": "shrub_share", "name": "Shrub fuel share", "group": "vegetation", "parts": ["place", "day", "growth"],
         "description": "Share of shrub and chaparral cover in the tile.", "sources": "NLCD and LANDFIRE EVC, averaged"},
    ]
    card = {
        "version": "v4.0",
        "beats": beats_out,
        "scoreboard": board,
        "test": {"years": "2008-2014 (held back during development and scored once)", "rows": int(aud.sum()),
                 "large_starts": int(dev.loc[aud, "large_start"].sum())},
        "oof": {"span": f"{int(yrs[~aud].min())}-{int(yrs[~aud].max())} except 2008-2014, in 5-year blocks",
                "large_fires": int(dev.loc[~aud, "large_start"].sum()), "rows": int((~aud).sum()),
                "wins": len(won), "total": len(S) * len(m5),
                "open": [f"{k} {m}" for k in S for m in m5 if search[k][m][0] != "win"],
                "fs": {m: search[S[0]][m][1] for m in m5},
                "best_system_auroc": max(search[k]["AUROC"][2] for k in S)},
        "red_flag": {"morning": (f"with the same number of alarms, counting every warning published by 6 am (2015-2025 pooled, {morning['large fires']:,} large "
                                 f"fires), Red Flag Warnings caught {morning['Red Flag before 06:00 catches'] * 100:.1f} % and FireScope "
                                 f"{morning['FireScope morning-time catches'] * 100:.1f} % (90 % CI of the difference "
                                 f"{morning['FireScope minus Red Flag, 90 % CI'][0] * 100:+.1f} to "
                                 f"{morning['FireScope minus Red Flag, 90 % CI'][1] * 100:+.1f} points): a {morning['verdict']}.")},
        "beats_note": ("For v4.0 the scoreboard is the 2008-2014 block, held back through development and scored once. "
                       "\"Beats it?\" is decided on AUROC, PR-AUC, precision at the riskiest 1 %, Brier skill and log loss, each with "
                       "a 90 % interval. Fires caught at the riskiest 20 / 10 / 3 %, CSI, Heidke skill and lift are computed on the "
                       "same rows and shown for comparison, without intervals. Red Flag Warnings are yes/no, so they have no riskiest-X % "
                       "values; they are judged at morning time with the same number of alarms. "
                       f"At 6 am, against each index as a forecaster has it then (the previous day's), FireScope beats "
                       + ("all five other indices" if len(won_am) == 5 else f"{len(won_am)} of the five other indices") +
                       " on the same 1,435 large fires (2015-2025). "
                       f"The Burning Index is not yet beaten at 6 am: against the index a forecaster has then (the previous "
                       f"day's), FireScope's PR-AUC is a statistical tie with the index's estimate higher ({bi_am['PR-AUC FS']:.2g} vs {bi_am['PR-AUC BI']:.2g}, 2015-2025, "
                       f"{bi_am['large fires']:,} large fires) while its precision at the riskiest 1 % is "
                       f"{bi_am['top1% FS'] / bi_am['top1% BI']:.1f} times the index's; its higher PR-AUC comes from a few "
                       "top-ranked rows (on AUROC and capture the previous day's and same day's index match)."),
        "inputs": [i for i in old["inputs"] if i["key"] not in {n["key"] for n in new}] + new,  # rebuild-safe: no duplicates
        "families": old.get("families", []),
        "family_correction": old.get("family_correction"),
        "weights_evidence": {**old.get("weights_evidence", {}),
                             "model": "v3.18, which shares 27 of v4.0's 31 inputs; v4.0's four new inputs are not yet measured one by one"},
    }
    json.dump(card, open(out_path, "w"), indent=1)
    print(f"model card v4.0: {len(card['inputs'])} inputs, search {len(won)} of {card['oof']['total']}, beats " +
          ", ".join(f"{k}={'Yes' if v['yes'] else 'No'}" for k, v in beats_out.items()))
    return card


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--v39", metavar="DIR", help="build the v3.9 card from DIR/v39_weights.json, v39g_systems.json, v39g_gates.json")
    for a in ("--eval", "--earned", "--data", "--artifact", "--version", "--systems", "--gates", "--drop", "--weights"):
        ap.add_argument(a)
    ap.add_argument("--v4", metavar="DIR", help="build the v4.0 card from DIR (ml/v4_eval outputs)")
    a = ap.parse_args()
    if a.v4:
        build_v4(a.v4)
    elif a.v39:
        build_v39(a.v39, version=a.version or "v3.9", systems_file=a.systems or "v39g_systems.json",
                  gates_file=a.gates or "v39g_gates.json", drop=tuple(x for x in (a.drop or "").split(",") if x),
                  weights_file=a.weights or "v39_weights.json")
    else:
        if not all((a.eval, a.earned, a.data, a.artifact, a.version)):
            ap.error("--eval, --earned, --data, --artifact and --version are required without --v39")
        main(a.eval, a.earned, a.data, a.artifact, a.version)
