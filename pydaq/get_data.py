import os
import time
import warnings
import numpy as np
import serial
import serial.tools.list_ports

from pydaq.utils.arduino_protocol import (
    BinaryFrameParser,
    channels_to_mask,
    encode_start_stream,
    encode_stop,
)
from pydaq.utils.base import get_default_desktop_path, Base, NIDAQ_AVAILABLE, TerminalConfiguration, nidaqmx
from pydaq.utils.nidaq_engine import configure_ai_continuous, read_ai_chunk
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer, StatefulDigitalFilter
from pydaq.utils.timing import compute_chunk_size


class GetData(Base):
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
        ts=0.5,
        session_duration=10.0,
        save=True,
        plot_mode="no",  # Options: "realtime", "end", "no"
    ):
        super().__init__()
        self.device = device
        self.ts = ts
        self.session_duration = session_duration
        self.save = save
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
            task = nidaqmx.Task()
            channel_str = ",".join([f"{self.device}/{ch}" for ch in self.channels])
            task.ai_channels.add_ai_voltage_chan(channel_str, terminal_config=self.terminal)

            n_channels = len(self.channels)
            fs = 1.0 / self.ts
            hw_timed = configure_ai_continuous(task, fs=fs)
            if hw_timed:
                task.start()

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
                    t_chunk = (num_cycles_performed + np.arange(n_got, dtype=np.float64)) * self.ts
                    ch_data = {ch: arr[i] for i, ch in enumerate(self.channels)}
                    if filt is not None and filt_buffer is not None:
                        filt_vals = {ch: filt.filter_chunk(ch, ch_data[ch]) for ch in self.channels}
                        filt_buffer.append_chunk(t_chunk, filt_vals)
                    buffer.append_chunk(t_chunk, ch_data)
                    num_cycles_performed += n_got

                    rem = (num_cycles_performed * self.ts) - (time.perf_counter() - st_worker)
                    if rem > 0:
                        stop_event.sleep(rem)
                    elif rem < -self.ts:
                        warnings.warn(
                            "[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat"
                        )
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
                        warnings.warn(
                            "[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat"
                        )
        except Exception as err:
            warnings.warn(f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}")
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
                print("\n[PYDAQ] Thread finished before acquisition started (Configuration blocked).")

    def _acquisition_worker_arduino(self, buffer, stop_event, filt, filt_buffer):
        """Acquire hardware-timed Arduino v2 binary frames on a worker thread."""
        num_cycles_performed = 0
        st_worker = None
        warned_checksum = False

        try:
            self._open_serial()
            if not self._verify_arduino_firmware():
                self.ser.close()
                warnings.warn(
                    "[PYDAQ] PyDAQ Firmware not detected on this board! Please go to the top menu and click on 'Arduino - Upload Firmware' to upload the correct code."
                )
                return

            fs = 1.0 / self.ts
            period_us = max(100, int(round(self.ts * 1e6)))
            ch_indices = [int(ch.replace("A", "")) for ch in self.channels]
            mask = channels_to_mask(ch_indices)
            frame_len = 6 + 2 * len(ch_indices)
            parser = BinaryFrameParser(
                vref=self.ard_ai_max - self.ard_ai_min,
                adc_max=(2**self.arduino_ai_bits) - 1,
            )

            self.ser.reset_input_buffer()
            self.ser.write(encode_start_stream(period_us, ch_indices))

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
                if not raw:
                    empty_reads += 1
                    if empty_reads >= 5:
                        warnings.warn("[PYDAQ] Timeout waiting for binary data frames from Arduino.")
                        break
                    continue
                empty_reads = 0

                frames = parser.feed(raw)
                if parser.checksum_errors > 0 and not warned_checksum:
                    warned_checksum = True
                    warnings.warn(
                        "[PYDAQ] Data parsing error: Corrupted binary frame received from Arduino (checksum mismatch)."
                    )

                if not frames:
                    continue

                if len(frames) > remaining:
                    frames = frames[:remaining]

                n_got = len(frames)
                t_chunk = (num_cycles_performed + np.arange(n_got, dtype=np.float64)) * self.ts
                ch_data = {
                    ch: np.array([f[1][idx] for f in frames], dtype=np.float64)
                    for ch, idx in zip(self.channels, ch_indices)
                }
                if filt is not None and filt_buffer is not None:
                    filt_vals = {ch: filt.filter_chunk(ch, ch_data[ch]) for ch in self.channels}
                    filt_buffer.append_chunk(t_chunk, filt_vals)
                buffer.append_chunk(t_chunk, ch_data)
                num_cycles_performed += n_got

                rem = (num_cycles_performed * self.ts) - (time.perf_counter() - st_worker)
                if rem > 0:
                    stop_event.sleep(rem)
                elif rem < -self.ts:
                    warnings.warn(
                        "[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat"
                    )

            if parser.dropped_frames > 0:
                warnings.warn(
                    f"[PYDAQ] {parser.dropped_frames} Arduino frame(s) dropped during acquisition. Consider increasing ts."
                )
        except serial.SerialException as e:
            warnings.warn(f"[PYDAQ] Hardware error: Failed to open serial port {self.com_port}. Details: {e}")
            self.acquisition_running = False
        finally:
            if hasattr(self, "ser") and self.ser.is_open:
                try:
                    self.ser.write(encode_stop())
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

    def _run_acquisition(self, worker_method, realtime_title, end_title, filter_coefs=None):
        """Shared orchestrator for NI-DAQ and Arduino acquisition sessions."""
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
        self.cycles = int(np.floor(self.session_duration / self.ts)) + 1

        print("\n[PYDAQ] Running Get Data...")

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
            x_dict = {ch: t_arr for ch in self.channels}
            y2_dict = None
            if filt_buffer is not None and filt_buffer.count > 0:
                _, f_map = filt_buffer.snapshot()
                y2_dict = f_map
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
            plot_interval_s=max(min(self.ts * 0.9, 0.1), 0.033),
        )
        self._session = session
        try:
            session.run(buffer)
        finally:
            self._session = None
            self.acquisition_running = False

        self.time_var, self.data = buffer.to_dict_lists()
        if filt_buffer is not None and filt_buffer.count > 0:
            _, self.data_filtered = filt_buffer.to_dict_lists()

        if self.save and any(self.time_var.values()):
            print("\n[PYDAQ] Saving data ...")
            self._save_data(self.time_var, "time.dat")
            self._save_data(self.data, "data.dat")
            if any(self.data_filtered.values()):
                self._save_data(self.data_filtered, "data_filtered.dat")
            if len(self.coeffs) > 0:
                if isinstance(self.coeffs, tuple) and len(self.coeffs) == 2:
                    b, a = self.coeffs
                    self._save_data(
                        {"b_coeffs": np.array(b).tolist(), "a_coeffs": np.array(a).tolist()},
                        "filter_coeffs.dat",
                    )
                else:
                    self._save_data({"coeffs": np.array(self.coeffs).tolist()}, "filter_coeffs.dat")
            print(f"\n[PYDAQ] Data saved to {self.path} ...")

        if self.plot_mode == "realtime" and not self.plot_closed_by_user:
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

    def get_data_nidaq(self, filter_coefs=None):
        """Acquire data from NI-DAQ using the unified streaming session."""
        if not self._check_nidaq_availability():
            return False

        if self._default_channels and self.channels == ["A0"]:
            self.channels = ["ai0"]

        return self._run_acquisition(
            self._acquisition_worker_nidaq,
            realtime_title=f"PYDAQ - Data Acquisition. {self.device}, {self.channels}",
            end_title=f"PYDAQ - Final Acquisition: {self.device}, {self.channels}",
            filter_coefs=filter_coefs,
        )

    def get_data_arduino(self, filter_coefs=None):
        """Acquire data from Arduino using the unified streaming session."""
        if self._default_channels and self.channels == ["ai0"]:
            self.channels = ["A0"]

        return self._run_acquisition(
            self._acquisition_worker_arduino,
            realtime_title=f"PYDAQ - Data Acquisition. Arduino, Port: {self.com_port}",
            end_title=f"PYDAQ - Final Acquisition: Arduino, Port: {self.com_port}",
            filter_coefs=filter_coefs,
        )
