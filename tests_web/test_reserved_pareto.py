"""An exploratory acquisition cannot become an independent holdout by reopening the panel."""
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
def test_exploratory_record_never_scores_the_reserved_interval(family, monkeypatch):
    engine = WebSessionEngine(board_family=family)
    cfg = dict(ts=.05, session_duration=12., degree=1, method="merr", count=5)
    study = engine.run_pareto_analysis(dict(cfg, exploratory=True))
    import pydaq.utils.multiobjective_identification as multi
    monkeypatch.setattr(multi, "score_selected_model", lambda *args: pytest.fail("Held-out samples were read"))
    for shares in (None, [55,25,20]):
        explored = study if shares is None else engine.run_pareto_analysis(dict(cfg,recording=study["recording"],shares=shares))
        assert explored["report"]["exploratory"]
        with pytest.raises(ValueError, match="[Ee]xploratory"):
            engine.pareto_test(dict(index=explored["suggestion"]))


def test_repartitioning_the_same_record_does_not_unlock_a_second_evaluation():
    engine = WebSessionEngine()
    cfg = dict(ts=.05, session_duration=12., degree=1, method="merr", count=5)
    first = engine.run_pareto_analysis(cfg)
    with pytest.raises(ValueError, match="Select"):
        engine.pareto_test({"index":-1})
    engine.pareto_test({"index":first["suggestion"]})
    reopened = engine.run_pareto_analysis(dict(cfg,recording=first["recording"],shares=[55,15,30]))
    assert reopened["tested"]
    with pytest.raises(ValueError, match="already"):
        engine.pareto_test({"index":reopened["suggestion"]})
