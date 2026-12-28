import re
import time
import warnings

import numpy as np
import scipy.signal as signal

from pydaq.utils.arduino_protocol import encode_poll, poll
from pydaq.utils.arduino_schedule import actuate
from pydaq.utils.base import FIRMWARE_MISSING, Base, nidaqmx
from pydaq.utils.nidaq_engine import SingleSampleIO
from pydaq.utils.nidaq_timing import NITiming


class PIDControl(Base):
    def __init__(
        self,
        Kp,
        Ki,
        Kd,
        setpoint=2.5,
        numerator="1",
        denominator="s+0.2",
        calibration_equation_vu=None,
        calibration_equation_uv=None,
        unit="Voltage (V)",
        period=0.05,
    ):
        super().__init__()  # Inicializating the matematical control
        self.Kp = float(Kp)
        self.Ki = float(Ki)
        self.Kd = float(Kd)
        self.disturbe = 0
        self.setpoint = float(setpoint)
        self.numerator = numerator
        self.denominator = denominator
        self.calibration_equation_vu = calibration_equation_vu
        self.calibration_equation_uv = calibration_equation_uv
        self.period = period
        self.device = "Dev1"  # To nidaq
        self.ao_channel = "ao0"
        self.ai_channel = "ai0"
        self.terminal = "Diff"
        self.com_port = "COM1"  # To arduino  # Default COM port
        self.a = 0.2  # To simulate

        self.channels = [self.ai_channel]  # Default single AI channel
        self.ao_channels = [self.ao_channel]  # Default single AO channel

        # PID internal states
        self.integral = 0.0
        self.previous_error = 0.0
        self.previous_feedback = None
        self.previous_output = 0.0
        self.error = 0.0
        self.output = 0.0
        self.control_unit = 0.0

    def update(self, feedback_value):
        self.error = self.setpoint - feedback_value
        self.integral = self.integral + self.error * self.period
        if self.previous_feedback is None:
            derivative = 0.0
        else:
            derivative = -(feedback_value - self.previous_feedback) / self.period
        self.output = self.Kp * self.error + self.Ki * self.integral + self.Kd * derivative
        self.previous_error = self.error
        self.previous_feedback = feedback_value
        self.previous_output = self.output
        return self.output, self.error

    def _clamp_control_with_anti_windup(self, min_val, max_val):
        if self.control <= min_val:
            if self.error < 0:
                self.integral -= self.error * self.period
            self.control = min_val
        elif self.control >= max_val:
            if self.error > 0:
                self.integral -= self.error * self.period
            self.control = max_val

    def pid_control_arduino(self):
        self._use_default_channels_of("arduino")
        self.feedback_value = 0.0
        self.feedback_calibrated = 0.0
        self.control_voltage = 0.0
        self.control_unit = 0.0
        self.control = 0.0
        self.error = 0.0

        self.integral = 0.0
        self.previous_error = 0.0
        self.previous_feedback = None
        self.previous_output = 0.0
        self.output = 0.0

        self._open_serial()  # Oppening ports
        self.arduino_ai_bits = 10  # Arduino ADC resolution (in bits)
        self.ard_ao_max, self.ard_ao_min = 5, 0  # Arduino analog input max and min
        self.ard_vpb = (self.ard_ao_max - self.ard_ao_min) / (
            (2**self.arduino_ai_bits) - 1
        )  # Value per bit - Arduino

        if hasattr(self, "_verify_arduino_firmware") and not self._verify_arduino_firmware():
            self.ser.close()
            warnings.warn(FIRMWARE_MISSING, stacklevel=2)
            self.plot_running = False
            self.control_running = False

            return False  # Return early to prevent further execution if firmware is not detected

        self._parser = self._board_time(
            self.channels[:1],
            pwm=True,
            vref=self.ard_ao_max - self.ard_ao_min,
            adc_max=(2**self.arduino_ai_bits) - 1,
        )
        self.ser.reset_input_buffer()

        self.title = f"PYDAQ - PID Control (Arduino), Port: {self.com_port}"  # Start updatable plot
        return True

    # Updating the Datas to plot
    def update_plot_arduino(self):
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

        # --- PID Calculations ---
        self.feedback_calibrated = self.calibrationuv(self.feedback_value)
        self.control_unit, self.error = self.update(self.feedback_calibrated)
        self.control_voltage = self.calibrationvu(self.control_unit)
        self.control = self.control_voltage

        # Control Saturation (0 to 5V) with conditional anti-windup
        self._clamp_control_with_anti_windup(self.ard_ao_min, self.ard_ao_max)

        # Duty cycle calculation (0 - 255)
        duty = int((self.control / self.ard_ao_max) * 255)

        # Extracts the pin number (e.g., 'D8' -> '8') and formats it
        pin_num = self.ao_channels[0].replace("D", "")
        msg = f"W:{pin_num}:{duty}\n"

        actuate(self.ser, self.timing, msg)

        return (self.feedback_calibrated, self.error, self.setpoint, self.control)

    def pid_control_nidaq(self):  # Inicializating the updating nidaq values
        # --- NIDAQ SAFETY LOCK ---
        if not self._check_nidaq_availability():
            return False

        self._use_default_channels_of("nidaq")
        terminal_config = self.term_map.get(self.terminal, self.terminal)  # Terminal configuration
        self._nidaq_info()  # Gathering nidaq info
        self.task_ai = self.task_ao = None
        try:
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
        except Exception:
            self._close_nidaq_tasks()
            raise

        self.feedback_value = 0.0
        self.feedback_calibrated = 0.0
        self.control_voltage = 0.0
        self.control = 0.0

        self.control_unit = 0.0
        self.error = 0.0
        self.integral = 0.0
        self.previous_error = 0.0
        self.previous_feedback = None
        self.previous_output = 0.0
        self.output = 0.0
        return True

    def _close_nidaq_tasks(self):
        """Close each task on its own, so that a failure does not leave the other one open."""
        for name in ("task_ao", "task_ai"):
            task = getattr(self, name, None)
            if task is not None:
                try:
                    task.close()
                except Exception as e:
                    warnings.warn(
                        f"[PYDAQ] Hardware error: failed to close a NI-DAQ task. Details: {e}",
                        stacklevel=2,
                    )
                setattr(self, name, None)

    def update_plot_nidaq(self):
        # --- SAFETY FALLBACK ---
        # If the task was never created (missing drivers), return dummy data to keep the thread alive safely
        if getattr(self, "task_ai", None) is None:
            return (0.0, 0.0, self.setpoint, 0.0)

        self.feedback_value = float(self._io.read()[0])
        self.measurement_time = self._io.read_time

        self.feedback_calibrated = self.calibrationuv(self.feedback_value)
        self.control_unit, self.error = self.update(self.feedback_calibrated)
        self.control_voltage = self.calibrationvu(self.control_unit)
        self.control = self.control_voltage

        self._clamp_control_with_anti_windup(0.0, 5.0)

        self._io.write(self.control)
        self.control_time = self._io.write_time

        return (self.feedback_calibrated, self.error, self.setpoint, self.control)

    def pid_control_backend(self, backend, ai_tag, ao_tag, *, bumpless=True, interlock=None):
        """Initialize PID closed-loop control on any ``DeviceBackend`` with optional bumpless start."""
        from pydaq.backends.runner import BackendSessionContext

        self.ao_min, self.ao_max = ao_tag.min_eng, ao_tag.max_eng
        self._backend_ai = ai_tag
        self._backend_ao = ao_tag
        self._backend_ctx = BackendSessionContext(
            backend, [ai_tag], [ao_tag], ts=self.period, interlock=interlock
        )
        self._backend_ctx.__enter__()
        self.industrial_timing = self._backend_ctx.timing
        self._session_start = time.perf_counter()
        self.control_time = 0.0
        self.feedback_value = 0.0
        self.feedback_calibrated = 0.0
        self.control = 0.0
        self.control_voltage = 0.0
        self.control_unit = 0.0
        self.error = 0.0
        self.integral = 0.0
        self.previous_error = 0.0
        self.previous_feedback = None
        self.previous_output = 0.0
        self.output = 0.0

        if bumpless:
            try:
                reading, _ = self._backend_ctx.read_step()
                self.feedback_value = reading.values[ai_tag.name]
                y0 = self.feedback_calibrated = self.previous_feedback = self.calibrationuv(
                    self.feedback_value
                )
                u0 = self._backend_ctx.initial_outputs.get(ao_tag.name, 0.0)
                if not np.isfinite(y0) or not np.isfinite(u0):
                    raise ValueError("Invalid initial feedback or actuator")
                self.control = self.control_voltage = u0
                self.error = self.setpoint - y0
                if self.Ki:
                    self.integral = (u0 - self.Kp * self.error) / self.Ki
            except Exception:
                self.close_backend()
                raise
        return True

    def update_plot_backend(self):
        """Execute one synchronous PID control step over the active ``DeviceBackend``."""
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
        self.control_unit, self.error = self.update(self.feedback_calibrated)
        self.control = self.calibrationvu(self.control_unit)
        self._clamp_control_with_anti_windup(self._backend_ao.min_eng, self._backend_ao.max_eng)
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
        self.feedback_voltages = []
        self.controls_voltages = []

        self.feedback_value = 0.0
        self.control = 0.0
        self.control_voltage = 0.0
        self.feedback_calibrated = 0.0

        self.integral = 0.0
        self.previous_error = 0.0
        self.previous_feedback = None
        self.previous_output = 0.0
        self.error = 0.0
        self.output = 0.0
        self.control_unit = 0.0

        numerator_cont = self.parse_polynomial(self.numerator)
        denominator_cont = self.parse_polynomial(self.denominator)

        self.system_cont = signal.TransferFunction(numerator_cont, denominator_cont)
        self.sim_state = None

    def update_simulated_system(self):
        self.feedback_calibrated = self.calibrationuv(self.feedback_value)
        self.control_unit, self.error = self.update(self.feedback_calibrated)
        self.control_unit = self.control_unit - self.disturbe
        self.control_voltage = self.calibrationvu(self.control_unit)
        self.control = self.control_voltage

        self.controls_voltages.append(self.control_voltage)
        self.feedback_voltages.append(self.feedback_value)

        _, val = self.get_value_simulate_system(
            self.system_cont, self.period, self.control, self.sim_state
        )
        self.feedback_value = val

        return (self.feedback_calibrated, self.error, self.setpoint, self.control)

    def calibrationvu(self, output):
        return self._eval_calibration_equation(
            output, self.calibration_equation_vu, "calibration_equation_vu"
        )

    def calibrationuv(self, output):
        return self._eval_calibration_equation(
            output, self.calibration_equation_uv, "calibration_equation_uv"
        )

    def parse_polynomial(self, poly_str):
        """
        Parses a polynomial string (e.g., '2*s**2 + 3*s - 1') into a list of coefficients.
        """
        poly_str = re.sub(r"(?<![eE])-", "+-", poly_str.replace(" ", ""))
        if poly_str.startswith("+-"):
            poly_str = poly_str[1:]  # Correct for leading negative si   gn

        terms = re.split(r"(?<![eE])\+", poly_str)

        # --- Find the highest degree of the polynomial ---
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
                else:  # s is present, but s** is not, so degree is 1
                    if 1 > max_degree:
                        max_degree = 1

        # --- Initialize coefficient list with zeros ---
        # For a degree 'n' polynomial, we need n+1 coefficients (from s^n to s^0)
        coeffs = [0.0] * (max_degree + 1)

        # --- Populate coefficients from each term ---
        for term in terms:
            if not term:
                continue

            # --- Case 1: Constant term (no 's') ---
            if "s" not in term:
                coeffs[max_degree] += float(term)
                continue

            # --- Case 2: Terms with 's' ---
            if "**" in term:
                parts = term.split("**")
                degree = int(parts[1])
                coeff_part = parts[0].replace("s", "").replace("*", "")
            else:  # Degree is 1
                degree = 1
                coeff_part = term.replace("s", "").replace("*", "")

            # Determine the coefficient value
            if coeff_part == "":
                coeff_val = 1.0
            elif coeff_part == "-":
                coeff_val = -1.0
            else:
                coeff_val = float(coeff_part)

            # Place the coefficient in the correct position in the list
            # The position is (max_degree - current_degree)
            coeffs[max_degree - degree] += coeff_val

        return coeffs

    def get_value_simulate_system(self, system, period, control, x0):
        time_control = np.linspace(0, period, 100)
        input_control_signal = np.full_like(time_control, control)
        time_array_output, system_output, state_output = signal.lsim(
            system, input_control_signal, time_control, x0
        )
        self.sim_state = state_output[-1]
        last_time = time_array_output[-1]
        last_output = system_output[-1]
        return last_time, last_output
