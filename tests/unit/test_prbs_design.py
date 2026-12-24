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


def test_suggest_prbs_timing_returns_no_suggestion_when_user_settings_match_plan():
    from pydaq.utils.prbs_design import suggest_prbs_timing

    # 14.88 s matches the exact 2-period PRBS duration for tau=1.2, settling=4.8, ts=0.04.
    result = suggest_prbs_timing(1.2, 4.8, 0.04, 14.88, periods=2)
    assert not result.needs_suggestion
    assert result.plan == result.suggested_plan == result.fallback_plan
    assert result.suggested_period == pytest.approx(0.04)
    assert result.suggested_duration == pytest.approx(14.88)


def test_suggest_prbs_timing_offers_suggestion_when_user_duration_exceeds_prbs_periods():
    from pydaq.utils.prbs_design import suggest_prbs_timing

    result = suggest_prbs_timing(1.2, 4.8, 0.04, 20.0, periods=2)
    assert result.needs_suggestion
    assert result.plan is not None
    assert result.suggested_period == pytest.approx(0.04)
    assert result.suggested_duration == pytest.approx(result.plan.duration)
    assert result.suggested_duration < 20.0
    assert "duration" in result.reason.lower()


def test_suggest_prbs_timing_uses_larger_bits_to_fill_long_duration_and_reports_exact_duration():
    from pydaq.utils.prbs_design import suggest_prbs_timing

    # Real user plant: tau=0.04637 s, settling=0.1498 s, user Ts=1.0 s, session=100 s.
    # 11 bits is the largest supported PRBS_TAPS order whose 2 periods (40.94 s) fit inside 100 s.
    result = suggest_prbs_timing(0.04637, 0.1498, 1.0, 100.0, periods=2, min_sample_period=0.001)
    assert result.needs_suggestion
    assert result.suggested_period == pytest.approx(0.01)
    assert result.suggested_plan.bits == 11
    assert result.suggested_duration == pytest.approx(result.suggested_plan.duration)
    assert result.suggested_duration <= 100.0
    assert "duration" in result.reason.lower()



def test_suggest_prbs_timing_recommends_longer_duration_when_session_is_too_short():
    from pydaq.utils.prbs_design import suggest_prbs_timing

    result = suggest_prbs_timing(1.2, 4.8, 0.04, 5.0, periods=2)
    assert result.needs_suggestion
    assert result.plan is None
    assert result.suggested_period == pytest.approx(0.04)
    assert result.suggested_duration > 5.0
    assert result.suggested_plan.duration <= result.suggested_duration + 1e-9
    assert result.fallback_plan.sample_period == pytest.approx(0.04)
    assert "duration" in result.reason.lower()


def test_suggest_prbs_timing_recommends_faster_sampling_when_ts_exceeds_tau_rule():
    from pydaq.utils.prbs_design import suggest_prbs_timing

    result = suggest_prbs_timing(0.3, 1.2, 0.2, 10.0, periods=2, min_sample_period=0.001)
    assert result.needs_suggestion
    assert result.plan is None
    assert 0.001 <= result.suggested_period <= 0.3 / 3
    assert result.suggested_plan.sample_period == pytest.approx(result.suggested_period)
    assert result.fallback_plan.sample_period == pytest.approx(0.2)
    assert "sample period" in result.reason.lower()


def test_suggest_prbs_timing_uses_singular_grammar_and_uppercase_prbs():
    from pydaq.utils.prbs_design import suggest_prbs_timing

    one_period = suggest_prbs_timing(0.0467, 0.1499, 0.01, 3.0, periods=1)
    assert "1 complete PRBS period needs" in one_period.reason
    assert "period(s)" not in one_period.reason

    combined = suggest_prbs_timing(0.0467, 0.1499, 0.02, 2.0, periods=1, min_sample_period=0.001)
    assert "PRBS" in combined.reason
    assert "prbs" not in combined.reason
    assert "period(s)" not in combined.reason

