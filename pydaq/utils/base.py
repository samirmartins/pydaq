import ast
import math
import operator
import os
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import serial
import serial.tools.list_ports

FIRMWARE_MISSING = "[PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."


def get_default_desktop_path() -> str:
    """Return the user's Desktop directory, supporting localized Linux XDG desktops with a home fallback."""
    home = os.path.expanduser("~")
    desktop = os.path.join(home, "Desktop")
    if os.path.isdir(desktop):
        return desktop

    user_dirs = os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"),
        "user-dirs.dirs",
    )
    if os.path.isfile(user_dirs):
        try:
            with open(user_dirs, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR="):
                        raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                        raw = os.path.normpath(raw.replace("$HOME", home))
                        if os.path.isdir(raw):
                            return raw
        except OSError:
            pass

    return home


def experiment_folder(
    base_dir: str | Path | None, prefix: str, *, now: datetime | None = None
) -> Path:
    """Create a unique timestamped subfolder ``<prefix>_YYYY-MM-DD_HH-MM-SS`` inside ``base_dir``."""
    root = Path(base_dir or get_default_desktop_path()).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    base_name = f"{prefix}_{stamp}"
    suffix = 1
    while True:
        name = base_name if suffix == 1 else f"{base_name}_{suffix:02d}"
        candidate = root / name
        try:
            candidate.mkdir(exist_ok=False)
            return candidate
        except FileExistsError:
            suffix += 1


def build_timing_summary(
    times: Any,
    requested_s: float | None = None,
    *,
    source: str,
    expected: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a DataAcquisition-compatible timing.json dictionary from recorded timestamps."""
    arr = (
        np.asarray(times, dtype=np.float64).ravel()
        if times is not None
        else np.empty(0, dtype=np.float64)
    )
    delta = np.diff(arr) if arr.size >= 2 else np.empty(0, dtype=np.float64)
    if requested_s is not None and delta.size:
        regular = bool(
            np.all(delta > 0)
            and np.all(np.abs(delta - requested_s) <= max(16e-6, 0.1 * requested_s))
        )
    else:
        regular = bool(delta.size == 0 or np.all(delta > 0))
    complete = expected is None or arr.size == expected
    valid = bool(complete and arr.size > 0 and (delta.size == 0 or np.all(delta > 0)))
    summary = {
        "unit": "s",
        "source": source,
        "requested_s": float(requested_s) if requested_s is not None else None,
        "samples": int(arr.size),
        "complete": bool(complete),
        "regular": regular,
        "valid": valid,
        "intervals_s": (
            {
                "min": float(delta.min()),
                "max": float(delta.max()),
                "p99": float(np.percentile(delta, 99)),
            }
            if delta.size
            else {}
        ),
    }
    if extra:
        summary.update(extra)
    return summary


def save_timing_json(directory: str | Path, payload: Any, *, section: str | None = None) -> Path:
    """Atomically write or merge metadata into the single ``timing.json`` file of an experiment."""
    import json
    from tempfile import NamedTemporaryFile

    target = Path(directory) / "timing.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    merged = {}
    if target.is_file():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                merged = existing
        except (OSError, ValueError):
            merged = {}
    if section is None:
        merged.update(payload)
    else:
        merged[section] = payload

    handle = NamedTemporaryFile(mode="w", dir=target.parent, encoding="utf-8", delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            json.dump(merged, handle, indent=2)
            handle.write("\n")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def align_held_input_for_plot(times, values, input_times, *, initial=None):
    """Align zero-order-hold input transitions to the discrete sample clock for plotting.

    Hardware writes occur shortly after the ADC scan (``t_read[k] < t_write[k] < t_read[k+1]``).
    Because the measured output is linearly interpolated from ``t_read[k]`` to ``t_read[k+1]``,
    plotting the input edge at ``t_write[k]`` makes the output appear to change before the input.
    Snapping each known write timestamp onto the preceding sample timestamp ``t_read[k]`` keeps
    the discrete ZOH display causal while leaving saved ``input_time.dat`` / ``timing.json`` exact.
    """
    t = np.asarray(times, dtype=np.float64).ravel()
    v = np.asarray(values, dtype=np.float64).ravel()
    w = np.asarray(input_times, dtype=np.float64).ravel()
    n = min(t.size, v.size, w.size)
    if n == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    t, v, w = t[:n], v[:n], w[:n]
    known = np.isfinite(w)
    x = np.where(known, w, t)
    y = np.where(known, v, np.nan)
    in_range = known & (x >= t[0])
    if np.any(in_range):
        idx = np.searchsorted(t, x[in_range], side="right") - 1
        x[in_range] = t[np.clip(idx, 0, t.size - 1)]
    if initial is not None and x[0] > 0:
        x, y = np.r_[0.0, x], np.r_[initial, y]
    changes = np.r_[True, y[1:] != y[:-1]]
    x, y = x[changes], y[changes]
    if x[-1] < t[-1]:
        x, y = np.r_[x, t[-1]], np.r_[y, y[-1]]
    return x, y


_CALIBRATION_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: math.pow,  # floats overflow at once; huge integers would freeze the program
}

_CALIBRATION_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_CALIBRATION_FUNCS = {
    "abs": abs,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "exp": math.exp,
    "log": math.log,
    "log10": math.log10,
    "sqrt": math.sqrt,
}


def _eval_calibration_node(node, x):
    """Recursively evaluate a restricted arithmetic/math AST node for variable x."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError(f"Unsupported constant: {node.value!r}")
    if isinstance(node, ast.Name):
        if node.id == "x":
            return x
        raise ValueError(f"Unsupported variable: {node.id}")
    if isinstance(node, ast.UnaryOp) and type(node.op) in _CALIBRATION_UNARY_OPS:
        return _CALIBRATION_UNARY_OPS[type(node.op)](_eval_calibration_node(node.operand, x))
    if isinstance(node, ast.BinOp) and type(node.op) in _CALIBRATION_BIN_OPS:
        return _CALIBRATION_BIN_OPS[type(node.op)](
            _eval_calibration_node(node.left, x),
            _eval_calibration_node(node.right, x),
        )
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _CALIBRATION_FUNCS
        and not node.keywords
        and len(node.args) == 1
    ):
        return _CALIBRATION_FUNCS[node.func.id](_eval_calibration_node(node.args[0], x))
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


try:
    import nidaqmx
    from nidaqmx.constants import TerminalConfiguration
    from nidaqmx.system import System

    NIDAQ_AVAILABLE = True
except (ImportError, OSError, Exception):
    nidaqmx = None
    System = None
    NIDAQ_AVAILABLE = False

    class TerminalConfiguration:  # type: ignore[no-redef]
        DIFF = "Diff"
        RSE = "RSE"
        NRSE = "NRSE"


def is_nidaq_available():
    """Check lazily whether the NI-DAQmx driver is usable without probing at import time."""
    if not NIDAQ_AVAILABLE or nidaqmx is None:
        return False
    try:
        list(nidaqmx.system.System.local().devices)
        return True
    except (OSError, Exception):
        return False


class Base:
    """
    Base class for data acquisition and to send data.
    """

    def __init__(self):
        # Terminal configuration Map
        self.term_map = {
            "Diff": TerminalConfiguration.DIFF,
            "RSE": TerminalConfiguration.RSE,
            "NRSE": TerminalConfiguration.NRSE,
        }

        # Initialize plot related attributes
        self.fig = None
        self.ax = None
        self.line = None
        self.line2 = None

    def _new_run_folder(self, prefix):
        """Keep repeated runs side by side unless the caller changed the destination."""
        previous = getattr(self, "saved_path", None)
        base = previous.parent if previous is not None and self.path == str(previous) else self.path
        self.save_errors = []
        self.saved_path = experiment_folder(base, prefix)
        self.path = str(self.saved_path)
        return self.saved_path

    def _check_path(self):
        """Method to check if path was or not defined by the user"""

        # Checking if path was or not defined by the user
        if self.path is None:  # Saving in Desktop if it is not defined
            self.path = get_default_desktop_path()

        # Check if able to save data in defined path
        if not os.path.exists(self.path):
            warnings.warn(
                "[PYDAQ] Defined path does not exist! Please redefine the path and run the code again.",
                stacklevel=2,
            )
            return

    def _open_serial(self):
        """Opening ports for serial communication (PyDAQ firmware v2 @ 500000 baud)."""
        from pydaq.utils.arduino_protocol import BAUD_RATE_V2

        existing = getattr(self, "ser", None)
        if (
            existing is not None
            and existing.isOpen()
            and getattr(existing, "port", None) == self.com_port
        ):
            return

        self.ser = serial.Serial()
        self.ser.dtr = True
        self.ser.baudrate = BAUD_RATE_V2
        self.ser.port = self.com_port  # Defining port
        self.ser.timeout = 1.0
        self.ser.write_timeout = 1.0

        if not self.ser.isOpen():  # Open port if not openned
            self.ser.open()  # Opening port

    def _close_serial(self):
        ser = getattr(self, "ser", None)
        if ser is not None and getattr(ser, "is_open", False):
            ser.close()

    def _pace_chunks(self, start, n_samples, stop_event, *, rate=None):
        """Wait for the end of the samples already read from a board that keeps its own time.

        Samples always arrive a few milliseconds late, which does not change their
        time. Only a computer that falls well behind deserves a warning.
        """
        timing = getattr(self, "timing", None)
        period = timing.period * timing.tick_us / 1e6 if timing and timing.period else self.ts
        if rate is not None:
            period = 1.0 / rate
        ahead = start + n_samples * period - time.perf_counter()
        if ahead > 0:
            stop_event.sleep(ahead)
        elif ahead < -max(period, 0.5):
            if timing:
                timing.overruns += 1
                warnings.warn(
                    "[PYDAQ] Host is behind the Arduino stream. Check losses in timing.json.",
                    stacklevel=2,
                )
                return
            if getattr(self, "ni_timing", None):
                self.ni_timing.host_overruns += 1
            warnings.warn(
                "[PYDAQ] Host is behind the NI sample clock. Check the driver sample counts.",
                stacklevel=2,
            )

    @staticmethod
    def _warn_stream_problems(parser):
        if parser.dropped_frames > 0:
            warnings.warn(
                f"[PYDAQ] {parser.dropped_frames} Arduino frame(s) dropped during acquisition. Consider increasing ts.",
                stacklevel=2,
            )
        if getattr(parser, "overflow", False):
            warnings.warn(
                "[PYDAQ] Arduino output queue overflow. Input history is incomplete.", stacklevel=2
            )
        if parser.late_outputs:
            warnings.warn(
                "[PYDAQ] The Arduino received an output change too late, so the saved input may be "
                "shifted in time. Consider increasing ts.",
                stacklevel=2,
            )

    def _start_updatable_plot(
        self, title_str="Data Acquisition", *, show_pwm_axis=False, ylabel="Voltage (V)"
    ):
        """Start an interactive pyqtgraph real-time plot window."""
        from pydaq.guis.realtime_plot import RealtimePlotWindow

        self.fig = RealtimePlotWindow(title=title_str, live=True)
        self.fig._label = "iter_plot"
        self.ax = self.fig.configure_standard(ylabel=ylabel, xlabel="Time (s)", title=title_str)
        if show_pwm_axis:
            self.fig.plot_widget.add_pwm_axis("main")
        self.fig.show()
        self.fig.process_events()

    def _connect_plot_close(self, callback):
        if self.fig is not None:
            self.fig.connect_close(callback)

    def _show_final_plot(self):
        if self.fig is not None:
            self.fig.show_blocking()

    def _close_plot_window(self):
        if self.fig is not None:
            try:
                self.fig.close()
            except Exception:
                pass

    def _update_plot(
        self,
        x_values,
        y1_values,
        y2_values=None,
        y1_label="Original Data",
        y2_label="Filtered Data",
        channel_names=None,
        y2_channel_names=None,
        step=False,
        *,
        y2_times=None,
        y2_initial=None,
    ):
        """Update the pyqtgraph plot window in place (zero axes clear/redraw)."""
        if self.fig is None or self.ax is None:
            warnings.warn("Plot not initialized. Call _start_updatable_plot first.", stacklevel=2)
            return

        title = self.title if hasattr(self, "title") and self.title else "Data Acquisition"
        self.fig.setWindowTitle(title)
        self.fig.plot_widget.set_panel_title("main", title)
        pw = self.fig.plot_widget
        held_input = y2_times is not None

        def update_secondary(curve_id, times, values):
            if not held_input:
                pw.update_curve(curve_id, times, values)
                return
            # The command stays in force until the next change. Keep unknown commands as gaps.
            x, y = align_held_input_for_plot(times, values, y2_times, initial=y2_initial)
            pw.update_curve(curve_id, x, y, track_time=False)

        if isinstance(x_values, dict):
            keys = list(x_values.keys())
            ch_map_y1 = (
                {keys[i]: channel_names[i] for i in range(min(len(keys), len(channel_names)))}
                if isinstance(channel_names, list)
                else {}
            )
            ch_map_y2 = (
                {keys[i]: y2_channel_names[i] for i in range(min(len(keys), len(y2_channel_names)))}
                if isinstance(y2_channel_names, list)
                else ch_map_y1
            )

            for idx, ch in enumerate(keys):
                if len(x_values[ch]) == 0:
                    continue

                disp_y1 = ch_map_y1.get(ch, str(ch))
                disp_y2 = ch_map_y2.get(ch, str(ch))
                lbl_y1 = f"{y1_label} - ({disp_y1})"
                lbl_y2 = f"{y2_label} - ({disp_y2})"

                cid1 = f"y1:{ch}"
                if cid1 not in pw._curves:
                    pw.add_curve(
                        "main",
                        cid1,
                        label=lbl_y1,
                        color="#4EA8DE" if idx == 0 else None,
                        step_mode=step,
                    )
                else:
                    pw.curve(cid1).opts["name"] = lbl_y1
                pw.update_curve(cid1, x_values[ch], y1_values[ch])

                if (
                    y2_values is not None
                    and ch in y2_values
                    and len(y2_values[ch]) > 0
                    and (not isinstance(y2_channel_names, list) or ch in ch_map_y2)
                ):
                    cid2 = f"y2:{ch}"
                    if cid2 not in pw._curves:
                        pw.add_curve(
                            "main",
                            cid2,
                            label=lbl_y2,
                            color="#E71D36" if idx == 0 else None,
                            dashed=True,
                            step_mode=held_input,
                        )
                    else:
                        pw.curve(cid2).opts["name"] = lbl_y2
                    update_secondary(cid2, x_values[ch], y2_values[ch])
        else:
            if "y1:single" not in pw._curves:
                pw.add_curve("main", "y1:single", label=y1_label, color="#4EA8DE", step_mode=step)
            pw.update_curve("y1:single", x_values, y1_values)

            if y2_values is not None:
                if "y2:single" not in pw._curves:
                    pw.add_curve(
                        "main",
                        "y2:single",
                        label=y2_label,
                        color="#E71D36",
                        dashed=True,
                        step_mode=held_input,
                    )
                update_secondary("y2:single", x_values, y2_values)

        self.fig.process_events()

    def _save_data(self, data, name, *, raise_on_error=False):
        """
        Method to save data in self.path with name.
        Handles multi-channel dicts (saves as matrices) and lists (saves as 1D arrays).
        Outputs a space-separated .dat file containing only numerical values.
        Set raise_on_error to propagate filesystem errors to the caller.
        """
        if (
            name.endswith("time.dat")
            and isinstance(data, dict)
            and len({len(v) for v in data.values()}) > 1
        ):
            raise ValueError("Unequal timestamp column lengths")
        full_path = os.path.join(self.path, name)
        try:
            os.makedirs(self.path, exist_ok=True)

            with open(full_path, "w") as file:
                # Handle dictionaries (Matrices: multiple columns separated by space)
                if isinstance(data, dict):
                    channels = list(data.keys())
                    if not channels:
                        return

                    ref_ch = channels[0]
                    n_samples = len(data[ref_ch])

                    for i in range(n_samples):
                        row_vals = []
                        for ch in channels:
                            val = data[ch][i] if i < len(data[ch]) else 0.0
                            row_vals.append(
                                str(float(val)) if name.endswith("time.dat") else f"{val:.6f}"
                            )
                        file.write(" ".join(row_vals) + "\n")

                # Handle lists (1D Arrays: single column)
                elif isinstance(data, list):
                    for d in data:
                        file.write(str(d) + "\n")

        except OSError as e:
            if raise_on_error:
                raise
            if hasattr(self, "save_errors"):
                self.save_errors.append(f"{name}: {e}")
            warnings.warn(f"Error saving data to {full_path}: {e}", stacklevel=2)

    def _nidaq_info(self):
        """Gathering NIDAQ info"""

        # Getting all available devices
        self.device_names = []
        self.device_categories = []
        self.device_type = []

        if not is_nidaq_available():
            return  # Exit gracefully if drivers are missing

        self.local_system = nidaqmx.system.System.local()

        for device in self.local_system.devices:
            self.device_names.append(device.name)
            self.device_categories.append(device.product_category)
            self.device_type.append(device.product_type)

    @staticmethod
    def _eval_calibration_equation(output, equation, equation_name):
        """Safely evaluate a user calibration equation in x, returning output on empty/error."""
        if not equation or not equation.strip():
            return output

        try:
            tree = ast.parse(equation, mode="eval")
            return float(_eval_calibration_node(tree.body, output))
        except Exception as e:
            print(f"\n[PYDAQ] Error evaluating {equation_name}: {e}")
            return output

    @staticmethod
    def adjust_string(label_string):
        spaced_string = " ".join(label_string.split("_"))
        return spaced_string.capitalize()

    @staticmethod
    def get_acronym(string):
        if string == "R2 score":
            return "R2S"
        else:
            oupt = string[0]

            for i in range(1, len(string)):
                if string[i - 1] == " ":
                    oupt += string[i]
            return oupt.upper()

    def _start_updatable_plot_lqr(
        self, title_str="PYDAQ - LQR Control", show_pwm_axis=False, *, y_unit="", u_unit="V"
    ):
        """Initialize stacked pyqtgraph subplots for LQR (y, x, e, u)."""
        from pydaq.guis.realtime_plot import RealtimePlotWindow

        if not hasattr(self, "plot_prefs"):
            self.plot_prefs = {"y": True, "x": True, "e": True, "u": True}

        self.active_plots = [key for key, is_active in self.plot_prefs.items() if is_active]
        if not self.active_plots:
            self.fig = None
            return

        self.title = title_str
        self.fig = RealtimePlotWindow(
            title=title_str, size=(960, max(360, 220 * len(self.active_plots))), live=True
        )
        self.fig.configure_lqr(
            active_plots=self.active_plots,
            show_pwm_axis=show_pwm_axis,
            y_unit=y_unit,
            u_unit=u_unit,
        )
        self.ax_map = self.fig.plot_widget._panels
        if show_pwm_axis and "u" in self.fig.plot_widget._secondary_views:
            self.ax_u_pwm = self.fig.plot_widget._secondary_views["u"]
        self.fig.show()
        self.fig.process_events()

    def _update_plot_lqr(self, time_values, y_values, x_state_values, e_values, u_values):
        """Update only the dynamically selected LQR pyqtgraph subplots in place."""
        if self.fig is None or not hasattr(self, "ax_map"):
            return

        self.fig.update_lqr(time_values, y_values, x_state_values, e_values, u_values)
        self.fig.process_events()

    def _board_time(self, channels, period=None, **scale):
        from .arduino_protocol import negotiate_timing
        from .streaming import BoardTime

        try:
            pins = [
                p
                for p in getattr(self, "ao_channels", None) or []
                if str(p).upper().startswith("D")
            ]
            parser = negotiate_timing(self.ser, channels, pins=pins, **scale)
            if period is not None and getattr(self.ser, "pydaq4", False):
                from .arduino_blocks import negotiate_link

                parser.baud = negotiate_link(self.ser, parser)
                period = round(period / parser.tick_us)
        except Exception:
            self.ser.close()
            raise
        requested = self.ts if hasattr(self, "ts") else self.period
        self.timing = BoardTime(parser, channels, requested, period)
        if period is None:
            from .arduino_schedule import enable

            try:
                enable(self.ser, self.timing, self.ao_channels)
            except Exception:
                self.ser.close()
                raise
        return parser

    def _verify_timed_firmware(self):
        """Check measurement capability before the GUI starts a hardware session."""
        from .arduino_protocol import negotiate_timing

        if not self._verify_arduino_firmware():
            return False
        negotiate_timing(self.ser, [0])
        return True

    def _save_simulation_clock(self, times=None, expected=None):
        requested = getattr(self, "ts", getattr(self, "period", None))
        save_timing_json(
            self.path,
            build_timing_summary(times, requested, source="simulation", expected=expected),
        )

    def _verify_arduino_firmware(self):
        """Verify that the PyDAQ v2 firmware (PYDAQ2.1 @ 500000 baud) is running on the board.

        Sends ``0\\n`` to stop any active stream and zero actuator outputs, then
        performs the ``V\\n -> PYDAQ2.1`` handshake.
        """
        from pydaq.utils.arduino_protocol import verify_firmware_v2

        try:
            return verify_firmware_v2(self.ser)
        except Exception:
            return False

    # NEW: Added method to trigger the dimension error window
    def _dim_error(self, message="Dimension mismatch error!"):
        """Generic dimension error window"""
        from ..guis.error_window_gui import Error_window

        error_w = Error_window()
        error_w.ui.confirm.setText(message)
        error_w.exec()

    def _use_default_channels_of(self, board):
        """Replace the default channels of the other board; channels set by the user are kept."""
        defaults = {"arduino": (["A0"], ["D9"]), "nidaq": (["ai0"], ["ao0"])}
        ai, ao = defaults[board]
        other_ai, other_ao = defaults["nidaq" if board == "arduino" else "arduino"]
        if self.channels == other_ai:
            self.channels = list(ai)
        if self.ao_channels == other_ao:
            self.ao_channels = list(ao)

    def _check_nidaq_availability(self):
        """Checks if NIDAQ drivers are installed and loaded."""
        if not is_nidaq_available():
            from ..guis.error_window_gui import Error_window

            error_w = Error_window()
            error_w.ui.confirm.setText("[PYDAQ] NI-DAQmx drivers not found! Please install NI-MAX.")
            error_w.exec()
            return False
        return True
