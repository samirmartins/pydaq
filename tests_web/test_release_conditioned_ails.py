"""Preserve v0.0.9 choices on conditioned fits of synthetic RC and motor recordings."""

import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


FIXTURES = Path(__file__).parent / "fixtures" / "release_conditioned_ails.json"


def compare(report, expected, name):
    for key in ("front", "extremes", "partitions"):
        assert report[key] == expected[key], (name, key)
    assert len(report["models"]) == len(expected["models"]), name
    for observed, native in zip(report["models"], expected["models"], strict=True):
        assert observed["terms"] == native["terms"], name
        for actual_weight, reference_weight in zip(observed["weights"], native["weights"], strict=True):
            np.testing.assert_allclose(actual_weight, reference_weight, rtol=0, atol=1e-15)
        np.testing.assert_allclose(observed["coefficients"], native["coefficients"], rtol=0, atol=1e-10)
        np.testing.assert_allclose(observed["costs"], native["costs"], rtol=0, atol=1e-10)
    def rejected(entry):
        return [(tuple(row[0]), row[1]) for row in entry["rejected"]]

    assert rejected(report) == rejected(expected), name


def test_conditioned_ails_matches_the_released_matrix_and_stability_choices():
    cases = json.loads(FIXTURES.read_text())
    for name, entry in cases.items():
        u, y, *gain = zip(*entry["static"])
        static = dict(u=u, y=y)
        if gain:
            static["gain"] = gain[0]
        report = WebSessionEngine().run_pareto_analysis(dict(
            recording=entry["recording"], method="ails", static_source="imported",
            static_recording=static, count=entry.get("count", 10), include_static_gain=entry.get("gain", False), degree=2,
            inp_lag=3, out_lag=3, num_info_values=6,
            information_criterion="aic", shares=[60, 20, 20],
        ))["report"]
        compare(report, entry["expected"], name)


@pytest.mark.timeout(120)
def test_conditioned_ails_matches_the_release_in_the_actual_browser(shared_simulator_bundle, tmp_path):
    output = tmp_path / "reports.json"
    cases = json.loads(FIXTURES.read_text())
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_conditioned_ails.cjs"),
             server.base_url, str(FIXTURES), str(output)], check=True, timeout=105,
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
    reports = json.loads(output.read_text())
    assert reports.keys() == cases.keys()
    for name, pair in reports.items():
        for report in pair:
            compare(report, cases[name]["expected"], name)
