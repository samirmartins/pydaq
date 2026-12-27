"""Failures at clock and output boundaries must not produce plausible sample times."""

import struct
from binascii import crc_hqx
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from pydaq.utils import (
    arduino_blocks as blocks,
)
from pydaq.utils import (
    arduino_protocol as protocol,
)
from pydaq.utils import (
    arduino_schedule as schedule,
)
from pydaq.utils import nidaq_engine as engine
from pydaq.utils.nidaq_timing import NITiming


def test_partial_block_waits_but_invalid_block_is_rejected():
    header = struct.pack("<IIIH4B", 42, 0, 100, 40, 5, 2, 0, 0)
    payload = header + struct.pack("<4H", 1024, 0, 100, 300)
    wire = b"\xd4\x4b" + payload + struct.pack(">H", crc_hqx(payload, 65535))
    parser = blocks.BlockParser(42, [0, 2], 40)
    assert not parser.feed(wire[:-1])
    with pytest.raises(RuntimeError, match="ADC code"):
        parser.feed(wire[-1:])
    for packet, reason in [
        (b"!" + wire[1:], "synchronization"),
        (wire[:17] + b"\x00" + wire[18:], "length"),
    ]:
        parser = blocks.BlockParser(42, [0, 2], 40)
        with pytest.raises(RuntimeError, match=reason):
            parser.feed(packet)
        assert parser.frames_received == 0


def test_adc_timing_constraints_and_unreliable_clock_calibration():
    with pytest.raises(ValueError, match="integral"):
        blocks.BlockParser(42, [0, 1], 101)
    with pytest.raises(ValueError, match="profile"):
        blocks.adc_scan_floor("unknown", 1)
    with pytest.raises(ValueError, match="short"):
        blocks.profiled_stream_command(
            SimpleNamespace(pydaq4=True), SimpleNamespace(period=5, tick_us=1), [0], "precision"
        )
    with pytest.raises(ValueError, match="channels"):
        protocol.min_stream_period_us(7)
    with pytest.raises(ValueError, match="timer range"):
        protocol.stream_period_us(1200, 1)
    with pytest.raises(RuntimeError, match="Insufficient"):
        blocks.clock_scale([(0, 3, 6), (10, 12, 16)])
    with pytest.raises(RuntimeError, match="Unstable"):
        blocks.clock_scale([(2 * t, t, 2 * t + 100) for t in range(0, 500000, 50000)])


def test_reject_wrong_mask_simultaneous_conversions_and_backwards_ticks():
    def frame(seq, tick, mask=0x85, offset=20):
        data = struct.pack("<BHIIIBIHHH", mask, seq, 23, tick, 0, 0, 0, offset, 100, 90)
        return b"\xaa\x55" + data + struct.pack(">H", crc_hqx(data, 65535))

    parser = protocol.MeasurementParser(23, [0, 2])
    assert parser.feed(frame(0, 100, mask=0x83) + frame(0, 100, offset=0)) == []
    assert parser.rejected == 2
    assert len(parser.feed(frame(0, 100))) == 1
    with pytest.raises(RuntimeError, match="Ambiguous"):
        parser.feed(frame(1, 99))


def test_confirmation_must_match_the_session_and_sample():
    data = struct.pack("<IIIB", 77, 3, 400, 0)
    reply = b"\xa5Z" + data + struct.pack(">H", crc_hqx(data, 65535))
    port = Mock()
    port.read.side_effect = [reply[:12], reply, reply]
    with pytest.raises(TimeoutError):
        schedule.confirm(port, 77, 3)
    with pytest.raises(RuntimeError, match="Stale"):
        schedule.confirm(port, 77, 4)
    assert schedule.confirm(port, 77, 3) == 400
    changes = protocol.OutputSchedule([(10, {3: 1})])
    with pytest.raises(ValueError, match="increasing"):
        changes.append(10, {3: 0})
    with pytest.raises(RuntimeError, match="control output"):
        schedule._outputs("3:256")


def test_scheduled_waveform_handles_cancel_and_nonadvancing_clock(monkeypatch):
    port = SimpleNamespace(write=Mock(), timeout=0.1)
    buffer = Mock()
    data = np.array([0.0, 5.0])
    with pytest.raises(ValueError, match="distinct"):
        schedule.generate(port, ["D3", "D3"], data, 0.01, buffer, None)
    with pytest.raises(ValueError, match="length"):
        schedule.generate(port, ["D3"], data[:0], 0.01, buffer, None)
    assert not port.write.called
    parser = SimpleNamespace(session=1, tick_us=1)
    monkeypatch.setattr(schedule, "negotiate_timing", lambda *a: parser)
    assert not schedule.generate(port, ["D3"], data, 0.01, buffer, lambda: True)
    port.write.assert_called_with(b"0\n")
    monkeypatch.setattr(schedule, "confirm", lambda *a, **kw: 100)
    with pytest.raises(RuntimeError, match="output clock"):
        schedule.generate(port, ["D3"], data, 0.01, buffer, lambda: False)
    buffer.append_sample.assert_called_once()


@pytest.mark.parametrize("cancel", [True, False])
def test_stale_or_cancelled_feedback_disarms_the_scheduler(cancel, monkeypatch):
    parser = protocol.MeasurementParser(123, [0])
    clock = SimpleNamespace(
        parser=parser,
        active=True,
        requested=0.1,
        stopped=lambda: cancel,
        confirmed=True,
        complete=True,
    )
    port = SimpleNamespace(write=Mock())
    monkeypatch.setattr(schedule, "_read", lambda *a: None if cancel else b"")
    with pytest.raises(InterruptedError if cancel else RuntimeError):
        schedule.receive(port, clock, b"P:1\n")
    assert not clock.active
    if not cancel:
        assert not clock.confirmed and not clock.complete and parser.timeouts == 1


def test_ni_invalid_clock_position_and_partial_write_do_not_start_output(nidaq, monkeypatch):
    timing = NITiming("Dev1", 0.01, ["ai0", "ai1"])
    ai = SimpleNamespace(
        timing=SimpleNamespace(samp_clk_rate=np.nan), in_stream=SimpleNamespace(curr_read_pos=1)
    )
    with pytest.raises(ValueError, match="rate"):
        timing.start_clock(ai)
    ai.timing.samp_clk_rate = 100
    monkeypatch.setattr(
        "nidaqmx.system.Device",
        lambda name: SimpleNamespace(ai_simultaneous_sampling_supported=False),
    )
    with pytest.warns(UserWarning, match="conversion"):
        timing.start_clock(ai)
    assert timing.channel_interval_s is None
    with pytest.raises(ValueError, match="Empty"):
        timing.scans(ai, 0)
    assert timing.scans(ai, 1)[0] == 0.0
    with pytest.raises(ValueError, match="backwards"):
        timing.scans(ai, 1)
    ao = Mock()
    ao.write.return_value = 1
    with pytest.raises(ValueError, match="Incomplete"):
        timing.start_pair(ai, ao, np.zeros(4))
    ao.start.assert_not_called()


def test_ni_reader_fallback_and_one_scan_shape(monkeypatch):
    task = Mock()
    task.read.return_value = [1.0, 2.0]
    np.testing.assert_array_equal(engine.read_ai_chunk(task, 1, 2), [[1.0], [2.0]])
    task.timing.cfg_samp_clk_timing.side_effect = engine.DaqError("unsupported", -1)
    assert not engine.configure_ai_continuous(task, 100.0)
    monkeypatch.setattr(engine, "AcquisitionType", None)
    assert not engine.configure_ai_continuous(task, 100.0)
    task.timing.cfg_samp_clk_timing.assert_called_once()
