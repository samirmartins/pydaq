import re
import sys
import time
import warnings
from contextlib import contextmanager
from copy import copy
from functools import partial
from math import floor
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import serial
import serial.tools.list_ports
import sysidentpy.metrics as metrics
from sysidentpy.basis_function import Fourier
from sysidentpy.metrics import root_relative_squared_error
from sysidentpy.model_structure_selection import FROLS
from sysidentpy.parameter_estimation import LeastSquares, estimators
from sysidentpy.residues.residues_correlation import (
    compute_cross_correlation,
    compute_residues_autocorrelation,
)
from sysidentpy.utils.display_results import results
from sysidentpy.utils.save_load import save_model

from pydaq.utils.arduino_blocks import adc_scan_floor, excited_blocks, profiled_stream_command
from pydaq.utils.arduino_protocol import (
    BAUD_RATE_V2,
    OutputSchedule,
    encode_stop,
    min_stream_period_us,
    set_read_timeout,
)
from pydaq.utils.arx_transfer import arx_coefficients, inverse_bilinear
from pydaq.utils.base import (
    FIRMWARE_MISSING,
    Base,
    get_default_desktop_path,
    nidaqmx,
    save_timing_json,
)
from pydaq.utils.excitation import (
    EXCITATION_HEADER,
    excitation_metadata,
    excitation_split,
    generate_excitation,
    prepare_excitation,
    save_excitation_record,
    staged_recording,
)
from pydaq.utils.identification import (
    BASES,
    INFORMATION_CRITERIA,
    NO_ERR,
    ORDER_SELECTION_METHODS,
    SELECTION_METHODS,
    UNIVARIATE_SYMBOLS,
    IdentificationFit,
    IdentificationRecord,
    aols_keywords,
    basis_keywords,
    criterion_keywords,
    criterion_sample_issue,
    estimator_keywords,
    fourier_keywords,
    method_compatibility_issue,
    method_keywords,
    multiobjective_version_issue,
    physical_memory_bytes,
    regressor_count,
)
from pydaq.utils.live_identification import LiveExcitation
from pydaq.utils.nidaq_engine import (
    SingleSampleIO,
    configure_ai_continuous,
    configure_ao_continuous,
    configure_ao_finite,
    read_ai_chunk,
    release_ao,
)
from pydaq.utils.nidaq_timing import NITiming
from pydaq.utils.prbs_design import PRBSSelection, design_prbs, identification_reserve, prbs_record
from pydaq.utils.prbs_step import SettledStep, estimate_step
from pydaq.utils.signals import prbs_period_samples
from pydaq.utils.static_identification import StaticSweep
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer
from pydaq.utils.timing import compute_chunk_size, precise_sleep_until, sample_count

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
    b_exact, a_exact = (
        polynomial(numerator, full_precision=True),
        polynomial(denominator, full_precision=True),
    )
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
                formatted_item = f"{int_part.rjust(int_width)}.{dec_part.ljust(dec_width)}"
            else:
                formatted_item = item.rjust(int_width + dec_width + 1)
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
    figsize: tuple[int, int] = (14, 8),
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


class SystemIdentification(Base):
    def __init__(
        self,
        device="Dev1",
        ao_channels=None,
        ai_channels=None,
        terminal="Diff",
        com="COM1",
        ts=0.05,
        var_tb=1,
        ao_min=0,
        ao_max=5,
        session_duration=15.0,
        save=True,
        plot_mode="no",
        degree=2,
        start_save_time=0,
        out_lag=2,
        inp_lag=2,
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
        apress_lambda=1.0,
        selection_method="frols",
        method_options=None,
        merr_static_curve="",
        aols_terms=3,
        aols_group_size=1,
        aols_threshold=1e-9,
        basis="polynomial",
        basis_options=None,
        fourier_harmonics=1,
        fourier_period=2 * np.pi,
        fourier_ensemble=True,
        automatic_prbs=False,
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
            self.channels = ["A0"] if device == "Arduino" else ["ai0"]
        else:
            self.channels = ai_channels

        self._default_ao_channels = ao_channels is None
        if ao_channels is None:
            self.ao_channels = ["D9"] if device == "Arduino" else ["ao0"]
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
        self.apress_lambda = apress_lambda
        self.selection_method = selection_method
        self.method_options = dict(method_options or {})
        self.merr_static_curve = merr_static_curve
        self._merr_frozen_curve = None
        self.aols_terms = aols_terms
        self.aols_group_size = aols_group_size
        self.aols_threshold = aols_threshold
        self.basis = basis
        self.basis_options = dict(basis_options or {})
        self.fourier_harmonics = fourier_harmonics
        self.fourier_period = fourier_period
        self.fourier_ensemble = fourier_ensemble
        self._named_estimator = None
        self.ext_lsq = ext_lsq
        self.prbs_bits = prbs_bits
        self.prbs_design = None
        self.automatic_prbs = automatic_prbs
        self.show_step_progress = False
        self._prbs_allow_partial = False
        self._prbs_progress_dialog = None
        self.offline_search = False
        self.pareto_setup = None
        self.pareto_result = None
        self._offline_seen = False
        self._offline_source = None
        self.offline_search_result = None
        self._step_probe = None
        self._applied_step_time = None
        self._step_plateau = None
        self.excitation_kind = "prbs"
        self.excitation_parameters = {}
        self.excitation_waveform = None
        self.prbs_seed = prbs_seed
        self.perc_value = perc_value

        self.acquired_model = None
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
        self.ard_vpb = (self.ard_ai_max - self.ard_ai_min) / ((2**self.arduino_ai_bits) - 1)

        # Number of necessary cycles
        self.cycles = None

    def _setup_arduino_acquisition_stream(
        self, pin_num, idx, signal_to_send, sent_data_bytes, live, sweep, probe
    ):
        """Open Arduino serial, verify firmware, negotiate timing, and start the stream."""
        self._open_serial()
        if not self._verify_arduino_firmware():
            self.ser.close()
            self.identification_error = FIRMWARE_MISSING
            warnings.warn(FIRMWARE_MISSING, stacklevel=2)
            return None

        fs = 1.0 / self.ts
        period_us = round(self.ts * 1e6)
        if live:
            duty_arr = signal_to_send.duty
        else:
            duty_arr = np.asarray(sent_data_bytes, dtype=int)[: self.cycles]
        pwm = bool(np.any((duty_arr != 0) & (duty_arr != 255)))
        if probe is not None:
            pwm |= self.ao_max not in (0, 5)
        parser = self._board_time(
            self.channels[:1],
            period_us,
            pwm=pwm,
            vref=self.ard_ai_max - self.ard_ai_min,
            adc_max=(2**self.arduino_ai_bits) - 1,
        )

        baud = getattr(parser, "baud", BAUD_RATE_V2)
        blocks = excited_blocks(self.ser, self.timing, [pin_num], self.adc_profile, pwm=pwm)
        minimum_us = min_stream_period_us(1, "prbs", parser.board, baud=baud)
        if not blocks and self.timing.period < round(minimum_us / self.timing.tick_us):
            transport = "native USB CDC" if baud is None else f"{baud} baud"
            raise ValueError(
                f"[PYDAQ] ts = {self.ts:g} s is too short for Arduino PRBS using {transport}: "
                f"use ts >= {minimum_us * 1e-6:g} s (at most {1e6 / minimum_us:.2f} Hz)."
                + getattr(self.timing, "pwm_hint", "")
            )
        if probe is None and sweep is None and self.automatic_prbs:
            self._check_design_clock(self.timing.period * self.timing.tick_us / 1e6)
        command = (
            None
            if blocks
            else profiled_stream_command(self.ser, self.timing, [idx], self.adc_profile)
        )
        parser = self.timing.parser
        self.ser.reset_input_buffer()

        live_changes = None
        schedule = None
        if sweep is not None:
            transitions = u_arr = sweep
            schedule = OutputSchedule(((0, sweep.schedule(0, pin_num)),))
        elif live:
            signal_to_send.period = self.timing.period * self.timing.tick_us / 1e6
            set_read_timeout(self.ser, max(0.10, 2 * self.ts))
            transitions = u_arr = signal_to_send
            live_changes = u_arr.scheduled_changes(pin_num)
            schedule = OutputSchedule(())
        else:
            u_arr = np.asarray(signal_to_send, dtype=np.float64)
            changes = np.flatnonzero(np.diff(duty_arr, prepend=-1)).tolist()
            transitions = set(changes)
            if not blocks:
                schedule = OutputSchedule((k, {pin_num: int(duty_arr[k])}) for k in changes)

        def enqueue(next_sample):
            if live and sweep is None:
                schedule.replenish(live_changes)
            # Keep whole commands below the AVR RX buffer size, leaving
            # time for the ADC scan and USB bridge between bursts.
            batch = bytearray()
            for line in schedule.next_commands(next_sample).splitlines(keepends=True):
                if batch and len(batch) + len(line) > 48:
                    self.ser.write(bytes(batch))
                    time.sleep(0.002)
                    batch.clear()
                batch.extend(line)
            if batch:
                self.ser.write(bytes(batch))

        if blocks:
            if sweep is not None or probe is not None:
                blocks.start(self.ser, duty_arr[0], 0, 0)
            else:
                blocks.start(self.ser, 0, 0, 0xFFFFFFFF if live else len(duty_arr), duties=duty_arr)
        else:
            enqueue(0)
            self.ser.write(command)

        return fs, parser, blocks, u_arr, transitions, schedule, enqueue

    def _read_arduino_stream_frames(self, blocks, parser, fs, live, num_cycles_performed):
        if blocks:
            return blocks.read(self.ser)
        remaining = 256 if live else self.cycles - num_cycles_performed
        chunk_target = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
        waiting = getattr(self.ser, "in_waiting", 0) or 0
        frame_len = parser.size
        want_bytes = min(remaining * frame_len, max(chunk_target * frame_len, waiting))
        return parser.feed(self.ser.read(want_bytes))

    def _advance_arduino_step_probe(
        self,
        probe,
        step_index,
        buffer,
        frames,
        num_cycles_performed,
        u_arr,
        transitions,
        blocks,
        schedule,
        pin_num,
    ):
        if not self.timing.valid or self.timing.overruns:
            raise ValueError(
                "Arduino timing or applied output could not be confirmed during the step."
            )
        if step_index is None:
            start = max(self.timing.first_pair, buffer.count - 3 * probe.window)
            _, tail = buffer.snapshot(slice(start, None))
            if probe.baseline_ready(tail["out"]):
                period = self.timing.period * self.timing.tick_us / 1e6
                step_index = num_cycles_performed + max(2, int(np.ceil(0.06 / period)))
                if step_index >= self.cycles:
                    return step_index, True
                self.title = "Automatic PRBS — Applying step"
                transitions.add(step_index)
                u_arr[step_index:] = self.ao_max
                duty = int(self.ao_max / 5 * 255)
                if blocks:
                    blocks.edge(self.ser, step_index, duty)
                else:
                    schedule.append(step_index, {pin_num: duty})
        elif num_cycles_performed > step_index + 3 * probe.window:
            if not (self.timing.events and self.timing.events[-1][0] == step_index):
                raise ValueError("Arduino did not confirm the scheduled step.")
            self.title = "Automatic PRBS — Verifying steady state"
            if (num_cycles_performed - step_index) % probe.window < len(frames):
                t, data = buffer.snapshot(slice(self.timing.first_pair, None))
                command, _ = self.timing.pairs(buffer.count)
                self._step_plateau = probe.plateau_start(t, command, data["out"])
                self._applied_step_time = self.timing.events[-1][1] / 1e6
                if self._step_plateau is not None:
                    return step_index, True
        return step_index, False

    def _finalize_arduino_acquisition(
        self, pin_num, live, probe, stop_event, buffer, st_worker, num_cycles_performed
    ):
        if self.timing:
            self.timing.complete = (
                stop_event.is_set() if live else buffer.count == self.cycles
            ) or (probe is not None and self._step_plateau is not None)
        if hasattr(self, "ser") and self.ser.is_open:
            try:
                self.ser.write(encode_stop())
                stop_msg = f"{pin_num}:0\n"
                self.ser.write(stop_msg.encode())
            except Exception as exc:
                reason = f"Could not confirm safe Arduino output: {exc}"
                self.identification_error = " ".join(
                    filter(None, (self.identification_error, reason))
                )
                warnings.warn(self.identification_error, stacklevel=2)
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

    def _acquisition_worker_arduino(self, buffer, stop_event, signal_to_send, sent_data_bytes):
        """Worker to send PRBS signal and acquire hardware-timed binary data with PYDAQ3."""
        st_worker = None
        num_cycles_performed = 0
        warned_checksum = False
        pin_num = self.ao_channels[0].replace("D", "")
        idx = int(self.channels[0].replace("A", ""))
        probe = self._step_probe
        step_index = None
        sweep = signal_to_send if isinstance(signal_to_send, StaticSweep) else None
        live = isinstance(signal_to_send, LiveExcitation) or sweep is not None
        previous_sample = None

        try:
            setup = self._setup_arduino_acquisition_stream(
                pin_num, idx, signal_to_send, sent_data_bytes, live, sweep, probe
            )
            if setup is None:
                return
            fs, parser, blocks, u_arr, transitions, schedule, enqueue = setup

            st_worker = time.perf_counter()
            empty_reads = 0

            while live or num_cycles_performed < self.cycles:
                if stop_event.is_set() or not self.acquisition_running:
                    break

                frames = self._read_arduino_stream_frames(
                    blocks, parser, fs, live, num_cycles_performed
                )
                if parser.checksum_errors > 0 and not warned_checksum:
                    warned_checksum = True
                    warnings.warn(
                        "[PYDAQ] Data parsing error: Corrupted binary frame received from Arduino (checksum mismatch).",
                        stacklevel=2,
                    )

                if not frames:
                    empty_reads += 1
                    if empty_reads >= 5:
                        parser.timeouts += 1
                        self.identification_error = (
                            "Timeout waiting for binary data frames from Arduino."
                        )
                        warnings.warn(f"[PYDAQ] {self.identification_error}", stacklevel=2)
                        break
                    continue
                empty_reads = 0

                last = frames[-1][0]
                if not live:
                    frames = [f for f in frames if f[0] < self.cycles]
                out_chunk = np.array([f[1][idx] for f in frames], dtype=np.float64)
                timestamps = self.timing.excitation(frames, u_arr, transitions)
                if live:
                    if not self.timing.valid or self.timing.overruns:
                        raise ValueError(
                            "Arduino lost timing or output confirmation during live identification."
                        )
                    num_cycles_performed = last + 1
                    if sweep is None:
                        previous_sample = self._store_live_arduino_chunk(
                            buffer, timestamps, out_chunk, previous_sample
                        )
                    else:
                        self._observe_static_arduino_chunk(sweep, buffer, timestamps, out_chunk)
                        if stop_event.is_set() or sweep.done:
                            stop_event.set()
                            break
                        if sweep.ready:
                            sweep.advance()
                            period = self.timing.period * self.timing.tick_us / 1e6
                            activation = num_cycles_performed + max(2, int(np.ceil(0.06 / period)))
                            change = sweep.schedule(activation, pin_num)
                            if blocks:
                                blocks.edge(self.ser, activation, change[pin_num])
                            else:
                                schedule.append(activation, change)
                else:
                    samples = np.array([f[0] for f in frames], dtype=int)
                    # The requested level for scan k was scheduled after scan k-1,
                    # even if quantization left the physical duty unchanged.
                    requested = (
                        u_arr[np.maximum(samples - 1, 0)]
                        if self.excitation_waveform is not None
                        else u_arr[samples]
                    )
                    buffer.append_chunk(timestamps, {"inp": requested, "out": out_chunk})
                    num_cycles_performed = min(last + 1, self.cycles)
                if probe is not None:
                    step_index, done = self._advance_arduino_step_probe(
                        probe,
                        step_index,
                        buffer,
                        frames,
                        num_cycles_performed,
                        u_arr,
                        transitions,
                        blocks,
                        schedule,
                        pin_num,
                    )
                    if done:
                        break
                if not blocks:
                    enqueue(num_cycles_performed)
                self._pace_chunks(st_worker, num_cycles_performed, stop_event)
            self._warn_stream_problems(parser)
        except serial.SerialException as e:
            self.identification_error = f"Serial communication failed on {self.com_port}: {e}"
            warnings.warn(f"[PYDAQ] {self.identification_error}", stacklevel=2)
        finally:
            self._finalize_arduino_acquisition(
                pin_num, live, probe, stop_event, buffer, st_worker, num_cycles_performed
            )

    def _store_live_arduino_chunk(self, buffer, times, response, previous):
        clock = self.timing
        command, _ = clock.pairs(len(times))
        times, response = times[clock.first_pair :], response[clock.first_pair :]
        clock.discard_history()
        if not len(times):
            return previous
        last = times[-1], response[-1]
        if previous is None:
            command = command[1:]
        else:
            times = np.r_[previous[0], times]
            response = np.r_[previous[1], response]
        buffer.append_chunk(times[:-1], {"inp": command, "out": response[:-1]})
        return last

    def _observe_static_arduino_chunk(self, sweep, buffer, times, response):
        clock = self.timing
        command, stamps = clock.pairs(len(times))
        times, response = times[clock.first_pair :], response[clock.first_pair :]
        clock.discard_history()
        buffer.append_chunk(times, {"inp": command, "out": response}, write_times=stamps)
        for stamp, voltage, measured in zip(times, command, response):
            sweep.observe(stamp, voltage, measured)

    def _static_worker_nidaq(self, buffer, stop_event, sweep):
        device = f"{self.device}/{self.ao_channels[0]}"
        low, high = sweep.settings.low, sweep.settings.high
        # Allow the existing safe-release path to return to zero outside the sweep range.
        low, high = min(0.0, low), max(0.0, high)
        clock = self.ni_timing = NITiming(self.device, sweep.period, self.channels[:1])
        task_ao = nidaqmx.Task()
        try:
            with nidaqmx.Task() as task_ai:
                task_ao.ao_channels.add_ao_voltage_chan(device, min_val=low, max_val=high)
                task_ai.ai_channels.add_ai_voltage_chan(
                    f"{self.device}/{self.channels[0]}", terminal_config=self.terminal
                )
                io = SingleSampleIO(task_ai, 1, task_ao, clock=clock)
                origin = time.perf_counter()
                previous_read = previous_write = voltage = None
                scans = 0
                if not io.hardware and sweep.period < 0.001:
                    raise ValueError(
                        "Use a period of at least 1 ms for software-timed NI-DAQ static acquisition."
                    )
                while not stop_event.is_set():
                    response = float(io.read()[0])
                    if stop_event.is_set():
                        break
                    if previous_read is not None:
                        if not previous_read <= previous_write < io.read_time or (
                            abs(io.read_time - previous_read - sweep.period)
                            > max(16e-6, 0.1 * sweep.period)
                        ):
                            raise ValueError(
                                "NI-DAQ static input and output clocks became irregular."
                            )
                        buffer.append_sample(
                            io.read_time,
                            {"inp": voltage, "out": response},
                            write_time=previous_write,
                        )
                        sweep.observe(io.read_time, voltage, response)
                        if stop_event.is_set() or sweep.done:
                            stop_event.set()
                            break
                        if sweep.ready:
                            sweep.advance()
                    voltage = float(sweep.current)
                    io.write(voltage)
                    previous_read, previous_write = io.read_time, io.write_time
                    scans += 1
                    if not io.hardware:
                        deadline = origin + scans * sweep.period
                        if time.perf_counter() >= deadline:
                            raise ValueError("NI-DAQ missed a static acquisition deadline.")
                        precise_sleep_until(deadline, stop_event=stop_event)
        finally:
            if not release_ao(task_ao, [device], low, high):
                self.identification_error = (
                    "Could not confirm safe NI-DAQ output after the static sweep."
                )

    @contextmanager
    def _identification_pair(self, clock, values, *, live):
        """Fall back only before any waveform has been written or started."""
        channel = f"{self.device}/{self.ao_channels[0]}"
        rate = 1 / clock.requested_s
        configure = configure_ao_continuous if live else configure_ao_finite
        for hardware in (True, False):
            ao = nidaqmx.Task()
            retry = False
            try:
                with nidaqmx.Task() as ai:
                    ao.ao_channels.add_ao_voltage_chan(
                        channel, min_val=self.ao_min, max_val=self.ao_max
                    )
                    ai.ai_channels.add_ai_voltage_chan(
                        f"{self.device}/{self.channels[0]}", terminal_config=self.terminal
                    )
                    if not hardware:
                        if clock.requested_s < 0.001:
                            raise ValueError(
                                "Use a sample period of at least 1 ms for software-timed NI-DAQ output."
                            )
                        if self.automatic_prbs:
                            self._check_design_clock(clock.requested_s)
                        clock.output_source = "host write completion"
                        yield ai, ao, None
                        return
                    if not configure(
                        ao, rate, len(values), f"/{self.device}/ai/SampleClock", strict=True
                    ):
                        clock.fallback_reason = "Output sample clock unavailable"
                    elif not configure_ai_continuous(ai, rate, strict=True):
                        clock.fallback_reason = (
                            "Cannot synchronize "
                            + ("live " if live else "")
                            + "input and output clocks"
                        )
                    else:
                        if self.automatic_prbs:
                            self._check_design_clock(1 / ai.timing.samp_clk_rate)
                        actual = clock.start_pair(ai, ao, values, require_trigger=True, strict=True)
                        if actual is not None:
                            yield ai, ao, actual
                            return
                        clock.fallback_reason = "Output start trigger unavailable"
                    retry = True
            finally:
                if retry:
                    ao.close()
                elif not release_ao(ao, [channel], self.ao_min, self.ao_max):
                    reason = "Could not confirm safe NI-DAQ output after identification."
                    clock.error = " ".join(filter(None, (clock.error, reason)))
                    if live:
                        self.identification_error = clock.error

    def _live_worker_nidaq(self, buffer, stop_event, excitation):
        clock = self.ni_timing = NITiming(self.device, excitation.period, self.channels[:1])
        with self._identification_pair(clock, excitation.values, live=True) as (
            task_ai,
            task_ao,
            rate,
        ):
            if rate is None:
                self._live_nidaq_software(task_ai, task_ao, buffer, stop_event, excitation, clock)
                return
            excitation.period = 1 / rate
            origin = time.perf_counter()
            while not stop_event.is_set():
                n = compute_chunk_size(rate, chunk_s=0.03)
                chunk = read_ai_chunk(task_ai, n, 1, timeout=n / rate + 0.25)
                start = clock.position
                stamps = clock.paired_scans(task_ai, chunk.shape[1])
                commands = excitation[np.arange(start, clock.position)]
                buffer.append_chunk(stamps, {"inp": commands, "out": chunk[0]})
                self._pace_chunks(origin, clock.position, stop_event, rate=rate)
                if clock.host_overruns:
                    raise RuntimeError("NI-DAQ missed a live sampling deadline.")

    def _live_nidaq_software(self, ai, ao, buffer, stop_event, excitation, clock):
        ao.write(float(excitation[0]))
        start = time.perf_counter()
        previous_read, previous_write = None, None
        while not stop_event.is_set():
            value = ai.read()
            received = time.perf_counter()
            if previous_read is not None and (
                previous_write >= received
                or abs(received - previous_read - excitation.period) > 0.1 * excitation.period
            ):
                clock.paired = False
                raise ValueError(
                    "NI-DAQ live input and output timing became irregular. Increase the sample period."
                )
            previous_read = received
            command = float(excitation[clock.position])
            ao.write(command)
            previous_write = time.perf_counter()
            clock.position += 1
            deadline = start + clock.position * excitation.period
            if previous_write >= deadline:
                clock.host_overruns += 1
                raise RuntimeError(
                    "NI-DAQ missed a live sampling deadline. Increase the sample period."
                )
            buffer.append_sample(received - start, {"inp": command, "out": value})
            precise_sleep_until(deadline, stop_event=stop_event)

    def _step_worker_nidaq(self, buffer, stop_event):
        probe = self._step_probe
        low, high = self.ao_min, self.ao_max
        ao = f"{self.device}/{self.ao_channels[0]}"
        self.input_time = []
        clock = self.ni_timing = NITiming(self.device, self.ts, self.channels[:1])
        task_ao = nidaqmx.Task()
        try:
            with nidaqmx.Task() as task_ai:
                task_ao.ao_channels.add_ao_voltage_chan(ao, min_val=low, max_val=high)
                task_ai.ai_channels.add_ai_voltage_chan(
                    f"{self.device}/{self.channels[0]}",
                    terminal_config=self.terminal,
                )
                io = SingleSampleIO(
                    task_ai, 1, task_ao, clock=clock, safe_output=min(max(0.0, low), high)
                )
                start = time.perf_counter()
                voltage = low
                previous_write = 0.0
                raised = None
                for k in range(self.cycles):
                    if stop_event.is_set():
                        break
                    value = float(io.read()[0])
                    self.input_time.append(previous_write)
                    buffer.append_sample(io.read_time, {"inp": voltage, "out": value})
                    if raised is None:
                        _, tail = buffer.snapshot(slice(max(1, k + 1 - 3 * probe.window), None))
                        if probe.baseline_ready(tail["out"]):
                            voltage = high
                            raised = k
                            self.title = "Automatic PRBS — Applying step"
                    elif k - raised >= 3 * probe.window and (k - raised) % probe.window == 0:
                        self.title = "Automatic PRBS — Verifying steady state"
                        t, data = buffer.snapshot()
                        self._step_plateau = probe.plateau_start(t, data["inp"], data["out"])
                        if self._step_plateau is not None:
                            break
                    io.write(voltage)
                    previous_write = io.write_time
                    if raised == k:
                        self._applied_step_time = previous_write
                    if not io.hardware:
                        deadline = start + (k + 1) * self.ts
                        if time.perf_counter() > deadline:
                            raise ValueError(
                                "NI-DAQ missed a step sampling deadline; increase the sample period."
                            )
                        precise_sleep_until(deadline, stop_event=stop_event)
        finally:
            if not release_ao(task_ao, [ao], low, high):
                self.identification_error = "Could not confirm safe NI-DAQ output after the step."

    def _acquisition_worker_nidaq(self, buffer, stop_event, signal_to_send):
        """Send PRBS and acquire paired samples using a shared or host clock."""
        st_worker = None
        num_cycles_performed = 0

        self.input_time = []
        self.ni_timing = NITiming(self.device, self.ts, self.channels)
        clock = self.ni_timing
        try:
            u_arr = np.asarray(signal_to_send, dtype=np.float64).ravel()[: self.cycles]
            with self._identification_pair(clock, u_arr, live=False) as (task_ai, task_ao, fs):
                if fs is not None:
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
                            warnings.warn(
                                "[PYDAQ] Host missed a sampling deadline. Check the recorded intervals.",
                                stacklevel=2,
                            )
                        else:
                            precise_sleep_until(target, stop_event=stop_event)
                    clock.check_host_pairing(buffer.snapshot()[0], self.input_time)
        except Exception as err:
            clock.error = str(err)
            warnings.warn(
                f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}", stacklevel=2
            )
        finally:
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
                print(
                    "\n[PYDAQ] Thread finished before acquisition started (Configuration blocked)."
                )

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

        is_arduino = worker_target == self._acquisition_worker_arduino
        progress_dialog = self._prbs_progress_dialog
        if progress_dialog is None and self.plot_mode == "realtime":
            self._start_updatable_plot(title_str=self.title, show_pwm_axis=is_arduino)
            self._connect_plot_close(self._on_plot_close)

        self.timing = None
        self.ni_timing = None

        def _on_plot(t_arr, d_map):
            initial = None
            if is_arduino:
                if t_arr.size <= self.timing.first_pair:
                    return
                aligned_time = t_arr[self.timing.first_pair :]
                aligned_out = d_map["out"][self.timing.first_pair :]
                aligned_in, input_times = self.timing.pairs(len(t_arr))
            else:
                aligned_time = t_arr
                aligned_out = d_map["out"]
                aligned_in = d_map["inp"]
                input_times = self.input_time[: len(t_arr)]
                if self.ni_timing.rate_hz is None:
                    initial = self.ao_min
            if progress_dialog is not None:
                progress_dialog.update_step(
                    aligned_time,
                    aligned_in,
                    aligned_out,
                    inp_times=input_times,
                    initial=initial,
                )
                if progress_dialog.cancelled:
                    self._on_plot_close(None)
                return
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
            if progress_dialog is not None:
                from PySide6.QtWidgets import QApplication

                QApplication.processEvents()
                if progress_dialog.cancelled:
                    self._on_plot_close(None)
            elif self.fig is not None:
                self.fig.process_events()

        live_ui = progress_dialog is not None or self.plot_mode == "realtime"
        session = AcquisitionSession(
            worker_fn=lambda buf, stop_ev: worker_target(buf, stop_ev, *worker_args),
            plot_mode="realtime" if live_ui else self.plot_mode,
            on_plot=_on_plot if live_ui else None,
            process_events=_pump_events if live_ui else None,
            plot_interval_s=max(min(self.ts * 0.9, 0.1), 0.033),
        )
        self._session = session
        try:
            session.run(buffer)
        finally:
            self._session = None
            self.acquisition_running = False

        if (is_arduino or self._step_probe is not None) and session.worker_error is not None:
            reason = str(session.worker_error) or type(session.worker_error).__name__
            self.identification_error = " ".join(filter(None, (self.identification_error, reason)))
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

    def _check_design_clock(self, period):
        if not self.prbs_design or abs(period / self.prbs_design.sample_period - 1) > 0.001:
            raise ValueError(
                "The acquisition clock changed after the step. Rerun automatic PRBS design."
            )

    def _live_excitation(self, board):
        arduino = board == "arduino"
        period = round(self.ts * 1e6) / 1e6 if arduino else self.ts
        if not np.isfinite(period) or period <= 0:
            raise ValueError("Select a finite positive period for live identification.")
        if arduino:
            shortest = adc_scan_floor(self.adc_profile, 1) * 1e-6
            if not shortest <= period < 2**30 / 1e6:
                raise ValueError(
                    f"Use an Arduino sampling period of at least {shortest:g} s within the timer range."
                )
        if self.excitation_kind == "prbs":
            if self.prbs_bits <= 1 or self.var_tb <= 0:
                raise ValueError("Use at least 2 PRBS register bits and a positive hold.")
            period = self.prbs_design.sample_period if self.prbs_design is not None else period
            parameters = dict(
                bits=self.prbs_bits,
                seed=self.prbs_seed,
                samples_per_bit=self.var_tb,
                low=self.ao_min,
                high=self.ao_max,
            )
            duration = prbs_period_samples(self.prbs_bits, self.var_tb) * period
        else:
            parameters, duration = self.excitation_parameters, self.session_duration
        if duration / period > 1_000_000 + 1e-6:
            raise ValueError(
                "The live excitation block exceeds the one-million-sample planning limit."
            )
        bounds = (0, 5) if arduino else (self.ao_min, self.ao_max)
        wave = prepare_excitation(
            self.excitation_kind,
            period,
            duration,
            parameters,
            bounds,
            pwm="floor" if arduino else None,
        )
        length = wave.block_samples or len(wave.values)
        return LiveExcitation(
            wave.values[:length],
            period,
            wave.block_samples,
            arduino=arduino,
            effective=wave.effective,
        )

    def _live_worker_backend(self, buffer, stop_event, excitation):
        self._stream_backend(buffer, stop_event, excitation, static=False)

    def _static_worker_backend(self, buffer, stop_event, sweep):
        self._stream_backend(buffer, stop_event, sweep, static=True)

    def _stream_backend(self, buffer, stop_event, signal, *, static):
        from .backends.runner import BackendSessionContext, _pace_next, validate_waveform

        backend, inputs, outputs, interlock = self._industrial_io
        if not static:
            validate_waveform(signal.values, outputs)
        with BackendSessionContext(
            backend, inputs, outputs, ts=signal.period, interlock=interlock
        ) as ctx:
            self.industrial_timing = ctx.timing
            start = time.perf_counter()
            k = 0
            command = None
            stamp = None
            while not stop_event.is_set():
                reading, hold = ctx.read_step()
                if stop_event.is_set():
                    break
                if hold or (k > 4 and ctx.timing.stale_ratio > 0.25):
                    raise ValueError("Unreliable industrial measurement. Increase sample period.")
                t = time.perf_counter() - start
                y = reading.values[inputs[0].name]
                if static and command is not None:
                    buffer.append_sample(t, {"inp": command, "out": y}, write_time=stamp)
                    signal.observe(t, command, y)
                    if signal.done:
                        break
                    if signal.ready:
                        signal.advance()
                level = signal.current if static else signal[k]
                if static:
                    validate_waveform([level], outputs)
                ctx.write_step({outputs[0].name: float(level)}, dt_s=signal.period)
                stamp = time.perf_counter() - start
                command = ctx.guard.last_values[outputs[0].name]
                if not static:
                    buffer.append_sample(t, {"inp": command, "out": y}, write_time=stamp)
                _pace_next(start, k, signal.period, stop_event, ctx.timing)
                k += 1

    def _run_live_acquisition(self, board, excitation, history, update):
        """Run a continuous session, keeping Qt and model fitting out of its worker."""
        self.timing = self.ni_timing = None
        self.identification_error = None
        self.acquisition_running = True
        if board in ("opcua", "modbus", "industrial"):
            worker_fn = (
                self._static_worker_backend
                if isinstance(excitation, StaticSweep)
                else self._live_worker_backend
            )

            def worker(buf, stop):
                return worker_fn(buf, stop, excitation)
        elif board == "arduino":

            def worker(buf, stop):
                return self._acquisition_worker_arduino(buf, stop, excitation, None)
        elif isinstance(excitation, StaticSweep):

            def worker(buf, stop):
                return self._static_worker_nidaq(buf, stop, excitation)
        else:

            def worker(buf, stop):
                return self._live_worker_nidaq(buf, stop, excitation)

        session = AcquisitionSession(
            worker, plot_mode="realtime", process_events=lambda: update(session)
        )
        self._session = session
        try:
            session.run(history)
            if session.worker_error and not self.identification_error:
                self.identification_error = (
                    str(session.worker_error) or type(session.worker_error).__name__
                )
        finally:
            self._session = None
            self.acquisition_running = False

    def _probe_step_settling_time(self, period, *, arduino, low, high):
        """Measure the plant settling time with the automatic-PRBS step probe, leaving no design behind."""
        keys = (
            "excitation_kind",
            "prbs_seed",
            "show_step_progress",
            "save",
            "ao_min",
            "ao_max",
            "cycles",
            "prbs_selection",
            "prbs_design",
            "identification_error",
        )
        saved = {key: getattr(self, key, None) for key in keys}
        progress = None
        try:
            self.excitation_kind = "prbs"
            self.prbs_seed = 1 if self.prbs_seed is None else self.prbs_seed
            self.show_step_progress, self.save = False, False
            self.ao_min, self.ao_max = float(low), float(high)
            from .guis.prbs_designer import AutoPRBSProgressDialog
            from .utils.static_identification import identification_units

            units = identification_units(self)
            progress = AutoPRBSProgressDialog(
                show_pwm_axis=arduino,
                **(
                    {"input_unit": units[0], "output_unit": units[1]}
                    if hasattr(self, "_industrial_io")
                    else {}
                ),
            )
            progress.setWindowTitle("PYDAQ — Auto-tuning static sweep")
            progress.set_stage("Measuring the plant settling time for the automatic sweep…", 20)
            progress.show()
            if not self._automatic_prbs_preflight(
                period,
                arduino=arduino,
                progress_dialog=progress,
                **({"industrial": True} if hasattr(self, "_industrial_io") else {}),
            ):
                return None
            selection = self.prbs_selection
            return float(selection.settling_time) if selection is not None else None
        except Exception:
            return None
        finally:
            if progress is not None:
                progress.close()
                progress.deleteLater()
            for key, value in saved.items():
                setattr(self, key, value)

    def _industrial_probe(self, period, progress):
        from .backends.runner import BackendSessionContext, _pace_next, validate_waveform

        backend, ai, ao, interlock = self._industrial_io
        validate_waveform([self.ao_min, self.ao_max], ao)
        buffer = GrowableChannelBuffer(["inp", "out"])
        probe = self._step_probe

        def collect(buf, stop):
            with BackendSessionContext(backend, ai, ao, ts=period, interlock=interlock) as ctx:
                self.industrial_timing = ctx.timing
                start = time.perf_counter()
                level = applied = self.ao_min
                for k in range(self.cycles):
                    if stop.is_set():
                        break
                    reading, hold = ctx.read_step()
                    if hold:
                        raise ValueError("Invalid step measurement")
                    t = time.perf_counter() - start
                    if k:
                        buf.append_sample(t, {"inp": applied, "out": reading.values[ai[0].name]})
                    if k and k % probe.window == 0:
                        times, values = buf.snapshot()
                        if self._applied_step_time is None:
                            if probe.baseline_ready(values["out"][-3 * probe.window :]):
                                level = self.ao_max
                        else:
                            self._step_plateau = probe.plateau_start(
                                times, values["inp"], values["out"]
                            )
                            if self._step_plateau is not None:
                                break
                    ctx.write_step({ao[0].name: level}, dt_s=period)
                    applied = ctx.guard.last_values[ao[0].name]
                    if level == self.ao_max and self._applied_step_time is None:
                        self._applied_step_time = time.perf_counter() - start
                    _pace_next(start, k, period, stop, ctx.timing)

        qt_core = sys.modules.get("PySide6.QtCore")
        app = qt_core.QCoreApplication.instance() if qt_core is not None else None

        def pump():
            if app is not None:
                app.processEvents()
            if progress and progress.cancelled:
                session.request_stop()

        def draw(times, values):
            progress.update_step(times, values["inp"], values["out"])

        interactive = app is not None or progress is not None
        session = AcquisitionSession(
            collect,
            plot_mode="realtime" if interactive else "no",
            process_events=pump if interactive else None,
            on_plot=draw if progress is not None else None,
        )
        session.run(buffer)
        if session.worker_error:
            raise ValueError(str(session.worker_error))
        times, values = buffer.to_lists()
        return (
            (times, values["inp"], values["out"]),
            period,
            self.industrial_timing.analysis_issue(),
        )

    def _run_prbs_step_attempt(self, probe_ts, low, arduino, progress_dialog, attempt):
        if progress_dialog is not None:
            prefix = f"Step 1 of 3 · Applying step response ({low:g} → {self.ao_max:g} V, Ts = {probe_ts:g} s)…"
            if attempt > 0:
                prefix = f"Step 1 of 3 · Retrying step response at Ts = {probe_ts:g} s…"
            progress_dialog.set_stage(prefix, 20 + attempt * 10)
        if arduino:
            self._orchestrate_acquisition(
                self._acquisition_worker_arduino,
                (np.full(self.cycles, low), np.full(self.cycles, int(low / 5 * 255))),
            )
            first = self.timing.first_pair if self.timing else 0
            command = self.timing.pairs(len(self.time_var))[0] if len(self.time_var) > first else []
            recording = self.time_var[first:], command, self.out_read[first:]
            clock = self.timing
            measured_period = clock.period * clock.tick_us / 1e6 if clock else probe_ts
            issue = (
                "Arduino step timestamps or output are unconfirmed."
                if not clock or not clock.valid
                else None
            )
            return recording, measured_period, issue
        self._orchestrate_acquisition(self._step_worker_nidaq, ())
        recording = self.time_var, self.inp_read, self.out_read
        clock = self.ni_timing
        reads, writes = np.asarray(self.time_var), np.asarray(self.input_time)
        clock.paired = (
            reads.size > 1
            and reads.shape == writes.shape
            and bool(np.all((reads[:-1] <= writes[1:]) & (writes[1:] < reads[1:])))
        )
        measured_period = 1 / clock.rate_hz if clock.rate_hz else probe_ts
        issue = clock.analysis_issue(self.time_var, len(self.time_var))
        return recording, measured_period, issue

    def _select_prbs_plan(self, estimate, period, arduino, owned_progress):
        reserve = identification_reserve(self.start_save_time, period, arduino=arduino)
        periods = 1
        min_period = max(30, 6 * (max(self.inp_lag, self.out_lag) + 1))
        self._prbs_allow_partial = False
        if not self.show_step_progress:
            plan = design_prbs(
                estimate.tau,
                estimate.settling_time,
                period,
                self.session_duration - reserve * period,
                periods=periods,
                min_period_samples=min_period,
                max_samples=1_000_000 - reserve,
                prefer_longest=True,
            )
            return plan, period, owned_progress

        from .guis.prbs_designer import ask_prbs_timing_suggestion
        from .utils.arduino_blocks import adc_scan_floor
        from .utils.prbs_design import suggest_prbs_timing

        min_ts = adc_scan_floor(self.adc_profile, 1) / 1e6 if arduino else 1e-4
        suggestion = suggest_prbs_timing(
            estimate.tau,
            estimate.settling_time,
            period,
            self.session_duration,
            periods=periods,
            reserve_time=reserve * period,
            min_period_samples=min_period,
            max_samples=1_000_000 - reserve,
            min_sample_period=min_ts,
        )
        if not suggestion.needs_suggestion:
            return suggestion.plan, period, owned_progress
        if owned_progress is not None:
            owned_progress.close()
            owned_progress.deleteLater()
            owned_progress = None
        elif self.plot_mode == "realtime":
            self._close_plot_window()
        choice = ask_prbs_timing_suggestion(
            estimate.tau,
            estimate.settling_time,
            period,
            self.session_duration,
            suggestion,
        )
        if choice == "suggested":
            self.ts = suggestion.suggested_period
            self.session_duration = suggestion.suggested_duration
            return suggestion.suggested_plan, suggestion.suggested_period, owned_progress
        if choice == "keep":
            self._prbs_allow_partial = True
            return suggestion.fallback_plan, period, owned_progress
        raise ValueError("Automatic PRBS design cancelled.")

    def _save_prbs_preflight_artifacts(self, recording, diagnostic):
        try:
            target = self._ensure_run_folder()
            if recording is not None:
                diagnostic["samples"] = len(recording[0])
                for name, data in zip(("time", "input", "output"), recording):
                    self._save_data(data, f"prbs_step_{name}.dat")
            save_timing_json(target, diagnostic, section="prbs_step")
        except OSError as exc:
            warnings.warn(f"[PYDAQ] Could not save the automatic PRBS step: {exc}", stacklevel=2)

    def _automatic_prbs_preflight(
        self, nominal_period, *, arduino=False, progress_dialog=None, industrial=False
    ):
        """Measure one step, release the device, then fit the dynamics and plan the PRBS."""
        from dataclasses import asdict

        low, high = self.ao_min, self.ao_max
        self.identification_error = None
        self.prbs_design = self.prbs_selection = None
        self._applied_step_time = self._step_plateau = None
        self.title = "Automatic PRBS — Waiting for stable initial output"
        diagnostic = {
            "status": "refused",
            "levels_v": [low, high],
            "limit_s": self.session_duration,
        }
        recording = None
        plot_mode = self.plot_mode
        owned_progress = None
        input_unit = output_unit = "V"
        if industrial:
            pv, mv = self._industrial_io[1][0], self._industrial_io[2][0]
            input_unit, output_unit = mv.unit or "EU", pv.unit or "EU"
            diagnostic["engineering_units"] = {"input": input_unit, "output": output_unit}
        progress_options = (
            {"input_unit": input_unit, "output_unit": output_unit} if industrial else {}
        )
        if progress_dialog is None and self.show_step_progress and self.fig is None:
            from .guis.prbs_designer import AutoPRBSProgressDialog

            owned_progress = AutoPRBSProgressDialog(show_pwm_axis=arduino, **progress_options)
            owned_progress.set_stage(
                f"Step 1 of 3 · Applying step response ({low:g} → {high:g} {input_unit}) and waiting for plant to settle…",
                20,
            )
            owned_progress.show()
            progress_dialog = owned_progress
        self._prbs_progress_dialog = progress_dialog
        if self.show_step_progress and progress_dialog is None:
            self.plot_mode = "realtime"
        try:
            if self.excitation_kind != "prbs":
                raise ValueError("Select PRBS to use automatic PRBS design.")
            if self.prbs_seed is None:
                raise ValueError("Set an integer seed for the automatic PRBS.")
            bounds = (0, 5) if arduino else (-10, 10)
            if industrial:
                output = self._industrial_io[2][0]
                bounds = (output.min_eng, output.max_eng)
                if any(value is None or not np.isfinite(value) for value in bounds):
                    raise ValueError(
                        "Configure finite actuator engineering bounds for automatic PRBS."
                    )
            if not bounds[0] <= low < high <= bounds[1] or (
                arduino and int(low / 5 * 255) == int(high / 5 * 255)
            ):
                level_type = "engineering" if industrial else "voltage"
                raise ValueError(
                    f"Choose distinct step levels within the device {level_type} range."
                )
            original_ts = self.ts
            adaptive = progress_dialog is not None and not industrial
            if adaptive:
                from .utils.arduino_blocks import adc_scan_floor

                floor_ts = adc_scan_floor(self.adc_profile, 1) / 1e6 if arduino else 1e-3
                probe_ts = max(floor_ts, min(nominal_period, 0.01))
            else:
                floor_ts = probe_ts = nominal_period

            estimate = None
            period = nominal_period
            max_attempts = 3 if adaptive else 1
            try:
                for attempt in range(max_attempts):
                    self.ts = probe_ts
                    self._applied_step_time = self._step_plateau = None
                    self.identification_error = None
                    response_bounds = bounds
                    if industrial:
                        response_bounds = (
                            pv.min_eng if pv.min_eng is not None else -np.inf,
                            pv.max_eng if pv.max_eng is not None else np.inf,
                        )
                    self._step_probe = SettledStep(
                        resolution=self.ard_vpb if arduino else 0.001,
                        limits=response_bounds,
                        **({"unit": output_unit} if industrial else {}),
                    )
                    probe_limit = (
                        max(self.session_duration, 15.0) if adaptive else self.session_duration
                    )
                    self.cycles = min(1_000_000, floor(probe_limit / probe_ts))
                    if self.cycles < 6 * self._step_probe.window + 2:
                        if adaptive:
                            self.cycles = 6 * self._step_probe.window + 2
                        else:
                            raise ValueError(
                                "Increase the duration to collect enough samples for the step."
                            )
                    recording, measured_period, issue = (
                        self._industrial_probe(probe_ts, progress_dialog)
                        if industrial
                        else self._run_prbs_step_attempt(
                            probe_ts, low, arduino, progress_dialog, attempt
                        )
                    )
                    if self.plot_closed_by_user or (
                        progress_dialog is not None and progress_dialog.cancelled
                    ):
                        raise ValueError("Automatic PRBS step cancelled.")
                    if self.identification_error:
                        raise ValueError(self.identification_error)
                    if issue:
                        raise ValueError(issue)
                    if self._step_plateau is None:
                        reason = self._step_probe.reason
                        if (
                            adaptive
                            and attempt + 1 < max_attempts
                            and probe_ts < 0.2
                            and "noise" not in reason.lower()
                        ):
                            probe_ts = min(0.2, round(probe_ts * 5, 6))
                            continue
                        raise ValueError(f"Step did not settle within the time limit. {reason}")
                    self.title = "Automatic PRBS — Designing excitation"
                    if progress_dialog is not None:
                        progress_dialog.set_stage("Step 2 of 3 · Estimating plant dynamics…", 65)
                        if progress_dialog.cancelled:
                            raise ValueError("Automatic PRBS design cancelled.")
                    elif self.plot_mode == "realtime" and self.fig is not None:
                        self.fig.setWindowTitle(self.title)
                        self.fig.process_events()
                        if self.plot_closed_by_user:
                            raise ValueError("Automatic PRBS design cancelled.")
                    start = self._step_plateau
                    try:
                        estimate = estimate_step(
                            *(values[start:] for values in recording),
                            transition_time=self._applied_step_time,
                        )
                    except ValueError:
                        if adaptive and attempt + 1 < max_attempts and probe_ts > floor_ts * 1.1:
                            probe_ts = max(floor_ts, round(probe_ts / 5, 6))
                            continue
                        raise
                    period = (
                        measured_period
                        if abs(probe_ts - nominal_period) <= 1e-9
                        else nominal_period
                    )
                    break
            finally:
                self.ts = original_ts

            if progress_dialog is not None and not self.show_step_progress:
                self.prbs_selection = PRBSSelection(
                    None, estimate.tau, estimate.settling_time, "Automatic step", estimate
                )
                return True
            if progress_dialog is not None:
                progress_dialog.set_stage("Step 3 of 3 · Designing PRBS…", 90)
                if progress_dialog.cancelled:
                    raise ValueError("Automatic PRBS design cancelled.")
            plan, period, owned_progress = self._select_prbs_plan(
                estimate, period, arduino, owned_progress
            )
            self.prbs_design = plan
            self.prbs_selection = PRBSSelection(
                plan, estimate.tau, estimate.settling_time, "Automatic step", estimate
            )
            self.prbs_bits, self.var_tb = plan.bits, plan.samples_per_bit
            diagnostic.update(
                asdict(estimate),
                status="accepted",
                sample_period_s=period,
                prbs=asdict(plan),
                levels_v=[min(recording[1]), max(recording[1])],
            )
        except (ValueError, RuntimeError) as exc:
            self.identification_error = str(exc)
            diagnostic["reason"] = self.identification_error
        finally:
            self._step_probe = None
            self._prbs_progress_dialog = None
            if owned_progress is not None:
                owned_progress.close()
                owned_progress.deleteLater()
            if self.plot_mode == "realtime":
                self._close_plot_window()
            self.plot_mode = plot_mode
            if self.save:
                self._save_prbs_preflight_artifacts(recording, diagnostic)
        if self.identification_error:
            warnings.warn(f"[PYDAQ] Automatic PRBS: {self.identification_error}", stacklevel=2)
        return self.prbs_design is not None

    def _excitation(self, period, *, arduino=False):
        if self.excitation_kind != "prbs":
            from .utils.prbs_design import excitation_padding

            prefix, suffix = excitation_padding(
                self.start_save_time, period, arduino=arduino, live=False
            )
            waveform = prepare_excitation(
                self.excitation_kind,
                period,
                self.session_duration,
                self.excitation_parameters,
                (0, 5) if arduino else (self.ao_min, self.ao_max),
                prefix=prefix,
                suffix=suffix,
                pwm="floor" if arduino else None,
            )
            self.excitation_waveform = waveform
            self.cycles = len(waveform.values)
        else:
            self.excitation_waveform = None
            waveform = generate_excitation(
                "prbs",
                self.cycles,
                period,
                bits=self.prbs_bits,
                seed=self.prbs_seed,
                samples_per_bit=self.var_tb,
                low=self.ao_min,
                high=self.ao_max,
            )
        if self.offline_search or self.pareto_setup is not None:
            from .utils.offline_identification import plan_partition
            from .utils.prbs_design import identification_reserve

            first = identification_reserve(self.start_save_time, period, arduino=arduino)
            block = (
                None
                if self.prbs_design is not None and self.prbs_design.periods == 1
                else waveform.block_samples
            )
            plan_partition(first, self.cycles, block, max(self.inp_lag, self.out_lag))
        return waveform.values

    def _prbs_sample_count(self, period, *, arduino=False):
        plan = self.prbs_design
        if plan is None:
            return sample_count(self.session_duration, period)
        if self.automatic_prbs:
            period = plan.sample_period
        elif not np.isclose(plan.sample_period, period, rtol=1e-9, atol=0):
            raise ValueError("The sample period changed. Recalculate the PRBS design.")
        if (plan.bits, plan.samples_per_bit) != (self.prbs_bits, self.var_tb):
            raise ValueError("The PRBS settings changed. Recalculate the design.")
        if self.prbs_seed is None:
            raise ValueError("Set an integer seed for the automatic PRBS.")
        count = plan.samples + identification_reserve(self.start_save_time, period, arduino=arduino)
        if getattr(self, "_prbs_allow_partial", False):
            return sample_count(self.session_duration, period)
        if count * period > self.session_duration + period * 1e-8:
            raise ValueError("The complete PRBS periods exceed the session duration.")
        return count

    def _ensure_run_folder(self, prefix="system_identification"):
        folder = getattr(self, "_run_folder", None)
        if folder is None or not Path(folder).is_dir():
            self._run_folder = folder = self._new_run_folder(prefix)
        return Path(folder)

    @contextmanager
    def _recording_destination(self):
        target = self._ensure_run_folder()
        try:
            with staged_recording(target) as staging:
                self.path = str(staging)
                yield
        finally:
            self.path = str(target)

    def _save_prbs_record(self, count, *, live=None):
        plan = self.prbs_design
        if plan is None:
            return
        record = prbs_record(
            plan,
            seed=self.prbs_seed,
            low=self.ao_min,
            high=self.ao_max,
            acquired=count,
            expected=self.cycles,
            selection=getattr(self, "prbs_selection", None),
            live=live,
        )
        if hasattr(self, "_industrial_io"):
            from .utils.static_identification import identification_units

            mv_unit, pv_unit = identification_units(self)
            record["engineering_units"] = {"input": mv_unit, "output": pv_unit}
        try:
            save_timing_json(self.path, record, section="prbs_design")
        except OSError as exc:
            warnings.warn(f"[PYDAQ] Could not save the PRBS design: {exc}", stacklevel=2)
            raise

    def _save_excitation_record(self, time, requested, applied, response, period):
        actual = period
        if getattr(self, "timing", None) is not None:
            actual = self.timing.period * self.timing.tick_us / 1e6
        elif getattr(self, "ni_timing", None) is not None and self.ni_timing.rate_hz:
            actual = 1 / self.ni_timing.rate_hz
        metadata = excitation_metadata(
            self.excitation_kind,
            self.excitation_parameters,
            actual,
            self.excitation_waveform,
            len(time),
        )
        metadata["requested_sample_period_s"] = self.ts
        for key, duration in self.excitation_waveform.effective.items():
            metadata["effective_parameters"][key] = round(duration / period) * actual
        # Fixed Arduino files retain the command in force at the scan.
        if getattr(self, "timing", None) is not None:
            metadata["command_offset_samples"] = 1
            metadata["discarded_prefix_samples"] = self.timing.first_pair
            metadata["valid"] = bool(self.timing.valid and not self.identification_error)
        elif getattr(self, "ni_timing", None) is not None:
            metadata["valid"] = self.ni_timing.analysis_issue(time, self.cycles) is None
        industrial = getattr(self, "industrial_timing", None)
        units = None
        if industrial is not None:
            from .utils.static_identification import identification_units

            mv_unit, pv_unit = identification_units(self)
            units = {"input": mv_unit, "output": pv_unit}
            metadata["valid"] = (
                industrial.analysis_issue() is None and not self.identification_error
            )
        try:
            save_excitation_record(
                self.path,
                metadata,
                time,
                requested,
                applied,
                response,
                **({"engineering_units": units} if units is not None else {}),
            )
        except (OSError, ValueError) as exc:
            warnings.warn(f"[PYDAQ] Could not save the excitation recording: {exc}", stacklevel=2)
            raise

    def _identification_endpoints(self, count, start):
        plan = self.prbs_design
        if plan is None or plan.periods == 1 or getattr(self, "_prbs_allow_partial", False):
            return floor(count - count * self.perc_value / 100), count
        end = start + plan.samples
        if end > count:
            raise ValueError("The recording does not contain the planned complete PRBS periods.")
        return end - plan.period_samples, end

    def _normalize_arduino_channels_and_period(self):
        if self.input_channels:
            self.channels = self.input_channels
        elif self._default_ai_channels and self.channels == ["ai0"]:
            self.channels = ["A0"]

        if self.output_channels:
            self.ao_channels = self.output_channels
        elif self._default_ao_channels and self.ao_channels == ["ao0"]:
            self.ao_channels = ["D9"]
        if not np.isfinite(self.ts) or not 0 < self.ts < (2**30 - 0.5) / 1e6:
            raise ValueError("[PYDAQ] Arduino PRBS sample period is outside the timer range.")
        period_us = round(self.ts * 1e6)
        shortest = adc_scan_floor(self.adc_profile, 1)
        if period_us < shortest:
            raise ValueError(
                f"[PYDAQ] ts = {self.ts:g} s is too short for Arduino PRBS: "
                f"use ts >= {shortest * 1e-6:g} s."
            )
        return period_us

    def system_identification_arduino(self):
        if not self.automatic_prbs:
            self.identification_record = None
        self._validate_identification_options()
        period_us = self._normalize_arduino_channels_and_period()

        self._run_folder = None
        self._check_path()
        if not self._prepare_pareto_curve("arduino"):
            return
        if self.automatic_prbs and not self._automatic_prbs_preflight(
            period_us / 1e6, arduino=True
        ):
            return
        if self.automatic_prbs:
            period_us = round(self.ts * 1e6)
        self.identification_record = None
        self.cycles = self._prbs_sample_count(period_us / 1e6, arduino=True)
        if self.prbs_design:
            low, high = self.ao_min, self.ao_max
            if not 0 <= low < high <= 5 or int(low / 5 * 255) == int(high / 5 * 255):
                raise ValueError("Choose two distinct Arduino PWM levels within 0–5 V.")

        signal_finale = self._excitation(period_us / 1e6, arduino=True)

        # Convert Volts (ao_max/ao_min) to PWM Duty Cycle (0-255) for the unified firmware
        sent_data_bytes = [str(int(np.clip((v / 5.0) * 255, 0, 255))) for v in signal_finale]

        self.title = "PYDAQ - System Identification — Data Collection (Arduino)"
        if self.automatic_prbs:
            self.title = (
                f"Automatic PRBS — {self.prbs_design.duration:.4g} s (Arduino)"
                if self.plot_mode == "end"
                else f"Automatic PRBS — Collecting {self.prbs_design.duration:.4g} s (Arduino)"
            )
        self.identification_error = None
        self._orchestrate_acquisition(
            self._acquisition_worker_arduino, (signal_finale, sent_data_bytes)
        )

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
        sliced_time_var = self.time_var[self.timing.first_pair :]
        sliced_output = self.out_read[self.timing.first_pair :]
        if self.save:
            with self._recording_destination():
                self.timing.save(self.path)
                self._save_data(stamps, "input_time.dat", raise_on_error=True)
                self._save_data(sliced_time_var, "time.dat", raise_on_error=True)
                self._save_data(sliced_input, "input.dat", raise_on_error=True)
                self._save_data(sliced_output, "output.dat", raise_on_error=True)
                if self.excitation_waveform is None:
                    self._save_prbs_record(len(sliced_output))
                else:
                    requested = self.inp_read[self.timing.first_pair :]
                    self._save_excitation_record(
                        sliced_time_var, requested, sliced_input, sliced_output, period_us / 1e6
                    )
            print("\n[PYDAQ] Data saved ...")

        # Plot at the end if requested
        if self.plot_mode == "end" and len(self.time_var) > 0:
            self._start_updatable_plot(title_str=self.title, show_pwm_axis=True)

            aligned_time = sliced_time_var
            aligned_out = self.out_read[self.timing.first_pair :]
            aligned_in = sliced_input

            self._update_plot(
                aligned_time,
                aligned_out,
                y2_values=aligned_in,
                y2_times=stamps,
                y1_label="Output",
                y2_label="Input",
            )
            self._show_final_plot()

        if self.identification_error:
            return
        if not self.timing.valid:
            self.identification_error = (
                "Irregular Arduino sampling or unconfirmed excitation. Identification skipped."
            )
            warnings.warn(self.identification_error, stacklevel=2)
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
            warnings.warn(f"[PYDAQ] The model could not be identified: {e}", stacklevel=2)

    def _identify(self, inp, out):
        """Identify a polynomial NARX model from already-aligned input/output sequences."""
        self.acquired_model = None
        self.final_model = None
        self.theta = None
        self.n_terms = None
        self.identification_record = None

        print("\n[PYDAQ] Identifying model...")
        record = self.identification_record = self._record_for_identification(inp, out)
        self._offline_seen = False
        self._offline_source = None
        if self.pareto_setup is not None:
            self._open_pareto(
                record, self._comparison_settings(None), False, setup=self.pareto_setup
            )
            return
        if self.offline_search:
            search = self._open_offline_search(record, self._comparison_settings(None), False)
            if search is not None:
                model = search.ranked[0].model
                self.acquired_model = model
                self.final_model, self.theta, self.n_terms = (
                    model.final_model,
                    model.theta,
                    model.n_terms,
                )
            return
        fit = self._fit_record(record)
        print(f"\n[PYDAQ] Root relative squared error: {fit.rrse}")
        self._show_identification(record, fit)

    def _record_for_identification(self, inp, out):
        first = self.timing.first_pair if getattr(self, "timing", None) else 0
        time = np.asarray(self.time_var[first:])
        time_save = int(np.searchsorted(time, self.start_save_time))
        count = min(len(inp), len(out))
        command = np.asarray(inp)[:count]
        block_samples = None
        if self.excitation_waveform is None:
            split, end = self._identification_endpoints(count, time_save)
            if self.prbs_design is not None:
                block_samples = (
                    None if self.prbs_design.periods == 1 else self.prbs_design.period_samples
                )
            elif self.excitation_kind == "prbs":
                block_samples = prbs_period_samples(self.prbs_bits, self.var_tb)
        else:
            block_samples = self.excitation_waveform.block_samples
            # Match the planned grid after alignment, independent of first-scan delay.
            period = round(self.ts * 1e6) / 1e6 if first else self.ts
            time_save = identification_reserve(self.start_save_time, period)
            split, end = excitation_split(
                command,
                time_save,
                self.perc_value,
                block_samples=block_samples,
            )
        return IdentificationRecord(
            command,
            out[:count],
            time[:count],
            time_save,
            split,
            end,
            self._identification_sampling(time_save, end),
            self._recording_warning(len(self.out_read) or count),
            block_samples,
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
        if self.selection_method == "merr" or self.pareto_setup is not None:
            if issue := multiobjective_version_issue():
                raise ValueError(issue)
        if (
            not isinstance(self.selection_method, str)
            or self.selection_method not in SELECTION_METHODS
        ):
            raise ValueError("Select an available method for model structure selection.")
        unbiased = self.ext_lsq or getattr(self.estimator, "unbiased", False)
        if issue := method_compatibility_issue(self.selection_method, self.basis, unbiased):
            raise ValueError(issue)
        options = method_keywords(self.selection_method, self.method_options)
        if self.selection_method == "aols":
            return aols_keywords(
                self.aols_terms, self.aols_group_size, self.aols_threshold, unbiased
            )
        if self.selection_method in ORDER_SELECTION_METHODS:
            options.update(
                order_selection=True,
                n_info_values=self.num_info_val,
                info_criteria=self.information_criterion,
                **criterion_keywords(self.information_criterion, self.apress_lambda),
            )
        return options

    def _basis_config(self):
        options = basis_keywords(self.basis, self.basis_options)
        if self.basis == "bilinear" and self.degree < 2:
            raise ValueError(
                "Use degree 2 or greater to include input and output terms with Bilinear."
            )
        if self.basis == "fourier":
            if not hasattr(Fourier, "_get_feature_codes"):
                raise ValueError(
                    "This SysIdentPy version does not supply Fourier feature codes for model results."
                )
            return fourier_keywords(
                self.fourier_harmonics, self.fourier_period, self.fourier_ensemble
            )
        return options

    def _validate_identification_options(self):
        self._validate_selection()
        self._basis_config()
        self._estimator_config()
        if self.selection_method == "merr" and self.pareto_setup is None:
            self._merr_curve()

    def _merr_curve(self):
        if self._merr_frozen_curve is not None:
            return self._merr_frozen_curve
        if not self.merr_static_curve:
            raise ValueError(
                "Select a measured static curve with input and output columns for MERR."
            )
        path = Path(self.merr_static_curve)
        try:
            data = np.loadtxt(
                path, ndmin=2, delimiter="," if path.suffix.lower() == ".csv" else None
            )
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read the MERR static curve: {exc}") from exc
        if (
            data.shape[0] < 2
            or data.shape[1] != 2
            or not np.all(np.isfinite(data))
            or np.any(np.ptp(data, axis=0) <= 1e-12)
        ):
            raise ValueError(
                "The MERR static curve needs two finite, varying columns (input and output)."
            )
        data.setflags(write=False)
        return data

    def _fit_record(self, record, estimator=None):
        x_train, x_valid, y_train, y_valid = record.partitions()
        max_lag = max(self.out_lag, self.inp_lag)
        if min(len(x_train), len(x_valid)) <= max_lag:
            raise ValueError(
                f"not enough samples ({len(x_train)} for training and {len(x_valid)} for validation; "
                f"both must be greater than {max_lag}, the maximum lag)"
            )
        model = self._estimate_model(x_train, y_train, estimator)
        yhat = model.predict(X=x_valid, y=y_valid)
        # SysIdentPy copies the measured history into the start of the prediction.
        lag = model.max_lag
        measured = y_valid[lag:]
        if len(measured) < 2 or np.ptp(measured) <= 1e-12:
            raise ValueError(
                "At least two varying validation outputs are required after initialization."
            )
        return IdentificationFit(
            model, yhat, root_relative_squared_error(measured, yhat[lag:]), self.selection_method
        )

    def _fit_offline_candidate(self, settings, x_train, y_train):
        return self._configured_model(settings)._estimate_model(x_train, y_train)

    def _estimate_model(self, x_train, y_train, estimator=None):
        method = self.selection_method
        options = self._validate_selection()
        basis_options = self._basis_config()
        max_lag = max(self.out_lag, self.inp_lag)
        if len(x_train) <= max_lag:
            raise ValueError("Training has insufficient samples for the configured lags.")

        candidates = regressor_count(
            self.inp_lag,
            self.out_lag,
            self.degree,
            basis_options if self.basis == "fourier" else None,
            basis=self.basis,
            basis_options=self.basis_options,
        )
        memory = physical_memory_bytes()
        if memory is not None and 0 < memory < 8 * candidates * (len(x_train) - max_lag):
            raise ValueError(
                "The regression matrix exceeds physical memory. Reduce the lags, degree or window."
            )
        if method == "aols":
            usable = min(candidates, len(x_train) - max_lag)
            if max(options["k"], options["L"]) > usable:
                raise ValueError(
                    f"AOLS can use at most {usable} terms with these regressors and training samples."
                )
        elif method in ORDER_SELECTION_METHODS:
            issue = criterion_sample_issue(
                self.information_criterion,
                len(x_train),
                max_lag,
                min(candidates, self.num_info_val),
                self.apress_lambda,
            )
            if issue:
                raise ValueError(issue)
        usable = len(x_train) - max_lag
        if method == "er" and usable <= options["k"]:
            raise ValueError(
                "ER needs more training samples after the lags than the nearest-neighbor count."
            )
        if (
            method == "rmss"
            and options["resampling"] == "loo"
            and usable * (usable - 1) * candidates > 6_000_000
        ):
            raise ValueError(
                "RMSS leave-one-out exceeds the memory budget. Use bootstrap or fewer training samples."
            )
        if method == "uofr" and usable < options["test_support"]:
            raise ValueError(
                "UOFR needs more training samples after the lags or a narrower test function."
            )
        from sysidentpy import basis_function as bases

        if self.basis == "bernstein":
            from .utils.bernstein import ScaledBernstein

            basis_function = ScaledBernstein(
                self.degree, command=x_train, response=y_train, **basis_options
            )
        else:
            basis_function = getattr(bases, BASES[self.basis])(degree=self.degree, **basis_options)

        if estimator is None:
            estimator_cls, estimator_options = self._estimator_config()
            if estimator_cls is not None:
                self._named_estimator = self.estimator = estimator_cls(**estimator_options)
            elif isinstance(self.estimator, LeastSquares):
                self.estimator.unbiased = bool(self.ext_lsq)
            estimator = self.estimator

        shared = dict(
            ylag=[i + 1 for i in range(self.out_lag)],
            xlag=self.inp_lag if self.basis == "bilinear" else list(range(1, self.inp_lag + 1)),
            estimator=estimator,
            basis_function=basis_function,
        )
        if issue := method_compatibility_issue(
            method, self.basis, getattr(estimator, "unbiased", False)
        ):
            raise ValueError(issue)
        from sysidentpy import model_structure_selection

        class_name = "MetaMSS" if method == "metamss" else method.upper()
        selector = FROLS if method == "frols" else getattr(model_structure_selection, class_name)
        data = {}
        if method == "merr":
            static = self._merr_curve()
            if len(static) != len(x_train):
                raise ValueError(
                    f"MERR needs {len(x_train)} static rows for this training segment; "
                    f"the selected curve has {len(static)}."
                )
            weight = options.pop("static_weight")
            options["weights"] = (1 - weight, weight)
            data.update(X_static=static[:, 0], y_static=static[:, 1])
        model = selector(**shared, **options)
        model.fit(X=x_train, y=y_train, **data)
        if method == "aols" and not model.n_terms:
            raise ValueError(
                "AOLS selected no terms. Lower the residual threshold or check the recorded signal."
            )
        return model

    def _show_identification(self, record, fit):
        model, yhat = fit.model, fit.prediction
        _, x_valid, _, y_valid = record.partitions()
        if not record.validation_warmup:
            lag = model.max_lag
            x_valid, y_valid, yhat = x_valid[lag:], y_valid[lag:], yhat[lag:]
        err_values = (
            model.err if getattr(model, "err", None) is not None else np.zeros((model.n_terms, 1))
        )
        results_data = results(
            model.final_model,
            model.theta,
            err_values,
            model.n_terms,
            err_precision=8,
            dtype="sci",
        )
        if fit.method in NO_ERR or getattr(model, "err", None) is None:
            results_data = [
                [regressor, value, "Unavailable"] for regressor, value, _ in results_data
            ]
        if isinstance(model.basis_function, Fourier):
            results_data, equation_texts, html_blocks = self._fourier_results(model, results_data)
        elif (
            getattr(model.basis_function, "label", type(model.basis_function).__name__)
            in UNIVARIATE_SYMBOLS
        ):
            results_data, equation_texts, html_blocks = self._univariate_results(
                model, results_data
            )
        else:
            equation_texts, html_blocks = self._model_equation([None, *results_data])
        err_label = "ERR"
        if fit.pareto_method == "ails":
            err_label = f"ERR ({SELECTION_METHODS[fit.method]} structure)"
        results_data.insert(0, ["Regressors", "Parameters", err_label])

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
                        metrics_namelist.append(Base.get_acronym(Base.adjust_string(name)))
                        metrics_vallist.append(f"{value:.4f}")

                except Exception:
                    continue

        transfers = self._model_transfers()
        self._last_equation_texts = equation_texts + [
            s["latex"] for s in transfers.values() if "latex" in s
        ]
        validation = dict(
            model=self._fit_label(fit),
            training=record.split - record.start,
            validation=len(y_valid),
            rrse=fit.rrse,
        )
        comparison_settings = self._comparison_settings(fit)
        qt_widgets = sys.modules.get("PySide6.QtWidgets")
        if (
            hasattr(self, "_industrial_io")
            and self.plot_mode == "no"
            and (qt_widgets is None or qt_widgets.QApplication.instance() is None)
        ):
            self.results_window = None
            return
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
            model_panel=dict(
                html_blocks=html_blocks,
                equation_texts=equation_texts,
                err_rows=results_data,
                transfers=transfers,
                validation=validation,
                compare=None
                if record.validation_warmup
                else partial(self._compare_from_results, record, fit, comparison_settings),
                offline=partial(self._open_offline_search, record, comparison_settings, True),
                pareto=partial(self._open_pareto, record, comparison_settings, True),
                warning=self._results_warning(record.warning, yhat),
                save_model=partial(_save_fitted_model, model),
            ),
        )

    def _fit_label(self, fit):
        method = SELECTION_METHODS.get(fit.method, "Saved .syspy")
        if fit.method in ORDER_SELECTION_METHODS:
            criterion = getattr(fit.model, "info_criteria", self.information_criterion)
            method += f" · {INFORMATION_CRITERIA[criterion]}"
        basis = getattr(fit.model.basis_function, "label", type(fit.model.basis_function).__name__)
        pareto = getattr(fit, "pareto_method", None)
        if pareto == "ails":
            return f"AILS · {basis} · {method} structure"
        return f"{method} · {basis}"

    def _comparison_settings(self, fit):
        options = {
            name: getattr(self, name)
            for name in (
                "degree",
                "inp_lag",
                "out_lag",
                "num_info_val",
                "ext_lsq",
                "perc_value",
                "selection_method",
                "information_criterion",
                "apress_lambda",
                "aols_terms",
                "aols_group_size",
                "aols_threshold",
                "basis",
                "fourier_harmonics",
                "fourier_period",
                "fourier_ensemble",
            )
        }
        options["num_info_values"] = options.pop("num_info_val")
        options["method_options"] = self.method_options.copy()
        options["merr_static_curve"] = self.merr_static_curve
        options["basis_options"] = self.basis_options.copy()
        estimator = getattr(fit.model, "estimator", None) if fit is not None else self.estimator
        name = estimator if isinstance(estimator, str) else type(estimator).__name__
        options["estimator"] = name if name in ESTIMATORS else "LeastSquares"
        options["estimator_options"] = self.estimator_options.copy()
        return options

    def _configured_model(self, settings):
        candidate = copy(self)
        for name, value in settings.items():
            setattr(candidate, "num_info_val" if name == "num_info_values" else name, value)
        candidate._named_estimator = None
        return candidate

    def _open_offline_search(self, record, settings, previously_seen, parent=None):
        from .guis.offline_identification import open_offline_identification

        if self._offline_source is not None:
            record = self._offline_source()
        result = open_offline_identification(self, record, settings, previously_seen, parent)
        if result is not None:
            self.offline_search_result = result
        return result

    def _open_pareto(self, record, settings, previously_seen, parent=None, *, setup=None):
        from .guis.multiobjective_identification import ParetoAnalysisWindow, configure_pareto

        if setup is None:
            setup = configure_pareto(self.pareto_setup, parent, allow_sweep=False)
        if setup is None:
            return
        if self._offline_source is not None:
            record = self._offline_source()
        window = ParetoAnalysisWindow(
            self, record, setup, previously_seen=previously_seen, settings=settings, parent=parent
        )
        if window.exec() and window.selected_model is not None:
            model = self.acquired_model = window.selected_model
            self.pareto_result = window.result
            self.final_model, self.theta, self.n_terms = (
                model.final_model,
                model.theta,
                model.n_terms,
            )

    def _prepare_pareto_curve(self, board):
        if self.pareto_setup is None or self.pareto_setup.curve is not None:
            return True
        from .guis.multiobjective_identification import measure_static_curve

        result = measure_static_curve(self, board, self.pareto_setup)
        if result is None:
            return False
        self.pareto_setup = result
        return True

    def _fit_live_record(self, record, settings):
        if settings.get("selection_method", "frols") not in {"frols", "aols"}:
            raise ValueError("Select FROLS or AOLS for live identification.")
        return self._configured_model(settings)._fit_record(record)

    def _save_live_samples(self, history, excitation, model_window=None):
        industrial = getattr(self, "industrial_timing", None) is not None
        try:
            with self._recording_destination():
                self._write_live_samples(history, excitation, model_window)
        except OSError as exc:
            if not industrial:
                raise
            self.save_errors = [*getattr(self, "save_errors", []), str(exc)]
            warnings.warn(f"Could not save live industrial identification: {exc}", stacklevel=2)
        else:
            if industrial:
                self.saved_time_file = self.saved_path / "time.dat"

    def _write_live_samples(self, history, excitation, model_window):
        from contextlib import ExitStack

        path = Path(self.path)
        path.mkdir(parents=True, exist_ok=True)
        industrial = getattr(self, "industrial_timing", None)
        engineering = None
        if industrial is not None:
            from .utils.static_identification import identification_units

            mv_unit, pv_unit = identification_units(self)
            engineering = {"input": mv_unit, "output": pv_unit}
        with ExitStack() as files:
            time_file, input_file, output_file = [
                files.enter_context((path / name).open("w", encoding="utf-8"))
                for name in ("time.dat", "input.dat", "output.dat")
            ]
            write_file = (
                files.enter_context((path / "input_time.dat").open("w", encoding="utf-8"))
                if industrial is not None
                else None
            )
            combined = None
            if self.excitation_kind != "prbs":
                combined = files.enter_context(
                    (path / "excitation.dat").open("w", encoding="utf-8")
                )
                header = (
                    "time_s requested_input applied_input measured_output"
                    if industrial is not None
                    else EXCITATION_HEADER
                )
                combined.write(f"# {header}\n")
                phase = int(excitation.duty is not None)
            for start in range(0, history.count, 8192):
                selection = slice(start, start + 8192)
                if write_file is not None:
                    time, data, writes = history.snapshot_with_write_times(selection)
                    np.savetxt(write_file, writes)
                else:
                    time, data = history.snapshot(selection)
                for file, values in (
                    (time_file, time),
                    (input_file, data["inp"]),
                    (output_file, data["out"]),
                ):
                    np.savetxt(file, values)
                if combined is not None:
                    requested = excitation[np.arange(start, start + len(time)) + phase]
                    np.savetxt(
                        combined, np.column_stack((time, requested, data["inp"], data["out"]))
                    )
        timing = dict(
            mode="live",
            unit="s",
            samples=history.count,
            sample_period_s=excitation.period,
            command_offset_samples=0,
            valid=not self.identification_error,
            error=self.identification_error,
        )
        if industrial is not None:
            summary = industrial.to_timing_summary(np.loadtxt(path / "time.dat", ndmin=1))
            timing.update(summary, engineering_units=engineering)
            timing["valid"] = summary["valid"] and not self.identification_error
        if (clock := getattr(self, "ni_timing", None)) is not None:
            timing.update(
                source=clock.source,
                output_source=clock.output_source,
                paired=clock.paired,
                fallback_reason=getattr(clock, "fallback_reason", None),
            )
        save_timing_json(path, timing)
        self.cycles = history.count
        if self.excitation_kind == "prbs":
            warmup = identification_reserve(self.start_save_time, excitation.period)
            self._save_prbs_record(
                history.count, live=(warmup, int(excitation.duty is not None), model_window)
            )
        else:
            metadata = excitation_metadata(
                self.excitation_kind,
                self.excitation_parameters,
                excitation.period,
                excitation,
                history.count,
            )
            metadata.update(mode="live", phase_samples=phase, valid=timing["valid"])
            if engineering is not None:
                metadata["engineering_units"] = engineering
            save_timing_json(path, metadata, section="excitation")

    def _show_live_model(self, chosen, history, excitation, warmup, phase):
        record, fit = chosen.record, chosen.fit
        settings = chosen.settings
        if hasattr(fit, "identification"):  # a point of the live Pareto front
            self.pareto_result = fit.result
            record, fit = fit.identification(record)
            settings = dict(
                settings,
                basis="polynomial",
                basis_options={},
                estimator="LeastSquares",
                estimator_options={},
                ext_lsq=False,
                selection_method="frols",
                information_criterion="aic",
                method_options={},
            )
        selected = self._configured_model(settings)
        selected.identification_record = record
        # The results window outlives the acquisition's temporary file.
        reader = history.reader()
        selected._offline_source = partial(
            self._record_for_live_search, reader, excitation, warmup, phase
        )
        try:
            selected._show_identification(record, fit)
            if selected.results_window is not None:
                selected.results_window.closed.connect(reader.close)
        except Exception:
            reader.close()
            raise
        self.identification_record = record
        self.acquired_model, self.results_window = selected.acquired_model, selected.results_window
        self.final_model, self.theta, self.n_terms = (
            selected.final_model,
            selected.theta,
            selected.n_terms,
        )
        self.offline_search_result = selected.offline_search_result

    @staticmethod
    def _record_for_live_search(history, excitation, warmup, phase):
        start = warmup
        if excitation.block_samples:
            start += (-start - phase) % excitation.block_samples
        time, channels = history.snapshot(slice(start, None))
        return IdentificationRecord(
            channels["inp"],
            channels["out"],
            time,
            0,
            0,
            len(time),
            (excitation.period, "live acquisition"),
            None,
            excitation.block_samples,
            start,
        )

    def _compare_from_results(self, record, original, settings, parent):
        from pathlib import Path

        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QMessageBox

        from .guis.realtime_plot import show_identification_comparison
        from .guis.system_identification_settings_widget import SysIdentConfig_W
        from .utils.offline_identification import load_syspy_model

        editor = SysIdentConfig_W(parent, allow_syspy=True)
        editor.load(settings, ESTIMATORS)
        editor.ui.perc_data_val_in.setEnabled(False)
        editor.ui.perc_data_val_in.setToolTip(
            "Comparison uses the validation samples from the original experiment."
        )
        if not editor.exec():
            return
        syspy_path = editor.syspy_path
        candidate = None if syspy_path else self._configured_model(editor.settings())
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            if syspy_path:
                loaded = load_syspy_model(syspy_path)
                alternative = IdentificationFit(loaded, None, np.nan, "syspy")
            else:
                alternative = candidate._fit_record(record)
            models = original.model, alternative.model
            warmup = max(model.max_lag for model in models)
            _, command, _, response = record.partitions()
            measured = response[warmup:].ravel()
            if len(measured) < 2:
                raise ValueError(
                    "Comparison needs at least two validation samples after the largest lag."
                )
            rows, predictions = [], []
            for fit, model in zip((original, alternative), models):
                start = warmup - model.max_lag
                prediction = model.predict(X=command[start:], y=response[start:])[
                    model.max_lag :
                ].ravel()
                if len(prediction) != len(measured):
                    raise ValueError(
                        "The model did not predict over the shared validation interval."
                    )
                predictions.append(prediction)
                rrse = (
                    root_relative_squared_error(measured, prediction)
                    if np.ptp(measured)
                    else np.nan
                )
                if fit is alternative and syspy_path:
                    label = f"Saved .syspy · {Path(syspy_path).name} · lag {model.max_lag}"
                else:
                    estimator = type(model.estimator).__name__
                    label = f"{self._fit_label(fit)} · {estimator} · lag {model.max_lag}"
                rows.append((label, model.n_terms, rrse))
            time = record.time[record.split + warmup : record.end]
            show_identification_comparison(
                time,
                measured,
                predictions,
                rows,
                partial(_save_fitted_model, alternative.model),
                parent,
            )
        except Exception as error:
            QMessageBox.warning(parent, "Could not compare models", str(error))
        finally:
            QApplication.restoreOverrideCursor()

    def system_identification_nidaq(self):
        if not self.automatic_prbs:
            self.identification_record = None
        # --- NIDAQ SAFETY LOCK ---
        if not self._check_nidaq_availability():
            return
        self._validate_identification_options()

        if self._default_ai_channels and self.channels == ["A0"]:
            self.channels = ["ai0"]
        if self._default_ao_channels and self.ao_channels == ["D9"]:
            self.ao_channels = ["ao0"]

        self._run_folder = None
        self._check_path()
        if not self._prepare_pareto_curve("nidaq"):
            return
        if self.automatic_prbs and not self._automatic_prbs_preflight(self.ts):
            return
        self.identification_record = None
        self.cycles = self._prbs_sample_count(self.ts)

        signal_finale = self._excitation(self.ts)

        self.title = "PYDAQ - System Identification — Data Collection (NIDAQ)"
        if self.automatic_prbs:
            self.title = (
                f"Automatic PRBS — {self.prbs_design.duration:.4g} s (NI-DAQ)"
                if self.plot_mode == "end"
                else f"Automatic PRBS — Collecting {self.prbs_design.duration:.4g} s (NI-DAQ)"
            )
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
            with self._recording_destination():
                # Saving time_var and data
                self._save_data(self.time_var, "time.dat", raise_on_error=True)
                self._save_data(self.input_time, "input_time.dat", raise_on_error=True)
                self.ni_timing.save(self.path, self.time_var, self.cycles)
                self._save_data(self.inp_read, "input.dat", raise_on_error=True)
                self._save_data(self.out_read, "output.dat", raise_on_error=True)
                if self.excitation_waveform is None:
                    self._save_prbs_record(len(self.out_read))
                else:
                    requested = self.excitation_waveform.values[: len(self.time_var)]
                    self._save_excitation_record(
                        self.time_var, requested, self.inp_read, self.out_read, self.ts
                    )
            print("\n[PYDAQ] Data saved ...")

        # Plot at the end if requested
        if self.plot_mode == "end" and len(self.time_var) > 0:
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
                y2_label="Input",
            )
            self._show_final_plot()

        issue = self.ni_timing.analysis_issue(self.time_var, self.cycles)
        if issue:
            self.identification_error = issue
            warnings.warn(self.identification_error, stacklevel=2)
            return
        self._try_identify(self.inp_read, self.out_read)

    def _results_warning(self, recording_warning, yhat):
        """Join the recording and the free-run warnings, or None when there is nothing to say."""
        notes = [recording_warning]
        if not np.all(np.isfinite(yhat)):
            notes.append(
                "The model diverges in the free-run simulation, so its metrics are not finite. "
                "Review the lags, the degree and the excitation."
            )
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
        industrial = getattr(self, "industrial_timing", None)
        if industrial is not None:
            times = self.time_var[start:end]
            if (
                len(times) > 1
                and industrial.to_timing_summary(times)["regular"]
                and not industrial.analysis_issue()
            ):
                return float(np.median(np.diff(times))), "industrial polling timestamps"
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
        basis = model.basis_function
        name = getattr(basis, "label", type(basis).__name__)
        if (
            self.basis != "polynomial"
            or name in ("Fourier", "Bilinear", *UNIVARIATE_SYMBOLS)
            or basis.degree != 1
        ):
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
    def _univariate_results(model, rows):
        basis = model.basis_function
        basis_name = getattr(basis, "label", type(basis).__name__)
        selected = model.pivv[: model.n_terms]
        offsets = int(basis.include_bias)
        if basis.ensemble:
            offsets += model.regressor_code.shape[0] // (basis.degree + 1)
        if len(selected) != len(rows) or any(
            col < 0 or col >= len(model.regressor_code) for col in selected
        ):
            raise ValueError(f"SysIdentPy returned an inconsistent {basis_name} regressor map.")
        display_rows, html = [], []
        equations = ["Mathematical Model"]
        for index, (column, (regressor, coefficient, err)) in enumerate(zip(selected, rows)):
            term = regressor.strip()
            latex = term
            if column >= offsets:
                order = (column - offsets) % basis.degree + 1
                variable = term.split("^", 1)[0]
                symbol = UNIVARIATE_SYMBOLS[basis_name]
                index_text = str(order)
                latex_variable = variable
                if basis_name == "Bernstein":
                    channel = int(variable.startswith("x"))
                    lower, span = basis.lower[channel], basis.span[channel]
                    index_text += f",{basis.degree}"
                    latex_variable = rf"\operatorname{{clip}}\left(\frac{{{variable}-({lower:.8g})}}{{{span:.8g}}},0,1\right)"
                    variable = f"clip(({variable} − {lower:.8g}) / {span:.8g}, 0, 1)"
                term = f"{basis_name} {symbol}{index_text}({variable})"
                latex = rf"{symbol}_{{{index_text}}}\left({latex_variable}\right)"
            display_rows.append([term, coefficient, err])
            value = float(coefficient)
            prefix = "y[k] = " if index == 0 else "+ " if value >= 0 else ""
            expression = f"{prefix}{value:.8g} × {term}"
            equations.append(rf"${prefix}{value:.8g}\,{latex}$")
            html.append(expression)
        return display_rows, equations, html

    @staticmethod
    def _fourier_results(model, rows):
        basis = model.basis_function
        width = 2 * basis.n + int(basis.ensemble)
        count, remainder = divmod(len(model.regressor_code), width)
        selected = model.pivv[: model.n_terms]
        if (
            remainder
            or len(selected) != len(rows)
            or any(index < 0 or index >= count * width for index in selected)
        ):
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
                latex = (
                    rf"\{function}\left(\frac{{2\pi\,{harmonic + 1}}}{{{period}}}\,{latex}\right)"
                )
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
                model_string += f"{float(r[ind, 1]):.4f}"
            else:
                model_string += f"{float(r[ind, 1]):.4f}*{r[ind, 0]}"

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

    def system_identification_backend(self, backend, ai_tags, ao_tags, *, interlock=None):
        """Run excitation + system identification over any ``DeviceBackend``."""
        from pydaq.backends.runner import (
            run_polling_io_experiment,
            validate_waveform,
        )
        from pydaq.utils.industrial_session import run_session, save_run

        ai_list, ao_list = list(ai_tags), list(ao_tags)
        self._validate_identification_options()
        self.identification_error = self.acquired_model = self.timing = self.ni_timing = None
        self.channels = [t.name for t in ai_list]
        self.ao_channels = [t.name for t in ao_list]
        self._industrial_io = (backend, ai_list, ao_list, interlock)
        self._run_folder = None
        if not ai_list or not ao_list:
            raise ValueError("Select a process input and actuator")
        if not self._prepare_pareto_curve("industrial"):
            return False
        if self.automatic_prbs and not self._automatic_prbs_preflight(self.ts, industrial=True):
            return False
        if self.automatic_prbs:
            self.ts = self.prbs_design.sample_period
        self.cycles = self._prbs_sample_count(self.ts)
        wave_2d = validate_waveform(self._excitation(self.ts), ao_list)
        all_ch = [t.name for t in ai_list] + [t.name for t in ao_list]
        buffer = GrowableChannelBuffer(all_ch)
        timing_holder = []

        def _worker(buf, stop_ev):
            timing = run_polling_io_experiment(
                backend,
                ai_list,
                ao_list,
                wave_2d,
                ts=self.ts,
                buffer=buf,
                stop_event=stop_ev,
                interlock=interlock,
            )
            timing_holder.append(timing)

        finish = run_session(self, _worker, buffer, "System Identification", ai_list, ao_list)
        t_arr, d_map = buffer.snapshot()
        self.time_var = t_arr.tolist()
        self.input_data = {t.name: d_map[t.name].tolist() for t in ao_list}
        self.output_data = {t.name: d_map[t.name].tolist() for t in ai_list}
        self.industrial_timing = timing_holder[0] if timing_holder else None
        self.cycles = len(t_arr)
        self.inp_read = self.input_data[self.ao_channels[0]]
        self.out_read = self.output_data[self.channels[0]]
        self.input_time = self.industrial_timing.input_times
        save_run(
            self,
            "system_identification",
            t_arr,
            len(wave_2d),
            inputs=self.input_data,
            outputs=self.output_data,
            extra_files={"input_time": self.input_time},
            destination=self._run_folder,
        )
        if (
            self.save
            and len(t_arr)
            and getattr(self, "saved_time_file", None)
            and not self.save_errors
        ):
            from .utils.static_identification import identification_units

            mv_unit, pv_unit = identification_units(self)
            try:
                save_timing_json(
                    self.path, {"engineering_units": {"input": mv_unit, "output": pv_unit}}
                )
                self._save_prbs_record(self.cycles)
                if self.excitation_waveform is not None and len(ai_list) == len(ao_list) == 1:
                    self._save_excitation_record(
                        t_arr, wave_2d[: self.cycles, 0], self.inp_read, self.out_read, self.ts
                    )
            except (OSError, ValueError) as exc:
                self.save_errors.append(str(exc))
                warnings.warn(
                    f"Could not save industrial identification metadata: {exc}", stacklevel=2
                )
        finish()
        if len(ai_list) != 1 or len(ao_list) != 1:
            self.identification_error = (
                "Automatic identification requires one input and one output."
            )
        elif self.industrial_timing.stale_ratio > 0.25 or any(
            self.industrial_timing.quality_counts.get(q) for q in ("bad", "disconnected")
        ):
            self.identification_error = self.industrial_timing.analysis_issue()
        elif self.cycles <= max(self.out_lag, self.inp_lag) + 4:
            self.identification_error = "Too few usable samples."
        else:
            self._try_identify(
                np.asarray(self.inp_read)[:, None], np.asarray(self.out_read)[:, None]
            )
        if self.identification_error:
            warnings.warn(self.identification_error, stacklevel=2)
        return True

    system_identification_opcua = system_identification_backend
    system_identification_modbus = system_identification_backend

    def get_model_arduino(self):
        from ._compat import deprecated

        deprecated(
            "GetModel.get_model_arduino", "SystemIdentification.system_identification_arduino"
        )
        return self.system_identification_arduino()

    def get_model_nidaq(self):
        from ._compat import deprecated

        deprecated("GetModel.get_model_nidaq", "SystemIdentification.system_identification_nidaq")
        return self.system_identification_nidaq()
