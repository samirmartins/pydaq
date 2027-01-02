"""The live Pareto family scores the published live window, never an offline holdout."""
from types import SimpleNamespace

import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.live_pareto import fit_pareto_preview
from pydaq.utils.static_identification import StaticCurve


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("window", [(0, 96, 140), (23, 99, 140)])
def test_preview_uses_actual_live_split_and_selected_fit(board, window):
    engine = WebSessionEngine(board_family=board)
    record = engine.prepare_offline_recording(dict(ts=.05, session_duration=8., excitation="prbs", seed=81))
    curve = StaticCurve.from_polynomial([0., .5], 0, 5, 10)
    cfg = dict(recording=record, live_window=window, live_active=True, degree=2, inp_lag=3, out_lag=2,
               method="merr", count=5, static_recording=dict(u=curve.samples[:,0], y=curve.samples[:,1]))
    start, split, end = window
    ref_record = IdentificationRecord(record["u"], record["y"], record["time"], start, split, end, (.05, "s"), None)
    experiment = engine._model(cfg, .05)
    reference = fit_pareto_preview(experiment, ref_record, experiment._comparison_settings(None),
                        SimpleNamespace(curve=curve, method="merr", preview_count=5))
    result = engine.run_pareto_analysis(cfg)
    assert result["report"]["partitions"] == dict(training=[start,split], validation=[split,end],
                                                 validation_score=[split+3,end])
    assert result["test_start"] is None and result["counts"] == [split-start, end-split]
    assert result["report"]["front"] == list(reference.result.front)
    for i, point in enumerate(reference.result.points):
        np.testing.assert_allclose(result["points"][i]["prediction"], point.dynamic_prediction)
        inspected = engine.pareto_inspect({"index":i})
        assert inspected["time_valid"] == record["time"][split+3:end]
        np.testing.assert_allclose(inspected["yhat_valid"], point.dynamic_prediction)
    with pytest.raises(ValueError, match="live|independent"):
        engine.pareto_test({"index":0})


@pytest.mark.timeout(120)
def test_workbench_keeps_clicked_pareto_candidate(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path

    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent/"e2e"/"live_pareto_keep.cjs"), server.base_url],
                       check=True, timeout=100, env=dict(os.environ, NODE_PATH=NODE_MODULES))


def test_selection_is_bound_to_its_published_family():
    engine = WebSessionEngine()
    rec = engine.prepare_offline_recording(dict(ts=.05, session_duration=8., excitation="prbs", seed=81))
    cfg = dict(recording=rec, live_active=True, method="merr", count=3,
               static_recording=dict(u=[0,1,2,3,4,5], y=[0,.5,1,1.5,2,2.5]))
    first = engine.run_pareto_analysis(dict(cfg, live_window=[0,70,110]))
    second = engine.run_pareto_analysis(dict(cfg, live_window=[0,90,140]))
    assert first["publication"] != second["publication"]
    fit = engine.pareto_inspect(dict(index=1, publication=first["publication"]))
    assert fit["time_valid"] == first["validation_time"]
    np.testing.assert_allclose(fit["yhat_valid"], first["points"][1]["prediction"])
    with pytest.raises(ValueError, match="no longer available"):
        engine.pareto_inspect(dict(index=1, publication=-1))
