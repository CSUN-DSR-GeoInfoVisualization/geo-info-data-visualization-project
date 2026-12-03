import numpy as np
import pandas as pd
from ml import gates


def _data(n=2000, signal=1.0, seed=0):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 2, n)
    p = 1 / (1 + np.exp(-(signal * (y - 0.5) * 2 + rng.normal(0, 1, n))))
    return p, y


def test_calibration():
    rng = np.random.default_rng(1)
    p = rng.uniform(0, 1, 5000); y = (rng.uniform(0, 1, 5000) < p).astype(int)   # calibrated
    assert gates.calibration_failures(p, y) == []
    assert gates.calibration_failures(np.clip(p * 0.3 + 0.6, 0, 1), y)          # squeezed + shifted


def test_region_floor():
    p, y = _data()
    lat = np.where(np.arange(len(y)) % 2, 38.0, 34.0)
    elev = np.full(len(y), 100.0)
    p2 = p.copy(); south = lat < 37; p2[south] = 0.5  # no skill at all in the south
    assert gates.region_failures(p, y, lat, elev) == []
    assert any("south-low" in r for r in gates.region_failures(p2, y, lat, elev))


def test_beats_reference_needs_a_real_gain_on_auroc_and_brier():
    p, y = _data(signal=1.5)
    weak, _ = _data(signal=0.2, seed=5)
    groups = np.arange(len(y)) % 10
    assert gates.beats_reference_failures(p, y, {"weak": weak}, groups) == []
    same = gates.beats_reference_failures(p, y, {"same": p.copy()}, groups)
    assert any("AUROC" in f for f in same)                 # equal skill is not a win
    assert gates.beats_reference_failures(p, y, {}) == ["reference comparison: no reference systems in this data"]


def test_missing_and_leakage():
    df = pd.DataFrame({"acq_date": ["2010-01-01", "2016-01-01", "2017-01-01"], "gust_event": [None, 5.0, 6.0]})
    assert gates.missing_failures(df, ["gust_event"]) == ["gust_event blank on 33% of its rows"]
    assert gates.missing_failures(df, ["gust_event"], {"gust_event": "2015-02-01"}) == []
    assert gates.leakage_failures(["evi", "bench_erc", "rfw"]) == [
        "bench_erc is a benchmark or label-derived column, never an input",
        "rfw is a benchmark or label-derived column, never an input"]


def test_group_effects_sum_overlapping_inputs():
    # two copies of one signal: each alone moves risk a little, together a lot
    from ml.train_monotonic import train_monotonic
    rng = np.random.default_rng(0); n = 3000
    x = rng.normal(0, 1, n); y = (rng.uniform(size=n) < 1 / (1 + np.exp(-2 * x))).astype(int)
    X = np.c_[x + rng.normal(0, .1, n), x + rng.normal(0, .1, n)]
    m, s = train_monotonic(X, y, monotonic_cst=[1, 1])
    g = gates.group_effects(m, s, X[:300], ["wind", "gust_event"], [1, 1])
    assert set(g) == {"wind"} and g["wind"] >= 0.3


def test_group_calibration_is_monotonic_and_calibrated():
    from ml.train_monotonic import train_monotonic
    rng = np.random.default_rng(4); n = 4000
    x = rng.normal(0, 1, n); y = (rng.uniform(size=n) < 1 / (1 + np.exp(-1.5 * x))).astype(int)
    groups = rng.integers(0, 10, n)
    m, s = train_monotonic(x.reshape(-1, 1), y, monotonic_cst=[1], groups=groups)
    p = m.predict_proba(s.transform(np.linspace(-2, 2, 9).reshape(-1, 1)))[:, 1]
    assert np.all(np.diff(p) >= -1e-9)                                  # direction preserved
    assert gates.calibration_failures(m.predict_proba(s.transform(x.reshape(-1, 1)))[:, 1], y) == []


def test_scoreboard_and_operational_gate():
    p, y = _data(signal=1.5)
    weak, _ = _data(signal=0.2, seed=5)
    board = gates.scoreboard(p, y, {"weak": weak}, np.arange(len(y)) % 10)
    for k in ("AUROC", "PR-AUC", "Brier", "Brier skill", "log loss", "fire capture top 10%", "CSI top 10%",
              "Heidke top 10%", "FAR top 10%", "lift top 10%"):
        assert k in board["FireScope"] and k in board["weak"]
    assert gates.operational_failures(board) == []
    assert gates.operational_failures(gates.scoreboard(weak, y, {"strong": p}, np.arange(len(y)) % 10))


def test_grouped_calibration_survives_an_input_missing_from_whole_years():
    from ml.train_monotonic import train_monotonic
    rng = np.random.default_rng(6); n = 3000
    x = rng.normal(0, 1, n); y = (rng.uniform(size=n) < 1 / (1 + np.exp(-x))).astype(int)
    years = rng.integers(0, 10, n)
    gust = np.where(years >= 6, x + rng.normal(0, .5, n), np.nan)   # exists only in later years
    m, s = train_monotonic(np.c_[x, gust], y, monotonic_cst=[1, 1], groups=years // 2)
    assert np.isfinite(m.predict_proba(s.transform(np.c_[x, gust]))).all()


def test_design_weights_match_the_training_share():
    y = np.r_[np.ones(30), np.zeros(70)]
    w = gates.design_weights(y, 0.2)
    assert abs(np.average(y, weights=w) - 0.2) < 1e-9
    assert np.allclose(gates.design_weights(y, None), 1)


def test_design_weights_accepts_explicit_row_weights():
    import numpy as np
    from ml.gates import design_weights
    w = np.array([0.5, 2.0, 1.0])
    assert design_weights([0, 1, 0], w) is w


def test_skill_weights_change_ranking_measures_and_uniform_weights_do_not():
    import numpy as np
    from ml.gates import _skill
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 400); s = y + rng.normal(0, 1, 400)
    a, b = _skill(s, y), _skill(s, y, w=np.full(400, 3.0))
    assert a["AUROC"] == b["AUROC"] and a["fire capture top 10%"] == b["fire capture top 10%"]
    w = np.where((y == 1) & (s < 1), 10.0, 1.0)  # up-weight hard positives
    assert _skill(s, y, w=w)["AUROC"] < a["AUROC"]


def test_weighted_capture_is_not_clamped_when_weights_sum_below_one():
    import numpy as np
    from ml.gates import _skill
    rng = np.random.default_rng(0)
    y = np.r_[np.ones(557), np.zeros(1491)].astype(int)
    s = np.r_[rng.normal(0.4, 1, 557), rng.normal(0, 1, 1491)]
    w = np.r_[np.full(557, 1e-5), np.full(1491, 0.3)]
    cap = _skill(s, y, w=w)["fire capture top 10%"]
    assert 0.1 < cap < 0.3  # ~ share of positives above the controls' 90th percentile


def test_binary_reference_is_compared_at_its_own_alarm_rate():
    import numpy as np
    from ml import gates
    rng = np.random.default_rng(3)
    y = rng.integers(0, 2, 3000)
    p = y * 0.5 + rng.uniform(0, 0.6, 3000)
    flag = ((rng.uniform(size=3000) < 0.05) | ((y == 1) & (rng.uniform(size=3000) < 0.05))).astype(float)
    board = gates.scoreboard(p, y, {"Red Flag": flag}, groups=np.arange(3000) % 5)
    assert "_own_rate" in board["Red Flag"] and board["Red Flag"]["_own_rate"]["alarm share"] < 0.2
    assert not any("Red Flag" in f for f in gates.operational_failures(board))  # p is the better system here


def test_head_to_head_judges_probability_on_population_rows_only():
    """FWD1 / lesson 23: a candidate that over-predicts only on same-place day controls must not lose Brier."""
    import numpy as np
    from ml.measure_audit import head_to_head, population_rows
    rng = np.random.default_rng(0)
    n = 4000
    ct = np.array([""] * 400 + ["spatial"] * 1800 + ["same_place_day"] * 1800, dtype=object)
    y = np.r_[np.ones(400), np.zeros(3600)]
    q = np.clip(np.r_[rng.uniform(.2, .6, 400), rng.uniform(.0, .3, 3600)], 1e-4, 1 - 1e-4)
    p = q.copy(); p[ct == "same_place_day"] = np.minimum(q[ct == "same_place_day"] + 0.3, 0.99)  # bad only there
    assert population_rows(ct).sum() == 2200
    r = head_to_head(p, q, y, np.ones(n), ct, n_boot=50)
    assert r["Brier skill"][3] == 2200 and r["Brier skill"][0] != "loss"
    assert r["AUROC"][3] == n


def test_real_rate_weights_set_the_population_rate():
    """AUDIT-1: probability judging on fires + random spots must carry the real tile-day large-start rate."""
    import numpy as np
    from ml.measure_audit import real_rate_weights, REAL_TILE_DAY_RATE
    y = np.r_[np.ones(100), np.zeros(900)]; w = np.ones(1000)
    w2 = real_rate_weights(y, w, None)
    assert abs(np.average(y, weights=w2) - REAL_TILE_DAY_RATE) < 1e-9 and (w2[:100] == 1).all()


def test_real_rate_weights_per_year():
    """Lesson 27: each year is weighted to its own real large-start rate."""
    import numpy as np
    from ml.measure_audit import real_rate_weights, year_rates
    t = year_rates()
    y = np.r_[np.ones(10), np.zeros(90), np.ones(10), np.zeros(90)]; yrs = np.r_[[2010] * 100, [2020] * 100]
    w2 = real_rate_weights(y, np.ones(200), None, years=yrs)
    for yr in (2010, 2020):
        m = yrs == yr
        assert abs(np.average(y[m], weights=w2[m]) - t[yr]) < 1e-12
