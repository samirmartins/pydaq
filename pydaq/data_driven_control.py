# pydaq/data_driven_control.py

import re
import time
import warnings

import numpy as np
import scipy.signal as signal

from pydaq.utils.arduino_protocol import encode_poll, poll
from pydaq.utils.arduino_schedule import actuate
from pydaq.utils.base import FIRMWARE_MISSING, Base, nidaqmx
from pydaq.utils.discrete_filters import (  # noqa: F401
    DiscreteFilter,
    create_default_ncbt_basis,
    create_default_reference_model,
    create_fir_basis,
    normalize_transfer_function,
    qpolyadd,
    qpolymul,
    trim_small_coefficients,
    validate_beta,
)
from pydaq.utils.nidaq_engine import SingleSampleIO
from pydaq.utils.nidaq_timing import NITiming

try:
    from pyncbt import NCbT_closed, NCbT_open
except ImportError:
    NCbT_open = None
    NCbT_closed = None


class DataDrivenController:
    """
    Fixed-structure data-driven controller.

    The controller has the form:

        C(q) = rho_0 * beta_0(q)
             + rho_1 * beta_1(q)
             + ...
             + rho_n * beta_n(q)

    The beta structure is defined by the user. The rho vector is computed
    by NCbT.
    """

    def __init__(self, rho, beta):
        self.rho = np.asarray(rho, dtype=float).flatten()
        self.beta = beta

        validate_beta(self.beta)

        if len(self.rho) != len(self.beta):
            raise ValueError(
                "[PYDAQ] The number of rho parameters must match the number "
                "of beta basis functions."
            )

        self.filters = []
        self.reset()

    def reset(self):
        """
        Reset all basis filters.
        """

        self.filters = [DiscreteFilter(num, den) for num, den in self.beta]

    def update(self, error):
        """
        Compute one control sample from the current tracking error.

        Parameters
        ----------
        error : float
            Current control error.

        Returns
        -------
        float
            Control action before calibration and saturation.
        """

        control_action = 0.0

        for rho_i, filter_i in zip(self.rho, self.filters):
            control_action += rho_i * filter_i.update(error)

        return float(control_action)

    def get_transfer_function(self):
        """
        Compute the equivalent transfer function of the NCbT controller.

        The controller is:

            C(q) = rho[0] * beta[0](q)
                 + rho[1] * beta[1](q)
                 + ...
                 + rho[n] * beta[n](q)

        where:

            beta[i](q) = B_i(q) / A_i(q)

        The returned numerator and denominator are represented in ascending
        powers of q^-1.

        Example
        -------
        [1, 2, 3] means:

            1 + 2 q^-1 + 3 q^-2

        Returns
        -------
        numerator : numpy.ndarray
            Equivalent controller numerator.
        denominator : numpy.ndarray
            Equivalent controller denominator.
        """

        validate_beta(self.beta)

        # Common denominator:
        #
        # A_common(q) = A_0(q) * A_1(q) * ... * A_n(q)
        common_den = np.array([1.0])

        for _, den_i in self.beta:
            den_i = np.asarray(den_i, dtype=float).flatten()
            common_den = qpolymul(common_den, den_i)

        # Equivalent numerator:
        #
        # B_eq(q) = sum_i rho_i * B_i(q) * product_{j != i} A_j(q)
        equivalent_num = np.zeros(1)

        for i, (rho_i, basis_i) in enumerate(zip(self.rho, self.beta)):
            num_i = np.asarray(basis_i[0], dtype=float).flatten()
            den_i = np.asarray(basis_i[1], dtype=float).flatten()

            partial_num = rho_i * num_i

            multiplier = np.array([1.0])

            for j, basis_j in enumerate(self.beta):
                if j == i:
                    continue

                den_j = np.asarray(basis_j[1], dtype=float).flatten()
                multiplier = qpolymul(multiplier, den_j)

            term_num = qpolymul(partial_num, multiplier)
            equivalent_num = qpolyadd(equivalent_num, term_num)

        equivalent_num, common_den = normalize_transfer_function(equivalent_num, common_den)

        return equivalent_num, common_den


class NCbTClosedLoopEstimator:
    """
    Wrapper around pyncbt.NCbT_closed.

    This class isolates the external pyncbt dependency from the rest of PYDAQ.
    """

    def __init__(self, u, y, r, num_M, den_M, Ts, t, l, beta):
        self.u = np.asarray(u, dtype=float).flatten()
        self.y = np.asarray(y, dtype=float).flatten()
        self.r = np.asarray(r, dtype=float).flatten()
        self.num_M = np.asarray(num_M, dtype=float).flatten()
        self.den_M = np.asarray(den_M, dtype=float).flatten()
        self.Ts = float(Ts)
        self.t = np.asarray(t, dtype=float).flatten()
        self.l = int(l)
        self.beta = beta
        self.rho = None
        validate_beta(self.beta)
        self._validate_data()

    def _validate_data(self):
        """
        Validate data before calling pyncbt.
        """

        n = len(self.u)

        if len(self.y) != n:
            raise ValueError("[PYDAQ] Signals u and y must have the same length.")

        if len(self.r) != n:
            raise ValueError("[PYDAQ] Signals u and r must have the same length.")

        if len(self.t) != n:
            raise ValueError("[PYDAQ] Signals u and t must have the same length.")

        if n < 2:
            raise ValueError("[PYDAQ] At least two samples are required.")

        if self.Ts <= 0:
            raise ValueError("[PYDAQ] Sampling time Ts must be positive.")

        if self.l <= 0:
            raise ValueError("[PYDAQ] Instrument length l must be positive.")

    def run(self):
        """
        Run closed-loop NCbT.

        Returns
        -------
        numpy.ndarray
            Estimated controller parameter vector.
        """

        if NCbT_closed is None:
            raise ImportError(
                "[PYDAQ] pyncbt is not installed. Install it with: pip install pyncbt"
            )

        estimator = NCbT_closed(
            self.u, self.y, self.r, self.num_M, self.den_M, self.Ts, self.l, self.beta
        )

        self.rho = np.asarray(estimator.run(), dtype=float).flatten()

        return self.rho


class DataDrivenControl(Base):
    """
    Data-driven control implementation for PYDAQ.

    This class follows the same general structure as PIDControl, but the
    controller parameters are obtained using NCbT through the pyncbt package.

    The controller is then executed sample by sample using the estimated
    parameter vector rho and the chosen controller basis beta.
    """

    def __init__(
        self,
        rho=None,
        beta=None,
        setpoint=2.5,
        numerator=None,
        denominator=None,
        calibration_equation_vu=None,
        calibration_equation_uv=None,
        unit="Voltage (V)",
        period=0.05,
    ):
        super().__init__()

        self.rho = None if rho is None else np.asarray(rho, dtype=float).flatten()
        self.beta = beta

        self.setpoint = float(setpoint)
        self.numerator = [0.0, 0.2] if numerator is None else numerator
        self.denominator = [1.0, -0.8] if denominator is None else denominator
        self.calibration_equation_vu = calibration_equation_vu
        self.calibration_equation_uv = calibration_equation_uv
        self.unit = unit
        self.period = float(period)

        self.disturbe = 0

        # NI-DAQ defaults
        self.device = "Dev1"
        self.ao_channel = "ao0"
        self.ai_channel = "ai0"
        self.terminal = "Diff"

        # Arduino defaults
        self.com_port = "COM1"

        self.channels = [self.ai_channel]
        self.ao_channels = [self.ao_channel]

        # Internal control variables
        self.feedback_value = 0.0
        self.feedback_calibrated = 0.0
        self.control_voltage = 0.0
        self.control_unit = 0.0
        self.control = 0.0
        self.error = 0.0
        self.output = 0.0
        self.previous_output = 0.0

        # NCbT-related variables
        self.num_M = None
        self.den_M = None
        self.l = 20
        self.controller = None

        if self.rho is not None and self.beta is not None:
            self.controller = DataDrivenController(self.rho, self.beta)

    def tune_ncbt_open_loop(
        self,
        u,
        y,
        num_M,
        den_M,
        Ts=None,
        t=None,
        l=20,
        beta=None,
    ):
        """
        Tune controller using open-loop NCbT.

        Required by pyncbt:
            NCbT_open(u, y, num_M, den_M, Ts, t, l, beta)
        """

        if NCbT_open is None:
            raise ImportError(
                "[PYDAQ] pyncbt is not installed. Install it with: pip install pyncbt"
            )

        validate_beta(beta)

        u = np.asarray(u, dtype=float).flatten()
        y = np.asarray(y, dtype=float).flatten()
        num_M = np.asarray(num_M, dtype=float).flatten()
        den_M = np.asarray(den_M, dtype=float).flatten()

        if Ts is None:
            Ts = self.period

        Ts = float(Ts)

        if t is None:
            t = np.arange(len(u)) * Ts
        else:
            t = np.asarray(t, dtype=float).flatten()

        if len(u) != len(y):
            raise ValueError("[PYDAQ] u and y must have the same length.")

        if len(t) != len(u):
            raise ValueError("[PYDAQ] t must have the same length as u and y.")

        from .utils.excitation import instrument_minimum, validate_instrument_regression

        if len(u) < instrument_minimum(int(l), len(beta)):
            raise ValueError("Insufficient samples for the NCbT instrument window.")

        estimator = NCbT_open(
            u,
            y,
            num_M,
            den_M,
            Ts,
            t,
            int(l),
            beta,
        )

        # Rank is required for every waveform, including legacy PRBS calls.
        estimator.filter()
        estimator.zeta_and_phi()
        validate_instrument_regression(estimator.zeta, estimator.phi_final)
        estimate = estimator.least_squares()
        self.rho = np.asarray(estimate, dtype=float).flatten()
        self.beta = beta
        self.num_M = num_M
        self.den_M = den_M
        self.period = Ts
        self.l = int(l)

        self.controller = DataDrivenController(
            rho=self.rho,
            beta=self.beta,
        )

        return self.rho

    def tune_ncbt_closed_loop(
        self,
        u,
        y,
        r,
        num_M,
        den_M,
        Ts=None,
        t=None,
        l=20,
        beta=None,
    ):
        """
        Tune controller using closed-loop NCbT.

        Required by pyncbt:
            NCbT_closed(u, y, r, num_M, den_M, Ts, l, beta)
        """

        if NCbT_closed is None:
            raise ImportError(
                "[PYDAQ] pyncbt is not installed. Install it with: pip install pyncbt"
            )

        validate_beta(beta)

        u = np.asarray(u, dtype=float).flatten()
        y = np.asarray(y, dtype=float).flatten()
        r = np.asarray(r, dtype=float).flatten()
        num_M = np.asarray(num_M, dtype=float).flatten()
        den_M = np.asarray(den_M, dtype=float).flatten()

        if Ts is None:
            Ts = self.period

        Ts = float(Ts)

        if t is None:
            t = np.arange(len(u)) * Ts
        else:
            t = np.asarray(t, dtype=float).flatten()

        if len(u) != len(y):
            raise ValueError("[PYDAQ] u and y must have the same length.")

        if len(r) != len(u):
            raise ValueError("[PYDAQ] r must have the same length as u and y.")

        if len(t) != len(u):
            raise ValueError("[PYDAQ] t must have the same length as u, y and r.")

        estimator = NCbT_closed(
            u,
            y,
            r,
            num_M,
            den_M,
            Ts,
            int(l),
            beta,
        )

        self.rho = np.asarray(estimator.run(), dtype=float).flatten()
        self.beta = beta
        self.num_M = num_M
        self.den_M = den_M
        self.period = Ts
        self.l = int(l)

        self.controller = DataDrivenController(
            rho=self.rho,
            beta=self.beta,
        )

        return self.rho

    def update(self, feedback_value):
        """
        Compute one control sample.

        This method mirrors PIDControl.update(), but instead of computing
        proportional, integral and derivative terms, it evaluates the NCbT
        controller basis functions.

        Parameters
        ----------
        feedback_value : float
            Current plant output.

        Returns
        -------
        tuple
            control output and tracking error.
        """

        if self.controller is None:
            raise RuntimeError("[PYDAQ] Data-driven controller has not been tuned yet.")

        self.error = self.setpoint - feedback_value
        self.output = self.controller.update(self.error)
        self.previous_output = self.output

        return self.output, self.error

    def reset_controller(self):
        """
        Reset internal controller states.
        """

        if self.controller is not None:
            self.controller.reset()

        self.error = 0.0
        self.output = 0.0
        self.previous_output = 0.0

    def data_driven_control_arduino(self):
        """
        Initialize Arduino data-driven control.
        """

        self._use_default_channels_of("arduino")

        self.feedback_value = 0.0
        self.feedback_calibrated = 0.0
        self.control_voltage = 0.0
        self.control_unit = 0.0
        self.control = 0.0
        self.error = 0.0
        self.output = 0.0
        self.previous_output = 0.0

        self.reset_controller()

        self._open_serial()

        self.arduino_ai_bits = 10
        self.ard_ao_max, self.ard_ao_min = 5, 0
        self.ard_vpb = (self.ard_ao_max - self.ard_ao_min) / ((2**self.arduino_ai_bits) - 1)

        if hasattr(self, "_verify_arduino_firmware") and not self._verify_arduino_firmware():
            self.ser.close()
            warnings.warn(FIRMWARE_MISSING, stacklevel=2)
            self.plot_running = False
            self.control_running = False
            return False

        self._parser = self._board_time(
            self.channels[:1],
            pwm=True,
            vref=self.ard_ao_max - self.ard_ao_min,
            adc_max=(2**self.arduino_ai_bits) - 1,
        )
        self.ser.reset_input_buffer()

        self.title = f"PYDAQ - Data-Driven Control (Arduino), Port: {self.com_port}"
        return True

    def update_plot_arduino(self):
        """
        Read Arduino data via timed binary poll, compute one data-driven control sample,
        send PWM, and return values for plotting.
        """
        if not hasattr(self, "ser") or not self.ser.is_open:
            return (0.0, 0.0, self.setpoint, 0.0)

        idx = int(self.channels[0].replace("A", ""))
        raw, frames = poll(self.ser, self._parser, encode_poll([idx]))
        self.measurement_time = self.timing.extend(frames)[0] if frames else None
        if frames:
            self.feedback_value = frames[-1][1][idx]
        else:
            warnings.warn(
                f"[PYDAQ] Invalid frame from Arduino: {raw}. Keeping the last valid reading.",
                stacklevel=2,
            )

        self.feedback_calibrated = self.calibrationuv(self.feedback_value)

        self.control_unit, self.error = self.update(self.feedback_calibrated)

        self.control_voltage = self.calibrationvu(self.control_unit)
        self.control = self.control_voltage

        if self.control <= self.ard_ao_min:
            self.control = self.ard_ao_min
        elif self.control >= self.ard_ao_max:
            self.control = self.ard_ao_max

        duty = int((self.control / self.ard_ao_max) * 255)

        pin_num = self.ao_channels[0].replace("D", "")
        msg = f"W:{pin_num}:{duty}\n"

        actuate(self.ser, self.timing, msg)

        return (self.feedback_calibrated, self.error, self.setpoint, self.control)

    def data_driven_control_nidaq(self):
        """
        Initialize NI-DAQ data-driven control.
        """

        if not self._check_nidaq_availability():
            return

        self._use_default_channels_of("nidaq")
        terminal_config = self.term_map.get(self.terminal, self.terminal)

        self._nidaq_info()

        self.task_ai = nidaqmx.Task()
        self.task_ao = nidaqmx.Task()

        self.task_ai.ai_channels.add_ai_voltage_chan(
            self.device + "/" + self.channels[0], terminal_config=terminal_config
        )

        self.task_ao.ao_channels.add_ao_voltage_chan(
            self.device + "/" + self.ao_channels[0], min_val=0.0, max_val=5.0
        )
        self.ni_timing = NITiming(self.device, self.period, self.channels[:1])
        self._io = SingleSampleIO(self.task_ai, 1, self.task_ao, clock=self.ni_timing)

        self.feedback_value = 0.0
        self.feedback_calibrated = 0.0
        self.control_voltage = 0.0
        self.control = 0.0
        self.control_unit = 0.0
        self.error = 0.0
        self.output = 0.0
        self.previous_output = 0.0

        self.reset_controller()

    def update_plot_nidaq(self):
        """
        Read NI-DAQ data, compute one control sample, write analog output,
        and return values for plotting.
        """

        if not hasattr(self, "task_ai"):
            return (0.0, 0.0, self.setpoint, 0.0)

        self.feedback_value = float(self._io.read()[0])
        self.measurement_time = self._io.read_time

        self.feedback_calibrated = self.calibrationuv(self.feedback_value)

        self.control_unit, self.error = self.update(self.feedback_calibrated)

        self.control_voltage = self.calibrationvu(self.control_unit)
        self.control = self.control_voltage

        if self.control <= 0:
            self.control = 0
        elif self.control >= 5:
            self.control = 5

        self._io.write(self.control)
        self.control_time = self._io.write_time

        return (self.feedback_calibrated, self.error, self.setpoint, self.control)

    def data_driven_control_backend(
        self, backend, ai_tag, ao_tag, *, u0=0.0, y0=0.0, interlock=None
    ):
        """Initialize Data-Driven Control (NCbT) on any ``DeviceBackend`` around ``(u0, y0)``."""
        from pydaq.backends.runner import BackendSessionContext

        if self.controller is None:
            raise ValueError("Fit or supply a controller before starting DDC")
        self.ao_min, self.ao_max = ao_tag.min_eng, ao_tag.max_eng
        self._backend_ai = ai_tag
        self._backend_ao = ao_tag
        self._backend_u0 = float(u0)
        self._backend_y0 = float(y0)
        self._backend_ctx = BackendSessionContext(
            backend, [ai_tag], [ao_tag], ts=self.period, interlock=interlock
        )
        self._backend_ctx.__enter__()
        self._session_start = time.perf_counter()
        self.control_time = float("nan")
        self.feedback_value = 0.0
        self.feedback_calibrated = 0.0
        self.control_voltage = 0.0
        self.control_unit = 0.0
        self.control = 0.0
        self.error = 0.0
        self.output = 0.0
        self.previous_output = 0.0
        self.reset_controller()
        return True

    def update_plot_backend(self):
        """Execute one synchronous DDC control step over the active ``DeviceBackend``."""
        ctx = getattr(self, "_backend_ctx", None)
        if ctx is None:
            return (0.0, 0.0, self.setpoint, 0.0)
        reading, hold = ctx.read_step()
        self.measurement_time = time.perf_counter() - self._session_start
        if hold:
            self.control_time = float("nan")
            return self.feedback_calibrated, self.error, self.setpoint, self.control
        self.feedback_value = reading.values[self._backend_ai.name]
        self.feedback_calibrated = self.calibrationuv(self.feedback_value)
        du, self.error = self.update(self.feedback_calibrated)
        self.control_unit = self._backend_u0 + du
        self.control = self.calibrationvu(self.control_unit)
        ctx.write_step({self._backend_ao.name: self.control}, dt_s=self.period)
        self.control_time = time.perf_counter() - self._session_start
        if ctx.guard is not None:
            self.control = ctx.guard.last_values[self._backend_ao.name]
        self.control_voltage = self.control
        return (self.feedback_calibrated, self.error, self.setpoint, self.control)

    def close_backend(self):
        """Execute safe_stop and release the active ``DeviceBackend`` context."""
        ctx = getattr(self, "_backend_ctx", None)
        if ctx is None:
            return {}
        self._backend_ctx = None
        import sys

        ctx.__exit__(*sys.exc_info())
        self.industrial_timing = ctx.timing
        return ctx.safe_stop_outcomes

    def simulate_system(self):
        """
        Prepare the simulation of a discrete plant.
        self.numerator and self.denominator hold coefficients in powers of q^-1, lowest first,
        as lists or as strings such as "[1, 0.5]".
        Example: numerator = [1], denominator = [1, -0.8] is
            G(q) = 1 / (1 - 0.8 q^-1)
        """
        self.feedback_voltages = []
        self.controls_voltages = []

        self.feedback_value = 0.0
        self.control = 0.0
        self.control_voltage = 0.0
        self.feedback_calibrated = 0.0
        self.control_unit = 0.0
        self.error = 0.0
        self.output = 0.0
        self.previous_output = 0.0

        self.reset_controller()

        if isinstance(self.numerator, str):
            # literal_eval reads only literals, never code
            import ast

            self.num_discrete = np.asarray(ast.literal_eval(self.numerator), dtype=float).flatten()
        else:
            self.num_discrete = np.asarray(self.numerator, dtype=float).flatten()

        if isinstance(self.denominator, str):
            import ast

            self.den_discrete = np.asarray(
                ast.literal_eval(self.denominator), dtype=float
            ).flatten()
        else:
            self.den_discrete = np.asarray(self.denominator, dtype=float).flatten()

        # Normalize so that den[0] = 1
        if self.num_discrete.size == 0 or self.den_discrete.size == 0:
            raise ValueError("[PYDAQ] Numerator and denominator cannot be empty.")
        if np.isclose(self.den_discrete[0], 0.0):
            raise ValueError("[PYDAQ] First denominator coefficient cannot be zero.")
        self.num_discrete = self.num_discrete / self.den_discrete[0]
        self.den_discrete = self.den_discrete / self.den_discrete[0]

        # lfilter state, created at the first update
        self.zi = None

    def update_simulated_system(self):
        """
        Advance the simulated plant by one sample period.
        """
        self.feedback_calibrated = self.calibrationuv(self.feedback_value)

        self.control_unit, self.error = self.update(self.feedback_calibrated)

        self.control_unit = self.control_unit - self.disturbe

        self.control_voltage = self.calibrationvu(self.control_unit)
        self.control = self.control_voltage

        if self.control <= 0:
            self.control = 0
        elif self.control >= 5:
            self.control = 5

        self.controls_voltages.append(self.control_voltage)
        self.feedback_voltages.append(self.feedback_value)

        # Discrete plant driven by the control action: y[k] = sum(b * u) - sum(a[1:] * previous y)
        if self.zi is None:
            # Zero initial conditions
            self.zi = np.zeros(max(len(self.den_discrete) - 1, len(self.num_discrete) - 1))
        _, self.zi = signal.lfilter(
            self.num_discrete, self.den_discrete, [self.control], zi=self.zi
        )
        # The next reading: what the control computed from this one drives, with the action held.
        self.feedback_value = self.num_discrete[0] * self.control + (
            self.zi[0] if self.zi.size else 0.0
        )

        return (self.feedback_calibrated, self.error, self.setpoint, self.control)

    def calibrationvu(self, output):
        """
        Convert control unit to voltage using user calibration equation.
        """
        return self._eval_calibration_equation(
            output, self.calibration_equation_vu, "calibration_equation_vu"
        )

    def calibrationuv(self, output):
        """
        Convert voltage to engineering unit using user calibration equation.
        """
        return self._eval_calibration_equation(
            output, self.calibration_equation_uv, "calibration_equation_uv"
        )

    def parse_polynomial(self, poly_str):
        """
        Parse a polynomial string into coefficients.

        Example
        -------
        '2*s**2 + 3*s - 1' -> [2.0, 3.0, -1.0]
        """

        poly_str = re.sub(r"(?<![eE])-", "+-", poly_str.replace(" ", ""))

        if poly_str.startswith("+-"):
            poly_str = poly_str[1:]

        terms = re.split(r"(?<![eE])\+", poly_str)

        max_degree = 0

        for term in terms:
            if not term:
                continue

            if "s" in term:
                if "**" in term:
                    try:
                        degree = int(term.split("**")[1])
                        if degree > max_degree:
                            max_degree = degree
                    except (ValueError, IndexError) as exc:
                        raise ValueError(f"[PYDAQ] Invalid term format: {term}") from exc
                else:
                    if 1 > max_degree:
                        max_degree = 1

        coeffs = [0.0] * (max_degree + 1)

        for term in terms:
            if not term:
                continue

            if "s" not in term:
                coeffs[max_degree] += float(term)
                continue

            if "**" in term:
                parts = term.split("**")
                degree = int(parts[1])
                coeff_part = parts[0].replace("s", "").replace("*", "")
            else:
                degree = 1
                coeff_part = term.replace("s", "").replace("*", "")

            if coeff_part == "":
                coeff_val = 1.0
            elif coeff_part == "-":
                coeff_val = -1.0
            else:
                coeff_val = float(coeff_part)

            coeffs[max_degree - degree] += coeff_val

        return coeffs

    def get_value_simulate_system(self, system, period, control, x0):
        """
        Simulate the continuous-time plant during one sampling period.
        """

        time_control = np.linspace(0, period, 100)
        input_control_signal = np.full_like(time_control, control)

        time_array_output, system_output, state_output = signal.lsim(
            system, input_control_signal, time_control, X0=x0
        )

        self.sim_state = state_output[-1]
        last_time = time_array_output[-1]
        last_output = system_output[-1]

        return last_time, last_output

    def get_controller_parameters(self):
        """
        Return NCbT controller parameters.
        """

        if self.rho is None:
            return None

        return self.rho.copy()

    def get_controller_transfer_function(self):
        """
        Return equivalent controller transfer function.
        """

        if self.controller is None:
            raise RuntimeError("[PYDAQ] Data-driven controller has not been tuned yet.")

        return self.controller.get_transfer_function()
