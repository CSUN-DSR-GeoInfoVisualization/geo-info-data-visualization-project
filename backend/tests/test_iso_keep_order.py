import numpy as np

from ml.measure_audit import iso_keep_order


def test_keeps_raw_order_and_probabilities():
    rng = np.random.default_rng(0)
    s = rng.normal(size=4000); y = (rng.random(4000) < 1 / (1 + np.exp(-(s - 4)))).astype(int); w = np.ones(4000)
    p = iso_keep_order(s, y, w, s)
    o = np.argsort(s)
    assert (np.diff(p[o]) > 0).all()                          # strictly increasing in the raw score: no ties
    from sklearn.isotonic import IsotonicRegression
    base = IsotonicRegression(out_of_bounds="clip", y_min=1e-7, y_max=0.003).fit(s, y, sample_weight=w).predict(s)
    assert np.max(np.abs(p / base - 1)) <= 1e-6 + 1e-12      # probabilities move < 1e-6 relative
