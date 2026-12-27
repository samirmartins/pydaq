"""File I/O and offline NCbT parameter estimation helpers for Data-Driven Control."""

import json
from pathlib import Path

import numpy as np

from ..data_driven_control import DataDrivenControl
from .excitation import recording_offset, validate_ddc_samples


def _recording_columns(path):
    first_columns = {
        "prbs.dat": ("time_s",),
        "excitation.dat": ("time_s",),
        "measurement.dat": ("time_s", "setpoint_v"),
        "control_action.dat": ("applied_voltage_v", "pwm_count"),
    }.get(path.name.lower())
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
        raise ValueError(
            f"[PYDAQ] Invalid file for {field_name}. Only PyDAQ .dat files are supported."
        )
    if not file_path.is_file():
        raise ValueError(f"[PYDAQ] File not found for {field_name}: {path}")
    columns = _recording_columns(file_path)
    if columns:
        name = {"u": "applied_voltage_v", "y": "measurement_v", "r": "setpoint_v", "t": "time_s"}[
            field_name
        ]
        if field_name == "u" and name not in columns and "pwm_count" in columns:
            data = np.loadtxt(file_path, usecols=columns.index("pwm_count")) * 5.0 / 255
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


def estimate_rho_from_files(
    u_path,
    y_path,
    r_path,
    t_path,
    *,
    beta,
    num_M,
    den_M,
    period,
    l,
    numerator,
    denominator,
    setpoint,
    unit,
):
    """Run NCbT on recorded u and y (closed loop when r is given) and describe the estimate."""
    combined_excitation = False
    if u_path and (not y_path or u_path == y_path):
        source = Path(u_path.strip())
        if source.name.lower() in ("prbs.dat", "excitation.dat") and _recording_columns(source):
            y_path = u_path
            t_path = t_path or u_path
            combined_excitation = source.name.lower() == "excitation.dat"
    # u and y are required
    if not u_path or not y_path:
        raise ValueError("Missing u or y data files. Both are required for NCbT.")

    # Report which file failed to load
    try:
        u = load_vector_file(u_path, "u")
    except Exception as e:
        raise ValueError(f"Failed to load u file '{u_path}': {e}") from e

    try:
        y = load_vector_file(y_path, "y")
    except Exception as e:
        raise ValueError(f"Failed to load y file '{y_path}': {e}") from e

    # t is optional
    if t_path:
        try:
            t = load_vector_file(t_path, "t")
        except Exception as e:
            raise ValueError(f"Failed to load t file '{t_path}': {e}") from e
    else:
        t = None

    # Controller without rho; NCbT estimates it below
    ddc = DataDrivenControl(
        rho=None,
        beta=beta,
        setpoint=setpoint,
        numerator=numerator,
        denominator=denominator,
        calibration_equation_vu="1*x",
        calibration_equation_uv="1*x",
        unit=unit,
        period=period,
    )

    # Closed loop when r is given
    if r_path:
        try:
            r = load_vector_file(r_path, "r")
        except Exception as e:
            raise ValueError(f"Failed to load r file '{r_path}': {e}") from e

        # Every vector must have the same length
        if len(u) != len(y) or len(u) != len(r) or (t is not None and len(u) != len(t)):
            raise ValueError("u, y, r and t (if provided) must have the same length.")

        rho = ddc.tune_ncbt_closed_loop(
            u=u, y=y, r=r, num_M=num_M, den_M=den_M, Ts=period, t=t, l=l, beta=beta
        )
        mode_text = "NCbT mode: Closed-loop"
        call_text = f"NCbT_closed(u, y, r, num_M, den_M, Ts={period}, l={l})"
    else:
        # Open loop: no r
        if t is not None and len(u) != len(t):
            raise ValueError("u, y and t must have the same length.")

        mode_text = "NCbT mode: Open-loop"
        if combined_excitation:
            info = None
            timing_file = source.parent / "timing.json"
            legacy_metadata = source.with_suffix(".json")
            if timing_file.exists():
                timing_data = json.loads(timing_file.read_text(encoding="utf-8"))
                if isinstance(timing_data, dict) and isinstance(
                    timing_data.get("excitation"), dict
                ):
                    info = timing_data["excitation"]
            if info is None and legacy_metadata.exists():
                info = json.loads(legacy_metadata.read_text(encoding="utf-8"))
            if info is not None:
                if recording_offset(info, len(u), period):
                    u, y, t = u[1:], y[:-1], t[:-1]
            else:
                mode_text += " (no metadata, completeness unverified)"
            validate_ddc_samples(t, u, y, len(u), period, l, len(beta))
        rho = ddc.tune_ncbt_open_loop(
            u=u,
            y=y,
            num_M=num_M,
            den_M=den_M,
            Ts=period,
            t=t,
            l=l,
            beta=beta,
        )
        call_text = f"NCbT_open(u, y, num_M, den_M, Ts={period}, l={l})"

    # Text shown in the rho box
    rho_display = f"{mode_text}\nUsing: {call_text}\n\nEstimated rho:\n"
    for i, val in enumerate(rho):
        rho_display += f"rho[{i}] = {val:.10g}\n"
    return ddc, rho, rho_display
