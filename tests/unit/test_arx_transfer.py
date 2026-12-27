import numpy as np
import pytest
from numpy.polynomial.polynomial import polyval
from scipy.signal import lfilter

from pydaq.utils.arx_transfer import arx_coefficients, inverse_bilinear


def test_arx_transfer_matches_the_incremental_response_with_offset_and_sparse_lags():
    numerator, denominator = arx_coefficients(
        [[0], [1002], [2003], [1001], [2001]],
        [2.5, -0.1, -0.2, 0.5, 0.35],
    )
    np.testing.assert_array_equal(numerator, [0, 0.35, 0, -0.2])
    np.testing.assert_array_equal(denominator, [1, -0.5, 0.1])

    def response(u):
        y = np.zeros_like(u)
        for k in range(3, len(u)):
            y[k] = 2.5 + 0.5 * y[k - 1] - 0.1 * y[k - 2] + 0.35 * u[k - 1] - 0.2 * u[k - 3]
        return y

    impulse = np.zeros(18)
    impulse[3] = 1
    np.testing.assert_allclose(
        response(impulse) - response(np.zeros_like(impulse)),
        lfilter(numerator, denominator, impulse),
        atol=1e-14,
    )


@pytest.mark.parametrize(
    ("codes", "theta", "error"),
    [
        ([[0], [1001], [2001]], [1, 0.5, 0], "no input terms"),
        ([[3001]], [1], "single-input ARX"),
        ([[2001, 1001]], [1], "single-input ARX"),
        ([[2001]], [np.inf], "finite"),
    ],
)
def test_arx_transfer_declines_inapplicable_models(codes, theta, error):
    with pytest.raises(ValueError, match=error):
        arx_coefficients(codes, theta)


def test_inverse_bilinear_given_first_order_delayed_arx():
    numerator, denominator = inverse_bilinear([0, 0.3], [1, -0.5], 0.1)
    np.testing.assert_allclose(numerator, [4, -0.2])
    np.testing.assert_allclose(denominator, [20 / 3, 1])


def test_inverse_bilinear_matches_discrete_response_at_mapped_points():
    b, a = [0, 0, 0.8, -0.1], [1, -0.3, 0.04]
    ts = 0.017
    bs, a_s = inverse_bilinear(b, a, ts)
    s = np.array([0, 2, -2 + 3j, 150j, 750j, 2000j])
    q = (1 - s * ts / 2) / (1 + s * ts / 2)
    np.testing.assert_allclose(polyval(s, bs) / polyval(s, a_s), polyval(q, b) / polyval(q, a))


@pytest.mark.parametrize(
    ("b", "a", "expected_b", "expected_a"),
    [
        ([0, 1], [1, -1], [5, -0.5], [0, 1]),  # Integrator.
        ([1, 1], [1, -0.5], [40 / 3], [10 / 3, 1]),  # Zero at z=-1 maps to infinity.
        ([1], [1, 1], [0.5, 0.05], [1]),  # Pole at z=-1 gives an improper equivalent.
        ([0, 1], [1, -1.5], [4, -0.4], [-2, 1]),  # Unstable pole is retained.
    ],
)
def test_inverse_bilinear_preserves_degree_changes_and_poles(b, a, expected_b, expected_a):
    numerator, denominator = inverse_bilinear(b, a, 0.2)
    np.testing.assert_allclose(numerator, expected_b)
    np.testing.assert_allclose(denominator, expected_a)


def test_inverse_bilinear_preserves_a_pole_near_nyquist():
    coefficient = np.nextafter(1.0, 0.0)
    _, denominator = inverse_bilinear([1], [1, coefficient], 0.2)
    assert len(denominator) == 2
    assert -denominator[0] == pytest.approx(-10 * (1 + coefficient) / (1 - coefficient))


@pytest.mark.parametrize("period", [None, 0, -1, np.nan, np.inf])
def test_inverse_bilinear_requires_positive_finite_period(period):
    with pytest.raises(ValueError, match="sample period"):
        inverse_bilinear([0, 1], [1, -0.5], period)


@pytest.mark.parametrize(
    "numerator, denominator, reason",
    [
        ([1.0], [0.0], "nonzero denominator"),
        ([1.0e300], [1.0e-100], "numeric range"),
        ([1.0e-300], [1.0e100], "numeric range"),
    ],
)
def test_unrepresentable_transfer_coefficients(numerator, denominator, reason):
    with pytest.raises(ValueError, match=reason):
        inverse_bilinear(numerator, denominator, 0.04)
