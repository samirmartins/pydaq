import json

import numpy as np
import pytest

from pydaq.signal_generation import SignalGeneration


@pytest.fixture
def send(arduino, nidaq, clock):
    def make(data, channels=("D9",), **kwargs):
        return SignalGeneration(data=data, channels=list(channels), ts=0.1, **kwargs)

    return make


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
def test_arduino_output_is_digital(send, arduino, mode, tmp_path):
    obj = send([0, 5, 0], plot_mode=mode, com="COM7")
    source = tmp_path / "time.dat"
    source.write_text("0\n5\n0\n")
    obj.path = str(source)
    obj.signal_generation_arduino()
    assert arduino.sent == ["0", "V", "H", "9:0", "9:255", "9:0", "9:0"]
    assert obj.sent_data_history["D9"] == [0.0, 5.0, 0.0] and not arduino.is_open
    np.testing.assert_allclose(obj.time_var["D9"], [0, 0.1, 0.2], atol=1e-9)
    assert obj.saved_path is not None
    assert obj.saved_path.parent == tmp_path and obj.saved_path.name.startswith(
        "signal_generation_"
    )
    assert [f.name for f in obj.saved_path.glob("*.json")] == ["timing.json"]
    timing = json.loads((obj.saved_path / "timing.json").read_text(encoding="utf-8"))
    assert (timing["board"], timing["device"], timing["source"]) == (
        "Arduino",
        "COM7",
        "host write completion",
    )
    assert timing["unit"] == "s" and timing["samples"] == 3 and timing["valid"]
    np.testing.assert_array_equal(np.loadtxt(obj.saved_time_file), obj.time_var["D9"])
    assert source.read_text() == "0\n5\n0\n"
    if mode != "no":
        assert obj.ax.getAxis("right").isVisible()


def test_confirmed_arduino_generation_reports_board_timing(send, monkeypatch):
    from pydaq.utils import arduino_schedule

    def generate(port, channels, data, period, buffer, stopped):
        buffer.append_sample(0.0, {"D9": 5.0})
        return True

    monkeypatch.setattr(arduino_schedule, "supported", lambda *_: True)
    monkeypatch.setattr(arduino_schedule, "generate", generate)
    obj = send([5], com="/dev/ttyACM0")
    obj.signal_generation_arduino()
    timing = json.loads((obj.saved_path / "timing.json").read_text(encoding="utf-8"))
    assert timing["board"] == "Arduino" and timing["device"] == "/dev/ttyACM0"
    assert timing["source"] == "Arduino confirmed output"


def test_uno_refuses_pwm_on_d2_before_sending_any_channel(send, arduino):
    obj = send([[0, 0], [5, 2.5]], channels=["D9", "D2"])
    with pytest.warns(UserWarning, match="D2 does not support PWM on UNO"):
        obj.signal_generation_arduino()
    assert not any(cmd.startswith(("2:", "9:")) for cmd in arduino.sent)
    assert not obj.arduino_generation_complete and not arduino.is_open


@pytest.mark.parametrize(
    "board, channels, data, command",
    [
        ("UNO,6,20", ["D2"], [0, 5], "2:255"),
        ("UNO,6,20", ["D9"], [0, 2.5], "9:128"),
        ("UNO,6,20", ["D2", "D9"], [[0, 0], [5, 2.5]], "2:255,9:128"),
        ("MEGA2560,16,70", ["D2"], [0, 2.5], "2:128"),
    ],
)
def test_generation_checks_pwm_per_board_and_channel(send, arduino, board, channels, data, command):
    arduino.board = board
    obj = send(data, channels=channels)
    obj.signal_generation_arduino()
    assert obj.arduino_generation_complete and command in arduino.sent


def test_arduino_output_supports_pwm_levels(send, arduino, monkeypatch):
    """Intermediate voltages between 0 and 5 V are quantized to 8-bit PWM (0-255) and bypass binary G2."""
    from pydaq.utils import arduino_schedule

    called_g2 = []
    monkeypatch.setattr(
        arduino_schedule, "supported", lambda *a, **k: (called_g2.append(True), True)[1]
    )
    obj = send([0.0, 2.5, 3.75, 5.0], channels=["D3"], plot_mode="no")
    obj.signal_generation_arduino()
    assert not called_g2
    assert arduino.sent[:2] == ["0", "V"]
    assert arduino.sent[2].startswith("T:")
    assert arduino.sent[3:] == ["0", "3:0", "3:128", "3:191", "3:255", "3:0"]
    np.testing.assert_allclose(
        obj.sent_data_history["D3"],
        [0.0, 128 * 5.0 / 255.0, 191 * 5.0 / 255.0, 5.0],
        atol=1e-9,
    )


@pytest.mark.parametrize("bad_values", [[-0.5, 2.5], [1.0, 5.5]])
def test_arduino_output_rejects_out_of_range_voltages(send, arduino, bad_values):
    obj = send(bad_values, channels=["D3"], plot_mode="no")
    with pytest.warns(UserWarning, match=r"\[0, 5\] V"):
        obj.signal_generation_arduino()
    assert not arduino.sent and obj.sent_data_history["D3"] == []


def test_arduino_broadcasts_to_all_channels(send, arduino):
    send([5, 0], channels=["D8", "D9"]).signal_generation_arduino()
    assert arduino.sent[3:] == ["8:255,9:255", "8:0,9:0", "8:0,9:0"]


def test_arduino_matrix_per_channel(send, arduino):
    send([[5, 0]], channels=["D8", "D9"]).signal_generation_arduino()
    assert arduino.sent[3] == "8:255,9:0"


def test_arduino_single_column_matrix(send, arduino):
    send([[5], [0]]).signal_generation_arduino()
    assert arduino.sent[3:5] == ["9:255", "9:0"]


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_column_mismatch(send, arduino, nidaq, errors, board):
    with pytest.warns(UserWarning, match="Missing configuration"):
        obj = send(np.zeros((2, 3)), channels=["D8", "D9"])
    getattr(obj, f"signal_generation_{board}")()
    assert errors and not arduino.sent and not nidaq.written


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_missing_data(send, board):
    obj = send(None)
    assert obj.data.size == 0
    obj.data = None
    with pytest.warns(UserWarning, match="define data"):
        getattr(obj, f"signal_generation_{board}")()


@pytest.mark.parametrize("channel", ["ao0", 0])
def test_single_channel_argument(channel):
    assert SignalGeneration(channels=channel).channels == [channel]
    assert SignalGeneration().channels == ["ao0"]


def test_wrong_firmware(send, arduino):
    arduino.frame = b"hello\n"
    with pytest.warns(UserWarning, match="Firmware not detected.*Tools > Hardware Setup"):
        send([5]).signal_generation_arduino()
    assert arduino.sent[0] == "0" and "V" in arduino.sent


def test_busy_port(send, arduino):
    arduino.fail_open = True
    with pytest.warns(UserWarning, match="Failed to open serial port"):
        send([5]).signal_generation_arduino()


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
def test_nidaq_writes_the_signal(send, nidaq, mode):
    obj = send([1, 2.5, 4], channels=["ao0"], plot_mode=mode)
    obj.signal_generation_nidaq()
    assert nidaq.tasks[0].timing.configured is True
    timing = json.loads((obj.saved_path / "timing.json").read_text(encoding="utf-8"))
    assert timing["board"] == "NI-DAQ" and timing["device"] == obj.device
    assert timing["source"] == "DAQmx generated samples [simulated]"
    np.testing.assert_allclose(nidaq.written[0], [1.0, 2.5, 4.0])
    assert nidaq.written[-1] == 0.0 and nidaq.closed == len(nidaq.tasks)
    assert obj.sent_data_history["ao0"] == [1.0, 2.5, 4.0]
    if mode != "no":
        assert not obj.ax.getAxis("right").isVisible()


def test_nidaq_usb6008_fallback_software_paced(send, nidaq):
    """When AO hardware timing is unsupported (e.g. NI USB-6008), SignalGeneration falls back cleanly."""
    nidaq.ao_hw_timed = False
    obj = send([1, 2.5, 4], channels=["ao0"], plot_mode="no")
    with pytest.warns(UserWarning, match="USB-6008|software-paced"):
        obj.signal_generation_nidaq()
    assert nidaq.tasks[0].timing.configured is False
    timing = json.loads((obj.saved_path / "timing.json").read_text(encoding="utf-8"))
    assert timing["board"] == "NI-DAQ" and timing["device"] == obj.device
    assert timing["source"] == "host write completion [simulated]"
    assert nidaq.written == [1, 2.5, 4, 0] and nidaq.closed == len(nidaq.tasks)
    assert obj.sent_data_history["ao0"] == [1.0, 2.5, 4.0]


@pytest.mark.parametrize(
    "data, channels, expected_first",
    [
        ([[1, 2], [3, 4]], ["ao0", "ao1"], np.array([[1.0, 3.0], [2.0, 4.0]])),
        ([[1], [3]], ["ao0"], np.array([1.0, 3.0])),
    ],
)
def test_nidaq_matrix(send, nidaq, data, channels, expected_first):
    obj = send(data, channels=channels, ao_max=4)
    obj.signal_generation_nidaq()
    payload = nidaq.written[0]
    assert payload.dtype == np.float64 and payload.flags.c_contiguous
    np.testing.assert_array_equal(payload, expected_first)
    for channel, samples in zip(channels, np.atleast_2d(expected_first)):
        np.testing.assert_array_equal(obj.sent_data_history[channel], samples)
    assert nidaq.tasks[-1].ao_channels.config == {"min_val": 0.0, "max_val": 4.0}
    assert not any(nidaq.ao_now.values()) and nidaq.closed == len(nidaq.tasks)


def test_nidaq_without_driver(send, no_nidaq, errors, nidaq):
    send([1], channels=["ao0"]).signal_generation_nidaq()
    assert errors and not nidaq.tasks


@pytest.mark.parametrize("board, channel", [("arduino", "D9"), ("nidaq", "ao0")])
def test_closing_the_plot_stops_output(send, monkeypatch, board, channel, wait_for_close):
    obj = send(np.ones(10000), channels=[channel], plot_mode="realtime")
    monkeypatch.setattr(obj, "_update_plot", lambda *a, **k: obj._on_plot_close(None))
    getattr(obj, f"signal_generation_{board}")()
    assert obj.plot_closed_by_user and 0 < len(obj.sent_data_history[channel]) < 10000


@pytest.mark.parametrize("board, channels", [("arduino", ["D8", "D9"]), ("nidaq", ["ao0", "ao1"])])
@pytest.mark.parametrize(
    "payload", [np.array([5.0, 0.0]), np.array([[5.0], [0.0]])], ids=["1d", "col"]
)
def test_multichannel_broadcasts_1d_and_column_data_assigned_after_init(
    send, arduino, nidaq, board, channels, payload
):
    """Multi-channel SignalGeneration must broadcast (N,) and (N, 1) arrays assigned after __init__ (B49)."""
    obj = send(None, channels=channels)
    obj.data = payload
    getattr(obj, f"signal_generation_{board}")()
    for ch in channels:
        assert len(obj.sent_data_history[ch]) == 2


@pytest.mark.parametrize("board, channel", [("arduino", "D9"), ("nidaq", "ao0")])
@pytest.mark.parametrize(
    "bad_data",
    [None, [], np.array([]), np.array(3.0)],
    ids=["none", "empty_list", "empty_arr", "scalar_0d"],
)
def test_empty_and_0d_data_rejected(send, board, channel, bad_data):
    """SignalGeneration must reject None, empty, and 0D data with a warning instead of crashing (B50)."""
    obj = send(None, channels=[channel])
    obj.data = bad_data
    with pytest.warns(UserWarning):
        getattr(obj, f"signal_generation_{board}")()
    assert obj.sent_data_history[channel] == []


def test_arduino_serial_error_clears_sending_running(send, arduino):
    """SerialException in Arduino SignalGeneration worker must clear sending_running (B50)."""
    arduino.fail_open = True
    obj = send([5.0, 0.0], channels=["D9"])
    with pytest.warns(UserWarning, match="Hardware error"):
        obj.signal_generation_arduino()
    assert obj.sending_running is False


def test_nidaq_plays_the_whole_signal_before_stopping(send, nidaq, monkeypatch, clock):
    """Preparing the board takes time, and that time must not be taken from the last samples."""
    import fakes

    moments = {}

    def start(task):
        clock.now += 0.25  # two and a half sample periods
        moments["start"] = clock.now

    monkeypatch.setattr(fakes.FakeTask, "start", start)
    monkeypatch.setattr(fakes.FakeTask, "stop", lambda task: moments.setdefault("stop", clock.now))
    obj = send([1, 2, 3, 4], channels=["ao0"], plot_mode="no")
    obj.signal_generation_nidaq()
    assert moments["stop"] - moments["start"] >= 0.4 - 1e-9


def test_ni_send_reports_only_generated_scans(send, monkeypatch, tmp_path):
    import fakes

    monkeypatch.setattr(fakes._FakeTiming, "samp_clk_rate", 12.5)
    monkeypatch.setattr(fakes.FakeTask, "total_samp_per_chan_generated", 2, raising=False)
    obj = send([1, 2, 3, 4], channels=["ao0"])
    obj.path = str(tmp_path)
    with pytest.warns(UserWarning, match="generation"):
        obj.signal_generation_nidaq()
    assert obj.time_var["ao0"] == [0.0, 0.08]
    assert obj.sent_data_history["ao0"] == [1, 2]
    assert obj.saved_path.parent == tmp_path and obj.saved_path.name.startswith(
        "signal_generation_"
    )
    assert [f.name for f in obj.saved_path.glob("*.json")] == ["timing.json"]
    np.testing.assert_array_equal(np.loadtxt(obj.saved_time_file), [0.0, 0.08])


def test_arduino_mega_drives_pins_above_d13(send, arduino):
    arduino.board = "MEGA2560,16,70"
    send([5, 0], channels=["D44"]).signal_generation_arduino()
    assert arduino.sent[-3:] == ["44:255", "44:0", "44:0"]


@pytest.mark.parametrize(
    "board,message", [("UNO,6,20", "UNO has D2 to D19"), ("UNO", "Upload the current firmware")]
)
def test_arduino_pin_the_board_lacks_is_refused(send, arduino, board, message):
    arduino.board = board
    with pytest.warns(UserWarning, match=message):
        send([5, 0], channels=["D44"]).signal_generation_arduino()
    assert not any(c.startswith("44:") for c in arduino.sent)


@pytest.mark.parametrize("mode", ["realtime", "end"])
def test_sent_signal_is_drawn_as_held_steps(send, arduino, mode, monkeypatch):
    """Each sample is held until the next one: ramps between samples showed values never sent."""
    from pydaq.guis import realtime_plot

    windows = []
    original = realtime_plot.RealtimePlotWindow.__init__
    monkeypatch.setattr(
        realtime_plot.RealtimePlotWindow,
        "__init__",
        lambda self, *a, **k: (original(self, *a, **k), windows.append(self))[0],
    )
    obj = send([0, 5, 0], plot_mode=mode)
    obj.signal_generation_arduino()
    assert windows[-1].plot_widget.curve("y1:D9").opts["stepMode"] == "right"
