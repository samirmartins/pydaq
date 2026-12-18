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
    from pydaq.get_data import GetData
    from pydaq.get_model import GetModel
    from pydaq.step_response import StepResponse

    channels = ["ai0"] if kind == "model" else ["ai1", "ai0"]
    with nidaqmx.Task() as reference:
        reference.ai_channels.add_ai_voltage_chan(",".join(f"{device}/{ch}" for ch in channels))
        reference.timing.cfg_samp_clk_timing(1234, sample_mode=nidaqmx.constants.AcquisitionType.CONTINUOUS)
        reference.start()
        rate = reference.timing.samp_clk_rate
    options = dict(device=device, ts=1/1234, session_duration=.2, save=True)
    if kind == "step":
        obj = StepResponse(**options, ai_channels=channels, step_time=.08)
        run = obj.step_response_nidaq
    elif kind == "model":
        obj = GetModel(**options, start_save_time=0)
        run = obj.get_model_nidaq
    else:
        obj = GetData(**options, channels=channels)
        filters = {"raw": None, "fir": [.5, .5], "iir": ([.5], [1., -.5])}
        run = lambda: obj.get_data_nidaq(filters[kind])
    obj.path = str(tmp_path)
    run()
    times = np.loadtxt(tmp_path / "time.dat", ndmin=2)
    expected = np.arange(247) / rate
    np.testing.assert_array_equal(times, np.column_stack([expected] * len(channels)))
    meta = json.loads((tmp_path / "timing.json").read_text())
    assert meta["simulated"] and meta["valid"] and meta["dropped"] == 0
    if kind in ("step", "model"):
        np.testing.assert_array_equal(np.loadtxt(tmp_path / "input_time.dat"), expected)
    if kind in ("fir", "iir"):
        assert np.loadtxt(tmp_path / "data_filtered.dat").shape == times.shape


def test_output_clock(device):
    import nidaqmx
    from pydaq.send_data import SendData

    with nidaqmx.Task() as reference:
        reference.ao_channels.add_ao_voltage_chan(device + "/ao0")
        reference.timing.cfg_samp_clk_timing(1234, samps_per_chan=247)
        rate = reference.timing.samp_clk_rate
    obj = SendData(data=np.ones(247), device=device, ts=1/1234)
    obj.send_data_nidaq()
    np.testing.assert_array_equal(obj.time_var["ao0"], np.arange(247) / rate)
