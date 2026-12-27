import ast
import threading
import time
import traceback

import numpy as np
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QMessageBox,
    QSpinBox,
)
from scipy import signal as ss

from pydaq.utils.base import (
    NIDAQ_AVAILABLE,
    TerminalConfiguration,
    get_default_desktop_path,
    is_nidaq_available,
    nidaqmx,
)
from pydaq.utils.excitation import excitation_metadata, generate_excitation
from pydaq.utils.nidaq_engine import SingleSampleIO
from pydaq.utils.nidaq_timing import NITiming
from pydaq.utils.streaming import GrowableChannelBuffer
from pydaq.utils.timing import precise_sleep_until, sample_count

from ..data_driven_control import DataDrivenControl, DataDrivenController, validate_beta
from ..uis.ui_PyDAQ_data_driven_control_nidaq_window_dialog import (
    Ui_Dialog_Plot_Data_Driven_NIDAQ_Window,
)
from .ddc_matrix_inputs import install_matrix_inputs
from .presentation import prepare_cycle, show_cycle_configuration, show_cycle_stage
from .realtime_plot import RealtimePlotWidget

SAFE = 0.0


class ExperimentStopped(Exception):
    """The user stopped the experiment while data was being collected."""


class Worker(QObject):
    state = Signal(str)
    status = Signal(str)
    progress = Signal(int)
    sample = Signal(object)
    ctl = Signal(object)
    designed = Signal(object)
    error = Signal(str)
    finished = Signal(object)

    def __init__(self, c):
        super().__init__()
        self.c = c
        self.stop = threading.Event()
        self.prbs_buffer = GrowableChannelBuffer(["requested", "u", "y"])
        self.control_buffer = GrowableChannelBuffer(["r", "y", "u"])
        self.over = 0
        self._sp = float(c["sp"])
        self._sp_lock = threading.Lock()

    def update_setpoint(self, value):
        with self._sp_lock:
            self._sp = float(value)

    def current_setpoint(self):
        with self._sp_lock:
            return self._sp

    def halt(self):
        self.stop.set()

    def data(self):
        tc, prbs = self.prbs_buffer.to_lists()
        tt, ctl = self.control_buffer.to_lists()
        return {
            "collection_time": tc,
            "requested_prbs": prbs["requested"],
            "collection_input": prbs["u"],
            "collection_output": prbs["y"],
            "control_time": tt,
            "reference": ctl["r"],
            "measurement": ctl["y"],
            "control_action": ctl["u"],
        }

    def result(self, rho, state, error):
        data = self.data()
        data.update(
            collection_write_time=self.collection_writes,
            control_write_time=self.control_writes,
            requested_control=self.requested,
        )
        reports = {}
        for phase, key in (("collection", "collection_time"), ("control", "control_time")):
            if phase in self.clocks:
                clock, expected = self.clocks[phase]
                reports[phase] = clock.summary(data[key], expected)
            elif self.c["simulate"]:
                reports[phase] = dict(source="simulation", unit="s", samples=len(data[key]))
        result = dict(
            rho=rho, beta=self.c.get("beta"), data=data, timing=reports, state=state, error=error
        )
        from .prbs_designer import ddc_prbs_record

        record = ddc_prbs_record(self.c, len(data["collection_time"]), arduino=False)
        if record is not None:
            result["prbs_design"] = record
        waveform = self.c.get("excitation_waveform")
        if waveform is not None:
            result["excitation"] = excitation_metadata(
                self.c["excitation_kind"],
                self.c["excitation_parameters"],
                self.c["Ts"],
                waveform,
                len(data["collection_time"]),
            )
        return result

    def start_phase(self, io, phase, expected):
        if io is None:
            return
        clock = NITiming(self.c["ai"].split("/")[0], self.c["Ts"], [self.c["ai"]])
        clock.output_source = "host write completion"
        self.clocks[phase] = (clock, expected)
        self.phase_clock = clock
        io.begin(clock, shared_clock=False)

    def sim(self):
        # Plant coefficients are discrete-time q^-1 vectors, matching the GUI.
        b = np.asarray(self.c["pn"], dtype=float).reshape(-1)
        a = np.asarray(self.c["pd"], dtype=float).reshape(-1)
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
        return [b, a, np.zeros(max(len(a), len(b)) - 1, dtype=float)]

    @staticmethod
    def simoutput(u, s):
        """Output the next sample reads while u is held, without advancing the plant."""
        b, a, zi = s
        return float(b[0] * u + (zi[0] if zi.size else 0.0))

    def simstep(self, u, s):
        b, a, zi = s
        o, zf = ss.lfilter(b, a, [float(u)], zi=zi)
        s[2][:] = zf
        value = float(o[0])
        if not np.isfinite(value):
            raise FloatingPointError("The simulated plant produced a non-finite output.")
        return value

    def wait(self, t):
        if self.phase_clock and self.phase_clock.rate_hz:
            return
        if t > time.perf_counter():
            precise_sleep_until(t, stop_event=self.stop)
        else:
            self.over += 1
            if self.phase_clock is not None:
                self.phase_clock.host_overruns += 1

    @Slot()
    def run(self):
        ao = ai = io = None
        rho = None
        state, error = "FINISHED", None
        self.phase_clock = None
        self.clocks = {}
        self.collection_writes = []
        self.control_writes = []
        self.requested = []
        try:
            c = self.c
            simstate = self.sim() if c["simulate"] else None
            if not c["simulate"]:
                ao = nidaqmx.Task()
                ai = nidaqmx.Task()
                ao.ao_channels.add_ao_voltage_chan(c["ao"], min_val=c["umin"], max_val=c["umax"])
                ai.ai_channels.add_ai_voltage_chan(
                    c["ai"],
                    terminal_config={
                        "Diff": TerminalConfiguration.DIFF,
                        "RSE": TerminalConfiguration.RSE,
                        "NRSE": TerminalConfiguration.NRSE,
                    }[c["terminal"]],
                )
                io = SingleSampleIO(ai, 1, ao)
                io.write(SAFE)
            self.state.emit("COLLECTING")
            waveform = c.get("excitation_waveform")
            if waveform is None:
                waveform = generate_excitation(
                    "prbs",
                    c["cycles"],
                    c["Ts"],
                    bits=c["bits"],
                    seed=c["seed"],
                    samples_per_bit=c["tb"],
                    low=0,
                    high=c["vmax"] - c["vmin"],
                )
                p = waveform.values + c["vmin"]
            else:
                p = waveform.values
            last_pct, last_ui = -1, 0.0
            self.start_phase(io, "collection", c["cycles"])
            start = time.perf_counter()
            for k, requested in enumerate(p):
                if self.stop.is_set():
                    raise ExperimentStopped
                u = float(np.clip(requested, c["umin"], c["umax"]))
                if c["simulate"]:
                    y = self.simstep(u, simstate)
                else:
                    y = float(io.read()[0])
                    io.write(u)
                t = k * c["Ts"] if io is None else io.read_time
                self.collection_writes.append(t if io is None else io.write_time)
                self.prbs_buffer.append_sample(t, {"requested": requested, "u": u, "y": y})
                now_ui = time.monotonic()
                if k == 0 or k == c["cycles"] - 1 or now_ui - last_ui >= 0.02:
                    last_ui = now_ui
                    self.sample.emit((k + 1, c["cycles"], t, u, y))
                pct = int(100 * (k + 1) / c["cycles"])
                if pct != last_pct:
                    last_pct = pct
                    self.progress.emit(pct)
                self.wait(start + (k + 1) * c["Ts"])
            if ao:
                io.pause()
                ao.write(SAFE)
            if self.stop.is_set():
                raise ExperimentStopped
            tc, prbs = self.prbs_buffer.snapshot()
            if self.phase_clock is not None and not self.phase_clock.regular(tc):
                raise ValueError(
                    "Irregular NI-DAQ collection. Increase Ts before controller design."
                )
            if c.get("prbs_selection") and len(tc) != c["cycles"]:
                raise ValueError("The complete PRBS period was not recorded.")
            if np.ptp(prbs["y"]) < 0.01:
                raise ValueError("Measured output is constant. NCbT was not executed.")
            self.state.emit("DESIGNING")
            d = DataDrivenControl(beta=c["beta"], setpoint=c["sp"], period=c["Ts"])
            estimate_started = time.monotonic()
            if c.get("excitation_waveform") is not None:
                from ..utils.excitation import validate_ddc_samples

                validate_ddc_samples(
                    tc, prbs["u"], prbs["y"], c["cycles"], c["Ts"], c["l"], len(c["beta"])
                )
            coefficients = np.asarray(
                d.tune_ncbt_open_loop(
                    prbs["u"],
                    prbs["y"],
                    c["numM"],
                    c["denM"],
                    c["Ts"],
                    tc,
                    c["l"],
                    c["beta"],
                )
            )
            elapsed = time.monotonic() - estimate_started
            if not np.all(np.isfinite(coefficients)):
                raise ValueError("NCbT returned non-finite coefficients.")
            ctrl = DataDrivenController(coefficients, c["beta"])
            rho = coefficients
            self.designed.emit((rho, len(tc), elapsed))
            if self.stop.is_set():
                raise ExperimentStopped
            self.state.emit("CONTROLLING")
            self.progress.emit(0)
            n = sample_count(c["ct"], c["Ts"])
            u = SAFE
            held = self.simoutput(SAFE, simstate) if c["simulate"] else None
            last_pct = -1
            last_ui = 0.0
            self.start_phase(io, "control", n)
            start = time.perf_counter()
            for k in range(n):
                if self.stop.is_set():
                    raise ExperimentStopped
                # Read y(k), compute u(k) and write it in the same period: the loop NCbT designs.
                y = held if c["simulate"] else float(io.read()[0])
                t = k * c["Ts"] if io is None else io.read_time
                sp = self.current_setpoint()
                u = float(np.clip(ctrl.update(sp - y), c["umin"], c["umax"]))
                if c["simulate"]:
                    self.simstep(u, simstate)
                    held = self.simoutput(u, simstate)
                else:
                    io.write(u)
                applied = u
                self.control_writes.append(t if io is None else io.write_time)
                self.requested.append(u)
                self.control_buffer.append_sample(t, {"r": sp, "y": y, "u": applied})
                now_ui = time.monotonic()
                if k == 0 or k == n - 1 or now_ui - last_ui >= 0.02:
                    last_ui = now_ui
                    self.ctl.emit((k + 1, n, t, sp, y, applied, self.over))
                pct = int(100 * (k + 1) / n)
                if pct != last_pct:
                    last_pct = pct
                    self.progress.emit(pct)
                self.wait(start + (k + 1) * c["Ts"])
        except ExperimentStopped:
            state = "STOPPED"
        except Exception as e:
            if self.phase_clock is not None:
                self.phase_clock.error = str(e)
            state, error = "FAILED", f"{type(e).__name__}: {e}"
            traceback.print_exc()
        finally:
            if ao is not None:
                try:
                    ao.write(SAFE)
                except Exception:
                    pass
                try:
                    ao.close()
                except Exception:
                    pass
            if ai is not None:
                try:
                    ai.close()
                except Exception:
                    pass
        self.state.emit(state)
        if error:
            self.error.emit(error)
        self.finished.emit(self.result(rho, state, error))


class Data_Driven_Control_NIDAQ_Window_Dialog(QDialog, Ui_Dialog_Plot_Data_Driven_NIDAQ_Window):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setupUi(self)
        install_matrix_inputs(
            self, [("edit_num_M", "vector"), ("edit_den_M", "vector"), ("edit_beta", "beta")]
        )
        self._style_numeric_controls()
        self._close_requested = False
        self._dirty = False
        self.worker = self.thread = None
        self.result = None
        self.cfg0 = {}
        self.prbs_buffer = GrowableChannelBuffer(["u", "y"])
        self.control_buffer = GrowableChannelBuffer(["r", "y", "u"])
        self.makeplots()
        self.button_refresh.clicked.connect(self.refresh)
        self.combo_device.currentIndexChanged.connect(self.channels)
        self.combo_terminal.currentTextChanged.connect(
            lambda: self.offer_inputs(
                [self.combo_ai.currentText()] if self.combo_ai.currentText() else []
            )
        )
        self.button_start.clicked.connect(self.start)
        self.button_stop.clicked.connect(self.stop)
        self.spin_setpoint.valueChanged.connect(self._setpoint_changed)
        self.button_close.clicked.connect(self.close)
        self.button_browse.clicked.connect(self.browse)
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.draw)
        self.timer.start(100)
        from .presentation import style_cycle

        style_cycle(self, "NI-DAQ")
        from .prbs_designer import install_ddc_prbs_designer

        install_ddc_prbs_designer(self, arduino=False)
        from .excitation_editor import install_ddc_excitation_menu

        install_ddc_excitation_menu(self, arduino=False)
        self.check_save.setChecked(True)
        self.edit_path.setText(get_default_desktop_path())

    def _style_numeric_controls(self):
        # Explicit local QSS overrides the global PYDAQ style for these controls.
        # Separate up/down subcontrols occupy the upper and lower half.
        arrow_style = """
  QSpinBox, QDoubleSpinBox {
      background-color: #4d4d4d;
      color: white;
      border: 1px solid #a6a6a6;
      min-height: 28px;
      padding-right: 20px;
  }
  QSpinBox::up-button, QDoubleSpinBox::up-button {
      subcontrol-origin: padding;
      subcontrol-position: top right;
      width: 17px;
      height: 13px;
      background-color: #004f00;
      border-top: 1.5px solid #7fa77f;
      border-left: 1.5px solid #7fa77f;
      border-bottom: 1.5px solid #000000;
      border-right: 1.5px solid #000000;
  }
  QSpinBox::down-button, QDoubleSpinBox::down-button {
      subcontrol-origin: padding;
      subcontrol-position: bottom right;
      width: 17px;
      height: 13px;
      background-color: #004f00;
      border-top: 1.5px solid #7fa77f;
      border-left: 1.5px solid #7fa77f;
      border-bottom: 1.5px solid #000000;
      border-right: 1.5px solid #000000;
  }
  QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
      image: url(:/imgs/imgs/drop_up_arrow.png);
      width: 9px;
      height: 7px;
  }
  QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
      image: url(:/imgs/imgs/drop_down_arrow.png);
      width: 9px;
      height: 7px;
  }
  QSpinBox::up-button:hover, QSpinBox::down-button:hover,
  QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {
      background-color: #003200;
  }
  """
        for box in self.findChildren(QSpinBox) + self.findChildren(QDoubleSpinBox):
            box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            box.setMinimumHeight(32)
            box.setStyleSheet(arrow_style)

    def makeplots(self):
        # NI-DAQ: measured analog output and control voltage; no PWM plot.
        self.plot_prbs = RealtimePlotWidget(parent=self)
        self.plot_prbs.add_panel("prbs", ylabel="Voltage (V)", xlabel="Time (s)")
        self.plot_prbs.add_curve("prbs", "u", label="Input u", color="#33aaff", step_mode=True)
        self.plot_prbs.add_curve("prbs", "y", label="Output y", color="#ff5555")
        self.prbs_plot_layout.addWidget(self.plot_prbs)

        self.plot_ctl = RealtimePlotWidget(parent=self)
        self.plot_ctl.add_panel("y", ylabel="Voltage (V)")
        self.plot_ctl.add_panel("u", ylabel="Control u (V)", xlabel="Time (s)", link_x_to="y")
        self.plot_ctl.add_curve("y", "r", label="Reference", color="#66ff66", dashed=True)
        self.plot_ctl.add_curve("y", "y", label="Measurement", color="#ff5555")
        self.plot_ctl.add_curve("u", "u", label="Control u", color="#33aaff", step_mode=True)
        self.control_plot_layout.addWidget(self.plot_ctl)

    def refresh(self):
        from .gui_helpers import restore_device

        old = self.combo_device.currentData()
        ai, ao = self.combo_ai.currentText(), self.combo_ao.currentText()
        self.combo_device.clear()
        if is_nidaq_available():
            for d in nidaqmx.system.System.local().devices:
                self.combo_device.addItem(f"{d.product_type} ({d.name})", d.name)
        restore_device(self.combo_device, old)
        self.channels()
        if old and old == self.combo_device.currentData():
            self.offer_inputs([ai] if ai else [])
            if ao:
                self.combo_ao.setCurrentIndex(self.combo_ao.findText(ao))

    def channels(self):
        self.combo_ai.clear()
        self.combo_ao.clear()
        n = self.combo_device.currentData()
        if NIDAQ_AVAILABLE and n:
            d = nidaqmx.system.device.Device(n)
            self.combo_ao.addItems(d.ao_physical_chans.channel_names)
        self.offer_inputs()

    def offer_inputs(self, selected=None):
        from .gui_helpers import fill_ni_input_combo

        fill_ni_input_combo(
            self.combo_ai,
            self.combo_device.currentData(),
            self.combo_terminal.currentText(),
            selected,
        )

    def set_parameters(
        self,
        device,
        ai,
        ao,
        terminal,
        Ts,
        sp,
        beta,
        numM,
        denM,
        l,
        simulate,
        pn,
        pd,
        path="",
        save=True,
    ):
        from .gui_helpers import set_ddc_sample_period

        set_ddc_sample_period(self.spin_ts, Ts)
        self.setWindowTitle("NCbT   /   " + ("Simulation" if simulate else "NI-DAQ"))
        self.cfg0 = dict(
            device=device,
            ai=ai,
            ao=ao,
            terminal=terminal,
            Ts=Ts,
            sp=sp,
            beta=beta,
            numM=numM,
            denM=denM,
            l=l,
            simulate=simulate,
            pn=pn,
            pd=pd,
        )
        if device:
            from .gui_helpers import restore_device

            restore_device(self.combo_device, device)
        self.combo_terminal.setCurrentText(terminal)
        if ai:
            self.combo_ai.setCurrentText(str(ai))
        if ao:
            self.combo_ao.setCurrentText(str(ao))
        self.edit_path.setText(path or (get_default_desktop_path() if save else ""))
        self.check_save.setChecked(save)
        self.spin_setpoint.setValue(sp)
        self.combo_terminal.setCurrentText(terminal)
        self.edit_beta.setPlainText(repr(beta))
        self.edit_num_M.setText(repr(np.asarray(numM, dtype=float).tolist()))
        self.edit_den_M.setText(repr(np.asarray(denM, dtype=float).tolist()))
        self.spin_l.setValue(int(l))
        show_cycle_configuration(self, simulate)

    def cfg(self):
        c = self.cfg0.copy()
        c.update(
            device=self.combo_device.currentData(),
            ai=self.combo_ai.currentText(),
            ao=self.combo_ao.currentText(),
            terminal=self.combo_terminal.currentText(),
            Ts=self.spin_ts.value(),
            sp=self.spin_setpoint.value(),
            beta=ast.literal_eval(self.edit_beta.toPlainText()),
            numM=ast.literal_eval(self.edit_num_M.text()),
            denM=ast.literal_eval(self.edit_den_M.text()),
            l=self.spin_l.value(),
            bits=self.spin_prbs_bits.value(),
            seed=self.spin_prbs_seed.value(),
            tb=self.spin_var_tb.value(),
            cycles=sample_count(self.spin_collection_time.value(), self.spin_ts.value()),
            vmin=self.spin_vmin.value(),
            vmax=self.spin_vmax.value(),
            umin=self.spin_umin.value(),
            umax=self.spin_umax.value(),
            ct=self.spin_control_time.value(),
            pn=np.asarray(ast.literal_eval(c.get("pn", "[1]")), float),
            pd=np.asarray(ast.literal_eval(c.get("pd", "[1,1]")), float),
        )
        validate_beta(c["beta"])
        from .excitation_editor import configure_ddc_excitation

        return configure_ddc_excitation(self, c, arduino=False)

    def _setpoint_changed(self, value):
        if self.worker is not None:
            self.worker.update_setpoint(value)

    def start(self):
        if self.thread is not None:
            return
        try:
            c = self.cfg()
            if not c.get("simulate") and not all(c.get(key) for key in ("device", "ai", "ao")):
                raise ValueError(
                    " ".join(
                        filter(
                            None,
                            (
                                "Select the NI-DAQ device and both physical channels.",
                                self.combo_ai.toolTip(),
                            ),
                        )
                    )
                )
            if not c.get("simulate"):
                from .gui_helpers import check_ni_inputs

                check_ni_inputs([c["ai"]], c["terminal"])
        except Exception as e:
            QMessageBox.warning(self, "Configuration", str(e))
            return
        self.result = None
        prepare_cycle(self, c["simulate"])
        self.label_status.setText(
            "Collecting excitation data..."
            if c.get("excitation_kind")
            else "Collecting PRBS data..."
        )
        self.worker = Worker(c)
        self.prbs_buffer = self.worker.prbs_buffer
        self.control_buffer = self.worker.control_buffer
        self._dirty = True
        self.thread = QThread(self)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.state.connect(self.state)
        self.worker.status.connect(self.label_status.setText)
        self.worker.progress.connect(self.progressBar.setValue)
        self.worker.sample.connect(self.sample)
        self.worker.ctl.connect(self.control)
        self.worker.designed.connect(self.show_rho)
        self.worker.error.connect(self.worker_error)
        self.worker.finished.connect(self._finished)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._thread_finished)
        self.thread.finished.connect(self.thread.deleteLater)
        self.button_start.setEnabled(False)
        self.button_stop.setEnabled(True)
        self.button_refresh.setEnabled(False)
        self.thread.start()

    @Slot(str)
    def worker_error(self, e):
        self.label_status.setText(e)
        QMessageBox.critical(self, "NI-DAQ", e)

    @Slot(object)
    def show_rho(self, estimate):
        rho, samples, elapsed = estimate
        self.edit_rho.setPlainText(np.array2string(rho, precision=10, max_line_width=10000))
        self.label_samples_used.setText(str(samples))
        self.label_estimation_time.setText(f"{elapsed:.5f} s")
        self.label_design_status.setText("Valid")

    @Slot(str)
    def state(self, state):
        show_cycle_stage(self, state)

    def sample(self, v):
        self._dirty = True

    def control(self, v):
        k, n, t, r, y, u, o = v
        self._dirty = True
        self.label_current_y.setText(f"{y:.4f} V")
        self.label_current_u.setText(f"{u:.4f} V")
        self.label_overruns.setText(str(o))

    def stop(self):
        if self.worker:
            self.worker.halt()

    @Slot(object)
    def _finished(self, r):
        self.result = r
        self.button_stop.setEnabled(False)
        from .presentation import finish_cycle

        finish_cycle(self, r, "collection_time", "control_time")
        state = self.label_state.text()
        if r.get("error"):
            self.label_status.setText(r["error"])
        elif self.cfg0.get("simulate"):
            self.label_status.setText(f"Simulation • {state.title()}")
        elif state in ("FAILED", "STOPPED"):
            self.label_status.setText(f"NI-DAQ • {state.title()}")

    def save_data(self, path):
        from .presentation import save_ddc_recording

        return save_ddc_recording(path, self.result, self.edit_beta.toPlainText())

    def browse(self):
        p = QFileDialog.getExistingDirectory(self, "Output directory")
        self.edit_path.setText(p) if p else None

    def draw(self):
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
    def _thread_finished(self):
        self.thread.wait()  # finished is emitted before the thread deletes the worker
        self.worker = None
        self.thread = None
        self.button_start.setEnabled(not self._close_requested)
        self.button_refresh.setEnabled(True)
        if self._close_requested:
            QTimer.singleShot(0, self.close)

    def reject(self):
        if self.thread is not None:
            self.close()
            return
        self.timer.stop()
        super().reject()

    def closeEvent(self, event):
        if self.thread is not None:
            if not self._close_requested:
                self._close_requested = True
                self.label_status.setText("Stopping experiment and releasing NI-DAQ tasks...")
                self.button_close.setEnabled(False)
                self.button_start.setEnabled(False)
                self.stop()
            event.ignore()
            return
        self.timer.stop()
        event.accept()
