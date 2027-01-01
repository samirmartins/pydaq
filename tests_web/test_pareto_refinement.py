"""A release refinement freezes a selected MERR structure and its confirmed weight grid."""
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
def test_refinement_only_from_untested_merr_and_inherits_weight_grid(family):
    engine = WebSessionEngine(board_family=family)
    cfg = dict(method="merr", count=7, degree=2, out_lag=3, inp_lag=3, session_duration=10,
               ts=.05, static_source="theoretical", coefficients=[0,.5])
    first = engine.run_pareto_analysis(cfg)
    data = dict(cfg, recording=first["recording"], method="ails")
    selected = first["suggestion"]
    refined = engine.run_pareto_analysis(dict(data, refine_index=selected, count=15))
    assert refined["weights"] == first["weights"]
    assert refined["report"]["models"][1]["terms"] == first["report"]["models"][selected]["terms"]
    with pytest.raises(ValueError, match="untested MERR"):
        engine.run_pareto_analysis(dict(data, refine_index=0))
    engine.run_pareto_analysis(dict(data, method="merr"))
    engine.pareto_test(dict(index=0))
    with pytest.raises(ValueError, match="untested MERR"):
        engine.run_pareto_analysis(dict(data, refine_index=0))
