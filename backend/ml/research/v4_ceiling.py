"""Registry D.bx (2026-12-12): gate-free ceiling. dev.32 with EVERY monotone physics constraint switched off (all of them go
through sklearn's HistGradientBoostingClassifier); the leakage gate (no benchmark, Red Flag or fire-derived inputs) stays.
Question: is the 06:00 Burning Index PR-AUC tie caused by the physics gates? Diagnostic only; never shipped."""
import functools
import inspect

from sklearn.ensemble import HistGradientBoostingClassifier as _H

_init = _H.__init__


@functools.wraps(_init)
def _free(self, *a, **k):
    k["monotonic_cst"] = None
    _init(self, *a, **k)


_free.__signature__ = inspect.signature(_init)
_H.__init__ = _free

from ml.research.v4_dev32 import fit  # noqa: E402,F401  (imported after the patch)

assert _H(monotonic_cst=[1]).monotonic_cst is None  # self-check: constraints are really off
