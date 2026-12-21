import numpy as np
import pytest

from pydaq.get_model import GetModel


@pytest.mark.parametrize("kind, parameters", [
    ("prbs", {}),
    ("aprbs", dict(low=1, high=4, base=2.5, min_hold=.1, max_hold=.3, seed=3)),
    ("multisine", dict(period=2, frequencies=[1.0, 2.0], amplitudes=[.4, .35], phases=None, bias=2.5, seed=2)),
    ("chirp", dict(start=.5, end=2.0, sweep="linear", duration=2, amplitude=1, bias=2.5)),
    ("band_limited_noise", dict(low_frequency=.4, high_frequency=2.5, rms=.2, bias=2.5, seed=2)),
    ("ternary", dict(low=1, middle=2.5, high=4, hold=.3, seed=4)),
    ("double_pulse", dict(base=1, first_level=3, second_level=2, lead=.2, first=.5, gap=.3, second=.5, tail=.2)),
])
def test_live_excitation_has_reproducible_period_and_pwm_edges(kind, parameters):
    model = GetModel(ts=.05, session_duration=6, prbs_bits=3)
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
