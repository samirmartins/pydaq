"""A byte lost or added on the serial line must affect one reading only."""

import numpy as np
import pytest

from pydaq.data_driven_control import DataDrivenControl
from pydaq.guis.data_driven_control_window_dialog import ExperimentWorker
from pydaq.lqr_control import LQRControl
from pydaq.pid_control import PIDControl


class Counter:
    """Every reading is 0.1 V above the previous one, so an old reading is easy to spot."""

    def __init__(self):
        self.volts = 0.0

    def latch(self, volts):
        pass

    def read(self):
        self.volts += 0.1
        return {0: self.volts}


@pytest.fixture
def board(arduino):
    arduino.plant = Counter()
    return arduino


def controller(kind):
    if kind == "pid":
        control = PIDControl(Kp=1, Ki=0, Kd=0, setpoint=1, period=0.1)
    else:
        control = DataDrivenControl(rho=[1.0], beta=[([1], [1, -1])], setpoint=1, period=0.1)
    control.channels, control.ao_channels, control.com_port = ["A0"], ["D9"], "COM1"
    return control


@pytest.mark.parametrize("kind", ["pid", "ddc"])
def test_noise_does_not_delay_the_next_readings(board, clock, kind):
    control = controller(kind)
    getattr(control, {"pid": "pid_control_arduino", "ddc": "data_driven_control_arduino"}[kind])()
    for k in range(10):
        if k == 3:
            board._rx_buf.extend(b"\x00")
        control.update_plot_arduino()
        assert control.feedback_value == pytest.approx(board.plant.volts, abs=0.01), f"reading {k}"


@pytest.mark.parametrize("kind", ["pid", "ddc"])
def test_lost_reading_is_reported_and_keeps_the_last_value(board, clock, monkeypatch, kind):
    control = controller(kind)
    getattr(control, {"pid": "pid_control_arduino", "ddc": "data_driven_control_arduino"}[kind])()
    control.update_plot_arduino()
    last = control.feedback_value
    with monkeypatch.context() as patch:
        patch.setattr(board, "_make_v2_frame", lambda mask: b"\xaa\x55\x01")
        with pytest.warns(UserWarning, match="last valid reading"):
            control.update_plot_arduino()
    assert control.feedback_value == last
    control.update_plot_arduino()
    assert control.feedback_value == pytest.approx(board.plant.volts, abs=0.01)


def test_noise_does_not_cost_a_sample_in_lqr(board, clock, tmp_path, monkeypatch):
    lqr = LQRControl(ts=0.1, session_duration=1, plot_mode="no")
    lqr.channels, lqr.ao_channels, lqr.path = ["A0"], ["D9"], str(tmp_path)
    lqr.A, lqr.B, lqr.Q, lqr.R = (np.eye(1) * v for v in (0.9, 0.5, 1, 1))
    real = board.read
    reads = []

    def read(size):
        out = real(size)
        reads.append(size)
        if len(reads) == 3:
            board._rx_buf.extend(b"\x00")  # arrives after the answer
        return out

    monkeypatch.setattr(board, "read", read)
    lqr.lqr_control_arduino()
    assert len(lqr.time_var) == 11


def test_noise_does_not_abort_the_data_driven_dialog(board, clock):
    worker = ExperimentWorker(
        dict(
            simulate=False,
            port="COM1",
            baud=500000,
            Ts=0.1,
            setpoint=1,
            u_min=0,
            u_max=5,
            ai_index=0,
            pwm_pin=9,
            adc_min=0.0,
            adc_max=5.0,
        )
    )
    worker._open()
    board._rx_buf.extend(b"\x00")
    measured, _ = worker._exchange()
    assert measured == pytest.approx(board.plant.volts, abs=0.01)
    worker._actuate(1.0)
    assert board.duty[9] == 51
