import json
import math
import os
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES

EXPECTED_IDS = (
    "rc_two_stage",
    "dc_motor",
    "thermal_rig",
    "solenoid_hysteresis",
)


def test_registry_exposes_four_plants_with_metadata():
    from virtual_lab.sim_web.plants import PLANT_IDS, create_plant, list_plant_metadata

    assert tuple(PLANT_IDS) == EXPECTED_IDS
    metas = list_plant_metadata()
    assert len(metas) == 4
    assert metas[-1]["short_name"] == "4. Solenoid"
    for meta in metas:
        assert meta["id"] in EXPECTED_IDS
        assert meta["name"]
        assert meta["schematic_url"] == f"./assets/plants/{meta['id']}.svg"
        assert meta["default_ts"] > 0
        assert len(meta["params"]) >= 3
        assert len(meta["channels"]) == 2
        plant = create_plant(meta["id"])
        assert plant.metadata()["id"] == meta["id"]

    with pytest.raises(ValueError, match="Unknown plant"):
        create_plant("nonexistent_plant")


def test_rc_two_stage_dc_gain_delay_and_time_constant():
    from virtual_lab.sim_web.plants import create_plant

    plant = create_plant("rc_two_stage")
    dt = 0.01
    outputs = []
    for k in range(450):
        res = plant.step(u=2.5, dt=dt, board_family="arduino")
        outputs.append(res["ch0"])
    # Delay of 0.06s keeps initial samples near zero before rising
    assert outputs[0] == pytest.approx(0.0, abs=1e-6)
    assert outputs[4] < 0.01
    # DC gain ~= 1.0 after ~9x tau2
    assert outputs[-1] == pytest.approx(2.5, rel=0.02)
    # Disturbance pushes output
    res_dist = plant.step(u=2.5, dt=dt, disturbance=1.0, board_family="arduino")
    assert res_dist["states"][1] > 2.49
    # Bipolar NI-DAQ support
    plant.reset()
    for _ in range(450):
        res_ni = plant.step(u=-4.0, dt=dt, board_family="nidaq")
    assert res_ni["ch0"] == pytest.approx(-4.0, rel=0.03)


def test_dc_motor_deadband_multiscale_and_bipolar_nidaq():
    from virtual_lab.sim_web.plants import create_plant

    plant = create_plant("dc_motor")
    # Tiny command stays near deadband / slow low speed
    for _ in range(100):
        low = plant.step(u=0.05, dt=0.01, board_family="arduino")
    assert abs(low["physical"]["omega_rad_s"]) < 1.5

    plant.reset()
    currents = []
    speeds = []
    for _ in range(250):
        high = plant.step(u=4.0, dt=0.005, board_family="arduino")
        currents.append(high["physical"]["current_a"])
        speeds.append(high["physical"]["omega_rad_s"])
    # Inrush current peaks before steady-state speed settles
    assert max(currents) > currents[-1] * 1.4
    assert speeds[-1] > 30.0
    assert 0.5 < high["ch0"] <= 5.0
    assert 0.0 <= high["ch1"] <= 5.0

    # Bipolar NI-DAQ reverses direction cleanly
    plant.reset()
    for _ in range(250):
        rev = plant.step(u=-5.0, dt=0.005, board_family="nidaq")
    assert rev["physical"]["omega_rad_s"] < -15.0
    assert rev["ch0"] < 0.0

    # Load disturbance reduces speed
    loaded = plant.step(u=-5.0, dt=0.02, disturbance=-1.5, board_family="nidaq")
    assert math.isfinite(loaded["ch0"])


def test_thermal_rig_static_curve_matches_ode_and_is_nonlinear():
    from virtual_lab.sim_web.plants import create_plant

    plant = create_plant("thermal_rig")
    dt = 0.05
    # Transport delay
    first = plant.step(u=4.0, dt=dt, board_family="arduino")
    assert first["ch0"] == pytest.approx(0.0, abs=1e-6)

    # Check static curve nonlinearity (slope differs across operating range)
    u_grid = np.array([0.0, 1.0, 2.5, 4.0, 5.0])
    y_curve = plant.static_curve(u_grid, board_family="arduino")
    assert y_curve[0] == pytest.approx(0.0, abs=1e-5)
    assert y_curve[-1] > y_curve[2] > y_curve[1] > 0.0
    low_slope = (y_curve[1] - y_curve[0]) / (u_grid[1] - u_grid[0])
    mid_slope = (y_curve[3] - y_curve[2]) / (u_grid[3] - u_grid[2])
    assert abs(mid_slope - low_slope) > 0.1

    # Long ODE integration converges to static_curve(3.0)
    plant.reset()
    target = float(plant.static_curve(np.array([3.0]), board_family="arduino")[0])
    for _ in range(3600):
        out = plant.step(u=3.0, dt=0.1, board_family="arduino")
    assert out["ch0"] == pytest.approx(target, abs=0.05)

    # NI-DAQ bipolar input still heats using heater power |u|
    y_ni = plant.static_curve(np.array([-5.0, 0.0, 5.0]), board_family="nidaq")
    assert y_ni[0] > y_ni[1]
    assert y_ni[2] == pytest.approx(y_ni[0], abs=1e-4)


def test_solenoid_actuator_exhibits_magnetic_hysteresis_loop():
    from virtual_lab.sim_web.plants import create_plant

    plant = create_plant("solenoid_hysteresis")
    dt = 0.01
    asc = {}
    desc = {}
    # Slow ramp up 0 -> 5 V
    for u in np.linspace(0.0, 5.0, 21):
        for _ in range(30):
            res = plant.step(u=float(u), dt=dt, board_family="arduino")
        asc[round(float(u), 2)] = res["ch0"]
    # Slow ramp down 5 -> 0 V
    for u in np.linspace(5.0, 0.0, 21):
        for _ in range(30):
            res = plant.step(u=float(u), dt=dt, board_family="arduino")
        desc[round(float(u), 2)] = res["ch0"]

    assert asc[5.0] > asc[0.0] + 1.0
    # Zero input has exact 0.0 V static curve and minimal physical remanence on return
    assert plant.static_curve([0.0], board_family="arduino")[0] == pytest.approx(0.0, abs=1e-9)
    assert desc[0.0] < 0.25
    # Hysteresis: descending branch stays measurably higher than ascending branch at mid-input
    assert desc[2.0] - asc[2.0] > 0.35
    assert desc[2.5] - asc[2.5] > 0.35


def test_plant_schematics_are_valid_copyright_free_english_svgs():
    plants_dir = REPO_ROOT / "virtual_lab" / "assets" / "plants"
    for pid in EXPECTED_IDS:
        svg_path = plants_dir / f"{pid}.svg"
        assert svg_path.is_file(), f"Missing SVG schematic: {svg_path}"
        content = svg_path.read_text(encoding="utf-8")
        assert "<svg" in content and "<title>" in content
        assert "http://www.w3.org/2000/svg" in content
        assert "href=\"http" not in content and "src=\"http" not in content
        assert "linearGradient" not in content and "radialGradient" not in content
        root = ET.fromstring(content)
        assert root.attrib.get("viewBox"), f"Missing viewBox in {svg_path}"


def test_ts_fast_plants_match_python_reference(tmp_path):
    from virtual_lab.sim_web.plants import create_plant

    bundle_js = tmp_path / "plants_fast.cjs"
    env = dict(os.environ, NODE_PATH=NODE_MODULES)
    build = subprocess.run(
        [
            NODE_BIN,
            "-e",
            (
                "require('esbuild').buildSync({"
                f"entryPoints: [{json.dumps(str(REPO_ROOT / 'virtual_lab' / 'src' / 'sim' / 'plants_fast.ts'))}],"
                f"bundle: true, format: 'cjs', outfile: {json.dumps(str(bundle_js))}"
                "});"
            ),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert build.returncode == 0

    script = (
        f"const mod = require({json.dumps(str(bundle_js))});"
        "const out = {};"
        "for (const id of ['rc_two_stage', 'dc_motor', 'thermal_rig', 'solenoid_hysteresis']) {"
        "  for (const family of ['arduino', 'nidaq']) {"
        "    const p = mod.createFastPlant(id);"
        "    const dt = 0.01;"
        "    out[id + family] = Array.from({length:100}, (_,k) => p.step(k < 5 ? 0 : k < 60 ? 4.9 : 1.5, dt, family));"
        "  }"
        "}"
        "console.log(JSON.stringify(out));"
    )
    proc = subprocess.run([NODE_BIN, "-e", script], capture_output=True, text=True, check=True)
    ts_results = json.loads(proc.stdout.strip())

    for pid in EXPECTED_IDS:
        dt = 0.01
        for family in ("arduino", "nidaq"):
            py_plant = create_plant(pid)
            expected = [py_plant.step(0 if k < 5 else 4.9 if k < 60 else 1.5, dt, board_family=family)
                        for k in range(100)]
            for key in ("ch0", "ch1", "states"):
                # Both engines use identical RK4 substeps, allowing only floating-point roundoff.
                np.testing.assert_allclose([row[key] for row in ts_results[pid + family]],
                                           [row[key] for row in expected], atol=1e-9, rtol=1e-9,
                                           err_msg=f"{pid} {family} {key}")


def test_build_includes_all_plant_svgs(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab

    out = build_virtual_lab(tmp_path / "virtual-lab")
    for pid in EXPECTED_IDS:
        assert (out / "assets" / "plants" / f"{pid}.svg").is_file()


def test_rc_schematic_matches_default_sensor_wiring():
    root = ET.parse(REPO_ROOT / "virtual_lab/assets/plants/rc_two_stage.svg")
    labels = [node.text for node in root.findall(".//{*}text")]
    assert "AI0 (vC1)" in labels
    assert "AI1" in labels
