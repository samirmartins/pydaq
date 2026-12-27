"""Explicit opt-in. Uno with A0 at 5 V, all other pins unloaded."""

import binascii
import json
import os
import struct
import time

import numpy as np
import pytest
import serial

pytestmark = pytest.mark.hardware


@pytest.fixture
def uno():
    port = os.getenv("PYDAQ_UNLOADED_UNO")
    if not port:
        pytest.skip("Set PYDAQ_UNLOADED_UNO only for the specified wiring")
    with serial.Serial(port, 500000, timeout=1) as board:
        time.sleep(2)
        try:
            board.write(b"0\nT:123\n")
            assert board.readline().strip().startswith(b"PYDAQ3,123,UNO")
            yield board
        finally:
            board.write(b"0\n")


def test_wire_layout(uno):
    uno.write(b"Q:0,9:127,10:127\nS:5000,5\n")
    for i in range(2):
        raw = uno.read(30)
        assert raw[:2] == b"\xaa\x55"
        assert int.from_bytes(raw[-2:], "big") == binascii.crc_hqx(raw[2:-2], 65535)
        mask, seq, session, tick, event, flags, stamp, offset, a0, _ = struct.unpack(
            "<BHIIIBIHHH", raw[2:-2]
        )
        assert (mask, seq, session, event, flags) == (133, i, 123, 0, i)
        assert 0 < offset < 5000 and a0 >= 1000
        if i:
            assert 0 < (tick - stamp) % 2**32 < 5000


@pytest.fixture
def port():
    name = os.getenv("PYDAQ_UNLOADED_UNO")
    if not name:
        pytest.skip("Requires Uno with A0 at 5 V and all other pins unloaded")
    return name


def decode(wire, channels):
    """Independent decoder for the captured bytes, with no production parser."""
    width = 22 + 4 * len(channels)
    wire = wire[wire.index(b"\xaa\x55") :]
    result = []
    while wire:
        if wire.startswith(b"PYDAQ3,"):
            line, _, wire = wire.partition(b"\n")
            nonce = int(line.split(b",")[1])
            # Clock calibration echoes precede the first scan of a session.
            if b"\xaa\x55" not in wire:
                break
            wire = wire[wire.index(b"\xaa\x55") :]
        record, wire = wire[:width], wire[width:]
        assert record[:2] == b"\xaa\x55"
        assert binascii.crc_hqx(record[2:-2], 65535) == int.from_bytes(record[-2:], "big")
        mask, seq, session, tick, event, flags, stamp = struct.unpack_from("<BHIIIBI", record, 2)
        assert mask == 128 + sum(1 << c for c in channels)
        assert seq == len(result) % 65536 and not flags & 2
        if not result:
            origin, nonce = tick, session
        assert nonce == session
        offsets = [0, *struct.unpack_from(f"<{len(channels) - 1}H", record, 22)]
        first = (tick - origin) % 2**32
        if wire.startswith(b"\xa5Z"):
            ack, wire = wire[:17], wire[17:]
            assert binascii.crc_hqx(ack[2:-2], 65535) == int.from_bytes(ack[-2:], "big")
            key, index, stamp, status = struct.unpack("<IIIB", ack[2:-2])
            assert (key, index, status) == (session, len(result), 0)
            flags |= 1
        result.append(
            (
                [first + offsets[sorted(channels).index(ch)] for ch in channels],
                (stamp - origin) % 2**32 if flags & 1 else None,
            )
        )
    return result


def decode_blocks(wire, channels):
    """Independent decoder for the PYDAQ4 acquisition session, the last one captured."""
    head = wire.rindex(b"PYDAQ3,")
    nonce = int(wire[head:].split(b",")[1])
    wire = wire[wire.index(b"\xd4\x4b", head) :]
    order = sorted(channels)
    ticks = {ch: [] for ch in channels}
    scans = 0
    # The last block can be cut by the stop command.
    while wire.startswith(b"\xd4\x4b") and len(wire) >= 22:
        session, first, tick, period, mask, count, status, _ = struct.unpack_from(
            "<IIIH4B", wire, 2
        )
        size = 22 + 2 * count * len(order)
        if len(wire) < size:
            break
        assert binascii.crc_hqx(wire[2 : size - 2], 65535) == int.from_bytes(
            wire[size - 2 : size], "big"
        )
        assert (session, mask, status, first) == (nonce, sum(1 << c for c in channels), 0, scans)
        if not scans:
            origin = tick
        # Each block anchors the ADC timer to micros(), which has 4 µs resolution.
        assert abs((tick - origin) % 2**32 - first * period) <= 4
        for scan in range(first, first + count):
            for ch in channels:
                ticks[ch].append(scan * period + order.index(ch) * period // len(order))
        scans += count
        wire = wire[size:]
    return np.array([ticks[ch] for ch in channels]).T


def tick_us(path, phase=None):
    """The calibrated board tick saved with the run, in host microseconds."""
    record = json.loads((path / "timing.json").read_text())
    return (record[phase] if phase else record)["tick_us"]


@pytest.mark.parametrize("kind", ["raw", "fir", "iir", "step", "model", "lqr"])
def test_every_saved_tick(port, tmp_path, monkeypatch, kind):
    import numpy as np

    from pydaq.data_acquisition import DataAcquisition
    from pydaq.lqr_control import LQRControl
    from pydaq.open_loop_experiment import OpenLoopExperiment
    from pydaq.system_identification import SystemIdentification

    wire = bytearray()
    read = serial.Serial.read

    def capture(self, *args, **kwargs):
        data = read(self, *args, **kwargs)
        wire.extend(data)
        return data

    monkeypatch.setattr(serial.Serial, "read", capture)
    options = dict(com=port, ts=0.01, session_duration=1, save=True, plot_mode="no")
    channels = [0] if kind == "model" else [2, 0]
    ai = [f"A{i}" for i in channels]
    if kind == "step":
        obj = OpenLoopExperiment(
            ai_channels=ai, ao_channels=["D9", "D10"], step_time=0.5, **options
        )
        run = obj.open_loop_experiment_arduino
    elif kind == "model":
        obj = SystemIdentification(
            ai_channels=ai, ao_channels=["D9"], degree=1, var_tb=5, **options
        )
        # A constant rail is not a plant for identification.
        monkeypatch.setattr(obj, "_try_identify", lambda *args: None)
        run = obj.system_identification_arduino
    elif kind == "lqr":
        obj = LQRControl(**options)
        obj.channels, obj.ao_channels = ai, ["D9", "D10"]
        obj.A, obj.B = 0.9 * np.eye(2), 0.5 * np.eye(2)
        obj.Q, obj.R = np.eye(2), np.eye(2)
        obj.use_reference = False
        run = obj.lqr_control_arduino
    else:
        obj = DataAcquisition(channels=ai, **options)
        coefficients = {"raw": None, "fir": [0.5, 0.5], "iir": ([0.2], [1.0, -0.8])}

        def run():
            return obj.data_acquisition_arduino(coefficients[kind])

    obj.path = str(tmp_path)
    run()
    (tmp_path / "wire.bin").write_bytes(wire)
    scale = tick_us(obj.saved_path) / 1e6
    if kind in ("raw", "fir", "iir"):
        saved = np.loadtxt(obj.saved_path / "time.dat", ndmin=2)
        decoded = decode_blocks(wire, channels)
        from pydaq.utils.timing import sample_count

        # The calibrated scan period decides whether the 1 s endpoint is reached.
        period = (decoded[1] - decoded[0])[0] * scale
        assert len(saved) == sample_count(1, period) <= len(decoded)
        np.testing.assert_allclose(saved, decoded[: len(saved)] * scale, rtol=0, atol=1e-12)
        if kind != "raw":
            assert np.loadtxt(obj.saved_path / "data_filtered.dat").shape == saved.shape
        return
    decoded = decode(wire, channels)
    assert len(decoded) == 101
    if kind == "step":
        assert not (obj.saved_path / "input_time.dat").exists()
        events = list(dict.fromkeys(stamp for _, stamp in decoded if stamp is not None))
        metadata = json.loads((obj.saved_path / "timing.json").read_text())
        np.testing.assert_allclose(
            [stamp for _, stamp in metadata["output_events_us"]],
            np.asarray(events) * scale * 1e6,
            rtol=0,
            atol=1e-9,
        )
        decoded = decoded[1:]
    elif kind == "model":
        decoded = decoded[1:]
        np.testing.assert_allclose(
            np.loadtxt(obj.saved_path / "input_time.dat"),
            np.array([d[1] for d in decoded]) * scale,
            rtol=0,
            atol=1e-12,
        )
    expected = np.array([d[0] for d in decoded]) * scale
    if kind == "lqr":
        np.testing.assert_allclose(
            np.loadtxt(obj.saved_path / "states_time.dat"), expected, rtol=0, atol=1e-12
        )
        np.testing.assert_allclose(
            np.loadtxt(obj.saved_path / "control_time.dat"),
            [d[1] * scale for d in decoded],
            rtol=0,
            atol=1e-12,
        )
        expected = expected.min(axis=1, keepdims=True)
    np.testing.assert_allclose(
        np.loadtxt(obj.saved_path / "time.dat", ndmin=2), expected, rtol=0, atol=1e-12
    )


@pytest.mark.parametrize("observe", [False, True])
def test_pid_real_pauses(port, tmp_path, qtbot, monkeypatch, observe):
    import numpy as np

    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    wire = bytearray()
    if observe:
        read = serial.Serial.read

        def capture(self, *args, **kwargs):
            data = read(self, *args, **kwargs)
            wire.extend(data)
            return data

        monkeypatch.setattr(serial.Serial, "read", capture)
    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.check_board("arduino", port, ["D9"], ["A0"], None, False)
    dialog.set_parameters(1, 0, 0, 0, "1", "s+1", 2.0, "V", "", "", 0.01, str(tmp_path), True)
    try:
        for _ in range(20):
            previous = dialog.buffer.count
            qtbot.waitUntil(lambda prev=previous: dialog.buffer.count > prev)
            dialog.stopstart()
            dialog.control_thread.join(1)
            qtbot.wait(40)
            dialog.stopstart()
        qtbot.wait(50)
    finally:
        dialog.go_back()
    times = np.loadtxt(dialog.saved_path / "time.dat")
    assert np.all(np.diff(times) > 0) and sum(np.diff(times) >= 0.035) >= 20
    if observe:
        (tmp_path / "wire.bin").write_bytes(wire)
        scale = tick_us(dialog.saved_path) / 1e6
        np.testing.assert_allclose(
            times, [d[0][0] * scale for d in decode(wire, [0])], rtol=0, atol=1e-12
        )


def test_data_driven_phase_clocks(port, tmp_path, qtbot, monkeypatch):
    """Exercise both phases without designing a controller from a constant rail."""
    import numpy as np

    from pydaq.guis.data_driven_control_window_dialog import (
        Data_Driven_Control_Window_Dialog,
        ExperimentWorker,
    )

    cfg = dict(
        simulate=False,
        port=port,
        baud=500000,
        ai_index=0,
        pwm_pin=9,
        adc_min=0,
        adc_max=5,
        safe=0,
        u_min=0,
        u_max=5,
        Ts=0.025,
        cycles=20,
        prbs_bits=6,
        prbs_seed=3,
        var_tb=3,
        v_max=5,
        v_min=0,
        setpoint=2,
        control_time=0.5,
    )
    worker = ExperimentWorker(cfg)
    wire = bytearray()
    read = serial.Serial.read

    def capture(self, *args, **kwargs):
        data = read(self, *args, **kwargs)
        wire.extend(data)
        return data

    monkeypatch.setattr(serial.Serial, "read", capture)
    expected = {}
    try:
        worker._open()
        worker._collect()
        expected["collection"] = decode(wire, [0])[: cfg["cycles"]]
        wire.clear()
        from types import SimpleNamespace

        worker._control(SimpleNamespace(update=lambda error: 0.0))
        expected["control"] = decode(wire, [0])
    finally:
        if worker.ser:
            worker._send_only(0)
            worker.ser.close()
    window = Data_Driven_Control_Window_Dialog()
    qtbot.addWidget(window)
    window.last_result = dict(ok=True, clocks=worker.clocks, data=worker.data())
    folder = window.save_data(tmp_path)
    measurement_files = {"collection": "prbs.dat", "control": "time.dat"}
    for phase, frames in expected.items():
        scale = tick_us(folder, phase) / 1e6
        np.testing.assert_allclose(
            np.loadtxt(folder / measurement_files[phase], usecols=0),
            [d[0][0] * scale for d in frames],
            rtol=0,
            atol=1e-12,
        )
    reads = np.asarray(worker.data()["collection_time"])
    indices, writes_us = np.asarray(worker.clocks["collection"].events).T
    np.testing.assert_array_equal(indices, np.arange(len(reads)))
    assert np.all(np.asarray(writes_us) / 1e6 >= reads)
    assert np.all(np.asarray(writes_us[:-1]) / 1e6 < reads[1:])


@pytest.mark.timeout(4500)
def test_extended_session(uno):
    """Leave long runs explicitly opt-in even on the unloaded bench."""
    if not os.getenv("PYDAQ_LONG_TIMING"):
        pytest.skip("Set PYDAQ_LONG_TIMING for a 73-minute rollover test")
    from pydaq.utils.arduino_protocol import MeasurementParser

    parser = MeasurementParser(123, [0])
    uno.write(b"S:5000,1\n")
    first = time.monotonic()
    while parser.elapsed < 4380_000_000:
        assert parser.feed(uno.read(100 * parser.size))
    assert abs((time.monotonic() - first) / (parser.elapsed / 1e6) - 1) < 0.01
    assert not (parser.dropped_frames or parser.rejected or parser.checksum_errors)
    assert parser.last_seq > 65535


def test_queue_overflow_is_reported_and_stop_clears_it(uno):
    for _ in range(129):
        uno.write(b"Q:50,9:0\n")
        time.sleep(0.002)
    uno.write(b"S:10000,1\n")
    frame = uno.read(26)
    assert binascii.crc_hqx(frame[2:-2], 65535) == int.from_bytes(frame[-2:], "big")
    assert frame[2] & 64 and frame[17] & 2
    uno.write(b"0\n")
    time.sleep(0.1)
    uno.reset_input_buffer()
    uno.write(b"T:124\n")
    assert uno.readline().strip().startswith(b"PYDAQ3,124,UNO")
    uno.write(b"P:1,42\n")
    mask, request, session, _, _, flags, _ = struct.unpack_from("<BHIIIBI", uno.read(26), 2)
    assert (mask, request, session, flags) == (129, 42, 124, 0)


@pytest.mark.parametrize("rising", [True, False])
def test_separate_step_loopback(rising, tmp_path):
    """Only with A0 disconnected from the rail and D9 wired directly to A0."""
    port = os.getenv("PYDAQ_D9_A0_LOOPBACK")
    if not port or os.getenv("PYDAQ_UNLOADED_UNO"):
        pytest.skip("Requires a separate D9-to-A0 wire with the 5 V connection removed")
    import numpy as np

    from pydaq.open_loop_experiment import OpenLoopExperiment

    low, high = (0, 5) if rising else (5, 0)
    obj = OpenLoopExperiment(
        com=port,
        ai_channels=["A0"],
        ao_channels=["D9"],
        step_min=low,
        step_max=high,
        ts=0.01,
        step_time=0.5,
        session_duration=1,
    )
    obj.path = str(tmp_path)
    obj.open_loop_experiment_arduino()
    assert obj.timing.valid
    u, y, t = (np.loadtxt(obj.saved_path / f"{name}.dat") for name in ("input", "output", "time"))
    metadata = json.loads((obj.saved_path / "timing.json").read_text())
    indices, events = np.asarray(metadata["output_events_us"]).T
    stamp = np.repeat(events / 1e6, np.diff(indices.astype(int), append=len(t)))
    np.testing.assert_allclose(u, y, atol=0.1)
    assert np.all(t > stamp)
    change = np.flatnonzero(np.diff(y > 2.5)) + 1
    assert len(change) == 1 and 0 < t[change[0]] - stamp[change[0]] < 0.012


def test_scheduled_digital_output(port, monkeypatch, tmp_path):
    """Compare every plotted time with the raw S1 confirmation on the unloaded Uno."""
    import numpy as np

    from pydaq.signal_generation import SignalGeneration

    wire = bytearray()
    read = serial.Serial.read

    def capture(self, *args, **kwargs):
        raw = read(self, *args, **kwargs)
        wire.extend(raw)
        return raw

    monkeypatch.setattr(serial.Serial, "read", capture)
    monkeypatch.chdir(tmp_path)
    data = np.tile([[0.0, 5.0], [5.0, 0.0]], (100, 1))
    obj = SignalGeneration(data=data, channels=["D9", "D10"], device="Arduino", com=port, ts=0.01)
    obj.path = str(tmp_path)
    obj.signal_generation_arduino()
    assert obj.output_source == "Arduino confirmed output"
    packets = wire[wire.index(b"\xa5Z") :]
    acks = [packets[i : i + 17] for i in range(0, len(packets), 17)]
    for ack in acks:
        assert ack[:2] == b"\xa5Z"
        assert binascii.crc_hqx(ack[2:-2], 65535) == int.from_bytes(ack[-2:], "big")
    fields = [struct.unpack("<IIIB", ack[2:-2]) for ack in acks]
    # Clock calibration and link negotiation echoes precede the output session.
    fields = fields[next(i for i, f in enumerate(fields) if f[1] == 0) :]
    assert len(fields) == len(data) + 1
    ticks = []
    for index, (session, cycle, tick, status) in enumerate(fields):
        if not index:
            nonce, first = session, tick
        assert (session, cycle, status) == (nonce, index, 5 if index == len(data) else 0)
        ticks.append((tick - first) % 2**32)
    assert np.all(np.diff(ticks) > 0)
    times = np.array(ticks[:-1]) * obj.ser.tick_us / 1e6
    np.testing.assert_allclose(np.loadtxt(obj.saved_time_file), times, rtol=0, atol=1e-12)
    for i, pin in enumerate(obj.channels):
        np.testing.assert_allclose(obj.time_var[pin], times, rtol=0, atol=1e-12)
        np.testing.assert_array_equal(obj.sent_data_history[pin], data[:, i])
