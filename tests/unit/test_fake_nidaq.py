"""The simulated NI-DAQ behaves like the driver where tests depend on it."""

import fakes


def test_chunked_read_releases_the_gil_like_the_driver(monkeypatch):
    # A real read blocks in the driver without the GIL. An instant fake read lets a
    # reading thread starve the Qt thread, which froze the benchmark cancel test.
    yields = []
    monkeypatch.setattr(fakes, "_real_sleep", yields.append)
    task = fakes.FakeTask()
    task.ai_channels.add_ai_voltage_chan("Dev1/ai0")
    task.read(number_of_samples_per_channel=30)
    task.read(number_of_samples_per_channel=30)
    assert len(yields) == 2
