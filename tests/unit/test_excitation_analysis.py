import numpy as np
import pytest

from pydaq.utils.excitation import (
    excitation_split,
    validate_ddc_samples,
    validate_instrument_regression,
)


def test_identification_splits_complete_sweeps_after_the_discarded_prefix():
    values = np.r_[np.zeros(5), np.tile(np.arange(20), 3), [0, 1, 2]]
    assert excitation_split(values, 5, 30, block_samples=20) == (45, 65)


@pytest.mark.parametrize(
    "values, block", [(np.arange(20), 20), (np.r_[np.arange(30), np.zeros(30)], None)]
)
def test_identification_rejects_missing_sweeps_or_a_flat_validation_set(values, block):
    with pytest.raises(ValueError, match="two complete|vary"):
        excitation_split(values, 0, 50, block_samples=block)


def test_ddc_rejects_incomplete_insufficient_or_irregular_collection():
    t = np.arange(30) * 0.1
    u = np.sin(t)
    y = np.cos(t)
    validate_ddc_samples(t, u, y, 30, 0.1, 5, 2)
    with pytest.raises(ValueError, match="complete"):
        validate_ddc_samples(t[:-1], u[:-1], y[:-1], 30, 0.1, 5, 2)
    with pytest.raises(ValueError, match="instrument"):
        validate_ddc_samples(t, u, y, 30, 0.1, 15, 2)
    with pytest.raises(ValueError, match="irregular"):
        validate_ddc_samples(t + (t > 1) * 0.03, u, y, 30, 0.1, 5, 2)
    with pytest.raises(ValueError, match="vary"):
        validate_ddc_samples(t, u, y * 0, 30, 0.1, 5, 2)


def test_rank_check_uses_the_actual_instrument_projection():
    phi = np.column_stack([np.arange(10), np.arange(10) ** 2])
    validate_instrument_regression(phi, phi)
    with pytest.raises(ValueError, match="rank"):
        validate_instrument_regression(np.column_stack([phi[:, 0], phi[:, 0]]), phi)
