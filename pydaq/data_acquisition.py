import time
import warnings

import numpy as np
import serial
import serial.tools.list_ports

from pydaq.utils.arduino_blocks import adc_scan_floor, profiled_stream_command, require_adc_profile
from pydaq.utils.arduino_protocol import encode_stop, stream_period_us
from pydaq.utils.base import (
    FIRMWARE_MISSING,
    Base,
    get_default_desktop_path,
    nidaqmx,
)
from pydaq.utils.nidaq_engine import configure_ai_continuous, read_ai_chunk
from pydaq.utils.nidaq_timing import NITiming
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer, StatefulDigitalFilter
from pydaq.utils.timing import compute_chunk_size, sample_count


class DataAcquisition(Base):
    """
    Class able to get data from data acquisition boards using (or not) a graphical interface (GUI)

    :author: Samir Angelo Milani Martins
         - https://www.samirmartins.com.br
         - https://www.github.com/samirmartins/

    :params:
        device: nidaq device from where data will be collected. Example: 'Dev1'
        channels: list of channels from where data will be collected. Example: ['ai0', 'ai1'] or ['A0', 'A1']
        terminal: 'Diff', 'RSE' or 'NRSE'
        com: arduino COM port. Example: 'COM1'
        ts: sample period, in seconds.
        session_duration: session duration, in seconds.
        save: if True, saves data in path defined by path.
        path: where data will be saved.
        plot_mode: 'realtime', 'end', or 'no'.
    """

    def __init__(
        self,
        device="Dev1",
        channels=None,
        terminal="Diff",
        com="COM1",
        ts=0.05,
        session_duration=10.0,
        save=True,
        plot_mode="no",  # Options: "realtime", "end", "no"
        adc_profile="precision",
    ):
        super().__init__()
        self.device = device
        self.adc_profile = adc_profile
        self.ts = ts
        self.session_duration = session_duration
        self.save = save
        self.acquisition_error = None
        self.plot_mode = plot_mode
        self._default_channels = channels is None
        if channels is None:
            self.channels = ["A0"] if device == "Arduino" else ["ai0"]
        else:
            self.channels = channels

        # Terminal configuration
        self.terminal = self.term_map[terminal]

        # Initializing variables
        self.data = []
        self.data_filtered = []
        self.time_var = []
        self.coeffs = []

        # Gathering nidaq info
        self._nidaq_info()

        # Error flags
        self.error_path = False

        # COM ports
        self.com_ports = [i.description for i in serial.tools.list_ports.comports()]
        self.com_port = com  # Default COM port

        # Plot title
        self.title = None

        # Plot legend
        self.legend = ["Input"]

        # Defining default path
        self.path = get_default_desktop_path()

        # Arduino ADC resolution (in bits)
        self.arduino_ai_bits = 10

        # Arduino analog input max and min
        self.ard_ai_max, self.ard_ai_min = 5, 0

        # Value per bit - Arduino
        self.ard_vpb = (self.ard_ai_max - self.ard_ai_min) / ((2**self.arduino_ai_bits) - 1)

        # Session control flags
        self.acquisition_running = False
        self.plot_closed_by_user = False
        self._session = None

    def _on_plot_close(self, event):
        """Event handler for plot window closure."""
        print("\n[PYDAQ] Plot window closed by user. Initiating shutdown...")
        self.acquisition_running = False
        self.plot_closed_by_user = True
        if self._session is not None:
            self._session.request_stop()

    def _acquisition_worker_nidaq(self, buffer, stop_event, filt, filt_buffer):
        """Acquire hardware-timed NI-DAQ chunks on a worker thread and write to the streaming buffer."""
        st_worker = None
        num_cycles_performed = 0
        task = None

        try:
            self.ni_timing = NITiming(self.device, self.ts, self.channels)
            task = nidaqmx.Task()
            channel_str = ",".join([f"{self.device}/{ch}" for ch in self.channels])
            task.ai_channels.add_ai_voltage_chan(channel_str, terminal_config=self.terminal)

            n_channels = len(self.channels)
            fs = 1.0 / self.ts
            hw_timed = configure_ai_continuous(task, fs=fs)
            if hw_timed:
                task.start()
                fs = self.ni_timing.start_clock(task)

            st_worker = time.perf_counter()
            self.st_worker = st_worker

            while num_cycles_performed < self.cycles:
                if stop_event.is_set() or not self.acquisition_running:
                    break

                remaining = self.cycles - num_cycles_performed
                if hw_timed:
                    chunk_n = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
                    arr = read_ai_chunk(task, chunk_n, n_channels)
                    n_got = arr.shape[1]
                    t_chunk = self.ni_timing.scans(task, n_got)
                    ch_data = {ch: arr[i] for i, ch in enumerate(self.channels)}
                    if filt is not None and filt_buffer is not None:
                        filt_vals = {ch: filt.filter_chunk(ch, ch_data[ch]) for ch in self.channels}
                        filt_buffer.append_chunk(t_chunk, filt_vals)
                    buffer.append_chunk(t_chunk, ch_data)
                    num_cycles_performed += n_got

                    self._pace_chunks(st_worker, self.ni_timing.position, stop_event, rate=fs)
                else:
                    temp = task.read()
                    time_now = time.perf_counter() - st_worker
                    if n_channels == 1:
                        temp = [temp]
                    ch_data = {ch: temp[i] for i, ch in enumerate(self.channels)}
                    if filt is not None and filt_buffer is not None:
                        filt_vals = {
                            ch: float(filt.filter_chunk(ch, [ch_data[ch]])[0])
                            for ch in self.channels
                        }
                        filt_buffer.append_sample(time_now, filt_vals)
                    buffer.append_sample(time_now, ch_data)
                    num_cycles_performed += 1

                    wait_time = (st_worker + num_cycles_performed * self.ts) - time.perf_counter()
                    if wait_time > 0:
                        stop_event.sleep(wait_time)
                    else:
                        self.ni_timing.host_overruns += 1
                        warnings.warn(
                            "[PYDAQ] Host missed a sampling deadline. Check the recorded intervals.",
                            stacklevel=2,
                        )
        except Exception as err:
            if self.ni_timing:
                self.ni_timing.error = str(err)
            warnings.warn(
                f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}", stacklevel=2
            )
        finally:
            if task is not None:
                try:
                    task.stop()
                except Exception:
                    pass
                try:
                    task.close()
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
                print(
                    "\n[PYDAQ] Thread finished before acquisition started (Configuration blocked)."
                )

    def _continuous_blocks(self, session, period, buffer, stop_event, filt, filt_buffer):
        from pydaq.utils.arduino_blocks import (
            begin_blocks,
            negotiate_link,
            read_blocks,
            stream_ceiling,
            verify_stream_link,
        )
        from pydaq.utils.arduino_calibration import preferred_link, settings, warn_if_fast
        from pydaq.utils.arduino_protocol import negotiate_timing
        from pydaq.utils.streaming import BoardTime

        config = settings(
            self.ser, session.board, session.channels, [], None, self.adc_profile, "acquisition"
        )
        plain = filt is None and self.plot_mode != "realtime"
        ceiling = stream_ceiling(session.board, len(self.channels), period)
        if plain:
            ceiling = min(ceiling, preferred_link(config))
        for note in verify_stream_link(self.ser, self.channels[0], stop_event.is_set, ceiling):
            warnings.warn(note, stacklevel=2)
        if stop_event.is_set():
            return
        session = negotiate_timing(self.ser, self.channels)
        baud = negotiate_link(self.ser, session, ceiling)
        if plain:
            warn_if_fast(dict(config, baud=baud), period * session.tick_us)
        self.cycles = sample_count(self.session_duration, period * session.tick_us / 1e6)
        parser = begin_blocks(
            self.ser,
            session,
            self.channels,
            period,
            self.adc_profile,
            baud,
            vref=self.ard_ai_max - self.ard_ai_min,
            adc_max=2**self.arduino_ai_bits - 1,
        )
        self.timing = BoardTime(parser, self.channels, self.ts, period)
        self.st_worker = time.perf_counter()
        for start, block in read_blocks(self.ser, parser, stop_event.is_set):
            block = block[: self.cycles - start]
            ticks = np.arange(start, start + len(block), dtype=np.int64) * period
            values = {}
            for ch, pin in zip(self.channels, parser.channels):
                col = parser.order.index(pin)
                self.timing.ticks[ch].frombytes((ticks + col * parser.spacing).tobytes())
                values[ch] = block[:, col]
            t = ticks * parser.tick_us / 1e6
            if filt is not None and filt_buffer is not None:
                filt_buffer.append_chunk(
                    t, {ch: filt.filter_chunk(ch, v) for ch, v in values.items()}
                )
            buffer.append_chunk(t, values)
            if buffer.count >= self.cycles or not self.acquisition_running:
                break

    def _acquisition_worker_arduino(self, buffer, stop_event, filt, filt_buffer):
        """Acquire hardware-timed Arduino PYDAQ3 binary frames on a worker thread."""
        num_cycles_performed = 0
        st_worker = None
        warned_checksum = False

        try:
            self._open_serial()
            if not self._verify_arduino_firmware():
                self.ser.close()
                warnings.warn(FIRMWARE_MISSING, stacklevel=2)
                return

            fs = 1.0 / self.ts
            require_adc_profile(self.ser, self.adc_profile)
            if getattr(self.ser, "pydaq4", False):
                from pydaq.utils.arduino_blocks import scan_period
                from pydaq.utils.arduino_protocol import (
                    BAUD_RATE_V2,
                    min_stream_period_us,
                    negotiate_timing,
                )

                session = negotiate_timing(self.ser, self.channels)
                # Equal-slot blocks space channels by Ts / N; keep them for single-channel
                # or sub-millisecond multi-channel streams that per-scan mode cannot sustain.
                use_blocks = len(self.channels) == 1 or round(self.ts * 1e6) < min_stream_period_us(
                    len(self.channels), "acquisition", session.board, baud=BAUD_RATE_V2
                )
                actual = (
                    scan_period(
                        self.ts * 1e6, len(self.channels), session.tick_us, self.adc_profile
                    )
                    if use_blocks
                    else None
                )
                if actual is not None:
                    programmed = actual * session.tick_us
                    if abs(programmed - self.ts * 1e6) >= 0.5:
                        warnings.warn(
                            f"PYDAQ4 programmed {programmed:.6g} µs to use equal ADC slots.",
                            stacklevel=2,
                        )
                    self._continuous_blocks(session, actual, buffer, stop_event, filt, filt_buffer)
                    st_worker = self.st_worker
                    num_cycles_performed = buffer.count
                    return
            period_us = stream_period_us(self.ts, len(self.channels))
            ch_indices = [int(ch.replace("A", "")) for ch in self.channels]
            parser = self._board_time(
                self.channels,
                period_us,
                vref=self.ard_ai_max - self.ard_ai_min,
                adc_max=(2**self.arduino_ai_bits) - 1,
            )

            stream_period_us(self.ts, len(self.channels), "acquisition", parser.board)
            frame_len = parser.size
            self.ser.reset_input_buffer()
            self.ser.write(
                profiled_stream_command(self.ser, self.timing, ch_indices, self.adc_profile)
            )

            st_worker = time.perf_counter()
            self.st_worker = st_worker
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
                        "[PYDAQ] Data parsing error: Corrupted binary frame received from Arduino (checksum mismatch).",
                        stacklevel=2,
                    )

                if not frames:
                    empty_reads += 1
                    if empty_reads >= 5:
                        parser.timeouts += 1
                        warnings.warn(
                            "[PYDAQ] Timeout waiting for binary data frames from Arduino.",
                            stacklevel=2,
                        )
                        break
                    continue
                empty_reads = 0

                last = frames[-1][0]
                frames = [f for f in frames if f[0] < self.cycles]
                t_chunk = self.timing.extend(frames)
                ch_data = {
                    ch: np.array([f[1][idx] for f in frames], dtype=np.float64)
                    for ch, idx in zip(self.channels, ch_indices)
                }
                if filt is not None and filt_buffer is not None and self.timing.valid:
                    filt_vals = {ch: filt.filter_chunk(ch, ch_data[ch]) for ch in self.channels}
                    filt_buffer.append_chunk(t_chunk, filt_vals)
                buffer.append_chunk(t_chunk, ch_data)
                num_cycles_performed = min(last + 1, self.cycles)

                self._pace_chunks(st_worker, num_cycles_performed, stop_event)

            self._warn_stream_problems(parser)
        except serial.SerialException as e:
            warnings.warn(
                f"[PYDAQ] Hardware error: Failed to open serial port {self.com_port}. Details: {e}",
                stacklevel=2,
            )
            self.acquisition_running = False
        finally:
            if self.timing:
                self.timing.complete = buffer.count == self.cycles
            if hasattr(self, "ser") and self.ser.is_open:
                try:
                    self.ser.write(encode_stop())
                    if getattr(self.ser, "pydaq4", False):
                        self.ser.flush()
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
                print(
                    "\n[PYDAQ] Thread finished before acquisition started (Configuration blocked)."
                )

    def _collect_acquisition_results(self, buffer, filt_buffer, has_filter):
        self.time_var, self.data = buffer.to_dict_lists()
        if self.timing:
            self.time_var = self.timing.columns(buffer.count)
            if has_filter and not self.timing.valid:
                warnings.warn(
                    "Irregular Arduino data. Uniform filtering disabled for this recording.",
                    stacklevel=2,
                )
                filt_buffer = None
        if self.ni_timing and self.ni_timing.channel_interval_s:
            columns = self.ni_timing.columns(self.time_var[self.channels[0]])
            self.time_var = {ch: values.tolist() for ch, values in columns.items()}
        if self.ni_timing and (
            self.ni_timing.dropped
            or self.ni_timing.error
            or (has_filter and not self.ni_timing.regular(self.time_var[self.channels[0]]))
        ):
            warnings.warn(
                "Incomplete or irregular NI-DAQ stream. Check the recorded intervals before analysis.",
                stacklevel=2,
            )
            filt_buffer = None
        if filt_buffer is not None and filt_buffer.count > 0:
            _, self.data_filtered = filt_buffer.to_dict_lists()

    def _save_acquisition_results(self):
        print("\n[PYDAQ] Saving data ...")
        self._new_run_folder("data_acquisition")
        self._save_data(self.time_var, "time.dat")
        if self.timing:
            self.timing.save(self.path)
        if self.ni_timing:
            self.ni_timing.save(self.path, self.time_var[self.channels[0]], self.cycles)
        self._save_data(self.data, "data.dat")
        if any(self.data_filtered.values()):
            self._save_data(self.data_filtered, "data_filtered.dat")
        if len(self.coeffs) > 0:
            if isinstance(self.coeffs, tuple) and len(self.coeffs) == 2:
                b, a = (np.asarray(v).ravel().tolist() for v in self.coeffs)
                b.extend([0.0] * (len(a) - len(b)))
                self._save_data({"b_coeffs": b, "a_coeffs": a}, "filter_coeffs.dat")
            else:
                self._save_data({"coeffs": np.array(self.coeffs).tolist()}, "filter_coeffs.dat")
        if not self.save_errors:
            print(f"\n[PYDAQ] Data saved to {self.path} ...")

    def _run_acquisition(self, worker_method, realtime_title, end_title, filter_coefs=None):
        """Shared orchestrator for NI-DAQ and Arduino acquisition sessions."""
        self.acquisition_error = None
        self.data = {ch: [] for ch in self.channels}
        self.time_var = {ch: [] for ch in self.channels}
        self.data_filtered = {ch: [] for ch in self.channels}

        has_filter = filter_coefs is not None and (
            isinstance(filter_coefs, tuple) or len(filter_coefs) > 0
        )
        self.coeffs = filter_coefs if has_filter else []
        filt = StatefulDigitalFilter(filter_coefs) if has_filter else None

        self.acquisition_running = True
        self.plot_closed_by_user = False

        self._check_path()
        self.timing = None
        self.ni_timing = None
        period = (
            round(self.ts * 1e6) / 1e6
            if worker_method == self._acquisition_worker_arduino
            else self.ts
        )
        self.cycles = sample_count(self.session_duration, period)

        print("\n[PYDAQ] Running Data Acquisition...")

        capacity = max(64, min(self.cycles + 16, 16384))
        buffer = GrowableChannelBuffer(self.channels, initial_capacity=capacity)
        filt_buffer = (
            GrowableChannelBuffer(self.channels, initial_capacity=capacity) if has_filter else None
        )

        if self.plot_mode == "realtime":
            self.title = realtime_title
            self._start_updatable_plot(title_str=self.title)
            self._connect_plot_close(self._on_plot_close)

        def _on_plot(t_arr, d_map):
            if self.fig is not None and session.plot_slice.step:
                self.fig.plot_slice = session.plot_slice
            if self.ni_timing:
                x_dict = self.ni_timing.columns(t_arr)
            else:
                x_dict = (
                    self.timing.columns(len(t_arr), session.plot_slice)
                    if self.timing
                    else {ch: t_arr for ch in self.channels}
                )
            y2_dict = None
            if filt_buffer is not None and filt_buffer.count > 0:
                _, f_map = filt_buffer.snapshot(session.plot_slice)
                if (not self.timing or self.timing.valid) and not (
                    self.ni_timing and self.ni_timing.dropped
                ):
                    y2_dict = {ch: values[: len(t_arr)] for ch, values in f_map.items()}
            self._update_plot(
                x_dict,
                d_map,
                y2_values=y2_dict,
                y1_label="Original Data",
                y2_label="Filtered Data",
                channel_names=self.channels,
            )

        def _pump_events():
            if self.fig is not None:
                self.fig.process_events()

        session = AcquisitionSession(
            worker_fn=lambda buf, stop_ev: worker_method(buf, stop_ev, filt, filt_buffer),
            plot_mode=self.plot_mode,
            on_plot=_on_plot if self.plot_mode == "realtime" else None,
            process_events=_pump_events if self.plot_mode == "realtime" else None,
            plot_limit=8192 if worker_method == self._acquisition_worker_arduino else None,
            plot_interval_s=max(min(self.ts * 0.9, 0.1), 0.033),
        )
        self._session = session
        try:
            session.run(buffer)
        finally:
            self._session = None
            self.acquisition_running = False
        self.acquisition_error = session.worker_error

        self._collect_acquisition_results(buffer, filt_buffer, has_filter)
        if self.save and any(self.time_var.values()):
            self._save_acquisition_results()

        if self.plot_mode == "realtime" and self.acquisition_error and not buffer.count:
            self._close_plot_window()
        elif self.plot_mode == "realtime" and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remaining open. Close window manually to exit.")
            self._show_final_plot()

        if self.plot_mode == "end" and any(self.time_var.values()):
            print("\n[PYDAQ] Generating plot at the end of acquisition...")
            self.title = end_title
            self._start_updatable_plot(title_str=self.title)
            self._update_plot(
                self.time_var,
                self.data,
                y2_values=self.data_filtered if any(self.data_filtered.values()) else None,
                y1_label="Original Data",
                y2_label="Filtered Data",
                channel_names=self.channels,
            )
            self._show_final_plot()

        if self.plot_mode == "realtime" and self.plot_closed_by_user:
            self._close_plot_window()

        return len(next(iter(self.data.values()))) > 0 if self.data else False

    def data_acquisition_nidaq(self, filter_coefs=None):
        """Acquire data from NI-DAQ using the unified streaming session."""
        if not self._check_nidaq_availability():
            return False

        if self._default_channels and self.channels == ["A0"]:
            self.channels = ["ai0"]

        return self._run_acquisition(
            self._acquisition_worker_nidaq,
            realtime_title=f"PYDAQ - Data Acquisition. {self.device}, {self.channels}",
            end_title=f"PYDAQ - Final Data Acquisition: {self.device}, {self.channels}",
            filter_coefs=filter_coefs,
        )

    def data_acquisition_arduino(self, filter_coefs=None):
        """Acquire data from Arduino using the unified streaming session."""
        if self._default_channels and self.channels == ["ai0"]:
            self.channels = ["A0"]
        if round(self.ts * 1e6) < adc_scan_floor(self.adc_profile, len(self.channels)):
            raise ValueError(f"Sample period too short for the {self.adc_profile} ADC profile.")
        return self._run_acquisition(
            self._acquisition_worker_arduino,
            realtime_title=f"PYDAQ - Data Acquisition. Arduino, Port: {self.com_port}",
            end_title=f"PYDAQ - Final Data Acquisition: Arduino, Port: {self.com_port}",
            filter_coefs=filter_coefs,
        )

    def data_acquisition_backend(self, backend, tags, *, filter_coefs=None, interlock=None):
        """Acquire data from any ``DeviceBackend`` (OPC UA, Modbus, or plugin)."""
        from pydaq.backends.runner import (
            run_polling_acquisition,
        )
        from pydaq.utils.industrial_session import run_session, save_run

        tag_list = list(tags)
        self.channels = [t.name for t in tag_list]
        buffer = GrowableChannelBuffer(self.channels)
        self.coeffs = filter_coefs if filter_coefs is not None and len(filter_coefs) else []
        filt = StatefulDigitalFilter(self.coeffs) if len(self.coeffs) else None
        filt_buffer = GrowableChannelBuffer(self.channels) if filt is not None else None
        timing_holder = []

        def _worker(buf, stop_ev):
            timing = run_polling_acquisition(
                backend,
                tag_list,
                ts=self.ts,
                duration=self.session_duration,
                buffer=buf,
                stop_event=stop_ev,
                filt=filt,
                filt_buffer=filt_buffer,
                interlock=interlock,
            )
            timing_holder.append(timing)

        finish = run_session(
            self, _worker, buffer, "Data Acquisition", tag_list, filtered=filt_buffer
        )
        t_arr, d_map = buffer.snapshot()
        self.time_var = {ch: t_arr.tolist() for ch in self.channels}
        self.data = {ch: d_map[ch].tolist() for ch in self.channels}
        self.data_filtered = {}
        if filt_buffer is not None:
            _, f_map = filt_buffer.snapshot()
            self.data_filtered = {ch: f_map[ch].tolist() for ch in self.channels}

        self.industrial_timing = timing_holder[0] if timing_holder else None
        expected = sample_count(self.session_duration, self.ts)
        summary = self.industrial_timing.to_timing_summary(t_arr, expected=expected)
        if filt and not summary["regular"]:
            self.coeffs = []
            self.data_filtered = {}
            issue = self.industrial_timing.analysis_issue()
            warnings.warn(
                f"Filter disabled because measurements are irregular or stale: {issue or 'increase the sample period'}.",
                stacklevel=2,
            )
        extra = {}
        if self.data_filtered:
            from itertools import zip_longest

            extra["filter_coeffs"] = list(zip_longest(filt.b, filt.a, fillvalue=0.0))
        save_run(
            self,
            "data_acquisition",
            t_arr,
            expected,
            data=self.data,
            filtered=self.data_filtered,
            extra_files=extra,
        )
        finish()
        return True

    data_acquisition_opcua = data_acquisition_backend
    data_acquisition_modbus = data_acquisition_backend

    def get_data_arduino(self, filter_coefs=None):
        from ._compat import deprecated

        deprecated("GetData.get_data_arduino", "DataAcquisition.data_acquisition_arduino")
        return self.data_acquisition_arduino(filter_coefs=filter_coefs)

    def get_data_nidaq(self, filter_coefs=None):
        from ._compat import deprecated

        deprecated("GetData.get_data_nidaq", "DataAcquisition.data_acquisition_nidaq")
        return self.data_acquisition_nidaq(filter_coefs=filter_coefs)
