"""Waveforms shared by experiment previews and acquisition workers."""

import math
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np

from .signals import Signal, prbs_period_samples

EXCITATION_HEADER = "time_s requested_voltage_v applied_voltage_v measurement_v"


@dataclass(frozen=True)
class ExcitationWaveform:
    values: np.ndarray
    block_samples: int | None
    applied: np.ndarray | None = None
    effective: dict = field(default_factory=dict)


def generate_excitation(kind, samples, sample_period, **parameters):
    """Generate samples at the acquisition period, starting at time zero."""
    if kind == "prbs":
        signal = Signal(
            parameters["bits"],
            parameters["seed"],
            parameters["samples_per_bit"],
            sample_limit=samples,
        )
        values = signal.prbs_final(samples, parameters["high"], parameters["low"])
        block = prbs_period_samples(signal.prbs_bits, signal.prbs_var_tb)
        return ExcitationWaveform(np.asarray(values, dtype=float), block)
    if kind not in GENERATORS:
        raise ValueError(f"Unknown excitation signal: {kind}.")
    if not math.isfinite(sample_period) or sample_period <= 0 or not 1 <= samples <= 1_000_000:
        raise ValueError("Use a positive sample period and a budget of 1 to 1,000,000 samples.")
    return GENERATORS[kind](samples, sample_period, **parameters)


def _grid_duration(duration, sample_period):
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Durations must be finite and positive.")
    count = round(duration / sample_period)
    if count < 1:
        raise ValueError("Each duration must cover at least one sample.")
    return count


def _repeat_block(block, budget):
    repeats = budget // len(block)
    if not repeats:
        raise ValueError("The time budget must hold a complete excitation block.")
    return ExcitationWaveform(np.tile(block, repeats), len(block))


def _require_block(count, budget):
    if count > budget:
        raise ValueError("The time budget must hold a complete excitation block.")


def _check_frequencies(frequencies, sample_period):
    if not np.all((frequencies > 0) & (frequencies < 0.5 / sample_period)):
        raise ValueError("Frequencies must be positive and below Nyquist.")


def _aprbs(samples, sample_period, *, low, high, base, min_hold, max_hold, seed):
    if (
        not all(map(math.isfinite, (low, high, base, min_hold, max_hold)))
        or not low < high
        or not low <= base <= high
    ):
        raise ValueError("Enter finite APRBS bounds and a baseline within them.")
    first = max(1, math.ceil(math.nextafter(min_hold / sample_period, -math.inf)))
    last = math.floor(math.nextafter(max_hold / sample_period, math.inf))
    if min_hold <= 0 or first > last or samples < 2 * first:
        raise ValueError("The sample grid and time budget must allow two APRBS holds.")
    rng = np.random.default_rng(seed)
    values = np.empty(samples)
    index, level = 0, base
    while samples - index >= first:
        hold = int(rng.integers(first, min(last, samples - index) + 1))
        if index == 0:
            hold = min(hold, samples - first)
        values[index : index + hold] = level
        index += hold
        level = rng.uniform(low, high)
    if np.ptp(values[:index]) == 0:
        raise ValueError("Increase the time budget to fit an APRBS transition.")
    return ExcitationWaveform(values[:index], None)


def _ternary(samples, sample_period, *, low, middle, high, hold, seed):
    if not all(map(math.isfinite, (low, middle, high))) or not low < middle < high:
        raise ValueError("Enter three distinct ternary levels in increasing order.")
    ticks = _grid_duration(hold, sample_period)
    plateau_count = samples // ticks
    if plateau_count < 3:
        raise ValueError("Allow time for all three ternary levels.")
    rng = np.random.default_rng(seed)
    levels = np.asarray([low, middle, high])
    plateaus = rng.permuted(np.broadcast_to(levels, ((plateau_count + 2) // 3, 3)), axis=1)
    return ExcitationWaveform(np.repeat(plateaus.ravel()[:plateau_count], ticks), None)


def _multisine(samples, sample_period, *, period, frequencies, amplitudes, phases, bias, seed):
    freq, amp = (np.asarray(items, dtype=float) for items in (frequencies, amplitudes))
    if (
        freq.ndim != 1
        or not len(freq)
        or len(freq) > 128
        or freq.shape != amp.shape
        or not np.all(np.isfinite(amp) & (amp > 0))
        or not math.isfinite(bias)
    ):
        raise ValueError(
            "Specify matching frequency and positive amplitude lists, with up to 128 tones."
        )
    _check_frequencies(freq, sample_period)
    count = _grid_duration(period, sample_period)
    _require_block(count, samples)
    cycles = freq * count * sample_period
    if len(set(np.rint(cycles))) != len(cycles) or not np.allclose(
        cycles, np.rint(cycles), rtol=0, atol=1e-7
    ):
        raise ValueError("Use distinct frequencies on the grid of the selected period.")
    angle = (
        np.deg2rad(np.asarray(phases, dtype=float))
        if phases is not None
        else np.random.default_rng(seed).uniform(0, 2 * np.pi, len(freq))
    )
    if angle.shape != freq.shape or not np.all(np.isfinite(angle)):
        raise ValueError("Supply one finite phase per tone or use generated phases.")
    time = np.arange(count) * sample_period
    block = np.full(count, bias, dtype=float)
    for f, a, phase in zip(freq, amp, angle):
        block += a * np.sin(2 * np.pi * f * time + phase)
    return _repeat_block(block, samples)


def _chirp(samples, sample_period, *, start, end, sweep, duration, amplitude, bias):
    _check_frequencies(np.array((start, end)), sample_period)
    if (
        start == end
        or sweep not in ("linear", "logarithmic")
        or not math.isfinite(amplitude)
        or amplitude <= 0
        or not math.isfinite(bias)
    ):
        raise ValueError("Use distinct frequencies, a valid sweep and a positive amplitude.")
    count = _grid_duration(duration, sample_period)
    _require_block(count, samples)
    span = count * sample_period
    time = np.arange(count) * sample_period
    if sweep == "linear":
        cycles = start * time + (end - start) * time**2 / (2 * span)
    else:
        exponent = math.log(end / start) / span
        cycles = start * np.expm1(exponent * time) / exponent
    return _repeat_block(bias + amplitude * np.sin(2 * np.pi * cycles), samples)


def _band_limited_noise(samples, sample_period, *, low_frequency, high_frequency, rms, bias, seed):
    _check_frequencies(np.array((low_frequency, high_frequency)), sample_period)
    if (
        low_frequency >= high_frequency
        or not math.isfinite(rms)
        or rms <= 0
        or not math.isfinite(bias)
    ):
        raise ValueError("Use increasing band edges and a positive RMS.")
    frequency = np.fft.rfftfreq(samples, sample_period)
    band = (frequency >= low_frequency) & (frequency <= high_frequency)
    size = int(np.count_nonzero(band))
    if not size:
        raise ValueError("Increase the duration to resolve a frequency in the selected band.")
    rng = np.random.default_rng(seed)
    spectrum = np.zeros(len(frequency), dtype=complex)
    spectrum[band] = rng.standard_normal(size) + 1j * rng.standard_normal(size)
    values = np.fft.irfft(spectrum, n=samples)
    values *= rms / np.sqrt(np.mean(values**2))
    return ExcitationWaveform(values + bias, None)


def _double_pulse(
    samples, sample_period, *, base, first_level, second_level, lead, first, gap, second, tail
):
    if not all(map(math.isfinite, (base, first_level, second_level))) or base in (
        first_level,
        second_level,
    ):
        raise ValueError("Both pulse levels must differ from the baseline.")
    lengths = [_grid_duration(value, sample_period) for value in (lead, first, gap, second, tail)]
    _require_block(sum(lengths), samples)
    block = np.repeat([base, first_level, base, second_level, base], lengths)
    return _repeat_block(block, samples)


GENERATORS = {
    "aprbs": _aprbs,
    "multisine": _multisine,
    "chirp": _chirp,
    "band_limited_noise": _band_limited_noise,
    "ternary": _ternary,
    "double_pulse": _double_pulse,
}


def prepare_excitation(kind, period, duration, parameters, bounds, *, prefix=0, suffix=0, pwm=None):
    """Plan the actual acquisition samples without silently clipping the requested signal."""
    if not math.isfinite(period) or period <= 0 or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Set a finite positive sample period and collection duration.")
    budget = math.floor(math.nextafter(duration / period, math.inf))
    if prefix < 0 or suffix < 0:
        raise ValueError("Use nonnegative sample reserves.")
    wave = generate_excitation(kind, budget - prefix - suffix, period, **parameters)
    values = np.pad(wave.values, (prefix, suffix), mode="edge")
    low, high = bounds
    if not np.all(np.isfinite(values) & (values >= low) & (values <= high)):
        raise ValueError(f"Excitation exceeds the output limits of {low:g} to {high:g} V.")
    applied = values
    if pwm:
        if pwm == "round":
            quantized = np.round(255 * values / 5)
        else:
            quantized = np.floor(values / 5 * 255)
        applied = quantized * 5 / 255
        if np.min(applied) < low - 1e-9 or np.max(applied) > high + 1e-9:
            raise ValueError("An effective PWM level exceeds the configured limits.")
        if kind == "ternary" and len(np.unique(applied)) != 3:
            raise ValueError(
                "The three levels must remain distinct after Arduino PWM quantization."
            )
    if np.ptp(applied) <= 0:
        raise ValueError("The effective excitation must have more than one output level.")
    duration_fields = {
        "multisine": ("period",),
        "chirp": ("duration",),
        "ternary": ("hold",),
        "double_pulse": ("lead", "first", "gap", "second", "tail"),
    }
    effective = {
        name: _grid_duration(parameters[name], period) * period
        for name in duration_fields.get(kind, ())
    }
    if kind == "aprbs":
        effective["min_hold"] = (
            math.ceil(math.nextafter(parameters["min_hold"] / period, -math.inf)) * period
        )
        effective["max_hold"] = (
            math.floor(math.nextafter(parameters["max_hold"] / period, math.inf)) * period
        )
    return ExcitationWaveform(values, wave.block_samples, applied, effective)


def excitation_split(values, start, validation_percent, *, block_samples=None):
    """Return the training endpoint and the usable recording endpoint."""
    values = np.asarray(values, dtype=float)
    available = len(values) - start
    if not 0 <= start < len(values) or not 0 < validation_percent < 100:
        raise ValueError("Select a valid recording start and validation percentage.")
    if block_samples:
        blocks = available // block_samples
        if blocks < 2:
            raise ValueError(
                "Record at least two complete excitation blocks for fitting and validation."
            )
        train = min(blocks - 1, max(1, math.floor(blocks * (1 - validation_percent / 100))))
        split, end = start + train * block_samples, start + blocks * block_samples
    else:
        split = start + math.floor(available * (1 - validation_percent / 100))
        end = len(values)
    for segment in (values[start:split], values[split:end]):
        if segment.size < 2 or not np.all(np.isfinite(segment)) or np.ptp(segment) <= 1e-12:
            raise ValueError(
                "The applied excitation must vary in both fitting and validation data."
            )
    return split, end


def instrument_minimum(instrument_length, terms):
    if instrument_length < 1 or 2 * instrument_length + 1 < terms:
        raise ValueError(
            "Insufficient dimensions for the NCbT instrument window. Increase instrument length."
        )
    return 2 * instrument_length + terms


def validate_ddc_samples(time, command, response, expected, period, instrument_length, terms):
    """Check the observed record before running the NCbT estimator."""
    time, command, response = (
        np.asarray(sequence, dtype=float) for sequence in (time, command, response)
    )
    if any(sequence.shape != (expected,) for sequence in (time, command, response)):
        raise ValueError(
            "The complete excitation must be recorded before estimating the controller."
        )
    if expected < instrument_minimum(instrument_length, terms):
        raise ValueError("Insufficient samples or dimensions for the NCbT instrument window.")
    if not all(np.all(np.isfinite(sequence)) for sequence in (time, command, response)):
        raise ValueError("NCbT requires finite time, input and output samples.")
    intervals = np.diff(time)
    if np.any(intervals <= 0) or np.any(np.abs(intervals - period) > max(16e-6, 0.1 * period)):
        raise ValueError("The excitation recording has irregular sample timing.")
    if np.ptp(command) <= 1e-12 or np.ptp(response) <= 1e-12:
        raise ValueError("The applied input and measured output must both vary for NCbT.")


def validate_instrument_regression(instruments, regressors):
    """Check the matrix used by the NCbT normal equations before they are solved."""
    projection = instruments.T @ regressors / len(regressors)
    if not np.all(np.isfinite(projection)):
        raise ValueError("The NCbT regression contains non-finite values.")
    singular = np.linalg.svd(projection, compute_uv=False)
    if len(singular) < regressors.shape[1] or singular[-1] <= singular[0] * 1e-8:
        raise ValueError(
            "The NCbT instrument regression has insufficient rank or is ill-conditioned."
        )


def excitation_metadata(kind, parameters, period, waveform, recorded_samples):
    """Return the settings needed to reproduce the requested recording."""
    return {
        "schema": "pydaq-excitation-v1",
        "kind": kind,
        "parameters": parameters,
        "effective_parameters": {**parameters, **waveform.effective},
        "sample_period_s": period,
        "block_samples": waveform.block_samples,
        "planned_samples": len(waveform.values),
        "recorded_samples": recorded_samples,
        "command_offset_samples": 0,
    }


def recording_offset(info, count, period):
    """Validate the raw row count before aligning a recorded experiment for NCbT."""
    if (
        not isinstance(info, dict)
        or info.get("schema") != "pydaq-excitation-v1"
        or not info.get("valid", True)
        or info.get("recorded_samples") != count
    ):
        raise ValueError("Invalid or incomplete excitation recording.")
    saved_period = info.get("sample_period_s")
    if not isinstance(saved_period, (float, int)) or not math.isclose(
        saved_period, period, rel_tol=0.001
    ):
        raise ValueError("The sample period does not match the recording.")
    offset = info.get("command_offset_samples", 0)
    prefix = info.get("discarded_prefix_samples", 0)
    if offset not in (0, 1) or prefix not in (0, 1):
        raise ValueError("Unsupported excitation command alignment.")
    if info.get("mode") != "live" and info.get("planned_samples") != count + prefix:
        raise ValueError(
            "The complete excitation must be recorded before estimating the controller."
        )
    return offset


def save_excitation_record(
    directory, metadata, time, requested, applied, response, *, engineering_units=None
):
    """Save a complete or partial aligned excitation record into excitation.dat and timing.json."""
    from pathlib import Path

    from .base import save_timing_json

    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    columns = np.column_stack((time, requested, applied, response))
    if len(columns) != metadata["recorded_samples"]:
        raise ValueError("Excitation metadata does not match the number of recorded samples.")
    header = EXCITATION_HEADER
    if engineering_units is not None:
        header = "time_s requested_input applied_input measured_output"
        metadata = {**metadata, "engineering_units": engineering_units}
    np.savetxt(folder / "excitation.dat", columns, header=header)
    save_timing_json(folder, metadata, section="excitation")


@contextmanager
def staged_recording(folder):
    """Prepare all tables before publishing them, merging timing.json last."""
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from .base import save_timing_json

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as staging:
        yield Path(staging)
        for source in sorted(Path(staging).iterdir(), key=lambda item: item.name == "timing.json"):
            if source.name == "timing.json" and (folder / "timing.json").is_file():
                payload = json.loads(source.read_text(encoding="utf-8"))
                save_timing_json(folder, payload)
                source.unlink()
            else:
                source.replace(folder / source.name)
