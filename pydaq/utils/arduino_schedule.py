"""Optional S1 extension of the PYDAQ3 measurement protocol."""

from binascii import crc_hqx
import struct

from .arduino_protocol import negotiate_timing


def supported(port):
    timeout = port.timeout
    try:
        port.timeout = .1
        port.write(b"H\n")
        return port.readline().strip() == b"PYDAQ3-S1"
    finally:
        port.timeout = timeout


def packet(op, session, index, payload=""):
    body = f"!{op}{session:08X}{index:08X}{payload}".encode()
    return body + f"{crc_hqx(body, 65535):04X}\n".encode()


def confirm(port, session, index, expected=0):
    frame = port.read(17)
    if len(frame) != 17:
        raise TimeoutError("Missing Arduino confirmation")
    if frame[:2] != b"\xa5Z" or crc_hqx(frame[2:-2], 65535) != int.from_bytes(frame[-2:], "big"):
        raise RuntimeError("Invalid Arduino confirmation CRC")
    nonce, cycle, tick, status = struct.unpack("<IIIB", frame[2:-2])
    if status != expected:
        reason = {1: "underrun", 2: "overflow", 3: "invalid command", 4: "deadline missed"}
        raise RuntimeError("Arduino " + reason.get(status, "unexpected confirmation"))
    if (nonce, cycle) != (session, index):
        raise RuntimeError("Stale Arduino confirmation")
    return tick


def period_us(seconds):
    us = round(seconds * 1e6)
    if not 100 <= us < 2**31:
        raise ValueError("Unsupported Arduino schedule period")
    return us


def generate(port, channels, data, seconds, buffer, stopped):
    """Preload 64 samples. Return credits only for acknowledged executions."""
    period = period_us(seconds)
    pins = [int(ch[1:]) for ch in channels]
    if len(set(pins)) != len(pins) or any(p not in range(2, 14) for p in pins):
        raise ValueError("Select distinct digital pins D2 through D13")
    bits = [1 << (p - 2) for p in pins]
    rows = data.reshape(-1, len(bits))
    total = len(rows)
    if not 0 < total < 2**32:
        raise ValueError("Unsupported Arduino waveform length")
    session = negotiate_timing(port, [0]).session
    port.timeout = seconds + .25
    port.write(packet("G", session, 0, f"{period:08X}{sum(bits):03X}{total:08X}"))
    sent = elapsed = 0
    previous = None
    for index, row in enumerate(rows):
        if stopped():
            return
        while sent < total and sent - index <= 48:
            block = rows[sent:sent + 16]
            masks = [sum(bit for bit, x in zip(bits, r) if x > 2.5) for r in block]
            port.write(packet("B", session, sent, "".join(f"{m:03X}" for m in masks)))
            sent += len(block)
        if not index:
            port.write(packet("R", session, 0))
        tick = confirm(port, session, index)
        if previous is not None:
            delta = (tick - previous) & 0xffffffff
            if not 0 < delta < 2**31:
                raise RuntimeError("Invalid Arduino output clock")
            elapsed += delta
        previous = tick
        buffer.append_sample(elapsed / 1e6, {ch: 5. if x > 2.5 else 0. for ch, x in zip(channels, row)})
    confirm(port, session, total, expected=5)
