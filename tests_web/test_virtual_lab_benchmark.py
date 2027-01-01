"""Real-device entry points for the simulated board inventory and benchmark."""
import os
import subprocess
from pathlib import Path

from scripts.build_virtual_lab import build_virtual_lab
from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, WHEELS_CACHE, StaticSubpathServer


def test_single_default_arduino_in_all_workbench_and_tool_selectors(tmp_path):
    target = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=target, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(target) as srv:
        subprocess.run([NODE_BIN, str(Path(__file__).with_name("e2e") / "benchmark_boards.cjs"), srv.base_url],
                       check=True, env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75)


def test_benchmark_measures_operations_on_an_isolated_twin(monkeypatch):
    import numpy as np
    import pytest
    from virtual_lab.sim_web.boards import VirtualArduinoBoard
    from virtual_lab.sim_web.engine import WebSessionEngine

    calls = []
    original = VirtualArduinoBoard.step_plant
    def record(board, plant, u, dt, **kwargs):
        calls.append((plant, board.port, tuple(kwargs["channels"]), kwargs["output_channel"], u))
        return original(board, plant, u, dt, **kwargs)

    monkeypatch.setattr(VirtualArduinoBoard, "step_plant", record)
    eng = WebSessionEngine(plant_id="dc_motor")
    result = eng.run_benchmark(dict(device="COM3", channels=2, trial_s=.005))
    assert calls, "Measure actual virtual I/O, not a fixed table or synthetic percentiles"
    assert all(plant is not eng.plant and port == "COM3" and u == 0 for plant, port, _, _, u in calls)
    assert eng.plant.t == 0
    assert {c[2] for c in calls} == {("A0", "A1"), ("A0",)}
    assert {c[3] for c in calls} == {None, "D9"}
    assert set(result["workloads"]) == {"Acquisition", "Open-Loop (Step)", "System Identification"}
    for name, rows in result["workloads"].items():
        for mode, row in rows.items():
            inputs = 1 if name == "System Identification" else 2
            floor = VirtualArduinoBoard(adc_profile=mode).min_scan_period_us(inputs)
            assert row["board_floor_ms"] == pytest.approx(floor / 1000)
            assert row["worker_hz"] == pytest.approx(row["scans"] / row["elapsed_s"])
            assert row["effective_hz"] == pytest.approx(min(row["worker_hz"], 1e6/floor))
    ctl = result["control"]
    assert ctl["p99_ms"] == pytest.approx(np.percentile(ctl["histogram_ms"], 99))
    assert sum(row["scans"] for group in result["workloads"].values() for row in group.values()) + ctl["cycles"] == len(calls)
    assert "D9" in result["report_text"] and "no USB" in result["report_text"]


def test_benchmark_cancellation_releases_probe_and_ni_uses_selected_device():
    import pytest
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(board_family="nidaq")
    frame = eng.benchmark_start(dict(device="Dev2", channels=2, trial_s=.065))
    assert not frame["done"] and frame["progress"] == 0
    frame = eng.benchmark_next({})
    assert not frame["done"] and 0 < frame["progress"] < 1
    eng.benchmark_cancel({})
    with pytest.raises(ValueError, match="No active benchmark"):
        eng.benchmark_next({})
    result = eng.run_benchmark(dict(device="Dev2", channels=2, trial_s=.005))
    assert set(result["acquisition"]) == {"timed"}
    assert result["acquisition"]["timed"]["board_floor_ms"] == pytest.approx(.008)
    assert "USB-6211" in result["report_text"] and "ao0" in result["report_text"]
    for fault in ("disconnected", "timeout", "driver_missing"):
        with pytest.raises((ConnectionError, TimeoutError, RuntimeError)):
            eng.benchmark_start(dict(device="Dev2", fault=fault))


def test_legacy_firmware_uses_timed_floor_for_control_and_does_not_expose_adc_profiles():
    from virtual_lab.sim_web.engine import WebSessionEngine
    from pydaq.utils.arduino_protocol import min_stream_period_us

    result = WebSessionEngine().run_benchmark(dict(
        device="COM1", channels=2, trial_s=.005, fault="legacy_firmware",
    ))
    floor_ms = min_stream_period_us(2, board="UNO") / 1000
    assert set(result["acquisition"]) == {"timed"}
    assert result["acquisition"]["timed"]["board_floor_ms"] == floor_ms
    assert result["control"]["recommended_ms"] >= floor_ms
    assert "PYDAQ3" in result["report_text"]

def test_ni_benchmark_respects_device_input_multiplexing_and_output_update_rate():
    import pytest
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(board_family="nidaq")
    for device, max_ai, max_ao in (("Dev1", 10000, 150), ("Dev2", 250000, 250000)):
        result = eng.run_benchmark(dict(device=device, channels=4, trial_s=.005))
        scan = result["acquisition"]["timed"]
        assert scan["board_floor_ms"] == pytest.approx(4000/max_ai)
        assert scan["effective_hz"] == pytest.approx(min(scan["worker_hz"], max_ai/4))
        assert result["control"]["recommended_ms"] >= max(4000/max_ai, 1000/max_ao)
        assert "aggregate AI" in result["report_text"]
    with pytest.raises(ValueError, match="between 1 and 4"):
        eng.run_benchmark(dict(device="Dev1", terminal="Diff", channels=5, trial_s=.005))
    assert eng.run_benchmark(dict(device="Dev1", terminal="RSE", channels=8, trial_s=.005))["acquisition"]
