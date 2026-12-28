"""Exercise real Qt plots and the industrial cycle in every mode."""

import numpy as np
import pytest

from pydaq.backends import QualityCode, SampleReading, TagSpec
from pydaq.data_acquisition import DataAcquisition
from pydaq.guis.industrial_cycle import IndustrialWorker
from pydaq.guis.realtime_plot import RealtimePlotWindow
from pydaq.lqr_control import LQRControl
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.signal_generation import SignalGeneration
from tests.unit.test_industrial_sessions import MV, PV, plant


@pytest.mark.parametrize("mode", ["end", "realtime"])
@pytest.mark.parametrize("operation", ["acquisition", "generation", "open_loop", "lqr"])
def test_industrial_graphs_with_engineering_units(qtbot, monkeypatch, mode, operation):
    monkeypatch.setattr(RealtimePlotWindow, "show_blocking", lambda self: self.show())
    pv = TagSpec("PV", "ir:10", "input", unit="cm")
    mv = TagSpec("MV", "hr:10", "output", unit="%", min_eng=0, max_eng=10)
    b = plant()
    options = dict(ts=0.02, plot_mode=mode, save=False)
    if operation == "acquisition":
        obj = DataAcquisition(session_duration=0.12, **options)
        obj.data_acquisition_backend(b, [pv], filter_coefs=([1], [1]))
        names = {"PV", "Filtered PV"}
    elif operation == "generation":
        obj = SignalGeneration(data=[1, 2, 3, 4], **options)
        obj.signal_generation_backend(b, [mv])
        names = {"MV"}
    elif operation == "open_loop":
        obj = OpenLoopExperiment(session_duration=0.12, **options)
        obj.input_signal = [1, 2, 3, 4, 5, 6]
        obj.open_loop_experiment_backend(b, [pv], [mv])
        names = {"PV", "MV"}
    else:
        obj = LQRControl(session_duration=0.12, **options)
        obj.A = obj.B = obj.C = obj.Q = obj.R = np.array([[1.0]])
        obj.D = np.zeros((1, 1))
        obj.lqr_control_backend(b, [pv], [mv], x_eq=[1], u_eq=[3])
        names = set(obj.fig.plot_widget._curves)
    fig = obj.fig
    qtbot.addWidget(fig)
    try:
        assert names and names <= set(fig.plot_widget._curves)
        labels = [panel.getAxis("left").labelText for panel in fig.plot_widget._panels.values()]
        assert any("cm" in label or "%" in label for label in labels)
        for name in names:
            x, y = fig.plot_widget.curve(name).getData()
            assert len(x) and len(y)
    finally:
        fig.close()


def test_invalid_source_timing_disables_filter_and_saves_raw(tmp_path):
    readings = [SampleReading({"y": float(i)}, i / 10, {"y": 1.0}) for i in range(10)]
    daq = DataAcquisition(ts=0.01, session_duration=0.08, save=True, plot_mode="no")
    daq.path = str(tmp_path)
    with pytest.warns(UserWarning, match="source updates"):
        daq.data_acquisition_backend(plant(readings), [PV], filter_coefs=([1], [1]))
    assert len(daq.data["y"]) >= 7
    assert not daq.data_filtered
    assert (daq.saved_path / "data.dat").is_file()
    assert not (daq.saved_path / "data_filtered.dat").exists()


def test_recording_error_preserves_measurements(monkeypatch, tmp_path):
    import pydaq.utils.industrial_session as session

    def fail(*args, **kwargs):
        raise OSError("unwritable")

    monkeypatch.setattr(session, "save_industrial_session", fail)
    daq = DataAcquisition(ts=0.01, session_duration=0.04, save=True)
    daq.path = str(tmp_path)
    with pytest.warns(UserWarning, match="unwritable"):
        daq.data_acquisition_backend(plant(), [PV])
    assert len(daq.data["y"]) and daq.save_errors == ["unwritable"]


def worker_config(**overrides):
    config = dict(
        sp=1.0,
        Ts=0.01,
        vmin=0,
        vmax=3,
        umin=0,
        umax=10,
        bits=4,
        seed=123,
        tb=1,
        cycles=8,
        ct=0.03,
        beta=[([1], [1])],
        numM=[0.2],
        denM=[1, -0.8],
        l=2,
    )
    config.update(overrides)
    return config


@pytest.mark.parametrize(
    "fault", ["stop", "invalid_wave", "bad_sample", "constant", "stop_failure"]
)
def test_industrial_ddc_reports_partial_and_failed_cycles(qtbot, fault):
    b = plant([1.0] * 20)
    reports = []
    if fault == "bad_sample":
        b = plant([SampleReading({"y": 0}, 0, qualities={"y": QualityCode.BAD})])
    if fault == "stop_failure":
        b.safe_stop = lambda *args: {"u": "failed:connection closed"}
    cfg = worker_config(vmax=11 if fault == "invalid_wave" else 3)
    worker = IndustrialWorker(cfg, b, PV, MV, None)
    worker.finished.connect(reports.append)
    if fault == "stop":
        worker.halt()
    worker.run()
    assert len(reports) == 1
    result = reports[0]
    assert result["state"] == ("STOPPED" if fault == "stop" else "FAILED")
    assert result["rho"] is None
    assert not result["data"]["control_time"]
    if fault in ("stop", "invalid_wave", "bad_sample"):
        assert not b.writes
    if fault == "stop_failure":
        assert "safe stop failed" in result["error"]


def test_ddc_control_hold_does_not_integrate_and_detects_failed_stop():
    from types import SimpleNamespace

    good = SampleReading({"y": 1.0}, 0)
    bad = SampleReading({"y": 9.0}, 0.01, qualities={"y": QualityCode.BAD})
    backend = plant([good, bad, good])
    backend.safe_stop = lambda *args: {"u": "failed:connection lost"}
    calls = []
    controller = SimpleNamespace(setpoint=1.0, update=lambda y: (calls.append(y) or 2.0, 0.0))
    worker = IndustrialWorker(worker_config(), backend, PV, MV, None)
    with pytest.raises(ValueError, match="safe stop failed"):
        worker.control(controller)
    assert calls == [1] * (len(worker.data()["measurement"]) - 1)
    assert len(backend.writes) == len(calls)
    assert set(worker.data()["measurement"]) == {1}
    assert worker.reports["control"]["industrial"]["safe_stop"]["u"].startswith("failed")


def test_custom_ddc_recording_uses_engineering_units(tmp_path):
    import json

    from pydaq.guis.presentation import save_ddc_recording

    result = {
        "rho": [0.1],
        "beta": [([1], [1, -1])],
        "units": {"input": "%", "output": "cm"},
        "excitation": {"recorded_samples": 2},
        "data": {
            "collection_time": [0, 0.1],
            "requested_prbs": [10, 30],
            "collection_input": [10, 20],
            "collection_output": [1, 2],
            "control_time": [0, 0.1],
            "reference": [3, 3],
            "measurement": [2, 3],
            "control_action": [30, 25],
            "requested_control": [35, 25],
        },
    }
    path = save_ddc_recording(tmp_path, result, "[]")
    assert "voltage" not in (path / "excitation.dat").read_text().splitlines()[0]
    columns = np.loadtxt(path / "control_action.dat")
    assert columns.tolist() == [[30, 35], [25, 25]]
    assert json.loads((path / "timing.json").read_text())["engineering_units"] == result["units"]


def test_ddc_refuses_nonfinite_controller_before_actuation(monkeypatch):
    from pydaq.data_driven_control import DataDrivenControl

    worker = IndustrialWorker(worker_config(), plant(), PV, MV, None)
    for k in range(8):
        worker.prbs_buffer.append_sample(
            k * 0.01, {"requested": float(k % 3), "u": float(k % 3), "y": float(k) / 5}
        )
    monkeypatch.setattr(DataDrivenControl, "tune_ncbt_open_loop", lambda *a: [float("nan")])
    with pytest.raises(ValueError, match="non-finite"):
        worker.design(0, 0)
    assert not worker.backend.writes
