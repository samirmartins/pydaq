import numpy as np
import pytest
from scipy.linalg import solve_discrete_are

from pydaq.lqr_control import LQRControl

A = np.array([[0.9, 0.1], [0.0, 0.8]])
B = np.array([[0.0], [0.5]])


def gain(a, b, q, r):
    p = solve_discrete_are(a, b, q, r)
    return np.linalg.solve(b.T @ p @ b + r, b.T @ p @ a)


def lqr(tmp_path, a=A, b=B, **attrs):
    n, m = np.shape(b)
    control = LQRControl(ts=0.1, session_duration=5)
    control.A, control.B, control.Q, control.R = a, b, np.eye(n), np.eye(m)
    control.path = str(tmp_path)
    for name, value in attrs.items():
        setattr(control, name, value)
    return control


def test_gain_matches_riccati_solution(tmp_path):
    control = lqr(tmp_path)
    control._calculate_lqr_gain()
    np.testing.assert_allclose(control.K, gain(A, B, np.eye(2), np.eye(1)))
    assert np.all(np.abs(np.linalg.eigvals(A - B @ control.K)) < 1)


def test_gain_from_python_lists(tmp_path):
    control = lqr(tmp_path)
    control.A, control.B, control.Q, control.R = A.tolist(), B.tolist(), [[1, 0], [0, 1]], [[1]]
    control._calculate_lqr_gain()
    np.testing.assert_allclose(control.K, gain(A, B, np.eye(2), np.eye(1)))


def test_unstabilisable_system_warns_and_zeroes_gain(tmp_path):
    control = lqr(tmp_path, np.array([[2.0]]), np.array([[0.0]]))
    with pytest.warns(UserWarning, match="Failed to calculate"):
        control._calculate_lqr_gain()
    np.testing.assert_array_equal(control.K, [[0]])


def scalar(tmp_path, **attrs):
    return lqr(tmp_path, np.array([[0.9]]), np.array([[0.5]]), use_reference=True, **attrs)


def test_simulation_tracks_fixed_reference(tmp_path, load):
    scalar(tmp_path, x_ref=[2.0], u_eq=[0.4]).simulate_lqr()
    time = load("time.dat")
    np.testing.assert_allclose(time, np.arange(51) * 0.1, atol=1e-9)
    assert load("states.dat")[-1] == pytest.approx(2, abs=1e-3)
    assert load("control.dat")[-1] == pytest.approx(0.4, abs=1e-3)
    assert load("error.dat")[0] == -2


def test_simulation_follows_trajectory_and_holds_last_point(tmp_path, load):
    ref = [[1.0]] * 10 + [[2.0]] * 2
    u_eq = [[0.2]] * 10 + [[0.4]] * 2
    scalar(tmp_path, x_ref=ref, u_eq=u_eq).simulate_lqr()
    states = load("states.dat")
    assert states[10] == pytest.approx(1, abs=0.05) and states[-1] == pytest.approx(2, abs=1e-3)


def test_simulation_pwm_saturation(tmp_path, load):
    scalar(tmp_path, x_ref=[100.0], u_eq=[20.0], output_mode="arduino_pwm").simulate_lqr()
    assert load("control.dat").max() == 5 and load("control.dat").min() >= 0


def test_simulation_output_equation(tmp_path, load):
    scalar(tmp_path, x_ref=[2.0], u_eq=[0.4], C=[[2.0], [1.0]], D=[[0.0], [1.0]]).simulate_lqr()
    np.testing.assert_allclose(load("output.dat")[-1], [4, 2.4], atol=1e-2)


@pytest.mark.parametrize("active", ["yxeu", "u", ""])
def test_simulation_regulation_at_origin(tmp_path, load, active):
    control = lqr(tmp_path)
    control.plot_prefs = {k: k in active for k in "yxeu"}
    control.simulate_lqr()
    assert load("states.dat").shape == (51, 2) and not load("states.dat").any()


def test_simulation_needs_matrices(tmp_path):
    with pytest.warns(UserWarning, match="not defined"):
        LQRControl().simulate_lqr()


def test_dimensions_ok(tmp_path, errors):
    control = lqr(tmp_path)
    control.channels, control.ao_channels = ["a0", "a1"], ["d9"]
    assert control._check_lqr_dimensions() is True and not errors


@pytest.mark.parametrize(
    "a, b, message",
    [
        (None, None, "must be defined"),
        (np.ones((2, 3)), B, "Matrix A"),
        (np.eye(3), B, "Matrix A"),
        (A, np.ones((2, 2)), "Matrix B"),
        (A, np.ones(2), "Matrix B"),
    ],
)
def test_dimension_errors(errors, a, b, message):
    control = LQRControl()
    control.A, control.B = a, b
    control.channels, control.ao_channels = ["a0", "a1"], ["d9"]
    assert control._check_lqr_dimensions() is False and message in errors[0]


def test_single_state_1d_trajectory_and_independent_u_eq(tmp_path, load):
    """1D trajectory for n=1 state must not crash and u_eq=None must not zero x_ref (B63)."""
    control = lqr(
        tmp_path,
        A=np.array([[0.8]]),
        B=np.array([[0.2]]),
        Q=np.array([[1.0]]),
        R=np.array([[1.0]]),
        use_reference=True,
        x_ref=[1.0, 2.0, 3.0],
        u_eq=None,
        session_duration=0.2,
    )
    control.simulate_lqr()
    # At step 0, x=0 and x_ref=1.0 -> e = x - x_ref = -1.0 (not 0.0!)
    assert load("error.dat")[0] == pytest.approx(-1.0)
    assert len(load("time.dat")) == 3


def test_failed_gain_fallback_matches_matrix_shape_in_simulate(tmp_path, load):
    """Fallback K must have shape (n_inputs, n_states) so multi-state simulate_lqr does not crash (B64)."""
    control = lqr(
        tmp_path,
        A=np.array([[2.0, 0.0], [0.0, 2.0]]),
        B=np.zeros((2, 1)),
        session_duration=0.2,
    )
    with pytest.warns(UserWarning, match="Failed to calculate LQR gain"):
        control.simulate_lqr()
    assert control.K.shape == (1, 2)
    assert len(load("time.dat")) == 3
