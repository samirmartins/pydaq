from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QWidget, QApplication
from pydaq.uis.ui_PyDAQ_Benchmarking import Ui_Form
from PySide6.QtGui import QIcon
from pydaq.utils.arduino_protocol import (
    BAUD_RATE_V2,
    BinaryFrameParser,
    encode_poll,
    encode_start_stream,
    encode_stop,
    poll,
    verify_firmware_v2,
)
from pydaq.utils.base import is_nidaq_available, TerminalConfiguration, nidaqmx, System
from pydaq.utils.nidaq_engine import SingleSampleIO, configure_ai_continuous, read_ai_chunk
from pydaq.utils.timing import compute_chunk_size, precise_sleep_until
import threading
import numpy as np
import pyqtgraph as pg
import time
import serial
import serial.tools.list_ports
import warnings

from .gui_helpers import list_serial_ports, port_label, restore_device
from .realtime_plot import RealtimePlotWindow

ard_vpb = 1

RATE_TOLERANCE = 0.05  # accepted difference between the measured and the requested rate


def _measured_rate(arrivals):
    """Samples per second between the first and the last ``(time, total samples)``, or None."""
    (t0, n0), (t1, n1) = arrivals[0], arrivals[-1]
    return (n1 - n0) / (t1 - t0) if t1 > t0 else None


def _keeps_rate(measured, requested):
    return measured is None or measured >= requested * (1 - RATE_TOLERANCE)


class _BenchmarkThread(QThread):
    """Background worker running a benchmark callable without freezing the GUI."""

    log_line = Signal(str)
    finished_results = Signal(object)

    def __init__(self, run_fn, stop_event, parent=None):
        super().__init__(parent)
        self._run_fn = run_fn
        self._stop_event = stop_event

    def run(self):
        results = []
        try:
            results = self._run_fn(self._stop_event, self.log_line.emit)
        except Exception as err:
            self.log_line.emit(f"❌ Performance Benchmark failed: {err}\n")
        self.finished_results.emit(results)  # always, because it enables the Start button again


def _show_benchmark_plot(title, ts_values, avg_values, jitter_values):
    """Display log-log Target Ts vs Measured Avg Ts with jitter error bars."""
    ts_arr = np.asarray(ts_values, dtype=np.float64)
    avg_arr = np.asarray(avg_values, dtype=np.float64)
    jit_arr = np.asarray(jitter_values, dtype=np.float64)
    mask = (ts_arr > 0) & (avg_arr > 0)
    if not np.any(mask):
        return None
    ts_arr, avg_arr, jit_arr = ts_arr[mask], avg_arr[mask], jit_arr[mask]

    win = RealtimePlotWindow(title=title, size=(860, 540))
    panel = win.configure_standard(
        ylabel="Measured Avg Ts (s)",
        xlabel="Target Ts (s)",
        title=title,
    )
    panel.setLogMode(x=True, y=True)
    win.plot_widget.add_curve("main", "avg", label="Avg Ts ± Jitter", color="#4EA8DE")
    win.plot_widget.update_curve("avg", ts_arr, avg_arr)
    win.plot_widget.add_curve("main", "target", label="Target Ts", color="#E71D36", dashed=True)
    win.plot_widget.update_curve("target", ts_arr, ts_arr)

    log_x = np.log10(ts_arr)
    log_y = np.log10(avg_arr)
    log_top = np.log10(avg_arr + np.maximum(jit_arr, 0.0)) - log_y
    log_bot = log_y - np.log10(np.maximum(avg_arr - np.maximum(jit_arr, 0.0), avg_arr * 0.1))
    err = pg.ErrorBarItem(
        x=log_x,
        y=log_y,
        top=log_top,
        bottom=log_bot,
        beam=0.06,
        pen=win.plot_widget.curve("avg").opts["pen"],
    )
    panel.addItem(err)
    win.show_blocking()
    return win

BENCHMARK_INTRO = ("Measures the sample periods this computer sustains with the selected board. "
                   "Use the result to choose a sample period without delays or lost samples.")


class BenchmarkingWidget(QWidget, Ui_Form):
    def __init__(self, com=None, *args):
        super(BenchmarkingWidget, self).__init__()
        self.setupUi(self)
        from .presentation import editor_layout, style_dialog
        style_dialog(self)
        self.setWindowTitle("Arduino Performance Benchmark")
        self.label_2.setText(BENCHMARK_INTRO)
        self.reload_devices.setIcon(QIcon())
        self.reload_devices.setText("Refresh")
        self.reload_devices.setMaximumSize(16777215, 16777215)
        editor_layout(self, "Performance Benchmark   /   Arduino",
                      [self.close_button, self.cancel_button, self.start_button],
                      "TIMING REPORT\n\nCompare the measured period and jitter with the requested rate. "
                      "Cancel stops the active benchmark.", 980, 630)
        self.setWindowIcon(QIcon(':/imgs/imgs/favicon.ico'))
        self.close_button.released.connect(self.close_window)
        self.start_button.released.connect(self.start_benchmark_async)
        self.cancel_button.released.connect(self.cancel_benchmark)
        self.reload_devices.released.connect(self.update_com_ports)
        self._worker = None
        self._stop_event = threading.Event()
        self.update_com_ports()

    def update_com_ports(self):  
        ports = list_serial_ports()
        #self.com_ports = [i.description for i in serial.tools.list_ports.comports()]
        selected = self.device_box.currentData()
        self.device_box.clear()

        for p in ports:
            self.device_box.addItem(port_label(p), p.device)
        #self.device_box.addItems([p.device for p in ports])
        restore_device(self.device_box, selected)

    def cancel_benchmark(self):
        self.cancel_button.setEnabled(False)
        self._stop_event.set()

    def stop_benchmark(self):
        self._stop_event.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(3000)

    def close_window(self):
        self.close()

    def closeEvent(self, event):
        self.stop_benchmark()
        if self._worker is not None and self._worker.isRunning():
            event.ignore()
            self.value_beench.appendPlainText("Waiting for the benchmark to release the device.")
            return
        super().closeEvent(event)

    def start_benchmark_async(
        self,
        period_s=None,
        duration_s=5.0,
        allowed_delay_percent=25.0,
        mode=None,
        open_loop_rates=None,
    ):
        if self._worker is not None and self._worker.isRunning():
            return
        if mode is None:
            mode = "both" if period_s is None and open_loop_rates is None else "closed_loop"
        periods = [0.1, 0.05, 0.02, 0.01, 0.005, 0.002] if period_s is None else list(period_s)
        rates = [50, 100, 250, 500, 1000, 2000, 4000] if open_loop_rates is None else list(open_loop_rates)
        self._stop_event = threading.Event()
        self.com_port = self.device_box.currentData()
        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._worker = _BenchmarkThread(
            lambda stop_ev, emit_log: self._run_arduino_benchmark(
                periods,
                duration_s,
                allowed_delay_percent,
                stop_ev,
                emit_log,
                mode=mode,
                open_loop_rates=rates,
            ),
            self._stop_event,
            parent=self,
        )
        self._worker.log_line.connect(self.value_beench.appendPlainText)
        self._worker.finished_results.connect(self._on_benchmark_finished)
        self._worker.start()

    def _on_benchmark_finished(self, results):
        self.start_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._stop_event.is_set():
            self.value_beench.appendPlainText("Performance Benchmark cancelled.\n")
        elif results:
            _show_benchmark_plot(
                "Performance Benchmark — Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )

    def _run_arduino_open_loop(self, open_loop_rates, duration_s, stop_event, log_cb):
        log_cb("\n--- Open-Loop (Hardware-Timed Binary Stream) ---\n")
        best_open_hz = None
        for rate_hz in open_loop_rates:
            if stop_event.is_set():
                break
            period_us = max(100, int(round(1e6 / float(rate_hz))))
            target_frames = max(2, int(round(float(rate_hz) * min(duration_s, 1.0))))
            parser = BinaryFrameParser()
            self.ser.reset_input_buffer()
            self.ser.write(encode_start_stream(period_us, [0]))
            got = 0
            arrivals = []
            t0 = time.perf_counter()
            deadline = t0 + max(duration_s, 0.2)
            while got < target_frames and time.perf_counter() < deadline and not stop_event.is_set():
                chunk = compute_chunk_size(float(rate_hz), chunk_s=0.03, remaining=target_frames - got)
                raw = self.ser.read(max(8 * chunk, getattr(self.ser, "in_waiting", 0) or 0))
                if not raw:
                    break
                frames = parser.feed(raw)
                got += len(frames)
                arrivals.append((time.perf_counter(), got))
            try:
                self.ser.write(encode_stop())
            except Exception:
                pass
            time.sleep(0.05)  # frames still on the USB cable would look like losses at the next rate
            if stop_event.is_set():
                break
            measured = _measured_rate(arrivals) if arrivals else None
            ok = (
                got >= target_frames
                and parser.dropped_frames == 0
                and parser.checksum_errors == 0
                and _keeps_rate(measured, float(rate_hz))
            )
            status = "✅ OK" if ok else "⚠️ FAIL"
            log_cb(
                f"Open-Loop {rate_hz:7.1f} Hz | Measured: {measured or 0:7.1f} Hz | Frames: {got}/{target_frames} | "
                f"Dropped: {parser.dropped_frames} | Checksum err: {parser.checksum_errors} | {status}"
            )
            if ok:
                best_open_hz = float(rate_hz)

        if best_open_hz is not None and not stop_event.is_set():
            log_cb(
                f"➡️  Max safe Open-Loop rate (GetData / Filters / Step / GetModel): {best_open_hz:.1f} Hz"
            )
        return best_open_hz

    def _run_arduino_benchmark(
        self,
        period_s,
        duration_s,
        allowed_delay_percent,
        stop_event,
        log_cb,
        mode="closed_loop",
        open_loop_rates=None,
    ):
        print(f"Testing Arduino Serial sampling performance for {duration_s} seconds per period...\n")
        log_cb(f"Testing SERIAL sampling performance for {duration_s} seconds per period...\n")

        if not self.com_port:
            warnings.warn("[PYDAQ] No valid serial port selected for benchmarking.")
            print("❌ No valid serial port selected. Aborting benchmarking.")
            return []

        try:
            self.ser = serial.Serial(self.com_port, BAUD_RATE_V2, timeout=0.05)
            print(f"✅ Serial Port {self.com_port} opened successfully.")
        except serial.SerialException as e:
            warnings.warn(f"[PYDAQ] ⚠️ It was not possible to open the Serial Port {self.com_port}: {e}")
            print("❌ Aborting benchmarking.")
            return []

        min_period_recommended = None
        best_stable_period = None
        results = []

        try:
            if not verify_firmware_v2(self.ser):
                message = (
                    "PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."
                )
                warnings.warn(f"[PYDAQ] {message}")
                log_cb(f"❌ {message}\n")
                return []

            if mode in ("open_loop", "both"):
                rates = [50, 100, 250, 500, 1000, 2000, 4000] if open_loop_rates is None else list(open_loop_rates)
                self._run_arduino_open_loop(rates, duration_s, stop_event, log_cb)

            if mode in ("closed_loop", "both") and not stop_event.is_set():
                if mode == "both":
                    log_cb("\n--- Closed-Loop (Round-Trip Poll P:) ---\n")
                poll_cmd = encode_poll([0], {9: 0})
                parser = BinaryFrameParser()
                for Ts in period_s:
                    if stop_event.is_set():
                        break
                    cur_period = Ts
                    sample_times = []
                    delays = 0
                    start = time.perf_counter()
                    next_sample_time = start + Ts
                    sample_count = 0

                    while time.perf_counter() - start < duration_s and not stop_event.is_set():
                        now = time.perf_counter()
                        if now >= next_sample_time:
                            t0 = now
                            try:
                                _, frames = poll(self.ser, parser, poll_cmd, 8)
                                if not frames:
                                    continue
                            except Exception as e:
                                print("Serial read error:", e)
                                continue

                            t1 = time.perf_counter()
                            sample_times.append(t1)
                            sample_count += 1
                            next_sample_time = start + (sample_count + 1) * Ts
                            if t1 - t0 > cur_period:
                                delays += 1
                        else:
                            precise_sleep_until(
                                min(next_sample_time, now + 0.01),
                                stop_event=stop_event,
                            )

                    if stop_event.is_set():
                        break  # an interrupted period is not a valid result

                    total_samples = len(sample_times)
                    if total_samples < 2:
                        print(f"Period: {cur_period:7.5f} s | No valid readings ❌\n")
                        log_cb(f"Period: {cur_period:7.5f} s | No valid readings ❌\n")
                        continue

                    intervals = [t2 - t1 for t1, t2 in zip(sample_times[:-1], sample_times[1:])]
                    if len(intervals) > 1:
                        intervals = intervals[1:]

                    jitter = max(intervals) - min(intervals)
                    avg_cycle = sum(intervals) / len(intervals)
                    theoretical_samples = duration_s / cur_period
                    delay_percent = (delays / total_samples) * 100
                    status = "✅ OK" if delay_percent <= allowed_delay_percent else "⚠️ FAIL"
                    status2 = "✅ OK" if jitter <= cur_period * 0.25 else "⚠️ FAIL"

                    print(f"Sample Period: {cur_period:7.5f} s | Samples: {total_samples:5} | "
                          f"Theoretical: {theoretical_samples:6.1f} | Avg cycle: {avg_cycle:7.5f} s | "
                          f"Jitter: {jitter:7.3f} s | {status}")
                    log_cb(
                        f"Target Ts: {cur_period:7.5f} s  | Avg Ts: {avg_cycle:7.5f} s || {status:<6} | ∆Ts = {jitter:7.5f} s | {status2}"
                    )

                    results.append((cur_period, avg_cycle, jitter, status))

                    if delay_percent <= allowed_delay_percent and jitter <= cur_period * 0.25:
                        best_stable_period = cur_period
                        min_period_recommended = avg_cycle * 1.2
        finally:
            if self.ser and self.ser.is_open:
                try:
                    self.ser.write(encode_stop())
                except Exception:
                    pass
                self.ser.close()
                print(f"🔌 Serial Port {self.com_port} closed.")

        if min_period_recommended:
            max_cl_hz = 1.0 / best_stable_period
            print("\n✅ Ideal sampling period (with 20% safety margin): "
                  f"{min_period_recommended:.3f} s")
            print(f"➡️  You can safely use Ts = {best_stable_period} s or greater.")
            log_cb(
                f"➡️  Max safe Closed-Loop rate (PID / LQR / DDC): {max_cl_hz:.1f} Hz "
                f"(recommended Ts >= {best_stable_period:7.5f} s)"
            )
        elif mode != "open_loop" and not stop_event.is_set():
            print("\n❌ No stable sampling period was found. Try higher values or check serial performance.")

        return results

    def inicialize_benchmarking(
        self,
        period_s=None,
        duration_s=5.0,
        allowed_delay_percent=25.0,
        mode=None,
        open_loop_rates=None,
    ):
        def _sync_log(msg):
            self.value_beench.appendPlainText(msg)
            QApplication.processEvents()

        if mode is None:
            mode = "both" if period_s is None and open_loop_rates is None else "closed_loop"
        periods = [0.1, 0.05, 0.02, 0.01, 0.005, 0.002] if period_s is None else list(period_s)
        rates = [50, 100, 250, 500, 1000, 2000, 4000] if open_loop_rates is None else list(open_loop_rates)

        self.com_port = self.device_box.currentData()
        self._stop_event = threading.Event()
        results = self._run_arduino_benchmark(
            periods,
            duration_s,
            allowed_delay_percent,
            self._stop_event,
            _sync_log,
            mode=mode,
            open_loop_rates=rates,
        )
        if results:
            _show_benchmark_plot(
                "Performance Benchmark — Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )


class BenchmarkingNIWidget(QWidget, Ui_Form):
    def __init__(self, nidaq_channel="Dev2/ai0", *args):
        super().__init__(*args)
        self.setupUi(self)
        from .presentation import editor_layout, style_dialog
        style_dialog(self)
        self.setWindowTitle("NI-DAQ Performance Benchmark")
        self.label_2.setText(BENCHMARK_INTRO)
        self.reload_devices.setIcon(QIcon())
        self.reload_devices.setText("Refresh")
        self.reload_devices.setMaximumSize(16777215, 16777215)
        editor_layout(self, "Performance Benchmark   /   NI-DAQ",
                      [self.close_button, self.cancel_button, self.start_button],
                      "TIMING REPORT\n\nCompare the measured period and jitter with the requested rate. "
                      "Cancel stops the active benchmark.", 980, 630)
        self.setWindowIcon(QIcon(':/imgs/imgs/favicon.ico'))
        self.close_button.released.connect(self.close_window)
        self.start_button.released.connect(self.start_benchmark_async)
        self.cancel_button.released.connect(self.cancel_benchmark)
        self.reload_devices.released.connect(self.update_nidaq_devices)

        self.nidaq_channel = None
        self.task = None
        self._worker = None
        self._stop_event = threading.Event()
        self.update_nidaq_devices()

    def update_nidaq_devices(self):
        
        selected = self.device_box.currentData()
        self.device_box.clear()

        # --- SAFETY LOCK ---
        if not is_nidaq_available():
            restore_device(self.device_box, selected)
            return

        system = System.local()
        for dev in system.devices:
            for chan in dev.ai_physical_chans:
                text = f"{chan.name} - {dev.product_type}"
                self.device_box.addItem(text, chan.name)

        restore_device(self.device_box, selected)
            

    def cancel_benchmark(self):
        self.cancel_button.setEnabled(False)
        self._stop_event.set()

    def stop_benchmark(self):
        self._stop_event.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(3000)

    def close_window(self):
        self.close()

    def closeEvent(self, event):
        self.stop_benchmark()
        if self._worker is not None and self._worker.isRunning():
            event.ignore()
            self.value_beench.appendPlainText("Waiting for the benchmark to release the device.")
            return
        super().closeEvent(event)

    def start_benchmark_async(
        self,
        period_s=None,
        duration_s=5.0,
        allowed_delay_percent=25.0,
        mode=None,
        open_loop_rates=None,
    ):
        if self._worker is not None and self._worker.isRunning():
            return
        if mode is None:
            mode = "both" if period_s is None and open_loop_rates is None else "closed_loop"
        periods = [0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001] if period_s is None else list(period_s)
        rates = [100, 500, 1000, 5000, 10000, 25000, 50000] if open_loop_rates is None else list(open_loop_rates)
        self._stop_event = threading.Event()
        self.nidaq_channel = self.device_box.currentData()
        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._worker = _BenchmarkThread(
            lambda stop_ev, emit_log: self._run_nidaq_benchmark(
                periods,
                duration_s,
                allowed_delay_percent,
                stop_ev,
                emit_log,
                mode=mode,
                open_loop_rates=rates,
            ),
            self._stop_event,
            parent=self,
        )
        self._worker.log_line.connect(self.value_beench.appendPlainText)
        self._worker.finished_results.connect(self._on_benchmark_finished)
        self._worker.start()

    def _on_benchmark_finished(self, results):
        self.start_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._stop_event.is_set():
            self.value_beench.appendPlainText("Performance Benchmark cancelled.\n")
        elif results:
            _show_benchmark_plot(
                "NI-DAQ Performance Benchmark — Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )

    def _first_analog_output(self):
        """Return the first AO channel of the board that owns the selected AI channel, or None."""
        name = self.nidaq_channel.split("/")[0]
        outputs = [ch.name for dev in System.local().devices if dev.name == name for ch in dev.ao_physical_chans]
        return outputs[0] if outputs else None

    def _run_nidaq_open_loop(self, open_loop_rates, duration_s, stop_event, log_cb):
        log_cb("\n--- Open-Loop (Hardware-Timed Buffered AI) ---\n")
        best_open_hz = None
        for rate_hz in open_loop_rates:
            if stop_event.is_set():
                break
            hw_task = None
            ok = False
            got = 0
            arrivals = []
            target_samples = max(2, int(round(float(rate_hz) * min(duration_s, 1.0))))
            try:
                hw_task = nidaqmx.Task()
                hw_task.ai_channels.add_ai_voltage_chan(self.nidaq_channel)
                if configure_ai_continuous(hw_task, fs=float(rate_hz)):
                    hw_task.start()
                    while got < target_samples and not stop_event.is_set():
                        chunk_n = compute_chunk_size(float(rate_hz), chunk_s=0.03, remaining=target_samples - got)
                        arr = read_ai_chunk(hw_task, chunk_n, 1)
                        got += arr.shape[1]
                        arrivals.append((time.perf_counter(), got))
                    ok = (
                        not stop_event.is_set()
                        and got >= target_samples
                        and _keeps_rate(_measured_rate(arrivals), float(rate_hz))
                    )
            except Exception as err:
                log_cb(f"Open-Loop {rate_hz:8.1f} Hz | ⚠️ FAIL ({err})")
                ok = False
            finally:
                if hw_task is not None:
                    try:
                        hw_task.stop()
                    except Exception:
                        pass
                    try:
                        hw_task.close()
                    except Exception:
                        pass
            if stop_event.is_set():
                break
            status = "✅ OK" if ok else "⚠️ FAIL"
            measured = _measured_rate(arrivals) if arrivals else None
            log_cb(
                f"Open-Loop {rate_hz:8.1f} Hz | Measured: {measured or 0:8.1f} Hz | "
                f"Samples: {got}/{target_samples} | {status}"
            )
            if ok:
                best_open_hz = float(rate_hz)

        if best_open_hz is not None and not stop_event.is_set():
            log_cb(
                f"➡️  Max safe Open-Loop rate (GetData / Filters / Step / GetModel): {best_open_hz:.1f} Hz"
            )
        return best_open_hz

    def _run_nidaq_benchmark(
        self,
        period_s,
        duration_s,
        allowed_delay_percent,
        stop_event,
        log_cb,
        mode="closed_loop",
        open_loop_rates=None,
    ):
        if not is_nidaq_available():
            print("❌ NI-DAQmx drivers not found! Cannot run benchmark.")
            log_cb("❌ NI-DAQmx drivers not found! Cannot run benchmark.\n")
            return []

        print(f"Testing NI-DAQ sampling performance for {duration_s} seconds per period...\n")
        log_cb(f"Testing NI-DAQ sampling performance for {duration_s} seconds per period...\n")

        if not self.nidaq_channel:
            print("❌ No valid NI-DAQ channel selected. Aborting benchmarking.")
            return []

        min_period_recommended = None
        best_stable_period = None
        results = []

        if mode in ("open_loop", "both"):
            rates = [100, 500, 1000, 5000, 10000, 25000, 50000] if open_loop_rates is None else list(open_loop_rates)
            self._run_nidaq_open_loop(rates, duration_s, stop_event, log_cb)

        if mode not in ("closed_loop", "both") or stop_event.is_set():
            return results

        if mode == "both":
            log_cb("\n--- Closed-Loop (Low-Latency Round-Trip) ---\n")

        self.task = task_ao = None
        ao_channel = self._first_analog_output()
        try:
            self.task = nidaqmx.Task()
            self.task.ai_channels.add_ai_voltage_chan(self.nidaq_channel)
            if ao_channel is None:
                log_cb("This device has no analog output: only the reading is measured.")
            else:
                task_ao = nidaqmx.Task()
                task_ao.ao_channels.add_ao_voltage_chan(ao_channel, min_val=0.0, max_val=5.0)
            io = SingleSampleIO(self.task, 1, task_ao)
            print(f"✅ NI-DAQ channel {self.nidaq_channel} initialized successfully.")
        except Exception as e:
            for task in (self.task, task_ao):
                if task is not None:
                    try:
                        task.close()
                    except Exception:
                        pass
            self.task = None
            print(f"❌ Could not initialize NI-DAQ task: {e}")
            return []

        try:
            for Ts in period_s:
                if stop_event.is_set():
                    break
                cur_period = Ts
                sample_times = []
                delays = 0
                start = time.perf_counter()
                next_sample_time = start + Ts
                sample_count = 0

                while time.perf_counter() - start < duration_s and not stop_event.is_set():
                    now = time.perf_counter()
                    if now >= next_sample_time:
                        t0 = now
                        try:
                            io.read()
                            if task_ao is not None:
                                io.write(0.0)
                        except Exception as e:
                            print("NI-DAQ communication error:", e)
                            continue
                        t1 = time.perf_counter()
                        sample_times.append(t1)
                        sample_count += 1
                        next_sample_time = start + (sample_count + 1) * Ts
                        if t1 - t0 > Ts:
                            delays += 1
                    else:
                        precise_sleep_until(
                            min(next_sample_time, now + 0.01),
                            stop_event=stop_event,
                        )

                if stop_event.is_set():
                    break  # an interrupted period is not a valid result

                total_samples = len(sample_times)
                if total_samples < 2:
                    print(f"Period: {Ts:7.5f} s | No valid readings ❌\n")
                    log_cb(f"Period: {Ts:7.5f} s | No valid readings ❌\n")
                    continue

                intervals = [t2 - t1 for t1, t2 in zip(sample_times[:-1], sample_times[1:])]
                if len(intervals) > 1:
                    intervals = intervals[1:]

                jitter = max(intervals) - min(intervals)
                avg_cycle = sum(intervals) / len(intervals)
                theoretical_samples = duration_s / Ts
                delay_percent = (delays / total_samples) * 100
                status = "✅ OK" if delay_percent <= allowed_delay_percent else "⚠️ FAIL"
                status2 = "✅ OK" if jitter <= cur_period * 0.25 else "⚠️ FAIL"

                print(f"Sample Period: {Ts:7.5f} s | Samples: {total_samples:5} | "
                      f"Theoretical: {theoretical_samples:7.5f} | Avg cycle: {avg_cycle:7.5f} s | "
                      f"Jitter: {jitter:7.5f} s | {status}")
                log_cb(
                    f"Target Ts: {cur_period:7.5f} s  | Avg Ts: {avg_cycle:7.5f} s | {status:<6} || ∆Ts = {jitter:7.5f} s | {status2}"
                )

                results.append((Ts, avg_cycle, jitter, status))

                if delay_percent <= allowed_delay_percent and jitter <= cur_period * 0.25:
                    best_stable_period = Ts
                    min_period_recommended = avg_cycle * 1.2
        finally:
            if task_ao:
                task_ao.close()
            if self.task:
                self.task.close()
                self.task = None
                print("🔌 NI-DAQ task closed.")

        if min_period_recommended:
            max_cl_hz = 1.0 / best_stable_period
            print("\n✅ Ideal sampling period (with 20% safety margin): "
                  f"{min_period_recommended:7.5f} s")
            print(f"➡️  You can safely use Ts = {best_stable_period:7.5f} s or greater.")
            log_cb(
                f"➡️  Max safe Closed-Loop rate (PID / LQR / DDC): {max_cl_hz:.1f} Hz "
                f"(recommended Ts >= {best_stable_period:7.5f} s)"
            )
        elif not stop_event.is_set():
            print("\n❌ No stable sampling period was found. Try higher values or check NI-DAQ performance.")

        return results

    def inicialize_benchmarking(
        self,
        period_s=None,
        duration_s=5.0,
        allowed_delay_percent=25.0,
        mode=None,
        open_loop_rates=None,
    ):
        def _sync_log(msg):
            self.value_beench.appendPlainText(msg)
            QApplication.processEvents()

        if mode is None:
            mode = "both" if period_s is None and open_loop_rates is None else "closed_loop"
        periods = [0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001] if period_s is None else list(period_s)
        rates = [100, 500, 1000, 5000, 10000, 25000, 50000] if open_loop_rates is None else list(open_loop_rates)

        self.nidaq_channel = self.device_box.currentData()
        self._stop_event = threading.Event()
        results = self._run_nidaq_benchmark(
            periods,
            duration_s,
            allowed_delay_percent,
            self._stop_event,
            _sync_log,
            mode=mode,
            open_loop_rates=rates,
        )
        if results:
            _show_benchmark_plot(
                "NI-DAQ Performance Benchmark — Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )

