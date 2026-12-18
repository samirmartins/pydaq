"""Continuous, timer-triggered PYDAQ4 scans. All wire times are in microseconds."""

from binascii import crc_hqx
import struct
import time

import numpy as np

from .arduino_protocol import Measurement, MeasurementParser

MAGIC = b"\xd4\x4b"
HEADER = struct.Struct("<IIIH4B")
OVERHEAD = 2 + HEADER.size + 2
MAX_WORDS = 96


class BlockParser(MeasurementParser):
    """Accept complete, contiguous blocks only. Never interpolate over a lost trigger."""

    def __init__(self, session, channels, period, **scale):
        super().__init__(session, channels, **scale)
        self.period = period
        self.spacing, remainder = divmod(period, len(self.order))
        if remainder or not 0 < period <= 65535:
            raise ValueError("Choose an integral ADC slot per channel")
        self.high_water = 0
        self.anchors = []
        self.protocol = "PYDAQ4"

    def _reject(self, reason):
        self.rejected += 1
        raise RuntimeError(f"Invalid PYDAQ4 stream: {reason}")

    def feed(self, chunk):
        now = time.monotonic()
        self.check_clock(now)
        buf = self.buf
        buf.extend(chunk)
        frames = []
        width = len(self.order)
        while len(buf) >= OVERHEAD:
            if not buf.startswith(MAGIC):
                self._reject("lost block synchronization")
            session, seq, tick, period, mask, count, status, queued = HEADER.unpack_from(buf, 2)
            words = count * width
            if not 0 < words <= MAX_WORDS:
                self._reject("invalid block length")
            size = OVERHEAD + 2 * words
            if len(buf) < size:
                break
            if crc_hqx(buf[2:size-2], 65535) != int.from_bytes(buf[size-2:size], "big"):
                self.checksum_errors += 1
                self._reject("CRC mismatch")
            if (session, mask, period) != (self.session, self.mask, self.period):
                self._reject("stale session or changed configuration")
            if status:
                self.overflow = bool(status & 1)
                self._reject("buffer overflow" if self.overflow else "missed ADC trigger")
            if seq != self.frames_received & 0xffffffff:
                self.dropped_frames += max(0, seq - (self.frames_received & 0xffffffff))
                self._reject("lost or repeated scan")
            if self.origin is None:
                self.origin = tick
            # Each block independently captures the timer phase against micros().
            elapsed = self.frames_received * period
            err = (tick - self.origin - elapsed + 2**31) % 2**32 - 2**31
            if abs(err) > 4:
                self._reject("ADC clock discontinuity")
            self.high_water = max(self.high_water, queued)
            self.anchors.append((self.frames_received, elapsed + err, queued))
            counts = np.frombuffer(buf, "<u2", words, 2 + HEADER.size).astype(float)
            if counts.max() > 1023:
                self._reject("out-of-range ADC code")
            del buf[:size]
            data = (counts.reshape(count, width) * self.scale).tolist()
            offsets = tuple(self.order.index(c) * self.spacing for c in self.channels)
            for row in data:
                frames.append(Measurement(self.frames_received, dict(zip(self.order, row)),
                                          tuple(elapsed + t for t in offsets), None, None))
                self.frames_received += 1
                elapsed += period
            self.elapsed = elapsed - period
            self.last_seq = self.frames_received - 1
            self.tick = (self.origin + self.elapsed) & 0xffffffff
            self.last_host = now
        return frames


def negotiate_link(port, parser, ceiling=2000000):
    """Prove both directions before using a faster UART. CDC has no UART divider."""
    from .arduino_schedule import packet, confirm
    from .arduino_protocol import BAUD_RATE_V2

    if parser.board == "LEONARDO":
        return None
    original = port.timeout
    try:
        port.timeout = .12
        for speed in (2000000, 1000000, BAUD_RATE_V2):
            if speed > ceiling:
                continue
            try:
                port.write(packet("U", parser.session, speed))
                port.flush()
                time.sleep(.01)
                port.baudrate = speed
                for challenge in range(1, 4):
                    port.write(packet("E", parser.session, challenge))
                    confirm(port, parser.session, challenge)
                return speed
            except (RuntimeError, OSError, ValueError):
                # An unsupported host divider leaves the AVR waiting for its
                # first echo. A damaged return path can leave it confirmed.
                if speed == BAUD_RATE_V2:
                    raise
                port.write(packet("U", parser.session, BAUD_RATE_V2))
                port.flush()
                time.sleep(2.05)
                port.baudrate = BAUD_RATE_V2
                port.reset_input_buffer()
    finally:
        port.timeout = original
