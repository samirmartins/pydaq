import numpy as np
import pytest

from pydaq.utils.prbs_step import estimate_step, read_step_recording


def trace(gain=3, stop=8, noise=0):
    time = np.arange(0, stop, 0.04)
    command = 1 + (time >= 1.2)
    response = 2 + gain * (-np.expm1(-np.maximum(time - 1.2 - 0.35, 0) / 0.8))
    response += np.random.default_rng(12).normal(0, noise, len(time))
    return time, command, response


@pytest.mark.parametrize("gain, noise", [(3, 0), (-3, 0.015)])
def test_estimates_delay_time_constant_and_settling(gain, noise):
    time, command, response = trace(gain, noise=noise)
    estimate = estimate_step(time, command, response)
    assert estimate.transition == pytest.approx(1.2)
    assert estimate.delay == pytest.approx(0.35, abs=0.04)
    assert estimate.tau == pytest.approx(0.8, rel=0.05)
    assert 2.65 < estimate.settling_time < 3.2
    assert estimate.predict(time)[-1] == pytest.approx(2 + gain, abs=0.03)


def test_rejects_a_response_without_a_settled_tail():
    with pytest.raises(ValueError, match="settle"):
        estimate_step(*trace(stop=2.8))


@pytest.mark.parametrize(
    "kind, message",
    [
        ("no change", "too small"),
        ("two steps", "one input step"),
        ("gap", "gap"),
        ("constant input", "one input step"),
    ],
)
def test_rejects_unusable_step_recordings(kind, message):
    time, command, response = trace()
    if kind == "no change":
        response[:] = 1
    elif kind == "two steps":
        command[100:] += 1
    elif kind == "gap":
        time[100:] += 0.4
    else:
        command[:] = 1
    with pytest.raises(ValueError, match=message):
        estimate_step(time, command, response)


def test_reads_single_channel_pydaq_dat_files(tmp_path):
    columns = trace()
    for name, data in zip(("time.dat", "input.dat", "output.dat"), columns):
        np.savetxt(tmp_path / name, data)
    np.testing.assert_allclose(read_step_recording(tmp_path), columns)
    np.savetxt(tmp_path / "output.dat", np.column_stack([columns[2], columns[2]]))
    with pytest.raises(ValueError, match="one channel"):
        read_step_recording(tmp_path)


def test_only_a_matching_completed_session_can_be_used():
    from types import SimpleNamespace

    from pydaq.utils.prbs_step import session_step_recording

    time, command, response = trace()
    # BoardTime stores events in calibrated microseconds even for a non-unit tick.
    clock = SimpleNamespace(
        first_pair=0,
        valid=True,
        complete=True,
        tick_us=1.004,
        events=[(0, 0), (30, 1_200_000)],
        pairs=lambda n: (command[:n], time[:n]),
    )
    result = SimpleNamespace(
        com_port="COM1",
        timing=clock,
        ni_timing=None,
        channels=["A0"],
        ao_channels=["D9"],
        step_time=1.2,
        time_var={"A0": time},
        output={"A0": response},
    )
    target = ("arduino", "COM1", "A0", "D9", "")
    recording, transition = session_step_recording(result, target)
    np.testing.assert_allclose(recording, (time, command, response))
    assert transition == pytest.approx(1.2)
    with pytest.raises(ValueError, match="same device"):
        session_step_recording(result, ("arduino", "COM2", "A0", "D9", ""))
    clock.valid = False
    with pytest.raises(ValueError, match="incomplete|timing"):
        session_step_recording(result, target)


@pytest.mark.parametrize("gain", [3, -3])
def test_preflight_waits_through_dead_time_and_accepts_persistent_settling(gain):
    from pydaq.utils.prbs_step import SettledStep

    detector = SettledStep(window=8, resolution=0.005)
    time, command, response = trace(gain, noise=0.007)
    assert detector.baseline_ready(response[:30])
    assert detector.assess(time[:38], command[:38], response[:38]) is None
    assert detector.assess(time[:63], command[:63], response[:63]) is None
    estimate = detector.assess(time, command, response)
    assert estimate.tau == pytest.approx(0.8, rel=0.05)


@pytest.mark.parametrize("kind", ["drift", "oscillation", "no response"])
def test_preflight_rejects_inconclusive_tails(kind):
    from pydaq.utils.prbs_step import SettledStep

    detector = SettledStep(window=8, resolution=0.005)
    time, command, response = trace()
    if kind == "drift":
        response += 0.15 * np.maximum(time - 4, 0)
    elif kind == "oscillation":
        response[120:] += 0.3 * np.sin(np.arange(len(response) - 120) / 3)
    else:
        response[:] = 2
    assert detector.assess(time, command, response) is None
    assert detector.reason


def test_preflight_rejects_saturation_and_unstable_initial_level():
    from pydaq.utils.prbs_step import SettledStep

    detector = SettledStep(window=8, resolution=0.005, limits=(0, 5))
    assert not detector.baseline_ready(np.linspace(0.5, 1.5, 30))
    time, command, response = trace(gain=4)
    with pytest.raises(ValueError, match="saturat"):
        detector.assess(time, command, np.minimum(response, 5))


def test_preflight_waits_for_dynamic_settling_without_multiplying_dead_time():
    from pydaq.utils.prbs_step import SettledStep

    time = np.arange(0, 9, 0.04)
    command = 1 + (time >= 1.2)
    response = 1 + 2 * (-np.expm1(-np.maximum(time - 1.2 - 4, 0) / 0.6))
    detector = SettledStep(window=8, resolution=0.005)
    assert detector.assess(time[:130], command[:130], response[:130]) is None
    estimate = detector.assess(time, command, response)
    assert estimate.delay == pytest.approx(4, abs=0.04)
    assert estimate.tau == pytest.approx(0.6, rel=0.05)


def test_missing_misaligned_and_unresolved_step_transitions():
    from pydaq.utils.prbs_step import SettledStep

    t, u, y = trace()
    with pytest.raises(ValueError, match="aligned"):
        estimate_step(t, u[:-1], y)
    with pytest.raises(ValueError, match="20 finite"):
        estimate_step(t[:10], u[:10], y[:10])
    with pytest.raises(ValueError, match="applied step time"):
        estimate_step(t, u, y, transition_time=3.0)
    with pytest.raises(ValueError, match="stable input"):
        estimate_step(t, np.where(t == t[35], 1.8, u), y)
    step = SettledStep()
    assert step.assess(t[:20], u[:20], y[:20]) is None
    assert "confirmation" in step.reason
    with pytest.raises(ValueError, match="one confirmed"):
        step.assess(t, np.where(t > 4.0, 0.0, u), y)
    assert step.assess(t, u, u.astype(float)) is None
    assert "first-order" in step.reason
    y[-2] -= 1
    with pytest.raises(ValueError, match="5% band"):
        estimate_step(t, u, y)


def test_ni_recording_requires_a_confirmed_transition_and_valid_timing():
    from types import SimpleNamespace

    from pydaq.utils.prbs_step import session_step_recording

    t, u, y = trace()
    timing = SimpleNamespace(analysis_issue=lambda *args: "Missing sample")
    result = SimpleNamespace(
        channels=["ai0"],
        ao_channels=["ao0"],
        device="Dev1",
        ni_timing=timing,
        term_map={"RSE": 1},
        terminal=1,
        cycles=len(t),
        time_var={"ai0": t},
        input={"ai0": u},
        input_time=t,
        output={"ai0": y},
        step_max=4.0,
    )
    target = ("nidaq", "Dev1", "ai0", "ao0", "RSE")
    with pytest.raises(ValueError, match="Missing sample"):
        session_step_recording(result, target)
    timing.analysis_issue = lambda *args: None
    with pytest.raises(ValueError, match="not confirmed"):
        session_step_recording(result, target)


def test_settled_step_distinguishes_lower_and_upper_input_saturation():
    from pydaq.utils.prbs_step import SettledStep

    time = np.arange(0, 2, 0.05)
    command = np.where(time >= 0.5, 5.0, 0.0)
    detector = SettledStep(window=5, resolution=5 / 1023, limits=(0.0, 5.0))
    with pytest.raises(ValueError, match="lower input limit.*wiring"):
        detector.plateau_start(time, command, np.zeros_like(time))
    with pytest.raises(ValueError, match="upper input limit"):
        detector.plateau_start(time, command, np.full_like(time, 5.0))
