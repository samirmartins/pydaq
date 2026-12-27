"""S1 scheduling and optional G2 timer-driven digital generation."""

import gc
import struct
import time
from binascii import crc_hqx

from .arduino_protocol import negotiate_timing, set_link_speed, set_read_timeout


def supported(port, outputs=()):
    # S1 addresses D2..D13. Extended-pin firmware retains its direct commands.
    if any(int(str(pin).upper().lstrip("D")) > 13 for pin in outputs):
        return False
    timeout = port.timeout
    try:
        set_read_timeout(port, 0.1)
        port.write(b"H\n")
        return port.readline().strip() == b"PYDAQ3-S1"
    finally:
        set_read_timeout(port, timeout)


def packet(op, session, index, payload=""):
    body = f"!{op}{session:08X}{index:08X}{payload}".encode()
    return body + f"{crc_hqx(body, 65535):04X}\n".encode()


def _read(port, size, stopped, timeout):
    if stopped is None:
        return port.read(size)
    deadline = time.monotonic() + timeout
    raw = b""
    while len(raw) < size and time.monotonic() < deadline:
        if stopped():
            port.write(b"0\n")
            return None
        raw += port.read(size - len(raw))
    return raw


class DeadlineMissed(RuntimeError):
    """The action reached the board after its cycle: that cycle is lost, the board can be armed again."""


def _output_error(status):
    reason = {
        1: "underrun",
        2: "overflow",
        3: "invalid command",
        4: "deadline missed",
        7: "output queue overflow",
        8: "timestamp queue overflow",
    }
    error = DeadlineMissed if status == 4 else RuntimeError
    raise error("Arduino " + reason.get(status, "unexpected confirmation"))


def confirm(port, session, index, expected=0, *, stopped=None, timeout=0.25):
    frame = _read(port, 17, stopped, timeout)
    if frame is None:
        return None
    if len(frame) != 17:
        raise TimeoutError("Missing Arduino confirmation")
    if frame[:2] != b"\xa5Z" or crc_hqx(frame[2:-2], 65535) != int.from_bytes(frame[-2:], "big"):
        raise RuntimeError("Invalid Arduino confirmation CRC")
    nonce, cycle, tick, status = struct.unpack("<IIIB", frame[2:-2])
    if status != expected:
        _output_error(status)
    if (nonce, cycle) != (session, index):
        raise RuntimeError("Stale Arduino confirmation")
    return tick


def period_us(seconds, *, minimum=100):
    us = round(seconds * 1e6)
    if not minimum <= us < 2**31:
        raise ValueError(
            f"The Arduino scheduler requires a period of at least {minimum} µs and below 2147.483648 s in board time."
        )
    return us


def _output_block(port, session, index, remaining, stopped, timeout, period):
    header = _read(port, 12, stopped, timeout)
    if header is None:
        return None
    if len(header) != 12:
        raise TimeoutError("Missing Arduino output block")
    nonce, first, status, count = struct.unpack("<IIBB", header[2:])
    compact = count in (0x90, 0xA0)
    if compact:
        count &= 0x7F
    if header[:2] != b"\xa5G" or count > min(remaining, 32 if compact else 16):
        raise RuntimeError("Invalid Arduino output block")
    size = 6 + count // 2 if compact else (4 + 2 * count if count else 2)
    body = _read(port, size, stopped, timeout)
    if body is None:
        return None
    if len(body) != size or crc_hqx(header[2:] + body[:-2], 65535) != int.from_bytes(
        body[-2:], "big"
    ):
        raise RuntimeError("Invalid Arduino output CRC")
    if status == 6 and not count and nonce == session:
        return status, first
    if (nonce, first) != (session, index):
        raise RuntimeError("Stale Arduino output block")
    if (status == 0 and (count not in (16, 32) or count >= remaining)) or (
        status == 5 and count != remaining
    ):
        raise RuntimeError("Incomplete Arduino output block")
    if not count:
        _output_error(status)
    if compact:
        tick = int.from_bytes(body[:4], "little")
        offsets = [
            (period * i & ~3) + 4 * (((body[4 + i // 2] >> (4 * (i % 2))) & 15) - 8)
            for i in range(1, count)
        ]
    else:
        tick, *offsets = struct.unpack(f"<I{count - 1}H", body[:-2])
    return status, [tick, *((tick + offset) & 0xFFFFFFFF for offset in offsets)]


def generate(port, channels, data, seconds, buffer, stopped):
    """Stream the waveform and return whether the board confirmed completion."""
    period = period_us(seconds, minimum=1)
    pins = [int(ch[1:]) for ch in channels]
    if len(set(pins)) != len(pins) or any(p not in range(2, 14) for p in pins):
        raise ValueError("Select distinct digital pins D2 through D13")
    bits = [1 << (p - 2) for p in pins]
    rows = data.reshape(-1, len(bits))
    total = len(rows)
    if not 0 < total < 2**32:
        raise ValueError("Unsupported Arduino waveform length")
    parser = negotiate_timing(port, [0])
    timer = grouped = False
    pydaq4 = getattr(port, "pydaq4", False)
    if pydaq4:
        period = period_us(seconds / parser.tick_us, minimum=1)
        if period <= 4000:
            set_read_timeout(port, 0.1)
            if period % 4 or period <= 100:
                port.write(b"H2C\n")
                timer = port.readline().strip() == b"PYDAQ4-G2"
                grouped = timer and period <= 100 and len(bits) <= 2
            if not timer:
                port.write(b"H2F\n" if period < 100 else b"H2\n")
                timer = port.readline().strip() == b"PYDAQ4-G2"
    if not timer and period < 100:
        raise ValueError(
            "Legacy Arduino firmware requires at least 100 µs. Upload the latest firmware for faster generation."
        )
    if pydaq4:
        from .arduino_blocks import negotiate_link, required_link

        # G2 sends up to 71 bytes and receives 48 per 16 samples. S1 receives 17 per sample.
        negotiate_link(port, parser, required_link(5 if timer else 17, period))
    session = parser.session
    set_read_timeout(port, 0.05)
    port.write(packet("J" if timer else "G", session, 0, f"{period:08X}{sum(bits):03X}{total:08X}"))
    capacity = 240 if timer else 64
    sent = elapsed = index = 0
    retried = -1
    previous = None
    while index < total:
        if stopped():
            port.write(b"0\n")
            return False
        batch = 64 if grouped and index else 16
        while sent < total and sent - index <= capacity - batch:
            if not index and pydaq4:
                # Space the preload packets before starting the output timer.
                port.flush()
                time.sleep(0.003)
            block = rows[sent : sent + batch]
            if batch == 64:
                words = [
                    sum(1 << i for i, x in enumerate(col[j : j + 16]) if x > 2.5)
                    for j in range(0, len(block), 16)
                    for _, col in sorted(zip(bits, block.T))
                ]
                port.write(packet("L", session, sent, "".join(f"{w:04X}" for w in words)))
            elif timer:
                words = [
                    sum(1 << i for i, x in enumerate(col) if x > 2.5)
                    for _, col in sorted(zip(bits, block.T))
                ]
                if index:
                    # USB may deliver several confirmations together. Space refills
                    # within the 16-sample budget to avoid bursts at the UART.
                    time.sleep(min(0.0013, 6 * seconds))
                port.write(packet("K", session, sent, "".join(f"{w:04X}" for w in words)))
            else:
                masks = [sum(bit for bit, x in zip(bits, r) if x > 2.5) for r in block]
                port.write(packet("B", session, sent, "".join(f"{m:03X}" for m in masks)))
            sent += len(block)
        if not index:
            port.write(packet("R", session, 0))
        if timer:
            block = _output_block(
                port, session, index, total - index, stopped, seconds * 17 + 0.25, period
            )
            if block is None:
                return False
            status, ticks = block
            if status == 6:
                # Refill from the first missing mask without replaying any output.
                if ticks <= retried or not index <= ticks < sent or ticks % 16:
                    raise RuntimeError("Invalid Arduino refill request")
                retried = sent = ticks
                continue
        else:
            tick = confirm(port, session, index, stopped=stopped, timeout=seconds + 0.25)
            if tick is None:
                return False
            ticks = [tick]
        times = []
        for tick in ticks:
            if previous is not None:
                delta = (tick - previous) & 0xFFFFFFFF
                if not 0 < delta < 2**31:
                    raise RuntimeError("Invalid Arduino output clock")
                elapsed += delta
            previous = tick
            times.append(elapsed * parser.tick_us / 1e6)
        if timer:
            levels = (rows[index : index + len(times)] > 2.5) * 5.0
            buffer.append_chunk(times, dict(zip(channels, levels.T)))
            if status == 5:
                return True
            if status:
                _output_error(status)
        else:
            buffer.append_sample(
                times[0], {ch: 5.0 if x > 2.5 else 0.0 for ch, x in zip(channels, rows[index])}
            )
        index += len(times)
    return (
        confirm(port, session, total, expected=5, stopped=stopped, timeout=seconds + 0.25)
        is not None
    )


def enable(port, clock, outputs=()):
    if supported(port, outputs):
        clock.period = period_us(clock.requested / clock.tick_us)
        if getattr(port, "pydaq4", False):
            from .arduino_blocks import negotiate_link
            from .arduino_calibration import preferred_link, settings, warn_if_fast

            pins = [int(str(pin).upper().lstrip("D")) for pin in outputs]
            config = settings(
                port,
                clock.parser.board,
                clock.parser.channels,
                pins,
                None,
                "control",
                "combined feedback",
            )
            ceiling = preferred_link(config) if pins else 2000000
            port.control_baud = clock.parser.baud = negotiate_link(port, clock.parser, ceiling)
            if pins:
                warn_if_fast(dict(config, baud=clock.parser.baud), round(clock.requested * 1e6))
        clock.parser.schedule = clock
        clock.active = False
        clock.host_events = []
        set_read_timeout(port, 0.05)
        # A full collection scans every tracked object. It paused a 170 Hz Mega session for
        # 23 ms. Collect now and keep the objects that already exist out of later scans.
        gc.unfreeze()
        gc.collect()
        gc.freeze()


def suspend(port, clock):
    gc.unfreeze()
    if clock and getattr(clock, "active", False):
        port.write(b"\n0\n" if getattr(port, "pydaq4", False) else b"0\n")
        if getattr(port, "pydaq4", False):
            port.flush()
            time.sleep(0.01)
            set_link_speed(port, 500000)
        clock.active = False


def _outputs(pairs):
    result = ""
    for pair in pairs.split(","):
        pin, duty = map(int, pair.split(":"))
        if not 2 <= pin <= 13 or not 0 <= duty <= 255:
            raise RuntimeError("Invalid Arduino control output")
        result += f"{pin:X}{duty:02X}"
    return result


def _action(port, session, index, pairs):
    encoded = _outputs(pairs)
    if not getattr(port, "pydaq4", False):
        return packet("A", session, index, encoded)
    body = bytearray(struct.pack("<BBII", 0xFE, len(encoded) // 3, session, index))
    for i in range(0, len(encoded), 3):
        body.extend((int(encoded[i], 16), int(encoded[i + 1 : i + 3], 16)))
    return bytes(body) + struct.pack(">H", crc_hqx(body, 65535))


def receive(port, clock, command):
    p = clock.parser
    index = p.frames_received
    pairs = command.decode().strip().partition("|")[2]
    p.check_clock(time.monotonic())
    if not clock.active:
        if index:
            port.reset_input_buffer()
            reply = negotiate_timing(port, p.channels)
            if getattr(port, "pydaq4", False):
                from .arduino_blocks import negotiate_link

                p.baud = negotiate_link(port, reply)
            p.session = reply.session
            p.event = p.event_time = None
        clock.active = True
        port.write(
            packet("D" if pairs else "C", p.session, index, f"{clock.period:08X}{p.mask:02X}")
        )
    if pairs:
        if clock.host_events:
            clock.host_events[-1].extend([time.perf_counter(), time.perf_counter()])
        port.write(_action(port, p.session, index, pairs))
        p.commands_sent += 1
    raw = _read(port, p.size, getattr(clock, "stopped", lambda: False), clock.requested + 0.25)
    if raw is None:
        clock.active = False
        raise InterruptedError("Arduino feedback stopped")
    received = time.perf_counter()
    p.request = index
    frames = p.feed(raw)
    if not frames or frames[0].seq != index or (pairs and frames[0].applied != index):
        clock.complete = clock.confirmed = False
        p.timeouts += int(len(raw) < p.size)
        suspend(port, clock)
        raise RuntimeError("Missing or stale Arduino cycle. Check the control deadline.")
    if pairs and clock.host_events:
        clock.host_events[-1].append(received)
    clock.host_events.append([received, time.perf_counter()])
    if len(clock.host_events) % 256 == 0:
        # What the session keeps would lengthen the next full collection past a cycle.
        gc.freeze()
    return raw, frames


def actuate(port, clock, message):
    p = clock.parser
    if not getattr(p, "schedule", None):
        port.write(message.encode())
        p.commands_sent += 1
        return
    index = p.last_seq
    host = clock.host_events[-1]
    host.append(time.perf_counter())
    body = _action(port, p.session, index, message.strip()[2:])
    clock.confirmed = False
    try:
        host.append(time.perf_counter())
        port.write(body)
        p.commands_sent += 1
        stamp = confirm(port, p.session, index)
        host.append(time.perf_counter())
        delay = (stamp - p.tick) & 0xFFFFFFFF
        if not p.last_offset <= delay < clock.period:
            raise DeadlineMissed("Arduino control deadline missed")
        clock.events.append((index, (p.elapsed + delay) * clock.tick_us))
        clock.confirmed = True
    except Exception:
        clock.overruns += 1
        suspend(port, clock)
        raise
