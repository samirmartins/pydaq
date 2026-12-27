"""Continuous, timer-triggered PYDAQ4 scans. All wire times are in microseconds."""

import struct
import time
from binascii import crc_hqx
from collections import deque

import numpy as np

from .arduino_protocol import Measurement, MeasurementParser, set_link_speed, set_read_timeout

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
        self.wire_bits = 16
        self.write_offsets = None
        self.edge_bytes = 0
        self.sparse = False
        self.high_water = 0
        self.anchors = deque(maxlen=4096)
        self.protocol = "PYDAQ4"

    def _reject(self, reason):
        self.rejected += 1
        raise RuntimeError(f"Invalid PYDAQ4 stream: {reason}")

    def feed(self, chunk):
        frames = []
        for start, data in self.decode(chunk):
            offsets = tuple(self.order.index(c) * self.spacing for c in self.channels)
            for seq, row in enumerate(data.tolist(), start):
                frames.append(
                    Measurement(
                        seq,
                        dict(zip(self.order, row)),
                        tuple(seq * self.period + t for t in offsets),
                        self.event,
                        self.event_time,
                    )
                )
                # A write belongs to the next scan, even across a USB read boundary.
                if self.write_offsets is not None:
                    stamp = self.write_offsets.popleft()
                    if stamp:
                        if stamp > self.spacing:
                            self._reject("late output")
                        self.event = seq
                        self.event_time = (seq + 1) * self.period - self.spacing + stamp - 1
        return frames

    def decode(self, chunk):
        now = time.monotonic()
        self.check_clock(now)
        buf = self.buf
        buf.extend(chunk)
        blocks = []
        width = len(self.order)
        while len(buf) >= OVERHEAD:
            if not buf.startswith(MAGIC):
                self._reject("lost block synchronization")
            session, seq, tick, period, mask, count, status, queued = HEADER.unpack_from(buf, 2)
            words = count * width
            if not 0 < words <= MAX_WORDS:
                self._reject("invalid block length")
            if (self.wire_bits == 10 or self.write_offsets is not None) and count != self.scans:
                self._reject("invalid packed block length")
            payload = words * self.wire_bits // 8
            size = OVERHEAD + payload + self.edge_bytes
            if len(buf) < size:
                break
            if crc_hqx(buf[2 : size - 2], 65535) != int.from_bytes(buf[size - 2 : size], "big"):
                self.checksum_errors += 1
                self._reject("CRC mismatch")
            if (session, mask, period) != (self.session, self.mask, self.period):
                self._reject("stale session or changed configuration")
            if status:
                if status in (4, 8):
                    self.late_outputs = True
                    self._reject("output queue underrun" if status == 4 else "late output")
                self.overflow = bool(status & 1)
                self._reject("buffer overflow" if self.overflow else "missed ADC trigger")
            if seq != self.frames_received & 0xFFFFFFFF:
                self.dropped_frames += max(0, seq - (self.frames_received & 0xFFFFFFFF))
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
            if self.wire_bits == 10:
                groups = np.frombuffer(buf, "u1", payload, 2 + HEADER.size).reshape(-1, 5)
                counts = groups[:, :4].astype(float)
                for i in range(4):
                    counts[:, i] += ((groups[:, 4] >> (2 * i)) & 3) * 256.0
                del groups
            else:
                counts = np.frombuffer(buf, "<u2", words, 2 + HEADER.size).astype(float)
            if counts.max() > 1023:
                self._reject("out-of-range ADC code")
            if self.sparse:
                offsets = bytearray(count)
                for i in (size - 6, size - 4):
                    index, stamp = buf[i : i + 2]
                    if index >= count or (stamp and offsets[index]):
                        self._reject("invalid step confirmation")
                    if stamp:
                        offsets[index] = stamp
                self.write_offsets.extend(offsets)
            elif self.write_offsets is not None:
                self.write_offsets.extend(buf[size - 2 - count : size - 2])
            del buf[:size]
            counts *= self.scale
            blocks.append((self.frames_received, counts.reshape(count, width)))
            self.frames_received += count
            self.elapsed = (self.frames_received - 1) * period
            self.last_seq = self.frames_received - 1
            self.tick = (self.origin + self.elapsed) & 0xFFFFFFFF
            self.last_host = now
        return blocks


def clock_scale(observations):
    """Fit board microseconds to the host monotonic clock, excluding slow USB replies."""
    sent, tick, received = np.asarray(observations, dtype=float).T
    latency = received - sent
    keep = latency <= np.percentile(latency, 75)
    x = ((tick - tick[0]) % 2**32)[keep]
    y = ((sent + received) * 0.5)[keep]
    if len(x) < 8 or np.ptp(x) < 300000:
        raise RuntimeError("Insufficient Arduino clock observations")
    slope, intercept = np.polyfit(x, y, 1)
    if not 0.95 < slope < 1.05 or np.std(y - x * slope - intercept) > 0.001 * np.ptp(x):
        raise RuntimeError("Unstable Arduino clock reference. Check the USB connection.")
    return float(slope)


_BOARD_CACHE: dict[tuple, dict] = {}


def _board_cache_key(port):
    port_name = getattr(port, "port", None)
    if not port_name:
        return None
    try:
        import serial.tools.list_ports

        ports = serial.tools.list_ports.comports()
    except Exception:
        return None
    device = next((p for p in ports if p.device == port_name), None)
    identity = getattr(device, "serial_number", None)
    if not identity or sum(getattr(p, "serial_number", None) == identity for p in ports) != 1:
        return None
    return (
        port_name,
        identity,
        getattr(device, "vid", None),
        getattr(device, "pid", None),
        getattr(device, "location", None),
        getattr(port, "pydaq_version", None),
    )


def clear_board_cache(port=None):
    """Discard cached clock/link measurements for one port or all ports."""
    if port is None:
        _BOARD_CACHE.clear()
        return
    for key in [k for k in _BOARD_CACHE if k[0] == port]:
        _BOARD_CACHE.pop(key, None)


def calibrate_clock(port, session, *, stopped=None):
    from .arduino_schedule import confirm, packet

    if not hasattr(port, "tick_us"):
        key = _board_cache_key(port)
        cached = _BOARD_CACHE.get(key) if key is not None else None
        if cached and "tick_us" in cached:
            port.tick_us = cached["tick_us"]
            return port.tick_us
        observations = []
        for i in range(40):
            if stopped is not None and stopped():
                return None
            command = packet("E", session, i + 1)
            # On Windows before Python 3.13, monotonic_ns uses the coarse GetTickCount64.
            sent = time.perf_counter_ns() / 1000
            port.write(command)
            tick = confirm(port, session, i + 1)
            observations.append((sent, tick, time.perf_counter_ns() / 1000))
            time.sleep(0.02)
        port.tick_us = clock_scale(observations)
        if key is not None:
            _BOARD_CACHE.setdefault(key, {})["tick_us"] = port.tick_us
    return port.tick_us


CLOCK_TOLERANCE_2M = 0.01  # board clock deviation above which 2 Mbaud is not used


def negotiate_link(port, parser, ceiling=2000000):
    """Prove both directions before using a faster UART. CDC has no UART divider."""
    from .arduino_protocol import BAUD_RATE_V2
    from .arduino_schedule import confirm, packet

    if parser.board == "LEONARDO":
        return None
    key = _board_cache_key(port)
    cached_ceiling = _BOARD_CACHE.get(key, {}).get("link_ceiling") if key is not None else None
    if cached_ceiling is not None and not hasattr(port, "link_ceiling"):
        ceiling = min(ceiling, cached_ceiling)
    ceiling = min(ceiling, getattr(port, "link_ceiling", ceiling))
    if abs(getattr(port, "tick_us", 1.0) - 1) > CLOCK_TOLERANCE_2M:
        # The board clock alone uses most of the UART timing margin. Short echoes still pass at
        # 2 Mbaud, but long streams with outputs had CRC errors on a Mega 1.24 % slow.
        ceiling = min(ceiling, 1000000)
    original = port.timeout
    try:
        set_read_timeout(port, 0.12)
        for speed in (2000000, 1000000, BAUD_RATE_V2):
            if speed > ceiling:
                continue
            try:
                port.write(packet("U", parser.session, speed))
                port.flush()
                time.sleep(0.01)
                set_link_speed(port, speed)
                for challenge in range(1, 4):
                    port.write(packet("E", parser.session, challenge))
                    confirm(port, parser.session, challenge)
                port.link_ceiling = speed
                if key is not None:
                    _BOARD_CACHE.setdefault(key, {})["link_ceiling"] = speed
                return speed
            except (RuntimeError, OSError, ValueError):
                # An unsupported host divider leaves the AVR waiting for its
                # first echo. A damaged return path can leave it confirmed.
                if key is not None and key in _BOARD_CACHE:
                    _BOARD_CACHE[key].pop("verified_baud", None)
                if speed == BAUD_RATE_V2:
                    raise
                port.write(packet("U", parser.session, BAUD_RATE_V2))
                port.flush()
                time.sleep(2.05)
                set_link_speed(port, BAUD_RATE_V2)
                port.reset_input_buffer()
    finally:
        set_read_timeout(port, original)


ADC_PROFILES = {"precision": 7, "performance": 4}


def conversion_floor(divider):
    # Conversion plus room to service the interrupt. Candidate, not a rate guarantee.
    return ((27 << (divider - 4)) + 1) // 2 + 3


def adc_scan_floor(profile, width):
    """Minimum conversion time across all selected channels, in board ticks."""
    if profile not in ADC_PROFILES:
        raise ValueError("Choose the precision or performance ADC profile.")
    return width * conversion_floor(ADC_PROFILES[profile])


def require_adc_profile(port, profile):
    if profile == "performance" and not getattr(port, "pydaq4", False):
        raise ValueError("Upload PYDAQ4 firmware to enable the performance ADC profile.")


def profiled_stream_command(port, timing, channels, profile):
    """Build the per-scan command and record the active PYDAQ4 profile."""
    from .arduino_protocol import encode_start_stream

    require_adc_profile(port, profile)
    if not getattr(port, "pydaq4", False):
        timing.parser.profile = "legacy /64"
        return encode_start_stream(timing.period, channels)

    minimum = adc_scan_floor(profile, len(channels))
    if timing.period < minimum:
        raise ValueError(
            f"Sample period too short for the {profile} ADC profile. "
            f"Choose at least {minimum * timing.tick_us:.6g} µs."
        )
    timing.parser.profile = profile
    return encode_start_stream(timing.period, channels, adc_divider=ADC_PROFILES[profile])


def scan_period(period, width, tick_us=1.0, profile="precision"):
    """Convert host microseconds to equal ADC slots in calibrated board ticks."""
    slot = max(conversion_floor(ADC_PROFILES[profile]), round(period / width / tick_us))
    ticks = slot * width
    if ticks > 65535 or slot > 32768:
        return None
    actual = ticks * tick_us
    if abs(actual - period) > max(0.5, period * 0.01):
        raise ValueError(
            f"The {profile} period must be a multiple of {width * tick_us:.4g} µs. Try {actual:.2f} µs."
        )
    return ticks


def block_count(board, width, period, *, packed=False):
    capacity = 96 if board in ("MEGA2560", "MEGA1280") else (80 if packed else 48)
    scans = max(1, min(capacity // width, 10000 // period))
    return scans - scans % 4 if packed else scans


def stream_ceiling(board, width, period):
    """Choose the lowest UART rate with ten percent headroom for complete blocks."""
    scans = block_count(board, width, period)
    return required_link(OVERHEAD + 2 * scans * width, period * scans)


def required_link(size, interval_us):
    for baud in (500000, 1000000):
        if size * 11000000 <= baud * interval_us:
            return baud
    return 2000000


def begin_blocks(port, session, channels, period, profile, baud, *, divider=None, **scale):
    from .arduino_schedule import packet

    if divider is None:
        divider = ADC_PROFILES[profile]
    p = BlockParser(session.session, channels, period, **scale)
    p.board, p.profile, p.baud = session.board, profile, baud
    p.tick_us = getattr(session, "tick_us", 1.0)
    width = len(p.order)
    if p.spacing < conversion_floor(divider) or p.spacing > 32768:
        raise ValueError(
            f"Unsupported {profile} ADC spacing. Choose at least {conversion_floor(divider)} µs per channel."
        )
    p.scans = block_count(p.board, width, period)
    encoding = ""
    if profile == "performance" and p.scans >= 4 and port is not None:
        set_read_timeout(port, 0.05)
        port.write(b"HADC\n")
        if port.readline().strip() == b"PYDAQ4-ADC10":
            p.wire_bits = 10
            p.scans = block_count(p.board, width, period, packed=True)
            encoding = f"{p.wire_bits:02X}"
    p.size = OVERHEAD + p.scans * width * p.wire_bits // 8
    if baud and p.size * 10000000 > baud * period * p.scans:
        raise ValueError(
            "The negotiated serial rate cannot carry this stream. Increase the sample period."
        )
    set_read_timeout(port, 0.05)
    port.write(
        packet("F", p.session, 0, f"{period:04X}{p.mask:02X}{divider:02X}{p.scans:02X}{encoding}")
    )
    return p


def read_blocks(port, parser, stopped):
    """Read up to 10 ms at a time, retaining partial blocks across USB transfers."""
    missing = 0
    while not stopped():
        waiting = getattr(port, "in_waiting", 0)
        chunk = port.read(max(parser.size, min(waiting, 8192)))
        if not chunk:
            missing += 1
            if missing >= 5:
                parser.timeouts += 1
                raise TimeoutError(
                    "No PYDAQ4 block received. Check the connection and sampling rate."
                )
            continue
        missing = 0
        blocks = parser.decode(chunk)
        if blocks:
            yield (
                blocks[0][0],
                np.concatenate([v for _, v in blocks]) if len(blocks) > 1 else blocks[0][1],
            )


def stop_trial(port):
    from .arduino_protocol import BAUD_RATE_V2, encode_stop

    port.write(encode_stop())
    port.flush()
    if port.baudrate != BAUD_RATE_V2:
        time.sleep(0.01)
        set_link_speed(port, BAUD_RATE_V2)
    time.sleep(0.03)
    port.reset_input_buffer()


def verify_stream_link(port, channel, stopped, ceiling=2000000):
    """Validate sustained reception before recording. Echoes alone miss burst errors."""
    from .arduino_protocol import BAUD_RATE_V2, negotiate_timing

    notes = []
    key = _board_cache_key(port)
    if key is not None:
        cached = _BOARD_CACHE.get(key, {})
        verified = cached.get("verified_baud", 0)
        cached_ceiling = cached.get("link_ceiling")
        effective = min(ceiling, cached_ceiling) if cached_ceiling is not None else ceiling
        if verified >= effective and verified > BAUD_RATE_V2:
            return notes
    while not stopped():
        session = negotiate_timing(port, [channel])
        baud = negotiate_link(port, session, ceiling)
        if baud is None or baud == BAUD_RATE_V2:
            break
        if key is not None and _BOARD_CACHE.get(key, {}).get("verified_baud", 0) >= baud:
            stop_trial(port)
            break
        try:
            parser = begin_blocks(port, session, [channel], 150, "precision", baud)
            for _ in read_blocks(port, parser, stopped):
                if parser.frames_received >= 8192:
                    break
            if key is not None:
                _BOARD_CACHE.setdefault(key, {})["verified_baud"] = baud
            break
        except (RuntimeError, TimeoutError) as exc:
            port.link_ceiling = baud // 2
            if key is not None:
                entry = _BOARD_CACHE.setdefault(key, {})
                entry["link_ceiling"] = baud // 2
                entry.pop("verified_baud", None)
            notes.append(f"{baud} baud stream failed ({exc}). Retrying at {baud // 2}.")
        finally:
            stop_trial(port)
    return notes


def supports_excitation(port):
    if not getattr(port, "pydaq4", False):
        return False
    previous = port.timeout
    try:
        set_read_timeout(port, 0.1)
        port.write(b"HX\n")
        return port.readline().strip() == b"PYDAQ4-X1"
    finally:
        set_read_timeout(port, previous)


def excited_blocks(port, clock, pins, profile, *, pwm):
    """Negotiate before any write. A legacy session retains its original limits."""
    from .arduino_protocol import _parse_digital_pin

    session = clock.parser
    outputs = tuple(map(_parse_digital_pin, pins))
    if not outputs or len(outputs) > 12 or clock.period > 10000 or not supports_excitation(port):
        return None
    timers = (11, 12) if session.board.startswith("MEGA") else (9, 10)
    if pwm and set(outputs).intersection(timers):
        clock.pwm_hint = " Timer1 is required for this PWM pin. Try D3 for faster sampling."
        return None
    width = len(session.order)
    period = scan_period(clock.requested * 1e6, width, clock.tick_us, profile)
    p = ExcitedBlocks(session.session, session.channels, period, vref=session.scale, adc_max=1)
    p.board, p.baud, p.tick_us = session.board, session.baud, clock.tick_us
    p.profile, p.pins = profile, outputs
    p.scans = block_count(p.board, width, period)
    # Reserve one confirmation byte per scan inside the existing block.
    p.scans = min(p.scans, 160 // (2 * width + 1))
    if profile == "performance" and p.scans >= 4:
        p.scans -= p.scans % 4
        p.wire_bits = 10
    p.size = OVERHEAD + p.scans * width * p.wire_bits // 8
    p.write_offsets = deque()
    clock.parser, clock.period = p, period
    set_read_timeout(port, 0.05)
    return p


class ExcitedBlocks(BlockParser):
    """Timer-triggered scans with sparse edges or a contiguous duty FIFO."""

    def start(self, port, initial, final, index, *, duties=None, benchmark=False):
        from .arduino_schedule import packet

        self.sparse = duties is None
        self.edge_bytes = 4 if self.sparse else self.scans
        self.size += self.edge_bytes
        if self.baud and self.size * 10000000 > self.baud * self.period * self.scans:
            raise ValueError(
                "The negotiated serial rate cannot carry this stream. Increase the sample period."
            )
        self.duties = duties
        self.sent = 0
        self.total = index
        self.binary = (
            not np.any((duties != 0) & (duties != 255))
            if duties is not None
            else index > 0 and initial in (0, 255) and final in (0, 255)
        )
        if (
            self.binary
            and not benchmark
            and (not self.sparse or initial != final)
            and getattr(port, "pydaq_version", None)
        ):
            from .arduino_calibration import settings, warn_if_fast

            workload = "X1 digital step" if self.sparse else "X1 binary identification"
            config = settings(
                port, self.board, self.order, self.pins, self.baud, self.profile, workload
            )
            warn_if_fast(config, round(self.period * self.tick_us))
        kind = 7 if benchmark else int(duties is not None) + 2 * self.binary
        pins = "".join(f"{pin:02X}" for pin in self.pins)
        config = (
            f"{self.period:04X}{self.mask:02X}{ADC_PROFILES[self.profile]:02X}"
            f"{self.scans:02X}{self.wire_bits:02X}{initial:02X}{final:02X}"
            f"{kind:02X}{pins}"
        )
        port.write(packet("X", self.session, index, config))
        self.refill(port)
        port.write(packet("R", self.session, 0))

    def edge(self, port, index, duty):
        from .arduino_schedule import packet

        port.write(packet("L", self.session, index, f"{duty:02X}"))

    def refill(self, port):
        from .arduino_schedule import packet

        if self.duties is None:
            return
        # A binary FIFO slot stays occupied until all eight scans have run.
        available = (
            self.frames_received // 8 * 8 + 1024 if self.binary else self.frames_received + 128
        )
        limit = min(self.total, available)
        if self.binary and limit < self.total and limit - self.sent < 96:
            return
        first = self.sent
        while self.sent < limit:
            end = min(limit, self.sent + (128 if self.binary else 16))
            values = self.duties[np.arange(self.sent, end) % len(self.duties)]
            # Leave room for the AVR to consume each packet from its 64-byte UART buffer.
            if not self.frames_received or self.sent != first:
                time.sleep(0.002 if not self.frames_received else 0.0018)
            if self.binary:
                bits = np.packbits(values, bitorder="little")
                port.write(
                    packet(
                        "P",
                        self.session,
                        self.sent,
                        f"{len(values):02X}" + bits.tobytes().hex().upper(),
                    )
                )
            else:
                port.write(
                    packet(
                        "L", self.session, self.sent, values.astype("u1").tobytes().hex().upper()
                    )
                )
            self.sent = end
        if not self.frames_received:
            time.sleep(0.002)

    def read(self, port):
        frames = self.feed(port.read(max(self.size, min(getattr(port, "in_waiting", 0), 8192))))
        self.refill(port)
        return frames
