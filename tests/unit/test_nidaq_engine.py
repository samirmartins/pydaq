"""TDD unit tests for pydaq.utils.nidaq_engine."""

import numpy as np
import pytest

from pydaq.utils.nidaq_engine import (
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
