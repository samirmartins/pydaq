"""Release-gate regressions for industrial safety and protocol isolation."""

import ast
from pathlib import Path

import pytest

from pydaq.backends import ActuatorGuard, BackendSessionContext, TagSpec
from tests.unit.test_industrial_sessions import MV, PV, plant


def test_protocol_modules_are_gui_independent():
    root = Path(__file__).resolve().parents[2] / "pydaq"
    for directory in ("backends", "industrial_sim"):
        for path in (root / directory).glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith(("PySide6", "pyqtgraph")), path
                elif isinstance(node, ast.Import):
                    assert not any(
                        alias.name.startswith(("PySide6", "pyqtgraph")) for alias in node.names
                    ), path


def test_slew_guard_requires_known_safe_initial_value():
    mv = TagSpec("u", "hr:10", "output", min_eng=10, max_eng=20, max_slew_rate=1)
    for initial in ({}, {"u": float("nan")}, {"u": 5}, {"u": 25}):
        with pytest.raises(ValueError, match="initial"):
            ActuatorGuard([mv], initial_values=initial)
    guard = ActuatorGuard([mv], initial_values={"u": 15})
    assert guard.sanitize({"u": 20}, dt_s=0.1) == {"u": 15.1}
    # Explicitly support write-only outputs that do not ask for a slew-rate bound.
    assert ActuatorGuard([MV]).sanitize({"u": 2}) == {"u": 2}


def test_invalid_multi_output_command_is_atomic():
    other = TagSpec("v", "hr:12", "output", min_eng=0, max_eng=10)
    guard = ActuatorGuard([MV, other], initial_values={"u": 1, "v": 2})
    with pytest.raises(ValueError, match="Non-finite"):
        guard.sanitize({"u": 3, "v": float("nan")})
    assert guard.last_values == {"u": 1, "v": 2}


def test_failed_network_write_does_not_advance_guard():
    backend = plant()

    def fail(*args):
        raise OSError("write rejected")

    backend.write_sync = fail
    reported = []
    backend.safe_stop = lambda tags, values: reported.append(values) or {"u": "held"}
    with pytest.raises(OSError, match="write rejected"):
        with BackendSessionContext(backend, [PV], [MV], ts=0.05) as ctx:
            ctx.write_step({"u": 7})
    assert reported == [{"u": 1}]
    assert ctx.guard.last_values == {"u": 1}
