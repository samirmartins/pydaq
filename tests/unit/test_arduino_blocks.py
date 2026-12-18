"""Independent wire vectors for the PYDAQ4 continuous stream."""
import struct
from binascii import crc_hqx

import pytest

from pydaq.utils.arduino_blocks import BlockParser


def block(seq=0, tick=0xfffffff0, status=0, session=42):
    header = struct.pack("<IIIH4B", session, seq, tick, 40, 5, 2, status, 1)
    payload = header + struct.pack("<4H", 1023, 0, 100, 300)
    return b"\xd4\x4b" + payload + struct.pack(">H", crc_hqx(payload, 65535))


def test_split_and_join_across_rollover_in_requested_channel_order():
    p = BlockParser(42, [2, 0], 40)
    assert p.feed(block()[:7]) == []
    frames = p.feed(block()[7:] + block(2, 64))
    assert [f.seq for f in frames] == list(range(4))
    assert [f.times for f in frames] == [(20, 0), (60, 40), (100, 80), (140, 120)]
    assert frames[0].values == {0: 5., 2: 0.}
    assert p.high_water == 1


@pytest.mark.parametrize("bad", [block(3, 104), block(), block(2, 80), block(2, 64, 1),
                                 block(2, 64, session=41), block(2, 64)[:-1] + b"x"])
def test_bad_block_never_creates_a_valid_nominal_timeline(bad):
    p = BlockParser(42, [0, 2], 40)
    p.feed(block())
    with pytest.raises(RuntimeError):
        p.feed(bad)
    assert p.rejected or p.overflow or p.checksum_errors or p.dropped_frames
    assert p.frames_received == 2


def test_speed_falls_back_and_checks_echo_crc(monkeypatch):
    from pydaq.utils.arduino_blocks import negotiate_link
    from types import SimpleNamespace
    calls = []
    def write(command):
        calls.append((port.baudrate, command[:2]))
    def read(size):
        if port.baudrate == 2000000:
            return bytes(size)
        body = struct.pack("<IIIB", 42, len([b for b, c in calls if c == b"!E" and b == 1000000]), 0, 0)
        return b"\xa5Z" + body + struct.pack(">H", crc_hqx(body, 65535))
    port = SimpleNamespace(baudrate=500000, timeout=.05, write=write, read=read,
                           reset_input_buffer=lambda: None, flush=lambda: None)
    monkeypatch.setattr("time.sleep", lambda _: None)
    p = SimpleNamespace(session=42, board="MEGA2560")
    assert negotiate_link(port, p) == 1000000
    assert port.baudrate == 1000000 and port.timeout == .05
    assert calls.count((500000, b"!U")) == 2
    p.board = "LEONARDO"
    assert negotiate_link(port, p) is None


def test_search_crosses_50khz_and_rechecks_recommendation():
    from pydaq.utils.arduino_benchmark import qualify
    seen = []

    def trial(period, full):
        seen.append((period, full))
        return period >= 19

    assert qualify(trial, 18, 500) == (19, 21)
    assert seen.count((19, True)) == 3 and seen.count((21, True)) == 3
    assert any(t == 18 for t, _ in seen)


def test_search_rejects_intermittent_rate_and_cancellation():
    from pydaq.utils.arduino_benchmark import qualify
    assert qualify(lambda t, full: t > 20 or not full, 20, 50)[0] > 20
    assert qualify(lambda *_: None, 20, 50) == (None, None)
    assert qualify(lambda *_: False, 20, 50) == (None, None)


def test_calibration_expires_for_another_board_transport_or_load(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pydaq.utils import arduino_calibration as cal
    monkeypatch.setattr(cal, "directory", lambda: tmp_path)
    device = SimpleNamespace(device="COM4", serial_number="123", vid=123, pid=5, location="a")
    monkeypatch.setattr("serial.tools.list_ports.comports", lambda: [device])
    config = dict(port="COM4", board="UNO", firmware="4.1", inputs=[0], outputs=[],
                  baud=2000000, profile="precision", load="acquisition")
    cal.save(config, 125, 140)
    assert cal.read(config)["recommended_us"] == 140
    for k, value in dict(board="MEGA2560", firmware="4.2", inputs=[1], outputs=[9],
                         baud=500000, profile="performance", load="filters").items():
        assert cal.read(dict(config, **{k: value})) is None
    with pytest.warns(UserWarning, match="140"):
        cal.warn_if_fast(config, 130)
    cal.save(config, None, None)
    assert cal.read(config) is None
    cal.save(config, 125, 140)
    assert cal.preferred_link(config) == 2000000
    device.serial_number = None
    assert cal.read(config) is None


def test_silent_adc_times_out_and_cancel_returns_without_samples():
    from types import SimpleNamespace
    from pydaq.utils.arduino_blocks import read_blocks
    parser = BlockParser(42, [0, 2], 40)
    port = SimpleNamespace(read=lambda n: b"")
    with pytest.raises(TimeoutError, match="PYDAQ4"):
        next(read_blocks(port, parser, lambda: False))
    assert parser.timeouts == 1 and parser.frames_received == 0
    assert not list(read_blocks(port, parser, lambda: True))


def test_invalid_timer_or_transport_never_starts_stream():
    from types import SimpleNamespace
    from pydaq.utils.arduino_blocks import begin_blocks, scan_period
    session = SimpleNamespace(board="UNO", session=42)
    assert scan_period(40000, 1) is None
    with pytest.raises(ValueError, match="multiple"):
        scan_period(103, 6)
    with pytest.raises(ValueError, match="spacing"):
        begin_blocks(None, session, [0], 20, "precision", 2000000)
    with pytest.raises(ValueError, match="serial rate"):
        begin_blocks(None, session, [0], 20, "performance", 1000000)
