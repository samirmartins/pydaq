import os
import subprocess
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(135)
def test_live_controllers_do_not_publish_future_cycles(shared_simulator_bundle):
    sim = shared_simulator_bundle
    with StaticSubpathServer(sim) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).with_name("e2e") / "control_clocks.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), check=True, timeout=120,
        )


def test_pid_scheduler_keeps_pre_edit_cycles_and_merges_same_cycle_parameters():
    from virtual_lab.sim_web.engine import WebSessionEngine

    engine = WebSessionEngine()
    reference = WebSessionEngine()
    initial = dict(mode="simulation", numerator="1", denominator="1*s+0.2",
                   type="PI", kp=1.0, ki=0.3, setpoint=2.5, ts=.05)
    for session in (engine, reference):
        session.pid_live_start(initial)
        session.pid_live_step(dict(steps=4))
    assert engine.pid_live_update(dict(apply_at_cycle=11, setpoint=4))["applies_at"] == 11
    assert engine.pid_live_update(dict(apply_at_cycle=11, ki=0.5))["applies_at"] == 11
    assert engine.pid_live_update(dict(apply_at_cycle=3, kp=1.2))["applies_at"] == 4
    reference.pid_live_update(dict(kp=1.2))
    reference.pid_live_step(dict(steps=7))
    reference.pid_live_update(dict(setpoint=4, ki=0.5))
    reference.pid_live_step(dict(steps=5))
    combined = engine.pid_live_step(dict(steps=12))
    assert combined["setpoint"] == [2.5] * 7 + [4.0] * 5
    assert engine.pid_export({}) == reference.pid_export({})


@pytest.mark.parametrize("invalid,reason", [
    (dict(apply_at_cycle=-1, setpoint=4), "nonnegative"),
    (dict(apply_at_cycle=1.5, setpoint=4), "whole PID cycle"),
    (dict(apply_at_cycle=1, setpoint=float("inf")), "finite numeric"),
])
def test_pid_rejects_invalid_scheduled_updates_without_changing_the_recording(invalid, reason):
    from virtual_lab.sim_web.engine import WebSessionEngine

    engine = WebSessionEngine()
    engine.pid_live_start(dict(ts=.05, setpoint=2.5))
    with pytest.raises(ValueError, match=reason):
        engine.pid_live_update(invalid)
    assert engine.pid_live_step(dict(steps=5))["setpoint"] == [2.5] * 5


@pytest.mark.timeout(100)
def test_pid_batched_cycles_do_not_receive_a_later_live_setpoint(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).with_name("e2e") / "pid_update_cycle.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=85, check=True,
        )


@pytest.mark.timeout(100)
def test_ncbt_delayed_control_does_not_rewrite_earlier_references(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).with_name("e2e") / "ncbt_reference_gap.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=85, check=True,
        )


@pytest.mark.timeout(115)
def test_pid_fault_saves_only_the_confirmed_prefix_and_allows_a_fresh_session(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).with_name("e2e") / "pid_workflow.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=100, check=True,
        )
