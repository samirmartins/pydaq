"""The Keep decision uses the configured lags, not a fixed 24-sample minimum."""
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from pydaq.utils.prbs_design import identification_reserve, suggest_prbs_timing
from pydaq.utils.arduino_blocks import adc_scan_floor


@pytest.mark.parametrize("family", ["arduino","nidaq"])
@pytest.mark.parametrize("lag, start", [(3,0.), (10,0.), (10,.119)])
def test_identification_timing_uses_reference_reserve_lag_and_adc_floor(family, lag, start):
    engine = WebSessionEngine(board_family=family)
    ts, duration, tau, settling = .02, 4., .02615, .15
    reserve = identification_reserve(start, ts, arduino=family=="arduino")
    reference = suggest_prbs_timing(tau,settling,ts,duration,periods=1,reserve_time=reserve*ts,
            min_period_samples=max(30,6*(lag+1)),max_samples=1_000_000-reserve,
            min_sample_period=adc_scan_floor(engine.board.adc_profile,1)/1e6 if family=="arduino" else 1e-4)
    plan = engine._prbs_plan(dict(identification_probe=True,session_duration=duration,start_at=start,
                            inp_lag=lag,out_lag=3),ts,tau,settling,0,"Fixture",None)
    assert plan["timing"]["keep"]["bits"] == reference.fallback_plan.bits
    assert plan["timing"]["keep"]["hold"] == reference.fallback_plan.samples_per_bit
    assert plan["timing"]["suggested"] == dict(ts=reference.suggested_period,duration=reference.suggested_duration,
                                 bits=reference.suggested_plan.bits,hold=reference.suggested_plan.samples_per_bit)
    if lag==10 and start==0:
        assert (plan["timing"]["keep"]["bits"],plan["timing"]["suggested"]["bits"]) == (7,9)
        assert plan["timing"]["suggested"]["duration"] == (2.595 if family == "arduino" else 2.555)
