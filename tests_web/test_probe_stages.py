"""Calibration publishes cancellable stages before fitting and designing excitation."""
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("cancel_at", [None, "estimate", "design"])
def test_operator_can_stop_between_probe_calculations(board, cancel_at):
    engine = WebSessionEngine(board_family=board, plant_id="rc_two_stage")
    cfg = dict(ts=.05, session_duration=4., ao_min=1., ao_max=4.)
    state = engine.prbs_probe_start(cfg)
    stages = []
    while "plan" not in state:
        stage = state.get("stage", "acquire")
        if not stages or stage != stages[-1]:
            stages.append(stage)
        if stage == cancel_at:
            engine.prbs_probe_cancel({})
            with pytest.raises(ValueError, match="No active step probe"):
                engine.prbs_probe_next({})
            return
        state = engine.prbs_probe_next({})
    assert cancel_at is None, "The operation finished without offering the requested cancellation point"
    assert stages == ["acquire", "estimate", "design"]
    assert state["plan"]["tau_s"] > 0
