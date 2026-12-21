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
