"""Estimate local step dynamics for a PRBS experiment."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class StepEstimate:
    tau: float
    delay: float
    settling_time: float
    transition: float
    initial: float
    final: float

    def predict(self, time):
        elapsed = np.maximum(np.asarray(time) - self.transition - self.delay, 0)
        return self.initial + (self.final - self.initial) * (-np.expm1(-elapsed / self.tau))


class SettledStep:
    """Recognize a measured, persistent plateau before accepting a step fit."""

    def __init__(self, window=8, resolution=0.0, limits=None, unit="V"):
        self.window = window
        self.resolution = resolution
        self.limits, self.unit = limits, unit
        self.reason = "Waiting for a stable initial output."

    def baseline_ready(self, response):
        if len(response) < 3 * self.window:
            return False
        windows = np.asarray(response[-3 * self.window :]).reshape(3, self.window)
        centers = np.median(windows, axis=1)
        noise = np.median(np.abs(windows - centers[:, None]))
        tolerance = max(2 * self.resolution, 4 * noise, 1e-9)
        slope = np.abs(
            np.median(windows[:, : self.window // 2], axis=1)
            - np.median(windows[:, -self.window // 2 :], axis=1)
        )
        return bool(np.ptp(centers) <= tolerance and np.max(slope) <= tolerance)

    def assess(self, time, command, response):
        start = self.plateau_start(time, command, response)
        if start is not None:
            try:
                return estimate_step(time[start:], command[start:], response[start:])
            except ValueError as exc:
                self.reason = str(exc)
        return None

    def plateau_start(self, time, command, response):
        """Check the plateau on the acquisition thread without fitting a model."""
        time, command, response = (np.asarray(values) for values in (time, command, response))
        edges = np.flatnonzero(np.diff(command)) + 1
        if not len(edges):
            self.reason = "Waiting for confirmation of the applied step."
            return None
        if len(edges) != 1:
            raise ValueError("Expected one confirmed change in the applied voltage.")
        edge = edges[0]
        if self.limits is not None:
            low, high = self.limits
            at_low = response <= low + self.resolution / 2
            at_high = response >= high - self.resolution / 2
            saturated = at_low | at_high
            if len(response) >= self.window and np.all(saturated[-self.window :]):
                if np.all(at_low[-self.window :]):
                    raise ValueError(
                        f"The measured response is saturated at the lower input limit ({low:g} {self.unit}). "
                        "Check the wiring and selected pins."
                    )
                if np.all(at_high[-self.window :]):
                    raise ValueError(
                        f"The measured response is saturated at the upper input limit ({high:g} {self.unit})."
                    )
                raise ValueError("The measured response is saturated at an input limit.")
        if len(response) - edge < 3 * self.window:
            self.reason = "Waiting for enough samples after the step."
            return None
        start = max(0, edge - 3 * self.window)
        before = response[start:edge]
        windows = response[-3 * self.window :].reshape(3, self.window)
        initial = np.median(before)
        plateau = np.median(windows)
        change = abs(plateau - initial)
        noise = np.median(np.abs(before - initial))
        if change <= max(8 * noise, 4 * self.resolution, 1e-9):
            self.reason = "The measured response has not exceeded the initial noise."
            return None
        band = max(0.05 * change, self.resolution)
        if (
            np.max(np.abs(windows - plateau)) > band
            or np.ptp(np.median(windows, axis=1)) > band / 2
        ):
            self.reason = "The output has not remained in the 5% settling band."
            return None
        elapsed = time[edge:] - time[edge]
        normalized = (response[edge:] - initial) / (plateau - initial)
        moving = normalized >= 0.15
        onset = np.flatnonzero(moving[:-2] & moving[1:-1] & moving[2:])
        crossing = np.flatnonzero(normalized >= 0.63)
        if (
            not len(onset)
            or not len(crossing)
            or elapsed[-1] - elapsed[onset[0]] < 4 * (elapsed[crossing[0]] - elapsed[onset[0]])
        ):
            self.reason = "Waiting for the measured plateau to persist."
            return None
        return start


def read_step_recording(directory):
    """Read a single-channel PYDAQ Step Response recording."""
    names = ("time.dat", "input.dat", "output.dat")
    arrays = tuple(np.loadtxt(Path(directory) / name, ndmin=2) for name in names)
    if any(array.shape[1] != 1 for array in arrays):
        raise ValueError("Select a Step Response recording with one channel.")
    return tuple(array[:, 0] for array in arrays)


def saved_step_transition(directory, count):
    """Recover the confirmed edge in seconds, or mark a legacy recording."""
    import json

    path = Path(directory) / "timing.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        if (
            not data["valid"]
            or not data["complete"]
            or data["unit"] != "s"
            or len(data["channels"]) != 1
            or data.get("samples", count) != count
        ):
            raise ValueError
        if "output_events_us" in data:
            return next(float(t) / 1e6 for index, t in data["output_events_us"] if index > 0)
        return float(data["step_time_s"])
    except (KeyError, StopIteration, TypeError, ValueError) as exc:
        raise ValueError("Invalid or incompatible Step Response timing metadata.") from exc


def estimate_step(time, command, response, *, transition_time=None):
    """Fit a first-order response with dead time to one adequately sampled step."""
    from scipy.optimize import least_squares

    time, command, response = (
        np.asarray(values, dtype=float) for values in (time, command, response)
    )
    if time.ndim != 1 or command.shape != time.shape or response.shape != time.shape:
        raise ValueError("Step time, input and output must be aligned single-channel vectors.")
    if len(time) < 20 or not all(
        np.all(np.isfinite(values)) for values in (time, command, response)
    ):
        raise ValueError("A step recording needs at least 20 finite samples.")

    intervals = np.diff(time)
    sample_period = float(np.median(intervals))
    if np.any(intervals <= 0) or np.any(intervals > 3 * sample_period):
        raise ValueError("The step recording has a time gap or non-increasing timestamps.")
    input_range = np.ptp(command)
    edges = np.flatnonzero(np.abs(np.diff(command)) > 0.45 * input_range) + 1
    if len(edges) != 1 or edges[0] < 5 or len(time) - edges[0] < 12:
        raise ValueError("Record one input step with samples before and after it.")
    edge = int(edges[0])
    if any(np.ptp(level) > 0.1 * input_range for level in (command[:edge], command[edge:])):
        raise ValueError("Record one input step between two stable input levels.")
    transition = time[edge] if transition_time is None else float(transition_time)
    if not np.isfinite(transition) or abs(transition - time[edge]) > 3 * sample_period:
        raise ValueError("The applied step time does not match the recorded input transition.")

    post = response[edge:]
    tail = max(8, len(post) // 5)
    initial = float(np.median(response[:edge]))
    final = float(np.median(post[-tail:]))
    change = final - initial
    baseline_noise = np.median(np.abs(response[:edge] - initial))
    if abs(change) <= max(8 * baseline_noise, 1e-9 * max(1, abs(initial))):
        raise ValueError("The step response is too small relative to the baseline noise.")
    normalized = (post - initial) / change
    first_half, second_half = np.array_split(normalized[-tail:], 2)
    if abs(np.median(first_half) - np.median(second_half)) > 0.04:
        raise ValueError("The response did not settle. Use a longer step recording.")

    elapsed = time[edge:] - transition
    duration = float(elapsed[-1])
    crossing = next((t for t, y in zip(elapsed, normalized) if y >= 0.63), duration / 3)

    def residual(parameters):
        delay, tau = parameters
        return -np.expm1(-np.maximum(elapsed - delay, 0) / tau) - normalized

    fit = least_squares(
        residual,
        (0, max(sample_period, crossing)),
        bounds=((0, sample_period / 4), (duration, duration)),
        loss="soft_l1",
        f_scale=0.03,
    )
    delay, tau = (float(value) for value in fit.x)
    if not fit.success or tau < 2 * sample_period or np.sqrt(np.mean(fit.fun**2)) > 0.10:
        raise ValueError("The step is not well described by a resolved first-order response.")

    outside = np.flatnonzero(np.abs(normalized - 1) > 0.05)
    settled_at = int(outside[-1]) + 1 if len(outside) else 0
    fitted_settling = delay - np.log(0.05) * tau
    if len(post) - settled_at < 5 or fitted_settling > duration:
        raise ValueError("The response did not settle within the 5% band during the recording.")
    settling = max(float(elapsed[settled_at]), float(fitted_settling))
    return StepEstimate(tau, delay, settling, float(transition), initial, final)


def session_step_recording(result, target):
    """Return aligned samples and confirmed transition from a matching live result."""
    board, device, ai, ao, terminal = target
    channel = ai.rsplit("/", 1)[-1]
    output = ao.rsplit("/", 1)[-1]
    if (
        result is None
        or list(result.channels) != [channel]
        or list(result.ao_channels) != [output]
        or (board == "arduino" and (result.ni_timing or result.com_port != device))
        or (
            board == "nidaq"
            and (
                not result.ni_timing
                or result.device != device
                or result.terminal != result.term_map.get(terminal)
            )
        )
    ):
        raise ValueError(
            "Run a step in Open-Loop Experiment with the same device and input/output channels."
        )

    times = result.time_var[channel]
    measured = result.output[channel]
    if board == "arduino":
        clock = result.timing
        if not clock or not clock.valid:
            raise ValueError("The step recording is incomplete or has invalid timing.")
        command, _ = clock.pairs(len(times))
        transition = next(
            (stamp / 1e6 for index, stamp in clock.events if index > 0 or result.step_time == 0),
            None,
        )
        times = times[clock.first_pair :]
        measured = measured[clock.first_pair :]
    else:
        issue = result.ni_timing.analysis_issue(times, result.cycles)
        if issue:
            raise ValueError(issue)
        command = result.input[channel]
        transition = next(
            (stamp for value, stamp in zip(command, result.input_time) if value == result.step_max),
            None,
        )
    if transition is None:
        raise ValueError("The step transition was not confirmed.")
    return (np.asarray(times), np.asarray(command), np.asarray(measured)), transition
