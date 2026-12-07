"""v4.0-dev.39 RESEARCH (2026-12-06, registry D.ah, pre-registered before scoring): dev.31 with a calibrated lightning
part. D.ag: the lightning part never exceeds 0.0001 on any fire while the 06:00 alarm cutoff is 0.0003-0.0004, so it can
never raise an alarm. Its output is mapped by isotonic regression onto the observed rate of large lightning-caused starts,
fitted on cross-fitted predictions inside the training rows (one fold per training _grp block, population weights,
training labels only); then the part is refit on all training rows and passed through the map. k and k_out are refitted
by dev.31 on the new combined score."""
import numpy as np
from sklearn.isotonic import IsotonicRegression

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported
from ml import train_ab as T
from ml.v314 import light_model, natural

_orig = base.light_model


def calibrated_light_model(tr):
    oof = np.full(len(tr), np.nan)
    for g in tr["_grp"].unique():
        te = (tr["_grp"] == g).values
        try:
            oof[te] = _orig(tr[~te])(tr[te])
        except ValueError:  # a fold whose training part has an all-blank input (e.g. 2014+ only): no cross-fit value
            pass
    y = ((tr["large_start"].values == 1) & natural(tr)).astype(float)
    ok = ~np.isnan(oof)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0).fit(oof[ok], y[ok], sample_weight=T._population_weights(tr)[ok])
    f0 = _orig(tr)
    f = lambda t: iso.predict(f0(t))
    f.model, f.cols, f.iso = f0.model, f0.cols, iso
    return f


base.light_model = calibrated_light_model  # Model.__init__ looks it up in its module at call time
fit = base.fit
