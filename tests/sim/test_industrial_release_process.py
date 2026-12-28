"""Exercise measured transitions, live cancellation and invalid industrial records."""

import time
from dataclasses import replace

import numpy as np
import pytest

from pydaq.backends import InterlockChecker, TagSpec
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.system_identification import SystemIdentification
from pydaq.utils.live_identification import LiveExcitation, LiveHistory
from tests.sim.test_industrial_release_results import connect, tags


@pytest.fixture(params=["opcua", "modbus"])
def process(request):
    protocol = request.param
    cls = OpcUaSimServer if protocol == "opcua" else ModbusTcpSimServer
    sim = cls(plant_name="fopdt", update_period_s=0.01)
    sim.plant.tau, sim.plant.dead_time = 0.18, 0.04
    sim.start()
    try:
        backend = connect(protocol, sim)
        inputs, outputs = tags(protocol, sim, ["PV_Process"], ["MV_Valve"])
        lock = InterlockChecker(
            TagSpec(
                "trip", sim.node_ids["Interlock_Trip"] if protocol == "opcua" else "di:0", "input"
            ),
            False,
        )
        yield sim, backend, inputs, outputs, lock
    finally:
        backend.disconnect()
        sim.stop()


def test_measured_step_tunes_pid_and_refuses_flat_record(process):
    sim, backend, inputs, outputs, lock = process
    model = OpenLoopExperiment(
        ts=0.04,
        session_duration=3.5,
        step_time=0.8,
        step_min=10,
        step_max=35,
        plot_mode="no",
        save=False,
    )
    model.calculate_pid, model.sintony_type = True, 1
    assert model.open_loop_experiment_backend(backend, inputs, outputs, interlock=lock)
    observed = np.asarray(model.output[inputs[0].name])
    assert observed[-1] > observed[15] + 15
    assert model.pid_parameters[inputs[0].name][0] > 0
    assert model._tuning_curve is not None
    model.input[outputs[0].name] = [model.step_min] * len(observed)
    model._tune_industrial_step(np.asarray(model.time_var[inputs[0].name]))
    assert "Insufficient" in model.pid_tuning_notice
    assert model.industrial_timing.safe_stop_results[outputs[0].name].startswith("applied:")


def test_live_industrial_record_can_be_cancelled_and_interlocked(process):
    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(ts=0.04, session_duration=2, ao_min=10, ao_max=40, save=False)
    sid._industrial_io = backend, inputs, outputs, lock
    signal = LiveExcitation([10] * 5 + [40] * 5, 0.04, 10)
    with LiveHistory() as history:
        sid._run_live_acquisition(
            "industrial",
            signal,
            history,
            lambda session: session.request_stop() if history.count >= 30 else None,
        )
        time_axis, data, writes = history.snapshot_with_write_times()
        assert len(time_axis) >= 30 and np.ptp(data["out"]) > 5
        assert np.all(writes >= time_axis) and set(data["inp"]) == {10, 40}
    assert not sid.acquisition_running and sid._session is None and sid.identification_error is None
    assert sid.industrial_timing.safe_stop_results[outputs[0].name].startswith("applied:")
    with LiveHistory() as history:

        def trip(session):
            if history.count >= 5:
                sim.trigger_interlock()

        with pytest.warns(UserWarning, match="unexpected error"):
            sid._run_live_acquisition("industrial", signal, history, trip)
        assert "interlock" in sid.identification_error.lower()
    assert sid.industrial_timing.safe_stop_results[outputs[0].name].startswith("applied:")
    sim.trigger_interlock(False)
    time.sleep(0.1)
    with backend:
        assert backend.read_sync([replace(outputs[0], direction="input")]).values[
            outputs[0].name
        ] == pytest.approx(0)


def test_auto_prbs_uses_pv_limits_not_actuator_limits(process):
    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(
        ts=0.04,
        session_duration=8,
        degree=1,
        inp_lag=3,
        out_lag=2,
        automatic_prbs=True,
        ao_min=15,
        ao_max=90,
        plot_mode="no",
        save=False,
    )
    assert sid.system_identification_backend(backend, inputs, outputs, interlock=lock), (
        sid.identification_error
    )
    assert sid.identification_error is None and sid.acquired_model is not None, (
        sid.identification_error
    )
    assert sid.prbs_selection.estimate.final > 100


def test_automatic_prbs_progress_displays_measured_values(process, qtbot):
    from pydaq.guis.prbs_designer import AutoPRBSProgressDialog

    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(
        ts=0.05, session_duration=7, ao_min=10, ao_max=40, save=False, plot_mode="no"
    )
    sid._industrial_io = backend, inputs, outputs, lock
    progress = AutoPRBSProgressDialog(input_unit="%", output_unit="cm")
    qtbot.addWidget(progress)
    progress.show()
    try:
        assert sid._automatic_prbs_preflight(0.05, industrial=True, progress_dialog=progress), (
            sid.identification_error
        )
        assert "cm" in progress.plot.panel("response").getAxis("left").labelText
        _, measured = progress.plot.curve("out").getData()
        assert len(measured) > 30 and np.ptp(measured) > 20
        assert sid.prbs_selection.estimate.final > 40
    finally:
        progress.close()


@pytest.mark.parametrize(
    "case,expected",
    [("bad", "quality"), ("stale", "source"), ("short", "Too few"), ("mimo", "one input")],
)
def test_sysid_rejects_unusable_measurement_records(case, expected):
    from pydaq.backends import QualityCode, SampleReading
    from tests.unit.test_industrial_sessions import MV, PV, plant

    sid = SystemIdentification(
        ts=0.01,
        session_duration=0.12 if case == "short" else 0.3,
        ao_min=0,
        ao_max=8,
        inp_lag=10 if case == "short" else 2,
        out_lag=2,
        plot_mode="no",
        save=False,
    )
    pv = [PV]
    values = [
        SampleReading(
            {"y": 1.0},
            i * 0.01,
            source_times_s={"y": 1.0} if case == "stale" else {"y": i * 0.01},
            qualities={"y": QualityCode.BAD} if case == "bad" and i == 2 else {},
        )
        for i in range(40)
    ]
    if case == "mimo":
        pv.append(TagSpec("y2", "other", "input"))
        b = plant()
    else:
        b = plant(values)
    with pytest.warns(UserWarning):
        assert sid.system_identification_backend(b, pv, [MV])
    assert sid.acquired_model is None
    assert expected.lower() in sid.identification_error.lower(), sid.identification_error


@pytest.mark.parametrize(
    "lo,hi,bounds", [(10, 90, (0, 70)), (10, 90, (None, 100)), (20, 10, (0, 100))]
)
def test_automatic_prbs_rejects_invalid_actuator_limits_without_writes(lo, hi, bounds):
    from tests.unit.test_industrial_sessions import PV, plant

    sid = SystemIdentification(
        ts=0.05,
        session_duration=5,
        ao_min=lo,
        ao_max=hi,
        automatic_prbs=True,
        plot_mode="no",
        save=False,
    )
    mv = TagSpec("u", "hr:10", "output", min_eng=bounds[0], max_eng=bounds[1])
    b = plant()
    with pytest.warns(UserWarning, match="Automatic PRBS"):
        assert not sid.system_identification_backend(b, [PV], [mv])
    assert not b.writes and sid.prbs_design is None and sid.identification_error
