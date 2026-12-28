import threading
import time
import warnings

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QLabel, QSizePolicy

from pydaq.utils.arduino_schedule import DeadlineMissed
from pydaq.utils.base import Base, get_default_desktop_path
from pydaq.utils.streaming import GrowableChannelBuffer, StopEvent
from pydaq.utils.timing import precise_sleep_until

from ..pid_control import PIDControl
from ..uis.ui_PyDAQ_pid_control_window_dialog import Ui_Dialog_Plot_PID_Window
from .gui_helpers import show_error
from .presentation import style_dialog
from .realtime_plot import RealtimePlotWidget


class PID_Control_Window_Dialog(QDialog, Ui_Dialog_Plot_PID_Window, Base):
    # Signal to send back to QWidget the values
    send_values = Signal(float, float, float, int, float)
    control_failed = Signal(str)  # Emitted by the control thread if the board stops answering
    control_warning = Signal(str)

    def __init__(self, *args):
        super().__init__()
        self.setupUi(self)
        style_dialog(self)
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))
        self.setWindowTitle("PYDAQ - PID Control")
        self.pushButton_startstop.clicked.connect(self.stopstart)
        self.pushButton_close.clicked.connect(self.go_back)
        self.pushButton_apply.clicked.connect(self.apply_parameters)
        self.comboBox_TypeDialog.currentIndexChanged.connect(self.on_type_combo_changed)
        self.simulate = True  # No hardware is assigned until check_board runs.
        self.paused = False
        self.pid = None
        self.control_error = None
        self.control_running = False

        self.path = get_default_desktop_path()  # Defining default path
        self.plot_widget = RealtimePlotWidget(parent=self)
        self.plot_widget.add_panel("output", ylabel="Voltage (V)")
        self.plot_widget.add_panel("error", ylabel="Error", link_x_to="output")
        self.plot_widget.add_panel(
            "control", ylabel="Control u (V)", xlabel="Time (s)", link_x_to="output"
        )
        self.plot_widget.add_curve("output", "output", label="Output", color="#4EA8DE")
        self.plot_widget.add_curve(
            "output", "setpoint", label="Setpoint", color="#FF9F1C", dashed=True
        )
        self.plot_widget.add_curve("error", "error", label="Error", color="#E71D36")
        self.plot_widget.add_curve("control", "control", label="u(t)")
        self.image_layout.addWidget(self.plot_widget)
        self.plot_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.plot_widget.setMinimumHeight(400)
        self._layout_workbench()

        self.k = 0
        self.buffer = GrowableChannelBuffer(["output", "error", "setpoint", "control"])
        self.elapsed_time = 0.0
        self.ni_timing = None
        self._stop_event = StopEvent()

        self._last_drawn_version = 0
        self.plot_timer = QTimer(self)
        self.plot_timer.setInterval(33)
        self.plot_timer.timeout.connect(self._update_plot_gui_safe)
        self.control_failed.connect(self._on_control_failed)
        self.control_warning.connect(self.pause_hint.setText)

    def _layout_workbench(self):
        from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

        self.resize(1140, 700)
        self.mode_label = QLabel("PID Control")
        self.mode_label.setStyleSheet(
            "background:#16325F; color:white; font-size:18px; font-weight:bold; padding:10px;"
        )
        self.verticalLayout.insertWidget(0, self.mode_label)
        self.verticalLayout.removeWidget(self.scrollArea)
        content = QHBoxLayout()
        self.verticalLayout.addLayout(content, 1)
        content.addWidget(self.frame_image, 3)
        content.addWidget(self.scrollArea, 2)
        self.scrollArea.setFrameShape(self.scrollArea.Shape.NoFrame)
        self.frame_image.setFrameShape(self.frame_image.Shape.NoFrame)
        self.widget_3.setStyleSheet("#widget_3 { background:#C7D7E2; }")
        self.widget_3.setFixedHeight(54)
        self.pause_hint = QLabel()
        self.hboxLayout.insertWidget(0, self.pause_hint, 1)
        self.pushButton_startstop.setMinimumWidth(100)
        self._update_pause_action()
        self.pushButton_apply.setText("Apply changes")
        self.verticalLayout.addWidget(self.widget_3)
        self.widget_image.setMinimumSize(0, 0)
        self.plot_widget.setMinimumSize(300, 240)
        self.widget_3.setMinimumWidth(0)
        self.verticalLayout_3.removeWidget(self.pushButton_apply)
        field_container = self.doubleSpinBox_DisturbeDialog.parentWidget()
        field_index = self.gridLayout.indexOf(field_container)
        row, column, _, _ = self.gridLayout.getItemPosition(field_index)
        margins = field_container.layout().contentsMargins()
        actions = QVBoxLayout()
        actions.setContentsMargins(margins.left(), margins.top(), margins.right(), 0)
        actions.addWidget(self.pushButton_apply, alignment=Qt.AlignmentFlag.AlignLeft)

        self.saturation = QLabel(self.widget_2)
        self.saturation.setAccessibleName("Control saturation")
        self.saturation.setWordWrap(True)
        self.saturation.hide()
        actions.addWidget(self.saturation)
        self.gridLayout.addLayout(actions, row + 1, column)
        self.verticalLayout_3.addStretch()

    def stopstart(self):
        if self.paused:
            self._join_threads()  # the previous loop must end before a new one uses the board
        self.paused = not self.paused
        if self.paused:
            if getattr(self.pid, "timing", None):
                self.pid.timing.parser.pauses += 1
            if self.ni_timing:
                self.ni_timing.pauses += 1
            self.plot_running = False
            self.control_running = False
            self._stop_event.set()
            self.plot_timer.stop()
        else:
            self.plot_running = True
            self.control_running = True
        self._update_pause_action()
        if not self.paused:
            self.start_threaded_control()

    def _update_pause_action(self):
        self.pushButton_startstop.setText("Start" if self.paused else "Stop")
        self.pause_hint.setText(
            "Paused. Start resumes the loop."
            if self.paused
            else "Stop pauses the loop. Close ends the session."
        )
        self.pushButton_startstop.setStyleSheet(
            ""
            if self.paused
            else (
                "QPushButton:enabled { background:#983720; color:white; }"
                "QPushButton:enabled:hover { background:#B04328; }"
                "QPushButton:enabled:pressed { background:#6E2514; padding-top:2px; padding-left:2px; }"
            )
        )

    def _join_threads(self):
        thread = getattr(self, "control_thread", None)
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join()

    def go_back(self):  # def to save and go back
        if hasattr(self, "_already_closed") and self._already_closed:
            return

        self.plot_running = False
        self.control_running = False
        self._stop_event.set()
        self.plot_timer.stop()
        self._already_closed = True
        self._join_threads()  # the board is released only after the loop stops using it

        if hasattr(self, "backend_args"):
            self._release_hardware()
        time_var, data = self.buffer.to_lists()
        if self.pid is not None:  # what the tab returns, as LQRControl does
            self.pid.time_var, self.pid.data = time_var, data
        if (
            getattr(self, "save", False) and self.buffer.count > 0
        ):  # save if wanted and if there is data
            from ..utils.base import experiment_folder

            print("\n[PYDAQ] Saving data ...")
            target = experiment_folder(self.path, "pid_control")
            self.path = str(target)
            self.saved_path = target
            if self.pid is not None:
                self.pid.path = str(target)
                self.pid.saved_path = target
            self._save_data(time_var, "time.dat")
            if getattr(self.pid, "timing", None):
                self.pid.timing.save(self.path)
            elif self.ni_timing:
                self._save_data(self.control_times, "control_write_time.dat")
                self.ni_timing.save(self.path, time_var)
            elif hasattr(self, "backend_args"):
                from ..utils.base import save_timing_json

                self._save_data(self.control_times, "control_write_time.dat")
                save_timing_json(self.path, self.pid.industrial_timing.to_timing_summary(time_var))
            elif self.simulate:
                self._save_simulation_clock(time_var)
            self._save_data(data["output"], "measurement.dat")
            self._save_data(data["error"], "tracking_error.dat")
            self._save_data(data["setpoint"], "setpoint.dat")
            self._save_data(data["control"], "control_action.dat")
            print(f"\n[PYDAQ] Data saved to {self.path} ...")

        kp = getattr(self, "kp", None)
        ki = getattr(self, "ki", None)
        kd = getattr(self, "kd", None)
        self.send_values.emit(  # sending the values to QWidget
            kp if kp is not None else 0.0,
            ki if ki is not None else 0.0,
            kd if kd is not None else 0.0,
            getattr(self, "index", 0),
            getattr(self, "setpoint", 0.0),
        )

        if not hasattr(self, "backend_args"):
            self._release_hardware()
        self.close()

    def _on_control_failed(self, message):
        """Stop the session after a hardware error in the control thread."""
        if getattr(self, "_already_closed", False):
            return
        self.plot_running = False
        self.control_running = False
        self.control_error = message
        self._stop_event.set()
        self.plot_timer.stop()
        self.pushButton_startstop.setEnabled(False)
        self._join_threads()
        self._release_hardware()
        warnings.warn(f"[PYDAQ] PID control stopped: {message}", stacklevel=2)
        self.pause_hint.setText(message)
        show_error(f"PID control stopped: {message}")

    def _release_hardware(self):
        """Turn the outputs off and close the port or the NI-DAQ tasks."""
        if self.pid is None:
            return
        if self.simulate:
            print("\n[PYDAQ] Closing simulation ...")
        elif self.board == "industrial":
            self.pid.close_backend()
        elif self.board == "arduino":  # Stop the event and close the dialog
            if hasattr(self.pid, "ser") and self.pid.ser.is_open:
                try:
                    stop_parts = []
                    # Ensure 'self.pid.ao_channels' is the correct variable holding the output channels
                    for ch in self.pid.ao_channels:
                        pin_num = ch.replace("D", "")
                        stop_parts.append(f"{pin_num}:0")

                    # Turning off all outputs with the unified firmware format (e.g., "9:0")
                    self.pid.ser.write((",".join(stop_parts) + "\n").encode())
                except Exception as e:
                    print("\n[PYDAQ] Warning when sending stop command to Arduino:", e)
                self.pid.ser.close()  # Closing port
        elif self.board == "nidaq":
            try:
                if hasattr(self.pid, "task_ao") and self.pid.task_ao:
                    n_ao = len(self.ao_channels)
                    if n_ao == 1:
                        self.pid.task_ao.write(0.0)
                    else:
                        self.pid.task_ao.write([0.0] * n_ao)
            except Exception as e:
                print("\n[PYDAQ] Warning when turning off the NI-DAQ output:", e)
            self.pid._close_nidaq_tasks()

    def closeEvent(self, event):
        # Ensures the same behavior as the "CLOSE" or "SAVE AND CLOSE" button
        if not hasattr(self, "_already_closed"):
            self.go_back()
        event.accept()  # The event needs to be explicitly accepted for PySide6 to close the window

    def _set_ki(self, ki):
        """Change Ki keeping Ki * integral, so the control effort does not jump."""
        if self.pid.Ki and ki:
            self.pid.integral *= self.pid.Ki / ki
        elif self.pid.Ki != ki:
            self.pid.integral = 0.0  # the integral action starts or ends here
        self.pid.Ki = ki

    def apply_parameters(self):  # apply all pid parameters while the event goes on
        try:
            self.setpoint = self.doubleSpinBox_SetpointDialog.value()
            if self.pid is not None:
                self.pid.setpoint = self.setpoint
        except ValueError:
            pass  # Ignore invalid input
        if self.doubleSpinBox_KpDialog.isEnabled():  # changing Kp Ki and Kd parameters
            self.kp = self.doubleSpinBox_KpDialog.value()
            if self.pid is not None:
                self.pid.Kp = self.kp
        else:
            self.kp = None
            if self.pid is not None:
                self.pid.Kp = 0
        if self.doubleSpinBox_KiDialog.isEnabled():
            self.ki = self.doubleSpinBox_KiDialog.value()
        else:
            self.ki = None
        if self.pid is not None:
            self._set_ki(self.ki or 0)
        if self.doubleSpinBox_KdDialog.isEnabled():
            self.kd = self.doubleSpinBox_KdDialog.value()
            if self.pid is not None:
                self.pid.Kd = self.kd
        else:
            self.kd = None
            if self.pid is not None:
                self.pid.Kd = 0
        self.disturbe = self.doubleSpinBox_DisturbeDialog.value()  # changing the disturbe
        if self.pid is not None:
            self.pid.disturbe = self.disturbe

    # Both function below are to set the comboBox enabled/desabled status
    def on_type_combo_changed(self, index):
        if index == 0:
            self.enable_pid_parameters(True, False, False)
        elif index == 1:
            self.enable_pid_parameters(True, True, False)
        elif index == 2:
            self.enable_pid_parameters(True, False, True)
        elif index == 3:
            self.enable_pid_parameters(True, True, True)
        self.index = index

    # Defining the fuctions
    def set_parameters(
        self,
        kp,
        ki,
        kd,
        index,
        numerator,
        denominator,
        setpoint,
        unit,
        equationvu,
        equationuv,
        period,
        path,
        save,
    ):
        self.kp = kp if kp is not None else 1
        self.ki = ki if ki is not None else 0
        self.kd = kd if kd is not None else 0
        self.numerator = numerator if numerator else "1"
        self.denominator = denominator if denominator else "s+0.2"
        self.index = index if index else 0
        self.setpoint = setpoint if setpoint else 0.0
        self.unit = unit if unit else "Voltage (V)"
        self.calibration_equation_vu = equationvu
        self.calibration_equation_uv = equationuv
        self.period = period if period is not None else 1
        self.path = path if path else get_default_desktop_path()
        self.save = save
        self._check_path()
        self.set_text()
        self.on_type_combo_changed(self.index)
        self.init_plot()
        return self.start_control()

    # Inicializate variables and start controling
    def start_control(self):
        try:
            self.buffer.clear()
            self.ni_timing = None
            self.control_times = []
            if not np.isfinite(self.period) or self.period <= 0:
                raise ValueError("Sample period must be greater than 0 s.")

            self.pid = PIDControl(
                self.kp,
                self.ki,
                self.kd,
                self.setpoint,
                self.numerator,
                self.denominator,
                self.calibration_equation_vu,
                self.calibration_equation_uv,
                self.unit,
                self.period,
            )
            started = self.check_start()
        except Exception as e:
            started = False
            self._release_hardware()
            warnings.warn(f"[PYDAQ] Error starting control: {e}", stacklevel=2)
            show_error(f"Could not start PID control at Ts = {self.period:g} s: {e}")

        if started:
            from .presentation import feedback_mode

            self.setWindowTitle("PYDAQ - PID Control • " + feedback_mode(self.pid))
            self.start_threaded_control()
        else:
            self.pushButton_startstop.setEnabled(False)
        return started

    def start_threaded_control(self):
        self.plot_running = True
        self.control_running = True
        self.ts = self.period
        self.k = 1

        self._stop_event = StopEvent()
        if getattr(self.pid, "timing", None):
            self.pid.timing.stopped = self._stop_event.is_set
        self.control_thread = threading.Thread(target=self.control_loop_task, daemon=True)
        self.control_thread.start()
        self.plot_timer.start(33)

    def control_loop_task(self):
        st_worker = time.perf_counter()
        self.t0 = st_worker
        self.k = 0
        missed_deadlines = 0

        try:
            while not self.paused:
                if not self.control_running:
                    break

                if self.simulate:
                    outputs, errors, setpoints, controls = self.pid.update_simulated_system()
                elif self.board == "arduino":
                    try:
                        outputs, errors, setpoints, controls = self.pid.update_plot_arduino()
                    except DeadlineMissed as exc:
                        missed_deadlines += 1
                        if missed_deadlines == 3:
                            raise RuntimeError(
                                f"Three consecutive Arduino control deadlines missed at "
                                f"Ts = {self.ts:g} s. Increase the sample period."
                            ) from exc
                        message = "Control deadline missed. The cycle was skipped."
                        warnings.warn(f"[PYDAQ] {message}", stacklevel=2)
                        if missed_deadlines == 1:
                            self.control_warning.emit(message)
                        self.k += 1
                        continue
                    if missed_deadlines:
                        missed_deadlines = 0
                        self.control_warning.emit("Stop pauses the loop. Close ends the session.")
                elif self.board == "industrial":
                    outputs, errors, setpoints, controls = self.pid.update_plot_backend()
                elif self.board == "nidaq":
                    outputs, errors, setpoints, controls = self.pid.update_plot_nidaq()

                time_now = (time.perf_counter() - self.t0) + self.elapsed_time

                if not self.simulate:
                    time_now = self.pid.measurement_time
                if time_now is not None:
                    if self.ni_timing or hasattr(self, "backend_args"):
                        self.control_times.append(self.pid.control_time)
                    self.buffer.append_sample(
                        time_now,
                        {
                            "output": outputs,
                            "error": errors,
                            "setpoint": setpoints,
                            "control": controls,
                        },
                    )

                if getattr(getattr(self.pid, "timing", None), "active", False) or (
                    self.ni_timing and self.pid._io.hardware
                ):
                    self.k += 1
                    continue
                target_time = st_worker + (self.k + 1) * self.ts
                if target_time > time.perf_counter():
                    precise_sleep_until(target_time, stop_event=self._stop_event)
                else:
                    if getattr(self.pid, "timing", None):
                        self.pid.timing.overruns += 1
                    if hasattr(self, "backend_args"):
                        self.pid.industrial_timing.host_overruns += 1
                    if self.ni_timing:
                        self.ni_timing.host_overruns += 1
                    warnings.warn(
                        "[PYDAQ] Control cycle exceeded the requested period.", stacklevel=2
                    )

                self.k += 1

        except Exception as e:
            if isinstance(e, InterruptedError) and self._stop_event.is_set():
                return
            if self.ni_timing:
                self.ni_timing.error = str(e)
            self.control_failed.emit(str(e))

        finally:
            if getattr(getattr(self.pid, "timing", None), "active", False):
                from pydaq.utils.arduino_schedule import suspend

                suspend(self.pid.ser, self.pid.timing)
            if self.ni_timing and self.pid._io.hardware:
                self.pid._io.pause()
            # PROTECTION: Only calculates the time if the acquisition has actually started.
            if st_worker is not None:
                total_acquisition_duration = time.perf_counter() - st_worker
                self.elapsed_time += total_acquisition_duration
                if self.k > 0:
                    avg = total_acquisition_duration / self.k
                    print(
                        f"\n[PYDAQ] Control Thread finished. "
                        f"Total time: {total_acquisition_duration:.5f}s | "
                        f"Cycles processed: {self.k} | "
                        f"Avg per cycle: {avg:.5f}s"
                    )
                else:
                    print("\n[PYDAQ] Control Thread finished. No data cycles acquired.")
            else:
                print(
                    "\n[PYDAQ] Control Thread finished before acquisition started (Configuration blocked)."
                )

    def check_start(self):
        if self.simulate:
            self.pid.channels = self.channels
            self.pid.ao_channels = self.ao_channels
            self.pid.simulate_system()
            return True
        elif self.board == "industrial":
            backend, pv, mv, lock = self.backend_args
            self.pid.channels, self.pid.ao_channels = self.channels, self.ao_channels
            return self.pid.pid_control_backend(backend, pv, mv, interlock=lock)
        elif self.board == "arduino":
            self.pid.com_port = self.com_port
            self.pid.ao_channels = self.ao_channels
            self.pid.channels = self.channels
            started = self.pid.pid_control_arduino()
            if not started:
                show_error(
                    "Firmware not detected on this board. Open Tools > Hardware Setup to upload the firmware."
                )
            return started
        elif self.board == "nidaq":
            self.pid.device = self.device
            self.pid.ao_channels = self.ao_channels
            self.pid.channels = self.channels
            self.pid.terminal = self.pid.term_map[self.terminal]
            if not self.pid.pid_control_nidaq():
                return False
            self.ni_timing = self.pid.ni_timing
            return True

    # Changing the text of the pid parameters inputs
    def set_text(self):
        self.comboBox_TypeDialog.setCurrentIndex(self.index)
        self.doubleSpinBox_KpDialog.setValue(self.kp)
        self.doubleSpinBox_KiDialog.setValue(self.ki)
        self.doubleSpinBox_KdDialog.setValue(self.kd)
        self.doubleSpinBox_SetpointDialog.setValue(self.setpoint)
        if self.save:
            self.pushButton_close.setText("Save and close")
            self.pushButton_close.setMinimumWidth(180)
        else:
            self.pushButton_close.setText("Close")
            self.pushButton_close.setMinimumWidth(100)

    def check_board(self, board, hardware_id, ao, ai, terminal, simulate):
        self.board = board
        if hasattr(self, "mode_label"):
            mode = "Simulation" if simulate else f"{board}   /   {hardware_id}"
            self.mode_label.setText(f"PID Control   ·   {mode}")
        self.simulate = simulate
        self.ao_channels = ao
        self.channels = ai

        if self.simulate:
            print("\n[PYDAQ] Starting PID Control Simulation ...")
        elif self.board == "industrial":
            _, pv, mv, _ = self.backend_args
            self.doubleSpinBox_SetpointDialog.setRange(
                pv.min_eng if pv.min_eng is not None else -1e6,
                pv.max_eng if pv.max_eng is not None else 1e6,
            )
            self.doubleSpinBox_SetpointDialog.setSuffix(f" {pv.unit}" if pv.unit else "")
            self.plot_widget.set_panel_ylabel("error", f"Error ({pv.unit})" if pv.unit else "Error")
            self.plot_widget.set_panel_ylabel("output", pv.display_label())
            self.plot_widget.set_panel_ylabel("control", mv.display_label())
        elif self.board == "arduino":
            self.com_port = hardware_id
            self.plot_widget.add_pwm_axis("control")
            print("\n[PYDAQ] Starting PID Control on Arduino ...")
        elif self.board == "nidaq":
            self.device = hardware_id  # Receives the device name, e.g. "Dev1"
            self.terminal = terminal
            print("\n[PYDAQ] Starting PID Control on NIDAQ ...")

    def enable_pid_parameters(self, kp_enabled, ki_enabled, kd_enabled):
        self.doubleSpinBox_KpDialog.setEnabled(kp_enabled)
        self.doubleSpinBox_KiDialog.setEnabled(ki_enabled)
        self.doubleSpinBox_KdDialog.setEnabled(kd_enabled)
        if not ki_enabled:
            self.doubleSpinBox_KiDialog.setValue(0)
        if not kd_enabled:
            self.doubleSpinBox_KdDialog.setValue(0)

    def init_plot(self):
        self.plot_widget.set_panel_ylabel("output", self.unit)
        self.plot_widget.clear_data()
        self._last_drawn_version = self.buffer.version

    def _update_plot_gui_safe(self):
        version = self.buffer.version
        if version == self._last_drawn_version:
            return
        self._last_drawn_version = version
        t, data = self.buffer.snapshot()
        self.plot_widget.update_curve("output", t, data["output"])
        self.plot_widget.update_curve("setpoint", t, data["setpoint"])
        self.plot_widget.update_curve("error", t, data["error"])
        self.plot_widget.update_curve("control", t, data["control"])
        self._show_saturation(np.asarray(data["control"], dtype=float))

    def _show_saturation(self, control):
        """Hardware outputs are clamped to 0–5 V; say when u(t) sits at a limit and for how long."""
        self.saturation.setHidden(self.simulate or not control.size)
        if self.saturation.isHidden():
            return
        if hasattr(self, "backend_args"):
            mv = self.backend_args[2]
            low, high = mv.min_eng, mv.max_eng
            if low is None or high is None:
                self.saturation.hide()
                return
            share = np.mean((control <= low) | (control >= high)) * 100
            self.saturation.setText(
                f"u(t) limits {low:g}–{high:g} {mv.unit} · Saturated in {share:.0f}% of samples."
            )
            return
        share = np.mean((control <= 0) | (control >= 5)) * 100
        if control[-1] >= 5:
            state = "u(t) at the upper limit, 5 V."
        elif control[-1] <= 0:
            state = "u(t) at the lower limit, 0 V."
        else:
            state = "u(t) within 0–5 V."
        self.saturation.setText(f"{state} Saturated in {share:.0f}% of samples.")
