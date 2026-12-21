import numpy as np
import pytest

from pydaq.utils.excitation import generate_excitation


@pytest.mark.parametrize("samples", [4, 14, 35])
def test_shared_generator_preserves_manual_prbs(samples):
    from pydaq.utils.signals import Signal

    waveform = generate_excitation("prbs", samples, 0.04, bits=3, seed=1, samples_per_bit=2, low=1, high=3)
    legacy = Signal(3, 1, 2)
    np.testing.assert_array_equal(waveform.values, legacy.prbs_final(samples, 3, 1))
    assert waveform.block_samples == 14


def test_shared_generator_respects_the_exact_count_of_a_prbs_design():
    from pydaq.utils.prbs_design import design_prbs

    plan = design_prbs(1.2, 4.8, 0.04, 20, periods=2)
    waveform = generate_excitation("prbs", plan.samples, plan.sample_period, bits=plan.bits, seed=1,
                                   samples_per_bit=plan.samples_per_bit, low=0, high=5)
    np.testing.assert_array_equal(waveform.values[:plan.period_samples], waveform.values[plan.period_samples:])
    assert waveform.block_samples == plan.period_samples
