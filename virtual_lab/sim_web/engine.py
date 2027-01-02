"""Headless session engine orchestrating all PYDAQ operations over virtual plants and boards."""

from __future__ import annotations

import base64
import json
import math
import tempfile
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from typing import Any

import numpy as np

from pydaq.utils.arx_transfer import arx_coefficients, inverse_bilinear
from pydaq.utils.excitation import (ExcitationWaveform, excitation_metadata, generate_excitation,
                                    save_excitation_record, validate_ddc_samples)
from pydaq.utils.identification import IdentificationFit, IdentificationRecord
from pydaq.utils.prbs_design import PRBSDesign, PRBSSelection, design_prbs, prbs_record

from .boards import VirtualArduinoBoard, VirtualNidaqBoard, actuator_index, create_virtual_board
from .plants import PhysicalPlant, create_plant
from .pydaq_adapter import (SEARCH_SECONDS, VirtualLabSystemIdentification, candidate_grid, identification_report,
                            plan_partition, search_display, search_report, write_ddc_recording)


@dataclass(frozen=True)
class _LivePartition:
    training: slice
    validation: slice
    lag: int

    @property
    def validation_score(self):
        return slice(self.validation.start + self.lag, self.validation.stop)

    @property
    def counts(self):
        return (self.training.stop - self.training.start, self.validation.stop - self.validation.start)


def _format_dat_rows(values: list[float] | np.ndarray, *, delimiter=",") -> str:
    arr = np.asarray(values, dtype=float)
    if arr.ndim == 1:
        return "\n".join(f"{float(v):.8g}" for v in arr) + "\n"
    return "\n".join(delimiter.join(f"{float(x):.8g}" for x in row) for row in arr) + "\n"


def _released_recordings(files: dict[str, list[float] | dict[str, list[float]]]) -> dict[str, str]:
    """Use the native whitespace serializer without reducing recording precision."""
    from pydaq.utils.base import Base

    with tempfile.TemporaryDirectory() as folder:
        target = SimpleNamespace(path=folder)
        for name, values in files.items():
            Base._save_data(target, values, name, raise_on_error=True)
        return {name: (Path(folder) / name).read_text(encoding="utf-8") for name in files}


def _released_time_columns(columns: dict[str, list[float]]) -> str:
    return _released_recordings({"time.dat": columns})["time.dat"]


def _stimulus_bounds(board_family: str) -> tuple[float, float]:
    return (0.0, 5.0) if board_family == "arduino" else (-10.0, 10.0)


def _quantize_arduino_pwm(values: np.ndarray) -> np.ndarray:
    """Quantize a custom stimulus to the Arduino 8-bit PWM grid, as the desktop does."""
    return np.round(np.clip(np.asarray(values, dtype=float) / 5.0, 0.0, 1.0) * 255.0) * (5.0 / 255.0)


def _source_defaults(kind, sample_period, duration, bounds):
    low, high = bounds
    base = (low + high) / 2
    amplitude = (high - low) / 5
    ticks = max(1, math.floor(duration / sample_period)) if sample_period > 0 else 1
    block = max(8, ticks // 3) * max(sample_period, 1e-6)
    hold = max(1, ticks // 20) * max(sample_period, 1e-6)
    period = max(duration / (4 if kind == "square" else 3), 4 * sample_period)
    return {
        "prbs": dict(bits=6, var_tb=1, seed=101, low=low, high=high),
        "sine": dict(frequency=round(1 / period, 6), amplitude=round((high - low) / 2.5, 6),
                     bias=round(base, 6), phase=0.0),
        "square": dict(frequency=round(1 / period, 6), duty=50.0, low=low, high=high),
        "aprbs": dict(low=base - amplitude, high=base + amplitude, base=base,
                      min_hold=hold, max_hold=2 * hold, seed=101),
        "multisine": dict(period=block, frequencies=[1 / block, 2 / block],
                          amplitudes=[amplitude / 2, amplitude / 2], phases=None, bias=base, seed=101),
        "chirp": dict(start=1 / block, end=2 / block, sweep="linear",
                      duration=block, amplitude=amplitude, bias=base),
        "band_limited_noise": dict(low_frequency=1 / block, high_frequency=2 / block,
                                   rms=amplitude / 4, bias=base, seed=101),
        "ternary": dict(low=base - amplitude, middle=base, high=base + amplitude, hold=hold, seed=101),
        "double_pulse": dict(base=base, first_level=base + amplitude, second_level=base - amplitude,
                             lead=hold, first=hold, gap=hold, second=hold, tail=hold),
    }[kind]


def _build_stimulus_array(cfg: dict[str, Any], ts: float, samples: int, board_family: str, *, bounds=None) -> tuple[np.ndarray, str, str]:
    """Build an Open-Loop stimulus series.

    Mirrors the desktop OpenLoopExperiment stimulus source selector: a plain step
    (legacy u_init/u_final/step_time) or a generated waveform (sine, square,
    or one of the excitation signals) with the same defaults and validation.
    """
    low, high = bounds or _stimulus_bounds(board_family)
    stimulus = cfg.get("stimulus") if isinstance(cfg.get("stimulus"), dict) else {}
    kind = str(stimulus.get("kind") or cfg.get("stimulus_kind") or "step").lower()
    params = dict(stimulus.get("params") or cfg.get("stimulus_params") or {})
    duration = samples * ts
    t_grid = np.arange(samples, dtype=float) * ts

    if kind == "step":
        u_init = float(params.get("u_init", cfg.get("u_init", 0.0)))
        u_final = float(params.get("u_final", cfg.get("u_final", 3.0)))
        step_time = float(params.get("step_time", cfg.get("step_time", min(0.5, 0.1 * duration))))
        if not low <= u_init <= high or not low <= u_final <= high:
            raise ValueError(f"Arduino stimulus values must be within [{low:g}, {high:g}] V.")
        series = np.where(t_grid >= step_time, u_final, u_init)
        return np.asarray(series, dtype=float), f"Step {u_init:g} -> {u_final:g} V at {step_time:g} s", "step"

    if kind == "sine":
        period = max(duration / 3.0, 4.0 * max(ts, 1e-6))
        freq = float(params.get("frequency", 1.0 / period))
        amp = float(params.get("amplitude", (high - low) / 2.5))
        bias = float(params.get("bias", (low + high) / 2.0))
        phase = float(params.get("phase", 0.0))
        if freq <= 0 or not math.isfinite(freq):
            raise ValueError("Frequency must be positive.")
        if amp < 0 or not math.isfinite(amp):
            raise ValueError("Amplitude must be non-negative.")
        if bias - amp < low - 1e-9 or bias + amp > high + 1e-9:
            raise ValueError(f"Sine wave values must stay within [{low:g}, {high:g}] V.")
        series = bias + amp * np.sin(2.0 * np.pi * freq * t_grid + math.radians(phase))
        series = np.clip(series, low, high)
        if board_family == "arduino":
            series = _quantize_arduino_pwm(series)
        return np.asarray(series, dtype=float), f"Sine wave {freq:g} Hz, {amp:g} V amp, {bias:g} V offset", "sine"

    if kind == "square":
        period = max(duration / 4.0, 4.0 * max(ts, 1e-6))
        freq = float(params.get("frequency", 1.0 / period))
        duty = float(params.get("duty", 50.0))
        sig_low = float(params.get("low", low))
        sig_high = float(params.get("high", high))
        if freq <= 0 or not math.isfinite(freq):
            raise ValueError("Frequency must be positive.")
        if not 0.0 <= duty <= 100.0:
            raise ValueError("Duty cycle must be between 0% and 100%.")
        if sig_low < low or sig_high > high or sig_low > sig_high:
            raise ValueError(f"Square / PWM levels must be within [{low:g}, {high:g}] V.")
        if duty <= 0.0:
            series = np.full(samples, sig_low, dtype=float)
        elif duty >= 100.0:
            series = np.full(samples, sig_high, dtype=float)
        else:
            cycles = np.arange(samples) * (freq * ts)
            series = np.where((cycles + 2 * np.spacing(cycles)) % 1.0 < duty / 100.0, sig_high, sig_low)
        if board_family == "arduino":
            series = _quantize_arduino_pwm(series)
        return np.asarray(series, dtype=float), f"Square / PWM {freq:g} Hz, {duty:g}% duty", "square"

    # Excitation waveforms reuse the same generator as identification previews.
    exc_cfg = dict(cfg)
    exc_cfg.update({"waveform": kind, "ao_min": low, "ao_max": high})
    exc_cfg.update({k: v for k, v in params.items() if k not in ("kind",)})
    _, series = _build_excitation_array(exc_cfg, ts, samples)
    series = np.asarray(series, dtype=float)
    if board_family == "arduino":
        series = _quantize_arduino_pwm(series)
    return series, f"{kind} excitation, {samples} samples", kind


def _format_poly_latex(coeffs: np.ndarray, var: str, neg_powers: bool = False) -> str:
    terms: list[str] = []
    for power, c in enumerate(coeffs):
        val = float(c)
        if abs(val) < 1e-12:
            continue
        sign = "-" if val < 0 else ("+" if terms else "")
        mag = f"{abs(val):.4g}"
        if power == 0:
            term = mag
        else:
            exp = -power if neg_powers else power
            sym = var if exp == 1 else f"{var}^{{{exp}}}"
            term = sym if abs(abs(val) - 1.0) < 1e-9 else f"{mag}\\,{sym}"
        terms.append(f"{sign} {term}".strip() if sign else term)
    return " ".join(terms) if terms else "0"


def _build_digital_filter(cfg: dict[str, Any], ts: float) -> tuple[str, tuple[np.ndarray, np.ndarray], np.ndarray | None, str]:
    import scipy.signal as sig

    fs = 1.0 / ts
    nyq = 0.5 * fs
    kind = str(cfg.get("kind", "fir")).lower()
    mode = str(cfg.get("mode", "lowpass")).lower()
    order = max(1, int(cfg.get("order", 15 if kind == "fir" else 4)))
    raw_cut = cfg.get("cutoff", [0.2 * nyq])
    cutoffs = [float(c) for c in (raw_cut if isinstance(raw_cut, (list, tuple)) else [raw_cut])]
    if any(c <= 0.0 or c >= nyq for c in cutoffs):
        raise ValueError(f"Cutoff frequencies must lie strictly between 0 and Nyquist ({nyq:.4g} Hz).")
    if mode in ("bandpass", "bandstop"):
        if len(cutoffs) < 2 or cutoffs[0] >= cutoffs[1]:
            raise ValueError("Band filters require two strictly increasing cutoff frequencies.")
        wn: Any = [cutoffs[0], cutoffs[1]]
    else:
        wn = cutoffs[0]

    if kind == "fir":
        if mode in ("highpass", "bandstop") and order % 2 == 1:
            raise ValueError(f"FIR {mode} requires an even order to pass the Nyquist frequency.")
        numtaps = order + 1
        design_label = str(cfg.get("design", "Hamming"))
        window_map: dict[str, Any] = {
            "blackman": "blackman",
            "hamming": "hamming",
            "hann": "hann",
            "bartlett-hann": "barthann",
            "bartlett": "bartlett",
            "kaiser": ("kaiser", 5.0),
            "gauss": ("gaussian", max(1.0, numtaps / 6.0)),
        }
        window = window_map.get(design_label.lower(), "hamming")
        pass_zero: Any = {"lowpass": True, "highpass": False, "bandpass": False, "bandstop": True}[mode]
        taps = sig.firwin(numtaps, wn, window=window, pass_zero=pass_zero, fs=fs)
        return "fir", (taps, np.array([1.0])), None, design_label

    design_label = str(cfg.get("design", "Butterworth"))
    dl = design_label.lower()
    rp = max(0.05, float(cfg.get("rp", 1.0)))
    rs = max(1.0, float(cfg.get("rs", 40.0)))
    if "chebyshev" in dl and "ii" in dl:
        family = "cheby2"
    elif "chebyshev" in dl or "cheby1" in dl:
        family = "cheby1"
    elif "ellip" in dl:
        family = "ellip"
    else:
        family = "butter"
    # Never factor a high-order rounded transfer polynomial back into sections.
    zpk = sig.iirfilter(order, wn, rp=rp, rs=rs, btype=mode, ftype=family, fs=fs, output="zpk")
    return "iir", sig.zpk2tf(*zpk), sig.zpk2sos(*zpk), design_label


def _compute_bode(kind, coeffs, sos, design, ts):
    import scipy.signal as sig

    b, a = coeffs
    fs = 1.0 / ts
    if sos is None:
        w, h = sig.freqz(b, a, worN=512, fs=fs)
    else:
        response = sig.freqz_sos if hasattr(sig, "freqz_sos") else sig.sosfreqz
        w, h = response(sos, worN=512, fs=fs)
    mag = np.abs(h)
    mag_db = 20.0 * np.log10(np.maximum(mag, 1e-12))
    phase_deg = np.rad2deg(np.unwrap(np.angle(h)))
    # Break the stroke at the new frequency, without discarding that sample.
    wrapped = np.angle(h, deg=True)
    wrapped[~np.isfinite(mag) | (mag <= 1e-12)] = np.nan
    jump = np.flatnonzero(np.abs(np.diff(wrapped)) > 180) + 1
    phase_frequency = np.insert(w, jump, w[jump])
    phase_wrapped = np.insert(wrapped, jump, np.nan)
    return {
        "kind": kind,
        "design": design,
        "taps": int(len(b)),
        "nyquist_hz": float(0.5 * fs),
        "freq_hz": [float(x) for x in w],
        "mag_lin": [float(x) for x in mag],
        "mag_db": [float(x) for x in mag_db],
        "phase_deg": [float(x) for x in phase_deg],
        "phase_freq_hz": phase_frequency.tolist(),
        "phase_deg_wrapped": [float(v) if np.isfinite(v) else None for v in phase_wrapped],
    }


def _compute_zn(time_arr: np.ndarray, u_arr: np.ndarray, y_arr: np.ndarray, controller_type: str = "PID", step_time=None) -> dict[str, Any]:
    from pydaq.open_loop_experiment import OpenLoopExperiment

    def rejected(reason):
        return dict(K=0., L=0., tau=0., Kp=0., Ki=0., Kd=0., tangent_t=[], tangent_y=[],
                    warnings=[f"PID tuning skipped: {reason}."])

    if time_arr.ndim != 1 or time_arr.size < 3 or u_arr.shape != time_arr.shape or y_arr.shape != time_arr.shape:
        return rejected("at least three aligned samples are required")
    if not all(np.isfinite(values).all() for values in (time_arr, u_arr, y_arr)):
        return rejected("finite samples are required")
    if np.any(np.diff(time_arr) <= 0):
        return rejected("valid sample times must be strictly increasing")
    edges = np.flatnonzero(np.diff(u_arr)) + 1
    if not edges.size:
        return rejected("no input transition was recorded")
    if edges.size != 1:
        return rejected("a single input transition is required")
    edge = time_arr[edges[0]] if step_time is None else step_time
    tuner = OpenLoopExperiment(save=False)
    kp, ki, kd, tangent = tuner.get_parameters(
        time_arr, y_arr, edge, controller_type, u_arr[0], u_arr[-1], "CH")
    notice = getattr(tuner, "pid_tuning_notice", None)
    dy = float(y_arr[-1] - y_arr[0])
    gain = dy / float(u_arr[-1] - u_arr[0])
    slope = (tangent[-1] - tangent[0]) / (time_arr[-1] - time_arr[0])
    delay = tau = 0.
    bounds, times = [], []
    if slope > 0:
        baseline = min(y_arr[time_arr >= edge])
        delay = max(0., (baseline - tangent[0]) / slope + time_arr[0] - edge)
        tau = dy / slope
        low, high = max(y_arr[0], tangent[0]), min(y_arr[-1], tangent[-1])
        if low < high:
            bounds = [float(low), float(high)]
            times = np.interp(bounds, tangent, time_arr).tolist()
    return dict(K=gain, L=float(delay), tau=float(tau), Kp=float(kp), Ki=float(ki), Kd=float(kd),
                tangent_t=times, tangent_y=bounds, warnings=[notice] if notice else [])


def _build_excitation_array(cfg: dict[str, Any], ts: float, samples: int, *, metadata=None) -> tuple[np.ndarray, np.ndarray]:
    raw_kind = str(cfg.get("waveform") or cfg.get("excitation") or "prbs").lower()
    kind = "ternary" if raw_kind == "ternary_prs" else raw_kind
    lo = float(cfg.get("ao_min", 1.0))
    hi = float(cfg.get("ao_max", 4.0))
    mid = 0.5 * (lo + hi)
    amp = 0.45 * (hi - lo)
    seed = int(cfg.get("seed", 101))
    duration = samples * ts

    def generate(name, count, period, /, **parameters):
        wave = generate_excitation(name, count, period, **parameters)
        if metadata is not None:
            metadata.update(excitation_metadata(name, parameters, period, wave, count))
        return wave

    if kind == "prbs":
        bits = int(cfg.get("prbs_bits", 5))
        tb = max(1, int(cfg.get("var_tb", 3)))
        wf = generate("prbs", samples, ts, bits=bits, seed=seed, samples_per_bit=tb, high=hi, low=lo)
    elif kind == "aprbs":
        min_hold = max(ts, float(cfg.get("min_hold", 3 * ts)))
        max_hold = max(2 * min_hold, float(cfg.get("max_hold", max(10 * ts, duration / 6.0))))
        base_val = float(cfg.get("base", mid))
        wf = generate("aprbs", samples, ts, low=lo, high=hi, base=base_val, min_hold=min_hold, max_hold=max_hold, seed=seed)
    elif kind == "multisine":
        period = max(4 * ts, float(cfg.get("period", duration)))
        k_fund = 1.0 / period
        raw_freqs = cfg.get("frequencies")
        if isinstance(raw_freqs, list) and len(raw_freqs) > 0:
            freqs = [float(f) for f in raw_freqs if 0.0 < float(f) < 0.49 / ts]
        else:
            freqs = [k_fund * k for k in (1, 2, 3, 5) if k_fund * k < 0.45 / ts]
        if not freqs:
            freqs = [0.2 / ts]
        raw_amps = cfg.get("amplitudes")
        if isinstance(raw_amps, list) and len(raw_amps) == len(freqs):
            amps = [float(a) for a in raw_amps]
        else:
            amps = [amp / len(freqs)] * len(freqs)
        raw_phases = cfg.get("phases")
        phases = [float(p) for p in raw_phases] if isinstance(raw_phases, list) and len(raw_phases) == len(freqs) else None
        bias_val = float(cfg.get("bias", mid))
        wf = generate("multisine", samples, ts, period=period, frequencies=freqs, amplitudes=amps, phases=phases, bias=bias_val, seed=seed)
    elif kind == "chirp":
        nyq = 0.5 / ts
        f0 = max(1.0 / max(duration, ts), min(0.45 * nyq, float(cfg.get("start_hz", cfg.get("start", 0.1)))))
        f1 = max(f0 * 1.2, min(0.85 * nyq, float(cfg.get("end_hz", cfg.get("end", 0.35 * nyq)))))
        sweep_dur = max(2 * ts, float(cfg.get("sweep_duration", duration)))
        amp_val = float(cfg.get("amplitude", amp))
        bias_val = float(cfg.get("bias", mid))
        wf = generate("chirp", samples, ts, start=f0, end=f1, sweep=str(cfg.get("sweep", "linear")), duration=sweep_dur, amplitude=amp_val, bias=bias_val)
    elif kind == "band_limited_noise":
        nyq = 0.5 / ts
        f_lo = max(1.0 / max(duration, ts), min(0.4 * nyq, float(cfg.get("low_frequency", 0.03 * nyq))))
        f_hi = max(f_lo * 1.2, min(0.9 * nyq, float(cfg.get("high_frequency", 0.45 * nyq))))
        rms_val = max(0.02, float(cfg.get("rms", 0.45 * amp)))
        bias_val = float(cfg.get("bias", mid))
        wf = generate("band_limited_noise", samples, ts, low_frequency=f_lo, high_frequency=f_hi, rms=rms_val, bias=bias_val, seed=seed)
    elif kind == "ternary":
        hold = max(ts, float(cfg.get("hold", max(2 * ts, duration / 18.0))))
        mid_val = float(cfg.get("middle", mid))
        wf = generate("ternary", samples, ts, low=lo, middle=mid_val, high=hi, hold=hold, seed=seed)
    elif kind == "double_pulse":
        seg = max(ts, duration / 8.0)
        wf = generate(
            "double_pulse",
            samples,
            ts,
            base=float(cfg.get("base", mid)),
            first_level=float(cfg.get("first_level", hi)),
            second_level=float(cfg.get("second_level", lo)),
            lead=max(ts, float(cfg.get("lead", seg))),
            first=max(ts, float(cfg.get("first", seg))),
            gap=max(ts, float(cfg.get("gap", seg))),
            second=max(ts, float(cfg.get("second", seg))),
            tail=max(ts, float(cfg.get("tail", seg))),
        )
    else:
        raise ValueError(f"Unsupported excitation waveform: {raw_kind}")

    u = np.asarray(wf.values, dtype=float)
    t = np.arange(len(u), dtype=float) * ts
    return t, u


class WebSessionEngine:
    """Pure-Python simulator session engine shared by pytest and the Pyodide Web Worker."""

    def __init__(self, plant_id: str = "rc_two_stage", board_family: str = "arduino", **board_kwargs: Any) -> None:
        self.plant_id = plant_id
        self.board_family = board_family
        self.plant: PhysicalPlant = create_plant(plant_id)
        self.board: VirtualArduinoBoard | VirtualNidaqBoard = create_virtual_board(board_family, **board_kwargs)
        self.rng = np.random.default_rng(2026)
        self.artifacts: dict[str, str] = {}
        self._comparison_source = None
        self.model_history: list[dict[str, Any]] = []
        self.last_step: dict[str, Any] | None = None
        self._static = None
        self._static_number = 0
        self.last_static_sweep: dict[str, Any] | None = None
        self._lqr_recording = None
        self._lqr_session = None
        self._lqr_number = 0
        self._live_pid: dict[str, Any] | None = None
        self._live_ident = None
        self._live_number = 0
        self._acquisition = None
        self._acquisition_number = 0
        self._output_clock = None
        self._fixed_record = None
        self._fixed_number = 0
        self._output_number = 0
        self._ddc = None
        self._ddc_number = 0
        self._ddc_frame = None
        self._probe = self._probe_config = None
        self._probe_number = 0
        self._ident_probe_state = None
        self._tested_recordings = set()
        self._explored_recordings = set()
        self._last_pareto: dict[str, Any] | None = None
        self._publication_number = 0
        self._live_publications = {}
        self._pareto_job = None
        self._pareto_job_number = 0

    def _invalidate_bench_sessions(self):
        # Active scientific state belongs to an exact plant, board and converter setup.
        for active in (self._probe,self._ddc,self._pareto_job):
            if active is not None:
                active.close()
        self._probe = self._probe_config = self._ddc = self._ddc_frame = None
        self._output_clock = self._lqr_session = self._lqr_recording = None
        self._fixed_record = self._acquisition = self._static = None
        self._live_ident = self._live_pid = None
        # A completed comparison recording is historical data, not a bench session.
        # Explicit comparison must still use its original split without reacquiring.
        self._last_pareto = self._pareto_job = self._ident_probe_state = None
        self.last_step = self.last_static_sweep = None
        self._live_publications.clear()
        self.scan_states = []

    def select_plant(self, plant_id: str) -> dict[str, Any]:
        plant = create_plant(plant_id)
        self._invalidate_bench_sessions()
        self.plant_id, self.plant = plant_id, plant
        return plant.metadata()

    def select_board(self, board_family: str, **kwargs: Any) -> dict[str, Any]:
        board = create_virtual_board(board_family, **kwargs)
        self._invalidate_bench_sessions()
        self.board_family, self.board = board_family, board
        return {"family": self.board_family, "label": board.device_label}

    def reset_plant(self) -> dict[str, Any]:
        self._invalidate_bench_sessions()
        self.plant.reset()
        return {"ok": True, "plant_id": self.plant_id}

    def set_board_fault(self, fault: str | None) -> dict[str, Any]:
        self.board.set_fault(fault)
        return {"ok": True, "fault": fault}

    def virtual_device_check(self, cfg):
        """Check the selected virtual port without changing the active experiment."""
        if self.board_family == "arduino":
            board = VirtualArduinoBoard(port=cfg["device"])
            board.set_fault(cfg.get("fault"))
            return board.upload_firmware(board_model=cfg.get("board_model")) if cfg.get("upload") else board.check_firmware()
        board = VirtualNidaqBoard(device=cfg["device"])
        board.set_fault(cfg.get("fault"))
        try:
            board.ensure_ready()
        except (RuntimeError, ConnectionError, TimeoutError) as exc:
            return dict(ok=False, message=str(exc))
        return dict(ok=True, message=f"{board.device_label} ready.")

    def check_firmware(self) -> dict[str, Any]:
        if isinstance(self.board, VirtualArduinoBoard):
            return self.board.check_firmware()
        try:
            self.board.ensure_ready()
            return {"ok": True, "version": "NI-DAQmx", "message": f"{self.board.device_label} ready."}
        except Exception as err:
            return {"ok": False, "version": None, "message": str(err)}

    def upload_firmware(self) -> dict[str, Any]:
        if isinstance(self.board, VirtualArduinoBoard):
            return self.board.upload_firmware()
        return {"ok": True, "version": "NI-DAQmx", "message": "NI-DAQ does not require firmware upload."}

    def _run_plant_series(
        self,
        u_series: np.ndarray,
        ts: float,
        channels: list[str] | None = None,
        disturbance_series: np.ndarray | None = None,
        output_channel: str | None = None,
        *, paired_hold=False, reset=True,
    ) -> tuple[np.ndarray, np.ndarray, list[list[float]]]:
        if reset:
            self.plant.reset()
        n = len(u_series)
        t_arr = (np.arange(n, dtype=float) + int(paired_hold)) * ts
        if paired_hold and self.board_family == "arduino":
            t_arr = np.arange(1, n+1) * round(ts*1e6) / 1e6
        ao_applied = np.zeros(n, dtype=float)
        ch_count = len(channels) if channels else 2
        ai_rows: list[list[float]] = [[] for _ in range(ch_count)]
        self.scan_states = []
        # Sample x[k] before applying the zero-order hold u[k].
        previous = [0.0] * ch_count
        for k in range(n):
            d = float(disturbance_series[k]) if disturbance_series is not None else 0.0
            res = self.board.step_plant(
                self.plant,
                float(u_series[k]),
                ts,
                channels=channels,
                output_channel=output_channel,
                disturbance=d,
                rng=self.rng,
            )
            self.scan_states.append(res["raw"]["states"])
            ao_applied[k] = res["ao"]
            for c_idx, val in enumerate(res["ai"] if paired_hold else previous):
                ai_rows[c_idx].append(float(val))
            previous = res["ai"]
        return t_arr, ao_applied, ai_rows

    def preview_filter(self, cfg: dict[str, Any]) -> dict[str, Any]:
        ts = float(cfg.get("ts", 0.01))
        return _compute_bode(*_build_digital_filter(cfg, ts), ts)

    @staticmethod
    def acquisition_adc_limits(_cfg):
        from pydaq.utils.arduino_blocks import ADC_PROFILES, adc_scan_floor

        return {profile: [adc_scan_floor(profile, channels) for channels in range(1, 7)] for profile in ADC_PROFILES}

    def _acquisition_plan(self, cfg):
        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        duration = float(cfg.get("session_duration", self.plant.metadata()["recommended_duration"]))
        channels = list(cfg.get("channels") or (["A0"] if self.board_family == "arduino" else ["ai0"]))
        from .scan_clock import channel_clock

        if isinstance(self.board, VirtualArduinoBoard) and len(channels) > 6:
            raise ValueError("Arduino reads at most 6 analog inputs at once.")
        _, clock = channel_clock([], channels, self.board, ts)
        period = clock["programmed_period_s"]
        from pydaq.utils.timing import sample_count
        n = sample_count(duration, period)
        u_bias = float(cfg.get("u_bias", 2.5 if self.board_family == "arduino" else 3.0))
        if not np.isfinite(duration) or duration < 0 or not 1 <= n <= 1_000_000:
            raise ValueError("Choose a valid duration of at most one million samples.")
        return ts, channels, clock, n, u_bias

    def acquisition_start(self, cfg):
        """Validate and open an ADC session without advancing a single scan."""
        ts, channels, clock, n, bias = self._acquisition_plan(cfg)
        coefficients = _build_digital_filter(cfg["filter"], ts) if cfg.get("filter") else None
        if coefficients:
            _, (b, a), sos, _ = coefficients
            initial = np.zeros(max(len(b), len(a))-1) if sos is None else np.zeros((len(sos), 2))
        self.plant.reset()
        self.scan_states = []
        self._acquisition_number += 1
        self._acquisition = dict(session=self._acquisition_number, cfg=dict(cfg), ts=ts, channels=channels,
                                 clock=clock, total=n, bias=bias, coefficients=coefficients,
                                 filter_memory={ch:initial.copy() for ch in channels} if coefficients else {},
                                 previous=[0.] * len(channels),
                                 values=[[] for _ in channels], acquired=0)
        return dict(session=self._acquisition_number, total=n, period=clock["programmed_period_s"])

    def _active_acquisition(self, cfg):
        if self._acquisition is None or cfg.get("session") != self._acquisition["session"]:
            raise ValueError("No matching active acquisition.")
        return self._acquisition

    def acquisition_next(self, cfg):
        """Commit at most the scans whose clock ticks the caller has observed."""
        state = self._active_acquisition(cfg)
        first = state["acquired"]
        count = int(cfg.get("count", 1))
        if count < 1:
            raise ValueError("Request at least one scan.")
        end = min(state["total"], first + count)
        if "u_bias" in cfg:
            state["bias"] = float(cfg["u_bias"])
        period = state["clock"]["programmed_period_s"]
        for _ in range(first, end):
            scan = self.board.step_plant(self.plant, state["bias"], period, channels=state["channels"], rng=self.rng)
            for samples, value in zip(state["values"], state["previous"], strict=True):
                samples.append(float(value))
            self.scan_states.append(scan["raw"]["states"])
            state["previous"] = scan["ai"]
            state["acquired"] += 1
        done = end == state["total"]
        frame = dict(acquired=end, done=done, time=(np.arange(first, end)*period).tolist(),
                     channels={ch: values[first:end] for ch, values in zip(state["channels"],state["values"])})
        from .scan_clock import channel_clock
        frame["time_channels"], _ = channel_clock(np.arange(first, end)*state["ts"], state["channels"],
                                                   self.board,state["ts"])
        frame["channels_filtered"] = dict(frame["channels"])
        if state["coefficients"]:
            import scipy.signal as sig
            _, (b, a), sos, _ = state["coefficients"]
            for channel, samples in frame["channels"].items():
                memory = state["filter_memory"][channel]
                filtered, memory = (sig.lfilter(b, a, samples, zi=memory) if sos is None
                                    else sig.sosfilt(sos, samples, zi=memory))
                state["filter_memory"][channel] = memory
                frame["channels_filtered"][channel] = filtered.tolist()
        if done:
            frame["result"] = self.acquisition_stop(cfg)
        return frame

    def acquisition_stop(self, cfg):
        state = self._active_acquisition(cfg)
        self._acquisition = None
        if not state["acquired"]:
            return None
        t = np.arange(state["acquired"])*state["clock"]["programmed_period_s"]
        return self._acquisition_result(state["cfg"], state["ts"], state["channels"], state["clock"], t, state["values"],
                                        expected=state["total"])

    def run_get_data(self, cfg: dict[str, Any]) -> dict[str, Any]:
        ts, channels, clock, n, u_bias = self._acquisition_plan(cfg)
        t_arr, _, ai_rows = self._run_plant_series(np.full(n, u_bias), clock["programmed_period_s"], channels=channels)
        return self._acquisition_result(cfg, ts, channels, clock, t_arr, ai_rows, expected=n)

    def _acquisition_result(self, cfg, ts, channels, clock, t_arr, ai_rows, *, expected):
        from pydaq.utils.base import build_timing_summary

        from .scan_clock import channel_clock

        n = len(t_arr)
        time_channels, _ = channel_clock(np.arange(n) * ts, channels, self.board, ts)
        ch_map = {name: ai_rows[i] for i, name in enumerate(channels)}
        filtered_map: dict[str, list[float]] = {}
        bode = None
        freq_response = None
        filt_cfg = cfg.get("filter")
        filter_coeffs_dat: str | None = None
        if filt_cfg:
            import scipy.signal as sig
            kind, (b, a), sos, design = _build_digital_filter(filt_cfg, ts)
            bode = _compute_bode(kind, (b, a), sos, design, ts)
            if kind == "iir":
                filter_coeffs_dat = "".join(f"{bi:.17g} {ai:.17g}\n" for bi, ai in zip(b, a, strict=True))
            else:
                filter_coeffs_dat = _format_dat_rows(b)
            fft_freqs = np.fft.rfftfreq(n, d=ts)[:n // 2]
            orig_spectra: dict[str, list[float]] = {}
            filt_spectra: dict[str, list[float]] = {}
            orig_spectra_db: dict[str, list[float]] = {}
            filt_spectra_db: dict[str, list[float]] = {}
            for name, vals in ch_map.items():
                raw_arr = np.asarray(vals, dtype=float)
                flt_arr = sig.lfilter(b, a, raw_arr) if sos is None else sig.sosfilt(sos, raw_arr)
                filtered_map[name] = [float(x) for x in flt_arr]
                # The desktop keeps DC and normalizes each FIR trace to its own peak.
                for samples, linear, decibels in (
                    (raw_arr, orig_spectra, orig_spectra_db),
                    (flt_arr, filt_spectra, filt_spectra_db),
                ):
                    magnitude = np.abs(np.fft.rfft(samples))[:n // 2]
                    if kind == "fir" and magnitude.size and magnitude.max() > 0:
                        magnitude = magnitude / magnitude.max() * 100
                    linear[name] = magnitude.tolist()
                    decibels[name] = (20 * np.log10(np.maximum(magnitude, 1e-12))).tolist()
            freq_response = {
                "kind": kind,
                "freq_hz": [float(x) for x in fft_freqs],
                "orig_mag": orig_spectra,
                "filt_mag": filt_spectra,
                "orig_db": orig_spectra_db,
                "filt_db": filt_spectra_db,
                "bode": bode,
            }
        else:
            filtered_map = {k: list(v) for k, v in ch_map.items()}

        receipt = build_timing_summary(time_channels[channels[0]], ts, source="simulation", expected=expected, extra={
            "board": self.board.device_label,
            "adc_profile": getattr(self.board, "adc_profile", None),
            "terminal": getattr(self.board, "terminal", None),
            "resolution_bits": getattr(self.board, "resolution_bits", 10),
            "plant": self.plant_id,
            "ts_s": ts,
            "channels": channels,
            **clock,
            "mode": "virtual-lab",
        })
        raw_matrix = np.column_stack([ch_map[name] for name in channels])
        filt_matrix = np.column_stack([filtered_map[name] for name in channels])
        artifacts = {
            "time.dat": _released_time_columns(time_channels),
            "data.dat": _format_dat_rows(raw_matrix, delimiter=" "),
            "timing.json": json.dumps(receipt, indent=2),
        }
        if filt_cfg and filter_coeffs_dat is not None:
            artifacts["data_filtered.dat"] = _format_dat_rows(filt_matrix, delimiter=" ")
            artifacts["filter_coeffs.dat"] = filter_coeffs_dat
            if sos is not None:
                artifacts["filter_sos.dat"] = "".join(",".join(f"{v:.17g}" for v in row) + "\n" for row in sos)
        self.artifacts.update(artifacts)
        return {
            "time": [float(x) for x in t_arr],
            "channels": ch_map,
            "time_channels": time_channels,
            "channels_filtered": filtered_map,
            "bode": bode,
            "freq_response": freq_response,
            "artifacts": artifacts,
        }

    def _send_plan(self, cfg):
        ts = float(cfg.get("ts", 0.05))
        if not np.isfinite(ts) or ts <= 0:
            raise ValueError("Select a positive sample period.")
        outputs = cfg.get("output_channels") or [cfg.get("output_channel") or ("D9" if self.board_family == "arduino" else "ao0")]
        pins = [name.split()[0].split("/")[-1] for name in outputs]
        if len(pins) != len(set(pins)):
            raise ValueError("Select distinct output channels.")
        waveform = np.asarray(cfg.get("waveform", [0., 2., 2., 0.]), dtype=float)
        if waveform.ndim == 1:
            waveform = waveform[:, None]
        if waveform.ndim != 2 or not len(waveform) or waveform.shape[1] not in (1, len(outputs)) or not np.isfinite(waveform).all():
            raise ValueError("Supply one finite signal column or one per output channel.")
        if waveform.shape[1] == 1:
            waveform = np.repeat(waveform, len(outputs), axis=1)
        applied = np.empty_like(waveform)
        for i, name in enumerate(outputs):
            if isinstance(self.board, VirtualArduinoBoard):
                pin = pins[i]
                if pin in self.board.digital and pin not in self.board.pwm and np.any((waveform[:, i] > 0) & (waveform[:, i] < 5)):
                    model = "MEGA2560" if self.board.port == "COM3" else "UNO"
                    raise ValueError(f"[PYDAQ] {pin} does not support PWM on {model}; use a PWM pin ({', '.join(self.board.pwm)}).")
                applied[:, i] = [self.board.quantize_ao(v, name) for v in waveform[:, i]]
            else:
                if pins[i] not in ("ao0", "ao1"):
                    raise ValueError(f"Invalid analog output {name}.")
                applied[:, i] = [self.board.quantize_ao(v) for v in waveform[:, i]]
        return dict(drive=actuator_index(self.board, outputs), commands=waveform[:, 0], nominal=applied, inputs=self._input(cfg), outputs=outputs,
                    paired=False, paired_outputs=False, period=ts, times=np.arange(len(waveform))*ts,
                    quantized=np.any(np.abs(applied-waveform)>1e-9,axis=0).tolist())

    def run_send_data(self, cfg: dict[str, Any]) -> dict[str, Any]:
        plan = self._send_plan(cfg)
        applied = plan["nominal"]
        index = plan["drive"] or 0
        t_arr, applied[:, index], ai_rows = self._run_plant_series(
            applied[:, index], plan["period"], channels=plan["inputs"], output_channel=plan["outputs"][index])
        return self._send_result(cfg, plan, t_arr, applied, ai_rows)

    def _send_result(self, cfg, plan, t_arr, applied, ai_rows):
        outputs, ts = plan["outputs"], plan["period"]
        artifacts = {"input.dat": _format_dat_rows(applied), "output.dat": _format_dat_rows(ai_rows[0]),
                     "routing.json": json.dumps(dict(outputs=outputs, actuator=outputs[plan["drive"]] if plan["drive"] is not None else None, ts=ts))}
        timing_artifacts = None
        if cfg.get("save_time", True):
            from io import StringIO

            from pydaq.utils.base import build_timing_summary

            artifacts["time.dat"] = _format_dat_rows(t_arr)
            # Preserve the legacy trace separately; archives use the release
            # writer and timing summary on the actual recorded write times.
            is_arduino = isinstance(self.board, VirtualArduinoBoard)
            board = "Arduino" if is_arduino else "NI-DAQ"
            device = self.board.port if is_arduino else self.board.device
            receipt = build_timing_summary(t_arr, ts, source="simulation", expected=len(plan["commands"]),
                                           extra=dict(board=board, device=device, channels=list(outputs)))
            table = StringIO()
            np.savetxt(table, t_arr)
            timing_artifacts = {"time.dat": table.getvalue(), "timing.json": json.dumps(receipt, indent=2) + "\n"}
        self.artifacts.update(artifacts)
        return dict(time=t_arr.tolist(), requested=plan["commands"][:len(t_arr)].tolist(), applied=applied[:, 0].tolist(),
                    applied_channels={name: applied[:, i].tolist() for i, name in enumerate(outputs)},
                    measured=ai_rows[0], artifacts=artifacts, timing_artifacts=timing_artifacts)

    def output_start(self, cfg):
        from .output_clock import OutputClock

        if cfg.get("kind") == "signal":
            plan = self._send_plan(cfg)
        elif cfg.get("kind") == "open_loop":
            plan = self._step_plan(cfg)
            self.last_step = None
        else:
            raise ValueError("Select a supported output experiment.")
        self._output_number += 1
        self._output_clock = OutputClock(self,cfg,self._output_number,plan)
        return dict(self._output_clock.header(), quantized=plan.get("quantized", []))

    def _active_output(self, cfg):
        if self._output_clock is None or self._output_clock.token != cfg.get("session"):
            raise ValueError("No matching active output experiment.")
        return self._output_clock

    def output_next(self, cfg):
        session = self._active_output(cfg)
        count = int(cfg.get("count", 1))
        if count < 1:
            raise ValueError("Select a positive number of output samples.")
        frame = session.advance(count)
        if frame["done"]:
            frame["result"] = self.output_stop(cfg)
        return frame

    def output_stop(self, cfg):
        session = self._active_output(cfg)
        self._output_clock = None
        return session.result()

    def _clocked_io_channels(self, cfg, kind):
        arduino = isinstance(self.board, VirtualArduinoBoard)
        def selected(plural, singular, default):
            items = list(cfg[plural]) if plural in cfg else [cfg.get(singular) or default]
            keys = [str(name).split()[0].split("/")[-1] for name in items]
            if not keys or len(keys) != len(set(keys)):
                raise ValueError("Select at least one and only distinct channels for each route.")
            return items, keys

        ins, ai = selected("input_channels", "input_channel", "A0" if arduino else "ai0")
        outs, ao = selected("output_channels", "output_channel", "D3" if arduino else "ao0")
        if arduino:
            limit = len(self.board.analog) if kind == "lqr" else 6
            if len(ai)>limit or not set(ai).issubset(self.board.analog):
                if kind == "lqr":
                    raise ValueError(f"Input channel unavailable: select up to {limit} analog inputs on this Arduino.")
                raise ValueError("Input channel unavailable: select up to six valid Arduino analog inputs.")
            if not set(ao).issubset(self.board.digital):
                raise ValueError("Output channel unavailable on this Arduino.")
            if kind != "step":
                for pin in ao:
                    if pin not in self.board.pwm:
                        raise ValueError(f"{pin} is not a PWM output. Select {', '.join(self.board.pwm)}.")
        else:
            limit = ({"Diff":8, "RSE":16, "NRSE":16} if self.board.device == "Dev2" else
                     {"Diff":4, "RSE":8, "NRSE":0})[self.board.terminal]
            if (any("/" in label and label.split("/")[0] != self.board.device for label in [*ins,*outs])
                    or not set(ai).issubset(f"ai{i}" for i in range(limit)) or not set(ao).issubset({"ao0","ao1"})):
                raise ValueError("Channel unavailable for the selected device and terminal configuration.")
        if kind == "step" and cfg.get("calculate_pid",True) and (len(ai) != 1 or len(ao) != 1):
            raise ValueError("PID tuning requires exactly one input and one output (SISO).")
        return ins, outs

    def _open_loop_source(self, cfg, ts, duration):
        stimulus = cfg.get("stimulus") or {}
        kind = stimulus.get("kind", cfg.get("stimulus_kind", "step"))
        if kind == "step":
            from pydaq.utils.timing import sample_count
            period = round(ts * 1e6) / 1e6 if self.board_family == "arduino" else ts
            if not (math.isfinite(duration) and period > 0 and 1 <= duration / period <= 1_000_000):
                raise ValueError("Choose a finite duration of at least one period and at most one million samples.")
            return _build_stimulus_array(cfg, period, sample_count(duration, period), self.board_family)
        self._clocked_io_channels(cfg, kind)
        if kind == "file":
            values = np.asarray(stimulus.get("waveform", []), dtype=float)
            if values.ndim != 1 or not 2 <= values.size <= 1_000_000 or not np.all(np.isfinite(values)):
                raise ValueError("Provide one column containing 2 to 1,000,000 finite samples.")
            low, high = self.board.ao_min, self.board.ao_max
            if self.board_family == "nidaq":
                lower, upper = sorted((cfg.get("u_init", low), cfg.get("u_final", high)))
                low, high = max(low, lower), min(high, upper)
            if np.any(values < low) or np.any(values > high):
                raise ValueError(f"Stimulus file exceeds the output range [{low:g}, {high:g}] V.")
            return values, f"Stimulus file · {values.size} samples", kind
        kind = {"bandlimited": "band_limited_noise", "ternary_prs": "ternary"}.get(kind, kind)
        params = stimulus.get("params", cfg.get("stimulus_params", {}))
        values, _ = self._signal_source(dict(ts=ts, duration=duration, kind=kind, params=params))
        return values, f"{kind} · {len(values)} samples", kind

    def preview_step_stimulus(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Return only the stimulus series (no plant run), for the waveform editor preview."""
        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        duration = float(cfg.get("session_duration", self.plant.metadata()["recommended_duration"]))
        series, summary, kind = self._open_loop_source(cfg, ts, duration)
        _, outputs = self._clocked_io_channels(cfg, kind)
        series = self._applied(series, outputs[0])
        n = len(series)
        return {
            "time": [float(x) for x in np.arange(n, dtype=float) * ts],
            "input": [float(x) for x in series],
            "stimulus_kind": kind,
            "stimulus_summary": summary,
        }

    def tune_recorded_step(self, cfg):
        """Tune the exact samples collected before Python became available."""
        t, u, y = (np.asarray(cfg[key], float) for key in ("time", "input", "output"))
        return _compute_zn(t, u, y, cfg.get("controller_type", "PID"), cfg.get("step_time_s"))

    def _step_bench(self):
        return dict(plant=self.plant_id, family=self.board_family,
                    device=getattr(self.board,"port",None) or getattr(self.board,"device",None),
                    profile=getattr(self.board,"adc_profile",None),terminal=getattr(self.board,"terminal",None))

    @staticmethod
    def _channel_pin(name):
        return str(name).split()[0].split("/")[-1]

    def _check_step_route(self, step, cfg):
        route=step.get("step_route")
        # Legacy in-memory traces have no bench identity; never infer an explicitly requested route.
        if route is None:
            if any(key in cfg for key in ("input_channel","output_channel","ao_min","ao_max")):
                raise ValueError("The measured step does not match a verified bench route. Record another step.")
            return
        matches=all(route.get(key)==value for key,value in self._step_bench().items())
        for name in ("input_channel","output_channel"):
            if cfg.get(name):
                matches &= self._channel_pin(cfg[name])==self._channel_pin(route[name])
        if "ts" in cfg:
            matches &= math.isclose(float(cfg["ts"]),route["ts"],rel_tol=1e-12,abs_tol=1e-12)
        for limit in ("ao_min","ao_max"):
            if limit in cfg:
                matches &= math.isclose(float(cfg[limit]),route[limit],rel_tol=1e-12,abs_tol=1e-12)
        if not matches:
            raise ValueError("The measured step does not match the current plant, board, channels, voltage range or period.")

    def _step_plan(self, cfg):
        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        duration = float(cfg.get("session_duration", self.plant.metadata()["recommended_duration"]))

        u_series, stimulus_summary, stimulus_kind = self._open_loop_source(cfg, ts, duration)
        from .scan_clock import channel_clock

        ch_ai, ch_ao = self._clocked_io_channels(cfg, stimulus_kind)
        # The first confirmed Arduino scan follows the first applied output by one period.
        paired = self.board_family == "arduino"
        period = round(ts * 1e6) / 1e6 if paired else ts
        pwm = bool(np.any((u_series != 0) & (u_series != 5)))
        if paired:
            u_series = u_series[:-1]  # No following ADC scan confirms the final command.
        nominal = (np.arange(len(u_series)) + int(paired)) * period
        clocks, clock_info = channel_clock(nominal, ch_ai, self.board, period, outputs=ch_ao, pwm=pwm)
        actual = clock_info["programmed_period_s"]
        # Use integer-us products for scan starts on the Arduino, including exact 50 ms records.
        if paired:
            ticks = np.arange(1, len(u_series)+1) * round(actual*1e6)
            for name in ch_ai:
                offset = round((clocks[name][0]-actual)*1e6)
                clocks[name] = ((ticks + offset) / 1e6).tolist()
        return dict(drive=actuator_index(self.board, ch_ao), commands=u_series, inputs=ch_ai, outputs=ch_ao, paired=paired, paired_outputs=True,
                    period=actual, nominal_period=period, ts=ts, clocks=clocks, clock_info=clock_info,
                    times=np.asarray(clocks[ch_ai[0]]), kind=stimulus_kind, summary=stimulus_summary)

    def run_step_response(self, cfg: dict[str, Any]) -> dict[str, Any]:
        plan = self._step_plan(cfg)
        _, ao_applied, ai_rows = self._run_plant_series(plan["commands"], plan["period"], channels=plan["inputs"],
                             output_channel=plan["outputs"][plan["drive"] or 0], paired_hold=plan["paired"])
        return self._step_result(cfg, plan, ao_applied, ai_rows, complete=True)

    def _step_result(self, cfg, plan, ao_applied, ai_rows, *, complete):
        from pydaq.utils.base import build_timing_summary

        end = len(ao_applied)
        ch_ai, ch_ao, paired = plan["inputs"], plan["outputs"], plan["paired"]
        period, ts, clock_info = plan["nominal_period"], plan["ts"], plan["clock_info"]
        stimulus_kind, stimulus_summary = plan["kind"], plan["summary"]
        ctype = str(cfg.get("controller_type", "PID"))
        u_series = plan["commands"][:end]
        clocks = {ch: values[:end] for ch,values in plan["clocks"].items()}
        t_arr = np.asarray(clocks[ch_ai[0]])
        y_arr = np.asarray(ai_rows[0], dtype=float)
        is_step = stimulus_kind == "step"
        settling = None
        edges = np.flatnonzero(np.diff(ao_applied)) + 1
        edge = float(edges[0] * period if paired else t_arr[edges[0]]) if is_step and len(edges) == 1 else None
        zn = _compute_zn(t_arr, ao_applied, y_arr, ctype, edge) if complete and is_step and cfg.get("calculate_pid", True) else None
        if complete and edge is not None:
            from pydaq.utils.prbs_step import estimate_step

            try:
                settling = estimate_step(t_arr, ao_applied, y_arr, transition_time=edge).settling_time
            except ValueError:
                # A short or unsteady recording is still available for inspection.
                pass
        pwm_pct = [float(max(0.0, min(100.0, (v / 5.0) * 100.0))) for v in ao_applied] if self.board_family == "arduino" else []

        def columns(values):
            if len(values) == 1:
                return _format_dat_rows(values[0])
            return "".join(" ".join(f"{v:.6f}" for v in row) + "\n" for row in zip(*values))

        receipt = build_timing_summary(t_arr, ts, source="simulation", expected=len(plan["commands"]), extra=dict(
            channels=ch_ai, outputs=ch_ao, step_time_s=edge, sample_period_s=ts, **clock_info))
        if not complete:
            receipt.update(complete=False, valid=False)
        measured = dict(zip(ch_ai, ai_rows))
        artifacts = {
            "time.dat": _released_time_columns(clocks),
            "input.dat": columns([ao_applied] * len(ch_ai)),
            "timing.json": json.dumps(receipt),
            "output.dat": columns(ai_rows),
        }
        self.artifacts.update(artifacts)
        result = {
            "time": [float(x) for x in t_arr],
            "input": [float(x) for x in ao_applied],
            "output": [float(x) for x in y_arr],
            "time_channels": clocks,
            "measured_channels": measured,
            "applied_channels": {pin:ao_applied.tolist() for pin in ch_ao},
            "pwm_pct": pwm_pct,
            "zn": zn,
            "settling_s": settling,
            "step_time_s": edge,
            "stimulus_kind": stimulus_kind,
            "stimulus_summary": stimulus_summary,
            "artifacts": artifacts,
        }
        result["step_route"] = dict(**self._step_bench(),ts=ts,input_channel=ch_ai[0],output_channel=ch_ao[0],
                                    ao_min=float(min(u_series)),ao_max=float(max(u_series)))
        self.last_step = result if complete and len(ch_ai) == len(ch_ao) == 1 else None
        return result

    def _signal_source(self, cfg, metadata=None, *, editor_details=None):
        """Generate the samples used by Signal Generation without importing Qt."""
        from pydaq.utils.excitation import prepare_excitation
        from pydaq.utils.signals import Signal
        from pydaq.utils.timing import sample_count

        kind, ts, duration = cfg["kind"], float(cfg["ts"]), float(cfg["duration"])
        if not (math.isfinite(ts) and math.isfinite(duration) and ts > 0 and 0 < duration / ts <= 1_000_000):
            raise ValueError("Select positive timing values and at most one million samples.")
        device_bounds = (0., 5.) if self.board_family == "arduino" else (self.board.ao_min, self.board.ao_max)
        bounds = tuple(map(float, cfg.get("bounds", device_bounds)))
        if len(bounds) != 2 or not (device_bounds[0] <= bounds[0] < bounds[1] <= device_bounds[1]):
            raise ValueError("Use an increasing voltage range within the device's output limits.")
        params = _source_defaults(kind, ts, duration, bounds)
        params.update(cfg.get("params", {}))
        n = max(2, sample_count(duration, ts) - 1)
        arduino = self.board_family == "arduino"
        if kind in {"sine", "square"}:
            values, _, _ = _build_stimulus_array(dict(stimulus=dict(kind=kind, params=params)),
                                                  ts, n, self.board_family, bounds=bounds)
        elif kind == "prbs":
            bits, hold = params["bits"], params["var_tb"]
            if not (3 <= bits <= 23 and hold >= 1 and bounds[0] <= params["low"] < params["high"] <= bounds[1]):
                raise ValueError("Use 3–23 bits, a positive hold and increasing levels within output limits.")
            signal = Signal(bits, params["seed"], hold, sample_limit=n)
            values = np.asarray(signal.prbs_final(n, params["high"], params["low"]))
            if arduino:
                values = _quantize_arduino_pwm(values)
        else:
            wave = prepare_excitation(kind, ts, duration, params, bounds, pwm="round" if arduino else None)
            values = wave.applied if wave.applied is not None else wave.values
            if editor_details is not None:
                editor_details.update(block_samples=wave.block_samples, effective=wave.effective)
            if metadata is not None:
                metadata.update(excitation_metadata(kind, params, ts, wave, len(values)))
                return wave.values, params
        return values, params

    def _applied(self, values, channel):
        if isinstance(self.board, VirtualArduinoBoard):
            return np.asarray([self.board.quantize_ao(v, channel) for v in values])
        return np.asarray([self.board.quantize_ao(v) for v in values])

    def _cycle_waveform(self, kind, ts, duration, parameters, bounds, mode):
        from pydaq.utils.excitation import prepare_excitation

        pwm = "round" if self.board_family == "arduino" and mode != "simulation" else None
        return prepare_excitation(kind, ts, duration, parameters, bounds, pwm=pwm)

    def preview_signal_source(self, cfg):
        kind, ts = cfg["kind"], float(cfg["ts"])
        editor_details = {} if cfg.get("source_editor") else None
        if "cycle_mode" in cfg:
            duration, bounds = cfg["duration"], cfg["bounds"]
            params = _source_defaults(kind, ts, duration, bounds)
            params.update(cfg.get("params", {}))
            wave = self._cycle_waveform(kind, ts, duration, params, bounds, cfg["cycle_mode"])
            values, applied = wave.values, wave.applied
            if editor_details is not None:
                values = applied
                editor_details.update(block_samples=wave.block_samples, effective=wave.effective)
        else:
            values, params = self._signal_source(cfg, editor_details=editor_details)
            applied = self._applied(values, cfg.get("output_channel")) if editor_details is None else None
        if editor_details is not None:
            from .source_editor import source_editor_preview

            pwm_axis = self.board_family == "arduino" and cfg.get("cycle_mode") != "simulation"
            preview = source_editor_preview(kind, ts, params, values, pwm_axis=pwm_axis, **editor_details)
            if cfg.get("include_optional_spectrum") and not preview["freq_hz"]:
                # Keep the existing Open-Loop/Identification spectrum extension separate
                # from the measured native Signal Generation editor.
                bench_values = self._applied(values, cfg.get("output_channel"))
                preview.update(self._spectrum(bench_values, ts))
            return preview
        return dict(params=params, u=values.tolist(), applied=applied.tolist(),
                    **self._spectrum(applied, ts))

    @staticmethod
    def _spectrum(values, ts):
        freq = np.fft.rfftfreq(len(values), d=ts)
        mag = np.abs(np.fft.rfft(values - np.mean(values))) * (2 / len(values))
        return dict(freq_hz=freq[1:].tolist(), mag=mag[1:].tolist())

    def preview_excitation(self, cfg: dict[str, Any]) -> dict[str, Any]:
        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        duration = float(cfg.get("duration", self.plant.metadata()["recommended_duration"]))
        from pydaq.utils.signals import prbs_period_samples

        if not (math.isfinite(ts) and ts > 0 and 2 <= duration / ts <= 1_000_000):
            raise ValueError("Select 2 to 1,000,000 samples for the preview.")
        samples = round(duration / ts)
        t_arr, u_arr = _build_excitation_array(cfg, ts, samples)
        u_arr = self._applied(u_arr, cfg.get("output_channel"))
        centered = u_arr - np.mean(u_arr)
        rms = float(np.sqrt(np.mean(centered**2)))
        crest = float(np.max(np.abs(centered)) / rms) if rms > 1e-12 else 1.0
        bits = int(cfg.get("prbs_bits", 5))
        tb = max(1, int(cfg.get("var_tb", 3)))
        seq_len = prbs_period_samples(bits, tb)
        return {
            "time": [float(x) for x in t_arr],
            "u": [float(x) for x in u_arr],
            "n_samples": int(len(u_arr)),
            "duration_s": float(len(u_arr) * ts),
            "v_min": float(np.min(u_arr)),
            "v_max": float(np.max(u_arr)),
            "ac_rms": rms,
            "crest_factor": crest,
            "prbs_seq_samples": int(seq_len),
            "prbs_seq_s": float(seq_len * ts),
            "prbs_periods": float(len(u_arr) / max(1, seq_len)),
            **self._spectrum(u_arr, ts),
        }

    def _sample_target(self, cfg, ts):
        """Return one scan at a time, with a fresh plant for each experiment."""
        if cfg.get("plant_num") is not None and cfg.get("mode") == "simulation":
            from scipy.signal import lfilter

            b = np.trim_zeros(np.asarray(cfg["plant_num"], dtype=float).reshape(-1), "b")
            a = np.trim_zeros(np.asarray(cfg["plant_den"], dtype=float).reshape(-1), "b")
            if (not a.size or a[0] == 0 or not b.size or not b.any()
                    or not np.isfinite(np.r_[a, b]).all()):
                raise ValueError("G(z) requires finite coefficients, a nonzero numerator and a nonzero leading denominator.")
            # Use the released NCbT q^-1 normalization without dropping the leading plant delay.
            with np.errstate(over="ignore", invalid="ignore"):
                b, a = b / a[0], a / a[0]
            if not np.isfinite(np.r_[a, b]).all():
                raise ValueError("G(z) has non-finite normalized coefficients.")
            poles = np.roots(a) if len(a) > 1 else np.array([])
            if poles.size and np.any(np.abs(poles) >= 1.0):
                raise ValueError("The selected discrete-time simulated plant is unstable (a pole is on or outside the unit circle).")
            zi = np.zeros(max(len(a), len(b))-1)

            held = 0.

            def simulate(value):
                nonlocal zi, held
                held = value
                y, zi = lfilter(b, a, [value], zi=zi)
                if not np.isfinite(y[0]):
                    raise ValueError("G(z) produced a non-finite output.")
                return float(value), float(y[0])

            def read():
                return float(b[0] / a[0] * held + (zi[0] if zi.size else 0.))

            return simulate, read

        self.plant.reset()
        previous = 0.
        channels = self._input(cfg)

        def scan(value):
            nonlocal previous
            result = self.board.step_plant(self.plant, value, ts, channels=channels,
                                           output_channel=cfg.get("output_channel"), rng=self.rng)
            measured, previous = previous, result["ai"][0]
            return float(result["ao"]), measured

        return scan, lambda: previous

    def prbs_probe_start(self, cfg):
        ts, low, high = float(cfg["ts"]), float(cfg["ao_min"]), float(cfg["ao_max"])
        if not ts > 0 or not low < high or not float(cfg.get("probe_duration", 1)) > 0:
            raise ValueError("Select positive timing and increasing step levels.")
        self._probe_number += 1
        self._probe_config = dict(cfg)
        self._probe = self._probe_samples(self._probe_config, ts, low, high, incremental=True)
        return self.prbs_probe_next({"session": self._probe_number})

    def _check_probe(self, cfg):
        if self._probe is None or (self._probe_config.get("clocked") and cfg.get("session") != self._probe_number):
            raise ValueError("No active step probe for this session.")

    def prbs_probe_cancel(self, cfg):
        if cfg.get("session") is not None:
            self._check_probe(cfg)
        self._probe = None

    def prbs_probe_next(self, cfg):
        self._check_probe(cfg)
        budget = int(cfg.get("count", 1))
        if budget < 1:
            raise ValueError("Select a positive number of probe ticks.")
        self._probe_config["_confirmed_ticks"] = min(256,budget)
        try:
            progress = next(self._probe)
            if "plan" in progress:
                self._probe = None
            if self._probe_config.get("clocked"):
                progress["session"] = self._probe_number
            return progress
        except Exception:
            self._probe = None
            raise

    def _probe_step(self, cfg, ts, low, high):
        return next(self._probe_samples(cfg, ts, low, high, incremental=False))

    def _arduino_probe_samples(self, cfg, nominal, low, high, *, incremental):
        from pydaq.utils.arduino_blocks import adc_scan_floor
        from pydaq.utils.prbs_step import SettledStep, estimate_step
        from pydaq.utils.timing import compute_chunk_size

        floor = adc_scan_floor(self.board.adc_profile, 1) / 1e6
        period = max(floor, min(nominal, .01))
        duration = float(cfg.get("probe_duration", max(15., cfg.get("session_duration", 15.))))
        levels = [int(v / 5 * 255) * 5 / 255 for v in (low, high)]
        if not 0 <= low < high <= 5 or levels[0] == levels[1]:
            raise ValueError("Choose distinct step levels within the device voltage range.")
        clocked = incremental and cfg.get("clocked")
        for attempt in range(3):
            probe = SettledStep(resolution=5/1023, limits=(0, 5))
            chunk = compute_chunk_size(1/period)
            limit = min(1_000_000, max(6 * probe.window + 2, int(duration/period)))
            t, u, y, edge = [], [], [], None
            self.plant.reset()
            if clocked:
                tick = round(period*1e6)/1e6
                yield dict(stage="clock", time=[], input=[], output=[], period=tick, first=tick, limit=limit)
            next_release = 0
            for index in range(limit-1):
                if clocked and index == next_release:
                    if index:
                        yield dict(time=t.copy(), input=u.copy(), output=y.copy(), limit=limit)
                    next_release += cfg["_confirmed_ticks"]
                frames = index + 2  # The first scan has no preceding confirmed write.
                sample = self.board.step_plant(self.plant, levels[int(edge is not None and index >= edge)], period,
                                               channels=self._input(cfg), output_channel=cfg.get("output_channel"),
                                               rng=self.rng)
                t.append((index+1)*round(period*1e6)/1e6)
                u.append(float(sample["ao"]))
                y.append(float(sample["ai"][0]))
                if incremental and not clocked and frames % max(chunk, 3*probe.window) == 0:
                    yield dict(time=t.copy(), input=u.copy(), output=y.copy(), limit=limit)
                if frames % chunk:
                    continue
                if edge is None:
                    if probe.baseline_ready(y):
                        edge = frames + max(2, int(np.ceil(.06/period)))
                elif frames > edge + 3*probe.window and (frames-edge) % probe.window < chunk:
                    start = probe.plateau_start(t, u, y)
                    if start is not None:
                        if incremental:
                            yield dict(stage="estimate", time=t.copy(), input=u.copy(), output=y.copy())
                        try:
                            fit = estimate_step(t[start:], u[start:], y[start:], transition_time=edge*period)
                        except ValueError:
                            if attempt == 2 or period <= floor*1.1:
                                raise
                            period = max(floor, round(period/5, 6))
                            break
                        if incremental and cfg.get("calibration_only"):
                            yield dict(plan=dict(settling_s=fit.settling_time))
                            return
                        if cfg.get("identification_probe"):
                            # The stream has one final scan after the last confirmed pair.
                            if clocked:
                                yield dict(stage="confirm", time=t.copy(), input=u.copy(), output=y.copy(),
                                           deadline=(index+2)*round(period*1e6)/1e6)
                            self.board.step_plant(self.plant, levels[-1], period, channels=self._input(cfg),
                                                  output_channel=cfg.get("output_channel"), rng=self.rng)
                            self._ident_probe_state = (self._probe_key(cfg), deepcopy(self.plant), self.rng.bit_generator.state)
                        if incremental:
                            yield dict(stage="design", time=t.copy(), input=u.copy(), output=y.copy())
                            step = dict(time=t, input=u, output=y, step_time_s=fit.transition, model=fit.predict(np.asarray(t)).tolist())
                            yield dict(plan=self._prbs_plan(cfg, nominal, fit.tau, fit.settling_time, fit.delay,
                                                           "Virtual Plant Step Probe", step))
                        else:
                            yield t, u, y, fit
                        return
            else:
                if attempt < 2 and period < .2 and "noise" not in probe.reason.lower():
                    period = min(.2, round(period*5, 6))
                    continue
                raise ValueError(f"Step did not settle within the time limit. {probe.reason}")

    def _probe_samples(self, cfg, ts, low, high, *, incremental):
        from pydaq.utils.prbs_step import SettledStep, estimate_step

        if self.board_family == "arduino" and cfg.get("mode") != "simulation" and self.plant_id != "thermal_rig":
            yield from self._arduino_probe_samples(cfg, ts, low, high, incremental=incremental)
            return

        sample, _ = self._sample_target(cfg, ts)
        bits = getattr(self.board, "resolution_bits", 10)
        limits = (-10., 10.) if self.board_family == "nidaq" else (0., 5.)
        # Short windows mistake slow thermal drift for an ADC plateau.
        window = max(6, round(.75 / ts)) if self.plant_id == "thermal_rig" else 6
        probe = SettledStep(window=window, resolution=(limits[1]-limits[0]) / (2**bits-1), limits=limits)
        if cfg.get("plant_num") is not None and cfg.get("mode") == "simulation":
            probe = SettledStep(resolution=.001)
        duration = cfg.get("probe_duration", max(20., 5*self.plant.metadata()["recommended_duration"]))
        t, u, y = [], [], []
        switched = False
        limit = min(20000, round(float(duration)/ts))
        clocked = incremental and cfg.get("clocked")
        if clocked:
            yield dict(stage="clock",time=[],input=[],output=[],period=ts,first=0.,limit=limit)
        next_release=0
        for k in range(limit):
            if clocked and k==next_release:
                if k:
                    yield dict(time=t.copy(), input=u.copy(), output=y.copy(), limit=limit)
                next_release += cfg["_confirmed_ticks"]
            applied, measured = sample(high if switched else low)
            t.append(k*ts)
            u.append(applied)
            y.append(measured)
            if incremental and not clocked and len(t) % max(4, probe.window) == 0:
                yield dict(time=t.copy(), input=u.copy(), output=y.copy(), limit=limit)
            if not switched:
                switched = probe.baseline_ready(y)
            elif len(y) % probe.window == 0:
                start = probe.plateau_start(t, u, y)
                if start is None:
                    continue
                if incremental:
                    yield dict(stage="estimate", time=t.copy(), input=u.copy(), output=y.copy())
                try:
                    fit = estimate_step(t[start:], u[start:], y[start:])
                except ValueError as error:
                    probe.reason = str(error)
                    continue
                if incremental and cfg.get("calibration_only"):
                    yield dict(plan=dict(settling_s=fit.settling_time))
                    return
                if incremental:
                    yield dict(stage="design", time=t.copy(), input=u.copy(), output=y.copy())
                    step = dict(time=t[start:], input=u[start:], output=y[start:], step_time_s=fit.transition,
                                model=fit.predict(np.asarray(t[start:])).tolist())
                    yield dict(plan=self._prbs_plan(cfg, ts, fit.tau, fit.settling_time, fit.delay,
                                                   "Virtual Plant Step Probe", step))
                else:
                    yield t[start:], u[start:], y[start:], fit
                return
        raise ValueError(f"Step did not settle within the time limit. {probe.reason}")

    def design_auto_prbs(self, cfg: dict[str, Any]) -> dict[str, Any]:
        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        ao_min = float(cfg.get("ao_min", 1.0))
        ao_max = float(cfg.get("ao_max", 3.5))
        source_label = "Entered dynamics"
        step_probe: dict[str, Any] | None = None
        delay_s = 0.0

        if cfg.get("tau_s") is not None and cfg.get("settling_s") is not None:
            tau = max(ts, float(cfg["tau_s"]))
            settling = max(tau, float(cfg["settling_s"]))
        else:
            if "step_files" in cfg:
                from pydaq.utils.prbs_step import estimate_step, read_step_recording, saved_step_transition

                files = cfg["step_files"]
                source_label = "Imported Step Response"
                with tempfile.TemporaryDirectory() as directory:
                    for name in ("time.dat", "input.dat", "output.dat", "timing.json"):
                        if name in files:
                            (Path(directory) / name).write_text(files[name], encoding="utf-8")
                        elif name != "timing.json":
                            raise ValueError("Select time.dat, input.dat and output.dat from one Step Response.")
                    arrays = read_step_recording(directory)
                    transition = saved_step_transition(directory, len(arrays[0]))
                    fit = estimate_step(*arrays, transition_time=transition)
                    t, u, y = (values.tolist() for values in arrays)
            elif cfg.get("use_last_step"):
                from pydaq.utils.prbs_step import estimate_step

                step = self.last_step
                if not step or step["stimulus_kind"] != "step":
                    raise ValueError("Run a Step Response before reusing it.")
                self._check_step_route(step,cfg)
                source_label = "Session Step Response"
                t, u, y = step["time"], step["input"], step["output"]
                fit = estimate_step(t, u, y, transition_time=step.get("step_time_s"))
            else:
                source_label = "Virtual Plant Step Probe"
                t, u, y, fit = self._probe_step(cfg, ts, ao_min, ao_max)
            tau, delay_s, settling = fit.tau, fit.delay, fit.settling_time
            step_probe = dict(time=t, input=u, output=y, step_time_s=fit.transition, model=fit.predict(np.asarray(t)).tolist())

        return self._prbs_plan(cfg, ts, tau, settling, delay_s, source_label, step_probe)

    def _prbs_plan(self, cfg, ts, tau, settling, delay_s, source_label, step_probe):
        from pydaq.utils.prbs_design import suggest_prbs_timing

        minimum = int(cfg.get("min_period_samples", 1))
        timing = None
        if "session_duration" in cfg:
            duration = float(cfg["session_duration"])
            reserve_time = float(cfg.get("start_at", 0))
            bounds = {}
            if cfg.get("identification_probe"):
                from pydaq.utils.arduino_blocks import adc_scan_floor
                from pydaq.utils.prbs_design import identification_reserve

                arduino = self.board_family == "arduino"
                reserve = identification_reserve(reserve_time, ts, arduino=arduino)
                reserve_time = reserve * ts
                lag = max(int(cfg.get("inp_lag", 3)), int(cfg.get("out_lag", 3)))
                minimum = max(30, 6 * (lag + 1))
                bounds = dict(max_samples=1_000_000-reserve,
                              min_sample_period=adc_scan_floor(self.board.adc_profile, 1)/1e6 if arduino else 1e-4)
            suggestion = suggest_prbs_timing(tau, settling, ts, duration, min_period_samples=minimum,
                                             reserve_time=reserve_time, **bounds)
            plan = suggestion.fallback_plan
            proposed = suggestion.suggested_plan
            timing = dict(reason=suggestion.reason,
                          keep=dict(ts=ts, duration=duration, bits=plan.bits, hold=plan.samples_per_bit),
                          suggested=dict(ts=suggestion.suggested_period, duration=suggestion.suggested_duration,
                                         bits=proposed.bits, hold=proposed.samples_per_bit))
        else:
            available = float(cfg.get("time_available", max(10., self.plant.metadata()["recommended_duration"] * 4)))
            plan = design_prbs(tau, settling, ts, max(available, settling * 4), periods=1,
                               prefer_longest=True, min_period_samples=minimum)
        period_samples = int(((1 << int(plan.bits)) - 1) * int(plan.samples_per_bit))
        return {
            "source": source_label,
            "timing": timing,
            "timing_periods": (dict(keep=plan.periods,suggested=proposed.periods) if timing else None),
            "prbs_bits": int(plan.bits),
            "var_tb": int(plan.samples_per_bit),
            "tau_s": float(tau),
            "settling_s": float(settling),
            "delay_s": float(delay_s),
            "bit_min_s": float(tau / 10.0),
            "bit_max_s": float(tau / 3.0),
            "selected_bit_s": float(int(plan.samples_per_bit) * ts),
            "period_samples": period_samples,
            "periods": int(getattr(plan, "periods", 1)),
            "total_samples": int(round(plan.duration / ts)),
            "recommended_duration": float(plan.duration),
            "step_probe": step_probe,
        }

    def _model(self, cfg, ts):
        method = str(cfg.get("selection_method", "frols")).lower()
        criterion = str(cfg.get("information_criterion", "aic")).lower()
        basis = str(cfg.get("basis", "polynomial")).lower()
        degree = int(cfg.get("degree", 1))
        out_lag = int(cfg.get("out_lag", 2))
        inp_lag = int(cfg.get("inp_lag", 2))
        estimator = cfg.get("estimator") or "LeastSquares"
        ext_lsq = bool(cfg.get("ext_lsq", False))

        model = VirtualLabSystemIdentification(
            device="Arduino" if self.board_family == "arduino" else "Dev1",
            ts=ts,
            plot_mode="no",
            save=False,
            degree=degree,
            out_lag=out_lag,
            inp_lag=inp_lag,
            num_info_values=int(cfg.get("num_info_values", 6)),
            estimator=estimator,
            estimator_options=dict(cfg.get("estimator_options") or {}),
            ext_lsq=ext_lsq,
            selection_method=method,
            information_criterion=criterion,
            apress_lambda=float(cfg.get("apress_lambda", 1.0)),
            method_options=dict(cfg.get("method_options") or {}),
            merr_static_curve=str(cfg.get("merr_static_curve", "")),
            aols_terms=int(cfg.get("aols_terms", 3)),
            aols_group_size=int(cfg.get("aols_group_size", 1)),
            aols_threshold=float(cfg.get("aols_threshold", 1e-9)),
            basis=basis,
            basis_options=dict(cfg.get("basis_options") or {}),
            fourier_harmonics=int(cfg.get("fourier_harmonics", 1)),
            fourier_period=float(cfg.get("fourier_period", 2 * math.pi)),
            fourier_ensemble=bool(cfg.get("fourier_ensemble", True)),
        )

        if method == "merr":
            data = np.asarray(cfg.get("merr_samples"), float)
            if (data.ndim != 2 or data.shape[1] != 2 or len(data) < 2 or not np.isfinite(data).all()
                    or np.any(np.ptp(data, axis=0) <= 1e-12)):
                raise ValueError("Upload two finite, varying columns for the MERR static curve.")
            model._merr_frozen_curve = data
        return model

    @staticmethod
    def _serialize_model(model):
        from pydaq.system_identification import _save_fitted_model

        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "model.syspy"
            _save_fitted_model(model, dest)
            return base64.b64encode(dest.read_bytes()).decode("ascii")

    def _fit_on_arrays(self, t_arr: np.ndarray, u_arr: np.ndarray, y_arr: np.ndarray, cfg: dict[str, Any], split_idx: int, *, remember=False) -> dict[str, Any]:
        ts = float(cfg.get("ts", float(t_arr[1] - t_arr[0]) if len(t_arr) > 1 else 0.1))
        rec = IdentificationRecord(
            command=u_arr,
            response=y_arr,
            time=t_arr,
            start=0,
            split=split_idx,
            end=len(u_arr),
            sampling=(ts, "s"),
            warning=None,
        )
        gm = self._model(cfg, ts)
        method, criterion, basis = gm.selection_method, gm.information_criterion, gm.basis
        degree, out_lag, inp_lag = gm.degree, gm.out_lag, gm.inp_lag
        fit = gm._fit_record(rec)
        model = fit.model
        _, _, _, y_valid = rec.partitions()
        lag = int(model.max_lag)
        y_meas = y_valid[lag:].reshape(-1)
        y_hat = np.asarray(fit.prediction[lag:], dtype=float).reshape(-1)
        if remember:
            self._comparison_source = rec, (gm, fit)
        return self._validation_result(model, fit.rrse, t_arr[split_idx + lag:], rec.partitions()[1][lag:],
                                       y_meas, y_hat, ts, method, criterion, basis, degree, out_lag, inp_lag,
                                       gm._identification_result(rec, fit))

    def _validation_result(self, model, rrse, time, inputs, y_meas, y_hat, ts, method, criterion,
                           basis, degree, out_lag, inp_lag, desktop):
        from sysidentpy.utils.display_results import results as display_results

        resid = y_meas - y_hat

        rmse = float(np.sqrt(np.mean(resid**2)))
        mae = float(np.mean(np.abs(resid)))
        denom = float(np.sum((y_meas - np.mean(y_meas)) ** 2))
        r2 = float(1.0 - np.sum(resid**2) / denom) if denom > 1e-12 else 0.0

        panel = desktop["model_panel"]
        ee, ee_bound, _ = desktop["residuals"]
        x1e, cross_bound, _ = desktop["cross_corr"]

        rows = display_results(
            model.final_model,
            model.theta,
            getattr(model, "err", np.zeros(len(model.theta))),
            getattr(model, "n_terms", len(model.theta)),
            err_precision=8,
            dtype="dec",
        )
        terms = []
        eq_parts = []
        for row in rows:
            reg = str(row[0])
            theta_val = float(row[1])
            err_val = float(row[2]) if len(row) > 2 else 0.0
            terms.append({"regressor": reg, "theta": theta_val, "err": err_val})
            sign = "-" if theta_val < 0 else ("+" if eq_parts else "")
            eq_parts.append(f"{sign} {abs(theta_val):.4g}\\,{reg}".strip())
        eq_latex = "y(k) = " + (" ".join(eq_parts) if eq_parts else "0")

        arx_eq = ""
        hz_latex = ""
        hs_latex = ""
        if basis == "polynomial" and degree == 1:
            try:
                b_z, a_z = arx_coefficients(model.final_model, model.theta)
                b_s, a_s = inverse_bilinear(b_z, a_z, ts)
                hz_latex = f"H(z) = \\frac{{{_format_poly_latex(b_z, 'z', neg_powers=True)}}}{{{_format_poly_latex(a_z, 'z', neg_powers=True)}}}"
                hs_latex = f"H(s) = \\frac{{{_format_poly_latex(b_s, 's')}}}{{{_format_poly_latex(a_s, 's')}}}"
                arx_eq = eq_latex
            except ValueError:
                pass

        syspy_b64 = self._serialize_model(model)

        metric_rows = [list(row) for row in zip(desktop["metrics_namelist"], desktop["metrics_vallist"])]
        return {
            "metric_rows": metric_rows,
            "validation": panel["validation"],
            "err_rows": panel["err_rows"],
            "equation_texts": panel["equation_texts"],
            "transfer_sections": panel["transfers"],
            "time_valid": [float(x) for x in time],
            "u_valid": [float(x) for x in inputs.reshape(-1)],
            "y_valid": [float(x) for x in y_meas],
            "yhat_valid": [float(x) for x in y_hat],
            "metrics": {"rrse": float(rrse), "rmse": rmse, "mae": mae, "r2": r2},
            "autocorr": {"values": [float(x) for x in ee], "conf": abs(float(ee_bound))},
            "crosscorr": {"values": [float(x) for x in x1e], "conf": abs(float(cross_bound))},
            "terms": terms,
            "equation_latex": eq_latex,
            "arx_equation": arx_eq,
            "hz_latex": hz_latex,
            "hs_latex": hs_latex,
            "report_md": identification_report(panel, metric_rows),
            "syspy_b64": syspy_b64,
            "warnings": [panel["warning"]] if panel["warning"] else [],
            "settings": {
                "method": method,
                "criterion": criterion,
                "basis": basis,
                "degree": degree,
                "out_lag": out_lag,
                "inp_lag": inp_lag,
                "ts": ts,
            },
        }

    def model_settings_catalog(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        """Return the Model Settings choices and estimator metadata for the UI.

        Mirrors SysIdentConfig_W: method/criterion/basis choices come from
        pydaq.utils.identification, estimator defaults and extended-least-squares
        support come from the loaded SysIdentPy classes.
        """
        from pydaq.system_identification import ESTIMATORS
        from pydaq.utils.identification import (
            BASES, INFORMATION_CRITERIA, METHOD_PARAMETER_LABELS, METHOD_PARAMETERS,
            SELECTION_CHOICES, estimator_defaults, estimator_issue,
            supports_extended_least_squares,
        )

        estimators = []
        for name, cls in ESTIMATORS.items():
            estimators.append({
                "name": name,
                "defaults": estimator_defaults(cls),
                "supports_els": supports_extended_least_squares(cls),
                "issue": estimator_issue(cls),
            })
        return {
            "methods": [{"value": k, "label": v} for k, v in SELECTION_CHOICES.items()],
            "criteria": [{"value": k, "label": v} for k, v in INFORMATION_CRITERIA.items()],
            "bases": [{"value": k, "label": v} for k, v in BASES.items()],
            "method_parameters": {
                method: {
                    name: {
                        "label": METHOD_PARAMETER_LABELS[name],
                        "default": spec[0],
                        "choices": list(spec) if isinstance(spec[0], str) else None,
                        "min": spec[1] if not isinstance(spec[0], str) else None,
                        "max": spec[2] if not isinstance(spec[0], str) else None,
                    }
                    for name, spec in fields.items()
                }
                for method, fields in METHOD_PARAMETERS.items()
            },
            "estimators": estimators,
        }

    def _excitation(self, cfg, ts, metadata=None):
        if cfg.get("automatic_prbs"):
            plan = self.design_auto_prbs(cfg)
            cfg = dict(cfg, waveform="prbs", prbs_bits=plan["prbs_bits"], var_tb=plan["var_tb"])
            duration = plan["recommended_duration"]
        else:
            duration = float(cfg.get("session_duration", max(10., self.plant.metadata()["recommended_duration"])))
        if "source_params" in cfg and not cfg.get("automatic_prbs"):
            kind = cfg["excitation"]
            values, _ = self._signal_source(dict(kind=kind, ts=ts, duration=duration,
                                                params=cfg["source_params"]), metadata)
            if len(values) < 24:
                raise ValueError("Record at least 24 samples for identification.")
            return values
        n = round(duration / ts)
        if n < 24:
            raise ValueError("Record at least 24 samples for identification.")
        return _build_excitation_array(cfg, ts, n, metadata=metadata)[1]

    def pareto_input_range(self, cfg):
        """Preview actual converter levels without advancing the experiment or consuming its probe."""
        if cfg.get("excitation", "prbs") == "prbs":
            intended = [float(cfg["ao_min"]), float(cfg["ao_max"])]
        else:
            intended = self._excitation(cfg, float(cfg["ts"]))
        applied = self._applied(intended, cfg.get("output_channel"))
        return [float(np.min(applied)), float(np.max(applied))]

    def _bench_settings(self):
        return dict(plant_id=self.plant_id, board=self.board.device_label,
                    adc_profile=getattr(self.board, "adc_profile", None),
                    terminal=getattr(self.board, "terminal", None),
                    resolution_bits=getattr(self.board, "resolution_bits", 10))

    def _record(self, cfg, ts, t, u, y):
        return dict(ts=ts, time=list(t), u=list(u), y=list(y), **self._bench_settings(),
                    input_channel=self._input(cfg)[0],
                    output_channel=cfg.get("output_channel"),
                    excitation="prbs" if cfg.get("automatic_prbs") else cfg.get("waveform") or cfg.get("excitation", "prbs"))

    def _raw_identification_record(self, cfg, ts, t, u, y, requested, metadata, paired, *, include_clock):
        raw = dict(self._record(cfg,ts,t,u,y), requested=list(requested), excitation_metadata=metadata)
        if include_clock:
            from .identification_archive import confirmed_write_times

            raw["input_time"] = confirmed_write_times(len(t),ts,paired=paired).tolist()
        probe = (cfg.get("confirmed_ident_prbs") or {}).get("probe")
        if probe and raw["excitation"] == "prbs":
            raw["prbs_step"] = probe
        return raw

    def _probe_key(self, cfg):
        return self.plant_id, self.board.device_label, self._input(cfg)[0], cfg.get("output_channel")

    def _resume_identification_probe(self, cfg):
        state, self._ident_probe_state = self._ident_probe_state, None
        if not cfg.get("resume_prbs_probe") or state is None or state[0] != self._probe_key(cfg):
            return False
        self.plant, self.rng.bit_generator.state = state[1:]
        return True

    def _recording(self, cfg):
        source = cfg.get("recording") or cfg
        ts = float(source.get("ts", self.plant.metadata()["default_ts"]))
        metadata = source.get("excitation_metadata", {})
        requested = source.get("requested")
        raw = source.get("raw")
        if "u" in source and "y" in source:
            u, y = np.asarray(source["u"], float).reshape(-1), np.asarray(source["y"], float).reshape(-1)
            t = np.asarray(source.get("time", np.arange(len(u))*ts), float)
            if t.shape != u.shape or len(u) != len(y) or not np.all(np.isfinite([t,u,y])):
                raise ValueError("Recording must contain equally sized finite t, u and y arrays.")
            if not np.isfinite(ts) or ts <= 0 or not np.allclose(np.diff(t), ts, rtol=.001, atol=1e-9):
                raise ValueError("Recording timing does not match its sample period.")
            if any(source.get(key, value) != value for key, value in self._bench_settings().items()):
                raise ValueError("Recording belongs to another bench configuration.")
        else:
            requested = self._excitation(cfg, ts, metadata)
            paired = self.board_family == "arduino" and cfg.get("paired_arduino", False)
            warm = paired and self._resume_identification_probe(cfg)
            t, u, channels = self._run_plant_series(requested, ts, self._input(cfg), paired_hold=paired,
                                                   reset=not warm, output_channel=cfg.get("output_channel"))
            y = np.asarray(channels[0])
            include_clock = bool(cfg.get("include_raw_clock") or cfg.get("native_archive"))
            if paired or include_clock:
                raw = self._raw_identification_record(
                    source,ts,t,u,y,requested,metadata,paired,include_clock=include_clock)
            if paired:
                # Preserve the actual recording for export. The NARX regressor pairs y[k] with u[k-1].
                t, u, y, requested = t[:-1], u[1:], y[:-1], requested[1:]
        start = 0 if cfg.get("recording") else max(0, round(float(cfg.get("start_at", 0)) / ts))
        if len(t)-start < 24:
            raise ValueError("Not enough samples after start time.")
        record = self._record(source, ts, t[start:], u[start:], y[start:])
        if source.get("offset") or start:
            record["offset"] = int(source.get("offset", 0)) + start
        if raw is not None:
            record["raw"] = raw
        if metadata:
            record["excitation_metadata"] = metadata
        if requested is not None:
            record["requested"] = list(requested[start:])
        return record

    def model_export(self, cfg, *, fixed_clock=None):
        from pydaq.utils.base import save_timing_json

        record = cfg["recording"].get("raw") or cfg["recording"]
        t, u, y = (record[key] for key in ("time", "u", "y"))
        meta = dict(record["excitation_metadata"], recorded_samples=len(t))
        incomplete=cfg.get("incomplete")
        if incomplete:
            meta["valid"] = False
        elif meta.get("mode") != "live" and meta["planned_samples"] != len(t):
            meta["original_samples"] = meta["planned_samples"]
            meta["planned_samples"] = len(t)
        timing = {key: record[key] for key in ("board", "plant_id", "input_channel", "output_channel",
                                               "adc_profile", "terminal", "resolution_bits")}
        timing.update(source="simulation", unit="s", samples=len(t), sample_period_s=record["ts"])
        if incomplete:
            timing.update(valid=False,complete=False,expected_samples=meta["planned_samples"])
        if fixed_clock is not None and fixed_clock.error:
            timing["error"] = fixed_clock.error
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            save_timing_json(folder, timing)
            save_excitation_record(folder, meta, t, record["requested"], u, y)
            for name, data in (("time", t), ("input", u), ("output", y)):
                np.savetxt(folder / (name + ".dat"), data)
            if "input_time" in record:
                np.savetxt(folder / "input_time.dat", record["input_time"])
            files = {path.name: path.read_text() for path in folder.iterdir()}
            if "prbs_step" in record:
                from .identification_archive import add_prbs_probe

                summary = json.loads(files["timing.json"])
                add_prbs_probe(files, summary, record["prbs_step"])
                files["timing.json"] = json.dumps(summary, indent=2) + "\n"
            return files

    def run_get_model(self, cfg: dict[str, Any]) -> dict[str, Any]:
        recording = self._recording(cfg)
        t_arr, u_arr, y_arr = (np.asarray(recording[key]) for key in ("time","u","y"))
        start_at = t_arr[0]
        cfg = dict(cfg, ts=recording["ts"])
        split_idx = int(len(u_arr) * float(cfg.get("train_ratio", 0.7)))
        res = self._fit_on_arrays(t_arr, u_arr, y_arr, cfg, split_idx, remember=True)
        res["recording"] = recording
        res["plant_id"] = self.plant_id
        res["start_at"] = start_at
        self.model_history.append(
            {
                "id": len(self.model_history) + 1,
                "label": f"#{len(self.model_history) + 1} {res['settings']['method'].upper()} ({res['settings']['basis']}, d={res['settings']['degree']})",
                "metrics": res["metrics"],
                "settings": res["settings"],
                "equation_latex": res["equation_latex"],
                "yhat_valid": res["yhat_valid"],
                "y_valid": res["y_valid"],
                "time_valid": res["time_valid"],
            }
        )
        self.artifacts["model_report.md"] = res["report_md"]
        return res

    def compare_models(self, cfg):
        """Score both models on the same untouched validation window, including initial conditions."""
        if self._comparison_source is None:
            raise ValueError("Identify a model before comparing candidates.")
        record, (operation, original) = self._comparison_source
        saved_name = None
        if "saved_model" in cfg:
            from .saved_model import read_saved_model
            candidate = IdentificationFit(read_saved_model(cfg["saved_model"]), None, np.nan, "syspy")
            saved_name = Path(cfg.get("saved_name") or "model.syspy").name
        else:
            candidate = self._model(cfg, record.sampling[0])._fit_record(record)
        time, measured, predictions, summary = operation._comparison_result(record, original, candidate, saved_name)
        rows = []
        for fit, pred, (description, terms, rrse), label in zip(
                (original, candidate), predictions, summary, ("Original", "Candidate")):
            imported = fit is candidate and saved_name is not None
            rows.append(dict(label="Saved .syspy" if imported else label, description=description,
                             estimator="Imported" if imported else type(fit.model.estimator).__name__,
                             terms=int(terms), lag=int(fit.model.max_lag),
                             score=f"{rrse:.5g}" if np.isfinite(rrse) else "Unavailable",
                             rrse=float(rrse) if np.isfinite(rrse) else None, prediction=pred.tolist()))
        return dict(time=time.tolist(), measured=measured.tolist(), rows=rows,
                    syspy_b64=self._serialize_model(candidate.model))

    def prepare_offline_recording(self, cfg):
        """Open a clocked acquisition, or return a complete synchronous recording."""
        if not cfg.get("clocked"):
            return self._recording(cfg)
        from .recording_clock import IdentificationClock
        self._fixed_number += 1
        self._fixed_record = IdentificationClock(self, cfg, self._fixed_number)
        return self._fixed_record.header()

    def _active_recording(self, cfg):
        if self._fixed_record is None or cfg.get("session") != self._fixed_record.token:
            raise ValueError("No matching active recording.")
        return self._fixed_record

    def recording_next(self, cfg):
        if not isinstance(cfg.get("count"), int) or cfg["count"] < 1:
            raise ValueError("Wait for a positive number of device ticks.")
        active = self._active_recording(cfg)
        if active.error is not None:
            raise RuntimeError(active.error)
        try:
            frame = active.advance(cfg["count"])
        except (OSError, RuntimeError, ValueError) as error:
            active.error = str(error)
            raise
        if frame["done"]:
            self._fixed_record = None
            if active.cfg.get("native_archive"):
                from .identification_archive import identification_archive

                frame["archive"] = identification_archive(active)
        return frame

    def recording_stop(self, cfg):
        active = self._active_recording(cfg)
        self._fixed_record = None
        samples = len(active.time)
        result = {"acquired": samples}
        if samples and cfg.get("archive_partial"):
            result["artifacts"] = self.model_export(dict(recording=active.raw(), incomplete=True), fixed_clock=active)
        return result

    def inspect_offline_model(self, cfg):
        """Validate an uploaded fitted model before adding it to the selection."""
        from .saved_model import read_saved_model
        return {"lag": int(read_saved_model(cfg["content"]).max_lag)}

    def _offline_candidates(self, cfg, ts):
        def _range(key_min: str, key_max: str, key_list: str, default: list[int]) -> list[int]:
            values = cfg.get(key_list)
            if isinstance(values, (list, tuple)) and values:
                return [int(v) for v in values]
            lo = int(cfg.get(key_min, default[0]))
            hi = int(cfg.get(key_max, default[-1]))
            if hi < lo:
                raise ValueError("Each range must end at or above its starting value.")
            return list(range(lo, hi + 1))

        inp_lags = _range("inp_lag_min", "inp_lag_max", "inp_lags", [1, 2])
        out_lags = _range("out_lag_min", "out_lag_max", "out_lags", [1, 2])
        degrees = _range("degree_min", "degree_max", "degrees", [1, 2])
        budget = int(cfg.get("budget", 24))
        if budget < 1:
            raise ValueError("Max. candidates must be at least 1.")
        methods = [str(m) for m in cfg.get("methods", ["frols"])]
        bases = [str(b) for b in cfg.get("bases", ["polynomial"])]
        criteria = [str(c) for c in cfg.get("criteria", ["aic"])]
        estimators = [str(e) for e in cfg.get("estimators", ["LeastSquares"])]

        if budget > 64:
            raise ValueError("Select at most 64 candidates.")
        current = self._model(cfg, ts)._comparison_settings(None)
        candidates, total = candidate_grid(current, (inp_lags, out_lags, degrees), methods, bases, criteria, estimators,
                                       budget, external=bool(cfg.get("saved_models")))
        lag = max((max(c["inp_lag"], c["out_lag"]) for c in candidates), default=1)
        from .saved_model import read_saved_model

        external = []
        seen = set()
        for file in cfg.get("saved_models", []):
            if file["content"] in seen:
                continue
            seen.add(file["content"])
            saved = read_saved_model(file["content"])
            lag = max(lag, saved.max_lag)
            settings = dict(selection_method="syspy", information_criterion="saved", label=file["name"],
                            degree=int(saved.basis_function.degree), basis=type(saved.basis_function).__name__,
                            estimator="Imported", out_lag=int(np.max(saved.ylag)), inp_lag=int(np.max(saved.xlag)))
            external.append((settings, saved))
        return candidates, total, external, lag

    def preview_offline_search(self, cfg):
        """Plan the desktop's actual candidate grid and complete intervals without fitting."""
        record = cfg.get("recording")
        ts = float((record or cfg).get("ts", self.plant.metadata()["default_ts"]))
        candidates, total, external, lag = self._offline_candidates(cfg, ts)
        train, val = float(cfg.get("training_pct", 60)), float(cfg.get("validation_pct", 20))
        shares = (train, val, 100 - train - val)
        if record is not None:
            count = len(record["time"])
            block = record.get("excitation_metadata", {}).get("block_samples")
        else:
            metadata = {}
            if cfg.get("automatic_prbs"):
                raise ValueError("Confirm the PRBS timing before planning the offline search.")
            count = len(self._excitation(cfg, ts, metadata)) - max(0, round(float(cfg.get("start_at", 0)) / ts))
            block = metadata.get("block_samples")
        part = plan_partition(0, count, block, lag, shares)
        t, v, e = part.counts
        extra = f" + {len(external)} saved .syspy" if external else ""
        text = (f"{t} training / {v} validation / {e} test samples · "
                f"{len(candidates)} of {total} eligible candidates scheduled{extra} · "
                f"{total-len(candidates)} over budget · {SEARCH_SECONDS} s between-fit budget")
        return dict(text=text, counts=list(part.counts),
                    files=[f"{settings['label']} (lag {model.max_lag})" for settings, model in external])

    def run_offline_search(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Automatic offline model selection over a configurable candidate grid.

        Mirrors OfflineIdentificationWindow: chronological training/validation/
        reserved-test split, compatibility-filtered method/basis/criterion/
        estimator combinations, a candidate budget, RRSE_TIE ranking, and a
        single reserved-test evaluation on the winner.
        """
        from pydaq.utils.offline_identification import offline_partition, search_offline

        recording = self._recording(cfg)
        ts = recording["ts"]
        train, val = float(cfg.get("training_pct", 60)), float(cfg.get("validation_pct", 20))
        record = IdentificationRecord(recording["u"], recording["y"], recording["time"],
                                      0, 0, len(recording["time"]), (ts, "s"), None,
                                      recording.get("excitation_metadata", {}).get("block_samples"),
                                      offset=recording.get("offset", 0))

        candidates, _, external, lag = self._offline_candidates(cfg, ts)
        part = offline_partition(record, (train, val, 100-train-val), lag=lag)

        def estimate(settings, x, y):
            return self._model({**cfg, **settings}, ts)._estimate_model(x, y)

        search = search_offline(record, part, candidates, estimate, external_models=external)
        best = search.ranked[0]
        settings = best.settings
        interval = part.validation_score
        view_record = replace(record, start=part.training.start, split=part.validation.start,
                              end=part.validation.stop, validation_warmup=part.lag)
        fit = IdentificationFit(best.model, best.prediction.reshape(-1, 1), best.rrse, settings["selection_method"])
        view_model = self._model(cfg if fit.method == "syspy" else {**cfg, **settings}, ts)
        winner = self._validation_result(
            best.model, best.rrse, record.time[interval], record.command[interval],
            record.response[interval], best.prediction, ts, settings["selection_method"],
            settings["information_criterion"], settings["basis"].lower(), settings["degree"],
            settings["out_lag"], settings["inp_lag"], view_model._identification_result(view_record, fit))
        winner.update(settings)
        winner.update(reserved_rrse=search.test_rrse, time_test=record.time[part.test_score].tolist(),
                      y_test=record.response[part.test_score].tolist(), yhat_test=search.test_prediction.tolist() if search.test_prediction is not None else [])
        ranked = [dict(**r.settings, method=r.settings["selection_method"], criterion=r.settings["information_criterion"],
                       val_rrse=r.rrse, terms=int(r.model.n_terms)) for r in search.ranked]
        exploratory = bool(cfg.get("exploratory"))
        rows, test, status = search_display(record, search, exploratory)
        return dict(recording=recording, candidates=ranked, rejected=search.rejected, skipped=search.skipped,
                    winner=winner, ranking_rows=[list(row) for row in rows], test_text=test, status_text=status,
                    report=search_report(record, search, exploratory))

    def live_start(self, cfg):
        from pydaq.utils.excitation import prepare_excitation
        from pydaq.utils.signals import prbs_period_samples

        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        offset = max(0, round(float(cfg.get("start_at", 0)) / ts))
        continuous = cfg.get("continuous", False)
        metadata = {"mode": "live"}
        if continuous:
            kind = cfg.get("excitation", "prbs")
            arduino = self.board_family == "arduino"
            bounds = (0., 5.) if arduino else (self.board.ao_min, self.board.ao_max)
            duration = cfg.get("session_duration", 10.)
            if kind == "prbs":
                params = dict(bits=cfg.get("prbs_bits", 6), seed=cfg.get("seed", 1),
                              samples_per_bit=cfg.get("var_tb", 1),
                              low=cfg.get("ao_min", bounds[0]), high=cfg.get("ao_max", bounds[1]))
                duration = ts * prbs_period_samples(params["bits"], params["samples_per_bit"])
            else:
                params = _source_defaults(kind, ts, duration, bounds)
                params.update(cfg.get("source_params", {}))
            if duration / ts > 1_000_000 + 1e-6:
                raise ValueError("The live excitation block exceeds the one-million-sample planning limit.")
            wave = prepare_excitation(kind, ts, duration, params, bounds, pwm="floor" if arduino else None)
            length = wave.block_samples or len(wave.values)
            requested, applied = wave.values[:length], wave.applied[:length]
            metadata.update(excitation_metadata(kind, params, ts, wave, length))
        else:
            requested = applied = self._excitation(cfg, ts, metadata)
            if len(requested) - offset < 24:
                raise ValueError("Not enough samples after start time.")
        paired = bool(continuous and self.board_family == "arduino" and cfg.get("paired_arduino"))
        if not (paired and self._resume_identification_probe(cfg)):
            self.plant.reset()
        previous = 0.
        if cfg.get("clocked"):
            from pydaq.utils.prbs_design import identification_reserve
            offset = identification_reserve(float(cfg.get("start_at", 0)), ts)
        prefix = offset + int(paired)
        for k in range(0 if cfg.get("clocked") else prefix):
            res = self.board.step_plant(self.plant, applied[k % len(applied)], ts, channels=self._input(cfg),
                                        output_channel=cfg.get("output_channel"), rng=self.rng)
            previous = res["ai"][0]
        self._live_publications.clear()
        self._live_number += 1
        self._live_ident = dict(prefix=prefix if cfg.get("clocked") else 0, prefix_done=0,cfg=dict(cfg), metadata=metadata, ts=ts, excitation=requested, applied=applied,
                                continuous=continuous, paired=paired, offset=offset, previous=previous, u=[], y=[], fitted=0, bands=[], history=([], []))
        return {"samples": len(requested) if continuous else len(requested)-offset, "session": self._live_number}

    def _active_live(self, cfg):
        if self._live_ident is None or cfg.get("session") != self._live_number:
            raise ValueError("No matching live session.")
        return self._live_ident

    def live_export(self, cfg):
        from .live_recording import live_files

        state = self._active_live(cfg)
        return live_files(state, error=cfg.get("error"))

    def live_stop(self, cfg):
        self._active_live(cfg)
        try:
            files = self.live_export(cfg) if cfg.get("save") else {}
            return dict(stopped=True, artifacts=files) if files else {"stopped": True}
        finally:
            self._live_ident = None

    def live_next(self, changes):
        state = self._live_ident
        if state is None or (not state["continuous"] and len(state["u"]) >= len(state["excitation"])-state["offset"]):
            raise ValueError("Start a new live session.")
        cfg, ts = state["cfg"], state["ts"]
        if cfg.get("clocked") and changes.get("session") != self._live_number:
            raise ValueError("No matching live session.")
        editable = ("window_mode", "window_size", "update_every", "degree", "out_lag", "inp_lag", "train_ratio",
                    "selection_method", "information_criterion", "num_info_values", "apress_lambda",
                    "method_options", "basis", "basis_options", "aols_terms", "aols_group_size",
                    "aols_threshold", "fourier_harmonics", "fourier_period", "fourier_ensemble",
                    "merr_static_curve", "merr_samples", "estimator", "estimator_options", "ext_lsq")
        cfg.update({key: changes[key] for key in editable if key in changes})
        update = max(10, int(cfg.get("update_every", 25)))
        n = len(state["excitation"])-state["offset"] if not state["continuous"] else math.inf
        target = min(n, state["fitted"] + update if state["fitted"] else max(40, 2*update))
        budget = max(1, int(changes.get("chunk", target)))
        warm = min(budget, state["prefix"]-state["prefix_done"])
        for k in range(state["prefix_done"], state["prefix_done"]+warm):
            result = self.board.step_plant(self.plant, state["applied"][k % len(state["applied"])], ts,
                                           channels=self._input(cfg), output_channel=cfg.get("output_channel"), rng=self.rng)
            if k >= int(state["paired"]):
                state["history"][0].append(float(result["ao"]))
                state["history"][1].append(float(state["previous"]))
            state["previous"] = result["ai"][0]
        state["prefix_done"] += warm
        if warm == budget:
            return {"warming": True, "ticks": warm}
        begin = len(state["u"])
        end = min(target, begin+budget-warm)
        ticks = warm+end-begin
        for i in range(begin, end):
            value = state["applied"][(state["offset"]+i+state["paired"]) % len(state["applied"])]
            res = self.board.step_plant(self.plant, value, ts, channels=self._input(cfg),
                                        output_channel=cfg.get("output_channel"), rng=self.rng)
            state["y"].append(state["previous"])
            state["previous"] = res["ai"][0]
            state["u"].append(res["ao"])
        first = max(0, end-int(cfg.get("window_size", 60))) if cfg.get("window_mode") == "last_n" else 0
        indices = np.arange(end) + state["offset"] + int(state["paired"])
        t = indices*round(ts*1e6)/1e6 if state["paired"] else indices*ts
        u, y = np.asarray(state["u"]), np.asarray(state["y"])
        record = self._record(cfg, ts, t, u, y)
        record.update(requested=np.take(state["excitation"], indices, mode="wrap").tolist(),
                      excitation_metadata=dict(state["metadata"], recorded_samples=end))
        if end < target:
            pending = dict(phase="Awaiting fit", start_t=t[state["fitted"]], end_t=t[-1])
            return dict(recording=record, bands=[*state["bands"], pending], done=False, ticks=ticks)
        split = int(float(cfg.get("train_ratio", .7))*(end-first))
        fit = self._fit_on_arrays(t[first:], u[first:], y[first:], cfg, split)
        bands = [dict(phase="training", start_t=t[first], end_t=t[first+split-1]),
                 dict(phase="validation", start_t=t[first+split], end_t=t[-1])]
        snap = dict(start_index=first, split_index=first+split, end_index=end, end_time=t[-1], rrse=fit["metrics"]["rrse"],
                    equation_latex=fit["equation_latex"])
        state.update(fitted=end, bands=bands)
        return dict(recording=record, kept_model=fit, bands=bands, snapshot=snap, done=end == n, ticks=ticks)

    def run_live_identification(self, cfg):
        if cfg.get("continuous"):
            raise ValueError("Stream a continuous session incrementally with live_start and live_next.")
        self.live_start(cfg)
        snapshots = []
        while True:
            result = self.live_next({})
            snapshots.append(result["snapshot"])
            if result["done"]:
                return {**result, **result["recording"], "snapshots": snapshots}

    def run_static_sweep(self, cfg):
        progress = self.static_start(cfg)
        while not progress["done"]:
            progress = self.static_next({})
        return self.last_static_sweep

    def static_start(self, cfg):
        from pydaq.utils.static_identification import StaticSweepSettings

        self._static = None
        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        thermal = self.plant_id == "thermal_rig"
        settings = StaticSweepSettings(
            low=float(cfg.get("u_min", 0)), high=float(cfg.get("u_max", 5)),
            points=int(cfg.get("points", 11)), return_sweep=bool(cfg.get("return_sweep", True)),
            min_hold=float(cfg.get("settle_s", 10 if thermal else .8)),
            max_hold=float(cfg.get("max_hold", 240 if thermal else 12)),
            tolerance=float(cfg.get("tolerance", .025)))
        if cfg.get("auto_hold"):
            settling = cfg.get("confirmed_settling")
            if settling is None or not np.isfinite(settling) or settling <= 0:
                try:
                    _, _, _, fit = self._probe_step(cfg, ts, settings.low, settings.high)
                    settling = fit.settling_time
                except ValueError as error:
                    if not str(error).startswith("Step did not settle"):
                        raise
                    settling = None
            if settling is not None and np.isfinite(settling) and settling > 0:
                settings = settings.with_settling_time(settling, ts)
        sweep = settings.plan(ts, arduino=self.board_family == "arduino")
        sweep.applied = self._applied(sweep.applied, cfg.get("output_channel"))
        if len(np.unique(sweep.applied)) != settings.points:
            raise ValueError("Choose distinct levels within the selected output range.")
        self.plant.reset()
        self._static_number += 1
        self._static = (sweep, cfg, 0, sweep.current, 0)
        if cfg.get("clocked"):
            period = round(sweep.period*1e6)/1e6 if self.board_family == "arduino" else sweep.period
            return dict(session=self._static_number, acquired=0, period=period,
                        first=period if self.board_family == "arduino" else 0.,
                        trace=dict(time=[],input=[],output=[]))
        return self.static_next({})

    def _active_sweep(self, cfg):
        if self._static is None or (self._static[1].get("clocked") and cfg.get("session") != self._static_number):
            raise ValueError("No active sweep for this session.")
        return self._static

    def static_export(self, cfg):
        from io import StringIO
        from pydaq.utils.base import build_timing_summary

        sweep = cfg["sweep"]
        times = cfg["time"]
        period = cfg["period"]
        report = {name: sweep[name] for name in ("settings", "saturated_points", "points")}
        report.update(unit="V", period_s=period, complete=True, reason=None)
        timing = build_timing_summary(times, period, source="static sweep", extra={"static_sweep": report})
        files = {"timing.json": json.dumps(timing)}

        def table(name, *columns):
            stream = StringIO()
            np.savetxt(stream, np.column_stack(columns))
            files[name] = stream.getvalue()

        table("static_sweep.dat", times, cfg["input"], cfg["output"])
        for branch in ("ascending", "descending"):
            curve = sweep[branch]
            if curve["u"]:
                table(f"static_curve_{branch}.dat", curve["u"], curve["y"])
        return files

    def static_cancel(self, cfg):
        if cfg.get("session") is not None:
            self._active_sweep(cfg)
        self._static = None

    def static_next(self, cfg):
        sweep, settings, tick, applied, waiting = self._active_sweep(cfg)
        count = int(cfg.get("count",256))
        if count < 1:
            raise ValueError("Select a positive number of scan ticks.")
        self._static = None
        direction = "ascending" if sweep.phase < sweep.settings.points else "descending"
        level = float(sweep.current)
        trace = dict(time=[], input=[], output=[])
        arduino = self.board_family == "arduino"
        for _ in range(min(count,256)):
            if waiting:
                waiting -= 1
            else:
                applied = sweep.current
            scan = self.board.step_plant(self.plant, float(applied), sweep.period,
                                         channels=self._input(settings), output_channel=settings.get("output_channel"),
                                         rng=self.rng)
            # Arduino reports confirmed read/write pairs from the second scan.
            t = ((tick + 1) * round(sweep.period * 1e6) / 1e6 if arduino else tick * sweep.period)
            u, y = float(scan["ao"]), float(scan["ai"][0])
            trace["time"].append(t)
            trace["input"].append(u)
            trace["output"].append(y)
            sweep.observe(t, u, y)
            tick += 1
            if sweep.ready:
                if not sweep.done:
                    sweep.advance()
                    # The desktop queues PWM at least two future scans ahead;
                    # the write is paired with the subsequent ADC timestamp.
                    waiting = 1 + max(2, int(np.ceil(.06 / sweep.period))) if arduino else 0
                break
        points = [vars(point) for point in sweep.points]
        progress = dict(done=sweep.done, direction=direction, level=level, total=len(sweep.levels),
                        points=points, trace=trace, acquired=tick)
        if not sweep.done:
            self._static = sweep, settings, tick, applied, waiting
            return progress

        def branch(name):
            u, y = sweep.curve(name).samples.T
            return dict(u=u.tolist(), y=y.tolist())

        returning = sweep.settings.return_sweep
        self.last_static_sweep = dict(ascending=branch("ascending"), return_sweep=returning, points=points,
                                      saturated_points=len(sweep.saturated_points), settings=vars(sweep.settings),
                                      descending=branch("descending") if returning else dict(u=[], y=[]))
        return dict(**progress, result=self.last_static_sweep)

    def preview_pareto_setup(self, cfg):
        """Validate the curve and weight grids without touching the experiment."""
        from pydaq.utils.multiobjective_identification import pareto_weights
        from pydaq.utils.static_identification import StaticCurve, compare_theory_to_measurements

        def read(text, filename=None):
            if not text:
                raise ValueError("Choose a file with measured static points.")
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / ("curve.csv" if "," in text else "curve.dat")
                path.write_text(text, encoding="utf-8")
                curve = StaticCurve.from_file(path)
                return replace(curve, description=Path(filename).name) if filename else curve

        source = cfg["source"]
        low, high, points = cfg["low"], cfg["high"], cfg["points"]
        gain = cfg.get("gain", False)
        if cfg["method"] not in ("ails", "merr") or (gain and cfg["method"] != "ails"):
            raise ValueError("Only AILS supports a static gain objective.")
        for name in ("count", "preview"):
            count = cfg[name]
            if not 2 <= count <= 10000:
                raise ValueError("Use between 2 and 10000 weights.")
            pareto_weights(count, objectives=3 if name == "count" and gain else 2)
        agreement = None
        if source == "imported":
            curve = read(cfg.get("file"), cfg.get("filename"))
        elif source == "stored":
            data = cfg.get("stored")
            if not data:
                raise ValueError("Choose an available measured branch.")
            columns = [data["u"], data["y"]] + ([data["gain"]] if "gain" in data else [])
            curve = StaticCurve(np.column_stack(columns), data.get("source", "Measured"), data.get("description", ""))
        else:
            maximum = 61 if source == "sweep" else 101
            if not isinstance(points,(int,np.integer)) or not 4 <= points <= maximum:
                raise ValueError(f"Operating points must be an integer between 4 and {maximum}.")
            if not -10 <= low < high <= 10:
                raise ValueError("Use increasing input limits within −10 to 10 V.")
            if source == "sweep":
                if gain or not cfg["allow_sweep"]:
                    raise ValueError("This configuration cannot measure a sweep.")
                tolerance = cfg.get("tolerance", .025)
                if tolerance is None or not .001 <= tolerance <= 2:
                    raise ValueError("Use a settling tolerance between 0.001 and 2 V.")
                if cfg.get("branch") == "descending" and not cfg.get("return_sweep"):
                    raise ValueError("Enable the return sweep for descending levels.")
                return dict(curve=None, validation=[], agreement=None)
            if source == "poly":
                curve = StaticCurve.from_polynomial(cfg["coefficients"], low, high, points)
                if cfg.get("measurements"):
                    measured = read(cfg["measurements"], cfg.get("measurementName") or "Independent measured points")
                    agreement = dict(vars(compare_theory_to_measurements(curve, measured)),
                                     source=measured.description, points=measured.samples.tolist())
            elif source == "theoretical":
                u = np.linspace(low, high, points)
                y = self.plant.static_curve(u, board_family=self.board_family, channel=self._input(cfg)[0])
                curve = StaticCurve(np.column_stack((u, y)), "Plant")
            else:
                raise ValueError("Choose a static curve source.")
        if gain and not curve.has_gain:
            raise ValueError("Provide a third gain column or a theoretical polynomial.")
        data = dict(u=curve.samples[:, 0].tolist(), y=curve.samples[:, 1].tolist(),
                    source=curve.source, description=curve.description)
        if agreement is not None:
            data["theory_check"] = agreement
        if curve.has_gain:
            data["gain"] = curve.samples[:, 2].tolist()
        return dict(curve=data, validation=curve.indices()[1].tolist(), agreement=agreement)

    def run_pareto_analysis(self, cfg: dict[str, Any]) -> dict[str, Any]:
        from .pareto_steps import finish_family

        steps = self._pareto_steps(cfg)
        if not cfg.get("cooperative"):
            return finish_family(steps)
        if self._pareto_job is not None:
            self._pareto_job.close()
        self._pareto_job = steps
        self._pareto_job_number += 1
        return {"job": self._pareto_job_number}

    def _active_pareto_job(self, cfg):
        if self._pareto_job is None or cfg.get("job") != self._pareto_job_number:
            raise ValueError("No matching active Pareto calculation.")
        return self._pareto_job

    def pareto_cancel(self, cfg):
        self._active_pareto_job(cfg).close()
        self._pareto_job = None
        return {"cancelled": True}

    def pareto_advance(self, cfg):
        steps = self._active_pareto_job(cfg)
        try:
            completed, total, phase = next(steps)
        except StopIteration as done:
            self._pareto_job = None
            return {"result": done.value}
        except Exception:
            self._pareto_job = None
            raise
        return dict(completed=completed, total=total, phase=phase)

    def _pareto_steps(self, cfg):
        from pydaq.utils.multiobjective_identification import evaluate_family, pareto_weights
        from .pareto_steps import iter_evaluate_family
        from pydaq.utils.offline_identification import offline_partition
        from pydaq.utils.static_identification import StaticCurve
        from sysidentpy.model_analysis import linearize

        recording = self._recording(cfg)
        ts = recording["ts"]
        record = IdentificationRecord(recording["u"], recording["y"], recording["time"],
                                      0, 0, len(recording["time"]), (ts, "s"), None, offset=recording.get("offset", 0))
        degree = int(cfg.get("degree", 2))
        out_lag = int(cfg.get("out_lag", 2))
        inp_lag = int(cfg.get("inp_lag", 2))
        method = str(cfg.get("method", "ails")).lower()
        static_source = str(cfg.get("static_source", "theoretical")).lower()
        include_gain = bool(cfg.get("include_static_gain", False))

        ao_lo = float(cfg.get("ao_min", 0.5))
        ao_hi = float(cfg.get("ao_max", 4.5))
        live = cfg.get("live_window") is not None
        lag = max(inp_lag, out_lag)
        if live:
            start, split, end = cfg["live_window"]
            if not (0 <= start < split < end <= len(record.time)) or end - split < lag + 2:
                raise ValueError("Waiting for validation samples after the largest lag.")
            if include_gain or cfg.get("refine_index") is not None:
                raise ValueError("Live preview uses two objectives and cannot refine a structure.")
            record = replace(record, start=start, split=split, end=end)
            partition = _LivePartition(slice(start, split), slice(split, end), lag)
        else:
            partition = offline_partition(record, cfg.get("shares", (60, 20, 20)), lag=lag)
        applied = record.command[partition.training.start:partition.validation.stop]
        ao_lo, ao_hi = min(ao_lo, min(applied)), max(ao_hi, max(applied))
        if cfg.get("static_recording"):
            frozen = cfg["static_recording"]
            u_static, y_static = np.asarray(frozen["u"], float), np.asarray(frozen["y"], float)
        elif static_source == "imported":
            if not cfg.get("static_u") or not cfg.get("static_y"):
                raise ValueError("Import a static curve before starting the analysis.")
            u_static = np.asarray(cfg["static_u"], dtype=float).reshape(-1)
            y_static = np.asarray(cfg["static_y"], dtype=float).reshape(-1)
        elif static_source == "sweep":
            sweep = self.run_static_sweep(
                {
                    "input_channel": recording["input_channel"],
                    "output_channel": recording["output_channel"],
                    "u_min": cfg.get("static_low", ao_lo),
                    "u_max": cfg.get("static_high", ao_hi),
                    "points": max(6, int(cfg.get("static_points", 15))),
                    "settle_s": float(cfg.get("settle_s", 0.4)),
                    "ts": ts,
                    "return_sweep": str(cfg.get("branch", "ascending")).lower() == "descending",
                }
            )
            br = "descending" if str(cfg.get("branch", "ascending")).lower() == "descending" and sweep["descending"]["u"] else "ascending"
            u_static = np.asarray(sweep[br]["u"], dtype=float)
            y_static = np.asarray(sweep[br]["y"], dtype=float)
            order_idx = np.argsort(u_static)
            u_static, y_static = u_static[order_idx], y_static[order_idx]
        else:
            u_static = np.linspace(ao_lo, ao_hi, 25)
            coeffs = cfg.get("coefficients")
            if isinstance(coeffs, list) and len(coeffs) > 0:
                y_static = sum(float(c) * (u_static**k) for k, c in enumerate(coeffs))
            else:
                y_static = self.plant.static_curve(u_static, board_family=self.board_family,
                                                  channel=recording["input_channel"])

        curve = StaticCurve(np.column_stack((u_static, y_static)), static_source)
        if include_gain:
            gain = cfg.get("static_gain", (cfg.get("static_recording") or {}).get("gain"))
            if gain is None:
                train, validation = curve.indices()
                gain = np.empty_like(y_static)
                for group in (train, validation):
                    gain[group] = np.gradient(y_static[group], u_static[group])
            curve = StaticCurve(np.column_stack((u_static, y_static, gain)), static_source)

        if include_gain or ("count" in cfg and "weights" not in cfg):
            weights = pareto_weights(int(cfg.get("count", 6)), objectives=3 if include_gain else 2)
        else:
            dynamic = np.asarray(cfg.get("weights", [0., .25, .5, .75, 1.]))
            weights = np.vstack([dynamic, 1-dynamic])
        experiment = self._model(dict(cfg, degree=degree, basis="polynomial", selection_method="frols",
                                      basis_options={}, method_options={}), ts)
        # A different split or model selection must not make the same data independent again.
        key = tuple(hash(values.tobytes()) for values in (record.time, record.command, record.response))
        if live or cfg.get("exploratory") or cfg.get("live_active"):
            self._explored_recordings.add(key)
        exploratory = key in self._explored_recordings
        structure = None
        refine_index = cfg.get("refine_index")
        if refine_index is not None:
            previous = self._last_pareto
            if (method != "ails" or not previous or previous["key"] != key or previous["method"] != "merr"
                    or previous["tested"] or previous["live"]):
                raise ValueError("Select an untested MERR family on the same recording before refining.")
            index = int(refine_index)
            if not 0 <= index < len(previous["result"].points):
                raise ValueError("Select a structure from the current MERR family.")
            weights = previous["weights"]
            structure = previous["result"].points[index].candidate.model
        elif method == "ails" and not live:
            x, y = record.command[partition.training, None], record.response[partition.training, None]
            structure = experiment._estimate_model(x, y)
            # Expand the FROLS structure only if AIC selected no input term.
            while not np.any(structure.final_model >= 2000):
                if structure.n_terms >= len(structure.regressor_code):
                    raise ValueError("No input regressor selected. Check excitation and lags.")
                structure.order_selection = False
                structure.n_terms += 1
                from .projection import fit_selector
                fit_selector(structure, X=x, y=y)
        if live:
            from pydaq.utils.live_pareto import fit_pareto_preview

            setup = SimpleNamespace(curve=curve, method=method, preview_count=weights.shape[1])
            if method == "ails":
                from .release_ails import fit_release_ails_preview

                fit_pareto_preview = fit_release_ails_preview
            result = fit_pareto_preview(experiment, record, experiment._comparison_settings(None), setup).result
        elif cfg.get("cooperative"):
            result = yield from iter_evaluate_family(experiment, record, partition.training, partition.validation_score,
                                                     curve, method, weights, structure=structure)
        elif method == "ails":
            from .release_ails import evaluate_release_ails

            result = evaluate_release_ails(experiment, record, partition.training, partition.validation_score,
                                          curve, method, weights, structure=structure)
        else:
            result = evaluate_family(experiment, record, partition.training, partition.validation_score,
                                     curve, method, weights, structure=structure)
        if cfg.get("cooperative"):
            yield 1, 1, "Publishing validated family"
        points = []
        for point in result.points:
            candidate = point.candidate
            eqs = []
            for i in (0, len(u_static)//2, len(u_static)-1):
                voltage, equilibrium = float(u_static[i]), float(point.static_prediction[i])
                local = linearize(candidate.model, equilibrium=equilibrium, input_value=voltage)
                poles = np.roots(np.r_[1., -local.output_coefficients.reshape(-1)])
                eqs.append(dict(u=voltage, y=equilibrium, stability=point.equilibrium_stability[i],
                                spectral_radius=float(max(abs(poles), default=0.))))
            w = candidate.weights
            entry = dict(method=candidate.method, w_dyn=w[0] if w else 1., w_stat=w[1] if w else 0.,
                         dynamic_rrse=point.objectives[0], static_rmse=point.objectives[1],
                         static_pred=point.static_prediction.tolist(), n_terms=int(candidate.model.n_terms),
                         prediction=point.dynamic_prediction.tolist(),
                         equilibria=eqs, equivalent_weights=point.equivalent_weights)
            if include_gain:
                entry.update(w_gain=w[2] if w else 0., gain_rmse=point.objectives[2])
            points.append(entry)
        tested = key in self._tested_recordings
        self._last_pareto = dict(record=record, partition=partition, result=result, tested=tested, key=key,
                                 method=method, weights=weights,
                                 degree=degree, inp_lag=inp_lag, out_lag=out_lag, ts=ts,
                                 live=live or bool(cfg.get("live_active")), exploratory=exploratory)
        publication = None
        if live:
            self._publication_number += 1
            publication = self._publication_number
            self._live_publications[publication] = self._last_pareto
            if len(self._live_publications) > 2:
                del self._live_publications[min(self._live_publications)]
        from importlib.metadata import version
        from pydaq.utils.multiobjective_identification import pareto_settings

        provenance = cfg.get("static_recording") or {}
        samples = np.column_stack((u_static, y_static, provenance["gain"])) if "gain" in provenance else curve.samples
        regions = ("training", "validation", "validation_score") + (() if live else ("test", "test_score"))
        report = dict(schema="pydaq-pareto-v1", sysidentpy=version("sysidentpy"),
                      exploratory=exploratory, static_source=provenance.get("source", curve.source),
                      static_description=provenance.get("description", curve.description), static_points=samples.tolist(),
                      validation_static=result.static_indices.tolist(), method=method,
                      settings=pareto_settings(experiment._comparison_settings(None), method),
                      partitions={k:[record.offset + region.start, record.offset + region.stop]
                                  for k in regions for region in (getattr(partition, k),)},
                      front=list(result.front), extremes=result.extremes, rejected=result.rejected,
                      tested_index=None, test_rrse=None, models=[
                          dict(method=p.candidate.method, weights=p.equivalent_weights, costs=p.objectives,
                               training_costs=p.training_costs, static_training_mae=p.static_training_mae,
                               equilibrium_stability=p.equilibrium_stability, terms=p.candidate.model.final_model.tolist(),
                               coefficients=p.candidate.model.theta.ravel().tolist()) for p in result.points])
        static_output = dict(u=u_static.tolist(), y=y_static.tolist())
        if "gain" in provenance:
            static_output["gain"] = provenance["gain"]
        elif include_gain:
            static_output["gain"] = list(gain)
        if "theory_check" in provenance:
            # Independent points validate the polynomial. Never append them to fitting data.
            report["theory_check"] = static_output["theory_check"] = provenance["theory_check"]
        for field in ("source", "description"):
            if field in provenance:
                static_output[field] = provenance[field]
        return dict(method=method, publication=publication, recording=recording, report=report, test_start=None if live else partition.test.start, counts=list(partition.counts), weights=weights.T.tolist(),
                    suggestion=result.suggestion, tested=tested, refined_from=refine_index,
                    validation_time=record.time[partition.validation_score].tolist(),
                    validation_y=record.response[partition.validation_score].tolist(),
                    static_source=static_source, include_static_gain=include_gain,
                    points=points, front_indices=result.front, rejected=result.rejected,
                    extremes=dict(dynamic_best=result.extremes["dynamic"], static_best=result.extremes["static"]),
                    static_curve=static_output,
                    equilibria=points[result.suggestion]["equilibria"])

    def pareto_inspect(self, cfg):
        run = self._last_pareto
        if not run:
            raise ValueError("Run a Pareto analysis before inspecting a model.")
        if "publication" in cfg:
            run = self._live_publications.get(cfg["publication"])
            if run is None:
                raise ValueError("That live Pareto publication is no longer available.")
        index = int(cfg["index"])
        if not 0 <= index < len(run["result"].points):
            raise ValueError("Select a model from the published Pareto family.")
        point = run["result"].points[index]
        record = run["record"]
        from sysidentpy.model_structure_selection import MERR

        part = run["partition"]
        interval = part.validation_score
        view_record = replace(record, start=part.training.start, split=part.validation.start,
                              end=part.validation.stop, validation_warmup=part.lag)
        model = point.candidate.model
        structure = "merr" if isinstance(model, MERR) else "frols"
        fit = IdentificationFit(model, point.dynamic_prediction.reshape(-1, 1), point.objectives[0],
                                structure, point.candidate.method)
        view_model = self._model(dict(degree=run["degree"], information_criterion=model.info_criteria), run["ts"])
        return self._validation_result(
            point.candidate.model, point.objectives[0], record.time[interval], record.command[interval],
            record.response[interval], point.dynamic_prediction, run["ts"], point.candidate.method,
            model.info_criteria, "polynomial", run["degree"], run["out_lag"], run["inp_lag"],
            view_model._identification_result(view_record, fit))

    def pareto_test(self, cfg):
        from pydaq.utils.multiobjective_identification import score_selected_model
        run = self._last_pareto
        if not run or run["tested"]:
            raise ValueError("Reserved test already opened or no active Pareto analysis.")
        if run["live"]:
            raise ValueError("Finish live acquisition before opening the reserved test.")
        if run["exploratory"]:
            raise ValueError("Exploratory recordings have no independent reserved test.")
        index = int(cfg["index"])
        if not 0 <= index < len(run["result"].points):
            raise ValueError("Select a model from the current Pareto family.")
        point = run["result"].points[index]
        run["tested"] = True
        self._tested_recordings.add(run["key"])
        score, prediction = score_selected_model(run["record"], run["partition"].test_score, point)
        interval = run["partition"].test_score
        return dict(reserved_rrse=score, prediction=prediction.tolist(),
                    measured=run["record"].response[interval].tolist(), time=run["record"].time[interval].tolist(),
                    syspy_b64=self._serialize_model(point.candidate.model))

    def _input(self, cfg):
        return [cfg.get("input_channel") or ("A0" if self.board_family == "arduino" else "ai0")]

    def pid_live_start(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Initialize a stateful live PID control session for interactive streaming & online retuning."""
        from pydaq.pid_control import PIDControl

        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        if not math.isfinite(ts) or ts <= 0:
            raise ValueError("Sample period must be greater than 0 s.")
        self.plant.reset()
        unit = cfg.get("unit", "Voltage (V)")
        gain, offset = 1., 0.
        calibrated = "calibration_equation_uv" in cfg or "calibration_equation_vu" in cfg
        if unit != "Voltage (V)" and not calibrated:
            primary = "A0" if self.board_family == "arduino" else "ai0"
            if self.board.wiring and cfg.get("mode") != "simulation":
                primary = self.board.wiring["primary"].split("/")[-1]
            if self._input(cfg)[0].split("/")[-1] != primary:
                raise ValueError("Physical calibration requires the primary sensor channel.")
            if unit == "Temperature (C)" and self.plant_id == "thermal_rig":
                gain, offset = 20., 25.
            elif unit == "Speed (rpm)" and self.plant_id == "dc_motor":
                gain = 60 / (2 * math.pi * .045)
            else:
                raise ValueError("Choose the unit matching the plant sensor.")
        controller = PIDControl(0, 0, 0, unit=unit,
                                calibration_equation_uv=cfg.get("calibration_equation_uv"),
                                calibration_equation_vu=cfg.get("calibration_equation_vu"))
        use_equation = cfg.get("mode") == "simulation" and ("numerator" in cfg or "denominator" in cfg)
        mode = str(cfg.get("mode", "hardware"))
        # The released NI PID task explicitly asks for 0–5 V, even on bipolar devices.
        limits = (0., 5.) if mode == "hardware" else (self.board.ao_min, self.board.ao_max)
        if use_equation:
            controller.numerator = cfg.get("numerator") or "1"
            controller.denominator = cfg.get("denominator") or "s+0.2"
            controller.simulate_system()
        self._live_pid = {
            "controller": controller,
            "use_equation": use_equation,
            "gain": gain,
            "offset": offset,
            "mode": mode,
            "limits": limits,
            "ts": ts,
            "setpoint": float(cfg.get("setpoint", 2.5)),
            "type": str(cfg.get("type", "PID")).upper(),
            "kp": float(cfg.get("kp", 2.0)),
            "ki": float(cfg.get("ki", 1.5)),
            "kd": float(cfg.get("kd", 0.05)),
            "disturbance": float(cfg.get("disturbance", 0.0)),
            "y_curr": 0.0,
            "input_channel": cfg.get("input_channel"),
            "output_channel": cfg.get("output_channel"),
            "k": 0,
            "time": [],
            "setpoints": [],
            "outputs": [],
            "errors": [],
            "controls": [],
            "saturated": [],
            "pending_updates": {},
        }
        return {"ok": True, "ts": self._live_pid["ts"],
                "minimum": limits[0], "maximum": limits[1]}

    def pid_live_update(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Apply live parameter changes with bumpless integral transfer."""
        st = self._live_pid
        if st is None:
            raise RuntimeError("No active live PID session. Call pid_live_start first.")
        if "apply_at_cycle" in cfg:
            requested = cfg["apply_at_cycle"]
            if type(requested) is not int or requested < 0:
                raise ValueError("Choose a nonnegative whole PID cycle.")
            cycle = max(st["k"], requested)
            patch = {name: float(cfg[name]) for name in ("setpoint", "kp", "ki", "kd", "disturbance") if name in cfg}
            if not all(np.isfinite(tuple(patch.values()))):
                raise ValueError("PID updates require finite numeric values.")
            if "type" in cfg:
                patch["type"] = str(cfg["type"]).upper()
            st["pending_updates"].setdefault(cycle, {}).update(patch)
            return {"ok": True, "applies_at": cycle}
        return self._apply_pid_parameters(st, cfg)

    @staticmethod
    def _apply_pid_parameters(st, cfg):
        if "setpoint" in cfg:
            st["setpoint"] = float(cfg["setpoint"])
        if "type" in cfg:
            st["type"] = str(cfg["type"]).upper()
        if "kp" in cfg:
            st["kp"] = float(cfg["kp"])
        if "ki" in cfg:
            new_ki = float(cfg["ki"])
            old_ki = float(st["ki"])
            if new_ki > 1e-9:
                st["controller"].integral *= old_ki / new_ki
            st["ki"] = new_ki
        if "kd" in cfg:
            st["kd"] = float(cfg["kd"])
        if "disturbance" in cfg:
            st["disturbance"] = float(cfg["disturbance"])
        return {
            "ok": True,
            "setpoint": st["setpoint"],
            "type": st["type"],
            "kp": st["kp"],
            "ki": st["ki"],
            "kd": st["kd"],
            "disturbance": st["disturbance"],
        }

    def pid_live_step(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Advance the live PID session by `steps` cycles and return new samples by default."""
        st = self._live_pid
        if st is None:
            raise RuntimeError("No active live PID session. Call pid_live_start first.")
        steps = max(1, min(500, int(cfg.get("steps", 8))))
        ts = float(st["ts"])
        u_lo, u_hi = st["limits"]
        task_options = {"output_limits": st["limits"]} if isinstance(self.board, VirtualNidaqBoard) else {}
        ch_ai = self._input(st)
        start = st["k"] if cfg.get("delta", True) else 0

        for _ in range(steps):
            k = int(st["k"])
            patch = st["pending_updates"].pop(k, None)
            if patch is not None:
                self._apply_pid_parameters(st, patch)
            t_now = k * ts
            sp = float(st["setpoint"])
            ctype = str(st["type"])
            kp, ki, kd = float(st["kp"]), float(st["ki"]), float(st["kd"])
            controller = st["controller"]
            controller.period, controller.setpoint = ts, sp
            controller.Kp = kp
            controller.Ki = ki if "I" in ctype else 0.
            controller.Kd = kd if "D" in ctype else 0.
            dist = float(st["disturbance"])
            if st["use_equation"]:
                # The released simulation carries its own preceding measurement and
                # applies disturbance before calibration, with no hardware clipping.
                controller.disturbe = dist
                feedback, err, _, applied_u = controller.update_simulated_system()
                y_curr = controller.feedback_value
                saturated = False
            else:
                feedback = controller.calibrationuv(st["offset"] + st["gain"] * st["y_curr"])
                raw_u, err = controller.update(feedback)
                raw_u = controller.calibrationvu(raw_u)
                controller.control = raw_u
                controller._clamp_control_with_anti_windup(u_lo, u_hi)
                if not controller.Ki:
                    controller.integral = 0.
                applied_u = controller.control
                saturated = abs(raw_u - applied_u) > 1e-9

            if not st["use_equation"] and st["mode"] == "simulation":
                res_raw = self.plant.step(applied_u, ts, disturbance=dist, board_family=self.board_family)
                y_curr = float(res_raw["ch1" if ch_ai[0].split("/")[-1] in ("A1", "ai1") else "ch0"])
            elif st["mode"] != "simulation":
                res = self.board.step_plant(self.plant, applied_u, ts, channels=ch_ai,
                                            output_channel=st["output_channel"], disturbance=dist,
                                            rng=self.rng, **task_options)
                y_curr = float(res["ai"][0])
                applied_u = float(res["ao"])

            st["outputs"].append(feedback)
            st["y_curr"] = y_curr
            st["k"] = k + 1
            st["time"].append(t_now)
            st["setpoints"].append(sp)
            st["errors"].append(err)
            st["controls"].append(applied_u)
            st["saturated"].append(bool(saturated))

        result = {
            "time": st["time"][start:], "setpoint": st["setpoints"][start:],
            "output": st["outputs"][start:], "error": st["errors"][start:],
            "control": st["controls"][start:], "saturated": st["saturated"][start:],
            "saturated_now": st["saturated"][-1], "cycles": st["k"],
        }
        if not cfg.get("delta", True):
            result["artifacts"] = self.pid_export({})
        return result

    def pid_export(self, cfg):
        st = self._live_pid
        if st is None:
            raise RuntimeError("No active live PID session.")
        if cfg.get("desktop"):
            from pydaq.utils.base import build_timing_summary

            artifacts = _released_recordings({
                "time.dat": st["time"], "measurement.dat": st["outputs"],
                "tracking_error.dat": st["errors"], "setpoint.dat": st["setpoints"],
                "control_action.dat": st["controls"],
            })
            error = cfg.get("error")
            extra = {"complete": False, "valid": False, "error": str(error)} if error else None
            timing = build_timing_summary(st["time"], st["ts"], source="simulation", extra=extra)
            artifacts["timing.json"] = json.dumps(timing)
        else:
            artifacts = {f"{name}.dat": _format_dat_rows(st[key]) for name, key in (
                ("time", "time"), ("output", "outputs"), ("error", "errors"),
                ("setpoint", "setpoints"), ("controls", "controls"))}
        self.artifacts.update(artifacts)
        return artifacts

    def run_pid_control(self, cfg: dict[str, Any]) -> dict[str, Any]:
        ts = self.pid_live_start(cfg)["ts"]
        n = max(10, int(round(float(cfg.get("session_duration", 4.0)) / ts)))
        dist_at = cfg.get("disturbance_at_s")
        update = cfg.get("ki_update_at_s")
        for k in range(n):
            if update is not None and cfg.get("ki_new") is not None and k == round(update / ts):
                self.pid_live_update({"ki": cfg["ki_new"]})
            if dist_at is not None:
                self.pid_live_update({"disturbance": cfg.get("disturbance_amp", 0.) if dist_at <= k*ts < dist_at + .3 else 0.})
            result = self.pid_live_step({"steps": 1, "delta": k < n-1})
        return result

    def lqr_example(self, cfg):
        from .lqr_examples import example_matrices

        return example_matrices(cfg["plant"], self.board_family, float(cfg["ts"]))

    def design_lqr(self, cfg: dict[str, Any]) -> dict[str, Any]:
        from scipy.linalg import solve_discrete_are

        a = np.asarray(cfg["A"], dtype=float)
        b = np.asarray(cfg["B"], dtype=float)
        q = np.asarray(cfg["Q"], dtype=float)
        r = np.asarray(cfg["R"], dtype=float)
        if b.ndim != 2:
            raise ValueError("Invalid B dimensions.")
        n, m = b.shape
        c = np.asarray(cfg.get("C", np.eye(n)), dtype=float)
        d = np.asarray(cfg.get("D", np.zeros((len(c), m))), dtype=float)
        if (not n or not m or a.shape != (n, n) or q.shape != (n, n) or r.shape != (m, m)
                or c.ndim != 2 or not len(c) or c.shape[1] != n or d.shape != (len(c), m)):
            raise ValueError("Incompatible matrix dimensions.")
        if not all(np.isfinite(matrix).all() for matrix in (a, b, c, d, q, r)):
            raise ValueError("All matrix cells must be finite.")
        for key, matrix in (("Q", q), ("R", r)):
            if not np.allclose(matrix, matrix.T):
                raise ValueError(f"{key} must be symmetric.")
        if np.linalg.eigvalsh(q).min() < -1e-12:
            raise ValueError("Q must be positive semidefinite.")
        if np.linalg.eigvalsh(r).min() <= 1e-12:
            raise ValueError("R must be positive definite.")
        p = solve_discrete_are(a, b, q, r)
        k_gain = np.linalg.solve(b.T @ p @ b + r, b.T @ p @ a)
        cl = a - b @ k_gain
        poles = np.linalg.eigvals(cl)
        return {
            "K": k_gain.tolist(),
            "poles": [{"re": float(z.real), "im": float(z.imag), "mag": float(abs(z))} for z in poles],
            "stable": bool(np.all(np.abs(poles) < 1.0)),
        }

    def _lqr_plan(self, cfg):
        from scipy.linalg import solve_discrete_are

        design = self.design_lqr(cfg)
        a = np.asarray(cfg["A"], dtype=float)
        b = np.asarray(cfg["B"], dtype=float)
        c = np.asarray(cfg["C"], dtype=float)
        d_mat = np.asarray(cfg.get("D", np.zeros((c.shape[0], b.shape[1]))), dtype=float)
        k_gain = np.asarray(design["K"], dtype=float)
        mode = str(cfg.get("mode", "hardware")).lower()
        ts = float(cfg.get("ts", 0.05))
        nx, nu = b.shape
        route = None
        if mode == "hardware":
            if "input_channels" in cfg or "output_channels" in cfg:
                ai, ao = self._clocked_io_channels(cfg, "lqr")
                if len(ao) != nu:
                    raise ValueError("Selected output channel count must match the columns of Matrix B.")
                if len(ai) > 1 or len(ao) > 1:
                    if len(ai) != nx:
                        raise ValueError("Selected input channel count must match the rows of Matrix A.")
                    if self.board_family == "arduino":
                        self.board.validate_period(ts, len(ai))
                    index = actuator_index(self.board, ao)
                    route = dict(input_channels=ai, output_channels=ao, plant_actuator_output=ao[index] if index is not None else None)
            elif nu != 1:
                raise ValueError("Without explicit channel routing, the virtual plant has one actuator. Select matching output channels, or use Simulation.")
            if route is None:
                # Preserve the single-sensor virtual bench observer used by the plant presets.
                c, d_mat = c[:1], d_mat[:1]
        from pydaq.utils.timing import sample_count
        count = sample_count(float(cfg.get("session_duration", 4.)), ts)
        if cfg.get("x_ref") is not None:
            x_ref, u_eq = (np.atleast_2d(np.asarray(values, float)) for values in
                           (cfg["x_ref"], cfg.get("u_eq", np.zeros(nu))))
            if (x_ref.shape[1] != nx or u_eq.shape[1] != nu or not len(x_ref) or not len(u_eq)
                    or not np.isfinite(x_ref).all() or not np.isfinite(u_eq).all()):
                raise ValueError("Reference columns must match state and input dimensions.")
            trajectory_steps = max(len(x_ref), len(u_eq))
            if trajectory_steps > 1:
                count = sample_count(trajectory_steps * ts, ts)
            x_ref = x_ref[np.minimum(np.arange(count), len(x_ref)-1)]
            u_eq = u_eq[np.minimum(np.arange(count), len(u_eq)-1)]
            feedforward = x_ref @ k_gain.T + u_eq
            ref = (x_ref @ c.T + u_eq @ d_mat.T)[:, 0]
        else:
            ref = np.asarray(cfg.get("reference", np.full(count, 2.)), float).reshape(-1)
            steady = np.linalg.solve(np.eye(nx) - a + b @ k_gain, b)
            dc_gain = (c - d_mat @ k_gain) @ steady + d_mat
            if np.linalg.norm(dc_gain) < 1e-8:
                raise ValueError("Zero closed-loop DC gain prevents reference tracking.")
            feedforward = ref[:, None] @ np.linalg.pinv(dc_gain[:1]).T
            x_ref = feedforward @ steady.T
            u_eq = feedforward - x_ref @ k_gain.T

        observer = None
        if mode == "hardware" and route is None:
            try:
                p_obs = solve_discrete_are(a.T, c.T, np.eye(nx), np.eye(1) * .05)
                observer = (a @ p_obs @ c.T) @ np.linalg.inv(c @ p_obs @ c.T + np.eye(1)*.05)
            except np.linalg.LinAlgError as exc:
                raise ValueError("Cannot design a stable state observer.") from exc
        output_mode = cfg.get("output_mode", "arduino_pwm" if self.board_family == "arduino" else "free")
        return dict(a=a,b=b,c=c,d=d_mat,k=k_gain,design=design,observer=observer,nx=nx,ts=ts,mode=mode,
                    ref=ref,feedforward=feedforward,x_ref=x_ref,u_eq=u_eq,output_mode=output_mode,route=route)

    def run_lqr_control(self, cfg: dict[str, Any]) -> dict[str, Any]:
        from .lqr_clock import LqrClock

        session = LqrClock(self,cfg,0,self._lqr_plan(cfg))
        session.advance(len(session.plan["ref"]))
        return session.result()

    def lqr_start(self, cfg):
        from .lqr_clock import LqrClock

        self._lqr_number += 1
        self._lqr_session = LqrClock(self,cfg,self._lqr_number,self._lqr_plan(cfg))
        return self._lqr_session.header()

    def _active_lqr(self, cfg):
        if self._lqr_session is None or self._lqr_session.token != cfg.get("session"):
            raise ValueError("No matching active LQR session.")
        return self._lqr_session

    def lqr_next(self, cfg):
        session = self._active_lqr(cfg)
        count = int(cfg.get("count", 1))
        if count < 1:
            raise ValueError("Select a positive number of control cycles.")
        frame = session.advance(count)
        if frame["done"]:
            frame["result"] = self.lqr_stop(cfg)
        return frame

    def lqr_stop(self, cfg):
        session = self._active_lqr(cfg)
        self._lqr_session = None
        return session.result(cfg.get("error"))

    def lqr_export(self, cfg):
        from pydaq.utils.base import build_timing_summary

        if self._lqr_recording is None:
            raise RuntimeError("Run LQR control before exporting.")
        ts, data, expected, error = self._lqr_recording
        total = len(data["time"])
        shown = int(cfg.get("shown", total))
        if not 1 <= shown <= total:
            raise ValueError("Invalid LQR sample count.")
        time = data["time"][:shown].tolist()
        route = data.get("routing")
        if cfg.get("desktop"):
            native = {"time.dat": time}
            if route:
                native["control_time.dat"] = time
            for name, prefix in (("states", "x"), ("error", "e"), ("control", "u"), ("output", "y")):
                columns = np.asarray(data[name][:shown], dtype=float).T
                native[name + ".dat"] = {f"{prefix}{count}": column.tolist()
                                         for count, column in enumerate(columns, start=1)}
            files = _released_recordings(native)
            # Keep the separately importable virtual-lab reference trajectories.
            for key in ("x_ref", "u_eq"):
                files[key + ".dat"] = _format_dat_rows(data[key][:shown])
        else:
            files = {name + ".dat": _format_dat_rows(rows[:shown]) for name, rows in data.items() if name!="routing"}
        extra = dict(route or {})
        if error:
            extra.update(error=str(error), complete=False, valid=False)
        timing = build_timing_summary(time, ts, source="simulation", expected=expected, extra=extra)
        files["timing.json"] = json.dumps(timing)
        return files

    @staticmethod
    def _parse_ddc_beta(raw_beta: Any) -> list[tuple[list[float], list[float]]]:
        from pydaq.data_driven_control import create_default_ncbt_basis

        if isinstance(raw_beta, list) and len(raw_beta) > 0:
            return [([float(x) for x in pair[0]], [float(x) for x in pair[1]]) for pair in raw_beta]
        return create_default_ncbt_basis(2)

    def read_ddc_recording(self, cfg):
        """Decode a selected native NCbT recording without a desktop filesystem."""
        from .ncbt_files import _recording_columns, load_vector_file

        name = Path(str(cfg["name"])).name
        key = cfg["key"]
        if not name.lower().endswith(".dat") or key not in ("u", "y", "r", "t"):
            raise ValueError("Select a valid NCbT .dat input.")
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / name
            source.write_text(str(cfg["text"]).lstrip("\ufeff"), encoding="utf-8")
            combined = key == "u" and name.lower() in ("prbs.dat", "excitation.dat") and _recording_columns(source)
            keys = ("u", "y", "t") if combined else (key,)
            return {column: load_vector_file(str(source), column).tolist() for column in keys}

    def estimate_ddc_from_data(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Estimate NCbT controller parameters rho from recorded open-loop (u, y) or closed-loop (u, y, r) data."""
        from pydaq.data_driven_control import DataDrivenControl

        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        u_arr = np.asarray(cfg["u"], dtype=float).reshape(-1)
        y_arr = np.asarray(cfg["y"], dtype=float).reshape(-1)
        if len(u_arr) != len(y_arr) or len(u_arr) < 10:
            raise ValueError("u and y must have identical length with at least 10 samples.")
        t_arr = np.asarray(cfg.get("t", np.arange(len(u_arr), dtype=float) * ts), dtype=float).reshape(-1)
        if len(t_arr) != len(u_arr):
            raise ValueError("t must have the same length as u and y.")

        beta = self._parse_ddc_beta(cfg.get("beta"))
        delay_l = max(1, int(cfg.get("l", 10)))
        num_m = np.asarray(cfg.get("num_m", [0.0, 0.0, 0.10]), dtype=float).reshape(-1)
        den_m = np.asarray(cfg.get("den_m", [1.0, -0.90]), dtype=float).reshape(-1)
        if len(num_m) < len(den_m):
            num_m = np.pad(num_m, (len(den_m) - len(num_m), 0))

        raw_r = cfg.get("r")
        if raw_r is not None and len(raw_r) > 0:
            r_arr = np.asarray(raw_r, dtype=float).reshape(-1)
            if len(r_arr) != len(u_arr):
                raise ValueError("r must have the same length as u and y.")
        validate_ddc_samples(t_arr, u_arr, y_arr, len(u_arr), ts, delay_l, len(beta))
        ddc = DataDrivenControl(period=ts, setpoint=float(cfg.get("setpoint", 2.5)))
        if raw_r is not None and len(raw_r) > 0:
            rho_arr = ddc.tune_ncbt_closed_loop(u_arr, y_arr, r_arr, num_m, den_m, Ts=ts, t=t_arr, l=delay_l, beta=beta)
            est_mode = "closed_loop"
        else:
            rho_arr = ddc.tune_ncbt_open_loop(u_arr, y_arr, num_m, den_m, Ts=ts, t=t_arr, l=delay_l, beta=beta)
            est_mode = "open_loop"

        tf_num, tf_den = ddc.get_controller_transfer_function()
        return {
            "mode": est_mode,
            "samples": int(len(u_arr)),
            "rho": [float(x) for x in rho_arr],
            "tf_num": [float(x) for x in tf_num],
            "tf_den": [float(x) for x in tf_den],
        }

    def run_ddc_ncbt(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return next(self._ddc_cycle(cfg, 0))

    def ddc_start(self, cfg):
        if self._ddc is not None:
            self._ddc.close()
        self._ddc = self._ddc_frame = None
        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        if not np.isfinite(ts) or ts <= 0:
            raise ValueError("Select a positive sampling period.")
        self._ddc_number += 1
        self._ddc_config = dict(cfg)
        self._ddc = self._ddc_cycle(self._ddc_config, max(1, round(.1 / ts)))
        return self.ddc_next({"session": self._ddc_number})

    def _active_ddc(self, cfg):
        if self._ddc is None or (self._ddc_config.get("clocked") and cfg.get("session") != self._ddc_number):
            raise ValueError("No active NCbT experiment for this session.")
        return self._ddc

    def ddc_stop(self, cfg):
        """Release the virtual experiment while retaining its last exportable frame."""
        if self._ddc is not None:
            self._active_ddc(cfg).close()
            self._ddc = None
        frame = self._ddc_frame
        if cfg.get("include_frame") and frame and "collect" in frame:
            token = frame.get("session")
            if token is None or cfg.get("session") == token:
                return dict(stopped=True, frame=frame)
        return {"stopped": True}

    def ddc_next(self, cfg):
        active = self._active_ddc(cfg)
        count = int(cfg.get("count", 1))
        if count < 1:
            raise ValueError("Select a positive number of NCbT cycles.")
        self._ddc_config["_confirmed_cycles"] = min(256,count)
        if "setpoint" in cfg:
            value = float(cfg["setpoint"])
            if not np.isfinite(value):
                raise ValueError("Setpoint must be finite.")
            self._ddc_config["setpoint"] = value
        try:
            self._ddc_frame = next(active)
        except Exception as error:
            self._ddc = None
            frame = self._ddc_frame
            if frame and "collect" in frame:
                phase = "control" if "control" in frame or frame["phase"] == "estimate" else "collection"
                frame["failure"] = (phase, str(error))
            raise
        if self._ddc_config.get("clocked"):
            self._ddc_frame["session"] = self._ddc_number
        if self._ddc_frame["phase"] == "done":
            active.close()
            self._ddc = None
        return self._ddc_frame

    def ddc_export(self, cfg):
        """Export the displayed prefix, even if another chunk was already computed."""
        from pydaq.utils.base import build_timing_summary

        frame = self._ddc_frame
        if not frame or "collect" not in frame:
            raise RuntimeError("No NCbT samples available.")
        if "session" in cfg and frame.get("session") != cfg["session"]:
            raise ValueError("No matching NCbT recording for this session.")
        ts, metadata, requested, beta, planned, selection = self._ddc_settings
        collect, control = frame["collect"], frame.get("control", {})
        n, m = int(cfg["collection"]), int(cfg["control"])
        if not 0 < n <= len(collect["time"]) or not 0 <= m <= len(control.get("time", [])):
            raise ValueError("Invalid NCbT sample count.")
        if m and n != len(collect["time"]):
            raise ValueError("Control requires the complete collection.")
        info = dict(metadata, recorded_samples=n)
        data = dict(collection_time=collect["time"][:n], requested_prbs=requested[:n],
                    collection_input=collect["u"][:n], collection_output=collect["y"][:n])
        if m:
            data.update(control_time=control["time"][:m], reference=control["setpoint"][:m],
                        measurement=control["measured"][:m], control_action=control["applied"][:m],
                        raw_control=control["raw"][:m])

        def clock(times, expected, replay=False):
            summary = build_timing_summary(times, ts, source="recording" if replay else "simulation",
                                           expected=expected)
            # A virtual hold begins at the scan boundary. Imported scans have no actuator clock.
            if not replay:
                summary["write_time_s"] = times
            return summary

        timing = dict(source="simulation", sample_period_s=ts,
                      collection=clock(data["collection_time"], info["planned_samples"],
                                       info["kind"] in ("recorded", "last_step")),
                      control=clock(data.get("control_time", []), planned))
        if frame.get("failure"):
            phase, error = frame["failure"]
            timing[phase].update(error=error, complete=False, valid=False)
        record = dict(data=data, timing=timing, rho=frame.get("rho") if m else None, beta=beta)
        if selection:
            params = info["parameters"]
            record["prbs_design"] = prbs_record(selection.plan, seed=params["seed"], low=params["low"],
                                                high=params["high"], acquired=n, expected=info["planned_samples"],
                                                selection=selection)
        if info["kind"] == "prbs":
            timing["excitation"] = info
        else:
            record["excitation"] = info
        with tempfile.TemporaryDirectory() as directory:
            write_ddc_recording(Path(directory), record, None)
            files = {path.name: path.read_text() for path in Path(directory).iterdir()}
        self.artifacts.update(files)
        return files

    def _ddc_cycle(self, cfg, chunk):
        from pydaq.data_driven_control import DataDrivenControl
        from pydaq.utils.timing import sample_count

        ts = float(cfg.get("ts", self.plant.metadata()["default_ts"]))
        collect_dur = float(cfg.get("collect_duration", 12.0))
        control_dur = float(cfg.get("control_duration", 6.0))
        sp = float(cfg.get("setpoint", 2.5))
        lower = float(cfg.get("u_min", self.board.ao_min))
        upper = float(cfg.get("u_max", self.board.ao_max))
        if not self.board.ao_min <= lower < upper <= self.board.ao_max:
            raise ValueError("Select ordered control limits within the board output range.")
        if not lower <= 0 <= upper:
            raise ValueError("Control limits must include the fixed safe output of 0 V.")
        beta = self._parse_ddc_beta(cfg.get("beta"))
        delay_l = int(cfg.get("l", 12))
        num_m = np.asarray(cfg.get("num_m", [0.0, 0.0, 0.10]), dtype=float).reshape(-1)
        den_m = np.asarray(cfg.get("den_m", [1.0, -0.90]), dtype=float).reshape(-1)
        if len(num_m) < len(den_m):
            num_m = np.pad(num_m, (len(den_m) - len(num_m), 0))

        clocked = chunk and cfg.get("clocked")
        self._ddc_frame = None
        n_ctl = sample_count(control_dur, ts)
        source = str(cfg.get("excitation_source", "prbs"))
        metadata = {}
        if source == "last_step" and self.last_step is None:
            raise ValueError("Run a Step Response on this bench before reusing it.")
        if source == "last_step":
            t_col = np.asarray(self.last_step["time"], dtype=float)
            if self.last_step["stimulus_kind"] != "step" or len(t_col) < 2 or not np.isclose(t_col[1]-t_col[0], ts):
                raise ValueError("Use a Step Response with the same sampling period.")
            u_col = np.asarray(self.last_step["input"], dtype=float)
            y_col = np.asarray(self.last_step["output"], dtype=float)
            if self.last_step.get("step_route", {}).get("family") == "arduino":
                # The Arduino record pairs u[k] with the next ADC read y[k+1].
                # NCbT, like identification, needs y[k] and the hold starting at k.
                t_col, u_col, y_col = t_col[:-1], u_col[1:], y_col[:-1]
        elif source == "recorded":
            if cfg.get("u") is None or cfg.get("y") is None:
                raise ValueError("Upload both input and output vectors.")
            u_col = np.asarray(cfg["u"], dtype=float)
            y_col = np.asarray(cfg["y"], dtype=float)
            t_col = np.asarray(cfg.get("time", np.arange(len(u_col)) * ts), dtype=float)
        else:
            samples = sample_count(collect_dur, ts)
            settings = dict(cfg, waveform=source, prbs_bits=cfg.get("prbs_bits", 7))
            if source == "auto_prbs":
                confirmed = cfg.get("confirmed_prbs")
                if confirmed:
                    plan = dict(confirmed, prbs_bits=confirmed["bits"], var_tb=confirmed["hold"])
                else:
                    plan = self.design_auto_prbs(dict(cfg, time_available=collect_dur, ao_max=cfg.get("ao_max", 4.),
                                                      min_period_samples=2 * delay_l + len(beta)))
                    samples = plan["total_samples"]
                settings.update(waveform="prbs", prbs_bits=plan["prbs_bits"], var_tb=plan["var_tb"])
            if "source_params" in cfg:
                parameters = cfg["source_params"]
                wave = self._cycle_waveform(source, ts, collect_dur, parameters, (lower, upper), cfg.get("mode"))
                u_req, samples = wave.values, len(wave.values)
                metadata.update(excitation_metadata(source, parameters, ts, wave, samples))
            else:
                _, u_req = _build_excitation_array(settings, ts, samples, metadata=metadata)
            sample, _ = self._sample_target(cfg, ts)
            t_col = np.arange(samples)*ts
            u_col, y_col = np.empty(samples), np.empty(samples)
            selection = None
            if source == "auto_prbs":
                design = PRBSDesign(plan["prbs_bits"], plan["var_tb"], ts, plan["periods"])
                selection = PRBSSelection(design, plan["tau_s"], plan["settling_s"], plan["source"])
            self._ddc_settings = ts, metadata, u_req, beta, n_ctl, selection
            if clocked:
                yield dict(phase="collection_ready",total=samples,period=ts)
            pending = 0
            for k, value in enumerate(u_req):
                u_col[k], y_col[k] = sample(float(np.clip(value, lower, upper)))
                pending += 1
                if chunk and (pending >= cfg["_confirmed_cycles"] if clocked else (k+1) % chunk == 0):
                    pending = 0
                    yield dict(phase="collect", collect=dict(time=t_col[:k+1].tolist(),
                               u=u_col[:k+1].tolist(), y=y_col[:k+1].tolist()))

        validate_ddc_samples(t_col, u_col, y_col, len(u_col), ts, delay_l, len(beta))
        if not metadata:
            u_req = u_col
            metadata = excitation_metadata(source, {}, ts, ExcitationWaveform(u_col, None), len(u_col))
            self._ddc_settings = ts, metadata, u_req, beta, n_ctl, None

        collect = dict(time=t_col.tolist(), u=u_col.tolist(), y=y_col.tolist())
        if chunk:
            yield dict(phase="estimate", collect=collect)

        ddc = DataDrivenControl(period=ts, setpoint=sp)
        started = perf_counter()
        rho_arr = ddc.tune_ncbt_open_loop(u_col, y_col, num_m, den_m, Ts=ts, t=t_col, l=delay_l, beta=beta)
        estimation_seconds = perf_counter() - started
        rho_val = [float(x) for x in rho_arr]
        controller = ddc.controller
        tf_num, tf_den = ddc.get_controller_transfer_function()

        t_ctl = np.arange(n_ctl, dtype=float) * ts
        sample, read = self._sample_target(cfg, ts)
        meas, applied, raw_u_list, sps = [], [], [], []
        if clocked:
            yield dict(phase="control_ready",rho=rho_val,estimation_seconds=estimation_seconds,collect=collect,
                       control=dict(time=[],setpoint=[],measured=[],applied=[],raw=[]),total=n_ctl,period=ts)
        pending = 0
        for k in range(n_ctl):
            # Read before writing, including the direct term of the previous hold.
            y_curr = read()
            sp = float(cfg.get("setpoint", sp))
            raw_u = float(controller.update(sp - y_curr))
            app_u = float(np.clip(raw_u, lower, upper))
            applied_v, _ = sample(app_u)
            meas.append(y_curr)
            sps.append(sp)
            raw_u_list.append(raw_u)
            applied.append(applied_v)
            pending += 1
            if chunk and k+1 < n_ctl and (pending >= cfg["_confirmed_cycles"] if clocked else (k+1) % chunk == 0):
                pending = 0
                yield dict(phase="control", rho=rho_val, estimation_seconds=estimation_seconds, collect=collect,
                           control=dict(time=t_ctl[:k+1].tolist(), setpoint=sps.copy(), measured=meas.copy(),
                                        applied=applied.copy(), raw=raw_u_list.copy()))

        self._ddc_frame = dict(phase="done", rho=rho_val, estimation_seconds=estimation_seconds, collect=collect,
                               tf_num=np.asarray(tf_num).tolist(), tf_den=np.asarray(tf_den).tolist(),
                               control=dict(time=t_ctl.tolist(), setpoint=sps, measured=meas,
                                            applied=applied, raw=raw_u_list))
        artifacts = self.ddc_export(dict(collection=len(t_col), control=n_ctl))
        yield {**self._ddc_frame, "artifacts": artifacts}

    def _benchmark_trials(self, cfg):
        from .benchmark import benchmark_trials
        return benchmark_trials(self.plant_id, cfg.get("board_family", self.board_family), cfg)

    def run_benchmark(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Run the same virtual trials synchronously for headless callers."""
        for frame in self._benchmark_trials(cfg):
            if frame["done"]:
                return frame["result"]

    def benchmark_start(self, cfg):
        self._benchmark = self._benchmark_trials(cfg)
        return self.benchmark_next({})

    def benchmark_cancel(self, cfg):
        self._benchmark = None

    def benchmark_next(self, cfg):
        if getattr(self, "_benchmark", None) is None:
            raise ValueError("No active benchmark.")
        try:
            frame = next(self._benchmark)
            if frame["done"]:
                self._benchmark = None
            return frame
        except Exception:
            self._benchmark = None
            raise
