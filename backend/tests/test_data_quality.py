import numpy as np
import pytest

from ml.data_quality import PSI_THRESHOLD, psi


@pytest.mark.parametrize("offset", [-1000, 1000])
def test_drift_counts_observations_beyond_reference_range(offset):
    reference = np.arange(100)
    recent = np.concatenate([reference, reference + offset])
    assert psi(reference, recent) > PSI_THRESHOLD
    assert psi(reference, recent) == pytest.approx(psi(reference, recent.clip(0, 99)))


def test_unchanged_distribution_including_extremes_is_stable():
    reference = np.arange(100)
    assert psi(reference, np.tile(reference, 2)) == 0
