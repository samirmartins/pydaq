"""GUI orchestration and recording for synchronous industrial sessions."""

import sys
import warnings
from pathlib import Path

from pydaq.backends.runner import save_industrial_session


def run_session(owner, worker, buffer, title, inputs, outputs=(), *, lqr=False, filtered=None):
    """Draw on the calling Qt thread. Never touch widgets from a polling worker."""
    from pydaq.utils.streaming import AcquisitionSession

    pump = None
    if owner.plot_mode != "no" or "PySide6.QtCore" in sys.modules:
        from PySide6.QtCore import QCoreApplication, QThread

        app = QCoreApplication.instance()
        pump = app.processEvents if app and app.thread() == QThread.currentThread() else None
    owner.title = title
    owner.plot_closed_by_user = False
    owner.save_errors = []
    units = list(dict.fromkeys(t.unit for t in (*inputs, *outputs) if t.unit))

    def draw(times, data):
        if lqr:
            groups = [
                {name[2:]: v for name, v in data.items() if name.startswith(key + ":")}
                for key in "yxeu"
            ]
            owner._update_plot_lqr(times, *groups)
            return
        plot = owner.fig.plot_widget
        for tag in (*inputs, *outputs):
            key = tag.name
            held = tag in outputs
            if key not in plot._curves:
                plot.add_curve(
                    "main",
                    key,
                    label=tag.display_label(),
                    step_mode=held,
                    dashed=held and bool(inputs),
                )
            stamps, values = times, data[key]
            if held and inputs and getattr(owner, "industrial_timing", None):
                from pydaq.utils.base import align_held_input_for_plot

                stamps, values = align_held_input_for_plot(
                    times, values, owner.industrial_timing.input_times
                )
            plot.update_curve(key, stamps, values)
        if (
            filtered is not None
            and getattr(owner, "coeffs", None) is not None
            and len(owner.coeffs)
        ):
            ft, fd = filtered.snapshot()
            for key, v in fd.items():
                label = f"Filtered {key}"
                if label not in plot._curves:
                    plot.add_curve("main", label, label=label, dashed=True)
                plot.update_curve(label, ft, v)

    def start():
        if lqr:
            owner._start_updatable_plot_lqr(title, y_unit=inputs[0].unit, u_unit=outputs[0].unit)
        else:
            owner._start_updatable_plot(title, ylabel=" / ".join(units) or "Value")
        owner._connect_plot_close(lambda *args: session.request_stop())

    live = owner.plot_mode == "realtime"
    session = AcquisitionSession(
        worker,
        plot_mode="realtime" if pump or live else "no",
        on_plot=draw if live else None,
        process_events=pump,
    )
    owner.industrial_timing = None
    owner._session = session
    if live:
        start()
    try:
        session.run(buffer)
        if session.worker_error is not None:
            raise session.worker_error
    finally:
        owner._session = None

    def finish():
        if owner.plot_mode == "no" or not buffer.count or session.stop_event.is_set():
            return
        if not live:
            start()
        draw(*buffer.snapshot())
        owner._show_final_plot()

    return finish


def save_run(owner, prefix, times, expected, **kwargs):
    if not owner.save or not len(times):
        return
    summary = owner.industrial_timing.to_timing_summary(times, expected=expected)
    previous = getattr(owner, "saved_path", None)
    root = Path(owner.path) if owner.path else None
    if root and (root.is_file() or root == previous):
        root = root.parent
    owner.saved_time_file = owner.saved_path = None
    try:
        path = save_industrial_session(root, prefix, times, timing_summary=summary, **kwargs)
        owner.path = str(path)
        owner.saved_path = path
        owner.saved_time_file = path / "time.dat"
    except OSError as exc:
        owner.save_errors.append(str(exc))
        warnings.warn(f"Could not save {prefix}: {exc}", stacklevel=2)
