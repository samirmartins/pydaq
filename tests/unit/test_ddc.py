import importlib.util
import inspect
import sys

import numpy as np
import pyncbt
import pytest
from scipy.signal import lfilter

from pydaq import data_driven_control as ddc
from pydaq.utils.signals import Signal

TS = 0.1
RNG = np.random.default_rng(0)
NOISE = RNG.standard_normal(40)


def plant_data(n=600):
    """PRBS excitation of y[k] = 0.8 y[k-1] + 0.2 u[k-1]."""
    u = np.array(Signal(7, 101, 3).prbs_final(cycles=n, ao_max=1.0)) - 0.5
    return u, lfilter([0, 0.2], [1, -0.8], u)


@pytest.mark.parametrize("num, den", [([1, 2, 3], [1]), ([0.5], [1, -0.9]), ([2, 1], [2, -1, 0.5])])
def test_filter_matches_lfilter(num, den):
    f = ddc.DiscreteFilter(num, den)
    expected = lfilter(num, den, NOISE)
    np.testing.assert_allclose([f.update(x) for x in NOISE], expected)
    f.reset()
    np.testing.assert_allclose([f.update(x) for x in NOISE], expected)


@pytest.mark.parametrize("den", [[], [0, 1]])
def test_filter_rejects_bad_denominator(den):
    with pytest.raises(ValueError):
        ddc.DiscreteFilter([1], den)


@pytest.mark.parametrize(
    "beta, message",
    [
        (None, "must be provided"),
        ("beta", "must be a list"),
        ([], "cannot be empty"),
        ([([1],)], "must be a tuple"),
        ([([], [1])], "numerator cannot be empty"),
        ([([1], [])], "denominator cannot be empty"),
        ([([1], [0, 1])], "cannot be zero"),
    ],
)
def test_validate_beta(beta, message):
    with pytest.raises(ValueError, match=message):
        ddc.validate_beta(beta)


def test_polynomials_in_q():
    np.testing.assert_allclose(ddc.qpolyadd([1, 2], [1, 0, 3]), [2, 2, 3])
    np.testing.assert_allclose(ddc.qpolymul([1, 1], [1, -1]), [1, 0, -1])
    num, den = ddc.normalize_transfer_function([2, 4], [2, -1])
    np.testing.assert_allclose(num, [1, 2])
    np.testing.assert_allclose(den, [1, -0.5])


def test_product_keeps_delays():
    np.testing.assert_allclose(ddc.qpolymul([0, 1], [1, -1]), [0, 1, -1])


@pytest.mark.parametrize("den", [[], [0, 1]])
def test_normalize_rejects_bad_denominator(den):
    with pytest.raises(ValueError):
        ddc.normalize_transfer_function([1], den)


@pytest.mark.parametrize("delay", [0, 1, 3])
def test_reference_model(delay):
    num, den = ddc.create_default_reference_model(TS, delay=delay)
    assert np.sum(num) / np.sum(den) == pytest.approx(1)
    assert np.all(num[:-1] == 0) and len(num) == delay + 1


@pytest.mark.parametrize("kwargs", [{"Ts": 0}, {"Ts": 1, "delay": -1}])
def test_reference_model_errors(kwargs):
    with pytest.raises(ValueError):
        ddc.create_default_reference_model(**kwargs)


@pytest.mark.parametrize(
    "create, den", [(ddc.create_default_ncbt_basis, [1, -1]), (ddc.create_fir_basis, [1])]
)
def test_bases(create, den):
    assert create(3) == [([1], den), ([0, 1], den), ([0, 0, 1], den)]
    with pytest.raises(ValueError):
        create(0)


def _controller_and_expected(beta, rho):
    expected = sum(r * lfilter(num, den, NOISE) for r, (num, den) in zip(rho, beta))
    return ddc.DataDrivenController(rho, beta), expected


def test_controller_is_weighted_sum_of_bases():
    controller, expected = _controller_and_expected(ddc.create_default_ncbt_basis(3), [1, -2, 0.5])
    np.testing.assert_allclose([controller.update(e) for e in NOISE], expected)
    controller.reset()
    assert controller.update(NOISE[0]) == pytest.approx(expected[0])


def test_transfer_function_without_delay():
    controller, expected = _controller_and_expected([([1], [1, -0.5]), ([2], [1])], [1, 0.5])
    np.testing.assert_allclose(lfilter(*controller.get_transfer_function(), NOISE), expected)


def test_transfer_function_with_delayed_basis():
    controller, expected = _controller_and_expected([([0, 1], [1, -1])], [1.0])
    np.testing.assert_allclose(lfilter(*controller.get_transfer_function(), NOISE), expected)


def test_rho_and_beta_sizes_must_match():
    with pytest.raises(ValueError, match="number"):
        ddc.DataDrivenController([1, 2], ddc.create_fir_basis(1))


def test_control_object_with_known_parameters():
    control = ddc.DataDrivenControl(rho=[2], beta=ddc.create_fir_basis(1), setpoint=1)
    assert control.update(0.25) == (1.5, 0.75)
    np.testing.assert_allclose(control.get_controller_parameters(), [2])
    np.testing.assert_allclose(control.get_controller_transfer_function()[0], [2])
    control.reset_controller()
    assert control.output == control.error == 0


def test_untuned_controller():
    control = ddc.DataDrivenControl()
    control.reset_controller()
    assert control.get_controller_parameters() is None
    with pytest.raises(RuntimeError):
        control.update(0)
    with pytest.raises(RuntimeError):
        control.get_controller_transfer_function()


class FakeNCbT:
    """Records the arguments, bound to the signature of the real pyncbt class."""

    def __init__(self, real):
        self.signature = inspect.signature(real)

    def __call__(self, *args):
        self.args = self.signature.bind(*args).arguments
        return self

    def filter(self):
        pass

    def zeta_and_phi(self):
        self.zeta = self.phi_final = np.ones((1, 1))

    def run(self):
        return [2.0]

    least_squares = run


BETA = ddc.create_fir_basis(1)
U, Y, R = [1, 2, 3], [4, 5, 6], [7, 8, 9]


def _assert_tuned(control, rho):
    np.testing.assert_allclose(rho, [2])
    assert control.period == 0.5 and control.l == 4 and control.controller is not None


def test_tune_open_loop_passes_arguments(monkeypatch):
    fake = FakeNCbT(pyncbt.NCbT_open)
    monkeypatch.setattr(ddc, "NCbT_open", fake)
    control = ddc.DataDrivenControl(period=0.5)
    _assert_tuned(control, control.tune_ncbt_open_loop(U * 3, Y * 3, [1], [1], l=4, beta=BETA))
    np.testing.assert_allclose(fake.args["tempo"], np.arange(9) * 0.5)
    np.testing.assert_allclose(fake.args["y_t"], Y * 3)
    assert fake.args["Ts"] == 0.5 and fake.args["beta"] == BETA


def test_tune_closed_loop_passes_arguments(monkeypatch):
    fake = FakeNCbT(pyncbt.NCbT_closed)
    monkeypatch.setattr(ddc, "NCbT_closed", fake)
    control = ddc.DataDrivenControl(period=0.5)
    _assert_tuned(control, control.tune_ncbt_closed_loop(U, Y, R, [1], [1], l=4, beta=BETA))
    assert fake.args["l"] == 4 and fake.args["beta"] == BETA


@pytest.mark.parametrize("t", [None, [0, 1, 2]])
def test_tune_closed_loop_stores_result(monkeypatch, t):
    class Accepts(FakeNCbT):
        def __call__(self, *args):
            return self

    monkeypatch.setattr(ddc, "NCbT_closed", Accepts(pyncbt.NCbT_closed))
    control = ddc.DataDrivenControl(period=0.5)
    _assert_tuned(control, control.tune_ncbt_closed_loop(U, Y, R, [1], [1], t=t, l=4, beta=BETA))


@pytest.mark.parametrize(
    "method, args",
    [
        ("tune_ncbt_open_loop", (U, Y[:2])),
        ("tune_ncbt_closed_loop", (U, Y[:2], R)),
        ("tune_ncbt_closed_loop", (U, Y, R[:2])),
    ],
)
def test_tune_rejects_sizes(method, args):
    with pytest.raises(ValueError, match="same length"):
        getattr(ddc.DataDrivenControl(), method)(*args, [1], [1], beta=BETA)


@pytest.mark.parametrize(
    "method, args", [("tune_ncbt_open_loop", (U, Y)), ("tune_ncbt_closed_loop", (U, Y, R))]
)
def test_tune_rejects_time_vector(method, args):
    with pytest.raises(ValueError, match="t must"):
        getattr(ddc.DataDrivenControl(), method)(*args, [1], [1], t=[0], beta=BETA)


@pytest.mark.parametrize(
    "method, args, name",
    [
        ("tune_ncbt_open_loop", (U, Y), "NCbT_open"),
        ("tune_ncbt_closed_loop", (U, Y, R), "NCbT_closed"),
    ],
)
def test_tune_without_pyncbt(monkeypatch, method, args, name):
    monkeypatch.setattr(ddc, name, None)
    with pytest.raises(ImportError, match="pip install pyncbt"):
        getattr(ddc.DataDrivenControl(), method)(*args, [1], [1], beta=BETA)


def _estimator(**changes):
    args = dict(u=U, y=Y, r=R, num_M=[1], den_M=[1], Ts=1, t=[0, 1, 2], l=4, beta=BETA)
    return ddc.NCbTClosedLoopEstimator(**{**args, **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"y": [1]},
        {"r": [1]},
        {"t": [1]},
        {"Ts": 0},
        {"l": 0},
        {"u": [1], "y": [1], "r": [1], "t": [0]},
    ],
)
def test_estimator_validates_data(changes):
    with pytest.raises(ValueError):
        _estimator(**changes)


def test_estimator_run(monkeypatch):
    class Accepts(FakeNCbT):
        def __call__(self, *args):
            return self

    monkeypatch.setattr(ddc, "NCbT_closed", Accepts(pyncbt.NCbT_closed))
    np.testing.assert_allclose(_estimator().run(), [2])
    monkeypatch.setattr(ddc, "NCbT_closed", None)
    with pytest.raises(ImportError):
        _estimator().run()


def test_open_loop_tuning_with_real_pyncbt():
    """The tuned loop must follow the reference model M(q)."""
    u, y = plant_data()
    num, den = ddc.create_default_reference_model(TS)
    control = ddc.DataDrivenControl(setpoint=1, period=TS)
    control.tune_ncbt_open_loop(u, y, num, den, beta=ddc.create_default_ncbt_basis(6))
    out, state = [], 0.0
    for _ in range(80):
        action, _ = control.update(state)
        out.append(state)
        state = 0.8 * state + 0.2 * action
    error = np.array(out) - lfilter(num, den, np.ones(80))
    assert np.sqrt(np.mean(error**2)) < 0.02


def test_closed_loop_tuning_with_real_pyncbt():
    u, y = plant_data()
    num, den = ddc.create_default_reference_model(TS)
    control = ddc.DataDrivenControl(period=TS)
    rho = control.tune_ncbt_closed_loop(
        u, y, u + y, num, den, beta=ddc.create_default_ncbt_basis(6)
    )
    assert len(rho) == 6 and np.all(np.isfinite(rho))


@pytest.mark.parametrize("as_text", [True, False])
def test_discrete_simulation_follows_setpoint(as_text):
    num, den = [0, 0.4], [2, -1.6]  # normalised to 0.2 q^-1 / (1 - 0.8 q^-1)
    control = ddc.DataDrivenControl(
        rho=[1, -0.8],
        beta=ddc.create_default_ncbt_basis(2),
        setpoint=1,
        numerator=str(num) if as_text else num,
        denominator=str(den) if as_text else den,
    )
    control.simulate_system()
    for _ in range(100):
        feedback, error, setpoint, action = control.update_simulated_system()
    assert feedback == pytest.approx(1, abs=0.01) and 0 <= action <= 5
    assert len(control.controls_voltages) == len(control.feedback_voltages) == 100


@pytest.mark.parametrize("gain, limit", [(100, 5), (-100, 0)])
def test_discrete_simulation_saturates(gain, limit):
    control = ddc.DataDrivenControl(
        rho=[gain], beta=BETA, setpoint=1, numerator=[1], denominator=[1, -0.5]
    )
    control.simulate_system()
    assert control.update_simulated_system()[3] == limit


def test_discrete_simulation_needs_denominator():
    control = ddc.DataDrivenControl(numerator=[1], denominator=[0, 1])
    with pytest.raises(ValueError):
        control.simulate_system()

    empty_den = ddc.DataDrivenControl(numerator=[1], denominator=[])
    with pytest.raises(ValueError):
        empty_den.simulate_system()


def test_default_constructor_can_simulate_system():
    """Default DataDrivenControl numerator/denominator must be valid discrete-time lists (B69)."""
    control = ddc.DataDrivenControl(rho=[1.0], beta=BETA, setpoint=1.0)
    control.simulate_system()
    feedback, _, _, _ = control.update_simulated_system()
    assert np.isfinite(feedback)


def test_continuous_plant_step():
    control = ddc.DataDrivenControl()
    system = ddc.signal.TransferFunction([1], [1, 1])
    last_time, output = control.get_value_simulate_system(system, 1.0, 1.0, 0.0)
    assert last_time == 1 and output == pytest.approx(1 - np.exp(-1))


def test_import_without_pyncbt(monkeypatch):
    """A second copy of the module, imported as if pyncbt were not installed."""
    monkeypatch.setitem(sys.modules, "pyncbt", None)
    spec = importlib.util.spec_from_file_location("pydaq._no_pyncbt", ddc.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.NCbT_open is None and module.NCbT_closed is None


def test_discrete_simulation_follows_the_reference_model_exactly():
    """With the ideal rho, the simulated loop is M: the action computed from y(k) drives y(k+1), not y(k+2)."""
    a, b, p = 0.8, 0.2, 0.7
    control = ddc.DataDrivenControl(
        rho=[(1 - p) / b, -a * (1 - p) / b],
        beta=ddc.create_default_ncbt_basis(2),
        setpoint=1,
        numerator=[0, b],
        denominator=[1, -a],
    )
    control.simulate_system()
    feedback = [control.update_simulated_system()[0] for _ in range(30)]
    np.testing.assert_allclose(feedback, lfilter([0, 1 - p], [1, -p], np.ones(30)), atol=1e-12)


@pytest.mark.parametrize("size", [31, 200])
def test_open_loop_rejects_deficient_prbs_before_control(size):
    u, y = plant_data()
    control = ddc.DataDrivenControl(period=TS)
    basis = ddc.create_default_ncbt_basis(6)
    if size == 200:
        basis[-1] = basis[0]
    with pytest.raises(ValueError, match="instrument|rank"):
        control.tune_ncbt_open_loop(u[:size], y[:size], [0, 0.2], [1, -0.8], l=15, beta=basis)
    assert control.controller is None
