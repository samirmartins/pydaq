"""Exercise a released, combined NCbT recording through the real browser picker."""

import os
from pathlib import Path
import subprocess
from zipfile import ZipFile

import numpy as np
import pytest

from pydaq.guis.data_driven_control_arduino_widget import estimate_rho_from_files
from virtual_lab.sim_web.engine import WebSessionEngine
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(125)
def test_ncbt_combined_recording_reopens_for_estimation_and_control(shared_simulator_bundle, tmp_path):
    cfg = dict(mode="simulation", ts=.01, setpoint=2.5, l=20,
               beta=[[[1], [1, -1]], [[0, 1], [1, -1]]],
               plant_num=[0, .2], plant_den=[1, -.8], num_m=[0, .25], den_m=[1, -.75],
               excitation_source="prbs", seed=1, prbs_bits=7, var_tb=1, ao_min=0, ao_max=4,
               collect_duration=4.335, control_duration=2.)
    recording = WebSessionEngine().run_ddc_ncbt(cfg)
    path = tmp_path / "prbs.dat"
    path.write_text(recording["artifacts"][path.name], encoding="utf-8")
    def native_estimate(source):
        _, rho, _ = estimate_rho_from_files(
            str(source), "", "", "", beta=cfg["beta"], num_M=cfg["num_m"], den_M=cfg["den_m"],
            period=cfg["ts"], l=cfg["l"], numerator=cfg["plant_num"], denominator=cfg["plant_den"],
            setpoint=cfg["setpoint"], unit="Voltage (V)",
        )
        return rho

    rho = native_estimate(path)
    expected = "Open-loop NCbT: rho = [" + ", ".join(f"{value:.4f}" for value in rho) + "]"
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).with_name("e2e") / "ncbt_recorded_workbench.cjs"),
             server.base_url, str(path), expected],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=105, check=True,
        )

    for family in ("arduino", "nidaq"):
        target = tmp_path / family
        target.mkdir()
        with ZipFile(str(path) + f".{family}.zip") as archive:
            for name in ("excitation.dat", "timing.json"):
                (target / name).write_bytes(archive.read(name))
        np.testing.assert_allclose(native_estimate(target / "excitation.dat"), rho, rtol=1e-11, atol=1e-11)
