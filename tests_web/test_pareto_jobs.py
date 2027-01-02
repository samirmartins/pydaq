"""Cooperative fitting retains the previously published family until all candidates finish."""
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("method", ["merr", "ails"])
def test_cancel_and_complete_publish_only_whole_families(method):
    engine = WebSessionEngine()
    rec = engine.prepare_offline_recording(dict(ts=.05, session_duration=8, seed=81))
    cfg = dict(recording=rec, method=method, count=5, degree=1)
    prior = engine.run_pareto_analysis(cfg)
    old = engine._last_pareto
    first = engine.run_pareto_analysis(dict(cfg, cooperative=True))
    assert "job" in first and "points" not in first
    step = engine.pareto_advance(first)
    assert step["total"] > 0 and step["phase"]
    assert engine._last_pareto is old
    engine.pareto_cancel(first)
    with pytest.raises(ValueError, match="active"):
        engine.pareto_advance(first)
    assert engine._last_pareto is old
    fresh = engine.run_pareto_analysis(dict(cfg, cooperative=True))
    with pytest.raises(ValueError, match="active"):
        engine.pareto_cancel(first)
    phases = []
    while True:
        step = engine.pareto_advance(fresh)
        if "result" in step:
            break
        phases.append((step["phase"],step["completed"],step["total"]))
        assert engine._last_pareto is old
    assert sum(phase.startswith("Evaluating") for phase, _, _ in phases) >= len(prior["points"])
    assert step["result"]["report"]["models"] == prior["report"]["models"]
    assert step["result"]["front_indices"] == prior["front_indices"]
