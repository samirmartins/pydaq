"""TDD unit tests for pydaq.utils.nidaq_engine."""

import numpy as np
import pytest

from pydaq.utils.nidaq_engine import (
    SingleSampleIO,
    configure_ai_continuous,
    configure_ao_finite,
    read_ai_chunk,
)


def test_configure_ai_continuous_and_read_chunk_single_and_multi(nidaq):
    import nidaqmx
    from fakes import constant

    nidaq.plant = constant(ch0=2.0, ch1=3.5)

    # Single channel
    with nidaqmx.Task() as t1:
        t1.ai_channels.add_ai_voltage_chan("Dev1/ai0")
        assert configure_ai_continuous(t1, fs=1000.0) is True
        assert t1.timing.configured is True
        assert t1.timing.rate == pytest.approx(1000.0)
        arr1 = read_ai_chunk(t1, n_samples=5, n_channels=1)
        assert arr1.shape == (1, 5)
        assert np.allclose(arr1[0], 2.0)

    # Multi channel
    with nidaqmx.Task() as t2:
        t2.ai_channels.add_ai_voltage_chan("Dev1/ai0,Dev1/ai1")
        assert configure_ai_continuous(t2, fs=2000.0) is True
        arr2 = read_ai_chunk(t2, n_samples=4, n_channels=2)
        assert arr2.shape == (2, 4)
        assert np.allclose(arr2[0], 2.0)
        assert np.allclose(arr2[1], 3.5)


def test_configure_ao_finite_succeeds_and_falls_back_on_usb6008(nidaq):
    import nidaqmx

    # Board supporting hardware-timed AO
    nidaq.ao_hw_timed = True
    with nidaqmx.Task() as t_ok:
        t_ok.ao_channels.add_ao_voltage_chan("Dev1/ao0")
        assert configure_ao_finite(t_ok, fs=1000.0, n_samples=100) is True
        assert t_ok.timing.configured is True

    # USB-6008 (AO hardware timing unsupported -> returns False cleanly)
    nidaq.ao_hw_timed = False
    with nidaqmx.Task() as t_usb:
        t_usb.ao_channels.add_ao_voltage_chan("Dev1/ao0")
        assert configure_ao_finite(t_usb, fs=1000.0, n_samples=100) is False
        assert t_usb.timing.configured is False


def test_single_sample_io_uses_one_array_for_the_whole_loop(nidaq):
    import nidaqmx
    from fakes import constant

    nidaq.plant = constant(ch0=2.0, ch1=3.5)
    with nidaqmx.Task() as ai, nidaqmx.Task() as ao:
        ai.ai_channels.add_ai_voltage_chan("Dev1/ai0,Dev1/ai1")
        ao.ao_channels.add_ao_voltage_chan("Dev1/ao0")
        io = SingleSampleIO(ai, 2, ao, 1)
        assert (
            ai.started and ao.started
        )  # otherwise the driver starts and stops the task on every sample
        assert io.read() is io.read()
        assert io.read().tolist() == [2.0, 3.5]
        io.write(1.5)
        io.write([2.5])
    assert nidaq.written == [1.5, 2.5]


@pytest.mark.parametrize("kind", ["lqr", "pid", "ddc", "dialog"])
def test_control_loops_do_not_allocate_per_sample(nidaq, clock, monkeypatch, kind, qapp, tmp_path):
    import fakes

    used = []
    real = fakes.FakeReader.read_one_sample
    monkeypatch.setattr(
        fakes.FakeReader,
        "read_one_sample",
        lambda self, *a, **k: (used.append(1), real(self, *a, **k)),
    )
    nidaq.plant = fakes.first_order(pin=0)
    if kind == "lqr":
        from pydaq.lqr_control import LQRControl

        lqr = LQRControl(ts=0.1, session_duration=0.3, plot_mode="no", save=False)
        lqr.channels, lqr.ao_channels = ["ai0"], ["ao0"]
        lqr.A, lqr.B, lqr.Q, lqr.R = (np.eye(1) * v for v in (0.9, 0.5, 1, 1))
        lqr.lqr_control_nidaq()
    elif kind == "dialog":
        from pydaq.guis.data_driven_control_nidaq_window_dialog import Worker

        Worker(
            dict(
                simulate=False,
                ai="Dev1/ai0",
                ao="Dev1/ao0",
                terminal="Diff",
                umin=0.0,
                umax=5.0,
                vmin=0.0,
                vmax=5.0,
                bits=6,
                seed=100,
                tb=1,
                cycles=5,
                Ts=0.1,
                sp=1.0,
                beta=[([1], [1, -1])],
                numM=[1],
                denM=[1],
                l=2,
                ct=0.1,
            )
        ).run()
    else:
        from pydaq.data_driven_control import DataDrivenControl
        from pydaq.pid_control import PIDControl

        control = (
            PIDControl(1, 0, 0, 1)
            if kind == "pid"
            else DataDrivenControl(rho=[1.0], beta=[([1], [1, -1])])
        )
        getattr(control, "pid_control_nidaq" if kind == "pid" else "data_driven_control_nidaq")()
        control.update_plot_nidaq()
    assert used
