"""Optional S1 extension of the PYDAQ3 measurement protocol."""

from binascii import crc_hqx
import gc
import time
import struct

from .arduino_protocol import negotiate_timing, set_link_speed, set_read_timeout


def supported(port, outputs=()):
    # S1 addresses D2..D13. Extended-pin firmware retains its direct commands.
    if any(int(str(pin).upper().lstrip("D")) > 13 for pin in outputs):
        return False
    timeout = port.timeout
    try:
        set_read_timeout(port, .1)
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


def confirm(port, session, index, expected=0, *, stopped=None, timeout=.25):
    frame = _read(port, 17, stopped, timeout)
    if frame is None:
        return None
    if len(frame) != 17:
        raise TimeoutError("Missing Arduino confirmation")
    if frame[:2] != b"\xa5Z" or crc_hqx(frame[2:-2], 65535) != int.from_bytes(frame[-2:], "big"):
        raise RuntimeError("Invalid Arduino confirmation CRC")
    nonce, cycle, tick, status = struct.unpack("<IIIB", frame[2:-2])
    if status != expected:
        reason = {1: "underrun", 2: "overflow", 3: "invalid command", 4: "deadline missed"}
        error = DeadlineMissed if status == 4 else RuntimeError
        raise error("Arduino " + reason.get(status, "unexpected confirmation"))
    if (nonce, cycle) != (session, index):
        raise RuntimeError("Stale Arduino confirmation")
    return tick


def period_us(seconds):
    us = round(seconds * 1e6)
    if not 100 <= us < 2**31:
        raise ValueError("The Arduino scheduler requires a period of at least 100 µs and below 2147.483648 s in board time.")
    return us


def generate(port, channels, data, seconds, buffer, stopped):
    """Stream the waveform and return whether the board confirmed completion."""
    period = period_us(seconds)
    pins = [int(ch[1:]) for ch in channels]
    if len(set(pins)) != len(pins) or any(p not in range(2, 14) for p in pins):
        raise ValueError("Select distinct digital pins D2 through D13")
    bits = [1 << (p - 2) for p in pins]
    rows = data.reshape(-1, len(bits))
    total = len(rows)
    if not 0 < total < 2**32:
        raise ValueError("Unsupported Arduino waveform length")
    parser = negotiate_timing(port, [0])
    if getattr(port, "pydaq4", False):
        from .arduino_blocks import negotiate_link, required_link
        period = period_us(seconds / parser.tick_us)
        # Each output produces a 17-byte acknowledgement on the return link.
        negotiate_link(port, parser, required_link(17, period))
    session = parser.session
    set_read_timeout(port, .05)
    port.write(packet("G", session, 0, f"{period:08X}{sum(bits):03X}{total:08X}"))
    sent = elapsed = 0
    previous = None
    for index, row in enumerate(rows):
        if stopped():
            port.write(b'0\n')
            return False
        while sent < total and sent - index <= 48:
            if not index and getattr(port, "pydaq4", False):
                # Space the preload packets before starting the output timer.
                port.flush()
                time.sleep(.003)
            block = rows[sent:sent + 16]
            masks = [sum(bit for bit, x in zip(bits, r) if x > 2.5) for r in block]
            port.write(packet("B", session, sent, "".join(f"{m:03X}" for m in masks)))
            sent += len(block)
        if not index:
            port.write(packet("R", session, 0))
        tick = confirm(port, session, index, stopped=stopped, timeout=seconds + .25)
        if tick is None:
            return False
        if previous is not None:
            delta = (tick - previous) & 0xffffffff
            if not 0 < delta < 2**31:
                raise RuntimeError("Invalid Arduino output clock")
            elapsed += delta
        previous = tick
        buffer.append_sample(elapsed * parser.tick_us / 1e6, {ch: 5. if x > 2.5 else 0. for ch, x in zip(channels, row)})
    return confirm(port, session, total, expected=5, stopped=stopped, timeout=seconds + .25) is not None


def enable(port, clock, outputs=()):
    if supported(port, outputs):
        clock.period = period_us(clock.requested / clock.tick_us)
        if getattr(port, "pydaq4", False):
            from .arduino_blocks import negotiate_link
            from .arduino_calibration import preferred_link, settings, warn_if_fast
            pins = [int(str(pin).upper().lstrip("D")) for pin in outputs]
            config = settings(port, clock.parser.board, clock.parser.channels, pins, None,
                              "control", "combined feedback")
            ceiling = preferred_link(config) if pins else 2000000
            port.control_baud = clock.parser.baud = negotiate_link(port, clock.parser, ceiling)
            if pins:
                warn_if_fast(dict(config, baud=clock.parser.baud), round(clock.requested * 1e6))
        clock.parser.schedule = clock
        clock.active = False
        clock.host_events = []
        set_read_timeout(port, .05)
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
            time.sleep(.01)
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
    body = bytearray(struct.pack("<BBII", 0xfe, len(encoded) // 3, session, index))
    for i in range(0, len(encoded), 3):
        body.extend((int(encoded[i], 16), int(encoded[i+1:i+3], 16)))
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
        port.write(packet("D" if pairs else "C", p.session, index, f"{clock.period:08X}{p.mask:02X}"))
    if pairs:
        if clock.host_events:
            clock.host_events[-1].extend([time.perf_counter(), time.perf_counter()])
        port.write(_action(port, p.session, index, pairs))
        p.commands_sent += 1
    raw = _read(port, p.size, getattr(clock, "stopped", lambda: False), clock.requested + .25)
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
        delay = (stamp - p.tick) & 0xffffffff
        if not p.last_offset <= delay < clock.period:
            raise DeadlineMissed("Arduino control deadline missed")
        clock.events.append((index, (p.elapsed + delay) * clock.tick_us))
        clock.confirmed = True
    except Exception:
        clock.overruns += 1
        suspend(port, clock)
        raise
