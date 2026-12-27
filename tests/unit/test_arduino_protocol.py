"""TDD unit tests for pydaq.utils.arduino_protocol (binary v2 framing & commands)."""

import pytest

from pydaq.utils.arduino_protocol import (
    ADC_MAX,
    ADC_VREF,
    BAUD_RATE_V2,
    HANDSHAKE_CMD,
    HANDSHAKE_REPLY,
    HANDSHAKE_TIMEOUT_S,
    OUTPUT_QUEUE_SIZE,
    BinaryFrameParser,
    OutputSchedule,
    build_binary_frame,
    channels_to_mask,
    encode_actuate,
    encode_handshake,
    encode_poll,
    encode_start_stream,
    encode_stop,
    mask_to_channels,
    min_stream_period_us,
    stream_period_us,
    verify_firmware_v2,
)


def test_constants_and_channel_masks():
    assert BAUD_RATE_V2 == 500000
    assert encode_handshake() == HANDSHAKE_CMD == b"V\n"
    assert HANDSHAKE_REPLY == b"PYDAQ2.1"
    assert encode_stop() == b"0\n"

    assert channels_to_mask([0]) == 0b000001
    assert channels_to_mask(["A0", "A2", "A5"]) == 0b100101
    assert channels_to_mask([0, 1, 2, 3, 4, 5]) == 0b111111
    assert mask_to_channels(0b100101) == (0, 2, 5)

    with pytest.raises(ValueError):
        channels_to_mask([])
    with pytest.raises(ValueError):
        channels_to_mask(["A16"])
    with pytest.raises(ValueError, match="at most 6"):
        channels_to_mask(range(7))
    with pytest.raises(ValueError):
        channels_to_mask([-1])


def test_command_encoders_and_uart_pin_protection():
    assert encode_start_stream(500, [0, 2]) == b"S:500,5\n"
    with pytest.raises(ValueError):
        encode_start_stream(0, [0])

    assert encode_actuate({9: 128, 10: 300, 3: -5}) == b"W:9:128,10:255,3:0\n"
    assert encode_actuate({"D9": 64}) == b"W:9:64\n"

    # Must reject UART pins D0 and D1 and out-of-range pins
    for bad_pin in (0, 1, 54, -1):
        with pytest.raises(ValueError):
            encode_actuate({bad_pin: 100})

    assert encode_poll([0]) == b"P:1\n"
    assert encode_poll([0, 1], {9: 200}) == b"P:3|9:200\n"


@pytest.mark.parametrize(
    "channels,counts",
    [
        ([0], [512]),
        ([0, 2], [0, 1023]),
        ([0, 1, 2, 3, 4, 5], [100, 200, 300, 400, 500, 1023]),
    ],
)
def test_binary_frame_round_trip(channels, counts):
    mask = channels_to_mask(channels)
    frame = build_binary_frame(mask, seq=42, counts=counts)
    # 2 sync + 1 mask + 2 seq + 2*N samples + 1 checksum
    assert len(frame) == 6 + 2 * len(channels)

    parser = BinaryFrameParser()
    out = parser.feed(frame)
    assert len(out) == 1
    seq, volts = out[0]
    assert seq == 42
    assert set(volts.keys()) == set(channels)
    for ch, c in zip(channels, counts):
        assert volts[ch] == pytest.approx(c * ADC_VREF / ADC_MAX)
    assert parser.frames_received == 1
    assert parser.dropped_frames == 0
    assert parser.checksum_errors == 0


def test_parser_handles_partial_chunks_and_garbage_resync():
    mask = channels_to_mask([0, 3])
    f1 = build_binary_frame(mask, seq=1, counts=[256, 768])
    f2 = build_binary_frame(mask, seq=2, counts=[512, 1023])
    stream = b"\x00\xffnoise\xaa\x00" + f1 + b"junk" + f2

    parser = BinaryFrameParser()
    collected = []
    # Feed 1 byte at a time to stress state machine
    for i in range(len(stream)):
        collected.extend(parser.feed(stream[i : i + 1]))

    assert len(collected) == 2
    assert collected[0][0] == 1
    assert collected[1][0] == 2
    assert collected[1][1][3] == pytest.approx(5.0)
    assert parser.dropped_frames == 0


def test_parser_detects_checksum_error_and_recovers_next_frame():
    mask = channels_to_mask([0])
    good1 = build_binary_frame(mask, seq=10, counts=[100])
    corrupted = bytearray(build_binary_frame(mask, seq=11, counts=[200]))
    corrupted[-1] ^= 0xFF  # corrupt checksum
    good2 = build_binary_frame(mask, seq=12, counts=[300])

    parser = BinaryFrameParser()
    out = parser.feed(good1 + bytes(corrupted) + good2)

    assert [s for s, _ in out] == [10, 12]
    assert parser.checksum_errors == 1
    # Sequence jumped from 10 to 12 -> 1 dropped frame detected
    assert parser.dropped_frames == 1


def test_parser_sequence_wraparound_keeps_counting():
    mask = channels_to_mask([0])
    f1 = build_binary_frame(mask, seq=65535, counts=[100])
    f2 = build_binary_frame(mask, seq=0, counts=[200])
    f3 = build_binary_frame(mask, seq=3, counts=[300])  # missed seq 1 and 2

    parser = BinaryFrameParser()
    out = parser.feed(f1 + f2 + f3)
    # The sample number keeps growing, so that it can be turned into time
    assert [s for s, _ in out] == [65535, 65536, 65539]
    assert parser.dropped_frames == 2

    parser.reset()
    assert parser.frames_received == 0
    assert parser.dropped_frames == 0
    assert parser.checksum_errors == 0


def test_parser_rejects_invalid_mask_and_resyncs():
    # Craft fake sync with mask=0 followed by valid frame
    bad_mask = bytes([0xAA, 0x55, 0x00, 0x01, 0x00, 0x00])
    good = build_binary_frame(channels_to_mask([1]), seq=5, counts=[512])
    parser = BinaryFrameParser()
    out = parser.feed(bad_mask + good)
    assert len(out) == 1
    assert out[0][0] == 5
    assert 1 in out[0][1]


class _FakeSer:
    timeout = 7

    def __init__(self, replies):
        self.replies = list(replies)
        self.writes = []

    def reset_input_buffer(self):
        pass

    reset_output_buffer = reset_input_buffer

    def write(self, data):
        self.writes.append(data)

    def readline(self):
        return self.replies.pop(0) if self.replies else b""


def test_verify_firmware_v2():
    ok_ser = _FakeSer([b"", b"PYDAQ2.1\r\n"])
    assert verify_firmware_v2(ok_ser) is True
    assert ok_ser.writes == [b"0\n", b"V\n", b"V\n"] and ok_ser.timeout == 7

    old_ser = _FakeSer([b"1023,512,0,0,0,0\r\n", b""])
    assert verify_firmware_v2(old_ser) is False


def test_verify_firmware_v2_waits_for_a_board_that_is_still_booting():
    """Opening the port resets most boards, and the bootloader takes up to about 2 s."""
    silent_seconds = 4.0
    booting = _FakeSer([b""] * int(silent_seconds / HANDSHAKE_TIMEOUT_S) + [b"PYDAQ2.1\r\n"])
    assert verify_firmware_v2(booting) is True


def test_mega_bootloader_needs_an_uninterrupted_quiet_interval():
    class Mega(_FakeSer):
        ready = False

        def readline(self):
            if self.ready:
                return b"PYDAQ2.1\r\n"
            self.ready = self.timeout >= 1.25
            return b""

    board = Mega([])
    assert verify_firmware_v2(board)
    assert board.writes == [b"0\n", b"V\n", b"V\n"] and board.timeout == 7


def test_windows_uno_keeps_the_first_command_after_reconfiguration(monkeypatch):
    from serial.serialutil import SerialBase

    from pydaq.utils import arduino_protocol as protocol
    from pydaq.utils.arduino_schedule import supported

    class Uno(SerialBase):
        tick_us = 1.0
        pending = b""
        reply = b""

        def _reconfigure_port(self):
            # A line-coding change on the Uno USB bridge contaminates the next line.
            self.pending = b"\x00"

        def reset_input_buffer(self):
            self.reply = b""

        def reset_output_buffer(self):
            pass

        def write(self, data):
            lines = (self.pending + data).split(b"\n")
            self.pending = lines.pop()
            for line in lines:
                if line == b"V":
                    self.reply = b"PYDAQ2.1,PYDAQ4.1\r\n"
                elif line.startswith(b"T:"):
                    self.reply = b"PYDAQ3," + line[2:] + b",UNO,6,20\r\n"
                elif line == b"H":
                    self.reply = b"PYDAQ3-S1\r\n"

        def readline(self):
            line, self.reply = self.reply, b""
            return line

    monkeypatch.setattr(protocol, "platform", "win32")
    port = Uno(timeout=1)
    port.is_open = True
    assert verify_firmware_v2(port)
    assert protocol.negotiate_timing(port, [0]).board == "UNO"
    assert supported(port)
    assert port.timeout == 1 and port.pending == b""


def test_validation_edges():
    with pytest.raises(ValueError):
        encode_actuate({})
    with pytest.raises(ValueError):
        build_binary_frame(channels_to_mask([0, 1]), seq=0, counts=[100])
    with pytest.raises(ValueError):
        channels_to_mask([True])
    with pytest.raises(ValueError):
        encode_actuate({True: 10})


def test_schedule_sends_changes_before_they_are_due():
    schedule = OutputSchedule([(0, {9: 0}), (50, {9: 255, "D10": 255})])
    assert schedule.next_commands(0) == b"Q:0,9:0\nQ:50,9:255,10:255\n"
    assert schedule.next_commands(60) == b""


def test_schedule_never_overflows_the_board():
    schedule = OutputSchedule([(k, {9: k % 2}) for k in range(1000)])
    assert schedule.next_commands(0).count(b"Q:") == OUTPUT_QUEUE_SIZE
    assert schedule.next_commands(0) == b""  # nothing was applied yet
    assert schedule.next_commands(10).count(b"Q:") == 10


def test_schedule_follows_the_16_bit_counter_of_the_board():
    """A change too far ahead would look like one in the past."""
    schedule = OutputSchedule([(70000, {9: 255})])
    assert schedule.next_commands(0) == schedule.next_commands(30000) == b""
    assert schedule.next_commands(60000) == f"Q:{70000 - 65536},9:255\n".encode()


def test_parser_reports_outputs_applied_late():
    parser = BinaryFrameParser()
    parser.feed(build_binary_frame(1, seq=0, counts=[512]))
    assert parser.late_outputs is False
    ((_, volts),) = parser.feed(build_binary_frame(1, seq=1, counts=[512], late_outputs=True))
    assert parser.late_outputs is True and volts[0] == pytest.approx(2.5, abs=0.01)
    parser.reset()
    assert parser.late_outputs is False


def test_stream_period_is_the_whole_microseconds_the_board_counts():
    assert stream_period_us(0.001, 1) == 1000
    assert stream_period_us(0.00123456, 1) == 1235


@pytest.mark.parametrize("n_channels", range(1, 7))
def test_minimum_period_leaves_time_to_send_each_frame(n_channels):
    send_us = (22 + 4 * n_channels) * 10 / BAUD_RATE_V2 * 1e6  # 8N1: 10 bits per byte
    assert min_stream_period_us(n_channels) > send_us


def test_ts_faster_than_the_serial_link_is_refused():
    with pytest.raises(ValueError, match="too short.*1 Arduino channel"):
        stream_period_us(0.00001, 1)


def test_more_channels_need_a_longer_period():
    ts = min_stream_period_us(1) * 1e-6
    assert stream_period_us(ts, 1) == min_stream_period_us(1)
    with pytest.raises(ValueError, match="too short"):
        stream_period_us(ts, 6)


def test_board_clock_is_independent_of_sequence_and_transport():
    import binascii
    import struct

    from pydaq.utils.arduino_protocol import MeasurementParser

    def packet(seq, tick, session=123):
        data = struct.pack("<BHIIIBIHHH", 0x85, seq, session, tick, 0, 0, 0, 60, 1023, 0)
        return b"\xaa\x55" + data + struct.pack(">H", binascii.crc_hqx(data, 65535))

    parser = MeasurementParser(123, [2, 0])
    bad = packet(1, 2)
    wire = (
        packet(0, 0xFFFFFFF0)
        + bad[:-1]
        + packet(1, 992)
        + packet(1, 992)
        + packet(2, 1234, 4)
        + packet(3, 2996)
    )
    frames = [frame for byte in wire for frame in parser.feed(bytes([byte]))]
    assert [f.seq for f in frames] == [0, 1, 3]
    assert [f.times for f in frames] == [(60, 0), (1068, 1008), (3072, 3012)]
    assert frames[0].values == {0: 5, 2: 0}
    assert parser.dropped_frames == parser.checksum_errors == 1
    assert parser.rejected == 2
    parser = MeasurementParser(123, [0, 2])
    assert [f.seq for f in parser.feed(packet(65535, 4) + packet(0, 100))] == [65535, 65536]


@pytest.mark.parametrize(
    "n,us", [(1, 240), (2, 300), (3, 360), (4, 420), (5, 480), (6, 540), (6, 600), (6, 1000)]
)
def test_refuse_unsustainable_frame_rates(n, us):
    with pytest.raises(ValueError, match="Hz"):
        stream_period_us(us / 1e6, n)


def test_poll_rejects_old_request_and_ambiguous_pause(arduino, monkeypatch):
    from pydaq.utils import arduino_protocol as protocol

    parser = protocol.negotiate_timing(arduino, [0])
    first, frames = protocol.poll(arduino, parser, encode_poll([0]))
    assert frames[0].seq == 0
    monkeypatch.setattr(arduino, "read", lambda size: first)
    assert not protocol.poll(arduino, parser, encode_poll([0]))[1]
    assert parser.rejected == 1
    monkeypatch.setattr(protocol.time, "monotonic", lambda: parser.last_host + 4300)
    writes = len(arduino.sent)
    with pytest.raises(TimeoutError, match="Ambiguous"):
        protocol.poll(arduino, parser, encode_poll([0], {9: 255}))
    assert len(arduino.sent) == writes


@pytest.mark.parametrize("n", range(1, 7))
def test_admission_uses_each_profile_and_the_negotiated_target(n):
    pure = min_stream_period_us(n)
    step = min_stream_period_us(n, "step")
    model = min_stream_period_us(n, "prbs")
    assert pure < step < model
    if n == 5:
        assert pure > 1350  # CRC and sequence gap in the Uno endurance run
    for target in ("UNO", "MEGA2560", "NANO", "LEONARDO"):
        for profile in ("acquisition", "step", "prbs"):
            us = min_stream_period_us(n, profile, target)
            with pytest.raises(ValueError, match="too short"):
                stream_period_us((us - 1) / 1e6, n, profile, target)
            for extra in (0, 1):
                assert stream_period_us((us + extra) / 1e6, n, profile, target) == us + extra


def test_step_period_keeps_the_margin_at_the_negotiated_baud():
    assert min_stream_period_us(1, "step", "MEGA2560") == 1090
    assert min_stream_period_us(1, "step", "MEGA2560", baud=1000000) == 570
    assert min_stream_period_us(1, "step", "UNO", baud=1000000) == 950


def test_inputs_above_a5_share_the_six_channels_of_the_frame():
    from pydaq.utils.arduino_protocol import encode_analog_map

    # Up to A5 the channel bit is the input, as every firmware expects
    assert channels_to_mask(["A0", "A5"]) == 0b100001
    assert encode_analog_map(["A0", "A5"]) is None
    # Above A5 the board reads the inputs into the first channels, in ascending order
    assert channels_to_mask(["A15", "A2"]) == 0b11
    assert encode_analog_map(["A15", "A2"]) == b"A:2,15\n"
    assert encode_start_stream(900, ["A7"]) == b"S:900,1\n"
    assert encode_poll(["A7"], {"D44": 255}) == b"P:1|44:255\n"


def test_outputs_reach_every_header_pin_of_the_mega():
    assert encode_actuate({"D44": 128, 53: 1}) == b"W:44:128,53:1\n"


class _Board:
    """Answers the session request like a firmware that reports its inputs and pins."""

    def __init__(self, reply):
        self.reply, self.sent = reply, []

    def write(self, data):
        self.sent.append(data)
        if data.startswith(b"T:"):
            self.session = data[2:-1].decode()

    def readline(self):
        return self.reply.format(self.session).encode() + b"\r\n"


def test_session_maps_inputs_above_a5_and_learns_the_board():
    from pydaq.utils.arduino_protocol import negotiate_timing

    board = _Board("PYDAQ3,{},MEGA2560,16,70")
    parser = negotiate_timing(board, ["A12", "A3"], pins=["D44"])
    assert (parser.board, parser.analog_inputs, parser.digital_pins) == ("MEGA2560", 16, 70)
    assert board.sent[-1] == b"A:3,12\n"
    assert parser.order == (3, 12) and parser.mask == 0b11


def test_session_without_extra_inputs_sends_no_map():
    from pydaq.utils.arduino_protocol import negotiate_timing

    board = _Board("PYDAQ3,{},UNO,6,20")
    negotiate_timing(board, ["A0", "A4"], pins=["D19"])
    assert not any(command.startswith(b"A:") for command in board.sent)


@pytest.mark.parametrize(
    "channels,pins,message",
    [
        (["A6"], [], "UNO has A0 to A5"),
        (["A0"], ["D20"], "UNO has D2 to D19"),
    ],
)
def test_session_refuses_inputs_and_pins_the_board_lacks(channels, pins, message):
    from pydaq.utils.arduino_protocol import negotiate_timing

    with pytest.raises(ValueError, match=message):
        negotiate_timing(_Board("PYDAQ3,{},UNO,6,20"), channels, pins=pins)


@pytest.mark.parametrize("channels,pins", [(["A6"], []), (["A0"], ["D14"])])
def test_older_firmware_asks_for_an_update_instead_of_reading_the_wrong_input(channels, pins):
    from pydaq.utils.arduino_protocol import negotiate_timing

    board = _Board("PYDAQ3,{},MEGA2560")
    with pytest.raises(ValueError, match="Upload the current firmware"):
        negotiate_timing(board, channels, pins=pins)
    parser = negotiate_timing(board, ["A5"], pins=["D13"])
    assert parser.analog_inputs is None


def test_one_command_drives_at_most_twelve_pins():
    assert encode_actuate({pin: 255 for pin in range(42, 54)}).count(b":") == 13
    with pytest.raises(ValueError, match="at most 12"):
        encode_actuate({pin: 255 for pin in range(41, 54)})


class _FlakyBoard(_Board):
    """A PYDAQ4 board whose USB link loses or mixes the first session reply."""

    pydaq4 = True

    def __init__(self, first):
        super().__init__("PYDAQ3,{},MEGA2560,16,70")
        self.first = first

    def readline(self):
        if self.first is not None:
            first, self.first = self.first, None
            return first.replace(b"{}", b"1234")
        return super().readline()


@pytest.mark.parametrize(
    "reply", [b"", b"PYDAQ3,", b"PYDAQ3,1234,MEGA2560,16,70\r\n", b"\xaaU\x13PYD\r\n"]
)
def test_a_lost_reply_from_current_firmware_points_to_the_link_not_the_firmware(reply, monkeypatch):
    from pydaq.utils.arduino_protocol import LinkError, negotiate_timing

    monkeypatch.setattr("pydaq.utils.arduino_blocks.calibrate_clock", lambda ser, session: 1.0)
    board = _FlakyBoard(reply)
    with pytest.raises(LinkError, match="USB cable") as raised:
        negotiate_timing(board, ["A0"])
    assert "Upload firmware" not in str(raised.value)
    # The failed attempt stays failed; the next session works without a new upload.
    assert negotiate_timing(board, ["A0"]).board == "MEGA2560"


def test_older_firmware_without_sessions_still_asks_for_an_upload():
    from pydaq.utils.arduino_protocol import LinkError, negotiate_timing

    board = _Board("")
    with pytest.raises(RuntimeError, match="Upload firmware") as raised:
        negotiate_timing(board, ["A0"])
    assert not isinstance(raised.value, LinkError)


@pytest.mark.parametrize("clock_error", [False, True])
def test_benchmark_reports_link_or_clock_errors_without_asking_for_firmware(
    monkeypatch, clock_error
):
    import threading

    from pydaq.utils import benchmark_boards
    from pydaq.utils.arduino_protocol import LinkError

    class Port:
        pydaq4 = True

        def write(self, data):
            pass

        def close(self):
            pass

    def lost(*args, **kwargs):
        if clock_error:
            raise RuntimeError("Unstable Arduino clock reference. Check the USB connection.")
        raise LinkError("No valid reply from the board. Check the USB cable and connection.")

    monkeypatch.setattr(benchmark_boards.serial, "Serial", lambda *a, **k: Port())
    monkeypatch.setattr(benchmark_boards, "verify_firmware_v2", lambda port: True)
    monkeypatch.setattr(benchmark_boards, "negotiate_timing", lost)
    message = "Unstable Arduino clock" if clock_error else "USB cable"
    with pytest.raises(benchmark_boards.BenchmarkError, match=message) as raised:
        benchmark_boards.benchmark_arduino("COM9", 1, threading.Event(), lambda _: None)
    assert not isinstance(raised.value, benchmark_boards.FirmwareRequired)


@pytest.mark.parametrize(
    "board,channel,pin",
    [
        ("UNO,6,20", "A0", "D14"),
        ("NANO,8,22", "A5", "D19"),
        ("LEONARDO,12,30", "A9", "D9"),
        ("LEONARDO,12,30", "A9", "D27"),
    ],
)
def test_session_rejects_input_and_output_on_same_pad(board, channel, pin):
    from pydaq.utils.arduino_protocol import negotiate_timing

    with pytest.raises(ValueError, match="same physical pin"):
        negotiate_timing(_Board("PYDAQ3,{}," + board), [channel], pins=[pin])


def test_output_pin_check_does_not_require_clock_calibration(monkeypatch):
    from pydaq.utils.arduino_protocol import negotiate_timing

    uno = _Board("PYDAQ3,{},UNO,6,20")
    uno.pydaq4 = True
    monkeypatch.setattr(
        "pydaq.utils.arduino_blocks.calibrate_clock",
        lambda *_: pytest.fail("Host-paced PWM does not use the board clock"),
    )
    negotiate_timing(uno, [0], pins=["D2", "D9"], output_only=True, pwm_pins=["D9"])


def test_session_checks_pwm_only_when_needed_on_known_boards():
    from pydaq.utils.arduino_protocol import negotiate_timing

    uno = _Board("PYDAQ3,{},UNO,6,20")
    negotiate_timing(uno, [0], pins=["D2"])
    negotiate_timing(uno, [0], pins=["D14"], output_only=True)
    negotiate_timing(_Board("PYDAQ3,{},MEGA2560,16,70"), [0], pins=["D2"], pwm=True)
    negotiate_timing(_Board("PYDAQ3,{},OTHER,6,20"), [0], pins=["D2"], pwm=True)
    with pytest.raises(ValueError, match="D2.*PWM"):
        negotiate_timing(uno, [0], pins=["D2"], pwm=True)


@pytest.mark.parametrize(
    "board, ai_last, digital_last, pwm",
    [
        ("UNO", "A5", "D13", ["D3", "D5", "D6", "D9", "D10", "D11"]),
        ("NANO", "A7", "D13", ["D3", "D5", "D6", "D9", "D10", "D11"]),
        ("NANO_OLD", "A7", "D13", ["D3", "D5", "D6", "D9", "D10", "D11"]),
        ("NANO_NEW", "A7", "D13", ["D3", "D5", "D6", "D9", "D10", "D11"]),
        ("MEGA2560", "A15", "D53", [f"D{i}" for i in (*range(2, 14), 44, 45, 46)]),
        ("MEGA1280", "A15", "D53", [f"D{i}" for i in (*range(2, 14), 44, 45, 46)]),
        ("LEONARDO", "A11", "D13", ["D3", "D5", "D6", "D9", "D10", "D11", "D13"]),
        (None, "A15", "D53", [f"D{i}" for i in (*range(2, 14), 44, 45, 46)]),
        ("UNKNOWN", "A15", "D53", [f"D{i}" for i in (*range(2, 14), 44, 45, 46)]),
    ],
)
def test_board_pins_matches_each_supported_arduino(board, ai_last, digital_last, pwm):
    from pydaq.utils.arduino_boards import board_pins

    ai, digital, pwm_pins = board_pins(board)
    assert ai[0] == "A0" and ai[-1] == ai_last
    assert digital[0] == "D2" and digital[-1] == digital_last
    assert pwm_pins == pwm
