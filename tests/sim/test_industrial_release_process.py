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


def test_measured_step_tunes_pid_and_refuses_flat_record(process, tmp_path):
    sim, backend, inputs, outputs, lock = process
    model = OpenLoopExperiment(
        ts=0.04,
        session_duration=3.5,
        step_time=0.8,
        step_min=10,
        step_max=35,
        plot_mode="no",
        save=True,
    )
    model.path = str(tmp_path)
    model.calculate_pid, model.sintony_type = True, 1
    assert model.open_loop_experiment_backend(backend, inputs, outputs, interlock=lock)
    observed = np.asarray(model.output[inputs[0].name])
    assert observed[-1] > observed[15] + 15
    assert model.pid_parameters[inputs[0].name][0] > 0
    assert model._tuning_curve is not None
    np.testing.assert_allclose(np.loadtxt(model.saved_path / "input_time.dat"), model.input_time)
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


def test_industrial_live_record_preserves_actual_write_times_and_safety_report(process, tmp_path):
    import json

    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(ts=0.04, session_duration=2, ao_min=10, ao_max=40, save=True)
    sid.path = str(tmp_path)
    sid._industrial_io = backend, inputs, outputs, lock
    signal = LiveExcitation([10] * 5 + [40] * 5, 0.04, 10)
    with LiveHistory() as history:
        sid._run_live_acquisition(
            "industrial",
            signal,
            history,
            lambda session: session.request_stop() if history.count >= 22 else None,
        )
        stamps, data, writes = history.snapshot_with_write_times()
        sid._save_live_samples(history, signal)
    summary = json.loads((sid.saved_path / "timing.json").read_text())
    assert summary["industrial"]["protocol"] == backend.capabilities().protocol
    assert summary["industrial"]["safe_stop"][outputs[0].name].startswith("applied:")
    assert summary["engineering_units"] == {"input": "%", "output": "%"}
    np.testing.assert_allclose(np.loadtxt(sid.saved_path / "time.dat"), stamps)
    np.testing.assert_allclose(np.loadtxt(sid.saved_path / "input_time.dat"), writes)
    np.testing.assert_allclose(np.loadtxt(sid.saved_path / "input.dat"), data["inp"])
    assert sid.saved_time_file == sid.saved_path / "time.dat"


def test_automatic_prbs_saves_step_and_identification_in_same_session(process, tmp_path):
    import json

    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(
        ts=0.05,
        session_duration=8,
        ao_min=10,
        ao_max=40,
        degree=1,
        out_lag=2,
        inp_lag=3,
        automatic_prbs=True,
        plot_mode="no",
        save=True,
    )
    sid.path = str(tmp_path)
    assert sid.system_identification_backend(backend, inputs, outputs, interlock=lock)
    assert sid.acquired_model is not None and not sid.identification_error
    root = sid.saved_path
    assert list(tmp_path.glob("system_identification_*")) == [root]
    timing = json.loads((root / "timing.json").read_text())
    assert (
        timing["prbs_step"]["status"] == "accepted"
        and timing["prbs_design"]["recorded_samples"] > 0
    )
    assert timing["industrial"]["safe_stop"][outputs[0].name].startswith("applied:")
    for name in (
        "time",
        "input",
        "output",
        "input_time",
        "prbs_step_time",
        "prbs_step_input",
        "prbs_step_output",
    ):
        assert (root / f"{name}.dat").is_file(), name


def test_custom_excitation_records_requested_and_applied_values(process, tmp_path):
    import json

    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(
        ts=0.04,
        session_duration=3.2,
        degree=1,
        inp_lag=3,
        out_lag=2,
        ao_min=10,
        ao_max=40,
        plot_mode="no",
        save=True,
    )
    sid.path = str(tmp_path)
    sid.excitation_kind = "ternary"
    sid.excitation_parameters = {"low": 10, "middle": 25, "high": 40, "hold": 0.2, "seed": 55}
    assert sid.system_identification_backend(backend, inputs, outputs, interlock=lock)
    assert sid.acquired_model is not None, sid.identification_error
    d = sid.saved_path
    record = np.loadtxt(d / "excitation.dat")
    assert len(record) == sid.cycles and np.ptp(record[:, 3]) > 10
    np.testing.assert_allclose(record[:, 1], record[:, 2], atol=1e-5)
    assert set(record[:, 2]) == {10, 25, 40}
    meta = json.loads((d / "timing.json").read_text())["excitation"]
    assert meta["engineering_units"] == {"input": "%", "output": "%"}
    assert "requested_input" in (d / "excitation.dat").read_text().splitlines()[0]


def test_custom_ddc_waveform_runs_measured_collection_and_control(process):
    from pydaq.data_driven_control import create_default_ncbt_basis
    from pydaq.guis.industrial_cycle import IndustrialWorker
    from pydaq.utils.excitation import prepare_excitation
    from tests.gui.test_industrial_release_plots import worker_config

    sim, backend, inputs, outputs, lock = process
    params = {"low": 10, "middle": 25, "high": 40, "hold": 0.2, "seed": 5}
    wave = prepare_excitation("ternary", 0.04, 2.4, params, (10, 40))
    cfg = worker_config(
        sp=25,
        Ts=0.04,
        umin=0,
        umax=100,
        vmin=10,
        vmax=40,
        cycles=len(wave.values),
        ct=0.4,
        beta=create_default_ncbt_basis()[:2],
        numM=[0, 0.2],
        denM=[1, -0.8],
        l=5,
        excitation_kind="ternary",
        excitation_parameters=params,
        excitation_waveform=wave,
    )
    worker = IndustrialWorker(cfg, backend, inputs[0], outputs[0], lock)
    results = []
    worker.finished.connect(results.append)
    worker.run()
    result = results[0]
    assert result["state"] == "FINISHED", result["error"]
    assert result["excitation"]["recorded_samples"] == len(wave.values)
    assert np.ptp(result["data"]["collection_output"]) > 10
    assert np.all(np.isfinite(result["rho"]))
    assert result["timing"]["control"]["industrial"]["safe_stop"][outputs[0].name].startswith(
        "applied:"
    )


@pytest.mark.timeout(60)
def test_workbench_static_sweep_button_publishes_real_measurements(process, qtbot, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.pydaq_global import PYDAQ_Global_GUI
    from pydaq.utils.static_identification import StaticSweepSettings

    sim, backend, inputs, outputs, lock = process
    backend.connect()
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    wb = window.workbench
    protocol = backend.capabilities().protocol.split("_")[0]
    state = wb.industrial_states[protocol]
    state.set_connection(backend=backend, input_tags=inputs, output_tags=outputs)
    state.interlock_tag = lock.tag
    state.expected_ok = lock.expected_ok_value
    wb.family.setCurrentIndex(wb.family.findData(protocol))
    wb.buttons.button(3).setChecked(True)
    wb.navigate()
    form = wb.form
    form.Ts_in.setValue(0.05)
    form.sesh_dur_in.setValue(6)
    form.no_save_radio.setChecked(True)
    form.multiobjective.setChecked(True)
    assert form.pareto_setup.sweep.high == 100
    form.prbs_low, form.prbs_high = 20, 50
    form.pareto_setup = ParetoSetup(
        sweep=StaticSweepSettings(
            low=20, high=50, points=4, min_hold=0.4, max_hold=2.5, tolerance=0.2
        )
    )
    form.pareto_changed()
    wb.sync()
    presentations = []

    def present(dialog):
        from PySide6.QtCore import QCoreApplication, QEvent

        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        presentations.append(dialog.windowTitle())
        return 0

    monkeypatch.setattr(QDialog, "exec", present)
    assert form.run_static_sweep.isEnabled(), wb.status.text()
    form.run_static_sweep.click()
    assert presentations and "Static operating points" in presentations[-1]
    assert form.pareto_setup.curve is not None, wb.status.text()
    np.testing.assert_allclose(form.pareto_setup.curve.samples[:, 1], [24, 36, 48, 60], atol=0.8)
    state.disconnect()


def test_automatic_static_hold_uses_industrial_measured_settling_and_restores_design(
    process, qtbot
):
    from pydaq.guis.static_sweep_dialog import _resolve_sweep_settings
    from pydaq.utils.static_identification import StaticSweepSettings

    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(
        ts=0.05, session_duration=8, ao_min=5, ao_max=20, plot_mode="no", save=False
    )
    sid._industrial_io = backend, inputs, outputs, lock
    sweep = StaticSweepSettings(low=10, high=40, auto_hold=True)
    tuned = _resolve_sweep_settings(sid, "industrial", sweep)
    assert tuned.min_hold != sweep.min_hold and tuned.max_hold != sweep.max_hold
    assert tuned.auto_hold and tuned.min_hold > 0 and tuned.max_hold > tuned.min_hold
    assert sid.ao_min == 5 and sid.ao_max == 20 and sid.prbs_design is None
    assert sid.industrial_timing.safe_stop_results[outputs[0].name].startswith("applied:")


def test_cancel_industrial_prbs_progress_applies_safe_stop(process, qtbot):
    from PySide6.QtCore import QTimer

    from pydaq.guis.prbs_designer import AutoPRBSProgressDialog

    sim, backend, inputs, outputs, lock = process
    sid = SystemIdentification(
        ts=0.05, session_duration=6, ao_min=10, ao_max=40, plot_mode="no", save=False
    )
    sid._industrial_io = backend, inputs, outputs, lock
    progress = AutoPRBSProgressDialog(input_unit="%", output_unit="%")
    qtbot.addWidget(progress)
    progress.show()
    QTimer.singleShot(350, progress.reject)
    with pytest.warns(UserWarning, match="cancelled"):
        assert not sid._automatic_prbs_preflight(0.05, industrial=True, progress_dialog=progress)
    assert sid.prbs_design is None and sid.industrial_timing.safe_stop_results[
        outputs[0].name
    ].startswith("applied:")
