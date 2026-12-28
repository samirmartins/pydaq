import time
import warnings

import numpy as np
import serial
import serial.tools.list_ports
from scipy.signal import savgol_filter

from pydaq.utils.arduino_blocks import adc_scan_floor, excited_blocks, profiled_stream_command
from pydaq.utils.arduino_protocol import (
    BAUD_RATE_V2,
    MAX_PINS_PER_COMMAND,
    OutputSchedule,
    encode_stop,
    min_stream_period_us,
)
from pydaq.utils.base import (
    FIRMWARE_MISSING,
    Base,
    get_default_desktop_path,
    nidaqmx,
)
from pydaq.utils.nidaq_engine import (
    configure_ai_continuous,
    configure_ao_finite,
    read_ai_chunk,
    release_ao,
)
from pydaq.utils.nidaq_timing import NITiming
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer
from pydaq.utils.timing import compute_chunk_size, precise_sleep_until, sample_count

# Controller types by name; the position is the numeric code sent by the GUI
SINTONY_TYPES = ("P", "PI", "PID")


def format_pid_gains(kp, ki, kd):
    if kp <= 0:
        return "Tuning result unavailable"
    return f"Kp {kp:.6g} · Ki {ki:.6g} · Kd {kd:.6g}"


class OpenLoopExperiment(Base):
    """
     Class developed to construct Graphical User Interface for step
     response using arduino and NIDAQ boards

    :author: Samir Angelo Milani Martins
          - https://www.samirmartins.com.br
          - https://www.github.com/samirmartins/

     :params:
         device: nidaq default device.
         ao_channel: nidaq default analog output channel
         ai_channel: nidaq default analog input channel
         ts: sample period, in seconds.
         session_duration: session duration, in seconds.
         step_time: time when step will be applied, in seconds
         step_min: minimum step  value
         step_max: maximum step value
         terminal: 'Diff', 'RSE' or 'NRSE': terminal configuration (differential, referenced single ended or non-referenced single ended)
         plot: if True, plot data iteractively as they are sent/acquired


    """

    def __init__(
        self,
        device="Dev1",
        ao_channels=None,
        ai_channels=None,
        ts=0.05,
        session_duration=10.0,
        step_time=2.0,
        step_min=0,
        step_max=5,
        terminal="Diff",
        com="COM1",
        plot_mode="no",  # Options: "realtime", "end", "no"
        save=True,
        adc_profile="precision",
        input_signal=None,
    ):
        super().__init__()
        self.ts = ts
        self.adc_profile = adc_profile
        self.session_duration = session_duration
        self.plot_mode = plot_mode
        self.step_time = step_time
        self.device = device
        self.step_min = step_min
        self.step_max = step_max
        self.save = save
        self.input_signal = (
            None if input_signal is None else np.asarray(input_signal, dtype=np.float64).ravel()
        )

        # Terminal configuration
        self.terminal = self.term_map[terminal]

        # COM ports
        self.com_ports = [i.description for i in serial.tools.list_ports.comports()]
        self.com_port = com

        # Initializing variables
        self.time_var, self.input, self.output = [], [], []

        # Plot title
        self.title = None

        # Defining default path
        self.path = get_default_desktop_path()

        # Arduino ADC resolution (in bits)
        self.arduino_ai_bits = 10
        self.ard_ao_max, self.ard_ao_min = 5, 0
        self.ard_vpb = (self.ard_ao_max - self.ard_ao_min) / ((2**self.arduino_ai_bits) - 1)

        # Legends
        self.legend = ["Output", "Input"]

        self.calculate_pid = False  # Flag to enable calculation
        self.sintony_type = 0  # Tuning type: 'P', 'PI' or 'PID' (or 0, 1 or 2)
        self.pid_parameters = []  # To store the results [Kp, Ki, Kd]

        # Threading control flags and events
        self.acquisition_running = False
        self.plot_closed_by_user = False
        self._session = None

        # --- Channels (MIMO) ---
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

    # Handler for plot window closure
    def _on_plot_close(self, event):
        """Event handler for plot window closure."""
        print("\n[PYDAQ] Plot window closed by user. Initiating shutdown...")
        self.acquisition_running = False
        self.plot_closed_by_user = True
        if self._session is not None:
            self._session.request_stop()

    @staticmethod
    def _log_worker_summary(st_worker, num_cycles_performed):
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

    def _prepare_arduino_stimulus_and_stream(self, channels, ch_indices, output_groups):
        """Build Arduino stimulus waveform, negotiate timing, and start streaming."""
        fs = 1.0 / self.ts
        period_us = round(self.ts * 1e6)
        custom_stimulus = self.input_signal is not None
        if custom_stimulus:
            u_wave = np.asarray(self.input_signal, dtype=np.float64).ravel()[: self.cycles]
            if np.any(u_wave < 0.0) or np.any(u_wave > 5.0):
                self.arduino_step_state = "rejected"
                raise ValueError("[PYDAQ] Arduino stimulus values must be within [0, 5] V.")
            duty_arr = np.round(np.clip(u_wave / 5.0, 0.0, 1.0) * 255.0).astype(int)
            pwm = bool(np.any((duty_arr != 0) & (duty_arr != 255)))
        else:
            after_step = (
                np.arange(self.cycles, dtype=np.float64) * period_us >= float(self.step_time) * 1e6
            )
            u_wave = np.where(after_step, float(self.step_max), float(self.step_min))
            duty_arr = None
            pwm = any(v not in (0, 5) for v in (self.step_min, self.step_max))
        try:
            parser = self._board_time(channels, period_us, pwm=pwm)
            baud = getattr(parser, "baud", BAUD_RATE_V2)
            blocks = excited_blocks(
                self.ser, self.timing, self.ao_channels, self.adc_profile, pwm=pwm
            )
            minimum_ticks = min_stream_period_us(
                len(channels), "prbs" if custom_stimulus else "step", parser.board, baud=baud
            )
            if not blocks and self.timing.period < minimum_ticks:
                minimum_s = minimum_ticks * self.timing.tick_us / 1e6
                transport = "native USB CDC" if baud is None else f"{baud} baud"
                raise ValueError(
                    f"[PYDAQ] ts = {self.ts:g} s is too short for {len(channels)} Arduino channel(s) "
                    f"using {transport}: use ts >= {minimum_s:.6g} s (at most {1 / minimum_s:.2f} Hz)."
                    + getattr(self.timing, "pwm_hint", "")
                )
            command = (
                None
                if blocks
                else profiled_stream_command(self.ser, self.timing, ch_indices, self.adc_profile)
            )
        except ValueError:
            self.arduino_step_state = "rejected"
            raise
        parser = self.timing.parser

        if custom_stimulus:
            edge_indices = np.flatnonzero(np.diff(duty_arr, prepend=-1)).tolist()
            changes = [
                (int(idx), {ch: int(duty_arr[idx]) for ch in self.ao_channels})
                for idx in edge_indices
            ]
        else:
            step_idx = int(np.count_nonzero(~after_step))

            def _pins(volts):
                duty = int(np.clip((float(volts) / 5.0) * 255, 0, 255))
                return {ch: duty for ch in self.ao_channels}

            changes = [(0, _pins(u_wave[0]))]
            if 0 < step_idx < self.cycles:
                changes.append((step_idx, _pins(self.step_max)))
        schedule = OutputSchedule(
            (sample, {pin: values[pin] for pin in group})
            for sample, values in changes
            for group in output_groups
        )

        def _enqueue(next_sample):
            # Keep whole commands below the AVR RX buffer size between bursts.
            batch = bytearray()
            for line in schedule.next_commands(next_sample).splitlines(keepends=True):
                if batch and len(batch) + len(line) > 48:
                    self.ser.write(bytes(batch))
                    time.sleep(0.002)
                    batch.clear()
                batch.extend(line)
            if batch:
                self.ser.write(bytes(batch))

        self.ser.reset_input_buffer()
        if blocks:
            if custom_stimulus:
                blocks.start(self.ser, 0, 0, len(duty_arr), duties=duty_arr)
            else:
                blocks.start(
                    self.ser,
                    changes[0][1][self.ao_channels[0]],
                    changes[-1][1][self.ao_channels[0]],
                    changes[-1][0],
                )
        else:
            _enqueue(0)
            self.ser.write(command)

        return fs, parser, blocks, u_wave, duty_arr, changes, _enqueue

    def _finalize_arduino_step_worker(self, stop_event, buffer, st_worker, num_cycles_performed):
        if self.timing:
            self.timing.complete = buffer.count == self.cycles
        if self.arduino_step_state != "rejected":
            if self.timing and self.timing.valid and not self.arduino_step_error:
                self.arduino_step_state = "complete"
            elif stop_event.is_set() and not self.arduino_step_error:
                self.arduino_step_state = "cancelled"
            elif buffer.count:
                self.arduino_step_state = "incomplete"
        if hasattr(self, "ser") and self.ser.is_open:
            try:
                self.ser.write(encode_stop())
            except Exception:
                pass
            self.ser.close()
        self._log_worker_summary(st_worker, num_cycles_performed)

    def _step_response_worker_arduino(self, buffer, stop_event):
        """Acquire hardware-timed Arduino PYDAQ3 binary stream during step excitation."""
        channels = self.channels
        num_cycles_performed = 0
        st_worker = None
        warned_checksum = False
        ch_indices = [int(ch.replace("A", "")) for ch in channels]
        output_groups = [
            self.ao_channels[start : start + MAX_PINS_PER_COMMAND]
            for start in range(0, len(self.ao_channels), MAX_PINS_PER_COMMAND)
        ]
        try:
            self._open_serial()
            if not self._verify_arduino_firmware():
                self.ser.close()
                self.arduino_step_error = FIRMWARE_MISSING
                warnings.warn(FIRMWARE_MISSING, stacklevel=2)
                return

            fs, parser, blocks, u_wave, duty_arr, changes, _enqueue = (
                self._prepare_arduino_stimulus_and_stream(channels, ch_indices, output_groups)
            )
            frame_len = parser.size

            st_worker = time.perf_counter()
            self.st_worker = st_worker
            empty_reads = 0

            while num_cycles_performed < self.cycles:
                if stop_event.is_set() or not self.acquisition_running:
                    break

                if blocks:
                    frames = blocks.read(self.ser)
                else:
                    remaining = self.cycles - num_cycles_performed
                    chunk_target = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
                    waiting = getattr(self.ser, "in_waiting", 0) or 0
                    want_bytes = min(remaining * frame_len, max(chunk_target * frame_len, waiting))
                    frames = parser.feed(self.ser.read(want_bytes))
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
                        self.arduino_step_error = (
                            "Timeout waiting for binary data frames from Arduino."
                        )
                        warnings.warn(f"[PYDAQ] {self.arduino_step_error}", stacklevel=2)
                        break
                    continue
                empty_reads = 0

                last = frames[-1][0]
                frames = [f for f in frames if f[0] < self.cycles]
                samples = np.array([f[0] for f in frames], dtype=int)
                chunk_data = {"__input__": u_wave[samples]}
                for ch, idx in zip(channels, ch_indices):
                    chunk_data[ch] = np.array([f[1][idx] for f in frames], dtype=np.float64)
                times = self.timing.excitation(frames, u_wave, dict(changes), duties=duty_arr)
                buffer.append_chunk(times, chunk_data)
                num_cycles_performed = min(last + 1, self.cycles)
                if not blocks:
                    _enqueue(num_cycles_performed)
                self._pace_chunks(st_worker, num_cycles_performed, stop_event)
            self._warn_stream_problems(parser)
        except serial.SerialException as e:
            self.arduino_step_error = str(e) or type(e).__name__
            warnings.warn(
                f"[PYDAQ] Hardware error: Failed to open serial port {self.com_port}. Details: {e}",
                stacklevel=2,
            )
        except Exception as e:
            self.arduino_step_error = str(e) or type(e).__name__
            raise
        finally:
            self._finalize_arduino_step_worker(stop_event, buffer, st_worker, num_cycles_performed)

    def _run_step_session(self, worker_method, realtime_title, align_arduino=False):
        """Run a step response worker through AcquisitionSession and populate dicts."""
        self._tuning_curve = None
        self.time_var = {ch: [] for ch in self.channels}
        self.input = {ch: [] for ch in self.channels}
        self.output = {ch: [] for ch in self.channels}

        self.acquisition_running = True
        self.plot_closed_by_user = False

        self._check_path()
        self.timing = None
        self.ni_timing = None
        period = round(self.ts * 1e6) / 1e6 if align_arduino else self.ts
        if self.input_signal is not None:
            sig = np.asarray(self.input_signal, dtype=np.float64).ravel()
            if sig.size < 2 or not np.all(np.isfinite(sig)):
                raise ValueError("[PYDAQ] Input signal must contain at least 2 finite samples.")
            self.input_signal = sig
            self.cycles = int(sig.size)
        else:
            self.cycles = sample_count(self.session_duration, period)

        print("\n[PYDAQ] Running Open-Loop Experiment...")
        capacity = max(64, min(self.cycles + 16, 16384))
        buffer = GrowableChannelBuffer(["__input__", *self.channels], initial_capacity=capacity)

        if self.plot_mode == "realtime":
            self.title = realtime_title
            self._start_updatable_plot(title_str=self.title, show_pwm_axis=align_arduino)
            self._connect_plot_close(self._on_plot_close)

        def _on_plot(t_arr, d_map):
            inp_arr = d_map["__input__"]
            time_rt, output_rt, input_rt = {}, {}, {}
            initial = None
            if align_arduino:
                if len(t_arr) <= self.timing.first_pair:
                    return
                clocks = self.timing.columns(len(t_arr))
                applied, input_times = self.timing.pairs(len(t_arr))
            else:
                clocks = self.ni_timing.columns(t_arr)
                input_times = self.input_time[: len(t_arr)]
                if self.ni_timing.rate_hz is None:
                    initial = self.step_min
            for ch in self.channels:
                out_arr = d_map[ch]
                if align_arduino:
                    time_rt[ch] = clocks[ch][self.timing.first_pair :]
                    input_rt[ch] = applied
                    output_rt[ch] = out_arr[self.timing.first_pair :]
                else:
                    time_rt[ch] = clocks[ch]
                    input_rt[ch] = inp_arr
                    output_rt[ch] = out_arr
            self._update_plot(
                time_rt,
                output_rt,
                y2_values=input_rt,
                y2_times=input_times,
                y2_initial=initial,
                y1_label="Output",
                y2_label="Input",
                channel_names=self.channels,
                y2_channel_names=self.ao_channels,
            )

        def _pump_events():
            if self.fig is not None:
                self.fig.process_events()

        session = AcquisitionSession(
            worker_fn=worker_method,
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

        t_list, d_lists = buffer.to_lists()
        inp_list = d_lists["__input__"]
        if self.timing:
            self.time_var = self.timing.columns(len(t_list))
        elif self.ni_timing:
            self.time_var = {ch: t.tolist() for ch, t in self.ni_timing.columns(t_list).items()}
        for ch in self.channels:
            self.input[ch] = list(inp_list)
            self.output[ch] = d_lists[ch]

    def _report_tuning_issue(self, message):
        self.pid_tuning_notice = message
        warnings.warn(message, stacklevel=2)

    def _show_final_plot(self):
        if self.calculate_pid and self.pid_parameters and self.fig is not None:
            gains = next(iter(self.pid_parameters.values()))
            title = f"{self.title}<br><b>Ziegler–Nichols · {format_pid_gains(*gains)}</b>"
            plot = self.fig.plot_widget
            plot.set_panel_title("main", title)
            if self._tuning_curve is not None:
                plot.add_curve(
                    "main", "tan", label="Ziegler–Nichols tangent", color="#9a6718", dashed=True
                )
                self._plot_tuning_tangent(plot, *self._tuning_curve)
        super()._show_final_plot()

    @staticmethod
    def _plot_tuning_tangent(plot, time, tangent, response, step_time=None):
        low, high = sorted((response[0], response[-1]))
        low = max(low, tangent[0])
        high = min(high, tangent[-1])
        if low < high:
            bounds = [low, high]
            t_pts = np.interp(bounds, tangent, time)
            if step_time is not None and t_pts[0] < step_time < t_pts[1]:
                t_pts[0] = step_time
                bounds[0] = float(np.interp(step_time, time, tangent))
            plot.update_curve("tan", t_pts, bounds, track_time=False)

    def _validate_arduino_open_loop_config(self):
        if self._default_ai_channels and self.channels == ["ai0"]:
            self.channels = ["A0"]
        if self._default_ao_channels and self.ao_channels == ["ao0"]:
            self.ao_channels = ["D9"]

        if (
            self.calculate_pid
            and self.input_signal is None
            and (len(self.channels) != 1 or len(self.ao_channels) != 1)
        ):
            raise ValueError(
                "[PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI and 1 AO channel (SISO)."
            )

        if self.input_signal is not None:
            sig = np.asarray(self.input_signal, dtype=np.float64).ravel()
            if sig.size < 2 or not np.all(np.isfinite(sig)):
                raise ValueError("[PYDAQ] Input signal must contain at least 2 finite samples.")
            if np.any(sig < 0.0) or np.any(sig > 5.0):
                raise ValueError("[PYDAQ] Arduino stimulus values must be within [0, 5] V.")
        if (
            self.calculate_pid
            and isinstance(self.sintony_type, str)
            and self.sintony_type not in SINTONY_TYPES
        ):
            raise ValueError(
                f"[PYDAQ] Unknown sintony_type {self.sintony_type!r}: use 'P', 'PI' or 'PID'."
            )
        if not np.isfinite(self.ts) or not 0 < round(self.ts * 1e6) < 2**30:
            raise ValueError(
                "[PYDAQ] Arduino Open-Loop Experiment sample period is outside the timer range."
            )
        fastest_ticks = adc_scan_floor(self.adc_profile, len(self.channels))
        if round(round(self.ts * 1e6) / 0.95) < fastest_ticks:
            raise ValueError(
                f"[PYDAQ] ts = {self.ts:g} s is too short for Arduino Open-Loop Experiment."
            )

    def _run_arduino_pid_tuning(self, time_save, output_save, applied):
        transition = next(
            (stamp for index, stamp in self.timing.events if index > 0 or self.step_time == 0), None
        )
        if not self.timing.valid:
            self._report_tuning_issue(
                "PID tuning skipped: the recording is incomplete, irregular or has timing errors."
            )
            return
        if transition is None:
            self._report_tuning_issue("PID tuning skipped: the step transition was not confirmed.")
            return
        self.pid_parameters = {}
        for ch in self.channels:
            if len(time_save[ch]) < 3:
                self._report_tuning_issue(
                    "PID tuning skipped: fewer than three aligned measurements."
                )
                continue
            Kp, Ki, Kd, tangent_plot = self.get_parameters(
                time_save[ch],
                output_save[ch],
                transition / 1e6,
                self.sintony_type,
                applied[0] if self.step_time > 0 else self.step_min,
                applied[-1],
                ch,
            )
            if Kp > 0:
                self.pid_parameters[ch] = [Kp, Ki, Kd]
                if self.plot_mode != "no":
                    self._tuning_curve = (
                        time_save[ch],
                        tangent_plot,
                        output_save[ch],
                        transition / 1e6,
                    )

    def open_loop_experiment_arduino(self):
        """
        This method performs the step response using an Arduino board for given parameters.

        :example:
            open_loop_experiment_arduino()

        """
        self._validate_arduino_open_loop_config()

        self.arduino_step_state = "failed"
        self.arduino_step_error = None
        self.arduino_step_saved = False
        self.arduino_step_save_error = None
        self._run_step_session(
            self._step_response_worker_arduino,
            realtime_title=f"PYDAQ - Open-Loop Experiment (Arduino), Port: {self.com_port}",
            align_arduino=True,
        )

        self.pid_tuning_notice = None
        count = len(self.time_var[self.channels[0]])
        if self.calculate_pid:
            self.pid_parameters = {}
        if not self.timing or count <= self.timing.first_pair:
            if self.calculate_pid:
                self._report_tuning_issue("PID tuning skipped: no usable step measurements.")
            return
        applied, input_times = self.timing.pairs(count)
        time_save = {ch: self.time_var[ch][self.timing.first_pair :] for ch in self.channels}
        input_save = {ch: applied for ch in self.channels}
        output_save = {ch: self.output[ch][self.timing.first_pair :] for ch in self.channels}
        if self.save:
            try:
                folder_prefix = (
                    "open_loop_experiment" if self.input_signal is not None else "step_response"
                )
                self._new_run_folder(folder_prefix)
                self.timing.save(self.path)
                self._save_data(time_save, "time.dat", raise_on_error=True)
                self._save_data(input_save, "input.dat", raise_on_error=True)
                self._save_data(output_save, "output.dat", raise_on_error=True)
            except OSError as error:
                self.arduino_step_save_error = str(error)
                warnings.warn(
                    f"[PYDAQ] Could not save Arduino Open-Loop Experiment data: {error}",
                    stacklevel=2,
                )
            else:
                self.arduino_step_saved = True
                print(f"\n[PYDAQ] Data saved to {self.path} ...")

        if self.calculate_pid and self.input_signal is None:
            self._run_arduino_pid_tuning(time_save, output_save, applied)

        if self.plot_mode == "end" and any(self.time_var.values()):
            self.title = f"PYDAQ - Open-Loop Experiment: Arduino, Port: {self.com_port}"
            self._start_updatable_plot(title_str=self.title, show_pwm_axis=True)
            self._update_plot(
                time_save,
                output_save,
                y2_values=input_save,
                y2_times=input_times,
                y1_label="Output",
                y2_label="Input",
                channel_names=self.channels,
                y2_channel_names=self.ao_channels,
            )
            self._show_final_plot()

        if self.plot_mode == "realtime" and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remains open. Close window manually to exit.")
            self._show_final_plot()

        return

    def _run_nidaq_hw_step_loop(self, task_ai, clock, fs, n_ai, u_wave, buffer, stop_event):
        st_worker = time.perf_counter()
        num_cycles_performed = 0
        while num_cycles_performed < self.cycles:
            if stop_event.is_set() or not self.acquisition_running:
                break
            remaining = self.cycles - num_cycles_performed
            chunk_n = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
            arr = read_ai_chunk(task_ai, chunk_n, n_ai)
            n_got = arr.shape[1]
            start = num_cycles_performed
            end = start + n_got
            t_chunk = clock.paired_scans(task_ai, n_got)
            self.input_time.extend(t_chunk.tolist())
            chunk_data = {"__input__": u_wave[start:end]}
            for i, ch in enumerate(self.channels):
                chunk_data[ch] = arr[i]
            buffer.append_chunk(t_chunk, chunk_data)
            num_cycles_performed = end
            self._pace_chunks(st_worker, num_cycles_performed, stop_event, rate=fs)
        return st_worker, num_cycles_performed

    def _run_nidaq_sw_step_loop(
        self, task_ai, task_ao, clock, n_ai, n_ao, custom_stimulus, u_custom, buffer, stop_event
    ):
        from nidaqmx.constants import SampleTimingType

        task_ai.timing.samp_timing_type = SampleTimingType.ON_DEMAND
        clock.rate_hz = clock.channel_interval_s = None
        clock.source = "host read completion"
        clock.output_source = "host write completion"
        scan_times = np.arange(self.cycles, dtype=np.float64) / (1.0 / self.ts)
        step_idx = int(np.searchsorted(scan_times, self.step_time))

        def _write_ao(val):
            value = float(val)
            task_ao.write(value if n_ao == 1 else [value] * n_ao)

        initial_val = float(u_custom[0]) if custom_stimulus else float(self.step_min)
        _write_ao(initial_val)
        st_worker = time.perf_counter()
        sent_val, sent_time = initial_val, 0.0
        num_cycles_performed = 0
        for k in range(self.cycles):
            if stop_event.is_set() or not self.acquisition_running:
                break

            temp = task_ai.read()
            time_now = time.perf_counter() - st_worker
            # The DAC holds its level between writes.
            if custom_stimulus:
                desired_val = float(u_custom[k])
                if desired_val != sent_val:
                    _write_ao(desired_val)
                    sent_val = desired_val
                    sent_time = time.perf_counter() - st_worker
            elif k == step_idx and self.step_max != sent_val:
                _write_ao(self.step_max)
                sent_val = float(self.step_max)
                sent_time = time.perf_counter() - st_worker

            self.input_time.append(sent_time)
            if n_ai == 1:
                temp = [temp]

            num_cycles_performed += 1
            sample = {"__input__": sent_val}
            for i, ch in enumerate(self.channels):
                sample[ch] = temp[i]
            buffer.append_sample(time_now, sample)

            target = st_worker + (k + 1) * self.ts
            if time.perf_counter() > target:
                clock.host_overruns += 1
                warnings.warn(
                    "[PYDAQ] Host missed a sampling deadline. Check the recorded intervals.",
                    stacklevel=2,
                )
            else:
                precise_sleep_until(target, stop_event=stop_event)
        clock.paired = num_cycles_performed > 0
        if (
            not custom_stimulus
            and step_idx < num_cycles_performed
            and self.step_min != self.step_max
        ):
            reads = buffer.snapshot()[0]
            edge = self.input_time[step_idx]
            clock.paired = bool(
                reads[step_idx] <= edge
                and (step_idx + 1 == len(reads) or edge < reads[step_idx + 1])
            )
        return st_worker, num_cycles_performed

    def _step_response_worker_nidaq(self, buffer, stop_event):
        st_worker = None
        num_cycles_performed = 0
        n_ao = len(self.ao_channels)
        task_ao = None
        task_ai = None

        self.input_time = []
        self.ni_timing = NITiming(self.device, self.ts, self.channels)
        clock = self.ni_timing
        try:
            task_ao = nidaqmx.Task()
            task_ai = nidaqmx.Task()

            ao_channel_str = ",".join([f"{self.device}/{ch}" for ch in self.ao_channels])
            ai_channel_str = ",".join([f"{self.device}/{ch}" for ch in self.channels])

            custom_stimulus = self.input_signal is not None
            u_custom = None
            if custom_stimulus:
                u_custom = np.asarray(self.input_signal, dtype=np.float64).ravel()[: self.cycles]
                low = min(float(self.step_min), float(u_custom.min()))
                high = max(float(self.step_max), float(u_custom.max()))
                if low >= high:
                    low, high = max(-10.0, low - 0.5), min(10.0, high + 0.5)
            else:
                low, high = sorted((float(self.step_min), float(self.step_max)))
            task_ao.ao_channels.add_ao_voltage_chan(ao_channel_str, min_val=low, max_val=high)
            task_ai.ai_channels.add_ai_voltage_chan(ai_channel_str, terminal_config=self.terminal)

            n_ai = len(self.channels)
            fs = 1.0 / self.ts
            ai_hw = configure_ai_continuous(task_ai, fs)
            if ai_hw:
                fs = clock.start_clock(task_ai)
            ao_hw = ai_hw and configure_ao_finite(
                task_ao, fs, self.cycles, source=f"/{self.device}/ai/SampleClock"
            )

            u_wave = None
            if ao_hw:
                if custom_stimulus:
                    u_wave = u_custom
                else:
                    after_step = np.arange(self.cycles, dtype=np.float64) / fs >= float(
                        self.step_time
                    )
                    u_wave = np.where(after_step, float(self.step_max), float(self.step_min))
                ao_payload = u_wave if n_ao == 1 else np.tile(u_wave, (n_ao, 1))
                fs = clock.start_pair(task_ai, task_ao, ao_payload, require_trigger=True)
                ao_hw = fs is not None
                if not ao_hw:
                    task_ao.close()
                    task_ao = None
                    task_ao = nidaqmx.Task()
                    task_ao.ao_channels.add_ao_voltage_chan(
                        ao_channel_str, min_val=low, max_val=high
                    )

            if ao_hw:
                st_worker, num_cycles_performed = self._run_nidaq_hw_step_loop(
                    task_ai, clock, fs, n_ai, u_wave, buffer, stop_event
                )
            else:
                st_worker, num_cycles_performed = self._run_nidaq_sw_step_loop(
                    task_ai,
                    task_ao,
                    clock,
                    n_ai,
                    n_ao,
                    custom_stimulus,
                    u_custom,
                    buffer,
                    stop_event,
                )
        except Exception as err:
            clock.error = str(err)
            warnings.warn(
                f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}", stacklevel=2
            )
        finally:
            if task_ao is not None:
                release_ao(
                    task_ao,
                    [f"{self.device}/{ch}" for ch in self.ao_channels],
                    self.step_min,
                    self.step_max,
                )

            if task_ai is not None:
                try:
                    task_ai.stop()
                except Exception:
                    pass
                try:
                    task_ai.close()
                except Exception:
                    pass
            self._log_worker_summary(st_worker, num_cycles_performed)

    def open_loop_experiment_nidaq(self):
        """
        This method performs the step response using a NIDAQ board for given parameters.

        :example:
            open_loop_experiment_nidaq()

        """

        # --- NIDAQ SAFETY LOCK ---
        if not self._check_nidaq_availability():
            return

        if self._default_ai_channels and self.channels == ["A0"]:
            self.channels = ["ai0"]
        if self._default_ao_channels and self.ao_channels == ["D9"]:
            self.ao_channels = ["ao0"]

        # --- SISO SAFETY LOCK FOR PID TUNING ---
        if (
            self.calculate_pid
            and self.input_signal is None
            and (len(self.channels) != 1 or len(self.ao_channels) != 1)
        ):
            raise ValueError(
                "[PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI and 1 AO channel (SISO)."
            )
        if (
            self.calculate_pid
            and isinstance(self.sintony_type, str)
            and self.sintony_type not in SINTONY_TYPES
        ):
            raise ValueError(
                f"[PYDAQ] Unknown sintony_type {self.sintony_type!r}: use 'P', 'PI' or 'PID'."
            )

        self._run_step_session(
            self._step_response_worker_nidaq,
            realtime_title=f"PYDAQ - Open-Loop Experiment (NIDAQ), {self.device}",
            align_arduino=False,
        )

        transition = next(
            (
                stamp
                for value, stamp in zip(self.input[self.channels[0]], self.input_time)
                if value == self.step_max
            ),
            None,
        )
        if self.save and any(self.time_var.values()):
            print("\n[PYDAQ] Saving data ...")
            folder_prefix = (
                "open_loop_experiment" if self.input_signal is not None else "step_response"
            )
            self._new_run_folder(folder_prefix)
            self._save_data(self.time_var, "time.dat")
            self.ni_timing.step_time_s = transition if self.input_signal is None else None
            if self.input_signal is not None and self.ni_timing.rate_hz is None:
                levels = self.input[self.channels[0]]
                self.ni_timing.output_events_s = [
                    (i, stamp)
                    for i, stamp in enumerate(self.input_time)
                    if i == 0 or levels[i] != levels[i - 1]
                ]
            self.ni_timing.save(self.path, self.time_var[self.channels[0]], self.cycles)
            self._save_data(self.input, "input.dat")
            self._save_data(self.output, "output.dat")
            if not self.save_errors:
                print(f"\n[PYDAQ] Data saved to {self.path} ...")

        self.pid_tuning_notice = None
        if self.calculate_pid and self.input_signal is None:
            self.pid_parameters = {}

            times = self.time_var[self.channels[0]]
            issue = self.ni_timing.analysis_issue(times, self.cycles)
            if not issue and transition is None:
                issue = "the step transition was not recorded"
            if issue:
                self._report_tuning_issue(f"PID tuning skipped: {issue}.")

            for ch in self.channels if not issue else []:
                if len(self.time_var[ch]) < 3:
                    self._report_tuning_issue(
                        "PID tuning skipped: fewer than three aligned measurements."
                    )
                    continue

                channel_name = ch  # === NEW: for better error messages ===

                Kp, Ki, Kd, tangent_plot = self.get_parameters(
                    self.time_var[ch],
                    self.output[ch],
                    transition,
                    self.sintony_type,
                    self.step_min,
                    self.step_max,
                    channel_name,  # === NEW: pass channel name for better error messages ===
                )

                if Kp > 0:
                    self.pid_parameters[ch] = [Kp, Ki, Kd]
                    if self.plot_mode != "no":
                        self._tuning_curve = (
                            self.time_var[ch],
                            tangent_plot,
                            self.output[ch],
                            transition,
                        )

        if self.plot_mode == "end" and any(self.time_var.values()):
            self.title = "PYDAQ - Open-Loop Experiment (NIDAQ)"
            self._start_updatable_plot(title_str=self.title)
            self._update_plot(
                self.time_var,
                self.output,
                y2_values=self.input,
                y2_times=self.input_time,
                y2_initial=self.step_min if self.ni_timing.rate_hz is None else None,
                y1_label="Output",
                y2_label="Input",
                channel_names=self.channels,  # Ex: ["A0", "A1"]
                y2_channel_names=self.ao_channels,  # Ex: ["D8", "D9"]
            )
            self._show_final_plot()

        if self.plot_mode == "realtime" and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remains open. Close window manually to exit.")
            self._show_final_plot()

        return

    def get_parameters(
        self, time, system_value, step_time, type_sintony, min_val, max_val, channel_name
    ):
        time = np.array(time, dtype=float)
        system_value = np.array(system_value, dtype=float)

        n = len(system_value)
        if (
            n < 3
            or len(time) != n
            or not np.isfinite(time).all()
            or not np.isfinite(system_value).all()
            or np.any(np.diff(time) <= 0)
        ):
            print(
                f"\n[PYDAQ] Invalid sample values for channel {channel_name}. Sintony cannot be calculated correctly."
            )
            return 0, 0, 0, np.zeros_like(system_value, dtype=float)

        after = time >= step_time
        if not np.any(after):
            self._report_tuning_issue(
                "PID tuning skipped: no samples were recorded after the step."
            )
            return 0, 0, 0, np.full_like(system_value, system_value[0])

        baseline = np.min(system_value[after])
        system_value_normalized = system_value - baseline
        delta_y = system_value[-1] - system_value[0]
        delta_input = max_val - min_val
        if delta_y <= 0 or delta_input <= 0:
            self._report_tuning_issue("PID tuning skipped: no positive step response was measured.")
            return 0, 0, 0, np.full_like(system_value, baseline)
        k = delta_y / delta_input

        if n >= 5:
            # odd window, no longer than the data
            window_size = min(7, n if n % 2 == 1 else n - 1)
            max_derivative_idx, derivative = self.get_max_derivative_idx(
                time, system_value_normalized, step_time, window_size
            )
        else:
            derivative = np.gradient(system_value_normalized, time)
            max_derivative_idx = np.count_nonzero(~after) + np.argmax(derivative[after])

        time_inflection = time[max_derivative_idx]
        sys_inflection = system_value_normalized[max_derivative_idx]

        # Fit tangent line at the inflection point
        slope = derivative[max_derivative_idx]
        if not np.isfinite(slope) or slope <= 0:
            print(
                f"\n[PYDAQ] Invalid sample values for channel {channel_name}. Sintony cannot be calculated correctly."
            )
            return 0, 0, 0, np.full_like(system_value, baseline, dtype=float)

        intercept = sys_inflection - slope * time_inflection
        tangent_line = slope * time + intercept

        # Convert normalized tangent back to real scale
        tangent_line_real = tangent_line + baseline

        # Find L (delay) and T (time constant)
        # L is the time until the tangent crosses the y=0 axis
        L = -intercept / slope
        # T is the time the tangent takes to go from y=0 to y=delta_y
        T = delta_y / slope

        # L adjusted by the step time
        L_adjusted = L - step_time

        if (
            not np.isfinite(L_adjusted)
            or L_adjusted <= 0
            or not np.isfinite(T)
            or T <= 0
            or not np.isfinite(k)
            or k <= 0
        ):
            self._report_tuning_issue(
                "PID tuning skipped: the tangent does not give a valid positive process delay."
            )
            return 0, 0, 0, tangent_line_real

        type_sintony_code = (
            SINTONY_TYPES.index(type_sintony) if isinstance(type_sintony, str) else type_sintony
        )
        if type_sintony_code == 0:  # P
            Kp = T / (k * L_adjusted)
            Ki = 0
            Kd = 0
        elif type_sintony_code == 1:  # PI
            Kp = 0.9 * (T / (k * L_adjusted))
            Ti = L_adjusted / 0.3
            Ki = Kp / Ti
            Kd = 0
        else:  # PID
            Kp = 1.2 * (T / (k * L_adjusted))
            Ti = 2 * L_adjusted
            Ki = Kp / Ti
            Td = 0.5 * L_adjusted
            Kd = Kp * Td

        if (
            not (np.isfinite(Kp) and np.isfinite(Ki) and np.isfinite(Kd))
            or Kp <= 0
            or Ki < 0
            or Kd < 0
        ):
            print(
                f"\n[PYDAQ] Invalid sample values for channel {channel_name}. Sintony cannot be calculated correctly."
            )
            return 0, 0, 0, tangent_line_real

        ratio = L_adjusted / T
        progress = (system_value[after] - system_value[0]) / delta_y
        first_near_final = np.flatnonzero(progress >= 0.9)[0]
        if np.count_nonzero(progress[:first_near_final] >= 0.1) < 2:
            self._report_tuning_issue(
                "Ziegler–Nichols estimate: too few samples through the step transient; reduce the sample period."
            )
        elif not 0.1 <= ratio <= 1:
            self._report_tuning_issue(
                f"Ziegler–Nichols {channel_name}: L/T = {ratio:.3g} is outside the recommended range [0.1, 1]."
            )

        print(f"\n[PYDAQ] Gains: Kp={Kp:.4f}, Ki={Ki:.4f}, Kd={Kd:.4f}")

        return Kp, Ki, Kd, tangent_line_real

    def get_max_derivative_idx(self, time, system_value, step_time, window_size=7, polyorder=2):
        window_size = int(window_size)

        # Make sure window size is odd and at least 3
        if window_size % 2 == 0:
            window_size -= 1
        if window_size < 3:
            window_size = 3

        system_value_smooth = savgol_filter(system_value, window_size, polyorder)
        derivative = np.gradient(system_value_smooth, time)

        valid_indices = time >= step_time
        derivative_valid = derivative[valid_indices]

        if len(derivative_valid) == 0:
            return 0, derivative

        max_derivative_local_idx = np.argmax(derivative_valid)
        max_derivative_idx = np.where(valid_indices)[0][max_derivative_local_idx]

        return max_derivative_idx, derivative

    def open_loop_experiment_backend(self, backend, ai_tags, ao_tags, *, interlock=None):
        """Run an open-loop step or custom stimulus experiment over any ``DeviceBackend``."""
        from pydaq.backends.runner import (
            run_polling_io_experiment,
            validate_waveform,
        )
        from pydaq.utils.industrial_session import run_session, save_run

        ai_list, ao_list = list(ai_tags), list(ao_tags)
        n_cycles = sample_count(self.session_duration, self.ts)
        if self.input_signal is not None and np.size(self.input_signal) > 0:
            stim_1d = self.input_signal
        else:
            times_nom = np.arange(n_cycles, dtype=np.float64) * self.ts
            stim_1d = np.where(times_nom >= self.step_time, self.step_max, self.step_min)
        wave_2d = validate_waveform(stim_1d, ao_list)
        self.channels = [t.name for t in ai_list]
        self.ao_channels = [t.name for t in ao_list]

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

        finish = run_session(self, _worker, buffer, "Open Loop Experiment", ai_list, ao_list)
        t_arr, d_map = buffer.snapshot()
        self.time_var = {ch: t_arr.tolist() for ch in all_ch}
        self.input = {t.name: d_map[t.name].tolist() for t in ao_list}
        self.output = {t.name: d_map[t.name].tolist() for t in ai_list}
        self.industrial_timing = timing_holder[0] if timing_holder else None
        self.input_time = self.industrial_timing.input_times
        save_run(
            self,
            "open_loop_experiment",
            t_arr,
            len(wave_2d),
            inputs=self.input,
            outputs=self.output,
            extra_files={"input_time": self.input_time},
        )
        self.pid_parameters = {}
        self.pid_tuning_notice = None
        self._tuning_curve = None
        if self.calculate_pid and self.input_signal is None:
            self._tune_industrial_step(t_arr)
        finish()
        return True

    def _tune_industrial_step(self, times):
        applied = self.input[self.ao_channels[0]]
        index = next((i for i, v in enumerate(applied) if v != self.step_min), None)
        issue = self.industrial_timing.analysis_issue()
        if issue or index is None or len(times) < 3:
            self._report_tuning_issue(issue or "Insufficient measured step data.")
            return
        transition = self.input_time[index]
        for ch, values in self.output.items():
            kp, ki, kd, line = self.get_parameters(
                times, values, transition, self.sintony_type, self.step_min, applied[-1], ch
            )
            if kp > 0:
                self.pid_parameters[ch] = [kp, ki, kd]
                self._tuning_curve = (times, line, values, transition)

    open_loop_experiment_opcua = open_loop_experiment_backend
    open_loop_experiment_modbus = open_loop_experiment_backend

    def step_response_arduino(self):
        from ._compat import deprecated

        deprecated(
            "StepResponse.step_response_arduino", "OpenLoopExperiment.open_loop_experiment_arduino"
        )
        return self.open_loop_experiment_arduino()

    def step_response_nidaq(self):
        from ._compat import deprecated

        deprecated(
            "StepResponse.step_response_nidaq", "OpenLoopExperiment.open_loop_experiment_nidaq"
        )
        return self.open_loop_experiment_nidaq()
