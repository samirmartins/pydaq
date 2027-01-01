"""Released sweep calibration uses a confirmed settling time before probing again."""
from types import SimpleNamespace

import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from pydaq.utils.static_identification import StaticSweepSettings


@pytest.mark.parametrize("family",["arduino","nidaq"])
def test_confirmed_settling_time_precedes_probe_and_absence_falls_back(family,monkeypatch):
    engine=WebSessionEngine(board_family=family)
    base=dict(ts=.05,u_min=0.,u_max=2.,points=4,return_sweep=False,auto_hold=True,settle_s=.8,max_hold=8.)
    probes=[]
    def record_probe(*args):
        probes.append(args[1:])
        return [],[],[],SimpleNamespace(settling_time=.45)
    monkeypatch.setattr(engine,"_probe_step",record_probe)
    def opened(cfg):
        engine.static_start(cfg)
        settings=engine._static[0].settings
        engine.static_cancel({})
        return settings.min_hold,settings.max_hold
    def expected(value):
        settings=StaticSweepSettings().with_settling_time(value,.05)
        return settings.min_hold,settings.max_hold
    assert opened(dict(base,confirmed_settling=.3))==expected(.3)
    assert probes==[]
    assert opened(dict(base,confirmed_settling=float("nan")))==expected(.45)
    assert probes==[(.05,0.,2.)]
    def unsettled(*args):
        raise ValueError("Step did not settle within the time limit.")
    monkeypatch.setattr(engine,"_probe_step",unsettled)
    assert opened(base)==(.8,8.)


def test_switching_device_discards_incompatible_sweep_and_active_session():
    engine=WebSessionEngine()
    cfg=dict(ts=.05,u_min=0.,u_max=2.,points=4,return_sweep=False)
    engine.run_static_sweep(cfg)
    assert engine.last_static_sweep is not None
    engine.static_start(cfg)
    engine.select_board("nidaq")
    assert engine.last_static_sweep is None
    with pytest.raises(ValueError,match="No active sweep"):
        engine.static_next({})
