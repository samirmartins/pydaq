"""Industrial DDC cycle: measured excitation, NCbT estimation and guarded control."""

import time

import numpy as np
from PySide6.QtCore import Slot
from PySide6.QtWidgets import QMessageBox

from ..backends.runner import BackendSessionContext, _pace_next, validate_waveform
from ..data_driven_control import DataDrivenControl
from ..utils.excitation import excitation_metadata, generate_excitation
from ..utils.timing import sample_count
from .data_driven_control_nidaq_window_dialog import (
    Data_Driven_Control_NIDAQ_Window_Dialog,
    ExperimentStopped,
    Worker,
)
from .presentation import prepare_cycle


class IndustrialWorker(Worker):
    def __init__(self, config, backend, ai, ao, interlock):
        super().__init__(config)
        self.backend, self.ai, self.ao, self.interlock = backend, ai, ao, interlock
        self.reports = {}
        self.collection_writes, self.control_writes, self.requested = [], [], []

    def session(self):
        return BackendSessionContext(
            self.backend, [self.ai], [self.ao], ts=self.c["Ts"], interlock=self.interlock
        )

    def check_stop(self):
        if self.stop.is_set():
            raise ExperimentStopped

    def waveform(self):
        c = self.c
        if c.get("excitation_waveform") is not None:
            values = c["excitation_waveform"].values
        else:
            values = generate_excitation(
                "prbs",
                c["cycles"],
                c["Ts"],
                bits=c["bits"],
                seed=c["seed"],
                samples_per_bit=c["tb"],
                low=c["vmin"],
                high=c["vmax"],
            ).values
        if np.min(values) < c["umin"] or np.max(values) > c["umax"]:
            raise ValueError("Excitation exceeds the selected control limits.")
        return validate_waveform(values, [self.ao])[:, 0]

    def collect(self, values):
        self.state.emit("COLLECTING")
        ctx = self.session()
        ts = self.c["Ts"]
        try:
            with ctx:
                start = time.perf_counter()
                for k, command in enumerate(values):
                    self.check_stop()
                    reading, hold = ctx.read_step()
                    stamp = time.perf_counter() - start
                    if hold:
                        raise ValueError("Unreliable measurement during controller design.")
                    y = reading.values[self.ai.name]
                    if k == 0:
                        baseline_y = y
                        baseline_u = ctx.guard.last_values[self.ao.name]
                    ctx.write_step({self.ao.name: float(command)}, dt_s=ts)
                    applied = ctx.guard.last_values[self.ao.name]
                    self.collection_writes.append(time.perf_counter() - start)
                    self.prbs_buffer.append_sample(
                        stamp, {"requested": command, "u": applied, "y": y}
                    )
                    self.sample.emit((k + 1, len(values), stamp, applied, y))
                    self.progress.emit(int(100 * (k + 1) / len(values)))
                    _pace_next(start, k, ts, self.stop, ctx.timing)
        finally:
            if ctx.timing:
                self.reports["collection"] = ctx.timing.to_timing_summary(
                    self.prbs_buffer.snapshot()[0], expected=len(values)
                )
            if any("failed" in value for value in ctx.safe_stop_outcomes.values()):
                raise ValueError(f"Excitation safe stop failed: {ctx.safe_stop_outcomes}")
        self.check_stop()
        issue = ctx.timing.analysis_issue()
        if issue:
            raise ValueError(issue)
        return baseline_u, baseline_y

    def design(self, u0, y0):
        self.state.emit("DESIGNING")
        c = self.c
        t, prbs = self.prbs_buffer.snapshot()
        if np.ptp(prbs["y"]) < 0.01:
            raise ValueError("Measured output is constant. NCbT was not executed.")
        d = DataDrivenControl(beta=c["beta"], period=c["Ts"], setpoint=c["sp"])
        start = time.monotonic()
        rho = d.tune_ncbt_open_loop(
            np.asarray(prbs["u"]) - u0,
            np.asarray(prbs["y"]) - y0,
            c["numM"],
            c["denM"],
            c["Ts"],
            t,
            c["l"],
            c["beta"],
        )
        if not np.all(np.isfinite(rho)):
            raise ValueError("NCbT returned non-finite coefficients.")
        self.designed.emit((rho, len(t), time.monotonic() - start))
        return d

    def control(self, controller):
        c = self.c
        self.state.emit("CONTROLLING")
        self.progress.emit(0)
        count = sample_count(c["ct"], c["Ts"])
        ctx = self.session()
        try:
            with ctx:
                start = time.perf_counter()
                u0 = ctx.guard.last_values[self.ao.name]
                u = u0
                for k in range(count):
                    self.check_stop()
                    reading, hold = ctx.read_step()
                    stamp = time.perf_counter() - start
                    y = reading.values[self.ai.name]
                    sp = self.current_setpoint()
                    requested = u
                    if not hold:
                        controller.setpoint = sp
                        du, _ = controller.update(y)
                        requested = u0 + du
                        ctx.write_step(
                            {self.ao.name: float(np.clip(requested, c["umin"], c["umax"]))},
                            dt_s=c["Ts"],
                        )
                        u = ctx.guard.last_values[self.ao.name]
                    self.control_writes.append(time.perf_counter() - start if not hold else None)
                    self.requested.append(requested)
                    self.control_buffer.append_sample(stamp, {"r": sp, "y": y, "u": u})
                    self.ctl.emit((k + 1, count, stamp, sp, y, u, ctx.timing.host_overruns))
                    self.progress.emit(int(100 * (k + 1) / count))
                    _pace_next(start, k, c["Ts"], self.stop, ctx.timing)
        finally:
            if ctx.timing:
                self.reports["control"] = ctx.timing.to_timing_summary(
                    self.control_buffer.snapshot()[0], expected=count
                )
            if any("failed" in value for value in ctx.safe_stop_outcomes.values()):
                raise ValueError(f"Control safe stop failed: {ctx.safe_stop_outcomes}")

    @Slot()
    def run(self):
        rho = None
        state, error = "FINISHED", None
        try:
            u0, y0 = self.collect(self.waveform())
            controller = self.design(u0, y0)
            rho = controller.rho
            self.check_stop()
            self.control(controller)
        except ExperimentStopped:
            state = "STOPPED"
        except Exception as exc:
            state, error = "FAILED", f"{type(exc).__name__}: {exc}"
        data = self.data()
        data.update(
            collection_write_time=self.collection_writes,
            control_write_time=self.control_writes,
            requested_control=self.requested,
        )
        result = dict(
            rho=rho,
            beta=self.c["beta"],
            data=data,
            timing=self.reports,
            state=state,
            error=error,
            units={"input": self.ao.unit, "output": self.ai.unit},
        )
        wave = self.c.get("excitation_waveform")
        if wave is not None:
            result["excitation"] = excitation_metadata(
                self.c["excitation_kind"],
                self.c["excitation_parameters"],
                self.c["Ts"],
                wave,
                len(data["collection_time"]),
            )
        from .prbs_designer import ddc_prbs_record

        record = ddc_prbs_record(self.c, len(data["collection_time"]), arduino=False)
        if record is not None:
            result["prbs_design"] = record
        self.state.emit(state)
        if error:
            self.error.emit(error)
        self.finished.emit(result)


class Data_Driven_Control_Industrial_Window_Dialog(Data_Driven_Control_NIDAQ_Window_Dialog):
    """Use the established DDC cycle interface without accessing NI-DAQ devices."""

    def __init__(self, backend, ai, ao, interlock, parent=None):
        self.backend, self.ai, self.ao, self.interlock = backend, ai, ao, interlock
        self.engineering_unit = ao.unit or "EU"
        super().__init__(parent)
        self.cycle_heading.setText(
            "Data-Driven Control   /   " + backend.capabilities().protocol.upper()
        )
        self.group_arduino.setTitle("Industrial connection")
        self.group_arduino.layout().labelForField(self.combo_terminal).hide()
        self.combo_terminal.hide()
        self.combo_device.setEnabled(False)
        self.combo_ai.setEnabled(False)
        self.combo_ao.setEnabled(False)
        for field in (self.spin_vmin, self.spin_vmax, self.spin_umin, self.spin_umax):
            field.setRange(ao.min_eng, ao.max_eng)
            field.setSuffix(" " + ao.unit)
        self.spin_umin.setValue(ao.min_eng)
        self.spin_umax.setValue(ao.max_eng)
        self.spin_vmin.setValue(ao.min_eng)
        self.spin_vmax.setValue(ao.min_eng + (ao.max_eng - ao.min_eng) * 0.1)
        self.spin_setpoint.setSuffix(" " + ai.unit)
        if ai.min_eng is not None and ai.max_eng is not None:
            self.spin_setpoint.setRange(ai.min_eng, ai.max_eng)
        self.plot_prbs._panels["prbs"].setLabel("left", f"Input ({ao.unit}) / Output ({ai.unit})")
        self.plot_ctl._panels["y"].setLabel("left", f"Output ({ai.unit})")
        self.plot_ctl._panels["u"].setLabel("left", f"Control ({ao.unit})")
        self.auto_prbs.setChecked(False)

    def refresh(self):
        self.combo_device.clear()
        endpoint = self.backend.capabilities().endpoint
        self.combo_device.addItem(endpoint, endpoint)
        self.channels()

    def channels(self):
        self.combo_ai.clear()
        self.combo_ao.clear()
        self.combo_ai.addItem(self.ai.name)
        self.combo_ao.addItem(self.ao.name)

    def offer_inputs(self, selected=None):
        pass

    def cfg(self):
        self.cfg0["industrial_io"] = (self.backend, [self.ai], [self.ao], self.interlock)
        c = super().cfg()
        if not self.ao.min_eng <= c["umin"] < c["umax"] <= self.ao.max_eng:
            raise ValueError("Control limits must remain within the actuator limits.")
        if (
            c.get("excitation_waveform") is None
            and not c["umin"] <= c["vmin"] < c["vmax"] <= c["umax"]
        ):
            raise ValueError("PRBS levels must remain within the control limits.")
        return c

    def start(self):
        if self.thread is not None:
            return
        try:
            config = self.cfg()
        except (ValueError, TypeError, SyntaxError) as exc:
            QMessageBox.warning(self, "Configuration", str(exc))
            return
        self.result = None
        prepare_cycle(self, False)
        self.cycle_target.setText(
            f"{self.backend.capabilities().endpoint} / {self.ai.name} / {self.ao.name}"
        )
        self.label_status.setText("Collecting excitation data...")
        worker = IndustrialWorker(config, self.backend, self.ai, self.ao, self.interlock)
        self._wire_worker_thread(
            worker,
            on_state=self.state,
            on_collection=self.sample,
            on_control=self.control,
            on_designed=self.show_rho,
            on_error=self.worker_error,
            on_finished=self._industrial_finished,
            collection_signal=worker.sample,
            control_signal=worker.ctl,
        )

    @Slot(str)
    def worker_error(self, error):
        self.label_status.setText(error)

    def sample(self, values):
        super().sample(values)
        k, n, _, u, y = values
        self.label_collection_sample.setText(f"{k} / {n}")
        self.label_collection_u.setText(f"{u:.4f} {self.ao.unit}")
        self.label_collection_y.setText(f"{y:.4f} {self.ai.unit}")

    def control(self, values):
        k, n, _, _, y, u, overruns = values
        self._dirty = True
        self.label_control_sample.setText(f"{k} / {n}")
        self.label_current_y.setText(f"{y:.4f} {self.ai.unit}")
        self.label_current_u.setText(f"{u:.4f} {self.ao.unit}")
        self.label_overruns.setText(str(overruns))

    @Slot(object)
    def _industrial_finished(self, result):
        super()._finished(result)
        self.label_status.setText(result["error"] or result["state"].title())

    def closeEvent(self, event):
        super().closeEvent(event)
        if self.thread is not None:
            self.label_status.setText("Stopping experiment and applying safe-stop policy...")
