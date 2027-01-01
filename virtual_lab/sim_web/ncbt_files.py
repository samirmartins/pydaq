"""The v0.0.9 NCbT file reader, without the desktop dialog dependencies."""
from pathlib import Path

import numpy as np


def _recording_columns(path):
    first_columns = {"prbs.dat": ("time_s",), "excitation.dat": ("time_s",), "measurement.dat": ("time_s", "setpoint_v"),
                     "control_action.dat": ("applied_voltage_v", "pwm_count")}.get(path.name.lower())
    if first_columns and path.is_file():
        with path.open(encoding="utf-8") as stream:
            header = stream.readline().split()
        if len(header) > 1 and header[0] == "#" and header[1] in first_columns:
            return header[1:]
    return []


def load_vector_file(path, field_name):
    """Load an NCbT vector from a legacy file or a named column in a DDC recording."""
    path = path.strip()
    if not path:
        raise ValueError(f"[PYDAQ] File path for {field_name} cannot be empty.")
    file_path = Path(path)
    if file_path.suffix.lower() != ".dat":
        raise ValueError(f"[PYDAQ] Invalid file for {field_name}. Only PyDAQ .dat files are supported.")
    if not file_path.is_file():
        raise ValueError(f"[PYDAQ] File not found for {field_name}: {path}")
    columns = _recording_columns(file_path)
    if columns:
        name = {"u": "applied_voltage_v", "y": "measurement_v", "r": "setpoint_v", "t": "time_s"}[field_name]
        if field_name == "u" and name not in columns and "pwm_count" in columns:
            data = np.loadtxt(file_path, usecols=columns.index("pwm_count")) * 5. / 255
        elif name not in columns:
            raise ValueError(f"[PYDAQ] {file_path.name} does not contain the {name} column.")
        else:
            data = np.loadtxt(file_path, usecols=columns.index(name))
    else:
        try:
            data = np.loadtxt(file_path, delimiter=",")
        except ValueError:
            data = np.loadtxt(file_path)
    data = np.asarray(data, dtype=float).flatten()
    if data.size == 0:
        raise ValueError(f"[PYDAQ] The {field_name} .dat file is empty.")
    if not np.all(np.isfinite(data)):
        raise ValueError(f"[PYDAQ] The {field_name} .dat file contains invalid values.")
    return data
