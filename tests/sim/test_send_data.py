import numpy as np
import pytest

from pydaq.send_data import SendData


@pytest.fixture
def send(arduino, nidaq, clock):
    def make(data, channels=("D9",), **kwargs):
        return SendData(data=data, channels=list(channels), ts=0.1, **kwargs)

    return make


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
def test_arduino_output_is_digital(send, arduino, mode):
    obj = send([0, 5, 2.5], plot_mode=mode)
    obj.send_data_arduino()
    # Documented as digital output: 5 V above 2.5 V, otherwise 0 V.
    assert arduino.sent == ["0", "9:0", "9:255", "9:0", "9:0"]
    assert obj.sent_data_history["D9"] == [0.0, 5.0, 0.0] and not arduino.is_open
    np.testing.assert_allclose(obj.time_var["D9"], [0, 0.1, 0.2], atol=1e-9)


def test_arduino_broadcasts_to_all_channels(send, arduino):
    send([5, 0], channels=["D8", "D9"]).send_data_arduino()
    assert arduino.sent[1:] == ["8:255,9:255", "8:0,9:0", "8:0,9:0"]


def test_arduino_matrix_per_channel(send, arduino):
    send([[5, 0]], channels=["D8", "D9"]).send_data_arduino()
    assert arduino.sent[1] == "8:255,9:0"


def test_arduino_single_column_matrix(send, arduino):
    send([[5], [0]]).send_data_arduino()
    assert arduino.sent[1:3] == ["9:255", "9:0"]


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_column_mismatch(send, arduino, nidaq, errors, board):
    with pytest.warns(UserWarning, match="Missing configuration"):
        obj = send(np.zeros((2, 3)), channels=["D8", "D9"])
    getattr(obj, f"send_data_{board}")()
    assert errors and not arduino.sent and not nidaq.written


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_missing_data(send, board):
    obj = send(None)
    assert obj.data.size == 0
    obj.data = None
    with pytest.warns(UserWarning, match="define data"):
        getattr(obj, f"send_data_{board}")()


@pytest.mark.parametrize("channel", ["ao0", 0])
def test_single_channel_argument(channel):
    assert SendData(channels=channel).channels == [channel]
    assert SendData().channels == ["ao0"]


def test_wrong_firmware(send, arduino):
    arduino.frame = b"hello\n"
    with pytest.warns(UserWarning, match="Firmware not detected"):
        send([5]).send_data_arduino()
    assert arduino.sent == ["0"]


def test_busy_port(send, arduino):
    arduino.fail_open = True
    with pytest.warns(UserWarning, match="Failed to open serial port"):
        send([5]).send_data_arduino()


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
def test_nidaq_writes_the_signal(send, nidaq, mode):
    obj = send([1, 2.5, 4], channels=["ao0"], plot_mode=mode)
    obj.send_data_nidaq()
    assert nidaq.written == [1, 2.5, 4, 0] and nidaq.closed == 1
    assert obj.sent_data_history["ao0"] == [1, 2.5, 4]


@pytest.mark.parametrize(
    "data, channels, written",
    [
        ([[1, 2], [3, 4]], ["ao0", "ao1"], [[1, 2], [3, 4], [0, 0]]),
        ([[1], [3]], ["ao0"], [1, 3, 0]),
    ],
)
def test_nidaq_matrix(send, nidaq, data, channels, written):
    send(data, channels=channels, ao_max=4).send_data_nidaq()
    assert nidaq.written == written
    assert nidaq.tasks[-1].ao_channels.config == {"min_val": 0.0, "max_val": 4.0}


def test_nidaq_without_driver(send, no_nidaq, errors, nidaq):
    send([1], channels=["ao0"]).send_data_nidaq()
    assert errors and not nidaq.tasks


@pytest.mark.parametrize("board, channel", [("arduino", "D9"), ("nidaq", "ao0")])
def test_closing_the_plot_stops_output(send, monkeypatch, board, channel):
    obj = send(np.ones(10000), channels=[channel], plot_mode="realtime")
    monkeypatch.setattr(obj, "_update_plot", lambda *a, **k: obj._on_plot_close(None))
    getattr(obj, f"send_data_{board}")()
    assert obj.plot_closed_by_user and 0 < len(obj.sent_data_history[channel]) < 10000
