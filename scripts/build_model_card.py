"""Model card data for the About page: the LIVE model only (A1).

Inputs: the live model's locked-test evaluation vs every official system (ml.train_ab output),
its earned weights (ml.input_weights output) and the shipped artifact (for shipped weights:
percentile points the tile's risk moves when one input sweeps its 5th -> 95th percentile on real
no-fire rows). Output: frontend/src/Data/model_card.json (numbers only; text lives in the page).

  python scripts/build_model_card.py --eval train_v36_live.json --earned earned_weights_v36.json \
      --data merged_v36r.csv --artifact backend/ml/models/v36_ab.pkl --version v3.6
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


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for a in ("--eval", "--earned", "--data", "--artifact", "--version"):
        ap.add_argument(a, required=True)
    a = ap.parse_args()
    main(a.eval, a.earned, a.data, a.artifact, a.version)
