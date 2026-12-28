"""Shared synchronous polling loops, session lifecycle, and benchmarking for ``DeviceBackend``."""

from __future__ import annotations

import time
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pydaq.backends.protocol import DeviceBackend, IndustrialTiming
from pydaq.backends.safety import ActuatorGuard, CommunicationWatchdog, InterlockChecker
from pydaq.backends.types import QualityCode, SampleReading, TagSpec
from pydaq.utils.base import experiment_folder, save_timing_json
from pydaq.utils.streaming import GrowableChannelBuffer, StatefulDigitalFilter, StopEvent
from pydaq.utils.timing import precise_sleep_until, sample_count


class BackendSessionContext:
    """Manages connection, pre-flight interlock, ActuatorGuard, watchdog, and guaranteed safe_stop."""

    def __init__(
        self,
        backend: DeviceBackend,
        inputs: Sequence[TagSpec],
        outputs: Sequence[TagSpec],
        *,
        ts: float,
        interlock: InterlockChecker | None = None,
        max_consecutive_bad: int = 3,
    ) -> None:
        self.backend = backend
        self.inputs = list(inputs)
        self.outputs = list(outputs)
        self.ts = float(ts)
        self._last_good: dict[str, float] = {}
        if not np.isfinite(ts) or ts <= 0:
            raise ValueError("Sample period must be positive")
        names = [t.name for t in (*inputs, *outputs)]
        if len(set(names)) != len(names) or (
            interlock
            and any(
                t.name == interlock.tag.name and t != interlock.tag for t in (*inputs, *outputs)
            )
        ):
            raise ValueError("Industrial tag names must be unique")
        self.interlock = interlock
        self._owns_connection = False
        self.initial_outputs: dict[str, float] = {}
        self.guard: ActuatorGuard | None = None
        self.watchdog = CommunicationWatchdog(max_consecutive_bad=max_consecutive_bad)
        self.timing: IndustrialTiming | None = None
        self.safe_stop_outcomes: dict[str, str] = {}

    def _read_inputs_list(self) -> list[TagSpec]:
        tags = list(self.inputs)
        if self.interlock is not None and all(t.name != self.interlock.tag.name for t in tags):
            tags.append(self.interlock.tag)
        return tags

    def __enter__(self) -> BackendSessionContext:
        if not self.backend.is_connected:
            self.backend.connect()
            self._owns_connection = True
        try:
            caps = self.backend.capabilities()
            self.timing = IndustrialTiming(
                protocol=caps.protocol,
                endpoint=caps.endpoint,
                requested_s=self.ts,
                channels=[t.name for t in self.inputs],
            )
            read_tags = self._read_inputs_list()
            self.initial_outputs = self.backend.pre_experiment(read_tags, self.outputs)
            if self.outputs:
                self.guard = ActuatorGuard(self.outputs, initial_values=self.initial_outputs)
            if self.interlock is not None:
                first_read = self.backend.read_sync([self.interlock.tag])
                self.interlock.verify(first_read)
        except Exception:
            if self._owns_connection:
                self.backend.disconnect()
            raise
        return self

    def read_step(self) -> tuple[SampleReading, bool]:
        """Read inputs (+ optional interlock), update timing/watchdog, return ``(reading, hold)``."""
        assert self.timing is not None
        read_tags = self._read_inputs_list()
        started = time.perf_counter()
        try:
            reading = self.backend.read_sync(read_tags)
        except OSError as exc:
            self.watchdog.record_error(str(exc))
            reading = SampleReading(
                dict(self._last_good),
                time.perf_counter(),
                qualities={t.name: QualityCode.DISCONNECTED for t in read_tags},
                rtt_s=time.perf_counter() - started,
            )
            self.timing.record_reading(reading)
            if self.interlock or not self._last_good:
                raise
            return reading, True
        for t in self.inputs:
            value = reading.values.get(t.name)
            if not isinstance(value, (float, int)) or not np.isfinite(value):
                reading.qualities.setdefault(t.name, QualityCode.BAD)
                if reading.qualities[t.name] == QualityCode.GOOD:
                    reading.qualities[t.name] = QualityCode.BAD
        self.timing.record_reading(reading)
        if self.interlock is not None:
            self.interlock.verify(reading)
        hold = self.watchdog.evaluate(reading, [t.name for t in self.inputs])
        if hold:
            if not self._last_good:
                raise RuntimeError("No valid initial measurement (BAD or disconnected)")
            reading.values.update(self._last_good)
        else:
            self._last_good = dict(reading.values)
        return reading, hold

    def write_step(self, requested: Mapping[str, float], *, dt_s: float | None = None) -> float:
        """Sanitize through ``ActuatorGuard`` and write to outputs."""
        if not self.outputs or self.guard is None:
            return 0.0
        safe_vals = self.guard.sanitize(requested, dt_s=dt_s)
        rtt = self.backend.write_sync(self.outputs, safe_vals)
        if self.timing is not None:
            self.timing.saturated_writes = self.guard.saturated_writes
            self.timing.slew_limited_writes = self.guard.slew_limited_writes
        return rtt

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc is not None and self.timing is not None:
            self.timing.error = str(exc)
        if self.outputs:
            last_vals = self.guard.last_values if self.guard is not None else self.initial_outputs
            try:
                self.safe_stop_outcomes = self.backend.safe_stop(self.outputs, last_vals)
            except Exception as stop_exc:
                self.safe_stop_outcomes = {t.name: f"failed:{stop_exc}" for t in self.outputs}
            if self.timing is not None:
                self.timing.safe_stop_results = dict(self.safe_stop_outcomes)
        if self._owns_connection:
            self.backend.disconnect()


def _pace_next(
    t_start: float,
    cycle: int,
    ts: float,
    stop_event: StopEvent,
    timing: IndustrialTiming | None,
) -> None:
    target = t_start + (cycle + 1) * ts
    if target > time.perf_counter():
        precise_sleep_until(target, stop_event=stop_event)
    elif timing is not None:
        timing.host_overruns += 1


def run_polling_acquisition(
    backend: DeviceBackend,
    tags: Sequence[TagSpec],
    *,
    ts: float,
    duration: float,
    buffer: GrowableChannelBuffer,
    stop_event: StopEvent,
    filt: StatefulDigitalFilter | None = None,
    filt_buffer: GrowableChannelBuffer | None = None,
    interlock: InterlockChecker | None = None,
) -> IndustrialTiming:
    """Acquire ``tags`` synchronously at period ``ts`` for ``duration`` seconds."""
    n_cycles = sample_count(duration, ts)
    with BackendSessionContext(backend, tags, [], ts=ts, interlock=interlock) as ctx:
        t0 = time.perf_counter()
        for k in range(n_cycles):
            if stop_event.is_set():
                break
            reading, hold = ctx.read_step()
            t_rel = time.perf_counter() - t0
            vals = {t.name: reading.values[t.name] for t in tags}
            buffer.append_sample(t_rel, vals)
            if filt is not None and filt_buffer is not None:
                if not hold:
                    f_vals = {
                        t.name: float(filt.filter_chunk(t.name, [vals[t.name]])[0]) for t in tags
                    }
                filt_buffer.append_sample(t_rel, f_vals)
            if k + 1 < n_cycles:
                _pace_next(t0, k, ts, stop_event, ctx.timing)
        assert ctx.timing is not None
        return ctx.timing


def validate_waveform(values, tags):
    arr = np.asarray(values, dtype=float)
    if not tags or not arr.size or arr.ndim not in (1, 2) or not np.isfinite(arr).all():
        raise ValueError("Select outputs and a nonempty, finite waveform")
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.shape[1] not in (1, len(tags)):
        raise ValueError("Expected one waveform column or one per output")
    arr = np.broadcast_to(arr, (len(arr), len(tags)))
    for i, tag in enumerate(tags):
        if (
            tag.min_eng is None
            or tag.max_eng is None
            or arr[:, i].min() < tag.min_eng
            or arr[:, i].max() > tag.max_eng
        ):
            raise ValueError(f"Waveform exceeds {tag.name} bounds")
    return arr


def run_session(owner, worker, buffer, title, inputs, outputs=(), *, lqr=False, filtered=None):
    """Draw on the calling Qt thread. Never touch widgets from a polling worker."""
    from PySide6.QtCore import QCoreApplication, QThread

    from pydaq.utils.streaming import AcquisitionSession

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


def run_polling_generation(
    backend: DeviceBackend,
    tags: Sequence[TagSpec],
    wave_2d: np.ndarray,
    *,
    ts: float,
    buffer: GrowableChannelBuffer,
    stop_event: StopEvent,
    interlock: InterlockChecker | None = None,
) -> IndustrialTiming:
    """Stream a 2D waveform ``(n_samples, n_outputs)`` through ``ActuatorGuard``."""
    arr = np.asarray(wave_2d, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, np.newaxis]
    n_samples = arr.shape[0]
    with BackendSessionContext(backend, [], tags, ts=ts, interlock=interlock) as ctx:
        t0 = time.perf_counter()
        for k in range(n_samples):
            if stop_event.is_set():
                break
            if interlock is not None:
                ctx.read_step()
            req = {tag.name: float(arr[k, idx]) for idx, tag in enumerate(tags)}
            rtt = ctx.write_step(req, dt_s=ts)
            assert ctx.timing is not None
            ctx.timing.rtts_s.append(rtt)
            t_rel = time.perf_counter() - t0
            sent = ctx.guard.last_values if ctx.guard is not None else req
            buffer.append_sample(t_rel, sent)
            if k + 1 < n_samples:
                _pace_next(t0, k, ts, stop_event, ctx.timing)
        assert ctx.timing is not None
        return ctx.timing


def run_polling_io_experiment(
    backend: DeviceBackend,
    ai_tags: Sequence[TagSpec],
    ao_tags: Sequence[TagSpec],
    wave_2d: np.ndarray,
    *,
    ts: float,
    buffer: GrowableChannelBuffer,
    stop_event: StopEvent,
    interlock: InterlockChecker | None = None,
) -> IndustrialTiming:
    """Simultaneous open-loop stimulus + measurement loop for OpenLoop and SysId."""
    arr = np.asarray(wave_2d, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, np.newaxis]
    n_samples = arr.shape[0]
    with BackendSessionContext(backend, ai_tags, ao_tags, ts=ts, interlock=interlock) as ctx:
        t0 = time.perf_counter()
        for k in range(n_samples):
            if stop_event.is_set():
                break
            req = {tag.name: float(arr[k, idx]) for idx, tag in enumerate(ao_tags)}
            reading, hold = ctx.read_step()
            t_rel = time.perf_counter() - t0
            if not hold:
                ctx.write_step(req, dt_s=ts)
            assert ctx.timing is not None
            ctx.timing.input_times.append(
                time.perf_counter() - t0 if not hold else ctx.timing.input_times[-1]
            )
            sent = ctx.guard.last_values if ctx.guard is not None else req
            row = {t.name: reading.values[t.name] for t in ai_tags}
            row.update({t.name: sent[t.name] for t in ao_tags})
            buffer.append_sample(t_rel, row)
            if k + 1 < n_samples:
                _pace_next(t0, k, ts, stop_event, ctx.timing)
        assert ctx.timing is not None
        return ctx.timing


def save_industrial_session(
    base_path: str | Path,
    prefix: str,
    times: Sequence[float] | np.ndarray,
    *,
    data: Mapping[str, Sequence[float]] | None = None,
    filtered: Mapping[str, Sequence[float]] | None = None,
    inputs: Mapping[str, Sequence[float]] | None = None,
    outputs: Mapping[str, Sequence[float]] | None = None,
    timing_summary: dict[str, Any] | None = None,
    extra_files: Mapping[str, Any] | None = None,
) -> Path:
    """Save standard PYDAQ ``.dat`` files and ``timing.json`` into a timestamped session folder."""
    folder = experiment_folder(base_path, prefix)
    t_arr = np.asarray(times, dtype=np.float64).ravel()
    np.savetxt(folder / "time.dat", t_arr)
    for label, mapping in (
        ("data", data),
        ("data_filtered", filtered),
        ("input", inputs),
        ("output", outputs),
    ):
        if not mapping:
            continue
        cols = [np.asarray(v, dtype=np.float64).ravel() for v in mapping.values()]
        mat = np.column_stack(cols) if len(cols) > 1 else cols[0]
        np.savetxt(folder / f"{label}.dat", mat)
    for name, contents in (extra_files or {}).items():
        np.savetxt(folder / f"{name}.dat", contents)
    if timing_summary is not None:
        save_timing_json(folder, timing_summary)
    return folder


def benchmark_industrial(
    backend: DeviceBackend,
    inputs: Sequence[TagSpec],
    outputs: Sequence[TagSpec] = (),
    *,
    duration_s: float = 1.0,
    period_s: float = 0.05,
    test_write: bool = True,
    stop_event: StopEvent | None = None,
    interlock: InterlockChecker | None = None,
) -> dict[str, Any]:
    """Measure read RTT, control-cycle RTT, and Fieldbus/PLC source macrocycle period."""
    period_s = max(0.005, float(period_s))
    n_cycles = max(5, int(round(duration_s / period_s)))
    control_rtts_s: list[float] = []
    out_list = list(outputs) if test_write else []
    stop = stop_event or StopEvent()

    with BackendSessionContext(backend, inputs, out_list, ts=period_s, interlock=interlock) as ctx:
        t0 = time.perf_counter()
        for k in range(n_cycles):
            if stop.is_set():
                raise InterruptedError("Benchmark cancelled")
            c_start = time.perf_counter()
            _, hold = ctx.read_step()
            if out_list and not hold:
                hold_cmd = {t.name: ctx.initial_outputs[t.name] for t in out_list}
                ctx.write_step(hold_cmd, dt_s=period_s)
            control_rtts_s.append(time.perf_counter() - c_start)
            if k + 1 < n_cycles:
                _pace_next(t0, k, period_s, stop, ctx.timing)
        assert ctx.timing is not None
        timing = ctx.timing

    read_rtt = timing.rtt_summary_ms()
    ctrl_arr = np.asarray(control_rtts_s, dtype=np.float64) * 1000.0
    ctrl_rtt = {
        "min": float(ctrl_arr.min()),
        "p50": float(np.percentile(ctrl_arr, 50)),
        "p95": float(np.percentile(ctrl_arr, 95)),
        "p99": float(np.percentile(ctrl_arr, 99)),
        "max": float(ctrl_arr.max()),
    }
    macrocycle = timing.estimated_source_period_s
    p99_s = ctrl_rtt["p99"] / 1000.0
    rec_ts = max(backend.capabilities().recommended_min_ts_s, p99_s * 2.5, macrocycle or 0.0)
    issue = timing.analysis_issue()
    if issue:
        warnings.warn(f"[PYDAQ] Industrial benchmark note: {issue}", stacklevel=2)
    return {
        "protocol": backend.capabilities().protocol,
        "endpoint": backend.capabilities().endpoint,
        "samples": timing.total_reads,
        "read_rtt_ms": read_rtt,
        **({"control_rtt_ms": ctrl_rtt} if out_list else {}),
        "stale_ratio": round(timing.stale_ratio, 4),
        "estimated_macrocycle_s": macrocycle,
        "recommended_min_ts_s": round(rec_ts, 4),
    }


benchmark_opcua = benchmark_industrial
benchmark_modbus = benchmark_industrial
