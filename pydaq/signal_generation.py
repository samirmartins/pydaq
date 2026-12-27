import os
import time
import warnings
from pathlib import Path

import numpy as np
import serial
import serial.tools.list_ports

from pydaq.utils.base import (
    FIRMWARE_MISSING,
    Base,
    build_timing_summary,
    experiment_folder,
    get_default_desktop_path,
    nidaqmx,
    save_timing_json,
)
from pydaq.utils.nidaq_engine import configure_ao_finite, release_ao
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer
from pydaq.utils.timing import compute_chunk_size, precise_sleep_until


class SignalGeneration(Base):
    """
    Class able to send data from data acquisition boards using (or not) a graphical user interface (GUI)

    :author: Samir Angelo Milani Martins
         - https://www.samirmartins.com.br
         - https://www.github.com/samirmartins/

    :params:
        data: data array (list or np.array) that will be sent to the board
        device: nidaq device from where data will be colected. Example: "Dev1"
        channel: channel from where data will be acquired. Example: ao0
        com: arduino COM port. Example: 'COM1'
        ts: sample period, in seconds.
        ao_min: minimum allowed analog output value
        ao_max: maximum allowed analog output value
        plot: if True, plot data iteractively as they are acquired
        save: save the generated sample times to time.dat.
    """

    def __init__(
        self,
        data=None,
        device="Dev1",
        channels=None,
        com="COM1",
        ts=0.05,
        ao_min=0,
        ao_max=5,
        plot_mode="no",  # Options: "realtime", "end", "no"
        save=True,
    ):
        super().__init__()
        self.device = device
        # Handling channels (default to single channel if not list)
        # Ensure channels is a list
        self._default_channels = channels is None
        if channels is None:
            self.channels = ["D9"] if device == "Arduino" else ["ao0"]  # Default
        elif isinstance(channels, str) or isinstance(channels, int):
            self.channels = [channels]
        else:
            self.channels = channels
        self.ts = ts
        self.plot_mode = plot_mode
        self.save = save
        self.ao_min = ao_min
        self.ao_max = ao_max
        self.com_port = com

        # Processing input data
        if data is not None:
            self.data = np.asarray(data)
            n_channels = len(self.channels)

            # If we have multiple channels but data is 1D, we assume the user wants
            # to send the SAME signal to all channels (Broadcasting)
            if n_channels > 1 and self.data.ndim == 1:
                # Reshape to (Samples, Channels) by repeating columns
                self.data = np.tile(self.data[:, np.newaxis], (1, n_channels))

            # If data is already 2D, we assume it is (Samples, Channels).
            # If the shape doesn't match, we warn but proceed (might crash later if mismatch)
            if self.data.ndim == 2 and self.data.shape[1] != n_channels:
                warnings.warn(
                    "[PYDAQ] Missing configuration: You must define data to be sent.", stacklevel=2
                )

        else:
            self.data = np.array([])

        # Gathering nidaq info
        self._nidaq_info()

        # Data storage for plotting/saving (Dictionary based, like data_acquisition)
        self.time_var = {ch: [] for ch in self.channels}
        self.sent_data_history = {ch: [] for ch in self.channels}

        # Defining default path
        self.path = os.path.join(get_default_desktop_path(), "data.dat")
        self.saved_time_file = None
        self.time_save_error = None

        # Plot title and legend
        self.title = None

        # Threading control
        self.sending_running = False
        self.plot_closed_by_user = False
        self._session = None

    # Handler for plot window closure
    def _on_plot_close(self, event):
        """Event handler for plot window closure."""
        print("\n[PYDAQ] Plot window closed by user. Initiating shutdown...")
        self.sending_running = False
        self.plot_closed_by_user = True
        if self._session is not None:
            self._session.request_stop()

    def _send_data_worker_nidaq(self, buffer, stop_event):
        st_worker = None
        num_cycles_performed = 0
        task = None

        try:
            task = nidaqmx.Task()
            channel_str = ",".join([f"{self.device}/{ch}" for ch in self.channels])

            task.ao_channels.add_ao_voltage_chan(
                channel_str,
                min_val=float(self.ao_min),
                max_val=float(self.ao_max),
            )

            n_channels = len(self.channels)
            cycles = self.data.shape[0]
            fs = 1.0 / self.ts
            hw_timed = configure_ao_finite(task, fs=fs, n_samples=cycles)
            self.output_source = "DAQmx generated samples" if hw_timed else "host write completion"
            if nidaqmx.system.Device(self.device).is_simulated:
                self.output_source += " [simulated]"
            st_worker = time.perf_counter()

            if hw_timed:
                arr = np.asarray(self.data, dtype=np.float64)
                payload = arr.ravel() if n_channels == 1 else np.ascontiguousarray(arr.T)
                written = task.write(payload, auto_start=False)
                if written is not None and written != cycles:
                    raise ValueError("Incomplete DAQmx generation buffer")
                task.start()
                st_worker = time.perf_counter()  # the waveform only starts now
                fs = float(task.timing.samp_clk_rate)
                deadline = st_worker + cycles / fs + 1.0

                while num_cycles_performed < cycles:
                    if stop_event.is_set() or not self.sending_running:
                        break
                    remaining = cycles - num_cycles_performed
                    chunk_n = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
                    done = task.is_task_done()
                    generated = task.out_stream.total_samp_per_chan_generated
                    end = min(num_cycles_performed + chunk_n, generated)
                    if end <= num_cycles_performed:
                        if done or time.perf_counter() >= deadline:
                            raise RuntimeError("DAQmx generation stopped before the final sample")
                        stop_event.sleep(min(0.005, 1 / fs))
                        continue
                    t_chunk = np.arange(num_cycles_performed, end, dtype=np.float64) / fs
                    if n_channels == 1:
                        vals = {self.channels[0]: payload[num_cycles_performed:end]}
                    else:
                        vals = {
                            ch: payload[i, num_cycles_performed:end]
                            for i, ch in enumerate(self.channels)
                        }
                    buffer.append_chunk(t_chunk, vals)
                    num_cycles_performed = end
                    self._pace_chunks(st_worker, num_cycles_performed, stop_event, rate=fs)
            else:
                if cycles >= 2:
                    warnings.warn(
                        "[PYDAQ] Hardware-timed AO is not supported on this NI-DAQ device (e.g. USB-6008). Falling back to software-paced AO.",
                        stacklevel=2,
                    )
                for k in range(cycles):
                    if stop_event.is_set() or not self.sending_running:
                        break

                    if n_channels == 1:
                        current_val = self.data[k] if self.data.ndim == 1 else self.data[k][0]
                        task.write(current_val)
                        vals = {self.channels[0]: float(current_val)}
                    else:
                        current_vals = self.data[k].tolist()
                        task.write(current_vals)
                        vals = {ch: float(current_vals[i]) for i, ch in enumerate(self.channels)}

                    time_now = time.perf_counter() - st_worker
                    buffer.append_sample(time_now, vals)

                    num_cycles_performed += 1
                    target = st_worker + (k + 1) * self.ts
                    if target > time.perf_counter():
                        precise_sleep_until(target, stop_event=stop_event)
                    else:
                        warnings.warn(
                            "[PYDAQ] Host missed an output deadline. Check the send intervals.",
                            stacklevel=2,
                        )
        except Exception as err:
            self.ni_generation_error = str(err) or type(err).__name__
            warnings.warn(
                f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}", stacklevel=2
            )
        finally:
            if task is not None:
                release_ao(
                    task, [f"{self.device}/{ch}" for ch in self.channels], self.ao_min, self.ao_max
                )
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

    def _validate_and_prepare_data(self):
        """Validate self.data shape/emptiness and broadcast 1D or (N, 1) payloads for multi-channel output."""
        if self.data is None:
            warnings.warn(
                "[PYDAQ] Missing configuration: You must define data to be sent.", stacklevel=2
            )
            return False

        arr = np.asarray(self.data)
        if arr.size == 0:
            warnings.warn(
                "[PYDAQ] Missing configuration: You must define data to be sent.", stacklevel=2
            )
            return False

        if arr.ndim not in (1, 2):
            warnings.warn("[PYDAQ] Invalid data shape: Data must be 1D or 2D.", stacklevel=2)
            return False

        n_cols = arr.shape[1] if arr.ndim == 2 else 1
        n_channels = len(self.channels)

        if n_cols != 1 and n_cols != n_channels:
            self._dim_error(
                "Dimension mismatch: The number of selected channels does not match the data structure."
            )
            return False

        if n_channels > 1 and n_cols == 1:
            col = arr[:, np.newaxis] if arr.ndim == 1 else arr
            arr = np.tile(col, (1, n_channels))

        self.data = arr
        return True

    def _run_send(self, worker_method, realtime_title, end_title, *, board, show_pwm_axis=False):
        """Shared orchestrator for NI-DAQ and Arduino data output sessions."""
        self.time_var = {ch: [] for ch in self.channels}
        self.sent_data_history = {ch: [] for ch in self.channels}

        self.sending_running = True
        self.plot_closed_by_user = False

        print("\n[PYDAQ] Running Signal Generation...")
        capacity = max(64, min(int(self.data.shape[0]) + 16, 16384))
        buffer = GrowableChannelBuffer(self.channels, initial_capacity=capacity)

        if self.plot_mode == "realtime":
            self.title = realtime_title
            self._start_updatable_plot(title_str=self.title, show_pwm_axis=show_pwm_axis)
            self._connect_plot_close(self._on_plot_close)

        def _on_plot(t_arr, d_map):
            x_dict = {ch: t_arr for ch in self.channels}
            self._update_plot(
                x_dict,
                d_map,
                y1_label="Sent Data",
                channel_names=self.channels,
                step=True,  # each sample is held until the next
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
            self.sending_running = False

        self.time_var, self.sent_data_history = buffer.to_dict_lists()
        times = next(iter(self.time_var.values()), ())
        if self.save and times:
            try:
                source = Path(self.path or get_default_desktop_path()).expanduser()
                base_dir = source if source.is_dir() else source.parent
                target_dir = experiment_folder(base_dir, "signal_generation")
                target = target_dir / "time.dat"
                np.savetxt(target, times)
                device = self.com_port if board == "Arduino" else self.device
                expected = (
                    int(self.data.shape[0])
                    if self.data is not None and getattr(self.data, "size", 0)
                    else None
                )
                save_timing_json(
                    target_dir,
                    build_timing_summary(
                        times,
                        self.ts,
                        source=self.output_source,
                        expected=expected,
                        extra={"board": board, "device": device, "channels": list(self.channels)},
                    ),
                )
            except OSError as exc:
                self.time_save_error = str(exc)
                warnings.warn(f"[PYDAQ] Could not save generation times: {exc}", stacklevel=2)
            else:
                self.saved_time_file = target
                self.saved_path = target_dir

        if self.plot_mode == "end" and any(self.time_var.values()):
            print("\n[PYDAQ] Generating plot at the end of acquisition...")
            self.title = end_title
            self._start_updatable_plot(title_str=self.title, show_pwm_axis=show_pwm_axis)
            self._update_plot(
                self.time_var,
                self.sent_data_history,
                y1_label="Sent Data",
                channel_names=self.channels,
                step=True,  # each sample is held until the next
            )
            self._show_final_plot()

        if self.plot_mode == "realtime" and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remains open. Close window manually to exit.")
            self._show_final_plot()

    def signal_generation_nidaq(self):
        """Send experimental data using Python + NI-DAQ boards."""
        self.ni_generation_expected = None
        self.ni_generation_error = None
        self.output_source = None
        self.saved_time_file = self.time_save_error = None
        if not self._check_nidaq_availability():
            return

        if self._default_channels and self.channels == ["D9"]:
            self.channels = ["ao0"]

        if not self._validate_and_prepare_data():
            return

        self.ni_generation_expected = self.data.shape[0]
        self._run_send(
            self._send_data_worker_nidaq,
            board="NI-DAQ",
            realtime_title=f"PYDAQ - Signal Generation. {self.device}, Channels: {self.channels}",
            end_title="PYDAQ - Final Signal Generation (NIDAQ)",
        )

    def _send_data_worker_arduino(self, buffer, stop_event):
        """Worker thread for Arduino data transmission."""
        from .utils.arduino_schedule import generate, supported

        scheduled = False
        n_channels = len(self.channels)
        cycles = self.data.shape[0]
        num_cycles_performed = 0
        st_worker = None

        try:
            self._open_serial()
            if not self._verify_arduino_firmware():
                self.ser.close()
                self.arduino_generation_error = FIRMWARE_MISSING
                warnings.warn(FIRMWARE_MISSING, stacklevel=2)
                return
            values = np.asarray(self.data, dtype=np.float64).reshape(cycles, n_channels)
            intermediate = np.any((values > 0.0) & (values < 5.0), axis=0)
            pwm_channels = [ch for ch, needed in zip(self.channels, intermediate) if needed]
            if pwm_channels or any(int(ch.upper().lstrip("D")) > 13 for ch in self.channels):
                from pydaq.utils.arduino_protocol import negotiate_timing

                try:
                    negotiate_timing(
                        self.ser, [0], pins=self.channels, output_only=True, pwm_pins=pwm_channels
                    )
                except (ValueError, RuntimeError) as e:
                    self.ser.close()
                    self.arduino_generation_error = str(e)
                    warnings.warn(str(e), stacklevel=2)
                    return
                self.ser.write(b"0\n")
            time.sleep(0.5)
            scheduled = not pwm_channels and supported(self.ser, self.channels)
            self.output_source = (
                "Arduino confirmed output" if scheduled else "host write completion"
            )
            st_worker = time.perf_counter()
            if scheduled:
                try:
                    self.arduino_generation_complete = generate(
                        self.ser,
                        self.channels,
                        self.data,
                        self.ts,
                        buffer,
                        lambda: stop_event.is_set() or not self.sending_running,
                    )
                finally:
                    num_cycles_performed = buffer.count
                return

            for k in range(cycles):
                if stop_event.is_set() or not self.sending_running:
                    break

                if n_channels == 1:
                    val = self.data[k] if self.data.ndim == 1 else self.data[k][0]
                    current_vals = [val]
                else:
                    current_vals = self.data[k].tolist()

                duty_vals = [int(round(np.clip(x / 5.0, 0.0, 1.0) * 255)) for x in current_vals]
                msg = (
                    ",".join(
                        f"{ch.replace('D', '')}:{duty_vals[i]}"
                        for i, ch in enumerate(self.channels)
                    )
                    + "\n"
                )

                self.ser.reset_input_buffer()
                self.ser.write(msg.encode())

                num_cycles_performed += 1
                time_now = time.perf_counter() - st_worker
                plot_vals = {ch: duty_vals[i] * 5.0 / 255.0 for i, ch in enumerate(self.channels)}
                buffer.append_sample(time_now, plot_vals)

                target = st_worker + (k + 1) * self.ts
                if target > time.perf_counter():
                    precise_sleep_until(target, stop_event=stop_event)
                else:
                    warnings.warn(
                        "[PYDAQ] Host missed an output deadline. Check the send intervals.",
                        stacklevel=2,
                    )
            self.arduino_generation_complete = (
                num_cycles_performed == cycles and not stop_event.is_set() and self.sending_running
            )
        except serial.SerialException as e:
            self.arduino_generation_error = str(e) or type(e).__name__
            warnings.warn(
                f"[PYDAQ] Hardware error: Failed to open serial port {self.com_port}. Details: {e}",
                stacklevel=2,
            )
            self.sending_running = False
        except Exception as e:
            self.arduino_generation_error = str(e) or type(e).__name__
            raise
        finally:
            self.arduino_generation_cancelled = (
                not self.arduino_generation_complete
                and not self.arduino_generation_error
                and (stop_event.is_set() or not self.sending_running)
            )
            if hasattr(self, "ser") and self.ser.is_open:
                try:
                    if scheduled:
                        self.ser.write(b"0\n")
                    stop_msg = ",".join(f"{ch.replace('D', '')}:0" for ch in self.channels) + "\n"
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
                print(
                    "\n[PYDAQ] Thread finished before acquisition started (Configuration blocked)."
                )

    def signal_generation_arduino(self):
        """Send experimental data using Python + Arduino boards (digital 0/5 V or PWM 0-255)."""
        self.arduino_generation_expected = None
        self.arduino_generation_error = None
        self.arduino_generation_complete = False
        self.arduino_generation_cancelled = False
        self.output_source = None
        self.saved_time_file = self.time_save_error = None
        if self._default_channels and self.channels == ["ao0"]:
            self.channels = ["D9"]

        if not self._validate_and_prepare_data():
            return

        arr = np.asarray(self.data, dtype=np.float64)
        if np.any(arr < 0.0) or np.any(arr > 5.0):
            warnings.warn(
                "[PYDAQ] Arduino Signal Generation values must be within [0, 5] V.", stacklevel=2
            )
            return

        self.arduino_generation_expected = self.data.shape[0]
        self._run_send(
            self._send_data_worker_arduino,
            board="Arduino",
            realtime_title=f"PYDAQ - Signal Generation. Arduino, Port: {self.com_port}",
            end_title="PYDAQ - Final Signal Generation (Arduino)",
            show_pwm_axis=True,
        )

    def signal_generation_backend(self, backend, tags, *, interlock=None):
        """Generate a waveform on any ``DeviceBackend`` (OPC UA, Modbus, or plugin)."""
        from pydaq.backends.runner import run_polling_generation, save_industrial_session

        tag_list = list(tags)
        self.channels = [t.name for t in tag_list]
        arr = np.asarray(self.data, dtype=np.float64)
        if arr.size == 0:
            raise ValueError("[PYDAQ] SignalGeneration data must not be empty.")
        if arr.ndim == 1:
            arr = np.tile(arr[:, np.newaxis], (1, len(tag_list)))
        buffer = GrowableChannelBuffer(self.channels)
        timing_holder = []

        def _worker(buf, stop_ev):
            timing = run_polling_generation(
                backend,
                tag_list,
                arr,
                ts=self.ts,
                buffer=buf,
                stop_event=stop_ev,
                interlock=interlock,
            )
            timing_holder.append(timing)

        session = AcquisitionSession(_worker, plot_mode="no")
        session.run(buffer)
        if session.worker_error is not None:
            raise session.worker_error

        t_arr, d_map = buffer.snapshot()
        self.time_var = t_arr.tolist()
        self.sent_data_history = {ch: d_map[ch].tolist() for ch in self.channels}
        self.industrial_timing = timing_holder[0] if timing_holder else None
        if self.save:
            summary = (
                self.industrial_timing.to_timing_summary(t_arr, expected=arr.shape[0])
                if self.industrial_timing is not None
                else None
            )
            save_industrial_session(
                self.path,
                "signal_generation",
                t_arr,
                inputs=self.sent_data_history,
                timing_summary=summary,
            )
        return True

    signal_generation_opcua = signal_generation_backend
    signal_generation_modbus = signal_generation_backend

    def send_data_arduino(self):
        from ._compat import deprecated

        deprecated("SendData.send_data_arduino", "SignalGeneration.signal_generation_arduino")
        return self.signal_generation_arduino()

    def send_data_nidaq(self):
        from ._compat import deprecated

        deprecated("SendData.send_data_nidaq", "SignalGeneration.signal_generation_nidaq")
        return self.signal_generation_nidaq()
