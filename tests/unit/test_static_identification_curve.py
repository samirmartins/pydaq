import numpy as np
import pytest


def test_imported_curve_preserves_the_users_order_and_splits_distinct_points(tmp_path):
    from pydaq.utils.static_identification import StaticCurve

    path = tmp_path / "descending.csv"
    u = np.linspace(4, 1, 12)
    y = 1 + .4 * u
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
    np.testing.assert_allclose(paired[:, 1], 1 + .4 * paired[:, 0])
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

    curve = StaticCurve.from_polynomial([1., .3, -.1], .5, 4., 31)
    assert curve.source == "Theoretical"
    u, y, gain = curve.samples.T
    np.testing.assert_allclose(y, 1 + .3*u - .1*u**2)
    np.testing.assert_allclose(gain, .3 - .2*u)


@pytest.mark.parametrize("kind, message", [
    ("short", "four"),
    ("repeated", "one operating branch"),
    ("nan", "finite"),
])
def test_refuses_unusable_curves(kind, message):
    from pydaq.utils.static_identification import StaticCurve

    samples = np.column_stack((np.arange(8.), np.arange(8.) / 2))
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

    curve = StaticCurve(np.column_stack((np.arange(6.), np.ones(6))), "Imported")
    np.testing.assert_array_equal(curve.pair_training(10)[:, 1], 1.)


@pytest.mark.parametrize("changes, reason", [
    (dict(low=np.nan), "finite"), (dict(high=6), "within"), (dict(tolerance=0), "positive"),
    (dict(points=3), "operating points"), (dict(branch="descending"), "return sweep"),
    (dict(min_hold=.1, max_hold=.2), "three settling windows"),
])
def test_unusable_sweep_refused_before_output(changes, reason):
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match=reason):
        StaticSweepSettings(**changes).plan(.05, arduino=True)


@pytest.mark.parametrize("period, settling", [
    (0.1, 0.05),
    (0.5, 0.15),
    (1.0, 0.05),
])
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

    sweep = StaticSweepSettings(auto_hold=True).plan(1.0, arduino=False)

    assert sweep.window == 4
    assert sweep.settings.max_hold == pytest.approx(11.0)


def test_manual_hold_still_refuses_an_incompatible_maximum_hold():
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match="three settling windows"):
        StaticSweepSettings().plan(1.0, arduino=False)


def test_saturation_is_not_another_equilibrium():
    from pydaq.utils.static_identification import StaticSweepSettings

    sweep = StaticSweepSettings(points=4).plan(.05, arduino=True)
    for k in range(24):
        sweep.observe(.05 * k, sweep.current, 1.)
    assert sweep.ready
    sweep.advance()
    with pytest.raises(ValueError, match="saturated"):
        for k in range(24, 48):
            sweep.observe(.05 * k, sweep.current, 5.)
    assert len(sweep.points) == 1


def test_static_comparison_requires_measured_points_inside_the_theory_domain(tmp_path):
    from pydaq.utils.static_identification import StaticCurve, compare_theory_to_measurements

    with pytest.raises(ValueError, match="Could not read"):
        StaticCurve.from_file(tmp_path / "missing.csv")
    with pytest.raises(ValueError, match="columns"):
        StaticCurve(np.ones((5, 4)), "Measured")
    with pytest.raises(ValueError, match="polynomial"):
        StaticCurve.from_polynomial([1, np.inf], 0, 2, 8)
    measured = StaticCurve(np.column_stack((np.arange(6), np.arange(6)**2)), "Measured")
    with pytest.raises(ValueError, match="theoretical"):
        compare_theory_to_measurements(measured, measured)
    theory = StaticCurve.from_polynomial([0., 0., 1.], 1, 4, 8)
    with pytest.raises(ValueError, match="domain"):
        compare_theory_to_measurements(theory, measured)
