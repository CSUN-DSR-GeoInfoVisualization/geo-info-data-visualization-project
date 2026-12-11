"""v4.0-dev.40 RESEARCH (2026-12-06, registry D.ai, pre-registered before scoring): dev.31 + a second, lightning
trigger, as Red Flag has. p' = max(p, c * p_light), c fitted on the training population rows so that the weighted
99th percentile of c * p_light equals that of p (top-1 % quantile matching, no labels). Everything else is dev.31."""
import numpy as np

import ml.v4_dev31 as base
from ml import train_ab as T
from ml.measure_audit import population_rows
from ml.rfw_gap import _wq


class Model:
    def __init__(self, dev, b):
        self.m = base.fit(dev, b)
        pop = population_rows(dev["control_type"].fillna("").values)
        d = dev[pop]
        w = T._population_weights(dev)[pop]
        p, pl = np.asarray(self.m.predict(d.copy()), float), np.asarray(self.m.light(base.with_night(d)), float)
        self.c = float(_wq(p, w, 0.99) / max(_wq(pl, w, 0.99), 1e-12))

    def predict(self, rows):
        p = np.asarray(self.m.predict(rows.copy()), float)
        return np.maximum(p, self.c * np.asarray(self.m.light(base.with_night(rows)), float))


def fit(dev_train, growth_train):
    return Model(dev_train, growth_train)
