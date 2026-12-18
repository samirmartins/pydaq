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
