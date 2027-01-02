"""Scientific contracts from the released desktop Pareto setup."""
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


def polynomial(**changes):
    return dict(dict(method="ails", source="poly", points=10, low=0., high=5.,
                     count=21, preview=5, gain=True, coefficients=[0., .5]), **changes)


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
def test_live_preview_keeps_two_objectives_when_offline_includes_gain(family):
    engine = WebSessionEngine(board_family=family)
    curve = engine.preview_pareto_setup(polynomial())["curve"]
    assert curve["gain"] == pytest.approx([.5]*10)
    with pytest.raises(ValueError, match="triangular"):
        engine.preview_pareto_setup(polynomial(count=20))
    with pytest.raises(ValueError, match="weights"):
        engine.preview_pareto_setup(polynomial(preview=1))


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
def test_range_uses_applied_waveform_without_advancing_the_plant(family, monkeypatch):
    engine = WebSessionEngine(board_family=family)
    monkeypatch.setattr(engine, "_run_plant_series", lambda *a, **k: pytest.fail("Unrequested acquisition"))
    cfg = {"excitation": "aprbs", "source_params": {"low":1.17, "high":3.73, "base":2.44,
           "min_hold": .05, "max_hold":.1, "seed":2}, "ts":.05,"session_duration":4.,
           "output_channel":"D3" if family=="arduino" else "ao0", "ao_min":0., "ao_max":5.}
    samples = engine._applied(engine._excitation(cfg, .05), cfg["output_channel"])
    observed = engine.pareto_input_range(cfg)
    assert observed == pytest.approx([min(samples), max(samples)])
    assert observed[0] > 0 and observed[1] < 5


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
def test_independent_measurements_survive_fit_and_refinement_without_training(family):
    engine = WebSessionEngine(board_family=family)
    rows = [[j/2, j/4+.01] for j in range(10)]
    plain = polynomial(gain=False, count=10)
    setup = engine.preview_pareto_setup(dict(plain, measurementName="bench.csv",
        measurements="\n".join(f"{u},{y}" for u,y in rows)))
    cfg = dict(method="merr", ts=.05, session_duration=16., degree=1, count=10,
               static_source="theoretical", static_recording=setup["curve"])
    fit = engine.run_pareto_analysis(cfg)
    details = fit["report"]["theory_check"]
    assert details["source"] == "bench.csv" and details["points"] == rows
    assert (details["samples"],details["rmse"],details["bias"]) == pytest.approx((10,.01,-.01))
    assert fit["static_curve"]["theory_check"] == details
    control = engine.run_pareto_analysis(dict(cfg, recording=fit["recording"],
                                     static_recording=engine.preview_pareto_setup(plain)["curve"]))
    assert control["report"]["models"] == fit["report"]["models"]
    refined = engine.run_pareto_analysis(dict(cfg, method="ails", recording=fit["recording"],
                               static_recording=fit["static_curve"], refine_index=fit["suggestion"]))
    assert refined["report"]["theory_check"] == details


def test_sweep_preview_enforces_independent_source_point_limits_without_truncating():
    engine=WebSessionEngine()
    base=dict(method="merr",source="sweep",gain=False,count=10,preview=5,
              allow_sweep=True,points=61,low=0.,high=5.)
    assert engine.preview_pareto_setup(base)["curve"] is None
    for count in (62, 3, 4.5):
        with pytest.raises(ValueError,match="4.*61"):
            engine.preview_pareto_setup(dict(base,points=count))
    assert len(engine.preview_pareto_setup(dict(base,source="poly",coefficients=[0.,1.],points=101))["curve"]["u"])==101
    for low,high in [(-11.,5.),(0.,11.),(float("nan"),5.)]:
        with pytest.raises(ValueError,match="limits"):
            engine.preview_pareto_setup(dict(base,low=low,high=high))
