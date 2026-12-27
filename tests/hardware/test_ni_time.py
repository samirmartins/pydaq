"""Opt-in DAQmx driver checks. Only simulated devices are eligible."""

import json
import os

import numpy as np
import pytest

pytestmark = pytest.mark.hardware


@pytest.fixture
def device():
    name = os.getenv("PYDAQ_SIMULATED_NI")
    if not name:
        pytest.skip("Set PYDAQ_SIMULATED_NI to the simulated DAQmx device name")
    import nidaqmx

    dev = nidaqmx.system.System.local().devices[name]
    assert dev.is_simulated and dev.name == name and dev.product_type == "USB-6421"
    return name


@pytest.mark.parametrize("kind", ["raw", "fir", "iir", "step", "model"])
def test_scan_clock(device, tmp_path, kind):
    import nidaqmx

    from pydaq.data_acquisition import DataAcquisition
    from pydaq.open_loop_experiment import OpenLoopExperiment
    from pydaq.system_identification import SystemIdentification

    channels = ["ai0"] if kind == "model" else ["ai1", "ai0"]
    with nidaqmx.Task() as reference:
        reference.ai_channels.add_ai_voltage_chan(",".join(f"{device}/{ch}" for ch in channels))
        reference.timing.cfg_samp_clk_timing(
            1234, sample_mode=nidaqmx.constants.AcquisitionType.CONTINUOUS
        )
        reference.start()
        rate = reference.timing.samp_clk_rate
        interval = 1 / reference.timing.ai_conv_rate if len(channels) > 1 else 0
    options = dict(device=device, ts=1 / 1234, session_duration=0.2, save=True)
    if kind == "step":
        obj = OpenLoopExperiment(**options, ai_channels=channels, step_time=0.08)
        run = obj.open_loop_experiment_nidaq
    elif kind == "model":
        obj = SystemIdentification(**options, start_save_time=0)
        run = obj.system_identification_nidaq
    else:
        obj = DataAcquisition(**options, channels=channels)
        filters = {"raw": None, "fir": [0.5, 0.5], "iir": ([0.5], [1.0, -0.5])}

        def run():
            return obj.data_acquisition_nidaq(filters[kind])

    obj.path = str(tmp_path)
    run()
    times = np.loadtxt(obj.saved_path / "time.dat", ndmin=2)
    expected = np.arange(247) / rate
    np.testing.assert_array_equal(
        times, np.column_stack([expected + i * interval for i in range(len(channels))])
    )
    meta = json.loads((obj.saved_path / "timing.json").read_text())
    assert meta["simulated"] and meta["valid"] and meta["dropped"] == 0
    if kind == "step":
        assert not (obj.saved_path / "input_time.dat").exists()
        assert meta["step_time_s"] == expected[np.searchsorted(expected, 0.08)]
    elif kind == "model":
        np.testing.assert_array_equal(np.loadtxt(obj.saved_path / "input_time.dat"), expected)
    if kind in ("fir", "iir"):
        assert np.loadtxt(obj.saved_path / "data_filtered.dat").shape == times.shape


def test_output_clock(device):
    import nidaqmx

    from pydaq.signal_generation import SignalGeneration

    with nidaqmx.Task() as reference:
        reference.ao_channels.add_ao_voltage_chan(device + "/ao0")
        reference.timing.cfg_samp_clk_timing(1234, samps_per_chan=247)
        rate = reference.timing.samp_clk_rate
    obj = SignalGeneration(data=np.ones(247), device=device, ts=1 / 1234)
    obj.signal_generation_nidaq()
    np.testing.assert_array_equal(obj.time_var["ao0"], np.arange(247) / rate)


@pytest.mark.parametrize("kind", ["pid", "lqr"])
def test_feedback_before_command(device, kind, qtbot, tmp_path):
    if kind == "pid":
        from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

        dialog = PID_Control_Window_Dialog()
        qtbot.addWidget(dialog)
        dialog.check_board("nidaq", device, ["ao0"], ["ai0"], "Diff", False)
        dialog.set_parameters(1, 0, 0, 0, "1", "s+1", 2.0, "V", "", "", 0.01, str(tmp_path), True)
        try:
            qtbot.waitUntil(lambda: dialog.buffer.count >= 10, timeout=3000)
            dialog.stopstart()
            dialog.control_thread.join(1)
            count = dialog.buffer.count
            qtbot.wait(100)
            dialog.stopstart()
            qtbot.waitUntil(lambda: dialog.buffer.count >= count + 10, timeout=3000)
        finally:
            dialog.go_back()
    else:
        from pydaq.lqr_control import LQRControl

        obj = LQRControl(device=device, ts=0.01, session_duration=0.2)
        obj.channels, obj.ao_channels = ["ai0", "ai1"], ["ao0", "ao1"]
        obj.A, obj.B, obj.Q, obj.R = (np.eye(2) * k for k in (0.9, 0.5, 1, 1))
        obj.use_reference = False
        obj.path = str(tmp_path)
        obj.lqr_control_nidaq()
    folder = dialog.saved_path if kind == "pid" else obj.saved_path
    times = np.loadtxt(folder / "time.dat")
    writes = np.loadtxt(
        folder / ("control_write_time.dat" if kind == "pid" else "control_time.dat")
    )
    assert len(times) >= 20 and np.all(np.diff(times) > 0)
    assert np.all(writes >= times) and np.all(writes[:-1] <= times[1:])
    meta = json.loads((folder / "timing.json").read_text())
    assert meta["simulated"] and meta["valid"]
    assert meta["strategy"] == "B" and meta["rate_hz"] == 100
    if kind == "pid":
        assert meta["pauses"] == 1 and max(np.diff(times)) >= 0.1


def test_control_phases(device):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import Worker

    worker = Worker(
        dict(
            simulate=False,
            ai=device + "/ai0",
            ao=device + "/ao0",
            terminal="Diff",
            umin=0.0,
            umax=5.0,
            vmin=0.0,
            vmax=5.0,
            bits=6,
            seed=100,
            tb=1,
            cycles=101,
            Ts=0.05,
            sp=1.0,
            beta=[([1], [1, -1])],
            numM=[0, 0, 0, 0.2],
            denM=[1, -1.2, 0.4],
            l=6,
            ct=1.0,
        )
    )
    results = []
    worker.finished.connect(results.append)
    worker.run()
    assert [results[0]["timing"][phase]["strategy"] for phase in ("collection", "control")] == [
        "B",
        "B",
    ]
    data = results[0]["data"]
    for phase, key, count in [
        ("collection", "collection_time", 101),
        ("control", "control_time", 21),
    ]:
        assert len(data[key]) == count and np.all(np.diff(data[key]) > 0)
        writes = np.asarray(data[phase + "_write_time"])
        assert np.all(writes >= data[key]) and np.all(writes[:-1] < data[key][1:])
        assert results[0]["timing"][phase]["simulated"]
    np.testing.assert_array_equal(data["control_action"], data["requested_control"])


def test_simulated_benchmark_is_labeled(device):
    import threading

    from pydaq.utils.benchmark_boards import benchmark_nidaq

    result = benchmark_nidaq(
        device + "/ai0",
        2,
        threading.Event(),
        lambda message: None,
        stream_s=0.2,
        probe_s=0.2,
        check_s=0.2,
    )
    assert "simulated" in result.board.lower()
    assert result.stream.checks and result.stream.checks[0].received > 0


def test_many_blocks_at_non_integer_rate(device, tmp_path):
    import nidaqmx

    from pydaq.data_acquisition import DataAcquisition

    with nidaqmx.Task() as reference:
        reference.ai_channels.add_ai_voltage_chan(device + "/ai0:1")
        reference.timing.cfg_samp_clk_timing(
            12345, sample_mode=nidaqmx.constants.AcquisitionType.CONTINUOUS
        )
        reference.start()
        rate = reference.timing.samp_clk_rate
        offset = 1 / reference.timing.ai_conv_rate
    obj = DataAcquisition(device=device, channels=["ai0", "ai1"], ts=1 / 12345, session_duration=10)
    obj.path = str(tmp_path)
    assert obj.data_acquisition_nidaq()
    times = np.loadtxt(obj.saved_path / "time.dat")
    expected = np.arange(123451) / rate
    np.testing.assert_array_equal(times[:, 0], expected)
    np.testing.assert_array_equal(times[:, 1], expected + offset)
    assert times.shape == np.loadtxt(obj.saved_path / "data.dat").shape
