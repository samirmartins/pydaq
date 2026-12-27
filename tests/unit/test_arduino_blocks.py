"""Independent wire vectors for the PYDAQ4 continuous stream."""

import struct
from binascii import crc_hqx

import pytest

from pydaq.utils.arduino_blocks import BlockParser


def block(seq=0, tick=0xFFFFFFF0, status=0, session=42):
    header = struct.pack("<IIIH4B", session, seq, tick, 40, 5, 2, status, 1)
    payload = header + struct.pack("<4H", 1023, 0, 100, 300)
    return b"\xd4\x4b" + payload + struct.pack(">H", crc_hqx(payload, 65535))


def test_split_and_join_across_rollover_in_requested_channel_order():
    p = BlockParser(42, [2, 0], 40)
    assert p.feed(block()[:7]) == []
    frames = p.feed(block()[7:] + block(2, 64))
    assert [f.seq for f in frames] == list(range(4))
    assert [f.times for f in frames] == [(20, 0), (60, 40), (100, 80), (140, 120)]
    assert frames[0].values == {0: 5.0, 2: 0.0}
    assert p.high_water == 1


@pytest.mark.parametrize(
    "bad",
    [
        block(3, 104),
        block(),
        block(2, 80),
        block(2, 64, 1),
        block(2, 64, session=41),
        block(2, 64)[:-1] + b"x",
    ],
)
def test_bad_block_never_creates_a_valid_nominal_timeline(bad):
    p = BlockParser(42, [0, 2], 40)
    p.feed(block())
    with pytest.raises(RuntimeError):
        p.feed(bad)
    assert p.rejected or p.overflow or p.checksum_errors or p.dropped_frames
    assert p.frames_received == 2


def test_windows_link_changes_preserve_commands_and_block_start(monkeypatch):
    from types import SimpleNamespace

    from serial.serialutil import SerialBase

    from pydaq.utils import arduino_protocol, arduino_schedule
    from pydaq.utils.arduino_blocks import begin_blocks, negotiate_link, stop_trial

    class Uno(SerialBase):
        pending = False

        def _reconfigure_port(self):
            self.pending = True

        def write(self, data):
            if self.pending:
                assert data.startswith(b"\n"), data
                self.pending = False
            self.last = data

        def reset_input_buffer(self):
            pass

    def confirm(port, session, challenge):
        assert port.last == arduino_schedule.packet("E", session, challenge)

    monkeypatch.setattr(arduino_protocol, "platform", "win32")
    monkeypatch.setattr(arduino_schedule, "confirm", confirm)
    port = Uno(baudrate=500000, timeout=1)
    port.is_open = True
    session = SimpleNamespace(session=42, board="UNO")
    baud = negotiate_link(port, session)
    assert baud == 2000000
    begin_blocks(port, session, [0], 1000, "precision", baud)
    assert port.last.startswith(b"!F")
    stop_trial(port)
    assert port.baudrate == 500000 and not port.pending


def test_speed_falls_back_and_checks_echo_crc(monkeypatch):
    from types import SimpleNamespace

    from pydaq.utils.arduino_blocks import negotiate_link

    calls = []

    def write(command):
        calls.append((port.baudrate, command[:2]))

    def read(size):
        if port.baudrate == 2000000:
            return bytes(size)
        body = struct.pack(
            "<IIIB", 42, len([b for b, c in calls if c == b"!E" and b == 1000000]), 0, 0
        )
        return b"\xa5Z" + body + struct.pack(">H", crc_hqx(body, 65535))

    port = SimpleNamespace(
        baudrate=500000,
        timeout=0.05,
        write=write,
        read=read,
        reset_input_buffer=lambda: None,
        flush=lambda: None,
    )
    monkeypatch.setattr("time.sleep", lambda _: None)
    p = SimpleNamespace(session=42, board="MEGA2560")
    assert negotiate_link(port, p) == 1000000
    assert port.baudrate == 1000000 and port.timeout == 0.05
    assert calls.count((500000, b"!U")) == 2
    p.board = "LEONARDO"
    assert negotiate_link(port, p) is None


@pytest.mark.parametrize("tick_us, baud", [(1.0124, 1000000), (0.9876, 1000000), (1.002, 2000000)])
def test_off_nominal_board_clock_keeps_the_link_at_1_mbaud(monkeypatch, tick_us, baud):
    """A board clock 1.24 % slow passed every echo at 2 Mbaud but corrupted long streams with outputs."""
    from types import SimpleNamespace

    from pydaq.utils.arduino_blocks import negotiate_link

    calls = []

    def write(command):
        calls.append((port.baudrate, command[:2]))

    def read(size):
        body = struct.pack(
            "<IIIB", 42, len([b for b, c in calls if c == b"!E" and b == port.baudrate]), 0, 0
        )
        return b"\xa5Z" + body + struct.pack(">H", crc_hqx(body, 65535))

    port = SimpleNamespace(
        baudrate=500000,
        timeout=0.05,
        write=write,
        read=read,
        tick_us=tick_us,
        reset_input_buffer=lambda: None,
        flush=lambda: None,
    )
    monkeypatch.setattr("time.sleep", lambda _: None)
    assert negotiate_link(port, SimpleNamespace(session=42, board="MEGA2560")) == baud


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

    assert qualify(lambda t, full: t >= (124 if full else 123), 111, 500) == (124, 137)
    assert qualify(lambda *_: None, 20, 50) == (None, None)
    assert qualify(lambda *_: False, 20, 50) == (None, None)


@pytest.mark.parametrize(
    "peak, failed_margins, safe",
    [
        (127, {140}, 153),  # Mega precision: 127 passed three times, 140 failed by CRC
        (63, {70}, 77),  # Uno performance: 63 passed three times, 70 failed to negotiate
        (63, {70, 77, 91, 119, 175}, None),
    ],
)
def test_acquisition_keeps_a_confirmed_peak_when_its_margin_fails(peak, failed_margins, safe):
    from pydaq.utils.arduino_benchmark import qualify

    seen = []

    def trial(slot, full):
        seen.append((slot, full))
        return slot >= peak and not (full and slot in failed_margins)

    assert qualify(trial, 17, 500) == (peak, safe)
    assert seen.count((peak, True)) == 3


def test_control_refines_between_failed_confirmation_and_a_slower_success():
    from pydaq.utils.arduino_benchmark import qualify

    seen = []

    def trial(ticks, full):
        seen.append((ticks, full))
        # The Mega probe passed at 3.848 ms but longer trials needed more time.
        return ticks >= (1175 if full else 962)

    peak, safe = qualify(trial, 25, 1250, control_margin=lambda: 100)
    assert 1175 <= peak <= 1187
    assert safe > peak
    assert seen.count((peak, True)) >= 3 and seen.count((safe, True)) >= 3


def test_feedback_margin_tracks_latency_and_retests_after_a_missed_deadline(monkeypatch):
    import threading

    import numpy as np

    from pydaq.utils import arduino_benchmark, benchmark_boards
    from pydaq.utils.benchmark import ControlResult, RoundTrip

    def measured(port, channels, pin, ts, duration, stop, metrics):
        if ts < 0.004 or (duration == 1.0 and 0.004 < ts < 0.0045):
            raise RuntimeError("Arduino deadline missed")
        metrics.update(latency_spread_us=port, action_us=3100.0)
        return "scheduled", np.arange(20) * ts

    monkeypatch.setattr(benchmark_boards, "_scheduled_trial", measured)
    monkeypatch.setattr(arduino_benchmark, "stop_trial", lambda port: None)
    base = ControlResult(RoundTrip(0.003, 0.0035, 0.004, 20), ())

    def run(spread):
        result = arduino_benchmark.feedback(
            spread, [0], 9, base, threading.Event(), lambda _: None, 1.0
        )
        assert result.ts == 0.004
        assert all(c.ok and c.ts == result.recommended_s for c in result.checks[-3:])
        return result.recommended_s

    assert 0.0045 <= run(250) < run(1000) < 0.008


def test_calibration_expires_for_another_board_transport_or_load(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from pydaq.utils import arduino_calibration as cal

    monkeypatch.setattr(cal, "directory", lambda: tmp_path)
    device = SimpleNamespace(device="COM4", serial_number="123", vid=123, pid=5, location="a")
    monkeypatch.setattr("serial.tools.list_ports.comports", lambda: [device])
    config = dict(
        port="COM4",
        board="UNO",
        firmware="4.1",
        inputs=[0],
        outputs=[],
        baud=2000000,
        profile="precision",
        load="acquisition",
    )
    cal.save(config, 125, 140)
    assert cal.read(config)["recommended_us"] == 140
    for k, value in dict(
        board="MEGA2560",
        firmware="4.2",
        inputs=[1],
        outputs=[9],
        baud=500000,
        profile="performance",
        load="filters",
    ).items():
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
    # The displayed recommendation is rounded in host units. Quantize only once.
    assert scan_period(97, 2, 1.01237, "performance") == 96
    assert scan_period(41.5, 1, 1.01237, "performance") == 41
    with pytest.raises(ValueError, match="precision"):
        scan_period(20, 1, 1.01237, "precision")
    with pytest.raises(ValueError, match="multiple"):
        scan_period(103, 6)
    with pytest.raises(ValueError, match="spacing"):
        begin_blocks(None, session, [0], 20, "precision", 2000000)
    with pytest.raises(ValueError, match="serial rate"):
        begin_blocks(None, session, [0], 20, "performance", 1000000)


def test_calibration_survives_a_coarse_windows_monotonic_clock(monkeypatch):
    from types import SimpleNamespace

    from pydaq.utils import arduino_blocks, arduino_schedule

    # The board and USB delay are stable, but GetTickCount64 advances in 15.625 ms steps.
    def timestamps():
        for i in range(40):
            yield i * 23_000_000
            yield i * 23_000_000 + 3_000_000

    coarse, precise = timestamps(), timestamps()
    clock = SimpleNamespace(
        monotonic_ns=lambda: next(coarse) // 15_625_000 * 15_625_000,
        perf_counter_ns=lambda: next(precise),
        sleep=lambda _: None,
    )
    monkeypatch.setattr(arduino_blocks, "time", clock)
    monkeypatch.setattr(arduino_schedule, "confirm", lambda port, session, i: i * 23000)
    port = SimpleNamespace(write=lambda _: None)
    assert arduino_blocks.calibrate_clock(port, 42) == pytest.approx(1.0)


def test_clock_fit_excludes_slow_usb_replies_and_unwraps_micros():
    from pydaq.utils.arduino_blocks import clock_scale

    observations = []
    for i in range(50):
        tick = i * 20000
        sent = 50000 + tick * 1.01238
        observations.append(
            (sent, (0xFFFFFFF0 + tick) & 0xFFFFFFFF, sent + (30000 if i > 45 else 3000))
        )
    assert clock_scale(observations) == pytest.approx(1.01238)


def test_host_rate_excludes_first_usb_latency_but_rejects_growing_lag(monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from pydaq.utils import arduino_benchmark as bench

    parser = SimpleNamespace(
        period=500,
        scans=20,
        frames_received=0,
        board="MEGA2560",
        high_water=1,
        tick_us=1.01238,
        anchors=[],
    )
    for multiplier in (1.0, 1.04):
        wall = [0.0]

        def stream(*_, _wall=wall, _multiplier=multiplier):
            parser.anchors = []
            _wall[0] += 0.008
            for i in range(40):
                _wall[0] += 0.010 * _multiplier * parser.tick_us
                parser.frames_received = (i + 1) * 20
                parser.anchors.append((i * 20, i * 10000, 1))
                yield i * 20, None

        monkeypatch.setattr(bench, "read_blocks", stream)
        monkeypatch.setattr(
            bench, "time", SimpleNamespace(perf_counter=lambda _wall=wall: _wall[0])
        )
        result = bench.measure(None, parser, 0.15, Event())
        assert result.ok == (multiplier == 1)
        assert result.measured_hz == pytest.approx(2000 / parser.tick_us)


@pytest.mark.parametrize(
    "board,pin", [("UNO", 9), ("NANO", 10), ("LEONARDO", 9), ("MEGA2560", 11), ("MEGA1280", 12)]
)
def test_timer_conflict_preserves_pwm_and_suggests_free_pin(board, pin):
    from types import SimpleNamespace

    from pydaq.utils.arduino_blocks import excited_blocks
    from pydaq.utils.arduino_protocol import MeasurementParser
    from pydaq.utils.streaming import BoardTime

    port = SimpleNamespace(
        pydaq4=True, timeout=0.1, write=lambda _: None, readline=lambda: b"PYDAQ4-X1"
    )
    session = MeasurementParser(1, [0])
    session.board, session.baud = board, 500000
    clock = BoardTime(session, ["A0"], 0.0002, 200)
    assert excited_blocks(port, clock, [pin], "precision", pwm=True) is None
    assert clock.parser is session and "D3" in clock.pwm_hint
    assert excited_blocks(port, clock, [pin], "precision", pwm=False)
    assert clock.summary()["output_source"] == "Firmware write after last ADC channel"


def test_board_cache_reuses_calibration_and_verified_link_for_unique_serial(monkeypatch):
    from types import SimpleNamespace

    import serial.tools.list_ports

    from pydaq.utils import arduino_blocks, arduino_protocol, arduino_schedule

    arduino_blocks.clear_board_cache()
    device = SimpleNamespace(
        device="COM7", serial_number="UNO-ABC123", vid=0x2341, pid=0x0043, location="1-2"
    )
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: [device])

    echoes = 0

    def fake_confirm(port, session, i):
        nonlocal echoes
        echoes += 1
        return i * 20000

    tick_counter = [0]

    def fake_perf_ns():
        tick_counter[0] += 10_000_000
        return tick_counter[0]

    monkeypatch.setattr(
        arduino_blocks, "time", SimpleNamespace(perf_counter_ns=fake_perf_ns, sleep=lambda _: None)
    )
    monkeypatch.setattr(arduino_schedule, "confirm", fake_confirm)

    port1 = SimpleNamespace(port="COM7", pydaq_version="PYDAQ4.1", write=lambda _: None)
    first_tick = arduino_blocks.calibrate_clock(port1, 1)
    assert echoes == 40

    port2 = SimpleNamespace(port="COM7", pydaq_version="PYDAQ4.1", write=lambda _: None)
    second_tick = arduino_blocks.calibrate_clock(port2, 2)
    assert second_tick == first_tick
    assert echoes == 40

    trials = 0

    def fake_begin(port, session, channels, period, profile, baud):
        nonlocal trials
        trials += 1
        return SimpleNamespace(frames_received=8192)

    monkeypatch.setattr(
        arduino_protocol,
        "negotiate_timing",
        lambda port, ch: SimpleNamespace(session=3, board="UNO"),
    )
    monkeypatch.setattr(
        arduino_blocks, "negotiate_link", lambda port, session, ceiling=2000000: 1000000
    )
    monkeypatch.setattr(arduino_blocks, "begin_blocks", fake_begin)
    monkeypatch.setattr(arduino_blocks, "read_blocks", lambda port, parser, stopped: [(0, None)])
    monkeypatch.setattr(arduino_blocks, "stop_trial", lambda port: None)

    assert arduino_blocks.verify_stream_link(port1, 0, lambda: False, 1000000) == []
    assert trials == 1
    assert arduino_blocks.verify_stream_link(port2, 0, lambda: False, 1000000) == []
    assert trials == 1

    arduino_blocks.clear_board_cache("COM7")
    port3 = SimpleNamespace(port="COM7", pydaq_version="PYDAQ4.1", write=lambda _: None)
    arduino_blocks.calibrate_clock(port3, 4)
    assert echoes == 80
    arduino_blocks.clear_board_cache()


def test_board_cache_skips_boards_without_unique_serial_number(monkeypatch):
    from types import SimpleNamespace

    import serial.tools.list_ports

    from pydaq.utils import arduino_blocks, arduino_schedule

    arduino_blocks.clear_board_cache()
    clone = SimpleNamespace(
        device="COM8", serial_number=None, vid=0x1A86, pid=0x7523, location="1-3"
    )
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: [clone])

    echoes = 0

    def fake_confirm(port, session, i):
        nonlocal echoes
        echoes += 1
        return i * 20000

    tick_counter = [0]

    def fake_perf_ns():
        tick_counter[0] += 10_000_000
        return tick_counter[0]

    monkeypatch.setattr(
        arduino_blocks, "time", SimpleNamespace(perf_counter_ns=fake_perf_ns, sleep=lambda _: None)
    )
    monkeypatch.setattr(arduino_schedule, "confirm", fake_confirm)

    arduino_blocks.calibrate_clock(
        SimpleNamespace(port="COM8", pydaq_version="PYDAQ4.1", write=lambda _: None), 1
    )
    arduino_blocks.calibrate_clock(
        SimpleNamespace(port="COM8", pydaq_version="PYDAQ4.1", write=lambda _: None), 2
    )
    assert echoes == 80
