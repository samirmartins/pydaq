import numpy as np
import pytest


def test_imported_curve_preserves_the_users_order_and_splits_distinct_points(tmp_path):
    from pydaq.utils.static_identification import StaticCurve

    path = tmp_path / "descending.csv"
    u = np.linspace(4, 1, 12)
    y = 1 + 0.4 * u
    np.savetxt(path, np.column_stack((u, y)), delimiter=",", header="input,output", comments="")
    curve = StaticCurve.from_file(path)
    training, validation = curve.indices()
    np.testing.assert_array_equal(curve.samples[:, 0], u)
    assert np.ptp(curve.samples[validation, 0]) > 0
    assert not set(training).intersection(validation)
    assert not curve.samples.flags.writeable

    paired = curve.pair_training(90)
    assert paired.shape == (90, 2)
    assert np.all(np.diff(paired[:, 0]) < 0)
    np.testing.assert_allclose(paired[:, 1], 1 + 0.4 * paired[:, 0])
    np.testing.assert_array_equal(paired[[0, -1]], curve.samples[training[[0, -1]], :2])


def test_held_out_static_outputs_do_not_change_the_merr_training_curve():
    from pydaq.utils.static_identification import StaticCurve

    u = np.linspace(1, 4, 16)
    first = StaticCurve(np.column_stack((u, u**2)), "Imported")
    changed = first.samples.copy()
    changed[first.indices()[1], 1] *= -10
    second = StaticCurve(changed, "Imported")
    np.testing.assert_array_equal(first.pair_training(80), second.pair_training(80))


def test_theoretical_curve_includes_the_analytic_static_gain():
    from pydaq.utils.static_identification import StaticCurve

    curve = StaticCurve.from_polynomial([1.0, 0.3, -0.1], 0.5, 4.0, 31)
    assert curve.source == "Theoretical"
    u, y, gain = curve.samples.T
    np.testing.assert_allclose(y, 1 + 0.3 * u - 0.1 * u**2)
    np.testing.assert_allclose(gain, 0.3 - 0.2 * u)


@pytest.mark.parametrize(
    "kind, message",
    [
        ("short", "four"),
        ("repeated", "one operating branch"),
        ("nan", "finite"),
    ],
)
def test_refuses_unusable_curves(kind, message):
    from pydaq.utils.static_identification import StaticCurve

    samples = np.column_stack((np.arange(8.0), np.arange(8.0) / 2))
    if kind == "short":
        samples = samples[:3]
    elif kind == "repeated":
        samples[3] = samples[2]
    elif kind == "nan":
        samples[3, 1] = np.nan
    with pytest.raises(ValueError, match=message):
        StaticCurve(samples, "Imported")


def test_constant_static_response_is_allowed_when_inputs_vary():
    from pydaq.utils.static_identification import StaticCurve

    curve = StaticCurve(np.column_stack((np.arange(6.0), np.ones(6))), "Imported")
    np.testing.assert_array_equal(curve.pair_training(10)[:, 1], 1.0)


@pytest.mark.parametrize(
    "changes, reason",
    [
        (dict(low=np.nan), "finite"),
        (dict(high=6), "within"),
        (dict(tolerance=0), "positive"),
        (dict(points=3), "operating points"),
        (dict(branch="descending"), "return sweep"),
        (dict(min_hold=0.1, max_hold=0.2), "three settling windows"),
    ],
)
def test_unusable_sweep_refused_before_output(changes, reason):
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match=reason):
        StaticSweepSettings(**changes).plan(0.05, arduino=True)


@pytest.mark.parametrize(
    "period, settling",
    [
        (0.1, 0.05),
        (0.5, 0.15),
        (1.0, 0.05),
    ],
)
def test_auto_hold_covers_sample_period_and_settling_windows(period, settling):
    from pydaq.utils.static_identification import StaticSweepSettings

    tuned = StaticSweepSettings(auto_hold=True).with_settling_time(settling, period)
    sweep = tuned.plan(period, arduino=True)

    assert tuned.max_hold >= period
    assert tuned.max_hold >= (3 * sweep.window - 1) * period


@pytest.mark.parametrize("period", [0.0, -0.1, np.nan, np.inf])
def test_auto_hold_requires_a_finite_positive_period(period):
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match="Sample period"):
        StaticSweepSettings(auto_hold=True).with_settling_time(0.1, period)


def test_auto_hold_plan_covers_the_sample_period_without_a_probe_measurement():
    from pydaq.utils.static_identification import StaticSweepSettings

    sweep = StaticSweepSettings(auto_hold=True).plan(2.0, arduino=False)

    assert sweep.window == 2
    assert sweep.settings.max_hold == pytest.approx(10.0)


def test_manual_hold_still_refuses_an_incompatible_maximum_hold():
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match="three settling windows"):
        StaticSweepSettings().plan(2.0, arduino=False)


def test_settling_hold_duration_stays_time_based_across_sample_periods():
    from pydaq.utils.static_identification import StaticSweepSettings

    # Across a 20x change in sample period, settling time at a constant plateau stays close to min_hold.
    settled_times = []
    for period in (0.005, 0.01, 0.05, 0.1):
        sweep = StaticSweepSettings(low=1.0, high=4.0, points=4, min_hold=0.8, max_hold=4.0).plan(
            period, arduino=False
        )
        k = 0
        while not sweep.ready and k < 500:
            sweep.observe(k * period, sweep.current, 2.0)
            k += 1
        assert sweep.ready
        settled_times.append(sweep.points[0].settled_at_s)
    assert all(0.79 <= elapsed <= 0.95 for elapsed in settled_times)


@pytest.mark.parametrize(
    "arduino,rail,measured",
    [
        (True, 5.0, 5.0),
        (True, 0.0, 0.002),
        (False, 10.0, 9.9995),
        (False, -10.0, -9.9995),
    ],
)
def test_rail_level_equilibrium_is_recorded_and_flagged_without_aborting(arduino, rail, measured):
    from pydaq.utils.static_identification import StaticSweepSettings

    sweep = StaticSweepSettings(low=0.0, high=5.0, points=4, return_sweep=True).plan(
        0.05, arduino=arduino
    )
    for k in range(24):
        sweep.observe(0.05 * k, sweep.current, 2.5)
    assert sweep.ready and not sweep.saturated_points
    sweep.advance()

    applied = float(sweep.current)
    for k in range(24, 48):
        sweep.observe(0.05 * k, applied, measured)
    assert sweep.ready
    assert len(sweep.points) == 2
    assert sweep.points[-1].output_v == pytest.approx(measured)
    assert len(sweep.saturated_points) == 1
    assert sweep.saturated_points[0] == sweep.points[-1]


def test_unity_gain_ascending_and_descending_sweep_completes_through_rail_endpoints():
    from pydaq.utils.static_identification import StaticSweepSettings

    sweep = StaticSweepSettings(
        low=0.0, high=5.0, points=4, min_hold=0.4, max_hold=2.0, return_sweep=True
    ).plan(0.05, arduino=True)
    t = 0.0
    while not sweep.done:
        level = float(sweep.current)
        for _ in range(30):
            sweep.observe(t, level, level)
            t += 0.05
            if sweep.ready:
                break
        assert sweep.ready
        if not sweep.done:
            sweep.advance()
    assert len(sweep.points) == 7
    assert len(sweep.saturated_points) >= 2
    assert sweep.curve("ascending").samples[-1, 1] == pytest.approx(5.0)
    assert sweep.curve("descending").samples[-1, 1] == pytest.approx(0.0)


def test_stable_point_away_from_rails_is_not_flagged_as_saturated():
    from pydaq.utils.static_identification import StaticSweepSettings

    sweep = StaticSweepSettings(low=1.0, high=4.0, points=4).plan(0.05, arduino=True)
    for k in range(24):
        sweep.observe(0.05 * k, sweep.current, 1.0)
    assert sweep.ready
    sweep.advance()
    for k in range(24, 48):
        sweep.observe(0.05 * k, sweep.current, 4.8)
    assert sweep.ready
    assert len(sweep.points) == 2
    assert sweep.points[-1].output_v == pytest.approx(4.8)
    assert not sweep.saturated_points


def test_observe_respects_min_hold_three_windows_and_max_hold():
    from pydaq.utils.static_identification import StaticSweepSettings

    # With period=0.1 and min_hold=0.5, window=2 so 3*window=6 samples (elapsed 0.5 s).
    sweep = StaticSweepSettings(low=1.0, high=4.0, points=4, min_hold=0.5, max_hold=2.0).plan(
        0.1, arduino=False
    )
    assert sweep.window == 2
    for k in range(5):
        sweep.observe(0.1 * k, sweep.current, 1.5)
    assert not sweep.ready
    sweep.observe(0.5, sweep.current, 1.5)
    assert sweep.ready

    # On the next level, an unchanged output waits until max_hold before being accepted.
    sweep.advance()
    for k in range(20):
        sweep.observe(0.1 * k, sweep.current, 1.5)
    assert not sweep.ready
    sweep.observe(2.0, sweep.current, 1.5)
    assert sweep.ready
    assert len(sweep.points) == 2


def test_static_comparison_requires_measured_points_inside_the_theory_domain(tmp_path):
    from pydaq.utils.static_identification import StaticCurve, compare_theory_to_measurements

    with pytest.raises(ValueError, match="Could not read"):
        StaticCurve.from_file(tmp_path / "missing.csv")
    with pytest.raises(ValueError, match="columns"):
        StaticCurve(np.ones((5, 4)), "Measured")
    with pytest.raises(ValueError, match="polynomial"):
        StaticCurve.from_polynomial([1, np.inf], 0, 2, 8)
    measured = StaticCurve(np.column_stack((np.arange(6), np.arange(6) ** 2)), "Measured")
    with pytest.raises(ValueError, match="theoretical"):
        compare_theory_to_measurements(measured, measured)
    theory = StaticCurve.from_polynomial([0.0, 0.0, 1.0], 1, 4, 8)
    with pytest.raises(ValueError, match="domain"):
        compare_theory_to_measurements(theory, measured)
