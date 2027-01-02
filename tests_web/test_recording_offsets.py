"""The reports refer to the original recording, not the cropped in-memory arrays."""
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from tests_web.test_pareto_replay import recording


@pytest.mark.parametrize("method", ["offline", "merr"])
def test_cropped_live_record_uses_absolute_right_open_intervals(method):
    engine = WebSessionEngine()
    rec = recording(81, True)
    rec["offset"] = 37
    cfg = dict(recording=rec, method=method, degree=1, count=5, inp_lag=2, out_lag=2,
               out_lag_max=2, inp_lag_max=2, methods=["frols"], budget=2)
    expected = dict(training=[37,156], validation=[156,196], test=[196,236],
                    validation_score=[158,196], test_score=[198,236])
    if method == "offline":
        result = engine.run_offline_search(cfg)
        intervals = result["report"]["intervals"]
        assert {k:v["indices"] for k,v in intervals.items()} == expected
        assert intervals["test_score"]["time_s"] == [rec["time"][161],rec["time"][-1]]
    else:
        result = engine.run_pareto_analysis(cfg)
        assert result["report"]["partitions"] == expected
        assert result["validation_time"] == rec["time"][121:159]
    assert result["recording"]["offset"] == 37
    replay = engine.prepare_offline_recording(dict(recording=result["recording"]))
    assert replay["offset"] == 37 and replay["time"] == rec["time"]
