import numpy as np
import pytest

from pydaq.system_identification import SystemIdentification


@pytest.mark.parametrize(
    "kind, parameters",
    [
        ("prbs", {}),
        ("aprbs", dict(low=1, high=4, base=2.5, min_hold=0.1, max_hold=0.3, seed=3)),
        (
            "multisine",
            dict(
                period=2,
                frequencies=[1.0, 2.0],
                amplitudes=[0.4, 0.35],
                phases=None,
                bias=2.5,
                seed=2,
            ),
        ),
        ("chirp", dict(start=0.5, end=2.0, sweep="linear", duration=2, amplitude=1, bias=2.5)),
        (
            "band_limited_noise",
            dict(low_frequency=0.4, high_frequency=2.5, rms=0.2, bias=2.5, seed=2),
        ),
        ("ternary", dict(low=1, middle=2.5, high=4, hold=0.3, seed=4)),
        (
            "double_pulse",
            dict(
                base=1,
                first_level=3,
                second_level=2,
                lead=0.2,
                first=0.5,
                gap=0.3,
                second=0.5,
                tail=0.2,
            ),
        ),
    ],
)
def test_live_excitation_has_reproducible_period_and_pwm_edges(kind, parameters):
    model = SystemIdentification(ts=0.05, session_duration=6, prbs_bits=3)
    model.excitation_kind, model.excitation_parameters = kind, parameters
    signal = model._live_excitation("arduino")
    other = model._live_excitation("arduino")
    np.testing.assert_array_equal(signal.values, other.values)
    duty = np.tile(signal.duty, 3)
    expected = np.flatnonzero(np.diff(duty, prepend=-1))
    changes = signal.scheduled_changes("9")
    for index in expected:
        sample, pins = next(changes)
        assert sample == index and pins == {"9": duty[index]}
        assert index in signal
    assert next(changes)[0] >= len(duty)


def test_fallback_prbs_order_defines_both_live_and_offline_periods():
    experiment = SystemIdentification(
        ts=0.04, prbs_bits=8, var_tb=2, prbs_seed=101, start_save_time=0
    )
    with pytest.warns(UserWarning, match="using 9"):
        signal = experiment._live_excitation("nidaq")
    assert len(signal.values) == signal.block_samples == 1022
    experiment.time_var = np.arange(3066) * 0.04
    samples = np.tile(signal.values, 3)
    record = experiment._record_for_identification(samples, samples)
    assert record.block_samples == signal.block_samples


def test_live_history_can_expand_a_window_without_retaining_old_samples_in_ram():
    from pydaq.utils.live_identification import LiveHistory

    original = np.arange(200, dtype=float)
    with LiveHistory() as record:
        record.append_chunk(original[:100], {"inp": original[:100] % 2, "out": original[:100] * 2})
        record.append_chunk(original[100:], {"inp": original[100:] % 2, "out": original[100:] * 2})
        assert record.count == 200
        small, data = record.snapshot(slice(-8, None))
        expanded, _ = record.snapshot(slice(-50, None))
        complete, data_all = record.snapshot()
        np.testing.assert_array_equal(small, original[-8:])
        np.testing.assert_array_equal(expanded, original[-50:])
        np.testing.assert_array_equal(complete, original)
        np.testing.assert_array_equal(data_all["inp"], original % 2)
        np.testing.assert_array_equal(data["out"], original[-8:] * 2)
        assert all(not signal.flags.writeable for signal in (complete, small, *data.values()))


def test_live_windows_can_move_both_ways_without_changing_the_source():
    from pydaq.utils.live_identification import LiveHistory, live_record

    with LiveHistory() as history:
        samples = np.arange(40)
        history.append_chunk(samples * 0.05, {"inp": samples % 3, "out": samples % 11})
        recent = live_record(history, 40, 0.05, window=22, percent=40, warmup=3, block_samples=5)
        wider = live_record(history, 40, 0.05, window=28, percent=40, warmup=3, block_samples=5)
        full = live_record(history, 40, 0.05, window=None, percent=40, warmup=3, block_samples=5)
        assert (recent.offset, recent.split, recent.end) == (20, 10, 20)
        assert (wider.offset, wider.split, wider.end) == (15, 15, 25)
        assert (full.offset, full.split, full.end) == (5, 20, 35)
        np.testing.assert_allclose(full.time, samples[5:] * 0.05)
        assert not full.response.flags.writeable
        with pytest.raises(ValueError, match="complete excitation blocks"):
            live_record(history, 40, 0.05, window=6, percent=40, warmup=3, block_samples=5)


def test_slow_live_fit_coalesces_requests_and_preserves_selected_result():
    from concurrent.futures import Future
    from types import SimpleNamespace

    from pydaq.utils.live_identification import LiveFitter, LiveHistory

    class Executor:
        def __init__(self):
            self.calls = []

        def submit(self, function):
            future = Future()
            future.set_running_or_notify_cancel()
            self.calls.append((function, future))
            return future

        def finish(self, index):
            function, future = self.calls[index]
            future.set_result(function())

        def shutdown(self, **kwargs):
            pass

    executor = Executor()
    now = [0.0]
    fitted = []

    def fit(record, settings):
        fitted.append((record.offset, record.end, settings["degree"]))
        return SimpleNamespace(rrse=0.1, prediction=np.ones(record.end - record.split))

    with LiveHistory() as history:
        samples = np.arange(40)
        history.append_chunk(samples * 0.05, {"inp": samples % 3, "out": samples % 11})
        engine = LiveFitter(history, fit, 0.05, clock=lambda: now[0], executor=executor)
        engine.configure({"degree": 1}, window=20, percent=30, cadence=1)
        engine.tick()
        engine.configure({"degree": 2}, window=30, percent=30, cadence=1)
        engine.tick()
        engine.configure({"degree": 3}, window=None, percent=40, cadence=1)
        engine.tick()
        assert len(executor.calls) == 1
        extra = np.arange(40, 50)
        history.append_chunk(extra * 0.05, {"inp": extra % 3, "out": extra % 11})
        executor.finish(0)
        now[0] = 2.0
        assert engine.tick() is None
        assert len(executor.calls) == 2
        executor.finish(1)
        chosen = engine.tick()
        assert fitted == [(20, 20, 1), (0, 50, 3)]
        assert chosen.record.split == 30
        engine.configure({"degree": 4}, window=10, percent=50, cadence=1)
        engine.tick()
        assert len(executor.calls) == 3
        assert engine.stop() is chosen
        executor.finish(2)
        assert engine.tick() is chosen


def test_unusable_live_windows_and_collapsed_pwm():
    from pydaq.utils.live_identification import LiveExcitation, LiveHistory, live_record

    with pytest.raises(ValueError, match="PWM"):
        LiveExcitation([1.0, 1.001], 0.1, None, arduino=True)
    with LiveHistory() as history:
        t = np.arange(24) * 0.04
        history.append_chunk(t, {"inp": t, "out": np.ones(len(t))})
        for count, period, reason in [
            (3, 0.04, "enough"),
            (24, 0.08, "irregular"),
            (24, 0.04, "vary"),
        ]:
            with pytest.raises(ValueError, match=reason):
                live_record(history, count, period, window=None, percent=25)


def test_invalid_settings_and_nonfinite_fit_are_not_published():
    from types import SimpleNamespace

    from pydaq.utils.live_identification import LiveFitter, LiveHistory

    with LiveHistory() as history:
        t = np.arange(24) * 0.04
        history.append_chunk(t, {"inp": t, "out": t})
        fitter = LiveFitter(history, lambda *a: SimpleNamespace(rrse=np.inf), 0.04)
        try:
            for window, percent in [(2, 20), (12, 100)]:
                with pytest.raises(ValueError):
                    fitter.configure({}, window=window, percent=percent, cadence=1.0)
            for cadence in (1.0, 2.0):
                fitter.configure({}, window=20, percent=25, cadence=cadence)
            assert fitter.revision == 1
            fitter.tick()
            assert fitter.future.exception(timeout=5)
            assert fitter.tick() is None and "finite" in fitter.status
        finally:
            fitter.stop()


@pytest.mark.parametrize("phase", [0, 1])
def test_rolling_window_retains_two_complete_blocks_between_edges(phase):
    from pydaq.utils.live_identification import LiveHistory, live_record

    with LiveHistory() as history:
        x = np.arange(510)
        history.append_chunk(x * 0.01, {"inp": x % 5, "out": x % 7})
        for count in (500, 504, 505):
            r = live_record(
                history, count, 0.01, window=126, percent=30, block_samples=63, phase=phase
            )
            assert r.end == 126 and r.split == 63
            assert r.offset + r.end == count - (count + phase) % 63


def test_live_record_waiting_message_reports_true_total_samples_with_phase():
    from pydaq.utils.live_identification import LiveHistory, live_record

    with LiveHistory() as history:
        x = np.arange(150)
        history.append_chunk(x * 0.01, {"inp": x % 5, "out": x % 7})
        with pytest.raises(ValueError, match="188"):
            live_record(history, 150, 0.01, window=None, percent=30, block_samples=63, phase=1)


def test_live_record_starts_from_ten_samples_and_respects_exact_validation_percent():
    from pydaq.utils.live_identification import LiveFitter, LiveHistory, live_record

    with LiveHistory() as history:
        x = np.arange(120)
        history.append_chunk(x * 0.01, {"inp": x % 5, "out": x % 7})
        with pytest.raises(ValueError, match="10"):
            live_record(history, 9, 0.01, window=None, percent=30)

        ten = live_record(history, 10, 0.01, window=None, percent=30)
        assert (ten.start, ten.split, ten.end) == (0, 7, 10)

        hundred = live_record(history, 120, 0.01, window=100, percent=30)
        assert (hundred.offset, hundred.split, hundred.end) == (20, 70, 100)

        fitter = LiveFitter(history, lambda *a: None, 0.01)
        try:
            with pytest.raises(ValueError, match="ten"):
                fitter.configure({}, window=9, percent=30, cadence=1.0)
            fitter.configure({}, window=10, percent=30, cadence=1.0)
        finally:
            fitter.stop()
