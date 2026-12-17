import os
import time
import warnings

import numpy as np
import serial
import serial.tools.list_ports
from pydaq.utils.base import get_default_desktop_path, Base, NIDAQ_AVAILABLE, TerminalConfiguration, nidaqmx
from pydaq.utils.nidaq_engine import configure_ao_finite
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer
from pydaq.utils.timing import compute_chunk_size, precise_sleep_until


class SendData(Base):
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
    """

    def __init__(
        self,
        data=None,
        device="Dev1",
        channels=None,
        com="COM1",
        ts=0.5,
        ao_min=0,
        ao_max=5,
        plot_mode="no", # Options: "realtime", "end", "no"
    ):

        super().__init__()
        self.device = device
        # Handling channels (default to single channel if not list)
        # Ensure channels is a list
        self._default_channels = channels is None
        if channels is None:
            self.channels = ["D9"] if device == "Arduino" else ["ao0"] # Default
        elif isinstance(channels, str) or isinstance(channels, int):
            self.channels = [channels]
        else:
            self.channels = channels
        self.ts = ts
        self.plot_mode = plot_mode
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
                warnings.warn("[PYDAQ] Missing configuration: You must define data to be sent.")

        else:
            self.data = np.array([])

        # Gathering nidaq info
        self._nidaq_info()

        # Data storage for plotting/saving (Dictionary based, like get_data)
        self.time_var = {ch: [] for ch in self.channels}
        self.sent_data_history = {ch: [] for ch in self.channels} 

        # Defining default path
        self.path = os.path.join(get_default_desktop_path(), "data.dat")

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
            st_worker = time.perf_counter()

            if hw_timed:
                arr = np.asarray(self.data, dtype=np.float64)
                payload = arr.ravel() if n_channels == 1 else arr.T
                task.write(payload, auto_start=False)
                task.start()

                while num_cycles_performed < cycles:
                    if stop_event.is_set() or not self.sending_running:
                        break
                    remaining = cycles - num_cycles_performed
                    chunk_n = compute_chunk_size(fs, chunk_s=0.03, remaining=remaining)
                    end = num_cycles_performed + chunk_n
                    t_chunk = np.arange(num_cycles_performed, end, dtype=np.float64) * self.ts
                    if n_channels == 1:
                        vals = {self.channels[0]: payload[num_cycles_performed:end]}
                    else:
                        vals = {
                            ch: payload[i, num_cycles_performed:end]
                            for i, ch in enumerate(self.channels)
                        }
                    buffer.append_chunk(t_chunk, vals)
                    num_cycles_performed = end
                    rem = (num_cycles_performed * self.ts) - (time.perf_counter() - st_worker)
                    if rem > 0:
                        stop_event.sleep(rem)
                    elif rem < -self.ts:
                        warnings.warn(
                            "[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat"
                        )
            else:
                if cycles >= 2:
                    warnings.warn(
                        "[PYDAQ] Hardware-timed AO is not supported on this NI-DAQ device (e.g. USB-6008). Falling back to software-paced AO."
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
                        warnings.warn("[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat")
        except Exception as err:
            warnings.warn(f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}")
        finally:
            if task is not None:
                try:
                    task.stop()
                except Exception:
                    pass
                try:
                    safe_val = float(np.clip(0.0, float(self.ao_min), float(self.ao_max)))
                    if len(self.channels) == 1:
                        task.write(safe_val)
                    else:
                        task.write([safe_val] * len(self.channels))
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

    def _validate_and_prepare_data(self):
        """Validate self.data shape/emptiness and broadcast 1D or (N, 1) payloads for multi-channel output."""
        if self.data is None:
            warnings.warn("[PYDAQ] Missing configuration: You must define data to be sent.")
            return False

        arr = np.asarray(self.data)
        if arr.size == 0:
            warnings.warn("[PYDAQ] Missing configuration: You must define data to be sent.")
            return False

        if arr.ndim not in (1, 2):
            warnings.warn("[PYDAQ] Invalid data shape: Data must be 1D or 2D.")
            return False

        n_cols = arr.shape[1] if arr.ndim == 2 else 1
        n_channels = len(self.channels)

        if n_cols != 1 and n_cols != n_channels:
            self._dim_error("Dimension mismatch: The number of selected channels does not match the data structure.")
            return False

        if n_channels > 1 and n_cols == 1:
            col = arr[:, np.newaxis] if arr.ndim == 1 else arr
            arr = np.tile(col, (1, n_channels))

        self.data = arr
        return True

    def _run_send(self, worker_method, realtime_title, end_title):
        """Shared orchestrator for NI-DAQ and Arduino data output sessions."""
        self.time_var = {ch: [] for ch in self.channels}
        self.sent_data_history = {ch: [] for ch in self.channels}

        self.sending_running = True
        self.plot_closed_by_user = False

        print("\n[PYDAQ] Running Send Data...")
        capacity = max(64, min(int(self.data.shape[0]) + 16, 16384))
        buffer = GrowableChannelBuffer(self.channels, initial_capacity=capacity)

        if self.plot_mode == "realtime":
            self.title = realtime_title
            self._start_updatable_plot(title_str=self.title)
            self._connect_plot_close(self._on_plot_close)

        def _on_plot(t_arr, d_map):
            x_dict = {ch: t_arr for ch in self.channels}
            self._update_plot(
                x_dict,
                d_map,
                y1_label="Sent Data",
                channel_names=self.channels,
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

        if self.plot_mode == "end" and any(self.time_var.values()):
            print("\n[PYDAQ] Generating plot at the end of acquisition...")
            self.title = end_title
            self._start_updatable_plot(title_str=self.title)
            self._update_plot(
                self.time_var,
                self.sent_data_history,
                y1_label="Sent Data",
                channel_names=self.channels,
            )
            self._show_final_plot()

        if self.plot_mode == "realtime" and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remains open. Close window manually to exit.")
            self._show_final_plot()

    def send_data_nidaq(self):
        """Send experimental data using Python + NI-DAQ boards."""
        if not self._check_nidaq_availability():
            return

        if self._default_channels and self.channels == ["D9"]:
            self.channels = ["ao0"]

        if not self._validate_and_prepare_data():
            return

        self._run_send(
            self._send_data_worker_nidaq,
            realtime_title=f"PYDAQ - Sending Data. {self.device}, Channels: {self.channels}",
            end_title="PYDAQ - Final Sent Data (NIDAQ)",
        )

    def _send_data_worker_arduino(self, buffer, stop_event):
        """Worker thread for Arduino data transmission."""
        n_channels = len(self.channels)
        cycles = self.data.shape[0]
        num_cycles_performed = 0
        st_worker = None

        try:
            self._open_serial()
            if not self._verify_arduino_firmware():
                self.ser.close()
                warnings.warn("[PYDAQ] PyDAQ Firmware not detected on this board! Please go to the top menu and click on 'Arduino - Upload Firmware' to upload the correct code.")
                return
            time.sleep(0.5)

            st_worker = time.perf_counter()

            for k in range(cycles):
                if stop_event.is_set() or not self.sending_running:
                    break

                if n_channels == 1:
                    val = self.data[k] if self.data.ndim == 1 else self.data[k][0]
                    current_vals = [val]
                else:
                    current_vals = self.data[k].tolist()

                digital_vals = [255 if x > 2.5 else 0 for x in current_vals]
                msg = ",".join(f"{ch.replace('D', '')}:{digital_vals[i]}" for i, ch in enumerate(self.channels)) + "\n"

                self.ser.reset_input_buffer()
                self.ser.write(msg.encode())

                num_cycles_performed += 1
                time_now = time.perf_counter() - st_worker
                plot_vals = {
                    ch: (5.0 if digital_vals[i] == 255 else 0.0)
                    for i, ch in enumerate(self.channels)
                }
                buffer.append_sample(time_now, plot_vals)

                target = st_worker + (k + 1) * self.ts
                if target > time.perf_counter():
                    precise_sleep_until(target, stop_event=stop_event)
                else:
                    warnings.warn("[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat")
        except serial.SerialException as e:
            warnings.warn(f"[PYDAQ] Hardware error: Failed to open serial port {self.com_port}. Details: {e}")
            self.sending_running = False
        finally:
            if hasattr(self, "ser") and self.ser.is_open:
                try:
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
                print("\n[PYDAQ] Thread finished before acquisition started (Configuration blocked).")

    def send_data_arduino(self):
        """Send experimental data using Python + Arduino boards (digital output only)."""
        if self._default_channels and self.channels == ["ao0"]:
            self.channels = ["D9"]

        if not self._validate_and_prepare_data():
            return

        self._run_send(
            self._send_data_worker_arduino,
            realtime_title=f"PYDAQ - Sending Data. Arduino, Port: {self.com_port}",
            end_title="PYDAQ - Final Sent Data (Arduino)",
        )