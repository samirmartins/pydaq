"""The dynamic-only end of a MERR sweep must reproduce its FROLS reference."""
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


def recording(seed, binary):
    rng = np.random.default_rng(seed)
    u = rng.choice([0., 5.], 199) if binary else rng.uniform(0., 5., 199)
    y = np.zeros(len(u))
    for i in range(2, len(u)):
        y[i] = .7*y[i-1] + .15*y[i-2] + .18*u[i-2] + rng.normal(0, .01)
    return {"ts": .05, "time": (np.arange(1, len(u)+1)*.05).tolist(),
            "u": u.tolist(), "y": y.tolist()}


def benchmark_recordings():
    from pydaq.utils.excitation import generate_excitation
    cases = {f"binary-{seed}": recording(seed, True) for seed in (5, 33, 81)}
    cases["continuous"] = recording(5, False)
    signals = {
        "aprbs": dict(low=.2, high=4.8, base=2.5, min_hold=.1, max_hold=.35, seed=152),
        "multisine": dict(period=2.5, frequencies=[.4,1.2], amplitudes=[1.2,.8],
                          phases=[0.,50.], bias=2.5, seed=87),
    }
    for kind, parameters in signals.items():
        u = np.asarray(generate_excitation(kind,199,.05,**parameters).values)
        y = np.zeros(len(u)); rng=np.random.default_rng(67)
        for i in range(2,len(y)):
            y[i]=.68*y[i-1]+.13*y[i-2]+.19*u[i-2]+.012*rng.normal()
        cases[kind] = dict(ts=.05,time=(np.arange(1,len(u)+1)*.05).tolist(),u=u.tolist(),y=y.tolist())
    return cases


@pytest.mark.timeout(180)
def test_pyodide_pareto_families_against_independent_v009_reports(tmp_path, shared_simulator_bundle):
    bundle = shared_simulator_bundle
    cases = {method+"-"+name: dict(method=method, recording=rec)
             for name,rec in benchmark_recordings().items() for method in ("merr","ails")}
    cases["absolute-crop"] = dict(method="merr", recording=dict(cases["merr-binary-81"]["recording"], offset=37))
    source, output = tmp_path / "cases.json", tmp_path / "reports.json"
    source.write_text(json.dumps(cases))
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent / "e2e" / "pareto_replay.cjs"),
                        server.base_url, str(source), str(output)], check=True, timeout=165,
                       env=dict(os.environ, NODE_PATH=NODE_MODULES))
    reference = json.loads((Path(__file__).parent/"fixtures"/"release_pareto_families.json").read_text())
    for name, report in json.loads(output.read_text()).items():
        if name == "absolute-crop":
            ref = reference["merr-binary-81"]
            absolute = {key: [37+i for i in bounds] for key,bounds in ref["partitions"].items()}
            compare_family(dict(ref, partitions=absolute), report, name)
        else:
            compare_family(reference[name],report,name)


def compare_family(expected, actual, name):
    for key in ("front","extremes","partitions"):
        assert actual[key] == expected[key], (name,key)
    assert len(expected["models"]) == len(actual["models"]), name
    for ref, observed in zip(expected["models"],actual["models"],strict=True):
        assert observed["terms"] == ref["terms"], name
        for w_ref,w_obs in zip(ref["weights"],observed["weights"],strict=True):
            np.testing.assert_allclose(w_obs,w_ref,atol=1e-15,rtol=0)
        np.testing.assert_allclose(observed["costs"],ref["costs"],atol=1e-11,rtol=1e-10)
        np.testing.assert_allclose(observed["coefficients"],ref["coefficients"],atol=1e-11,rtol=1e-10)


def test_cpython_pareto_families_against_the_same_release_reports():
    from virtual_lab.sim_web.engine import WebSessionEngine
    expected=json.loads((Path(__file__).parent/"fixtures"/"release_pareto_families.json").read_text())
    for name,record in benchmark_recordings().items():
        for method in ("merr","ails"):
            engine=WebSessionEngine()
            curve=engine.preview_pareto_setup(dict(method=method,source="poly",points=10,low=0.,high=5.,
                     count=10,preview=5,gain=False,coefficients=[0.,.5]))["curve"]
            actual=engine.run_pareto_analysis(dict(recording=record,method=method,static_source="theoretical",
                     static_recording=curve,degree=2,inp_lag=3,out_lag=3,num_info_values=6,
                     information_criterion="aic",count=10,shares=[60,20,20]))["report"]
            compare_family(expected[method+"-"+name],actual,name)
