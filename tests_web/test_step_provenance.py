"""A measured step is reusable only on the bench and route that measured it."""
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("family,i,o,other_i,other_o", [("arduino","A0","D3","A1","D9"),("nidaq","ai0","ao0","ai1","ao1")])
def test_step_reuse_rejects_mismatched_timing_channels_levels_and_plant(family,i,o,other_i,other_o):
    engine=WebSessionEngine(board_family=family)
    cfg=dict(ts=.05,session_duration=15.,input_channel=i,output_channel=o,
             u_init=0.,u_final=5.,step_time=2.)
    step=engine.run_step_response(cfg)
    reuse=dict(use_last_step=True,ts=.05,input_channel=i,output_channel=o,
               ao_min=step["input"][0],ao_max=step["input"][-1])
    assert engine.design_auto_prbs(reuse)["step_probe"]["input"]==step["input"]
    for change in [dict(ts=.02),dict(input_channel=other_i),dict(output_channel=other_o),
                   dict(ao_min=1.),dict(ao_max=4.)]:
        with pytest.raises(ValueError,match="does not match"):
            engine.design_auto_prbs(dict(reuse,**change))
    other=WebSessionEngine(plant_id="dc_motor",board_family=family)
    other.last_step=step
    with pytest.raises(ValueError,match="does not match"):
        other.design_auto_prbs(reuse)
