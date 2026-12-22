import math

import pytest

from pydaq.utils.prbs_design import design_prbs
from pydaq.utils.signals import Signal
from pydaq.utils.timing import sample_count


def test_design_fits_two_complete_periods_to_the_sampling_grid():
    design = design_prbs(1.2, 4.8, 0.04, 20, periods=2)
    assert (design.bits, design.samples_per_bit, design.period_samples, design.samples) == (5, 6, 186, 372)
    assert design.bit_duration == pytest.approx(0.24)
    assert design.duration == pytest.approx(14.88)
    assert sample_count(design.last_sample_time, design.sample_period) == design.samples
    sequence = Signal(design.bits, 100, design.samples_per_bit).prbs_final(design.samples, 5)
    assert sequence[:186] == sequence[186:]


def test_design_respects_both_exact_duration_boundaries():
    design = design_prbs(1.2, 1.8, 0.12, 3.6, periods=2)
    assert design.duration == pytest.approx(3.6)
    assert design.samples == 30


def test_design_uses_supported_register_orders_and_enough_estimation_samples():
    design = design_prbs(1.2, 30, 0.04, 250, periods=2, min_period_samples=1000)
    assert design.bits == 9  # The generator has no eight-bit entry.
    assert design.period_samples >= 1000
    assert design.period_samples * design.sample_period >= 30


def test_no_sample_multiple_reports_a_sampling_problem():
    with pytest.raises(ValueError, match="sample period"):
        design_prbs(1.2, 4.8, 0.5, 20)


def test_short_budget_reports_the_minimum_viable_collection():
    with pytest.raises(ValueError, match="at least .* s"):
        design_prbs(1.2, 4.8, 0.04, 2, periods=2)


@pytest.mark.parametrize("parameters", [
    (math.nan, 4.8, 0.04, 20),
    (1.2, 4.8, 0, 20),
    (1.2, 4.8, 0.04, math.inf),
    (1.2, -1, 0.04, 20),
])
def test_design_rejects_invalid_times(parameters):
    with pytest.raises(ValueError, match="finite and positive"):
        design_prbs(*parameters)


def test_design_limits_memory_before_generating_a_sequence():
    with pytest.raises(ValueError, match="sample limit"):
        design_prbs(10, 100, 0.001, 1000, max_samples=10000)


def test_unattainable_periods_are_rejected_before_generation():
    with pytest.raises(ValueError, match="positive integers"):
        design_prbs(1., 4., .04, 10., periods=1.5)
    with pytest.raises(ValueError, match="No supported"):
        design_prbs(1., 1e8, .04, 1e9)


@pytest.mark.parametrize("contents", ['{"schema":"another-app"}', '{'])
def test_manual_recording_does_not_replace_unrecognized_metadata(tmp_path, contents):
    from pydaq.utils.prbs_design import save_prbs_record

    file = tmp_path / "prbs_design.json"
    file.write_text(contents, encoding="utf-8")
    save_prbs_record(tmp_path, None)
    assert file.read_text(encoding="utf-8") == contents
