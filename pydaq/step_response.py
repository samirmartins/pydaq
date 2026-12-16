import os
import time
import numpy as np

import serial
import serial.tools.list_ports
from pydaq.utils.base import get_default_desktop_path, Base, NIDAQ_AVAILABLE, TerminalConfiguration, nidaqmx

import threading
import queue

import os
import serial
import serial.tools.list_ports
import warnings
from scipy.signal import savgol_filter


# Controller types by name; the position is the numeric code sent by the GUI
SINTONY_TYPES = ("P", "PI", "PID")


class StepResponse(Base):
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
        ts=0.5,
        session_duration=10.0,
        step_time=3.0,
        step_min=0,
        step_max=5,
        terminal="Diff",
        com="COM1",
        plot_mode="no", # Options: "realtime", "end", "no"
        save=True,
    ):

        super().__init__()
        self.ts = ts
        self.session_duration = session_duration
        self.plot_mode = plot_mode
        self.step_time = step_time
        self.device = device
        self.step_min = step_min
        self.step_max = step_max
        self.save = save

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
        self.pid_parameters = []    # To store the results [Kp, Ki, Kd]

        # Threading control flags and events
        self.acquisition_running = False
        self.plot_closed_by_user = False
        self.plot_ready_event = threading.Event()

        # --- Lógica de Inicialização Segura (MIMO) ---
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

    # Handler for plot window closure
    def _on_plot_close(self, event):
        """..."""
        print("\n[PYDAQ] Plot window closed by user. Initiating shutdown...")
        self.acquisition_running = False
        self.plot_closed_by_user = True

    def _step_response_worker_arduino(self, data_queue):

        channels = self.channels  # === NEW ===
        n_channels = len(channels)  # === NEW ===
        self.plot_ready_event.wait()
        num_cycles_performed = 0  # === NEW ===
        st_worker = None 
        try:
            self._open_serial()
            if not self._verify_arduino_firmware():
                self.ser.close()
                warnings.warn("[PYDAQ] PyDAQ Firmware not detected on this board! Please go to the top menu and click on 'Arduino - Upload Firmware' to upload the correct code.")

                return
            # --- WARM-UP SECTION ---
            # Send an initial command (b"0\n") to "wake up" the Arduino.
            self.ser.write(b"0\n")
            self.ser.reset_input_buffer()

            # Perform a "warm-up read". This is the call that will be slow.
            # We will not use this data, so we assign it to '_' (discard).
            _ = self.ser.readline()
            # --- END WARM-UP SECTION ---

            st_worker = time.perf_counter()
            self.st_worker = st_worker
            
            for k in range(self.cycles):
                if not self.acquisition_running:
                    break

                # Update step value (Respeita min/max da interface)
                if k * self.ts >= float(self.step_time):
                    sent_val = float(self.step_max)
                else:
                    sent_val = float(self.step_min)

                # Converte os Volts (0 a 5) em Duty Cycle (0 a 255)
                duty_val = int(np.clip((sent_val / 5.0) * 255, 0, 255))

                # === MODIFIED: multi-channel digital send ===
                msg_parts = []
                for ch in self.ao_channels:
                    pin_num = ch.replace("D", "")
                    msg_parts.append(f"{pin_num}:{duty_val}")
                
                msg = ",".join(msg_parts) + "\n"
                self.ser.write(msg.encode())
                
                try:
                    self.ser.reset_input_buffer()
                    self.ser.readline()
                    
                    raw = self.ser.readline()
                    values = list(map(int, raw.decode("utf-8").strip().split(",")))

                    if len(values) < 6:
                        warnings.warn("[PYDAQ] Data parsing error: Incomplete universal frame received. Please ensure the correct PyDAQ firmware is running.")
                    else:
                        time_now = time.perf_counter() - st_worker

                        ch_values = {}
                        for ch in channels:
                            idx = int(ch.replace("A", ""))
                            ch_values[ch] = values[idx] * self.ard_vpb

                        data_queue.put((time_now, ch_values, sent_val))
                        
                        num_cycles_performed += 1

                except (ValueError, UnicodeDecodeError):
                    warnings.warn(f"[PYDAQ] Data parsing error: Invalid multichannel read from Arduino: {raw}")

                wait_time = (st_worker + (k + 1) * self.ts) - time.perf_counter()
                if wait_time > 0:
                    time.sleep(wait_time)
                else:
                    warnings.warn("[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat")

        except serial.SerialException as e:
            warnings.warn(f"[PYDAQ] Hardware error: Failed to open serial port {self.com_port}. Details: {e}")
        finally:
            if hasattr(self, 'ser') and self.ser.is_open:
                try:
                    stop_parts = []
                    for ch in self.ao_channels:
                        pin_num = ch.replace("D", "")
                        stop_parts.append(f"{pin_num}:0")
                    self.ser.write((",".join(stop_parts) + "\n").encode())
                except:
                    pass
                self.ser.close()
            data_queue.put(None)
            # PROTECTION: Only calculates the time if the acquisition has actually started.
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
    
    def step_response_arduino(self):
        """
        This method performs the step response using an Arduino board for given parameters.

        :example:
            step_response_arduino()

        """

        if self._default_ai_channels and self.channels == ['ai0']:
            self.channels = ['A0']
        if self._default_ao_channels and self.ao_channels == ['ao0']:
            self.ao_channels = ['D9']

        # --- SISO SAFETY LOCK FOR PID TUNING ---
        if self.calculate_pid and (len(self.channels) != 1 or len(self.ao_channels) != 1):
            raise ValueError("[PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI and 1 AO channel (SISO).")
        if self.calculate_pid and isinstance(self.sintony_type, str) and self.sintony_type not in SINTONY_TYPES:
            raise ValueError(f"[PYDAQ] Unknown sintony_type {self.sintony_type!r}: use 'P', 'PI' or 'PID'.")
        
        # --- Start of placeholder implementation ---
        
        self.time_var = {ch: [] for ch in self.channels}
        self.input = {ch: [] for ch in self.channels}
        self.output = {ch: [] for ch in self.channels}

        data_queue = queue.Queue()
        self.acquisition_running = True
        self.plot_closed_by_user = False
        self.plot_ready_event.clear()

        self._check_path()
        self.cycles = int(np.floor(self.session_duration / self.ts)) + 1

        print ("\n[PYDAQ] Running Step Response...")
        acquisition_thread = threading.Thread(
            target=self._step_response_worker_arduino,
            args=(data_queue,),
            daemon=True
        )
        acquisition_thread.start()

        if self.plot_mode == 'realtime':
            self.title = f"PYDAQ - Step Response (Arduino), Port: {self.com_port}."
            self._start_updatable_plot(title_str=self.title)
            self._connect_plot_close(self._on_plot_close)

            time.sleep(0.5)

            self.plot_ready_event.set()
        else:
            self.plot_ready_event.set()

        # Plot update throttling logic for performance
        plot_update_interval = max(self.ts*0.9, 0.05)

        last_plot_update_time = time.perf_counter()

        while (self.acquisition_running and not self.plot_closed_by_user) or not data_queue.empty():
            try:
                item = data_queue.get(timeout=0.01)
                
                if item is None:
                    self.acquisition_running = False
                    # Drain the queue to ensure all data is processed
                    while not data_queue.empty():
                        remaining_item = data_queue.get_nowait()
                        if remaining_item is not None:
                            timestamp, ch_values, input_val = remaining_item
                            for ch in self.channels:
                                self.time_var[ch].append(timestamp)
                                self.input[ch].append(input_val)
                                self.output[ch].append(ch_values[ch])
                    break

                timestamp, ch_values, input_val = item

                for ch in self.channels:
                    self.time_var[ch].append(timestamp)
                    self.input[ch].append(input_val)
                    self.output[ch].append(ch_values[ch])

                # Throttle plot updates for performance
                now = time.perf_counter()

                if self.plot_mode == 'realtime' and (now - last_plot_update_time >= plot_update_interval or not self.acquisition_running):

                    time_rt, output_rt, input_rt = {}, {}, {}
                    for ch in self.channels:
                        n_points = len(self.time_var[ch])
                        if n_points >= 2:
                            time_rt[ch] = self.time_var[ch][0:-1]
                            input_rt[ch] = self.input[ch][0:-1]
                            output_rt[ch] = self.output[ch][1:]
                        else:
                            # If it's the first sample, send empty data or the raw data to avoid breaking the plot.
                            time_rt[ch] = self.time_var[ch]
                            input_rt[ch] = self.input[ch]
                            output_rt[ch] = self.output[ch]
                            
                    self._update_plot(
                        time_rt,
                        output_rt,
                        y2_values=input_rt,
                        y1_label="Output",
                        y2_label="Input",
                        channel_names=self.channels,        # Ex: ["A0", "A1"]
                        y2_channel_names=self.ao_channels   # Ex: ["D8", "D9"]
                    )
                    last_plot_update_time = now

            except queue.Empty:
                # This keeps the loop responsive
                time.sleep(0.01)
                if not self.acquisition_running and data_queue.empty():
                    break

        acquisition_thread.join()

        if self.calculate_pid:

            # === NEW: dict to store pid per channel ===
            self.pid_parameters = {}

            ch = self.channels[0]  # default to first channel for error messages if needed

            for ch in self.channels:   # === NEW: loop per channel ===

                if len(self.time_var[ch]) < 3:
                    continue  # safety

                channel_name=ch  

                Kp, Ki, Kd, tangent_plot = self.get_parameters(
                    self.time_var[ch][0:-1],     # === MODIFIED ===
                    self.output[ch][1:],         # === MODIFIED ===
                    self.step_time,
                    self.sintony_type,
                    self.step_min,
                    self.step_max,
                    channel_name     # === NEW: pass channel name for better error messages ===
                )

                # === NEW: store per channel ===
                self.pid_parameters[ch] = [Kp, Ki, Kd]

                if self.plot_mode != 'no':
                    from pydaq.guis.realtime_plot import RealtimePlotWindow

                    zn_win = RealtimePlotWindow(title=f"Ziegler-Nichols Tuning - Channel {ch}")
                    zn_win.configure_standard(ylabel="Amplitude", xlabel="Time (s)", title=f"Ziegler-Nichols Tuning - Channel {ch}")
                    zn_win.plot_widget.add_curve("main", "out", label=f"System Output - {ch}", color="#4EA8DE")
                    zn_win.plot_widget.add_curve("main", "inp", label=f"Step Input - ({self.ao_channels[0]})", color="#FF9F1C")
                    zn_win.plot_widget.add_curve("main", "tan", label=f"Tangent Line - {ch}", color="#E71D36", dashed=True)
                    zn_win.plot_widget.update_curve("out", self.time_var[ch][0:-1], self.output[ch][1:])
                    zn_win.plot_widget.update_curve("inp", self.time_var[ch][0:-1], self.input[ch][0:-1])
                    zn_win.plot_widget.update_curve("tan", self.time_var[ch][0:-1], tangent_plot)
                    zn_win.show()
                    zn_win.process_events()

        if self.plot_mode == 'end' and any(self.time_var.values()):

            # Synchronizes the samples, discarding the first output and the last input/time.
            time_aligned = {ch: self.time_var[ch][0:-1] for ch in self.channels}
            output_aligned = {ch: self.output[ch][1:] for ch in self.channels}
            input_aligned = {ch: self.input[ch][0:-1] for ch in self.channels}

            self.title = f"PYDAQ - Final Step Response: Arduino, Port: {self.com_port}"
            self._start_updatable_plot(title_str=self.title)
            self._update_plot(
                time_aligned,
                output_aligned,
                y2_values=input_aligned,
                y1_label="Output",
                y2_label="Input",
                channel_names=self.channels,        # Ex: ["A0", "A1"]
                y2_channel_names=self.ao_channels   # Ex: ["D8", "D9"]
            )
            self._show_final_plot()

        # The first output and the last input are discarded, so one sample is not enough
        if self.save and any(len(t) > 1 for t in self.time_var.values()):
            print("\n[PYDAQ] Saving data ...")

            time_save = {ch: self.time_var[ch][0:-1] for ch in self.channels}
            input_save = {ch: self.input[ch][0:-1] for ch in self.channels}
            output_save = {ch: self.output[ch][1:] for ch in self.channels}
            
            self._save_data(time_save, "time.dat")
            self._save_data(input_save, "input.dat")
            self._save_data(output_save, "output.dat")
            print("\n[PYDAQ] Data saved ...")

        if self.plot_mode == 'realtime' and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remains open. Close window manually to exit.")
            self._show_final_plot()

        return

    def _step_response_worker_nidaq(self, data_queue):

        # Wait for plot to be ready to synchronize start time
        self.plot_ready_event.wait()
        st_worker = None
        num_cycles_performed = 0
        n_ao = len(self.ao_channels)
        task_ao = None
        task_ai = None
    
        try:
            task_ao = nidaqmx.Task()
            task_ai = nidaqmx.Task()
            
            # === NEW: Multi-channel string construction ===
            ao_channel_str = ",".join([f"{self.device}/{ch}" for ch in self.ao_channels])
            ai_channel_str = ",".join([f"{self.device}/{ch}" for ch in self.channels])

            # Configure AO
            task_ao.ao_channels.add_ao_voltage_chan(
                ao_channel_str,
                min_val=float(self.step_min),
                max_val=float(self.step_max),
            )

            # Configure AI
            task_ai.ai_channels.add_ai_voltage_chan(
                ai_channel_str,
                terminal_config=self.terminal
            )
            
            n_ai = len(self.channels)
            n_ao = len(self.ao_channels)

            st_worker = time.perf_counter()
            for k in range(self.cycles):
                if not self.acquisition_running:
                    break

                # Update step value
                if k * self.ts >= float(self.step_time):
                    sent_val = self.step_max
                else:
                    sent_val = self.step_min
                
                # === NEW: multi-channel AO write ===
                if n_ao == 1:
                    task_ao.write(sent_val)
                else:
                    task_ao.write([sent_val] * n_ao)
                input_vals = [sent_val] * n_ai

                # Read AI
                temp = task_ai.read()

                if n_ai == 1:
                    temp = [temp]

                time_now = time.perf_counter() - st_worker

                num_cycles_performed += 1
                # === NEW: queue per channel ===
                ch_values = {}
                for i, ch in enumerate(self.channels):
                    ch_values[ch] = temp[i]

                data_queue.put((time_now, ch_values, sent_val))

                wait_time = (st_worker + (k + 1) * self.ts) - time.perf_counter()
                if wait_time > 0:
                    time.sleep(wait_time)
                else:
                    warnings.warn("[PYDAQ] Time spent to append data and update interface was greater than ts. You CANNOT trust time.dat")
        except Exception as err:
            warnings.warn(f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}")
        finally:
            if task_ao is not None:
                try:
                    safe_val = float(np.clip(0.0, float(self.step_min), float(self.step_max)))
                    if n_ao == 1:
                        task_ao.write(safe_val)
                    else:
                        task_ao.write([safe_val] * n_ao)
                except Exception:
                    pass
                try:
                    task_ao.close()
                except Exception:
                    pass

            if task_ai is not None:
                try:
                    task_ai.close()
                except Exception:
                    pass
            data_queue.put(None)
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
                print("\n[PYDAQ]Thread finished before acquisition started (Configuration blocked).") 


    def step_response_nidaq(self):
        """
        This method performs the step response using a NIDAQ board for given parameters.

        :example:
            step_response_nidaq()

        """

        # --- NIDAQ SAFETY LOCK ---
        if not self._check_nidaq_availability():
            return
        
        if self._default_ai_channels and self.channels == ['A0']:
            self.channels = ['ai0']
        if self._default_ao_channels and self.ao_channels == ['D9']:
            self.ao_channels = ['ao0']

        # --- SISO SAFETY LOCK FOR PID TUNING ---
        if self.calculate_pid and (len(self.channels) != 1 or len(self.ao_channels) != 1):
            raise ValueError("[PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI and 1 AO channel (SISO).")
        if self.calculate_pid and isinstance(self.sintony_type, str) and self.sintony_type not in SINTONY_TYPES:
            raise ValueError(f"[PYDAQ] Unknown sintony_type {self.sintony_type!r}: use 'P', 'PI' or 'PID'.")
        
        self.time_var = {ch: [] for ch in self.channels}
        self.input = {ch: [] for ch in self.channels}
        self.output = {ch: [] for ch in self.channels}

        data_queue = queue.Queue()
        self.acquisition_running = True
        self.plot_closed_by_user = False
        self.plot_ready_event.clear()

        self._check_path()
        self.cycles = int(np.floor(self.session_duration / self.ts)) + 1

        print ("\n[PYDAQ] Running Step Response...")
        acquisition_thread = threading.Thread(
            target=self._step_response_worker_nidaq,
            args=(data_queue,),
            daemon=True
        )
        acquisition_thread.start()

        if self.plot_mode == 'realtime':
            self.title = f"PYDAQ - Step Response (NIDAQ). {self.device}."
            self._start_updatable_plot(title_str=self.title)
            self._connect_plot_close(self._on_plot_close)

            time.sleep(0.5)

            self.plot_ready_event.set()
        else:
            self.plot_ready_event.set() # Allow acquisition to start immediately

        # Plot update throttling logic for performance
        plot_update_interval = max(self.ts * 0.9, 0.05)

        last_plot_update_time = time.perf_counter()
        
        # Main loop for data consumption and plotting
        while (self.acquisition_running and not self.plot_closed_by_user) or not data_queue.empty():
            try:
                item = data_queue.get(timeout=0.01)

                if item is None:
                    self.acquisition_running = False

                    # Drain the queue to ensure all data is processed
                    while not data_queue.empty():
                        remaining_item = data_queue.get_nowait()
                        if remaining_item is not None:
                            timestamp, ch_values, input_val = remaining_item
                            for ch in self.channels:
                                self.time_var[ch].append(timestamp)
                                self.input[ch].append(input_val)
                                self.output[ch].append(ch_values[ch])
                    break

                timestamp, ch_values, input_val = item

                for ch in self.channels:
                    self.time_var[ch].append(timestamp)
                    self.input[ch].append(input_val)
                    self.output[ch].append(ch_values[ch])

                # Throttle plot updates for performance
                now = time.perf_counter()

                if self.plot_mode == 'realtime' and (
                    now - last_plot_update_time >= plot_update_interval
                    or not self.acquisition_running
                ):
                    self._update_plot(
                        self.time_var,
                        self.output,
                        y2_values=self.input,
                        y1_label="Output",
                        y2_label="Input",
                        channel_names=self.channels,        # Ex: ["A0", "A1"]
                        y2_channel_names=self.ao_channels   # Ex: ["D8", "D9"]
                    )
                    last_plot_update_time = now

            except queue.Empty:
                # This keeps the loop responsive
                time.sleep(0.01)
                if not self.acquisition_running and data_queue.empty():
                    break

        acquisition_thread.join()

        if self.calculate_pid:

            self.pid_parameters = {}  # === NEW ===

            for ch in self.channels:  # === NEW ===

                if len(self.time_var[ch]) < 3:
                    continue

                channel_name  = ch  # === NEW: for better error messages ===

                Kp, Ki, Kd, tangent_plot = self.get_parameters(
                    self.time_var[ch],
                    self.output[ch],
                    self.step_time,
                    self.sintony_type,
                    self.step_min,
                    self.step_max,
                    channel_name              # === NEW: pass channel name for better error messages ===
                )

                self.pid_parameters[ch] = [Kp, Ki, Kd]

                if self.plot_mode != 'no':
                    from pydaq.guis.realtime_plot import RealtimePlotWindow

                    zn_win = RealtimePlotWindow(title=f"Ziegler-Nichols Tuning - {ch}")
                    zn_win.configure_standard(ylabel="Amplitude", xlabel="Time (s)", title=f"Ziegler-Nichols Tuning - {ch}")
                    zn_win.plot_widget.add_curve("main", "out", label=f"Output - {ch}", color="#4EA8DE")
                    zn_win.plot_widget.add_curve("main", "inp", label=f"Input - {self.ao_channels}", color="#FF9F1C")
                    zn_win.plot_widget.add_curve("main", "tan", label="Tangent", color="#E71D36", dashed=True)
                    zn_win.plot_widget.update_curve("out", self.time_var[ch], self.output[ch])
                    zn_win.plot_widget.update_curve("inp", self.time_var[ch], self.input[ch])
                    zn_win.plot_widget.update_curve("tan", self.time_var[ch], tangent_plot)
                    zn_win.show()
                    zn_win.process_events()

        if self.plot_mode == 'end' and any(self.time_var.values()):
            self.title = f"PYDAQ - Final Step Response (NIDAQ)"
            self._start_updatable_plot(title_str=self.title)
            self._update_plot(
                self.time_var,
                self.output,
                y2_values=self.input,
                y1_label="Output",
                y2_label="Input",
                channel_names=self.channels,        # Ex: ["A0", "A1"]
                y2_channel_names=self.ao_channels   # Ex: ["D8", "D9"]
            )
            self._show_final_plot()

        if self.save and any(self.time_var.values()):
            print("\n[PYDAQ] Saving data ...")
            self._save_data(self.time_var, "time.dat")
            self._save_data(self.input, "input.dat")
            self._save_data(self.output, "output.dat")
            print("\n[PYDAQ] Data saved ...")

        if self.plot_mode == 'realtime' and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remains open. Close window manually to exit.")
            self._show_final_plot()

        return

    def get_parameters(self, time, system_value, step_time, type_sintony, min_val, max_val, channel_name):

        time = np.array(time, dtype=float)
        system_value = np.array(system_value, dtype=float)

        n = len(system_value)
        if n < 3 or len(time) != n:
            print(f"\n[PYDAQ] Invalid sample values for channel {channel_name}. Sintony cannot be calculated correctly.")
            return 0, 0, 0, np.zeros_like(system_value, dtype=float)

        # Subtract baseline (minimum value) from the system response
        mask_after_step = time >= step_time

        if np.any(mask_after_step):
            baseline = np.min(system_value[mask_after_step])
        else:
            baseline = np.min(system_value)  # Use the minimum value of the entire signal
        system_value_normalized = system_value - baseline

        # Calculate the process gain K
        delta_y = system_value_normalized[-1] - system_value_normalized[0]
        delta_input = max_val - min_val
        if delta_input == 0:
            # Avoid division by zero if step is zero
            k = np.inf
        else:
            k = delta_y / delta_input

        if n >= 5:
            # escolher janela ímpar permitida
            window_size = min(7, n if n % 2 == 1 else n - 1)
            max_derivative_idx, derivative = self.get_max_derivative_idx(
                time, system_value_normalized, step_time, window_size
            )
        else:
            # derivada simples
            derivative = np.gradient(system_value_normalized, time)
            valid = time >= step_time
            if not np.any(valid):
                max_derivative_idx = 0
            else:
                max_local = np.argmax(derivative[valid])
                max_derivative_idx = np.where(valid)[0][0] + max_local

        time_inflection = time[max_derivative_idx]
        sys_inflection = system_value_normalized[max_derivative_idx]

        # Fit tangent line at the inflection point
        slope = derivative[max_derivative_idx]
        if not np.isfinite(slope) or slope <= 0:
            print(f"\n[PYDAQ] Invalid sample values for channel {channel_name}. Sintony cannot be calculated correctly.")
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

        if not np.isfinite(L_adjusted) or L_adjusted <= 0 or not np.isfinite(T) or T <= 0 or not np.isfinite(k) or k <= 0:
            print(f"\n[PYDAQ] Invalid sample values for channel {channel_name}. Sintony cannot be calculated correctly.")
            return 0, 0, 0, tangent_line_real

        type_sintony_code = SINTONY_TYPES.index(type_sintony) if isinstance(type_sintony, str) else type_sintony
        if type_sintony_code == 0:  # P
            Kp = T / (k * L_adjusted)
            Ki = 0
            Kd = 0
        elif type_sintony_code == 1: # PI
            Kp = 0.9 * (T / (k * L_adjusted))
            Ti = L_adjusted / 0.3
            Ki = Kp / Ti
            Kd = 0
        else: # PID
            Kp = 1.2 * (T / (k * L_adjusted))
            Ti = 2 * L_adjusted
            Ki = Kp / Ti
            Td = 0.5 * L_adjusted
            Kd = Kp * Td

        if not (np.isfinite(Kp) and np.isfinite(Ki) and np.isfinite(Kd)) or Kp <= 0 or Ki < 0 or Kd < 0:
            print(f"\n[PYDAQ] Invalid sample values for channel {channel_name}. Sintony cannot be calculated correctly.")
            return 0, 0, 0, tangent_line_real  # Retorna PID=0
        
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