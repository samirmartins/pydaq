import numpy as np
import pytest

from fakes import Plant
from pydaq.get_model import GetModel


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_static_sweep_measures_both_branches_and_releases_output(board, arduino, nidaq, clock, tmp_path):
    from pydaq.utils.live_identification import LiveHistory
    from pydaq.utils.static_identification import StaticSweepSettings

    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(.54, .23, inputs=(pin,))
    obj = GetModel(device="Arduino" if board == "arduino" else "Dev1", ts=.04, save=False)
    obj.path = str(tmp_path)
    setup = StaticSweepSettings(low=1., high=4., points=5, min_hold=.48, max_hold=1.8, return_sweep=True)
    sweep = setup.plan(obj.ts, arduino=board == "arduino")
    events = []
    with LiveHistory() as history:
        obj._run_live_acquisition(board, sweep, history, lambda session: events.append(history.count))
        assert history.count > 60
    assert obj.identification_error is None
    assert sweep.done and len(sweep.points) == 9
    ascending = sweep.curve("ascending").samples
    descending = sweep.curve("descending").samples
    np.testing.assert_allclose(ascending, descending[::-1], atol=.025)
    np.testing.assert_allclose(ascending[:, 1], .23 / .46 * ascending[:, 0], atol=.025)
    assert events
    if board == "arduino":
        assert not arduino.is_open and arduino.sent[-1] == "9:0"
        assert len([msg for msg in arduino.sent if msg.startswith("Q:")]) == 9
    else:
        assert nidaq.written[-1] == 0 and all(not task.started for task in nidaq.tasks)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_cancelled_static_sweep_does_not_publish_incomplete_curve(board, arduino, nidaq, clock):
    from pydaq.utils.live_identification import LiveHistory
    from pydaq.utils.static_identification import StaticSweepSettings

    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(.54, .23, inputs=(pin,))
    obj = GetModel(device="Arduino" if board == "arduino" else "Dev1", ts=.04, save=False)
    sweep = StaticSweepSettings(points=5).plan(obj.ts, arduino=board == "arduino")
    with LiveHistory() as history:
        obj._run_live_acquisition(board, sweep, history, lambda session: session.request_stop())
    with pytest.raises(ValueError, match="incomplete"):
        sweep.curve("ascending")
    assert arduino.sent[-1] == "9:0" if board == "arduino" else nidaq.written[-1] == 0


def test_static_sweep_refuses_indistinct_pwm_levels_and_an_unsettled_plateau():
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match="distinct"):
        StaticSweepSettings(low=1.000, high=1.015, points=5).plan(.04, arduino=True)
    sweep = StaticSweepSettings(points=5, min_hold=.32, max_hold=.6).plan(.04, arduino=False)
    with pytest.raises(ValueError, match="did not settle"):
        for time in np.arange(0, 1., .04):
            sweep.observe(time, sweep.current, float(time))
    assert not sweep.points


def test_fixed_pareto_run_acquires_the_static_curve_before_the_dynamic_signal(arduino, clock, tmp_path, monkeypatch):
    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.utils.static_identification import StaticSweepSettings

    arduino.plant = Plant(.54, .23, inputs=(9,))
    obj = GetModel(device="Arduino", ts=.04, prbs_bits=3, session_duration=5, start_save_time=0,
                   inp_lag=1, out_lag=1, degree=1, ext_lsq=False, save=True)
    obj.path = str(tmp_path)
    obj.pareto_setup = ParetoSetup(sweep=StaticSweepSettings(1., 4., points=5, min_hold=.48, max_hold=1.8))
    visited = []

    def opened(record, settings, previously_seen, *, setup):
        assert setup.curve.source == "Measured" and not previously_seen
        assert (tmp_path / "static_curve_ascending.dat").is_file()
        assert (tmp_path / "input.dat").is_file()
        assert len(record.time) > len(setup.curve.samples)
        visited.append(setup)

    monkeypatch.setattr(obj, "_open_pareto", opened)
    obj.get_model_arduino()
    assert obj.identification_error is None and visited
    assert not arduino.is_open
