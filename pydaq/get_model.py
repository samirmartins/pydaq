import re
import time
import warnings
import numpy as np
import serial
import serial.tools.list_ports
from pydaq.utils.arduino_blocks import adc_scan_floor, profiled_stream_command
from pydaq.utils.arduino_protocol import (
    BAUD_RATE_V2,
    OutputSchedule,
    encode_stop,
    min_stream_period_us,
)
from pydaq.utils.base import get_default_desktop_path, Base, nidaqmx, FIRMWARE_MISSING
from pydaq.utils.nidaq_timing import NITiming
from pydaq.utils.nidaq_engine import configure_ai_continuous, configure_ao_finite, read_ai_chunk, release_ao
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer
from pydaq.utils.timing import sample_count, compute_chunk_size, precise_sleep_until
import sysidentpy.metrics as metrics

from pydaq.utils.excitation import (
    excitation_metadata, excitation_split, generate_excitation, prepare_excitation, save_excitation_record,
)
from pydaq.utils.prbs_design import identification_reserve, prbs_record, save_prbs_record
from pydaq.utils.arx_transfer import arx_coefficients, inverse_bilinear
from pydaq.utils.identification import (
    BASES, INFORMATION_CRITERIA, SELECTION_METHODS, IdentificationFit, IdentificationRecord, aicc_sample_issue,
    aols_keywords, estimator_keywords, fourier_keywords, regressor_count,
)
from math import floor
from sysidentpy.model_structure_selection import FROLS
from sysidentpy.basis_function import Fourier, Polynomial
from sysidentpy.metrics import root_relative_squared_error
from sysidentpy.utils.display_results import results
from sysidentpy.residues.residues_correlation import (
    compute_residues_autocorrelation,
    compute_cross_correlation,
)
from functools import partial
from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Tuple

from sysidentpy.parameter_estimation import LeastSquares, estimators
from sysidentpy.utils.save_load import save_model

# Estimators that can be chosen by name, e.g. "RidgeRegression"
ESTIMATORS = {
    name: cls
    for name, cls in vars(estimators).items()
    if isinstance(cls, type)
    and issubclass(cls, estimators.BaseEstimator)
    and cls is not estimators.BaseEstimator
}


def _save_fitted_model(model, destination):
    """Export a fitted SysIdentPy model without replacing an existing file on failure."""
    destination = Path(destination)
    with TemporaryDirectory(dir=destination.parent) as staging_directory:
        staged_model = Path(staging_directory) / destination.name
        save_model(model=model, file_name=str(staged_model))
        staged_model.replace(destination)


def _term_to_html(expr):
    text = expr.replace("\\,", " ").replace(r"\times", "×")
    text = re.sub(r"_\{([^}]+)\}", r"<sub>\1</sub>", text)
    text = re.sub(r"\^\{([^}]+)\}", r"<sup>\1</sup>", text)
    return re.sub(r"_([A-Za-z0-9]+)", r"<sub>\1</sub>", text)


def _transfer_formula(variable, numerator, denominator):
    def polynomial(coefficients, full_precision=False):
        terms = []
        for power, coefficient in enumerate(coefficients):
            if not coefficient:
                continue
            value = abs(coefficient)
            number = str(float(value)).removesuffix(".0") if full_precision else f"{value:.8g}"
            magnitude, _, exponent = number.partition("e")
            if exponent:
                magnitude += rf"\times 10^{{{int(exponent)}}}"
            if power:
                exponent = -power if variable == "z" else power
                factor = variable if exponent == 1 else rf"{variable}^{{{exponent}}}"
                magnitude = factor if abs(coefficient) == 1 else rf"{magnitude}\,{factor}"
            sign = "-" if coefficient < 0 else "+" if terms else ""
            terms.append(sign + magnitude)
        return "".join(terms) or "0"

    b, a = polynomial(numerator), polynomial(denominator)
    b_exact, a_exact = polynomial(numerator, full_precision=True), polynomial(denominator, full_precision=True)
    return {
        "latex": rf"$H({variable})=\frac{{\Delta Y({variable})}}{{\Delta U({variable})}}=\frac{{{b_exact}}}{{{a_exact}}}$",
        "html": (
            "<table align='center' cellspacing='6'><tr>"
            f"<td valign='middle'><i>H</i>({variable}) = </td><td>"
            "<table cellspacing='0' cellpadding='3'>"
            f"<tr><td align='center' style='border-bottom: 1px solid #16325F;'>{_term_to_html(b)}</td></tr>"
            f"<tr><td align='center'>{_term_to_html(a)}</td></tr>"
            "</table></td></tr></table>"
        ),
    }


def display_formated_results(results_array):
    r = np.array(results_array, dtype=str)

    col_widths = []
    for col in range(r.shape[1]):
        max_int_part = 0
        max_dec_part = 0
        for item in r[:, col]:
            if "." in item:
                int_part, dec_part = item.split(".", 1)
                max_int_part = max(max_int_part, len(int_part))
                max_dec_part = max(max_dec_part, len(dec_part))
            else:
                max_int_part = max(max_int_part, len(item))
        col_widths.append((max_int_part, max_dec_part))

    # Display
    for row in r:
        formatted_row = []
        for item, (int_width, dec_width) in zip(row, col_widths):
            if "." in item:
                int_part, dec_part = item.split(".", 1)
                formatted_item = (
                    f"{int_part.rjust(int_width)}.{dec_part.ljust(dec_width)}"
                )
            else:
                formatted_item = item.rjust(
                    int_width + dec_width + 1
                )  
            formatted_row.append(formatted_item)
        print("  ".join(formatted_row))

def plot_combined_results_with_metrics(
    y: np.ndarray,
    yhat: np.ndarray,
    residuals: np.ndarray,
    cross_corr: np.ndarray,
    metrics_namelist: list,
    metrics_vallist: list,
    n: int = 100,
    title_main: str = "Free run simulation",
    title_residuals: str = "Residual Analysis - Autocorrelation",
    title_cross_corr: str = "Residual Analysis - Cross-Correlation",
    xlabel_main: str = "Samples",
    ylabel_main: str = r"y, $\hat{y}$",
    ylabel_residuals: str = "Correlation",
    ylabel_cross_corr: str = "Cross-Correlation",
    data_color: str = "#1f77b4",
    model_color: str = "#ff7f0e",
    marker: str = "o",
    model_marker: str = "*",
    linewidth: float = 1.5,
    figsize: Tuple[int, int] = (14, 8),
    style: str = "default",
    facecolor: str = "white",
    model_panel: dict | None = None,
):
    """Plot combined results with three stacked subplots and a metrics table."""

    if len(y) == 0 or len(yhat) == 0:
        raise ValueError("[PYDAQ] Arrays must have at least 1 sample.")

    if len(residuals) == 0 or len(cross_corr) == 0:
        raise ValueError(
            "[PYDAQ] Residuals and cross-correlation arrays must have at least 1 sample."
        )

    from pydaq.guis.realtime_plot import show_model_results_window

    return show_model_results_window(
        y=y,
        yhat=yhat,
        residuals=residuals,
        cross_corr=cross_corr,
        metrics_namelist=metrics_namelist,
        metrics_vallist=metrics_vallist,
        title_main=title_main,
        title_residuals=title_residuals,
        title_cross_corr=title_cross_corr,
        xlabel_main=xlabel_main,
        ylabel_main="y, y\u0302" if "$" in ylabel_main else ylabel_main,
        model_panel=model_panel,
        ylabel_residuals="e\u00b2" if "$" in ylabel_residuals else ylabel_residuals,
        ylabel_cross_corr="x\u2081e" if "$" in ylabel_cross_corr else ylabel_cross_corr,
        data_color=data_color,
        model_color=model_color,
        linewidth=linewidth,
    )


class GetModel(Base):

    def __init__(
        self,
        device="Dev1",
        ao_channels=None,
        ai_channels=None,
        terminal="Diff",
        com="COM1",
        ts=0.5,
        var_tb=1,
        ao_min=0,
        ao_max=5,
        session_duration=10.0,
        save=True,
        plot_mode="no",
        degree=2,
        start_save_time=1,
        out_lag=3,
        inp_lag=3,
        num_info_values=6,
        estimator=None,
        ext_lsq=True,
        prbs_bits=6,
        prbs_seed=101,
        perc_value=30,
        adc_profile="precision",
        *,
        estimator_options=None,
        information_criterion="aic",
        selection_method="frols",
        aols_terms=3,
        aols_group_size=1,
        aols_threshold=1e-9,
        basis="polynomial",
        fourier_harmonics=1,
        fourier_period=2 * np.pi,
        fourier_ensemble=True,
    ):

        super().__init__()
        self.device = device
        self.adc_profile = adc_profile

        self.ao_min = ao_min
        self.ao_max = ao_max

        self.input_channels = None
        self.output_channels = None

        self._default_ai_channels = ai_channels is None
        if ai_channels is None:
            self.channels = ['A0'] if device == 'Arduino' else ['ai0']
        else:
            self.channels = ai_channels

        self._default_ao_channels = ao_channels is None
        if ao_channels is None:
            self.ao_channels = ['D9'] if device == 'Arduino' else ['ao0'] 
        else:
            self.ao_channels = ao_channels
            
        self.session_duration = session_duration
        self.ts = ts
        self.var_tb = var_tb
        self.save = save
        self.plot_mode = plot_mode
        self.legend = ["Input", "Output"]
        self.degree = degree
        self.start_save_time = start_save_time
        self.out_lag = out_lag
        self.inp_lag = inp_lag
        self.num_info_val = num_info_values
        self.estimator = estimator
        self.estimator_options = dict(estimator_options or {})
        self.information_criterion = information_criterion
        self.selection_method = selection_method
        self.aols_terms = aols_terms
        self.aols_group_size = aols_group_size
        self.aols_threshold = aols_threshold
        self.basis = basis
        self.fourier_harmonics = fourier_harmonics
        self.fourier_period = fourier_period
        self.fourier_ensemble = fourier_ensemble
        self._named_estimator = None
        self.ext_lsq = ext_lsq
        self.prbs_bits = prbs_bits
        self.prbs_design = None
        self.excitation_kind = "prbs"
        self.excitation_parameters = {}
        self.excitation_waveform = None
        self.prbs_seed = prbs_seed
        self.perc_value = perc_value
        
        self.final_model = None  
        self.theta = None        
        self.n_terms = None      
        self.identification_error = None  # Reason why there is no model after a run
        self.identification_record = None
        self.terminal = self.term_map[terminal]

        self.out_read = []
        self.inp_read = []
        self.time_var = []

        self.input_channels = []
        self.output_channels = []

        # Thread controls
        self.acquisition_running = False
        self.plot_closed_by_user = False
        self._session = None

        # Error flags
        self.error_path = False

        # COM ports
        self.com_ports = [i.description for i in serial.tools.list_ports.comports()]
        self.com_port = com  # Default COM port

        # Plot title
        self.title = None

        self._nidaq_info()

        # Defining default path
        self.path = get_default_desktop_path()

        # Arduino ADC resolution (in bits)
        self.arduino_ai_bits = 10

        # Arduino analog input max and min
        self.ard_ai_max, self.ard_ai_min = 5, 0

        # Value per bit - Arduino
        self.ard_vpb = (self.ard_ai_max - self.ard_ai_min) / (
            (2**self.arduino_ai_bits) - 1
        )

        # Number of necessary cycles
        self.cycles = None

    def _acquisition_worker_arduino(self, buffer, stop_event, signal_to_send, sent_data_bytes):
        """Worker to send PRBS signal and acquire hardware-timed binary data with PYDAQ3."""
        st_worker = None
        num_cycles_performed = 0
        warned_checksum = False
        pin_num = self.ao_channels[0].replace("D", "")

        try:
            self._open_serial()

            if not self._verify_arduino_firmware():
                self.ser.close()
                self.identification_error = FIRMWARE_MISSING
                warnings.warn(FIRMWARE_MISSING)
                return

            fs = 1.0 / self.ts
            period_us = round(self.ts * 1e6)
            idx = int(self.channels[0].replace("A", ""))
            parser = self._board_time(self.channels[:1], period_us,
                vref=self.ard_ai_max - self.ard_ai_min,
                adc_max=(2**self.arduino_ai_bits) - 1,
            )

            baud = getattr(parser, "baud", BAUD_RATE_V2)
            minimum_us = min_stream_period_us(1, "prbs", parser.board, baud=baud)
            if self.timing.period < round(minimum_us / self.timing.tick_us):
                transport = "native USB CDC" if baud is None else f"{baud} baud"
                raise ValueError(
                    f"[PYDAQ] ts = {self.ts:g} s is too short for Arduino PRBS using {transport}: "
                    f"use ts >= {minimum_us * 1e-6:g} s (at most {1e6 / minimum_us:.2f} Hz)."
                )
            command = profiled_stream_command(self.ser, self.timing, [idx], self.adc_profile)
            frame_len = parser.size
            self.ser.reset_input_buffer()
            u_arr = np.asarray(signal_to_send, dtype=np.float64)
            duty_arr = np.asarray(sent_data_bytes, dtype=int)[: self.cycles]
            changes = np.flatnonzero(np.diff(duty_arr, prepend=-1)).tolist()
            transitions = set(changes)
            schedule = OutputSchedule((k, {pin_num: int(duty_arr[k])}) for k in changes)
            def enqueue(next_sample):
                # Keep whole commands below the AVR RX buffer size, leaving
                # time for the ADC scan and USB bridge between bursts.
                batch = bytearray()
                for line in schedule.next_commands(next_sample).splitlines(keepends=True):
                    if batch and len(batch) + len(line) > 48:
                        self.ser.write(bytes(batch))
                        time.sleep(.002)
                        batch.clear()
                    batch.extend(line)
                if batch:
                    self.ser.write(bytes(batch))

            enqueue(0)
            self.ser.write(command)

            st_worker = time.perf_counter()
            empty_reads = 0

            while num_cycles_performed < self.cycles:
                if stop_event.is_set() or not self.acquisition_running:
                    break

                remaining = self.cycles - num_cycles_performed
                chunk_target = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
                waiting = getattr(self.ser, "in_waiting", 0) or 0
                want_bytes = min(remaining * frame_len, max(chunk_target * frame_len, waiting))
                raw = self.ser.read(want_bytes)
                frames = parser.feed(raw)
                if parser.checksum_errors > 0 and not warned_checksum:
                    warned_checksum = True
                    warnings.warn(
                        "[PYDAQ] Data parsing error: Corrupted binary frame received from Arduino (checksum mismatch)."
                    )

                if not frames:
                    empty_reads += 1
                    if empty_reads >= 5:
                        parser.timeouts += 1
                        self.identification_error = "Timeout waiting for binary data frames from Arduino."
                        warnings.warn(f"[PYDAQ] {self.identification_error}")
                        break
                    continue
                empty_reads = 0

                last = frames[-1][0]
                frames = [f for f in frames if f[0] < self.cycles]
                samples = np.array([f[0] for f in frames], dtype=int)
                out_chunk = np.array([f[1][idx] for f in frames], dtype=np.float64)
                buffer.append_chunk(self.timing.excitation(frames, u_arr, transitions), {"inp": u_arr[samples], "out": out_chunk})
                num_cycles_performed = min(last + 1, self.cycles)
                enqueue(num_cycles_performed)
                self._pace_chunks(st_worker, num_cycles_performed, stop_event)
            self._warn_stream_problems(parser)
        except serial.SerialException as e:
            self.identification_error = f"Serial communication failed on {self.com_port}: {e}"
            warnings.warn(f"[PYDAQ] {self.identification_error}")
        finally:
            if self.timing:
                self.timing.complete = buffer.count == self.cycles
            if hasattr(self, "ser") and self.ser.is_open:
                try:
                    self.ser.write(encode_stop())
                    stop_msg = f"{pin_num}:0\n"
                    self.ser.write(stop_msg.encode())
                except Exception:
                    pass
                self.ser.close()
            if st_worker is not None:
                total_acquisition_duration = time.perf_counter() - st_worker
                if num_cycles_performed > 0:
                    avg = total_acquisition_duration / num_cycles_performed
                    print(
                        f"\n[PYDAQ] Thread finished. "
                        f"Total time: {total_acquisition_duration:.5f}s | "
                        f"Cycles processed: {num_cycles_performed} | "
                        f"Avg per cycle: {avg:.5f}s"
                    )
                else:
                    print("\n[PYDAQ] Thread finished. No data cycles acquired.")
            else:
                print("\n[PYDAQ] Thread finished before acquisition started (Configuration blocked).")

    def _acquisition_worker_nidaq(self, buffer, stop_event, signal_to_send):
        """Send PRBS and acquire paired samples using a shared or host clock."""
        task_ao = None
        task_ai = None
        st_worker = None
        num_cycles_performed = 0

        self.input_time = []
        self.ni_timing = NITiming(self.device, self.ts, self.channels)
        clock = self.ni_timing
        try:
            task_ao = nidaqmx.Task()
            task_ai = nidaqmx.Task()

            ao_str = f"{self.device}/{self.ao_channels[0]}"
            ai_str = f"{self.device}/{self.channels[0]}"

            task_ao.ao_channels.add_ao_voltage_chan(ao_str, min_val=self.ao_min, max_val=self.ao_max)
            task_ai.ai_channels.add_ai_voltage_chan(ai_str, terminal_config=self.terminal)

            fs = 1.0 / self.ts
            u_arr = np.asarray(signal_to_send, dtype=np.float64).ravel()[:self.cycles]
            ao_hw = configure_ao_finite(task_ao, fs, self.cycles, source=f"/{self.device}/ai/SampleClock")
            if ao_hw and not configure_ai_continuous(task_ai, fs):
                raise ValueError("Cannot clock the buffered output without an AI sample clock")

            if ao_hw:
                fs = clock.start_pair(task_ai, task_ao, u_arr)
                st_worker = time.perf_counter()

                while num_cycles_performed < self.cycles:
                    if stop_event.is_set() or not self.acquisition_running:
                        break
                    remaining = self.cycles - num_cycles_performed
                    chunk_n = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
                    arr = read_ai_chunk(task_ai, chunk_n, 1)
                    n_got = arr.shape[1]
                    start = num_cycles_performed
                    end = start + n_got
                    t_chunk = clock.paired_scans(task_ai, n_got)
                    self.input_time.extend(t_chunk.tolist())
                    buffer.append_chunk(t_chunk, {"inp": u_arr[start:end], "out": arr[0]})
                    num_cycles_performed = end
                    self._pace_chunks(st_worker, num_cycles_performed, stop_event, rate=fs)
            else:
                # Read y(k) while u(k-1) is held, then apply u(k) for the next reading.
                clock.output_source = "host write completion"
                task_ao.write(self.ao_min)
                st_worker = time.perf_counter()
                for k in range(self.cycles):
                    if stop_event.is_set() or not self.acquisition_running:
                        break

                    read_value = task_ai.read()
                    time_now = time.perf_counter() - st_worker
                    sent_value = float(u_arr[k])
                    task_ao.write(sent_value)
                    self.input_time.append(time.perf_counter() - st_worker)
                    buffer.append_sample(time_now, {"inp": sent_value, "out": read_value})

                    num_cycles_performed += 1
                    target = st_worker + (k + 1) * self.ts
                    if time.perf_counter() > target:
                        clock.host_overruns += 1
                        warnings.warn("[PYDAQ] Host missed a sampling deadline. Check the recorded intervals.")
                    else:
                        precise_sleep_until(target, stop_event=stop_event)
                clock.check_host_pairing(buffer.snapshot()[0], self.input_time)
        except Exception as err:
            clock.error = str(err)
            warnings.warn(f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}")
        finally:
            if task_ao is not None:
                release_ao(task_ao, [f"{self.device}/{ch}" for ch in self.ao_channels[:1]], self.ao_min, self.ao_max)
            if task_ai is not None:
                try:
                    task_ai.stop()
                except Exception:
                    pass
                try:
                    task_ai.close()
                except Exception:
                    pass

            if st_worker is not None:
                total_acquisition_duration = time.perf_counter() - st_worker
                if num_cycles_performed > 0:
                    avg = total_acquisition_duration / num_cycles_performed
                    print(
                        f"\n[PYDAQ] Thread finished. "
                        f"Total time: {total_acquisition_duration:.5f}s | "
                        f"Cycles processed: {num_cycles_performed} | "
                        f"Avg per cycle: {avg:.5f}s"
                    )
                else:
                    print("\n[PYDAQ] Thread finished. No data cycles acquired.")
            else:
                print("\n[PYDAQ] Thread finished before acquisition started (Configuration blocked).")

    def _orchestrate_acquisition(self, worker_target, worker_args):
        """General-purpose orchestrator for data acquisition and plotting."""
        self.time_var = []
        self.inp_read = []
        self.out_read = []

        self.acquisition_running = True
        self.plot_closed_by_user = False

        print("\n[PYDAQ] Starting System Identification...")
        capacity = max(64, min((self.cycles or 64) + 16, 16384))
        buffer = GrowableChannelBuffer(["inp", "out"], initial_capacity=capacity)

        if self.plot_mode == "realtime":
            self._start_updatable_plot(title_str=self.title)
            self._connect_plot_close(self._on_plot_close)

        self.timing = None
        self.ni_timing = None
        is_arduino = worker_target == self._acquisition_worker_arduino

        def _on_plot(t_arr, d_map):
            initial = None
            if is_arduino:
                if t_arr.size <= self.timing.first_pair:
                    return
                aligned_time = t_arr[self.timing.first_pair:]
                aligned_out = d_map["out"][self.timing.first_pair:]
                aligned_in, input_times = self.timing.pairs(len(t_arr))
            else:
                aligned_time = t_arr
                aligned_out = d_map["out"]
                aligned_in = d_map["inp"]
                input_times = self.input_time[:len(t_arr)]
                if self.ni_timing.rate_hz is None:
                    initial = self.ao_min
            self._update_plot(
                aligned_time,
                aligned_out,
                y2_values=aligned_in,
                y2_times=input_times,
                y2_initial=initial,
                y1_label="Output",
                y2_label="Input",
            )

        def _pump_events():
            if self.fig is not None:
                self.fig.process_events()

        session = AcquisitionSession(
            worker_fn=lambda buf, stop_ev: worker_target(buf, stop_ev, *worker_args),
            plot_mode=self.plot_mode,
            on_plot=_on_plot if self.plot_mode == "realtime" else None,
            process_events=_pump_events if self.plot_mode == "realtime" else None,
            plot_interval_s=max(min(self.ts * 0.9, 0.1), 0.033),
        )
        self._session = session
        try:
            session.run(buffer)
        finally:
            self._session = None
            self.acquisition_running = False

        if is_arduino and session.worker_error is not None:
            self.identification_error = str(session.worker_error) or type(session.worker_error).__name__
        self.time_var, d_lists = buffer.to_lists()
        self.inp_read = d_lists["inp"]
        self.out_read = d_lists["out"]

    def _on_plot_close(self, event):
        """Event handler for plot window closure."""
        print("\n[PYDAQ] Plot window closed by user. Initiating shutdown...")
        self.acquisition_running = False
        self.plot_closed_by_user = True
        if self._session is not None:
            self._session.request_stop()

    def _excitation(self, period, *, arduino=False):
        if self.excitation_kind != "prbs":
            waveform = prepare_excitation(
                self.excitation_kind, period, self.session_duration, self.excitation_parameters,
                (0, 5) if arduino else (self.ao_min, self.ao_max),
                prefix=identification_reserve(self.start_save_time, period),
                suffix=2 if arduino else 0, pwm="floor" if arduino else None,
            )
            self.excitation_waveform = waveform
            self.cycles = len(waveform.values)
            return waveform.values
        self.excitation_waveform = None
        return generate_excitation(
            "prbs", self.cycles, period, bits=self.prbs_bits, seed=self.prbs_seed,
            samples_per_bit=self.var_tb, low=self.ao_min, high=self.ao_max,
        ).values

    def _prbs_sample_count(self, period, *, arduino=False):
        plan = self.prbs_design
        if plan is None:
            return sample_count(self.session_duration, period)
        if not np.isclose(plan.sample_period, period, rtol=1e-9, atol=0):
            raise ValueError("The sample period changed. Recalculate the PRBS design.")
        if (plan.bits, plan.samples_per_bit) != (self.prbs_bits, self.var_tb):
            raise ValueError("The PRBS settings changed. Recalculate the design.")
        if self.prbs_seed is None:
            raise ValueError("Set an integer seed for the automatic PRBS.")
        count = plan.samples + identification_reserve(self.start_save_time, period, arduino=arduino)
        if count * period > self.session_duration + period * 1e-8:
            raise ValueError("The complete PRBS periods exceed the session duration.")
        return count

    def _save_prbs_record(self, count):
        plan = self.prbs_design
        record = prbs_record(
            plan, seed=self.prbs_seed, low=self.ao_min, high=self.ao_max, acquired=count,
            expected=self.cycles, selection=getattr(self, "prbs_selection", None),
        ) if plan is not None else None
        try:
            save_prbs_record(self.path, record)
        except OSError as exc:
            warnings.warn(f"[PYDAQ] Could not save the PRBS design: {exc}")

    def _save_excitation_record(self, time, requested, applied, response, period):
        metadata = excitation_metadata(self.excitation_kind, self.excitation_parameters, period,
                                       self.excitation_waveform, len(time))
        try:
            save_excitation_record(self.path, metadata, time, requested, applied, response)
        except (OSError, ValueError) as exc:
            warnings.warn(f"[PYDAQ] Could not save the excitation recording: {exc}")

    def _identification_endpoints(self, count, start):
        plan = self.prbs_design
        if plan is None:
            return floor(count - count * self.perc_value / 100), count
        end = start + plan.samples
        if end > count:
            raise ValueError("The recording does not contain the planned complete PRBS periods.")
        return end - plan.period_samples, end

    def get_model_arduino(self):
        self.identification_record = None
        self._validate_identification_options()
        if self.input_channels:
            self.channels = self.input_channels
        elif self._default_ai_channels and self.channels == ['ai0']:
            self.channels = ['A0']

        if self.output_channels:
            self.ao_channels = self.output_channels
        elif self._default_ao_channels and self.ao_channels == ['ao0']:
            self.ao_channels = ['D9']
        if not np.isfinite(self.ts) or not 0 < self.ts < (2**30 - .5) / 1e6:
            raise ValueError("[PYDAQ] Arduino PRBS sample period is outside the timer range.")
        period_us = round(self.ts * 1e6)
        shortest = max(min_stream_period_us(1, "prbs", board=None, baud=None),
                       adc_scan_floor(self.adc_profile, 1))
        if period_us < shortest:
            raise ValueError(f"[PYDAQ] ts = {self.ts:g} s is too short for Arduino PRBS: "
                             f"use ts >= {shortest * 1e-6:g} s.")

        self._check_path()
        self.cycles = self._prbs_sample_count(period_us / 1e6, arduino=True)
        if self.prbs_design:
            low, high = self.ao_min, self.ao_max
            if not 0 <= low < high <= 5 or int(low / 5 * 255) == int(high / 5 * 255):
                raise ValueError("Choose two distinct Arduino PWM levels within 0–5 V.")

        signal_finale = self._excitation(period_us / 1e6, arduino=True)
        
        # Convert Volts (ao_max/ao_min) to PWM Duty Cycle (0-255) for the unified firmware
        sent_data_bytes = [str(int(np.clip((v / 5.0) * 255, 0, 255))) for v in signal_finale]
        
        self.title = f"PYDAQ - System Identification — Data Collection (Arduino)"
        self.identification_error = None
        self._orchestrate_acquisition(self._acquisition_worker_arduino, (signal_finale, sent_data_bytes))

        self.acquired_model = None
        self.final_model = None
        self.theta = None
        self.n_terms = None

        if not self.timing or len(self.time_var) <= self.timing.first_pair:
            self.identification_error = self.identification_error or "no data was collected"
            if self.plot_mode == "realtime" and not self.time_var:
                self._close_plot_window()
            return

        sliced_input, stamps = self.timing.pairs(len(self.time_var))
        sliced_time_var = self.time_var[self.timing.first_pair:]
        sliced_output = self.out_read[self.timing.first_pair:]
        if self.save:
            self.timing.save(self.path)
            self._save_data(stamps, "input_time.dat")
            self._save_data(sliced_time_var, "time.dat")
            self._save_data(sliced_input, "input.dat")
            self._save_data(sliced_output, "output.dat")
            if self.excitation_waveform is None:
                self._save_prbs_record(len(sliced_output))
            else:
                indices = np.asarray(self.timing.indices[self.timing.first_pair:len(self.time_var)], dtype=int)
                planned = self.excitation_waveform.values
                requested = np.full(len(indices), np.nan)
                paired = (0 <= indices) & (indices < len(planned))
                requested[paired] = planned[indices[paired]]
                self._save_excitation_record(sliced_time_var, requested, sliced_input, sliced_output,
                                             period_us / 1e6)
            print("\n[PYDAQ] Data saved ...")

        # Plot at the end if requested
        if self.plot_mode == 'end' and len(self.time_var) > 0:
            self._start_updatable_plot(title_str=self.title)
            
            aligned_time = sliced_time_var
            aligned_out = self.out_read[self.timing.first_pair:]
            aligned_in = sliced_input

            self._update_plot(
                aligned_time,
                aligned_out,
                y2_values=aligned_in,
                y2_times=stamps,
                y1_label="Output",
                y2_label="Input"
            )
            self._show_final_plot()

        if self.identification_error:
            return
        if not self.timing.valid:
            self.identification_error = "Irregular Arduino sampling or unconfirmed excitation. Identification skipped."
            warnings.warn(self.identification_error)
            return
        # input.dat row k is the command in force at scan k, so it already drives output k. The model
        # regresses y(k) on u(k-1), u(k-2)...: pair each output with the command applied after it.
        self._try_identify(sliced_input[1:], sliced_output[:-1])

    def _try_identify(self, inp, out):
        """Identify the model; a failure is reported, since the data was already collected and saved."""
        try:
            self._identify(inp, out)
        except Exception as e:
            self.identification_error = str(e)
            warnings.warn(f"[PYDAQ] The model could not be identified: {e}")

    def _identify(self, inp, out):
        """Identify a polynomial NARX model from already-aligned input/output sequences."""
        self.acquired_model = None
        self.final_model = None
        self.theta = None
        self.n_terms = None
        self.identification_record = None

        print("\n[PYDAQ] Identifying model...")
        record = self.identification_record = self._record_for_identification(inp, out)
        fit = self._fit_record(record)
        print(f"\n[PYDAQ] Root relative squared error: {fit.rrse}")
        self._show_identification(record, fit)

    def _record_for_identification(self, inp, out):
        first = self.timing.first_pair if getattr(self, "timing", None) else 0
        time = np.asarray(self.time_var[first:])
        time_save = np.searchsorted(time, self.start_save_time)
        count = min(len(inp), len(out))
        command = np.asarray(inp)[:count]
        if self.excitation_waveform is None:
            split, end = self._identification_endpoints(count, time_save)
        else:
            split, end = excitation_split(
                command, time_save, self.perc_value, block_samples=self.excitation_waveform.block_samples,
            )
        return IdentificationRecord(
            command, out[:count], time[:count], time_save, split, end,
            self._identification_sampling(time_save, end), self._recording_warning(len(self.out_read) or count),
        )

    def _estimator_config(self):
        if self.estimator is None or isinstance(self.estimator, str):
            estimator = ESTIMATORS.get(self.estimator, LeastSquares)
            return estimator, estimator_keywords(estimator, self.estimator_options, self.ext_lsq)
        if self.estimator_options:
            if self.estimator is not self._named_estimator:
                raise ValueError("Configure a custom estimator when constructing its instance.")
            estimator = type(self.estimator)
            return estimator, estimator_keywords(estimator, self.estimator_options, self.ext_lsq)
        return None, {}

    def _validate_selection(self):
        if not isinstance(self.selection_method, str) or self.selection_method not in SELECTION_METHODS:
            raise ValueError("Select FROLS or AOLS for model structure selection.")
        if self.selection_method == "aols":
            unbiased = self.ext_lsq or getattr(self.estimator, "unbiased", False)
            return aols_keywords(self.aols_terms, self.aols_group_size, self.aols_threshold, unbiased)
        if not isinstance(self.information_criterion, str) or self.information_criterion not in INFORMATION_CRITERIA:
            raise ValueError("Select a FROLS information criterion: AIC, AICc or BIC.")
        return None

    def _fourier_config(self):
        if not isinstance(self.basis, str) or self.basis not in BASES:
            raise ValueError("Select a Polynomial or Fourier basis.")
        if self.basis == "fourier":
            if not hasattr(Fourier, "_get_feature_codes"):
                raise ValueError("This SysIdentPy version does not supply Fourier feature codes for model results.")
            return fourier_keywords(self.fourier_harmonics, self.fourier_period, self.fourier_ensemble)
        return None

    def _validate_identification_options(self):
        self._validate_selection()
        self._fourier_config()
        self._estimator_config()

    def _fit_record(self, record, estimator=None):
        aols = self._validate_selection()
        fourier = self._fourier_config()
        x_train, x_valid, y_train, y_valid = record.partitions()
        max_lag = max(self.out_lag, self.inp_lag)
        if min(len(x_train), len(x_valid)) <= max_lag:
            raise ValueError(
                f"not enough samples ({len(x_train)} for training and {len(x_valid)} for validation; "
                f"both must be greater than {max_lag}, the maximum lag)"
            )

        candidates = regressor_count(self.inp_lag, self.out_lag, self.degree, fourier)
        if aols:
            usable = min(candidates, len(x_train) - max_lag)
            if max(aols["k"], aols["L"]) > usable:
                raise ValueError(f"AOLS can use at most {usable} terms with these regressors and training samples.")
        elif self.information_criterion == "aicc":
            issue = aicc_sample_issue(len(x_train), max_lag, min(candidates, self.num_info_val))
            if issue:
                raise ValueError(issue)
        basis_function = Fourier(degree=self.degree, **fourier) if fourier else Polynomial(degree=self.degree)

        if estimator is None:
            estimator_cls, options = self._estimator_config()
            if estimator_cls is not None:
                self._named_estimator = self.estimator = estimator_cls(**options)
            elif isinstance(self.estimator, LeastSquares):
                self.estimator.unbiased = bool(self.ext_lsq)
            estimator = self.estimator

        shared = dict(
            ylag=[i + 1 for i in range(self.out_lag)],
            xlag=[i + 1 for i in range(self.inp_lag)],
            estimator=estimator,
            basis_function=basis_function,
        )
        if aols:
            from sysidentpy.model_structure_selection import AOLS

            if getattr(estimator, "unbiased", False):
                raise ValueError("AOLS does not apply extended least squares.")
            model = AOLS(**shared, **aols)
        else:
            model = FROLS(**shared, order_selection=True, n_info_values=self.num_info_val,
                          info_criteria=self.information_criterion)
        model.fit(X=x_train, y=y_train)
        if aols and not model.n_terms:
            raise ValueError("AOLS selected no terms. Lower the residual threshold or check the recorded signal.")
        yhat = model.predict(X=x_valid, y=y_valid)
        return IdentificationFit(model, yhat, root_relative_squared_error(y_valid, yhat), self.selection_method)

    def _show_identification(self, record, fit):
        model, yhat = fit.model, fit.prediction
        _, x_valid, _, y_valid = record.partitions()
        results_data = results(
            model.final_model,
            model.theta,
            model.err,
            model.n_terms,
            err_precision=8,
            dtype="sci",
        )
        if fit.method == "aols":
            results_data = [[regressor, value, "Unavailable"] for regressor, value, _ in results_data]
        if isinstance(model.basis_function, Fourier):
            results_data, equation_texts, html_blocks = self._fourier_results(model, results_data)
        results_data.insert(0, ["Regressors", "Parameters", "ERR"])
        if not isinstance(model.basis_function, Fourier):
            equation_texts, html_blocks = self._model_equation(results_data)

        display_formated_results(results_data)

        self.acquired_model = model
        self._model_sampling = record.sampling
        self.final_model = model.final_model
        self.theta = model.theta
        self.n_terms = model.n_terms

        bound = 1.96 / np.sqrt(max(1, len(y_valid)))
        fallback_corr = (np.zeros(max(1, len(y_valid) // 2)), bound, -bound)
        try:
            ee = compute_residues_autocorrelation(y_valid, yhat)
        except ZeroDivisionError:
            ee = fallback_corr
        try:
            x1e = compute_cross_correlation(y_valid, yhat, x_valid)
        except ZeroDivisionError:
            x1e = fallback_corr

        metrics_namelist = []
        metrics_vallist = []

        for name in dir(metrics):
            if name.startswith("_"):
                continue

            func = getattr(metrics, name)

            if callable(func):
                try:
                    value = func(y_valid, yhat)

                    # Ensure value is scalar
                    if isinstance(value, (int, float, np.number)):
                        metrics_namelist.append(
                            Base.get_acronym(Base.adjust_string(name))
                        )
                        metrics_vallist.append(f"{value:.4f}")

                except Exception:
                    continue

        transfers = self._model_transfers()
        self._last_equation_texts = equation_texts + [s["latex"] for s in transfers.values() if "latex" in s]
        validation = dict(model=self._fit_label(fit), training=record.split - record.start,
                          validation=len(y_valid), rrse=fit.rrse)
        comparison_settings = self._comparison_settings(fit)
        self.results_window = plot_combined_results_with_metrics(
            y=y_valid,
            yhat=yhat,
            residuals=ee,
            cross_corr=x1e,
            title_main="Validation — measured vs predicted (free run)",
            title_residuals="Residues",
            title_cross_corr="Residues",
            xlabel_main="Samples",
            ylabel_main=r"y, $\hat{y}$",
            ylabel_residuals="$e^2$",
            ylabel_cross_corr="$x_1e$",
            data_color="#1f77b4",
            model_color="#ff7f0e",
            marker="o",
            model_marker="*",
            linewidth=1.5,
            metrics_namelist=metrics_namelist,
            metrics_vallist=metrics_vallist,
            model_panel=dict(html_blocks=html_blocks,
                             equation_texts=equation_texts, err_rows=results_data, transfers=transfers,
                             validation=validation,
                             compare=partial(self._compare_from_results, record, fit, comparison_settings),
                             warning=self._results_warning(record.warning, yhat),
                             save_model=partial(_save_fitted_model, model)),
        )

    def _fit_label(self, fit):
        method = SELECTION_METHODS[fit.method]
        if fit.method == "frols":
            criterion = getattr(fit.model, "info_criteria", self.information_criterion)
            method += f" · {INFORMATION_CRITERIA[criterion]}"
        basis = "Fourier" if isinstance(fit.model.basis_function, Fourier) else "Polynomial"
        return f"{method} · {basis}"

    def _comparison_settings(self, fit):
        options = {name: getattr(self, name) for name in (
            "degree", "inp_lag", "out_lag", "num_info_val", "ext_lsq", "perc_value",
            "selection_method", "information_criterion", "aols_terms", "aols_group_size",
            "aols_threshold", "basis", "fourier_harmonics", "fourier_period", "fourier_ensemble",
        )}
        options["num_info_values"] = options.pop("num_info_val")
        name = type(getattr(fit.model, "estimator", None)).__name__
        options["estimator"] = name if name in ESTIMATORS else "LeastSquares"
        options["estimator_options"] = self.estimator_options.copy()
        return options

    def _compare_from_results(self, record, original, settings, parent):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QMessageBox
        from .guis.getmodel_sysconfig_arduino_widget import SysIdentConfig_W
        from .guis.realtime_plot import show_identification_comparison

        editor = SysIdentConfig_W(parent)
        editor.load(settings, ESTIMATORS)
        editor.ui.perc_data_val_in.setEnabled(False)
        editor.ui.perc_data_val_in.setToolTip("Comparison uses the validation samples from the original experiment.")
        if not editor.exec():
            return
        options = editor.settings()
        candidate = copy(self)
        for name, value in options.items():
            setattr(candidate, "num_info_val" if name == "num_info_values" else name, value)
        candidate._named_estimator = None
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            alternative = candidate._fit_record(record)
            models = original.model, alternative.model
            warmup = max(model.max_lag for model in models)
            _, command, _, response = record.partitions()
            measured = response[warmup:].ravel()
            if len(measured) < 2:
                raise ValueError("Comparison needs at least two validation samples after the largest lag.")
            rows, predictions = [], []
            for fit, model in zip((original, alternative), models):
                start = warmup - model.max_lag
                prediction = model.predict(X=command[start:], y=response[start:])[model.max_lag:].ravel()
                if len(prediction) != len(measured):
                    raise ValueError("The model did not predict over the shared validation interval.")
                predictions.append(prediction)
                rrse = root_relative_squared_error(measured, prediction) if np.ptp(measured) else np.nan
                estimator = type(model.estimator).__name__
                label = f"{self._fit_label(fit)} · {estimator} · lag {model.max_lag}"
                rows.append((label, model.n_terms, rrse))
            time = record.time[record.split + warmup:record.end]
            show_identification_comparison(time, measured, predictions, rows,
                                           partial(_save_fitted_model, alternative.model), parent)
        except Exception as error:
            QMessageBox.warning(parent, "Could not compare models", str(error))
        finally:
            QApplication.restoreOverrideCursor()

    def get_model_nidaq(self):
        self.identification_record = None
        # --- NIDAQ SAFETY LOCK ---
        if not self._check_nidaq_availability():
            return
        self._validate_identification_options()

        if self._default_ai_channels and self.channels == ['A0']:
            self.channels = ['ai0']
        if self._default_ao_channels and self.ao_channels == ['D9']:
            self.ao_channels = ['ao0']

        self._check_path()
        self.cycles = self._prbs_sample_count(self.ts)

        signal_finale = self._excitation(self.ts)
        
        self.title = f"PYDAQ - System Identification — Data Collection (NIDAQ)"
        self._orchestrate_acquisition(self._acquisition_worker_nidaq, (signal_finale,))

        self.acquired_model = None
        self.final_model = None
        self.theta = None
        self.n_terms = None

        self.identification_error = None

        if len(self.time_var) < 2 or not self.inp_read or not self.out_read:
            self.identification_error = self.ni_timing.error or "no data was collected"
            return
        
        if self.save:
            print("\n[PYDAQ] Saving data ...")
            # Saving time_var and data
            self._save_data(self.time_var, "time.dat")
            self._save_data(self.input_time, "input_time.dat")
            self.ni_timing.save(self.path, self.time_var, self.cycles)
            self._save_data(self.inp_read, "input.dat")
            self._save_data(self.out_read, "output.dat")
            if self.excitation_waveform is None:
                self._save_prbs_record(len(self.out_read))
            else:
                requested = self.excitation_waveform.values[:len(self.time_var)]
                self._save_excitation_record(self.time_var, requested, self.inp_read, self.out_read, self.ts)
            print("\n[PYDAQ] Data saved ...")

        # Plot at the end if requested
        if self.plot_mode == 'end' and len(self.time_var) > 0:
            self._start_updatable_plot(title_str=self.title)
            
            aligned_time = self.time_var
            aligned_out = self.out_read
            aligned_in = self.inp_read

            self._update_plot(
                aligned_time,
                aligned_out,
                y2_values=aligned_in,
                y2_times=self.input_time,
                y2_initial=self.ao_min if self.ni_timing.rate_hz is None else None,
                y1_label="Output",
                y2_label="Input"
            )
            self._show_final_plot()

        issue = self.ni_timing.analysis_issue(self.time_var, self.cycles)
        if issue:
            self.identification_error = issue
            warnings.warn(self.identification_error)
            return
        self._try_identify(self.inp_read, self.out_read)

    def _results_warning(self, recording_warning, yhat):
        """Join the recording and the free-run warnings, or None when there is nothing to say."""
        notes = [recording_warning]
        if not np.all(np.isfinite(yhat)):
            notes.append("The model diverges in the free-run simulation, so its metrics are not finite. "
                         "Review the lags, the degree and the excitation.")
        return "\n".join(n for n in notes if n) or None

    def _recording_warning(self, recorded):
        """Say when the session stopped before every requested sample was recorded."""
        expected = getattr(self, "cycles", None)
        # Arduino pairs inputs from the second frame, so one sample less is still complete.
        if expected and recorded < expected - 1:
            return f"Recording incomplete: {recorded} of {expected} samples. The model uses only what was recorded."
        return None

    def show_results(self, results):
        """Show the identified model on its own."""
        from pydaq.guis.realtime_plot import show_equation_window

        equation_texts, html_blocks = self._model_equation(results)
        for section in self._model_transfers().values():
            if "latex" in section:
                equation_texts.append(section["latex"])
                html_blocks.append(section["html"])
            html_blocks.append(section["note"])
        self._last_equation_texts = equation_texts
        return show_equation_window(equation_texts=equation_texts, html_blocks=html_blocks)

    def _identification_sampling(self, start, end):
        """Use the acquisition clock, or estimate the period from the fitted record."""
        arduino = getattr(self, "timing", None)
        if arduino is not None and arduino.valid and arduino.period is not None:
            return arduino.period * arduino.tick_us * 1e-6, "Arduino board timer"
        nidaq = getattr(self, "ni_timing", None)
        if nidaq is not None:
            if nidaq.rate_hz is not None:
                if np.isfinite(nidaq.rate_hz) and nidaq.rate_hz > 0:
                    return 1 / nidaq.rate_hz, "DAQmx sample clock"
            else:
                times = self.time_var[start:end]
                if len(times) >= 2 and nidaq.regular(times):
                    return float(np.median(np.diff(times))), "estimated from host timestamps"
        return None, ""

    def _model_transfers(self):
        model = self.acquired_model
        if isinstance(model.basis_function, Fourier) or model.basis_function.degree != 1:
            return {}
        try:
            b, a = arx_coefficients(model.final_model, model.theta)
        except ValueError as error:
            return {domain: {"note": str(error)} for domain in ("H(z)", "H(s)")}

        discrete = _transfer_formula("z", b, a)
        discrete["note"] = "Incremental transfer function"
        period, source = getattr(self, "_model_sampling", (None, ""))
        try:
            bs, a_s = inverse_bilinear(b, a, period)
        except ValueError as error:
            continuous = {"note": str(error)}
        else:
            continuous = _transfer_formula("s", bs, a_s)
            continuous["note"] = f"Bilinear equivalent (Tustin) · Tₛ = {period} s ({source})"
            if len(bs) > len(a_s):
                continuous["note"] += " · Improper transfer function"
        return {"H(z)": discrete, "H(s)": continuous}

    @staticmethod
    def _fourier_results(model, rows):
        basis = model.basis_function
        width = 2 * basis.n + int(basis.ensemble)
        count, remainder = divmod(len(model.regressor_code), width)
        selected = model.pivv[:model.n_terms]
        if remainder or len(selected) != len(rows) or any(index < 0 or index >= count * width for index in selected):
            raise ValueError("SysIdentPy returned an inconsistent Fourier regressor map.")

        display_rows, html_blocks = [], []
        equations = ["Mathematical Model"]
        offset = count if basis.ensemble else 0
        period = f"{basis.p:.12g}"
        for index, (column, (regressor, coefficient, err)) in enumerate(zip(selected, rows)):
            text = regressor.strip()
            latex = re.sub(r"([xy]1?)\(([^)]+)\)", r"\1_{\2}", text).replace("x1", "x")
            html = _term_to_html(latex)
            if column >= offset:
                harmonic, phase = divmod((column - offset) % (2 * basis.n), 2)
                function = ("cos", "sin")[phase]
                scale = f"2π × {harmonic + 1}"
                text = f"{function}({scale} × {text} / {period})"
                latex = rf"\{function}\left(\frac{{2\pi\,{harmonic + 1}}}{{{period}}}\,{latex}\right)"
                html = f"{function}({scale} × {html} / {period})"
            value = float(coefficient)
            prefix = "y_k = " if index == 0 else "+ " if value >= 0 else ""
            equations.append("$" + rf"{prefix}{value:.8g}\,{latex}" + "$")
            html_blocks.append(f"{_term_to_html(prefix)}{value:.8g} × {html}")
            display_rows.append([text, coefficient, err])
        return display_rows, equations, html_blocks

    def _model_equation(self, results):
        """Return the fitted difference equation as LaTeX lines and HTML blocks."""
        r = np.array(results[1:], dtype="U50")
        model_string = "y_k = "
        line_control = 0
        string_list = []

        for ind in range(r.shape[0]):
            if r[ind, 0] == "1":
                model_string += f"{float(r[ind,1]):.4f}"
            else:
                model_string += f"{float(r[ind,1]):.4f}*{r[ind,0]}"

            if ind < r.shape[0] - 1:
                if float(r[ind + 1, 1]) >= 0:
                    model_string += "+"
            line_control += 1
            if line_control % 2 == 0:
                string_list.append(model_string)
                model_string = ""
        if line_control % 2 != 0:
            string_list.append(model_string)

        for cont, i in enumerate(string_list):
            string_list[cont] = i.replace("(", "_{")
            string_list[cont] = string_list[cont].replace(")", "}")
            string_list[cont] = string_list[cont].replace("*", " ")
            string_list[cont] = string_list[cont].replace("x1", "x")

        equation_texts = ["Mathematical Model", *(rf"${line}$" for line in string_list)]
        return equation_texts, [_term_to_html(line) for line in string_list]
