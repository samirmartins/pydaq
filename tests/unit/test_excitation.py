import numpy as np
import pytest

from pydaq.utils.excitation import generate_excitation


@pytest.mark.parametrize("samples", [0, 4, 14, 35])
def test_shared_generator_preserves_manual_prbs(samples):
    from pydaq.utils.signals import Signal

    waveform = generate_excitation(
        "prbs", samples, 0.04, bits=3, seed=1, samples_per_bit=2, low=1, high=3
    )
    legacy = Signal(3, 1, 2)
    np.testing.assert_array_equal(waveform.values, legacy.prbs_final(samples, 3, 1))
    assert waveform.block_samples == 14


def test_short_prbs_preview_does_not_expand_unused_holds(monkeypatch):
    from pydaq.utils.signals import Signal

    expected = Signal(10, 123, 7).prbs_final(25, 5)
    original = Signal.prbs_final

    def check_prefix(signal, cycles, ao_max, ao_min):
        assert len(signal.sinal_prbs) <= cycles + signal.prbs_var_tb - 1
        return original(signal, cycles, ao_max, ao_min)

    monkeypatch.setattr(Signal, "prbs_final", check_prefix)
    wave = generate_excitation(
        "prbs", 25, 0.04, bits=10, seed=123, samples_per_bit=7, low=0, high=5
    )
    assert wave.block_samples == 1023 * 7
    np.testing.assert_array_equal(wave.values, expected)


def test_shared_generator_respects_the_exact_count_of_a_prbs_design():
    from pydaq.utils.prbs_design import design_prbs

    plan = design_prbs(1.2, 4.8, 0.04, 20, periods=2)
    waveform = generate_excitation(
        "prbs",
        plan.samples,
        plan.sample_period,
        bits=plan.bits,
        seed=1,
        samples_per_bit=plan.samples_per_bit,
        low=0,
        high=5,
    )
    np.testing.assert_array_equal(
        waveform.values[: plan.period_samples], waveform.values[plan.period_samples :]
    )
    assert waveform.block_samples == plan.period_samples


def test_aprbs_reserves_a_transition_when_only_two_minimum_holds_fit():
    wave = generate_excitation(
        "aprbs", 10, 0.01, low=0, high=5, base=2.5, min_hold=0.05, max_hold=0.2, seed=3
    )
    assert len(wave.values) == 10
    assert np.all(wave.values[:5] == 2.5)
    assert np.all(wave.values[5:] == wave.values[5])
    assert wave.values[5] != 2.5


def test_aprbs_uses_reproducible_random_levels_and_integer_holding_times():
    options = dict(low=-1, high=2, base=0, min_hold=0.03, max_hold=0.07, seed=19)
    a = generate_excitation("aprbs", 200, 0.01, **options)
    b = generate_excitation("aprbs", 200, 0.01, **options)
    np.testing.assert_array_equal(a.values, b.values)
    transitions = np.flatnonzero(np.diff(a.values)) + 1
    holds = np.diff(np.r_[0, transitions])
    assert min(holds) >= 3 and max(holds) <= 7
    assert len(set(holds)) > 1
    assert -1 <= np.min(a.values) < np.max(a.values) <= 2
    assert a.values[0] == 0 and a.block_samples is None


def test_ternary_has_three_actual_levels_and_respects_its_clock():
    wave = generate_excitation("ternary", 40, 0.01, low=-1, middle=0.5, high=2, hold=0.04, seed=3)
    assert set(wave.values) == {-1, 0.5, 2}
    assert np.all(np.diff(wave.values.reshape(-1, 4), axis=1) == 0)
    with pytest.raises(ValueError, match="distinct"):
        generate_excitation("ternary", 40, 0.01, low=-1, middle=2, high=2, hold=0.04, seed=3)


def test_multisine_produces_coherent_tones_and_only_complete_periods():
    wave = generate_excitation(
        "multisine",
        249,
        0.01,
        period=1,
        frequencies=[2, 7],
        amplitudes=[0.4, 0.25],
        phases=[10, 60],
        bias=1,
        seed=4,
    )
    assert wave.block_samples == 100 and len(wave.values) == 200
    np.testing.assert_array_equal(wave.values[:100], wave.values[100:])
    spectrum = np.abs(np.fft.rfft(wave.values[:100] - 1)) / 50
    np.testing.assert_allclose(spectrum[[2, 7]], [0.4, 0.25])
    assert np.count_nonzero(spectrum > 1e-9) == 2


@pytest.mark.parametrize("sweep", ["linear", "logarithmic"])
def test_chirp_respects_its_phase_law_and_uses_complete_sweeps(sweep):
    wave = generate_excitation(
        "chirp", 230, 0.01, start=2, end=8, sweep=sweep, duration=1, amplitude=0.5, bias=1
    )
    assert wave.block_samples == 100 and len(wave.values) == 200
    t = np.arange(100) * 0.01
    rate = np.log(4)
    phase_cycles = 2 * t + 3 * t**2 if sweep == "linear" else 2 * np.expm1(rate * t) / rate
    np.testing.assert_allclose(wave.values[:100], 1 + 0.5 * np.sin(2 * np.pi * phase_cycles))
    np.testing.assert_array_equal(wave.values[:100], wave.values[100:])


def test_band_limited_noise_matches_the_band_and_rms():
    wave = generate_excitation(
        "band_limited_noise", 200, 0.01, low_frequency=3, high_frequency=9, rms=0.4, bias=2, seed=20
    )
    residual = wave.values - 2
    assert np.sqrt(np.mean(residual**2)) == pytest.approx(0.4)
    frequency = np.fft.rfftfreq(len(residual), 0.01)
    spectrum = np.abs(np.fft.rfft(residual))
    assert np.max(spectrum[(frequency < 3) | (frequency > 9)]) < 1e-9
    assert wave.block_samples is None


def test_double_pulse_has_the_exact_order_and_returns_to_baseline():
    wave = generate_excitation(
        "double_pulse",
        19,
        0.1,
        base=1,
        first_level=3,
        second_level=0.5,
        lead=0.2,
        first=0.3,
        gap=0.1,
        second=0.2,
        tail=0.2,
    )
    np.testing.assert_array_equal(wave.values, [1, 1, 3, 3, 3, 1, 0.5, 0.5, 1, 1])
    assert wave.block_samples == 10


def test_frequencies_beyond_nyquist_and_blocks_beyond_the_budget_are_rejected():
    params = dict(start=2, end=50, sweep="linear", duration=1, amplitude=0.5, bias=1)
    with pytest.raises(ValueError, match="Nyquist"):
        generate_excitation("chirp", 100, 0.01, **params)
    params["end"] = 8
    with pytest.raises(ValueError, match="complete"):
        generate_excitation("chirp", 99, 0.01, **params)


@pytest.mark.parametrize(
    "pwm, level, count",
    [
        ("floor", 37 * 5 / 255, 36),
        ("round", 15.5 * 5 / 255, 16),
    ],
)
def test_excitation_preview_matches_the_actual_arduino_pwm_conversion(pwm, level, count):
    from pydaq.utils.excitation import prepare_excitation

    options = dict(low=level, middle=2.5, high=4.5, hold=0.12, seed=19)
    wave = prepare_excitation("ternary", 0.04, 8, options, (0, 5), pwm=pwm)
    np.testing.assert_array_equal(wave.applied[wave.values == level], count * 5 / 255)


@pytest.mark.parametrize(
    "kind, options, message",
    [
        ("unknown", {}, "Unknown excitation"),
        ("aprbs", dict(low=0, high=1, base=2, min_hold=0.1, max_hold=1, seed=7), "baseline"),
        ("aprbs", dict(low=0, high=1, base=0, min_hold=0.6, max_hold=1, seed=7), "two APRBS holds"),
        ("ternary", dict(low=0, middle=1, high=2, hold=np.nan, seed=1), "positive"),
        ("ternary", dict(low=0, middle=1, high=2, hold=0.001, seed=1), "one sample"),
        ("ternary", dict(low=0, middle=1, high=2, hold=0.4, seed=1), "three ternary"),
        (
            "chirp",
            dict(start=1, end=1, sweep="linear", duration=1, amplitude=1, bias=0),
            "distinct",
        ),
        (
            "band_limited_noise",
            dict(low_frequency=0.1, high_frequency=0.4, rms=0.1, bias=0, seed=4),
            "resolve",
        ),
        (
            "double_pulse",
            dict(
                base=1,
                first_level=1,
                second_level=2,
                lead=0.1,
                first=0.2,
                gap=0.1,
                second=0.2,
                tail=0.1,
            ),
            "differ",
        ),
    ],
)
def test_infeasible_signal_is_rejected_before_collection(kind, options, message):
    with pytest.raises(ValueError, match=message):
        generate_excitation(kind, 10, 0.1, **options)


@pytest.mark.parametrize(
    "frequencies, amplitudes, phases, message",
    [
        ([1], [], None, "matching"),
        ([1.5], [0.1], None, "grid"),
        ([1, 1], [0.1, 0.2], None, "distinct"),
        ([1, 2], [0.1, 0.2], [0], "phase"),
    ],
)
def test_multisine_needs_distinct_bins_and_matching_tones(frequencies, amplitudes, phases, message):
    with pytest.raises(ValueError, match=message):
        generate_excitation(
            "multisine",
            100,
            0.01,
            period=1,
            frequencies=frequencies,
            amplitudes=amplitudes,
            phases=phases,
            bias=0,
            seed=1,
        )


def test_grid_and_voltage_checks_include_rounded_pwm_limits():
    from pydaq.utils.excitation import prepare_excitation

    levels = dict(low=0.1, middle=1.0, high=2.0, hold=0.1, seed=1)
    with pytest.raises(ValueError, match="budget"):
        generate_excitation("ternary", 0, 0.1, **levels)
    with pytest.raises(ValueError, match="period"):
        prepare_excitation("ternary", 0, 1, levels, (0, 5))
    with pytest.raises(ValueError, match="reserves"):
        prepare_excitation("ternary", 0.1, 1, levels, (0, 5), prefix=-1)
    with pytest.raises(ValueError, match="output limits"):
        prepare_excitation("ternary", 0.1, 1, levels, (0, 1))
    with pytest.raises(ValueError, match="effective PWM"):
        prepare_excitation("ternary", 0.1, 1, levels, (0.1, 5), pwm="floor")
    with pytest.raises(ValueError, match="remain distinct"):
        prepare_excitation("ternary", 0.1, 1, dict(levels, middle=0.101), (0, 5), pwm="floor")
    with pytest.raises(ValueError, match="more than one"):
        prepare_excitation(
            "prbs",
            0.1,
            1,
            dict(low=1, high=1.001, bits=3, samples_per_bit=1, seed=2),
            (0, 5),
            pwm="floor",
        )


def test_inconsistent_experiment_cannot_be_partitioned_fitted_or_saved(tmp_path):
    from pydaq.utils.excitation import (
        excitation_split,
        save_excitation_record,
        validate_ddc_samples,
        validate_instrument_regression,
    )

    u = np.arange(20.0)
    with pytest.raises(ValueError, match="percentage"):
        excitation_split(u, 0, 100)
    with pytest.raises(ValueError, match="finite"):
        validate_ddc_samples(u, u, np.full_like(u, np.nan), len(u), 1.0, 2, 2)
    with pytest.raises(ValueError, match="non-finite"):
        validate_instrument_regression(u[:, None], np.full((20, 1), np.nan))
    with pytest.raises(ValueError, match="metadata"):
        save_excitation_record(tmp_path, {"recorded_samples": 21}, u, u, u, u)
    assert not (tmp_path / "excitation.dat").exists()
