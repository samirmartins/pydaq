"""Run the hardware example notebooks against the simulated boards."""

import json
import time
from pathlib import Path

import fakes
import matplotlib.pyplot as plt
import pytest

HARDWARE = sorted((Path(__file__).resolve().parents[2] / "examples" / "hardware").glob("*.ipynb"))
# Every notebook runs on both boards, chosen by `board = "arduino"`.
ARDUINO = NIDAQ = HARDWARE
# Notebooks that run the control loop themselves instead of a whole session.
NIDAQ_LOOPS = [p for p in HARDWARE if "update_plot_nidaq" in p.read_text(encoding="utf-8")]


def test_every_hardware_notebook_lets_the_user_choose_the_board():
    def code(path):
        return "".join(
            "".join(c["source"]) for c in json.loads(path.read_text(encoding="utf-8"))["cells"]
        )

    assert [p.name for p in HARDWARE if 'board = "arduino"' not in code(p)] == []


@pytest.fixture
def run(monkeypatch, tmp_path, clock):
    """Execute the code cells of a notebook in a temporary folder and in virtual time."""
    # Some notebooks run their loop in the main thread, so here every sleep moves the clock.
    monkeypatch.setattr(time, "sleep", lambda seconds: setattr(clock, "now", clock.now + seconds))
    monkeypatch.setattr(plt, "show", lambda *args, **kwargs: None)
    monkeypatch.chdir(tmp_path)

    def execute(path, board="arduino", **changes):
        namespace = {}
        for index, cell in enumerate(json.loads(path.read_text(encoding="utf-8"))["cells"]):
            if cell["cell_type"] != "code":
                continue
            source = "".join(cell["source"]).replace('board = "arduino"', f'board = "{board}"')
            for name, value in changes.items():
                source = source.replace(f"\n{name} = None", f"\n{name} = {value!r}")
            exec(compile(source, f"{path.name}#cell{index}", "exec"), namespace)
        return namespace

    return execute


@pytest.mark.parametrize("path", ARDUINO, ids=lambda p: p.stem)
def test_arduino_notebooks_leave_the_outputs_at_zero(path, run, arduino):
    arduino.plant = fakes.first_order(pin=3)
    run(path)
    assert arduino.reads > 0
    assert not any(arduino.duty.values())


@pytest.mark.parametrize("path", NIDAQ, ids=lambda p: p.stem)
def test_nidaq_notebooks_close_their_tasks_and_leave_the_outputs_at_zero(path, run, nidaq):
    nidaq.plant = fakes.first_order(pin=0)
    run(path, board="nidaq")
    assert nidaq.tasks and nidaq.closed >= len(nidaq.tasks)
    assert not any(nidaq.ao_now.values())


@pytest.mark.parametrize("path", NIDAQ_LOOPS, ids=lambda p: p.stem)
def test_nidaq_loops_stop_without_the_driver(path, run, no_driver):
    with pytest.raises(RuntimeError, match="NI-DAQ"):
        run(path, board="nidaq")


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_identification_notebook_designs_prbs_from_step(board, run, arduino, nidaq, tmp_path):
    source = next(p for p in HARDWARE if p.stem == "example_system_identification")
    automatic = tmp_path / source.name
    automatic.write_text(
        source.read_text(encoding="utf-8").replace(
            "automatic_prbs = False", "automatic_prbs = True"
        ),
        encoding="utf-8",
    )
    arduino.plant = fakes.first_order(pin=3)
    nidaq.plant = fakes.first_order(pin=0)
    result = run(automatic, board)
    assert result["plan"].periods == 1
    assert result["g"].acquired_model is not None
    assert not any(arduino.duty.values()) and not any(nidaq.ao_now.values())
