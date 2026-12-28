import time
import warnings

import numpy as np
import serial
import serial.tools.list_ports
from scipy.linalg import solve_discrete_are

from pydaq.utils.arduino_protocol import encode_poll, poll
from pydaq.utils.arduino_schedule import actuate, suspend
from pydaq.utils.base import FIRMWARE_MISSING, Base, get_default_desktop_path, nidaqmx
from pydaq.utils.nidaq_engine import SingleSampleIO
from pydaq.utils.nidaq_timing import NITiming
from pydaq.utils.streaming import AcquisitionSession, GrowableChannelBuffer
from pydaq.utils.timing import precise_sleep_until, sample_count


class LQRControl(Base):
    """
     Class developed to construct Graphical User Interface for lqr control using arduino and NIDAQ boards

    :author: Samir Angelo Milani Martins
          - https://www.samirmartins.com.br
          - https://www.github.com/samirmartins/

     :params:
         device: nidaq default device.
         ao_channel: nidaq default analog output channel
         ai_channel: nidaq default analog input channel
         ts: sample period, in seconds.
         session_duration: session duration, in seconds.
         A, B and LQR matrices: system and cost matrices for LQR control
         terminal: 'Diff', 'RSE' or 'NRSE': terminal configuration (differential, referenced single ended or non-referenced single ended)
         plot: if True, plot data iteractively as they are sent/acquired

    """

    def __init__(
        self,
        device="Dev1",
        ao_channel="ao0",
        ai_channel="ai0",
        ts=0.05,
        session_duration=10.0,
        step_time=2.0,
        terminal="Diff",
        com="COM1",
        plot_mode="no",  # Options: "realtime", "end", "no"
        save=True,
    ):
        super().__init__()
        self.ts = ts
        self.session_duration = session_duration
        self.plot_mode = plot_mode
        self.step_time = step_time
        self.device = device
        self.ai_channel = ai_channel
        self.ao_channel = ao_channel
        self.save = save

        # Terminal configuration
        self.terminal = self.term_map[terminal]

        # State-Space Matrices and LQR
        self.A = None
        self.B = None
        self.C = None
        self.D = None
        self.Q = None
        self.R = None
        self.K = None  # LQR Gain

        # Plot preferences default (y, x, e, u)
        self.plot_prefs = {"y": True, "x": True, "e": True, "u": True}

        # --- NEW: Reference Tracking parameters ---
        self.use_reference = False
        self.x_ref = None
        self.u_eq = None

        self.time_var = {}
        self.input_data = {}
        self.output_data = {}

        # COM ports
        self.com_ports = [i.description for i in serial.tools.list_ports.comports()]
        self.com_port = com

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

        # Threading control flags
        self.acquisition_running = False
        self.plot_closed_by_user = False
        self._session = None

        self.channels = [ai_channel]  # default single channel
        self.ao_channels = [ao_channel]  # default single channel

        self.output_mode = "free"  # default

    def _calculate_lqr_gain(self, *, strict=False):
        """Calculate the gain K by solving the Riccati Algebraic Equation (ARE)."""
        try:
            A = np.array(self.A)
            B = np.array(self.B)
            Q = np.array(self.Q)
            R = np.array(self.R)

            P = solve_discrete_are(A, B, Q, R)

            self.K = np.linalg.solve(B.T @ P @ B + R, B.T @ P @ A)

            print(f"\n[PYDAQ] LQR Gain K calculated: {self.K}")
        except Exception as e:
            if strict:
                self.K = None
                raise ValueError(f"Cannot solve the LQR Riccati equation: {e}") from e
            warnings.warn(f"[PYDAQ] Failed to calculate LQR gain: {e}", stacklevel=2)
            try:
                A_arr = np.asarray(self.A)
                B_arr = np.asarray(self.B)
                if A_arr.ndim == 2 and B_arr.ndim == 2:
                    self.K = np.zeros((B_arr.shape[1], A_arr.shape[0]))
                else:
                    self.K = np.zeros((len(self.ao_channels), len(self.channels)))
            except Exception:
                self.K = np.zeros((len(self.ao_channels), len(self.channels)))

    @staticmethod
    def _prepare_reference(values, dim):
        """Normalize a fixed vector or trajectory for dim states/inputs."""
        if values is None:
            return np.zeros((1, dim)), False
        arr = np.asarray(values, dtype=float)
        if arr.ndim == 1 and dim == 1 and arr.size > 1:
            mat = arr.reshape(-1, 1)
        else:
            mat = np.array(arr, ndmin=2)
        is_traj = mat.shape[1] == dim and mat.shape[0] > 1
        return mat, is_traj

    # Handler for plot window closure
    def _on_plot_close(self, event):
        """Event handler for plot window closure."""
        print("\n[PYDAQ] Plot window closed by user. Initiating shutdown...")
        self.acquisition_running = False
        self.plot_closed_by_user = True
        if self._session is not None:
            self._session.request_stop()

    def _wait_for_next_cycle(self, start, k, stop_event):
        """Sleep until cycle k + 1 is due, whether or not cycle k had valid data."""
        if getattr(self.timing, "active", False):
            return
        target = start + (k + 1) * self.ts
        if target > time.perf_counter():
            precise_sleep_until(target, stop_event=stop_event)
        else:
            if self.timing:
                self.timing.overruns += 1
            else:
                self.ni_timing.host_overruns += 1
            warnings.warn(
                "[PYDAQ] Host missed an LQR deadline. Check the measured cycle intervals.",
                stacklevel=2,
            )

    def _prepare_lqr_references(self, n_ai, n_ao):
        if self.use_reference:
            x_ref_mat, traj_x = self._prepare_reference(self.x_ref, n_ai)
            u_eq_mat, traj_u = self._prepare_reference(self.u_eq, n_ao)
            return x_ref_mat, traj_x, u_eq_mat, traj_u
        return np.zeros((1, n_ai)), False, np.zeros((1, n_ao)), False

    def _compute_lqr_step(self, x, k, x_ref_mat, traj_x, u_eq_mat, traj_u, C_mat, D_mat):
        n_ai, n_ao = len(self.channels), len(self.ao_channels)
        x_ref_vec = (
            x_ref_mat[min(k, x_ref_mat.shape[0] - 1), :].reshape(n_ai, 1)
            if traj_x
            else x_ref_mat.reshape(n_ai, 1)
        )
        u_eq_vec = (
            u_eq_mat[min(k, u_eq_mat.shape[0] - 1), :].reshape(n_ao, 1)
            if traj_u
            else u_eq_mat.reshape(n_ao, 1)
        )
        e = x - x_ref_vec
        u = np.clip(-self.K @ e + u_eq_vec, 0, 5)
        y = C_mat @ x + D_mat @ u
        return e, u, y

    def _build_lqr_sample(self, x, e, u_values, y):
        sample = {}
        for i, ch in enumerate(self.channels):
            sample[f"x:{ch}"] = float(x[i][0])
            sample[f"e:{ch}"] = float(e[i][0])
        for i, ch in enumerate(self.ao_channels):
            sample[f"u:{ch}"] = float(u_values[i])
        for i in range(y.shape[0]):
            sample[f"y:y{i + 1}"] = float(y[i][0])
        return sample

    @staticmethod
    def _log_lqr_worker_summary(st_worker, num_cycles_performed):
        if st_worker is not None:
            total_duration = time.perf_counter() - st_worker
            if num_cycles_performed > 0:
                avg = total_duration / num_cycles_performed
                print(
                    f"\n[PYDAQ] Thread finished. Total time: {total_duration:.5f}s | Cycles: {num_cycles_performed} | Avg: {avg:.5f}s"
                )
            else:
                print("\n[PYDAQ] Thread finished. No data cycles acquired.")
        else:
            print("\n[PYDAQ] Thread finished before acquisition started.")

    def _lqr_control_worker_arduino(self, buffer, stop_event):
        n_ai = len(self.channels)
        n_ao = len(self.ao_channels)

        C_mat = np.array(self.C) if self.C is not None else np.eye(n_ai)
        D_mat = np.array(self.D) if self.D is not None else np.zeros((C_mat.shape[0], n_ao))

        st_worker = None
        num_cycles_performed = 0

        try:
            self._open_serial()

            if not self._verify_arduino_firmware():
                self.ser.close()
                warnings.warn(FIRMWARE_MISSING, stacklevel=2)
                return

            x_ref_mat, traj_x, u_eq_mat, traj_u = self._prepare_lqr_references(n_ai, n_ao)

            ch_indices = [int(ch.replace("A", "")) for ch in self.channels]
            poll_cmd = encode_poll(ch_indices)
            parser = self._board_time(self.channels, pwm=True)
            self.timing.stopped = stop_event.is_set

            st_worker = time.perf_counter()

            for k in range(self.cycles):
                if stop_event.is_set() or not self.acquisition_running:
                    break
                try:
                    raw, frames = poll(self.ser, parser, poll_cmd)
                    if not frames:
                        warnings.warn(
                            f"[PYDAQ] Data parsing error: Invalid binary frame from Arduino: {raw}",
                            stacklevel=2,
                        )
                        self._wait_for_next_cycle(st_worker, k, stop_event)
                        continue

                    time_now = self.timing.extend(frames)[0]
                    volts = frames[-1][1]
                    x = np.array([volts[idx] for idx in ch_indices], dtype=np.float64).reshape(
                        -1, 1
                    )
                    e, u, y = self._compute_lqr_step(
                        x, k, x_ref_mat, traj_x, u_eq_mat, traj_u, C_mat, D_mat
                    )

                    u_to_plot = []
                    msg_parts = []
                    for i, ch in enumerate(self.ao_channels):
                        u_val = np.clip(float(u.flat[i]), 0, 5)
                        u_to_plot.append(u_val)
                        duty = int((u_val / 5.0) * 255)
                        msg_parts.append(f"{ch.replace('D', '')}:{duty}")

                    actuate(self.ser, self.timing, "W:" + ",".join(msg_parts) + "\n")
                    buffer.append_sample(time_now, self._build_lqr_sample(x, e, u_to_plot, y))

                except InterruptedError:
                    break
                except (ValueError, UnicodeDecodeError, IndexError):
                    warnings.warn(
                        f"[PYDAQ] Data parsing error: Invalid multichannel read from Arduino: {raw}",
                        stacklevel=2,
                    )
                    self._wait_for_next_cycle(st_worker, k, stop_event)
                    continue

                num_cycles_performed += 1
                self._wait_for_next_cycle(st_worker, k, stop_event)

        except serial.SerialException as err:
            warnings.warn(
                f"[PYDAQ] Hardware error: Failed to open serial port {self.com_port}. Details: {err}",
                stacklevel=2,
            )
        finally:
            if self.timing:
                self.timing.complete = buffer.count == self.cycles
            if hasattr(self, "ser") and self.ser.is_open:
                try:
                    suspend(self.ser, self.timing)
                    stop_parts = [f"{ch.replace('D', '')}:0" for ch in self.ao_channels]
                    self.ser.write((",".join(stop_parts) + "\n").encode())
                except Exception:
                    pass
                self.ser.close()
            self._log_lqr_worker_summary(st_worker, num_cycles_performed)

    def _run_lqr_control(
        self, worker, realtime_title, final_title, show_pwm_axis=False, save_error=True
    ):
        """Shared runner for Arduino and NI-DAQ LQR control sessions."""
        if not self._check_lqr_dimensions():
            return

        self._check_path()
        self.timing = None
        self.ni_timing = None
        self._calculate_lqr_gain()
        self.cycles = sample_count(self.session_duration, self.ts)

        n_outputs = np.array(self.C).shape[0] if self.C is not None else len(self.channels)
        out_keys = [f"y{i + 1}" for i in range(n_outputs)]
        buf_keys = (
            [f"x:{ch}" for ch in self.channels]
            + [f"e:{ch}" for ch in self.channels]
            + [f"u:{ch}" for ch in self.ao_channels]
            + [f"y:{k}" for k in out_keys]
        )

        self.time_var = []
        self.state_h = {ch: [] for ch in self.channels}
        self.error_h = {ch: [] for ch in self.channels}
        self.input_h = {ch: [] for ch in self.ao_channels}
        self.output_h = {k: [] for k in out_keys}

        self.acquisition_running = True
        self.plot_closed_by_user = False

        print("\n[PYDAQ] Running LQR Control ...")
        capacity = max(64, min(self.cycles + 16, 16384))
        buffer = GrowableChannelBuffer(buf_keys, initial_capacity=capacity)

        if self.plot_mode == "realtime":
            self.title = realtime_title
            self._start_updatable_plot_lqr(title_str=self.title, show_pwm_axis=show_pwm_axis)
            if self.fig is not None:
                self._connect_plot_close(self._on_plot_close)
                # Allocate curves before the first feedback deadline.
                self.fig.update_lqr([], self.output_h, self.state_h, self.error_h, self.input_h)
                self.fig.process_events()

        def _on_plot(t_arr, d_map):
            self._update_plot_lqr(
                time_values=t_arr,
                y_values={k: d_map[f"y:{k}"] for k in out_keys},
                x_state_values={ch: d_map[f"x:{ch}"] for ch in self.channels},
                e_values={ch: d_map[f"e:{ch}"] for ch in self.channels},
                u_values={ch: d_map[f"u:{ch}"] for ch in self.ao_channels},
            )

        def _pump_events():
            if self.fig is not None:
                self.fig.process_events()

        session = AcquisitionSession(
            worker_fn=worker,
            plot_mode=self.plot_mode,
            on_plot=_on_plot if self.plot_mode == "realtime" else None,
            process_events=_pump_events if self.plot_mode == "realtime" else None,
            plot_interval_s=0.1,
        )
        self._session = session
        try:
            session.run(buffer)
        finally:
            self._session = None
            self.acquisition_running = False
        self.acquisition_error = session.worker_error

        self.time_var, d_lists = buffer.to_lists()
        self.state_h = {ch: d_lists[f"x:{ch}"] for ch in self.channels}
        self.error_h = {ch: d_lists[f"e:{ch}"] for ch in self.channels}
        self.input_h = {ch: d_lists[f"u:{ch}"] for ch in self.ao_channels}
        self.output_h = {k: d_lists[f"y:{k}"] for k in out_keys}

        if self.save and self.time_var:
            print("\n[PYDAQ] Saving data ...")
            self._new_run_folder("lqr_control")
            self._save_data(self.time_var, "time.dat")
            if self.timing:
                self.timing.save(self.path)
                if hasattr(self.timing, "host_events"):
                    self._save_data([t / 1e6 for _, t in self.timing.events], "control_time.dat")
                if len(self.channels) > 1:
                    self._save_data(self.timing.columns(len(self.time_var)), "states_time.dat")
            if self.ni_timing:
                self.ni_timing.save(self.path, self.time_var, self.cycles)
                if self.ni_timing.channel_interval_s is not None:
                    self._save_data(self.ni_timing.columns(self.time_var), "states_time.dat")
                self._save_data(self.control_times, "control_time.dat")
            self._save_data(self.state_h, "states.dat")
            if save_error:
                self._save_data(self.error_h, "error.dat")
            self._save_data(self.input_h, "control.dat")
            self._save_data(self.output_h, "output.dat")
            if not self.save_errors:
                print("\n[PYDAQ] Data saved ...")

        if self.plot_mode == "end" and self.time_var:
            self.title = final_title
            self._start_updatable_plot_lqr(title_str=self.title, show_pwm_axis=show_pwm_axis)
            self._update_plot_lqr(
                time_values=self.time_var,
                y_values=self.output_h,
                x_state_values=self.state_h,
                e_values=self.error_h,
                u_values=self.input_h,
            )
            self._show_final_plot()

        if self.plot_mode == "realtime" and self.acquisition_error and not buffer.count:
            self._close_plot_window()
        elif self.plot_mode == "realtime" and self.fig is not None and not self.plot_closed_by_user:
            print("\n[PYDAQ] Plot remains open. Close window manually to exit.")
            self._show_final_plot()

        return

    def lqr_control_arduino(self):
        """
        This method performs the LQR control using an Arduino board for given parameters.

        :example:
            lqr_control_arduino()

        """
        self._use_default_channels_of("arduino")
        return self._run_lqr_control(
            worker=self._lqr_control_worker_arduino,
            realtime_title=f"PYDAQ - LQR Control (Arduino), Port: {self.com_port}",
            final_title="PYDAQ - Final LQR Control (Arduino)",
            show_pwm_axis=True,
            save_error=True,
        )

    def _lqr_control_worker_nidaq(self, buffer, stop_event):
        st_worker = None
        num_cycles_performed = 0
        n_ao = len(self.ao_channels)
        task_ao = None
        task_ai = None
        io = None

        try:
            task_ao = nidaqmx.Task()
            task_ai = nidaqmx.Task()
            ai_str = ",".join([f"{self.device}/{ch}" for ch in self.channels])
            ao_str = ",".join([f"{self.device}/{ch}" for ch in self.ao_channels])

            task_ai.ai_channels.add_ai_voltage_chan(ai_str, terminal_config=self.terminal)
            task_ao.ao_channels.add_ao_voltage_chan(ao_str, min_val=0, max_val=5)
            n_ai = len(self.channels)
            self.ni_timing = NITiming(self.device, self.ts, self.channels)
            self.control_times = []
            io = SingleSampleIO(task_ai, n_ai, task_ao, n_ao, clock=self.ni_timing)

            C_mat = np.array(self.C) if self.C is not None else np.eye(n_ai)
            D_mat = np.array(self.D) if self.D is not None else np.zeros((C_mat.shape[0], n_ao))
            x_ref_mat, traj_x, u_eq_mat, traj_u = self._prepare_lqr_references(n_ai, n_ao)

            st_worker = time.perf_counter()
            for k in range(self.cycles):
                if not self.acquisition_running:
                    break

                x = io.read().reshape(-1, 1)
                e, u, y = self._compute_lqr_step(
                    x, k, x_ref_mat, traj_x, u_eq_mat, traj_u, C_mat, D_mat
                )
                u_out = [np.clip(float(u.flat[i]), 0, 5) for i in range(n_ao)]
                io.write(u_out)

                self.control_times.append(io.write_time)
                buffer.append_sample(io.read_time, self._build_lqr_sample(x, e, u_out, y))

                num_cycles_performed += 1
                if not io.hardware:
                    self._wait_for_next_cycle(st_worker, k, stop_event)
        except Exception as err:
            if self.ni_timing:
                self.ni_timing.error = str(err)
            warnings.warn(
                f"[PYDAQ] Hardware error: NI-DAQ communication failed. Details: {err}", stacklevel=2
            )
        finally:
            if task_ao is not None:
                try:
                    if io and io.clock.strategy == "A":
                        io.pause()
                    task_ao.write(0 if n_ao == 1 else [0] * n_ao)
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
            self._log_lqr_worker_summary(st_worker, num_cycles_performed)

    def lqr_control_nidaq(self):
        """
        This method performs the LQR control using a NIDAQ board for given parameters.

        :example:
            lqr_control_nidaq()

        """
        if not self._check_nidaq_availability():
            return

        self._use_default_channels_of("nidaq")
        return self._run_lqr_control(
            worker=self._lqr_control_worker_nidaq,
            realtime_title=f"PYDAQ - LQR Control (NIDAQ). {self.device}, Channels: {self.channels}",
            final_title="PYDAQ - Final LQR Control (NIDAQ)",
            show_pwm_axis=False,
            save_error=True,
        )

    def simulate_lqr(self):
        """Executes a pure mathematical simulation of the discrete LQR."""
        if self.A is None or self.B is None or self.Q is None or self.R is None:
            warnings.warn("[PYDAQ] Matrices are not defined: Cannot simulate.", stacklevel=2)
            return

        self._calculate_lqr_gain()
        A_mat = np.array(self.A)
        B_mat = np.array(self.B)
        n_states = A_mat.shape[0]
        n_inputs = B_mat.shape[1]

        C_mat = np.array(self.C) if self.C is not None else np.eye(n_states)
        n_outputs = C_mat.shape[0]
        D_mat = np.array(self.D) if self.D is not None else np.zeros((n_outputs, n_inputs))

        if self.use_reference:
            x_ref_mat, traj_x = self._prepare_reference(self.x_ref, n_states)
            u_eq_mat, traj_u = self._prepare_reference(self.u_eq, n_inputs)
        else:
            x_ref_mat = np.zeros((1, n_states))
            u_eq_mat = np.zeros((1, n_inputs))
            traj_x = False
            traj_u = False

        x = np.zeros((n_states, 1))
        steps = sample_count(self.session_duration, self.ts)

        history_y = []
        history_u = []
        history_x = []
        history_e = []
        time_arr = []

        print("\n[PYDAQ] Running LQR Control Simulation ...")
        for k in range(steps):
            if traj_x:
                idx_x = min(k, x_ref_mat.shape[0] - 1)
                x_ref_vec = x_ref_mat[idx_x, :].reshape(n_states, 1)
            else:
                x_ref_vec = x_ref_mat.reshape(n_states, 1)

            if traj_u:
                idx_u = min(k, u_eq_mat.shape[0] - 1)
                u_eq_vec = u_eq_mat[idx_u, :].reshape(n_inputs, 1)
            else:
                u_eq_vec = u_eq_mat.reshape(n_inputs, 1)

            # Control law
            e = x - x_ref_vec
            u = -self.K @ e + u_eq_vec

            if self.output_mode == "arduino_pwm":
                u = np.clip(u, 0, 5)

            y = C_mat @ x + D_mat @ u

            # Store data
            history_y.append(y.flatten())
            history_u.append(u.flatten())
            history_x.append(x.flatten())
            history_e.append(e.flatten())
            time_arr.append(k * self.ts)

            x = A_mat @ x + B_mat @ u

        # --- PLOTTING LOGIC ---
        history_y = np.array(history_y)
        history_u = np.array(history_u)
        history_x = np.array(history_x)
        history_e = np.array(history_e)

        if self.save:
            self._check_path()
            print("\n[PYDAQ] Saving data ...")
            self._new_run_folder("lqr_control")

            state_dict = {f"x{i + 1}": history_x[:, i].tolist() for i in range(n_states)}
            error_dict = {f"e{i + 1}": history_e[:, i].tolist() for i in range(n_states)}
            input_dict = {f"u{i + 1}": history_u[:, i].tolist() for i in range(n_inputs)}
            output_dict = {f"y{i + 1}": history_y[:, i].tolist() for i in range(n_outputs)}

            self._save_data(time_arr, "time.dat")
            self._save_simulation_clock(time_arr, expected=len(time_arr))
            self._save_data(state_dict, "states.dat")
            self._save_data(error_dict, "error.dat")
            self._save_data(input_dict, "control.dat")
            self._save_data(output_dict, "output.dat")
            if not self.save_errors:
                print(f"\n[PYDAQ] Data saved to {self.path} ...")

        # Filter active plots
        active_plots = [key for key, is_active in self.plot_prefs.items() if is_active]
        n_axes = len(active_plots)

        if n_axes > 0:
            self._start_updatable_plot_lqr(
                title_str="LQR Simulation",
                show_pwm_axis=(self.output_mode == "arduino_pwm"),
            )
            self._update_plot_lqr(
                time_arr,
                {f"y{i + 1}": history_y[:, i].tolist() for i in range(n_outputs)},
                {f"x{i + 1}": history_x[:, i].tolist() for i in range(n_states)},
                {f"e{i + 1}": history_e[:, i].tolist() for i in range(n_states)},
                {f"u{i + 1}": history_u[:, i].tolist() for i in range(n_inputs)},
            )
            self._show_final_plot()

    def lqr_control_backend(
        self, backend, ai_tags, ao_tags, *, x_eq=None, u_eq=None, interlock=None
    ):
        """Run MIMO LQR control over any ``DeviceBackend`` around operating point ``(x_eq, u_eq)``."""
        from pydaq.backends.runner import BackendSessionContext, _pace_next
        from pydaq.utils.industrial_session import run_session, save_run

        ai, ao = list(ai_tags), list(ao_tags)
        self.channels = [t.name for t in ai]
        self.ao_channels = [t.name for t in ao]
        self._check_lqr_dimensions(industrial=True)
        self._calculate_lqr_gain(strict=True)
        n, m = len(ai), len(ao)
        c, d = np.asarray(self.C), np.asarray(self.D)
        xr, _ = self._prepare_reference(
            x_eq if x_eq is not None else self.x_ref if self.use_reference else None, n
        )
        ur, _ = self._prepare_reference(
            u_eq if u_eq is not None else self.u_eq if self.use_reference else None, m
        )

        def normalize(ref, size):
            if (
                not ref.size
                or not np.isfinite(ref).all()
                or (ref.size != size and ref.shape[1] != size)
            ):
                raise ValueError("Invalid LQR reference dimensions")
            return ref.reshape(-1, size)

        xr, ur = normalize(xr, n), normalize(ur, m)
        count = sample_count(self.session_duration, self.ts)
        keys = [f"y{i + 1}" for i in range(len(c))]
        groups = {"x": self.channels, "e": self.channels, "u": self.ao_channels, "y": keys}
        buffer = GrowableChannelBuffer([f"{p}:{k}" for p, names in groups.items() for k in names])

        def worker(buf, stop):
            with BackendSessionContext(backend, ai, ao, ts=self.ts, interlock=interlock) as ctx:
                self.industrial_timing = ctx.timing
                start = time.perf_counter()
                for k in range(count):
                    if stop.is_set():
                        break
                    reading, hold = ctx.read_step()
                    stamp = time.perf_counter() - start
                    x = np.array([[reading.values[ch]] for ch in self.channels])
                    e = x - xr[min(k, len(xr) - 1), :, None]
                    if not hold:
                        cmd = ur[min(k, len(ur) - 1), :, None] - self.K @ e
                        ctx.write_step(dict(zip(self.ao_channels, cmd.ravel())), dt_s=self.ts)
                    sent = ctx.guard.last_values
                    u = np.array([sent[ch] for ch in self.ao_channels])
                    buf.append_sample(
                        stamp, self._build_lqr_sample(x, e, u, c @ x + d @ u[:, None])
                    )
                    if k + 1 < count:
                        _pace_next(start, k, self.ts, stop, ctx.timing)

        finish = run_session(self, worker, buffer, "LQR Control", ai, ao, lqr=True)
        self.time_var, values = buffer.to_lists()
        self.state_h, self.error_h, self.input_h, self.output_h = (
            {k: values[f"{p}:{k}"] for k in names} for p, names in groups.items()
        )
        self.output_data, self.input_data = self.state_h, self.input_h
        extra = {
            key: np.column_stack(list(data.values()))
            for key, data in (
                ("states", self.state_h),
                ("error", self.error_h),
                ("control", self.input_h),
            )
        }
        save_run(
            self, "lqr_control", self.time_var, count, outputs=self.output_h, extra_files=extra
        )
        finish()
        return True

    lqr_control_opcua = lqr_control_backend
    lqr_control_modbus = lqr_control_backend

    def _check_lqr_dimensions(self, *, industrial=False):
        """
        Verifies if the dimensions of matrices A and B match the selected AI and AO channels.
        Returns True if correct, False otherwise.
        """
        if industrial:
            n, m = len(self.channels), len(self.ao_channels)
            c = np.asarray(self.C)
            if not (n and m and c.ndim == 2 and len(c)):
                raise ValueError("Set LQR matrices and select inputs and outputs")
            for key, shape in dict(
                A=(n, n), B=(n, m), C=(len(c), n), D=(len(c), m), Q=(n, n), R=(m, m)
            ).items():
                mat = np.asarray(getattr(self, key), dtype=float)
                if mat.shape != shape or not np.isfinite(mat).all():
                    raise ValueError(f"Provide a finite {key} matrix of shape {shape}")
            return True
        if self.A is None or self.B is None:
            self._dim_error("Matrices A and B must be defined before running LQR!")
            return False

        A = np.array(self.A)
        B = np.array(self.B)

        n_states = len(self.channels)  # Number of AI channels
        n_inputs = len(self.ao_channels)  # Number of AO channels

        # Check matrix A: must be square and match the number of AI channels
        if A.ndim != 2 or A.shape[0] != A.shape[1] or A.shape[0] != n_states:
            self._dim_error(f"[PYDAQ] Matrix A must be {n_states}x{n_states} to match AI channels!")
            return False

        # Check matrix B: rows must match AI channels, cols must match AO channels
        if B.ndim != 2 or B.shape[0] != n_states or B.shape[1] != n_inputs:
            self._dim_error(
                f"[PYDAQ] Matrix B must be {n_states}x{n_inputs} to match AI and AO channels!"
            )
            return False

        return True
