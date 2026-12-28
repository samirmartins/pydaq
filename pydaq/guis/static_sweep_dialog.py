"""Live static-curve sweep dialog and artifact saving extracted from multiobjective identification."""

from dataclasses import asdict, replace
from pathlib import Path
from time import monotonic

import numpy as np
from PySide6 import QtWidgets as W

from ..utils.base import (
    align_held_input_for_plot,
    build_timing_summary,
    experiment_folder,
    save_timing_json,
)
from ..utils.live_identification import LiveHistory
from .presentation import style_dialog
from .realtime_plot import RealtimePlotWidget


def _resolve_sweep_settings(experiment, board, sweep_settings):
    """Auto-tune static sweep hold times from a measured step settling time when enabled."""
    if not getattr(sweep_settings, "auto_hold", False):
        return sweep_settings
    arduino = board == "arduino"
    period = round(experiment.ts * 1e6) / 1e6 if arduino else experiment.ts
    selection = getattr(experiment, "prbs_selection", None)
    settling = getattr(selection, "settling_time", None)
    if settling is not None and np.isfinite(settling) and settling > 0:
        return sweep_settings.with_settling_time(settling, period)
    probe_fn = getattr(experiment, "_probe_step_settling_time", None)
    if probe_fn is not None:
        measured = probe_fn(
            period, arduino=arduino, low=sweep_settings.low, high=sweep_settings.high
        )
        if measured is not None and np.isfinite(measured) and measured > 0:
            return sweep_settings.with_settling_time(measured, period)
    return sweep_settings


def _save_static_sweep_artifacts(experiment, sweep, history, period, *, standalone: bool) -> None:
    if standalone:
        path = experiment_folder(experiment.path, "static_sweep")
        experiment.path = str(path)
        experiment.saved_path = path
    else:
        path = experiment._ensure_run_folder()
    time, data = history.snapshot()
    if getattr(experiment, "industrial_timing", None) is not None:
        save_timing_json(path, experiment.industrial_timing.to_timing_summary(time))
    elif getattr(experiment, "timing", None) is not None:
        experiment.timing.save(path)
    elif getattr(experiment, "ni_timing", None) is not None:
        experiment.ni_timing.save(path, time)
    else:
        save_timing_json(path, build_timing_summary(time, period, source="static sweep"))
    report = dict(
        settings=asdict(sweep.settings),
        unit=sweep.output_unit,
        engineering_units={"input": sweep.input_unit, "output": sweep.output_unit},
        period_s=period,
        complete=sweep.done and not experiment.identification_error,
        reason=experiment.identification_error,
        saturated_points=len(sweep.saturated_points),
        points=[asdict(point) for point in sweep.points],
    )
    save_timing_json(path, report, section="static_sweep")
    np.savetxt(path / "static_sweep.dat", np.column_stack((time, data["inp"], data["out"])))
    if sweep.done and not experiment.identification_error:
        np.savetxt(path / "static_curve_ascending.dat", sweep.curve("ascending").samples)
        if sweep.settings.return_sweep:
            np.savetxt(path / "static_curve_descending.dat", sweep.curve("descending").samples)


def _show_standalone_sweep_result(
    dialog, layout, plot, status, cancel, sweep, setup, *, plot_cls=RealtimePlotWidget
):
    layout.removeWidget(plot)
    plot.hide()
    measured = plot_cls()
    measured.add_panel(
        "static",
        ylabel=f"Steady output ({sweep.output_unit})",
        xlabel=f"Applied input ({sweep.input_unit})",
    )
    branches = {"ascending": sweep.curve("ascending")}
    if sweep.settings.return_sweep:
        branches["descending"] = sweep.curve("descending")
    selection = W.QComboBox()
    symbols = {"ascending": "o", "descending": "s"}
    for name, curve in branches.items():
        item = measured.add_curve("static", name, label=name.capitalize())
        color = item.opts["pen"].color()
        item.setData(
            *curve.samples.T,
            pen=None,
            symbol=symbols.get(name, "o"),
            symbolSize=8,
            symbolPen=color,
            symbolBrush=color,
        )
        selection.addItem(name.capitalize(), name)
    selection.setCurrentIndex(selection.findData(sweep.settings.branch))
    layout.insertWidget(1, measured, 1)
    layout.insertWidget(2, selection)
    limit_note = (
        f" · {len(sweep.saturated_points)} at converter limit" if sweep.saturated_points else ""
    )
    status.setText(
        f"{len(sweep.points)} settled operating points{limit_note} · Choose the curve to reuse."
    )
    cancel.setText("Close")
    save = W.QPushButton("Save selected curve…")

    def save_curve():
        file, _ = W.QFileDialog.getSaveFileName(
            dialog, "Save selected static curve", "", "Static data (*.dat)"
        )
        if file:
            try:
                np.savetxt(
                    Path(file).with_suffix(".dat"), branches[selection.currentData()].samples
                )
            except OSError as exc:
                status.setText(str(exc))

    save.clicked.connect(save_curve)
    layout.addWidget(save)
    dialog.exec()
    return replace(setup, curve=branches[selection.currentData()])


def measure_static_curve(
    experiment,
    board,
    setup,
    *,
    standalone=False,
    plot_cls=RealtimePlotWidget,
    clock_fn=monotonic,
):
    arduino = board == "arduino"
    period = round(experiment.ts * 1e6) / 1e6 if arduino else experiment.ts
    sweep_settings = _resolve_sweep_settings(experiment, board, setup.sweep)
    industrial = board in {"industrial", "opcua", "modbus"}
    engineering = {}
    if industrial:
        _, inputs, outputs, _ = experiment._industrial_io
        if len(inputs) != 1 or len(outputs) != 1:
            raise ValueError("Select one process input and one actuator for the static sweep.")
        pv, mv = inputs[0], outputs[0]
        engineering = dict(
            bounds=(mv.min_eng, mv.max_eng),
            output_bounds=(pv.min_eng, pv.max_eng),
            input_unit=mv.unit or "EU",
            output_unit=pv.unit or "EU",
        )
    sweep = sweep_settings.plan(period, arduino=arduino, **engineering)
    dialog = W.QDialog()
    dialog.setWindowTitle("PYDAQ — Static operating points")
    dialog.resize(700, 425)
    layout = W.QVBoxLayout(dialog)
    status = W.QLabel(wordWrap=True)
    layout.addWidget(status)
    plot = plot_cls()
    if industrial:
        plot.add_panel("sweep", ylabel=f"Applied input ({sweep.input_unit})", xlabel="Time (s)")
        plot.add_panel(
            "response", ylabel=f"Measured output ({sweep.output_unit})", xlabel="Time (s)"
        )
    else:
        plot.add_panel("sweep", ylabel="Voltage (V)", xlabel="Time (s)")
    if arduino:
        plot.add_pwm_axis("sweep")
    plot.add_curve("sweep", "inp", label="Applied input", step_mode=True)
    plot.add_curve("response" if industrial else "sweep", "out", label="Measured output")
    layout.addWidget(plot, 1)
    cancel = W.QPushButton("Cancel static sweep")
    cancel.clicked.connect(dialog.reject)
    layout.addWidget(cancel)
    style_dialog(dialog)
    dialog.show()
    try:
        with LiveHistory() as history:
            tick = 0.0

            def update(session):
                nonlocal tick
                W.QApplication.processEvents()
                if not dialog.isVisible():
                    session.request_stop()
                    return
                now = clock_fn()
                if now - tick < 0.15:
                    return
                tick = now
                following = "" if standalone else "After the sweep, identification starts. "
                status.setText(
                    f"{following}Waiting at {sweep.current:g} {sweep.input_unit} · "
                    f"{len(sweep.points)} of {len(sweep.levels)} stable points."
                )
                stride = max(1, (history.count + 1499) // 1500)
                time, data, write_times = history.snapshot_with_write_times(
                    slice(None, None, stride)
                )
                if len(time) and np.any(np.isfinite(write_times)):
                    # Align held input transitions to the preceding sample clock for causal plotting only.
                    inp_time, inp_values = align_held_input_for_plot(time, data["inp"], write_times)
                    plot.update_curve("inp", inp_time, inp_values)
                else:
                    plot.update_curve("inp", time, data["inp"])
                plot.update_curve("out", time, data["out"])

            try:
                experiment._run_live_acquisition(board, sweep, history, update)
            finally:
                dialog.hide()
                W.QApplication.processEvents()
            if not sweep.done:
                experiment.identification_error = (
                    experiment.identification_error or "The static sweep was cancelled."
                )
            if experiment.save:
                _save_static_sweep_artifacts(
                    experiment, sweep, history, period, standalone=standalone
                )
        if experiment.identification_error:
            return None
        if not standalone:
            return replace(setup, curve=sweep.curve(sweep.settings.branch))
        return _show_standalone_sweep_result(
            dialog, layout, plot, status, cancel, sweep, setup, plot_cls=plot_cls
        )
    finally:
        dialog.close()
        dialog.deleteLater()
