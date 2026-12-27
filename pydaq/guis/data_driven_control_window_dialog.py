"""Automatic PRBS collection, NCbT estimation and real-time control."""

import ast
import threading
import time
from pathlib import Path

import numpy as np
import serial
import serial.tools.list_ports
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QDialog, QFileDialog, QLabel, QMessageBox
from scipy import signal as scipy_signal

from pydaq.utils.arduino_protocol import (
    BAUD_RATE_V2,
    encode_poll,
    negotiate_timing,
    poll,
    verify_firmware_v2,
)
from pydaq.utils.arduino_schedule import DeadlineMissed, actuate, enable, suspend
from pydaq.utils.base import Base, get_default_desktop_path
from pydaq.utils.excitation import excitation_metadata, generate_excitation
from pydaq.utils.streaming import BoardTime, GrowableChannelBuffer
from pydaq.utils.timing import precise_sleep_until, sample_count

from ..data_driven_control import DataDrivenControl, DataDrivenController, validate_beta
from ..uis.ui_PyDAQ_data_driven_control_window_dialog import Ui_Dialog_Plot_Data_Driven_Window
from .ddc_matrix_inputs import install_matrix_inputs
from .gui_helpers import set_ddc_sample_period
from .presentation import prepare_cycle, show_cycle_configuration, show_cycle_stage
from .realtime_plot import RealtimePlotWidget

ARDUINO_BAUD_RATE = BAUD_RATE_V2
ARDUINO_ADC_MIN = 0.0
ARDUINO_ADC_MAX = 5.0
ARDUINO_SAFE_OUTPUT = 0.0


def _pwm_count(voltage):
    return max(0, min(255, round(255 * voltage / 5.0)))


class ExperimentWorker(QObject):
    state = Signal(str)
    status = Signal(str)
    progress = Signal(int)
    collection_sample = Signal(object)
    control_sample = Signal(object)
    designed = Signal(object)
    error = Signal(str)
    finished = Signal(object)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.stop_event = threading.Event()
        self.ser = None
        self.overruns = 0
        self.clocks = {}
        self.prbs_buffer = GrowableChannelBuffer(["requested", "u", "y"])
        self.control_buffer = GrowableChannelBuffer(["r", "y", "u", "raw", "pwm"])
        self.valid_frames = 0
        self.invalid_frames = 0
        self.timeouts = 0
        self.last_raw_adc = None
        self.last_frame = b""
        self._setpoint = float(cfg["setpoint"])
        self._setpoint_lock = threading.Lock()

    def request_stop(self):
        self.stop_event.set()

    def update_setpoint(self, value):
        with self._setpoint_lock:
            self._setpoint = float(value)

    def current_setpoint(self):
        with self._setpoint_lock:
            return self._setpoint

    def _set_state(self, s):
        self.state.emit(s)

    def _open(self):
        if self.cfg["simulate"]:
            return
        self.ser = serial.Serial(
            self.cfg["port"],
            self.cfg["baud"],
            timeout=max(0.20, 5 * self.cfg["Ts"]),
            write_timeout=max(0.20, 5 * self.cfg["Ts"]),
        )
        if not verify_firmware_v2(self.ser):
            raise RuntimeError(
                "PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."
            )

    def _start_phase(self, phase):
        if self.cfg["simulate"]:
            return
        channels = [f"A{self.cfg['ai_index']}"]
        self._parser = negotiate_timing(
            self.ser, channels, pins=[int(self.cfg["pwm_pin"])], pwm=True
        )
        self.clock = self.clocks[phase] = BoardTime(self._parser, channels, self.cfg["Ts"])
        self.clock.stopped = self.stop_event.is_set
        enable(self.ser, self.clock, [self.cfg["pwm_pin"]])

    def _send_only(self, voltage):
        """Send an output without waiting for an acquisition frame."""
        voltage = float(np.clip(voltage, self.cfg["u_min"], self.cfg["u_max"]))
        if not self.cfg["simulate"] and self.ser is not None and self.ser.is_open:
            duty = _pwm_count(voltage)
            suspend(self.ser, getattr(self, "clock", None))
            message = f"{self.cfg['pwm_pin']}:{duty}\n"
            self.ser.write(message.encode())
            self.ser.flush()
        return voltage

    def _read_frame(self):
        if self.stop_event.is_set():
            raise RuntimeError("Experiment stopped.")

        if not self.clocks:
            self._start_phase("collection")
        ai_idx = int(self.cfg["ai_index"])
        raw_frame, frames = poll(self.ser, self._parser, encode_poll([ai_idx]))

        if not raw_frame:
            self.timeouts += 1
            raise TimeoutError("Arduino did not return the analog frame.")

        if not frames:
            self.invalid_frames += 1
            raise ValueError(f"Incomplete / Invalid Arduino binary frame: {raw_frame!r}")

        self.valid_frames += 1
        self.last_frame = raw_frame
        return frames[-1]

    def _exchange(self):
        """Read the ADC while the previous PWM command is still held."""
        frame = self._read_frame()
        self.measurement_time = self.clock.extend([frame])[0]
        volts = frame.values[self.cfg["ai_index"]]
        raw_adc = int(round(volts * 1023.0 / 5.0))
        self.last_raw_adc = raw_adc
        measured = (
            self.cfg["adc_min"] + raw_adc * (self.cfg["adc_max"] - self.cfg["adc_min"]) / 1023.0
        )
        return float(measured), raw_adc

    def _actuate(self, voltage):
        """Apply the output right after the reading it was computed from, within the same period."""
        duty = _pwm_count(voltage)
        actuate(self.ser, self.clock, f"W:{self.cfg['pwm_pin']}:{duty}\n")
        return duty * 5.0 / 255

    def _wait(self, target):
        if getattr(getattr(self, "clock", None), "active", False):
            return
        if target > time.perf_counter():
            precise_sleep_until(target, stop_event=self.stop_event)
        else:
            self.overruns += 1
            if self.clocks:
                self.clock.overruns += 1
            QThread.yieldCurrentThread()

    def _make_simulator(self):
        # Plant coefficients are already discrete-time q^-1 coefficients.
        # Do not pass them through cont2discrete: that would reinterpret the
        # q^-1 polynomial as a continuous-time s polynomial and can create
        # a completely different (including unstable) simulated plant.
        b = np.asarray(self.cfg["plant_num"], dtype=float).reshape(-1)
        a = np.asarray(self.cfg["plant_den"], dtype=float).reshape(-1)
        if not np.all(np.isfinite(b)) or not np.all(np.isfinite(a)):
            raise ValueError("Simulated plant coefficients must be finite numbers.")
        b = np.trim_zeros(b, "b")
        a = np.trim_zeros(a, "b")
        if b.size == 0 or np.all(b == 0) or a.size == 0 or a[0] == 0:
            raise ValueError(
                "Invalid simulated plant: numerator and denominator must be non-zero q^-1 coefficient vectors."
            )
        a0 = a[0]
        a = a / a0
        b = b / a0
        poles = np.roots(a) if len(a) > 1 else np.array([])
        if poles.size and np.any(np.abs(poles) >= 1.0):
            raise ValueError(
                "The selected discrete-time simulated plant is unstable (a pole is on or outside the unit circle). Check the denominator coefficients."
            )
        zi = np.zeros(max(len(a), len(b)) - 1, dtype=float)
        return b, a, zi

    @staticmethod
    def _sim_output(u, state):
        """Output the next sample reads while u is held, without advancing the plant."""
        b, a, zi = state
        return float(b[0] * u + (zi[0] if zi.size else 0.0))

    @staticmethod
    def _sim_step(u, state):
        b, a, zi = state
        y, zf = scipy_signal.lfilter(b, a, [float(u)], zi=zi)
        state[2][:] = zf
        value = float(y[0])
        if not np.isfinite(value):
            raise FloatingPointError("The simulated plant produced a non-finite output.")
        return value

    def _collect(self):
        self._start_phase("collection")
        self._set_state("COLLECTING")
        waveform = self.cfg.get("excitation_waveform")
        if waveform is None:
            self.status.emit("Applying PRBS and collecting open-loop data...")
            low, high = self.cfg["v_min"], self.cfg["v_max"]
            waveform = generate_excitation(
                "prbs",
                self.cfg["cycles"],
                self.cfg["Ts"],
                bits=self.cfg["prbs_bits"],
                seed=self.cfg["prbs_seed"],
                samples_per_bit=self.cfg["var_tb"],
                low=0,
                high=high - low,
            )
            values = np.clip(waveform.values + low, low, high)
        else:
            self.status.emit("Applying the selected excitation and collecting open-loop data...")
            values = waveform.values
        sim = self._make_simulator() if self.cfg["simulate"] else None
        start = time.perf_counter()
        last_pct = -1
        last_ui = 0.0
        polled = not self.cfg["simulate"] and not hasattr(self.clock, "host_events")
        for k, requested in enumerate(values):
            if self.stop_event.is_set():
                raise RuntimeError("Experiment stopped by the user.")
            tick = time.perf_counter()
            applied = float(np.clip(requested, self.cfg["u_min"], self.cfg["u_max"]))
            if sim:
                measured = self._sim_step(applied, sim)
                raw_adc = None
            else:
                measured, raw_adc = self._exchange()
                if polled and time.perf_counter() >= start + (k + 1) * self.cfg["Ts"]:
                    raise DeadlineMissed("Arduino collection deadline missed")
                applied = self._actuate(applied)
            elapsed = k * self.cfg["Ts"] if sim else self.measurement_time
            self.prbs_buffer.append_sample(
                elapsed, {"requested": requested, "u": applied, "y": measured}
            )
            now_ui = time.monotonic()
            if k == 0 or k == self.cfg["cycles"] - 1 or now_ui - last_ui >= 0.02:
                last_ui = now_ui
                self.collection_sample.emit(
                    (
                        k + 1,
                        self.cfg["cycles"],
                        elapsed,
                        applied,
                        measured,
                        time.perf_counter() - tick,
                        self.overruns,
                        raw_adc,
                        self.valid_frames,
                        self.invalid_frames,
                        self.timeouts,
                    )
                )
            pct = int(100 * (k + 1) / self.cfg["cycles"])
            if pct != last_pct:
                last_pct = pct
                self.progress.emit(pct)
            self._wait(start + (k + 1) * self.cfg["Ts"])
        if polled:
            self._confirm_polled_collection()
        else:
            self._send_only(self.cfg["safe"])

    def _confirm_polled_collection(self):
        # Direct W commands report their timestamp in the next frame, including the last write.
        frame = self._read_frame()
        self._send_only(self.cfg["safe"])
        clock = self.clock
        times, _ = self.prbs_buffer.snapshot()
        if frame.applied != len(times) - 1:
            clock.confirmed = False
            raise RuntimeError("Unconfirmed Arduino collection output")
        clock.events.append((frame.applied, frame.applied_us * clock.tick_us))
        if len(clock.events) != len(times) or any(
            index != k for k, (index, _) in enumerate(clock.events)
        ):
            clock.confirmed = False
            raise RuntimeError("Unconfirmed Arduino collection output")
        delay_us = np.asarray([stamp for _, stamp in clock.events]) - times * 1e6
        if np.any((delay_us < 0) | (delay_us >= self.cfg["Ts"] * 1e6)):
            clock.confirmed = False
            raise DeadlineMissed("Arduino collection deadline missed")

    def _design(self):
        if self.clocks:
            dt = np.diff(self.prbs_buffer.snapshot()[0])
            if np.any(np.abs(dt - self.cfg["Ts"]) > max(16e-6, 0.1 * self.cfg["Ts"])):
                self.clock.regular = False
                raise ValueError(
                    "Irregular Arduino collection. Increase Ts before controller design."
                )
        self._set_state("DESIGNING")
        self.status.emit("Estimating controller…")
        tic = time.perf_counter()
        t, prbs = self.prbs_buffer.snapshot()
        u = prbs["u"]
        y = prbs["y"]
        if self.cfg.get("prbs_selection") and u.size != self.cfg["cycles"]:
            raise ValueError("The complete PRBS period was not recorded.")
        if u.size < max(20, 2 * self.cfg["l"] + 1):
            raise ValueError("Insufficient samples for NCbT estimation.")
        if not np.all(np.isfinite(y)) or np.ptp(y) < 0.01:
            raise ValueError(
                "Measured output is constant or invalid. NCbT was not executed. "
                "Check the Arduino frame and A0 reading."
            )
        # The physical collection reads y(k) before applying u(k), just like feedback.
        ua, ya, ta = u, y, t
        ddc = DataDrivenControl(
            rho=None, beta=self.cfg["beta"], setpoint=self.current_setpoint(), period=self.cfg["Ts"]
        )
        if self.cfg.get("excitation_waveform") is not None:
            from ..utils.excitation import validate_ddc_samples

            validate_ddc_samples(
                ta, ua, ya, self.cfg["cycles"], self.cfg["Ts"], self.cfg["l"], len(self.cfg["beta"])
            )
        rho = ddc.tune_ncbt_open_loop(
            ua,
            ya,
            self.cfg["num_M"],
            self.cfg["den_M"],
            self.cfg["Ts"],
            ta,
            self.cfg["l"],
            self.cfg["beta"],
        )
        rho = np.asarray(rho, dtype=float).reshape(-1)
        if rho.size != len(self.cfg["beta"]) or not np.all(np.isfinite(rho)):
            raise ValueError("NCbT returned an invalid rho vector.")
        controller = DataDrivenController(rho, self.cfg["beta"])
        controller.reset()
        elapsed = time.perf_counter() - tic
        self.designed.emit((rho, len(ua), elapsed))
        self.status.emit("Controller estimated successfully. Starting real-time control...")
        return rho, controller

    def _control(self, controller):
        self._start_phase("control")
        self._set_state("CONTROLLING")
        self.progress.emit(0)
        cycles = sample_count(self.cfg["control_time"], self.cfg["Ts"])
        sim = self._make_simulator() if self.cfg["simulate"] else None
        start = time.perf_counter()
        last_pct = -1
        last_ui = 0.0
        held = self._sim_output(self.cfg["safe"], sim) if sim else None
        for k in range(cycles):
            if self.stop_event.is_set():
                break
            # Read y(k), compute u(k) and apply it in the same period: the loop NCbT designs.
            measured = held if sim else self._exchange()[0]
            setpoint = self.current_setpoint()
            error = setpoint - measured
            raw = float(controller.update(error))
            applied = float(np.clip(raw, self.cfg["u_min"], self.cfg["u_max"]))
            if sim:
                self._sim_step(applied, sim)
                held = self._sim_output(applied, sim)
            else:
                applied = self._actuate(applied)
            elapsed = k * self.cfg["Ts"] if sim else self.measurement_time
            pwm_level = _pwm_count(applied)
            self.control_buffer.append_sample(
                elapsed, {"r": setpoint, "y": measured, "u": applied, "raw": raw, "pwm": pwm_level}
            )
            now_ui = time.monotonic()
            if k == 0 or k == cycles - 1 or now_ui - last_ui >= 0.02:
                last_ui = now_ui
                sat = not np.isclose(raw, applied)
                self.control_sample.emit(
                    (
                        k + 1,
                        cycles,
                        elapsed,
                        setpoint,
                        measured,
                        applied,
                        raw,
                        sat,
                        self.overruns,
                        pwm_level,
                    )
                )
            pct = int(100 * (k + 1) / cycles)
            if pct != last_pct:
                last_pct = pct
                self.progress.emit(pct)
            self._wait(start + (k + 1) * self.cfg["Ts"])
        self._send_only(self.cfg["safe"])

    @Slot()
    def run(self):
        result = {"ok": False}
        try:
            self._set_state("CONNECTING")
            self.status.emit("Opening the experiment...")
            self._open()
            self._collect()
            rho, controller = self._design()
            self._control(controller)
            result = {"ok": True, "rho": rho, "data": self.data()}
            self._set_state("FINISHED")
            self.status.emit("Complete cycle finished.")
        except Exception as exc:
            if self.stop_event.is_set():
                self._set_state("STOPPED")
                self.status.emit("Experiment stopped safely.")
            else:
                self._set_state("ERROR")
                self.error.emit(f"{type(exc).__name__}: {exc}")
            result = {"ok": False, "data": self.data()}
        finally:
            try:
                if self.ser and self.ser.is_open:
                    self._send_only(self.cfg["safe"])
                    self.ser.close()
            except Exception:
                pass
            if self.clocks and not result["ok"]:
                self.clock.complete = False
            result["clocks"] = self.clocks
            result["beta"] = self.cfg.get("beta")
            from .prbs_designer import ddc_prbs_record

            record = ddc_prbs_record(self.cfg, len(result["data"]["collection_time"]), arduino=True)
            if record is not None:
                result["prbs_design"] = record
            waveform = self.cfg.get("excitation_waveform")
            if waveform is not None:
                result["excitation"] = excitation_metadata(
                    self.cfg["excitation_kind"],
                    self.cfg["excitation_parameters"],
                    self.cfg["Ts"],
                    waveform,
                    len(result["data"]["collection_time"]),
                )
            self.finished.emit(result)

    def data(self):
        tc, prbs = self.prbs_buffer.to_lists()
        tt, ctl = self.control_buffer.to_lists()
        stamps = {
            phase + "_write_time": [t / 1e6 for _, t in clock.events]
            for phase, clock in self.clocks.items()
            if phase == "collection" or hasattr(clock, "host_events")
        }
        return {
            **stamps,
            "collection_time": tc,
            "collection_input": prbs["u"],
            "collection_output": prbs["y"],
            "requested_prbs": prbs["requested"],
            "control_time": tt,
            "reference": ctl["r"],
            "measurement": ctl["y"],
            "control_action": ctl["u"],
            "raw_control": ctl["raw"],
            "pwm_level": ctl["pwm"],
            "valid_frames": [self.valid_frames],
            "invalid_frames": [self.invalid_frames],
            "timeouts": [self.timeouts],
        }


class Data_Driven_Control_Window_Dialog(QDialog, Ui_Dialog_Plot_Data_Driven_Window, Base):
    send_values = Signal(str, float)

    def __init__(self, *args):
        super().__init__()
        self.setupUi(self)
        install_matrix_inputs(
            self, [("edit_num_M", "vector"), ("edit_den_M", "vector"), ("edit_beta", "beta")]
        )
        self.worker = None
        self.thread = None
        self.last_result = None
        self._close_requested = False
        self._dirty = False
        self._incoming = {}
        self._make_plots()
        self.refresh_ports()
        self.label_prbs_pwm = QLabel(objectName="prbsPwmLevels", wordWrap=True)
        self.label_prbs_pwm.setToolTip(
            "Applied PWM after the control limits, expressed as a count and duty cycle."
        )
        self.group_prbs.layout().addRow(self.label_prbs_pwm)
        self._connect()
        self._update_prbs_pwm()
        from .presentation import style_cycle

        style_cycle(self, "Arduino")
        from .prbs_designer import install_ddc_prbs_designer

        install_ddc_prbs_designer(self, arduino=True)
        from .excitation_editor import install_ddc_excitation_menu

        install_ddc_excitation_menu(self, arduino=True)
        self.label_prbs_pwm.setMinimumHeight(2 * self.label_prbs_pwm.fontMetrics().lineSpacing())
        self.check_save.setChecked(True)
        self.edit_path.setText(get_default_desktop_path())
        self.combo_pwm.setMaxVisibleItems(8)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._draw)
        self.timer.start(100)

    def _make_plots(self):
        self.plot_prbs = RealtimePlotWidget(parent=self)
        self.plot_prbs.add_panel("prbs", ylabel="Voltage (V)", xlabel="Time (s)")
        self.plot_prbs.add_pwm_axis("prbs")
        self.plot_prbs.add_curve("prbs", "u", label="Input u", color="#33aaff", step_mode=True)
        self.plot_prbs.add_curve("prbs", "y", label="Output y", color="#ff5555")
        self.prbs_plot_layout.addWidget(self.plot_prbs)

        self.plot_ctl = RealtimePlotWidget(parent=self)
        self.plot_ctl.add_panel("y", ylabel="Voltage (V)")
        self.plot_ctl.add_panel(
            "u",
            ylabel="Control u (V)",
            xlabel="Time (s)",
            secondary_ylabel="PWM",
            secondary_scale=51.0,
            link_x_to="y",
        )
        self.plot_ctl.add_curve("y", "r", label="Reference", color="#66ff66", dashed=True)
        self.plot_ctl.add_curve("y", "y", label="Measurement", color="#ff5555")
        self.plot_ctl.add_curve("u", "u", label="Control u", color="#33aaff", step_mode=True)
        self.control_plot_layout.addWidget(self.plot_ctl)
        # Replaced by the buffers of the worker, which fills them, when an experiment starts
        self.prbs_buffer = GrowableChannelBuffer(["requested", "u", "y"])
        self.control_buffer = GrowableChannelBuffer(["r", "y", "u", "raw", "pwm"])

    def _connect(self):
        self.button_refresh.clicked.connect(self.refresh_ports)
        self.button_start.clicked.connect(self.start_complete_cycle)
        self.button_stop.clicked.connect(self.stop_cycle)
        self.button_close.clicked.connect(self.close)
        self.button_browse.clicked.connect(self.browse)
        self.button_apply_setpoint.clicked.connect(self.apply_setpoint)
        for field in (self.spin_vmin, self.spin_vmax, self.spin_umin, self.spin_umax):
            field.valueChanged.connect(self._update_prbs_pwm)

    @Slot()
    def apply_setpoint(self):
        if self.worker is None or self.thread is None or not self.thread.isRunning():
            self.label_status.setText("Setpoint will be used in the next run.")
            return
        value = float(self.spin_setpoint.value())
        self.worker.update_setpoint(value)
        self.label_status.setText(f"Setpoint updated to {value:.4f} V.")

    @Slot()
    def refresh_ports(self):
        from .gui_helpers import list_serial_ports, port_label, restore_device

        current = self.combo_serial.currentData()
        self.combo_serial.clear()
        for p in list_serial_ports():
            self.combo_serial.addItem(port_label(p), p.device)
        restore_device(self.combo_serial, current)

    def _update_prbs_pwm(self):
        combo = getattr(self, "excitation_combo", None)
        self.label_prbs_pwm.setVisible(
            not self._incoming.get("simulate", False)
            and (combo is None or combo.currentData() == "prbs")
        )
        lower, upper = self.spin_umin.value(), self.spin_umax.value()
        low, high = self.spin_vmin.value(), self.spin_vmax.value()
        if lower >= upper or low >= high:
            self.label_prbs_pwm.setText("PWM levels · Check voltage limits")
            return
        low, high = (_pwm_count(float(np.clip(level, lower, upper))) for level in (low, high))
        self.label_prbs_pwm.setText(
            f"PWM levels · {low}/255 ({100 * low / 255:.3g}%) "
            f"and {high}/255 ({100 * high / 255:.3g}%)"
        )

    @staticmethod
    def _parse(text, name):
        try:
            value = ast.literal_eval(text)
        except Exception as exc:
            raise ValueError(f"Invalid {name}. Use Python list syntax.") from exc
        return np.asarray(value, dtype=float).reshape(-1)

    def _cfg(self):
        beta = ast.literal_eval(self.edit_beta.toPlainText())
        validate_beta(beta)
        simulate = bool(self._incoming.get("simulate", False))
        port = self.combo_serial.currentData()
        if not simulate and not port:
            raise ValueError("Select an Arduino serial port.")
        if (
            self.excitation_combo.currentData() == "prbs"
            and self.spin_vmin.value() >= self.spin_vmax.value()
        ):
            raise ValueError("Minimum PRBS voltage must be below maximum.")
        if self.spin_umin.value() >= self.spin_umax.value():
            raise ValueError("Minimum control output must be below maximum.")
        if not self.spin_umin.value() <= ARDUINO_SAFE_OUTPUT <= self.spin_umax.value():
            raise ValueError("Control limits must include the fixed safe output of 0 V.")
        cfg = {
            "simulate": simulate,
            "port": port,
            "baud": ARDUINO_BAUD_RATE,
            "ai_index": int(self.combo_ai.currentText()[1:]),
            "pwm_pin": int(self.combo_pwm.currentText()[1:]),
            "adc_min": ARDUINO_ADC_MIN,
            "adc_max": ARDUINO_ADC_MAX,
            "safe": ARDUINO_SAFE_OUTPUT,
            "u_min": self.spin_umin.value(),
            "u_max": self.spin_umax.value(),
            "Ts": self.spin_ts.value(),
            "collection_time": self.spin_collection_time.value(),
            "cycles": sample_count(self.spin_collection_time.value(), self.spin_ts.value()),
            "prbs_bits": self.spin_prbs_bits.value(),
            "prbs_seed": self.spin_prbs_seed.value(),
            "var_tb": int(self.spin_var_tb.value()),
            "v_min": self.spin_vmin.value(),
            "v_max": self.spin_vmax.value(),
            "l": self.spin_l.value(),
            "num_M": self._parse(self.edit_num_M.text(), "num_M"),
            "den_M": self._parse(self.edit_den_M.text(), "den_M"),
            "beta": beta,
            "setpoint": self.spin_setpoint.value(),
            "control_time": self.spin_control_time.value(),
            "plant_num": self._parse(self._incoming.get("numerator", "[1]"), "plant numerator"),
            "plant_den": self._parse(
                self._incoming.get("denominator", "[1,1]"), "plant denominator"
            ),
        }
        from .excitation_editor import configure_ddc_excitation

        return configure_ddc_excitation(self, cfg, arduino=True)

    @Slot()
    def start_complete_cycle(self):
        if self.thread is not None:
            return
        try:
            cfg = self._cfg()
        except Exception as exc:
            QMessageBox.warning(self, "Invalid configuration", str(exc))
            return
        prepare_cycle(self, cfg["simulate"])
        self.worker = ExperimentWorker(cfg)
        self.prbs_buffer = self.worker.prbs_buffer
        self.control_buffer = self.worker.control_buffer
        self._dirty = True
        self.thread = QThread(self)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.state.connect(self._state)
        self.worker.status.connect(self.label_status.setText)
        self.worker.progress.connect(self.progressBar.setValue)
        self.worker.collection_sample.connect(self._col_sample)
        self.worker.control_sample.connect(self._ctl_sample)
        self.worker.designed.connect(self._designed)
        self.worker.error.connect(self._worker_error)
        self.worker.finished.connect(self._finished)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._thread_finished)
        self.thread.finished.connect(self.thread.deleteLater)
        self.button_start.setEnabled(False)
        self.button_stop.setEnabled(True)
        self.button_refresh.setEnabled(False)
        self.thread.start()

    @Slot()
    def stop_cycle(self):
        if self.worker:
            self.worker.request_stop()
        self.button_stop.setEnabled(False)
        self.label_status.setText("Stopping safely...")

    @Slot(str)
    def _state(self, state):
        show_cycle_stage(self, state)

    @Slot(object)
    def _col_sample(self, item):
        k, n, t, u, y, cycle, over, raw_adc, valid, invalid, timeouts = item
        self.label_collection_sample.setText(f"{k} / {n}")
        self.label_collection_u.setText(f"{u:.4f} V")
        self.label_collection_y.setText(
            f"{y:.4f} V" + (f" | ADC {raw_adc}" if raw_adc is not None else "")
        )
        self.label_cycle_time.setText(
            f"{cycle:.5f} s | valid {valid}, invalid {invalid}, timeout {timeouts}"
        )
        self._dirty = True

    @Slot(object)
    def _ctl_sample(self, item):
        k, n, t, r, y, u, raw, sat, over, pwm_level = item
        self.label_control_sample.setText(f"{k} / {n}")
        self.label_current_y.setText(f"{y:.4f} V")
        self.label_current_u.setText(f"{u:.4f} V")
        self.label_raw_u.setText(f"{raw:.4f} V")
        self.label_saturation.setText("Yes" if sat else "No")
        self.label_overruns.setText(str(over))
        self._dirty = True

    @Slot(object)
    def _designed(self, item):
        rho, n, elapsed = item
        self.edit_rho.setPlainText(
            np.array2string(rho, precision=10, separator=", ", max_line_width=10000)
        )
        self.label_samples_used.setText(str(n))
        self.label_estimation_time.setText(f"{elapsed:.5f} s")
        self.label_design_status.setText("Valid")
        self.rho = rho

    @Slot(str)
    def _worker_error(self, message):
        self.label_status.setText(message)
        QMessageBox.critical(self, "Data-Driven Control", message)

    @Slot(object)
    def _finished(self, result):
        self.last_result = result
        self.button_stop.setEnabled(False)
        from .presentation import finish_cycle

        finish_cycle(self, result, "collection_time", "control_time")

    @Slot()
    def _thread_finished(self):
        self.thread.wait()  # finished is emitted before the thread deletes the worker
        self.worker = None
        self.thread = None
        self.button_start.setEnabled(not self._close_requested)
        self.button_refresh.setEnabled(True)
        if self._close_requested:
            QTimer.singleShot(0, self.close)

    def _draw(self):
        if not self._dirty:
            return
        self._dirty = False
        tc, prbs = self.prbs_buffer.snapshot()
        for name in ("u", "y"):
            self.plot_prbs.update_curve(name, tc, prbs[name])
        tt, ctl = self.control_buffer.snapshot()
        for name in ("r", "y", "u"):
            self.plot_ctl.update_curve(name, tt, ctl[name])

    @Slot()
    def browse(self):
        p = QFileDialog.getExistingDirectory(
            self, "Choose output directory", self.edit_path.text() or str(Path.home() / "Desktop")
        )
        if p:
            self.edit_path.setText(p)

    def save_data(self, path):
        from .presentation import save_ddc_recording

        return save_ddc_recording(path, self.last_result, self.edit_beta.toPlainText())

    # Compatibility with the previous outer widget.
    def check_board(self, board, hardware_id, ao, ai, terminal, simulate):
        self.setWindowTitle("NCbT   /   " + ("Simulation" if simulate else "Arduino"))
        self._incoming["simulate"] = bool(simulate)
        self.plot_prbs.panel("prbs").showAxis("right", not simulate)
        self._update_prbs_pwm()
        if hardware_id:
            from .gui_helpers import restore_device

            restore_device(self.combo_serial, hardware_id)
        if ao:
            self.combo_pwm.setCurrentText(str(ao[0]))
        if ai:
            self.combo_ai.setCurrentText(str(ai[0]))
        show_cycle_configuration(self, simulate)

    def set_parameters(
        self,
        rho,
        beta,
        numerator,
        denominator,
        setpoint,
        unit,
        equationvu,
        equationuv,
        period,
        path="",
        save=True,
        u_data_path=None,
        y_data_path=None,
        r_data_path=None,
        t_data_path=None,
        num_M=None,
        den_M=None,
        l=20,
        **kwargs,
    ):
        set_ddc_sample_period(self.spin_ts, float(period))
        self._incoming.update({"numerator": numerator, "denominator": denominator, "unit": unit})
        self.spin_setpoint.setValue(float(setpoint))
        self.check_save.setChecked(bool(save))
        self.edit_path.setText(path or (get_default_desktop_path() if save else ""))
        if beta is not None:
            self.edit_beta.setPlainText(repr(beta))
        if num_M is not None:
            self.edit_num_M.setText(repr(np.asarray(num_M).tolist()))
        if den_M is not None:
            self.edit_den_M.setText(repr(np.asarray(den_M).tolist()))
        self.spin_l.setValue(int(l))
        show_cycle_configuration(self, self._incoming.get("simulate", False))

    def closeEvent(self, event):
        if self.thread and self.thread.isRunning():
            if not self._close_requested:
                ans = QMessageBox.question(
                    self,
                    "Stop experiment",
                    "Stop the active experiment and close?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans == QMessageBox.No:
                    event.ignore()
                    return
                self._close_requested = True
                self.button_close.setEnabled(False)
                self.button_start.setEnabled(False)
                self.stop_cycle()
            event.ignore()
            return
        self.timer.stop()
        event.accept()
