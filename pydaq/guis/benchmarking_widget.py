from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QWidget, QApplication
from pydaq.uis.ui_PyDAQ_Benchmarking import Ui_Form
from PySide6.QtGui import QIcon
from pydaq.utils.base import is_nidaq_available, TerminalConfiguration, nidaqmx, System
import threading
import numpy as np
import pyqtgraph as pg
import time
import serial
import serial.tools.list_ports
import warnings

from .gui_helpers import list_serial_ports
from .realtime_plot import RealtimePlotWindow

ard_vpb = 1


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
            self.log_line.emit(f"❌ Benchmarking failed: {err}\n")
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
        pen=pg.mkPen("#4EA8DE", width=1.5),
    )
    panel.addItem(err)
    win.show_blocking()
    return win

class BenchmarkingWidget(QWidget, Ui_Form):
    def __init__(self, com=None, *args):
        super(BenchmarkingWidget, self).__init__()
        self.setupUi(self)
        self.setWindowTitle("Arduino Benchmarking")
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
        selected = self.device_box.currentText()
        self.device_box.clear()

        for p in ports:
            text = f"{p.device} - {p.description}"
            self.device_box.addItem(text, p.device)
        #self.device_box.addItems([p.device for p in ports])
        index_current = self.device_box.findText(selected)

        if index_current != -1:
            self.device_box.setCurrentIndex(index_current)

    def cancel_benchmark(self):
        self.cancel_button.setEnabled(False)
        self._stop_event.set()

    def stop_benchmark(self):
        self._stop_event.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(3000)

    def close_window(self):
        self.stop_benchmark()
        self.close()

    def closeEvent(self, event):
        self.stop_benchmark()
        super().closeEvent(event)

    def start_benchmark_async(self, period_s=None, duration_s=5.0, allowed_delay_percent=25.0):
        if self._worker is not None and self._worker.isRunning():
            return
        periods = [1, 0.5, 0.2, 0.1, 0.01, 0.001, 0.0001, 0.00001] if period_s is None else list(period_s)
        self._stop_event = threading.Event()
        self.com_port = self.device_box.currentData()
        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._worker = _BenchmarkThread(
            lambda stop_ev, emit_log: self._run_arduino_benchmark(
                periods, duration_s, allowed_delay_percent, stop_ev, emit_log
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
            self.value_beench.appendPlainText("Benchmarking cancelled.\n")
        elif results:
            _show_benchmark_plot(
                "Benchmarking Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )

    def _run_arduino_benchmark(self, period_s, duration_s, allowed_delay_percent, stop_event, log_cb):
        print(f"Testing Arduino Serial sampling performance for {duration_s} seconds per period...\n")
        log_cb(f"Testing SERIAL sampling performance for {duration_s} seconds per period...\n")

        if not self.com_port:
            warnings.warn("[PYDAQ] No valid serial port selected for benchmarking.")
            print("❌ No valid serial port selected. Aborting benchmarking.")
            return []

        try:
            self.ser = serial.Serial(self.com_port, 115200, timeout=0.05)
            print(f"✅ Serial Port {self.com_port} opened successfully.")
        except serial.SerialException as e:
            warnings.warn(f"[PYDAQ] ⚠️ It was not possible to open the Serial Port {self.com_port}: {e}")
            print("❌ Aborting benchmarking.")
            return []

        min_period_recommended = None
        best_stable_period = None
        results = []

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
                            self.ser.reset_input_buffer()
                            line = self.ser.readline().decode("utf-8").strip()
                            if not line:
                                continue
                            values = list(map(int, line.split(",")))
                            _ = values[0] * ard_vpb
                        except ValueError:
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
                        time.sleep(min(0.01, max(0, next_sample_time - now)))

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
                self.ser.close()
                print(f"🔌 Serial Port {self.com_port} closed.")

        if min_period_recommended:
            print("\n✅ Ideal sampling period (with 20% safety margin): "
                  f"{min_period_recommended:.3f} s")
            print(f"➡️  You can safely use Ts = {best_stable_period} s or greater.")
            log_cb(f"➡️  You can safely use Ts = {best_stable_period:7.5f} s or greater.")
        elif not stop_event.is_set():
            print("\n❌ No stable sampling period was found. Try higher values or check serial performance.")

        return results

    def inicialize_benchmarking(self, period_s=[1, 0.5, 0.2, 0.1, 0.01, 0.001, 0.0001, 0.00001], duration_s=5.0, allowed_delay_percent=25.0):
        def _sync_log(msg):
            self.value_beench.appendPlainText(msg)
            QApplication.processEvents()

        self.com_port = self.device_box.currentData()
        self._stop_event = threading.Event()
        results = self._run_arduino_benchmark(
            period_s, duration_s, allowed_delay_percent, self._stop_event, _sync_log
        )
        if results:
            _show_benchmark_plot(
                "Benchmarking Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )


class BenchmarkingNIWidget(QWidget, Ui_Form):
    def __init__(self, nidaq_channel="Dev2/ai0", *args):
        super().__init__(*args)
        self.setupUi(self)
        self.setWindowTitle("NI-DAQ Benchmarking")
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
        
        selected = self.device_box.currentText()
        self.device_box.clear()

        # --- SAFETY LOCK ---
        if not is_nidaq_available():
            return

        system = System.local()
        for dev in system.devices:
            for chan in dev.ai_physical_chans:
                text = f"{chan.name} - {dev.product_type}"
                self.device_box.addItem(text, chan.name)

        index_current = self.device_box.findText(selected)
        if index_current != -1:
            self.device_box.setCurrentIndex(index_current)
            

    def cancel_benchmark(self):
        self.cancel_button.setEnabled(False)
        self._stop_event.set()

    def stop_benchmark(self):
        self._stop_event.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(3000)

    def close_window(self):
        self.stop_benchmark()
        self.close()

    def closeEvent(self, event):
        self.stop_benchmark()
        super().closeEvent(event)

    def start_benchmark_async(self, period_s=None, duration_s=5.0, allowed_delay_percent=25.0):
        if self._worker is not None and self._worker.isRunning():
            return
        periods = [1, 0.5, 0.2, 0.1, 0.01, 0.001, 0.0001, 0.00001] if period_s is None else list(period_s)
        self._stop_event = threading.Event()
        self.nidaq_channel = self.device_box.currentData()
        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._worker = _BenchmarkThread(
            lambda stop_ev, emit_log: self._run_nidaq_benchmark(
                periods, duration_s, allowed_delay_percent, stop_ev, emit_log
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
            self.value_beench.appendPlainText("Benchmarking cancelled.\n")
        elif results:
            _show_benchmark_plot(
                "NI-DAQ Benchmarking Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )

    def _run_nidaq_benchmark(self, period_s, duration_s, allowed_delay_percent, stop_event, log_cb):
        if not is_nidaq_available():
            print("❌ NI-DAQmx drivers not found! Cannot run benchmark.")
            log_cb("❌ NI-DAQmx drivers not found! Cannot run benchmark.\n")
            return []

        print(f"Testing NI-DAQ sampling performance for {duration_s} seconds per period...\n")
        log_cb(f"Testing NI-DAQ sampling performance for {duration_s} seconds per period...\n")

        if not self.nidaq_channel:
            print("❌ No valid NI-DAQ channel selected. Aborting benchmarking.")
            return []

        self.task = None
        try:
            self.task = nidaqmx.Task()
            self.task.ai_channels.add_ai_voltage_chan(self.nidaq_channel)
            print(f"✅ NI-DAQ channel {self.nidaq_channel} initialized successfully.")
        except Exception as e:
            if self.task is not None:
                try:
                    self.task.close()
                except Exception:
                    pass
                self.task = None
            print(f"❌ Could not initialize NI-DAQ task: {e}")
            return []

        min_period_recommended = None
        best_stable_period = None
        results = []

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
                            _ = self.task.read()
                        except Exception as e:
                            print("NI-DAQ read error:", e)
                            continue
                        t1 = time.perf_counter()
                        sample_times.append(t1)
                        sample_count += 1
                        next_sample_time = start + (sample_count + 1) * Ts
                        if t1 - t0 > Ts:
                            delays += 1
                    else:
                        time.sleep(min(0.01, max(0, next_sample_time - now)))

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
            if self.task:
                self.task.close()
                self.task = None
                print("🔌 NI-DAQ task closed.")

        if min_period_recommended:
            print("\n✅ Ideal sampling period (with 20% safety margin): "
                  f"{min_period_recommended:7.5f} s")
            print(f"➡️  You can safely use Ts = {best_stable_period:7.5f} s or greater.")
            log_cb(f"➡️  You can safely use Ts = {best_stable_period:7.5f} s or greater.")
        elif not stop_event.is_set():
            print("\n❌ No stable sampling period was found. Try higher values or check NI-DAQ performance.")

        return results

    def inicialize_benchmarking(self, period_s=[1, 0.5, 0.2, 0.1, 0.01, 0.001, 0.0001, 0.00001], duration_s=5.0, allowed_delay_percent=25.0):
        def _sync_log(msg):
            self.value_beench.appendPlainText(msg)
            QApplication.processEvents()

        self.nidaq_channel = self.device_box.currentData()
        self._stop_event = threading.Event()
        results = self._run_nidaq_benchmark(
            period_s, duration_s, allowed_delay_percent, self._stop_event, _sync_log
        )
        if results:
            _show_benchmark_plot(
                "NI-DAQ Benchmarking Ts vs Measured Avg Ts",
                [r[0] for r in results],
                [r[1] for r in results],
                [r[2] for r in results],
            )

