"""Arduino PYDAQ3 measured frames and the legacy v2 binary protocol.

PYDAQ3 uses T:<nonce> after V. The reply echoes the nonce and board type.
Frames carry the session, scan clock, channel offsets and output event,
protected by CRC-16. See docs/arduino_firmware.md for the wire layout.

Protocol v2 (``PYDAQ2.1`` @ 500000 baud)
--------------------------------------
PC -> Arduino (short ASCII lines terminated by ``\\n``, zero dynamic String):
  - ``V\\n``                         -> Handshake; replies ``PYDAQ2.1\\n``
  - ``S:<period_us>,<ai_mask>\\n``   -> Start hardware-timed binary stream
  - ``W:<pin>:<val>,...\\n``         -> Update digital/PWM outputs (D2..D13)
  - ``Q:<sample>,<pin>:<val>,...\\n`` -> Same, but only right after that sample of the stream is read
  - ``P:<ai_mask>[|<pin>:<val>,...]\\n`` -> Closed-loop round-trip: actuate then read 1 binary frame
  - ``0\\n``                         -> Stop stream and set D2..D13 LOW

Arduino -> PC (binary frame):
  - Byte 0:      0xAA (sync 1)
  - Byte 1:      0x55 (sync 2)
  - Byte 2:      ai_mask (uint8, bits 0..5 = A0..A5; N = popcount(ai_mask));
                 bit 6 is set once a ``Q:`` change was applied late
  - Bytes 3..4:  seq (uint16 little-endian, 0..65535 wrap-around)
  - Bytes 5..:   N x uint16 little-endian ADC counts (0..1023)
  - Last byte:   checksum (XOR of bytes 2 .. last sample byte)
"""

from __future__ import annotations

import binascii
import math
import struct
import time
from collections import deque
from collections.abc import Mapping, Sequence
from sys import platform
from typing import NamedTuple

from serial.serialutil import SerialBase

BAUD_RATE_V2 = 500000
HANDSHAKE_CMD = b"V\n"
HANDSHAKE_REPLY = b"PYDAQ2.1"
HANDSHAKE_TIMEOUT_S = 0.5
SYNC_BYTE_1 = 0xAA
SYNC_BYTE_2 = 0x55
LATE_OUTPUT_FLAG = 0x40
OUTPUT_QUEUE_SIZE = 128  # changes of one pin that the board can keep waiting
SYNC_HEADER = bytes((SYNC_BYTE_1, SYNC_BYTE_2))

ADC_MAX = 1023.0
ADC_VREF = 5.0
MAX_ANALOG_CHANNELS = 6  # channels in one frame
MAX_ANALOG_INPUT = 15  # A15, the last input of the Mega
MIN_DIGITAL_PIN = 2
MAX_DIGITAL_PIN = 53  # D53, the last header pin of the Mega
MAX_PINS_PER_COMMAND = 12  # what fits in the command buffer of the firmware
LEGACY_ANALOG_INPUTS = 6  # firmware that does not report its board reads only A0 to A5
LEGACY_DIGITAL_PINS = 14  # and drives only D2 to D13
ADC_READ_US = 56  # one analogRead with the firmware's ADC prescaler of 64
STREAM_MARGIN = 1.5  # spare time for the board's loop and the commands it receives

BOARD_PWM_PINS = {
    "UNO": frozenset((3, 5, 6, 9, 10, 11)),
    "NANO": frozenset((3, 5, 6, 9, 10, 11)),
    "MEGA2560": frozenset((*range(2, 14), 44, 45, 46)),
    "MEGA1280": frozenset((*range(2, 14), 44, 45, 46)),
    "LEONARDO": frozenset((3, 5, 6, 9, 10, 11, 13)),
}

BOARD_ANALOG_PINS = {
    "UNO": {i: (14 + i,) for i in range(6)},
    "NANO": {i: (14 + i,) for i in range(6)},
    "MEGA2560": {i: (54 + i,) for i in range(16)},
    "MEGA1280": {i: (54 + i,) for i in range(16)},
    "LEONARDO": {
        **{i: (18 + i,) for i in range(6)},
        6: (4, 24),
        7: (6, 25),
        8: (8, 26),
        9: (9, 27),
        10: (10, 28),
        11: (12, 29),
    },
}


def _parse_analog_channel(ch: int | str) -> int:
    if isinstance(ch, str):
        s = ch.strip().upper()
        if s.startswith("A"):
            s = s[1:]
        idx = int(s)
    elif isinstance(ch, int) and not isinstance(ch, bool):
        idx = ch
    else:
        raise ValueError(f"[PYDAQ] Invalid analog channel: {ch!r}")
    if not (0 <= idx <= MAX_ANALOG_INPUT):
        raise ValueError(f"[PYDAQ] Analog channel out of range (A0..A{MAX_ANALOG_INPUT}): {ch!r}")
    return idx


def _parse_digital_pin(pin: int | str) -> int:
    if isinstance(pin, str):
        s = pin.strip().upper()
        if s.startswith("D"):
            s = s[1:]
        idx = int(s)
    elif isinstance(pin, int) and not isinstance(pin, bool):
        idx = pin
    else:
        raise ValueError(f"[PYDAQ] Invalid digital pin: {pin!r}")
    if not (MIN_DIGITAL_PIN <= idx <= MAX_DIGITAL_PIN):
        raise ValueError(
            f"[PYDAQ] Digital pin {idx} is invalid or reserved (allowed: D2..D{MAX_DIGITAL_PIN}; D0/D1 are UART)."
        )
    return idx


def _analog_inputs(channels: Sequence[int | str]) -> tuple[int, ...]:
    inputs = tuple(sorted({_parse_analog_channel(ch) for ch in channels}))
    if not inputs:
        raise ValueError("[PYDAQ] At least one analog channel must be specified.")
    if len(inputs) > MAX_ANALOG_CHANNELS:
        raise ValueError(
            f"[PYDAQ] Arduino reads at most {MAX_ANALOG_CHANNELS} analog inputs at once."
        )
    return inputs


def channels_to_mask(channels: Sequence[int | str]) -> int:
    """Convert analog channel indices/names (e.g. [0, 2] or ['A0', 'A2']) into a 6-bit mask.

    Up to A5 each bit is its input. With an input above A5 the board reads the inputs,
    in ascending order, into the first channels (see ``encode_analog_map``).
    """
    inputs = _analog_inputs(channels)
    if inputs[-1] < MAX_ANALOG_CHANNELS:
        return sum(1 << i for i in inputs)
    return (1 << len(inputs)) - 1


def encode_analog_map(channels: Sequence[int | str]) -> bytes | None:
    """Encode ``A:<input>,...\n``, which tells the board what each channel reads, if needed."""
    inputs = _analog_inputs(channels)
    if inputs[-1] < MAX_ANALOG_CHANNELS:
        return None
    return ("A:" + ",".join(map(str, inputs)) + "\n").encode("ascii")


def mask_to_channels(mask: int) -> tuple[int, ...]:
    """Decode a 6-bit channel bitmask into sorted analog channel indices."""
    m = int(mask) & 0x3F
    return tuple(i for i in range(MAX_ANALOG_CHANNELS) if (m >> i) & 1)


def encode_handshake() -> bytes:
    """Return the v2 firmware handshake command."""
    return HANDSHAKE_CMD


def encode_stop() -> bytes:
    """Return the stop-stream and zero-outputs command."""
    return b"0\n"


def encode_start_stream(
    period_us: int, channels: Sequence[int | str], *, adc_divider: int | None = None
) -> bytes:
    """Encode a hardware-timed stream command, with an optional PYDAQ4 ADC divider."""
    period = int(period_us)
    if period < 1:
        raise ValueError(f"[PYDAQ] period_us must be >= 1, got {period_us!r}.")
    mask = channels_to_mask(channels)
    divider = f",{adc_divider}" if adc_divider is not None else ""
    return f"S:{period},{mask}{divider}\n".encode("ascii")


def min_stream_period_us(n_channels, profile="acquisition", board="UNO", *, baud=BAUD_RATE_V2):
    """Conservative admission floors. A baud of None means native USB CDC."""
    if not 1 <= n_channels <= 6:
        raise ValueError("Expected 1 to 6 Arduino channels")
    wire_us = measurement_size(n_channels) * 10 * 1e6 / baud if baud is not None else 0
    minimum = max(100, math.ceil(STREAM_MARGIN * max(wire_us, n_channels * ADC_READ_US)))
    if board == "UNO":
        minimum = max(minimum, (900, 1000, 1100, 1200, 1500, 1500)[n_channels - 1])
    else:
        minimum = max(minimum, math.ceil(2 * wire_us))
    if profile == "prbs":
        # At 500 kbaud keep the sustained limit for scheduled PRBS. A fast link
        # still needs room for queue refills (2 ms per burst of at least 3 commands).
        refill_floor = 3000 if baud == BAUD_RATE_V2 else 1000
        return max(refill_floor, minimum + 100)
    return minimum + {"acquisition": 0, "step": 50}[profile]


def stream_period_us(ts, n_channels, profile="acquisition", board="UNO"):
    period = int(round(ts * 1e6))
    minimum = min_stream_period_us(n_channels, profile, board)
    if period < minimum:
        raise ValueError(
            f"[PYDAQ] ts = {ts:g} s is too short for {n_channels} Arduino channel(s): "
            f"use ts >= {minimum * 1e-6:g} s (at most {1e6 / minimum:.2f} Hz)."
        )
    if period >= 2**30:
        raise ValueError("Arduino stream period exceeds timer range")
    return period


def _format_pin_pairs(
    pin_values: Mapping[int | str, int | float] | Sequence[tuple[int | str, int | float]],
) -> str:
    items = pin_values.items() if isinstance(pin_values, Mapping) else pin_values
    parts: list[str] = []
    for raw_pin, raw_val in items:
        pin = _parse_digital_pin(raw_pin)
        val = max(0, min(255, int(round(raw_val))))
        parts.append(f"{pin}:{val}")
    if len(parts) > MAX_PINS_PER_COMMAND:
        raise ValueError(
            f"[PYDAQ] Arduino drives at most {MAX_PINS_PER_COMMAND} pins in one command."
        )
    return ",".join(parts)


def encode_actuate(
    pin_values: Mapping[int | str, int | float] | Sequence[tuple[int | str, int | float]],
) -> bytes:
    """Encode ``W:<pin>:<val>,...\\n`` with UART protection and 0..255 clamping."""
    pairs = _format_pin_pairs(pin_values)
    if not pairs:
        raise ValueError("[PYDAQ] encode_actuate requires at least one pin:value pair.")
    return f"W:{pairs}\n".encode("ascii")


def encode_poll(
    channels: Sequence[int | str],
    pin_values: Mapping[int | str, int | float]
    | Sequence[tuple[int | str, int | float]]
    | None = None,
) -> bytes:
    """Encode ``P:<ai_mask>[|<pin>:<val>,...]\\n`` for low-latency closed-loop round-trip."""
    mask = channels_to_mask(channels)
    if pin_values:
        pairs = _format_pin_pairs(pin_values)
        if pairs:
            return f"P:{mask}|{pairs}\n".encode("ascii")
    return f"P:{mask}\n".encode("ascii")


def _xor_checksum(data: bytes | bytearray | memoryview) -> int:
    cs = 0
    for b in data:
        cs ^= b
    return cs


class OutputSchedule:
    """Send output changes ahead of time, so the board applies each one at an exact sample.

    ``changes`` is a sequence of ``(sample, {pin: 0..255})`` in increasing order.
    """

    _MAX_AHEAD = 30000  # the board compares samples with a 16-bit counter

    def __init__(self, changes) -> None:
        self._waiting = deque(changes)
        self._on_board: deque[tuple[int, int]] = deque()  # (sample, number of pins)

    def append(self, sample, pins):
        """Add a future change after previously scheduled changes."""
        previous = self._waiting or self._on_board
        if previous and sample <= previous[-1][0]:
            raise ValueError("Arduino output changes must be in increasing sample order.")
        self._waiting.append((sample, pins))

    def replenish(self, changes):
        """Read only enough future changes to refill the device queue."""
        from itertools import islice

        self._waiting.extend(islice(changes, OUTPUT_QUEUE_SIZE - len(self._waiting)))

    def next_commands(self, next_sample: int) -> bytes:
        """Return the changes that fit in the board once samples before ``next_sample`` were received."""
        while self._on_board and self._on_board[0][0] < next_sample:
            self._on_board.popleft()
        free = OUTPUT_QUEUE_SIZE - sum(pins for _, pins in self._on_board)
        commands = b""
        while self._waiting:
            sample, pins = self._waiting[0]
            if len(pins) > free or sample > next_sample + self._MAX_AHEAD:
                break
            commands += f"Q:{sample & 0xFFFF},{_format_pin_pairs(pins)}\n".encode("ascii")
            free -= len(pins)
            self._on_board.append((sample, len(pins)))
            self._waiting.popleft()
        return commands


def build_binary_frame(
    mask: int, seq: int, counts: Sequence[int], late_outputs: bool = False
) -> bytes:
    """Build a valid v2 binary frame (used by tests and simulated hardware)."""
    m = int(mask) & 0x3F
    chs = mask_to_channels(m)
    if len(counts) != len(chs):
        raise ValueError(
            f"[PYDAQ] Count length ({len(counts)}) does not match mask channels ({len(chs)})."
        )
    header = struct.pack("<BH", m | (LATE_OUTPUT_FLAG if late_outputs else 0), int(seq) & 0xFFFF)
    samples = struct.pack(f"<{len(chs)}H", *(max(0, min(65535, int(c))) for c in counts))
    payload = header + samples
    return SYNC_HEADER + payload + bytes((_xor_checksum(payload),))


class BinaryFrameParser:
    """Incremental parser for Arduino v2 binary telemetry frames.

    Handles arbitrary chunk splits, leading/interleaved garbage bytes, invalid
    masks, checksum mismatches, and 16-bit sequence wrap-around drop tracking.
    """

    def __init__(self, vref: float = ADC_VREF, adc_max: float = ADC_MAX) -> None:
        self._buf = bytearray()
        self._scale = float(vref) / float(adc_max)
        self.frames_received: int = 0
        self.dropped_frames: int = 0
        self.checksum_errors: int = 0
        self.last_seq: int | None = None
        self.late_outputs: bool = False

    def reset(self) -> None:
        self._buf.clear()
        self.frames_received = 0
        self.dropped_frames = 0
        self.checksum_errors = 0
        self.last_seq = None
        self.late_outputs = False

    def feed(self, chunk: bytes | bytearray | memoryview) -> list[tuple[int, dict[int, float]]]:
        """Feed raw serial bytes and return all complete, valid ``(seq, {ch: volts})`` frames.

        ``seq`` is the 16-bit counter of the board extended to keep growing after
        65535, so ``seq * ts`` represents only the nominal sample schedule.
        """
        if chunk:
            self._buf.extend(chunk)

        frames: list[tuple[int, dict[int, float]]] = []
        buf = self._buf

        while True:
            idx = buf.find(SYNC_HEADER)
            if idx < 0:
                # Keep trailing 0xAA in case 0x55 arrives in the next chunk
                if buf and buf[-1] == SYNC_BYTE_1:
                    del buf[:-1]
                else:
                    buf.clear()
                break

            if idx > 0:
                del buf[:idx]

            # Need at least sync(2) + mask(1) + seq(2) + checksum(1) = 6 bytes
            if len(buf) < 6:
                break

            mask = buf[2]
            if not mask & 0x3F or mask & ~(0x3F | LATE_OUTPUT_FLAG):
                # Invalid mask: skip first sync byte and resync
                del buf[:1]
                continue

            chs = mask_to_channels(mask)
            frame_len = 6 + 2 * len(chs)
            if len(buf) < frame_len:
                break

            cs = 0
            for i in range(2, frame_len - 1):
                cs ^= buf[i]
            if cs != buf[frame_len - 1]:
                self.checksum_errors += 1
                del buf[:1]
                continue

            seq = struct.unpack_from("<H", buf, 3)[0]
            counts = struct.unpack_from(f"<{len(chs)}H", buf, 5)
            del buf[:frame_len]

            if self.last_seq is not None:
                delta = (seq - self.last_seq) & 0xFFFF
                if delta > 1:
                    self.dropped_frames += delta - 1
                seq = self.last_seq + delta
            self.last_seq = seq
            self.late_outputs |= bool(mask & LATE_OUTPUT_FLAG)
            self.frames_received += 1

            volts = {ch: c * self._scale for ch, c in zip(chs, counts)}
            frames.append((seq, volts))

        return frames


def poll(ser, parser, command: bytes, frame_len=None):
    """Send a ``P:`` command and return ``(raw, frames)``.

    Whatever is left on the line belongs to an earlier answer and is discarded,
    so noise or a late frame never shifts the following readings.
    """
    if getattr(parser, "schedule", None):
        from .arduino_schedule import receive

        return receive(ser, parser.schedule, command)
    ser.reset_input_buffer()
    if isinstance(parser, MeasurementParser):
        parser.check_clock(time.monotonic())
        parser.buf.clear()
        parser.request = 0 if parser.request is None else (parser.request + 1) & 65535
        prefix, sep, pairs = command.rstrip().partition(b"|")
        command = prefix + f",{parser.request}".encode() + sep + pairs + b"\n"
        frame_len = parser.size
    else:
        parser.reset()
    started = time.perf_counter_ns()
    ser.write(command)
    raw = ser.read(frame_len)
    if isinstance(parser, MeasurementParser):
        parser.round_trips.append((time.perf_counter_ns() - started) / 1000)
        if sep:
            parser.commands_sent += 1
        if raw and len(raw) != frame_len:
            parser.rejected += 1
    if not raw and isinstance(parser, MeasurementParser):
        parser.timeouts += 1
    return raw, parser.feed(raw)


def _end_partial_command(port):
    # Even a timeout change calls SetCommState in pySerial on Windows. The Uno
    # USB bridge can leave a stray byte in the firmware's command buffer.
    if platform == "win32" and isinstance(port, SerialBase):
        port.write(b"\n")


def set_read_timeout(port, seconds):
    """Change the timeout between commands, keeping the next command intact."""
    if port.timeout != seconds:
        port.timeout = seconds
        _end_partial_command(port)


def set_link_speed(port, baud):
    """Switch UART speed at a command boundary after the old rate has drained."""
    if port.baudrate != baud:
        port.baudrate = baud
        _end_partial_command(port)


def verify_firmware_v2(ser, attempts: int = 10) -> bool:
    """Stop the board and return ``True`` if it answers ``PYDAQ2.1`` to the ``V\\n`` handshake.

    Repeated traffic every 500 ms can keep the Mega bootloader active.
    Allow a longer first read. Boards that are ready still respond immediately.
    """
    original_timeout = ser.timeout
    try:
        ser.reset_input_buffer()
        ser.reset_output_buffer()
        set_read_timeout(ser, 1.5)
        ser.write(encode_stop())
        for _ in range(attempts):
            ser.write(HANDSHAKE_CMD)
            for _ in range(5):
                line = ser.readline()
                set_read_timeout(ser, HANDSHAKE_TIMEOUT_S)
                if not line:
                    break
                if HANDSHAKE_REPLY in line:
                    ser.pydaq_version = line.strip().partition(b",")[2].decode("ascii", "replace")
                    ser.pydaq4 = ser.pydaq_version == "PYDAQ4.1"
                    return True
        return False
    finally:
        set_read_timeout(ser, original_timeout)


class Measurement(NamedTuple):
    seq: int
    values: dict
    times: tuple  # integer microseconds in requested channel order
    applied: int | None
    applied_us: int | None


def measurement_size(n):
    return 22 + 4 * n


class MeasurementParser:
    """PYDAQ3. First ADC tick plus measured offsets. Only extend verified frames."""

    def __init__(self, session, channels, vref=ADC_VREF, adc_max=ADC_MAX):
        self.session = session
        self.channels = tuple(map(_parse_analog_channel, channels))
        self.mask = channels_to_mask(self.channels)
        self.order = _analog_inputs(self.channels)
        self.size = measurement_size(len(self.order))
        self.layout = struct.Struct(f"<BHIIIBI{2 * len(self.order) - 1}H")
        self.scale = vref / adc_max
        self.buf = bytearray()
        self.last_seq = self.tick = self.origin = self.last_host = None
        self.request = None
        self.round_trips = []
        self.commands_sent = 0
        self.elapsed = self.frames_received = self.dropped_frames = 0
        self.checksum_errors = self.rejected = self.timeouts = self.pauses = 0
        self.late_outputs = self.overflow = False
        self.event = self.event_time = None

    def check_clock(self, now):
        if self.last_host is not None and now - self.last_host >= 2**31 / 1e6:
            self.timeouts += 1
            raise TimeoutError("Ambiguous Arduino clock after extended interruption")

    def feed(self, chunk):
        buf = self.buf
        buf.extend(chunk)
        frames = []
        now = time.monotonic()
        self.check_clock(now)
        while len(buf) >= self.size:
            pos = buf.find(SYNC_HEADER)
            if pos < 0:
                del buf[:-1]
                break
            del buf[:pos]
            if len(buf) < self.size:
                break
            if (buf[2] & 0xBF) != (0x80 | self.mask):
                self.rejected += 1
                del buf[:1]
                continue
            if (
                binascii.crc_hqx(buf[2 : self.size - 2], 65535)
                != struct.unpack_from(">H", buf, self.size - 2)[0]
            ):
                self.checksum_errors += 1
                del buf[:1]
                continue
            mask, seq, session, tick, event, flags, stamp, *fields = self.layout.unpack_from(buf, 2)
            del buf[: self.size]
            if session != self.session or (
                self.request is not None and seq != (self.request & 65535)
            ):
                self.rejected += 1
                continue
            offsets = [0] + fields[: len(self.order) - 1]
            if any(a >= b for a, b in zip(offsets, offsets[1:])):
                self.rejected += 1
                continue
            if self.last_seq is None:
                self.origin = tick
                self.dropped_frames = seq
            else:
                delta = (seq - self.last_seq) & 65535
                dt = (tick - self.tick) & 0xFFFFFFFF
                if not delta or not dt:
                    self.rejected += 1
                    continue
                if delta >= 32768 or dt >= 2**31 or dt <= self.last_offset:
                    self.rejected += 1
                    raise RuntimeError("Ambiguous Arduino sequence or clock discontinuity")
                seq = self.last_seq + delta
                self.dropped_frames += delta - 1
                self.elapsed += dt
            self.tick, self.last_seq, self.last_host = tick, seq, now
            self.last_offset = offsets[-1]
            self.late_outputs |= bool(mask & LATE_OUTPUT_FLAG)
            self.overflow |= bool(flags & 2)
            if flags & 1 and event != self.event:
                self.event = event
                self.event_time = self.elapsed - ((tick - stamp) & 0xFFFFFFFF)
            times = dict(zip(self.order, offsets))
            volts = dict(zip(self.order, (v * self.scale for v in fields[-len(self.order) :])))
            self.frames_received += 1
            frames.append(
                Measurement(
                    seq,
                    volts,
                    tuple(self.elapsed + times[c] for c in self.channels),
                    self.event,
                    self.event_time,
                )
            )
        return frames


class LinkError(RuntimeError):
    """The board runs session firmware, but its reply was lost or mixed on the way."""


def negotiate_timing(ser, channels, pins=(), *, output_only=False, pwm=False, pwm_pins=(), **scale):
    """After the legacy presence check, require an echoed fresh session nonce.

    The current firmware also reports how many analog inputs and digital pins its board
    has. Inputs and pins beyond them, or beyond A5 and D13 on older firmware, are refused
    before the session starts, so nothing reads or drives the wrong pin.
    """
    import secrets

    session = secrets.randbits(32)
    ser.write(f"T:{session}\n".encode())
    reply = ser.readline().strip().split(b",")
    if len(reply) not in (3, 5) or reply[:2] != [b"PYDAQ3", str(session).encode()]:
        if getattr(ser, "pydaq4", False):
            # The presence check already identified PYDAQ4, so an upload would not help.
            raise LinkError(
                "No valid reply from the board. Check the USB cable and connection, then try again."
            )
        raise RuntimeError(
            "PYDAQ3 required for measured time. Upload firmware in Tools > Hardware Setup."
        )
    parser = MeasurementParser(session, channels, **scale)
    parser.board = reply[2].decode("ascii")
    parser.analog_inputs, parser.digital_pins = (
        (int(reply[3]), int(reply[4])) if len(reply) == 5 else (None, None)
    )
    digital = [_parse_digital_pin(p) for p in pins]
    required = digital if pwm else [_parse_digital_pin(p) for p in pwm_pins]
    _check_board(parser, digital, output_only=output_only, pwm_required=required)
    parser.tick_us = 1.0
    if output_only:
        # Direct writes only need the board's pin capabilities, not its sample clock.
        return parser
    if getattr(ser, "pydaq4", False):
        from .arduino_blocks import calibrate_clock

        parser.tick_us = calibrate_clock(ser, session)
    command = encode_analog_map(parser.channels)
    if command:
        ser.write(command)
    return parser


def _check_board(parser, pins, *, output_only=False, pwm_required=()):
    inputs, digital = parser.analog_inputs, parser.digital_pins
    if inputs is None:
        if parser.order[-1] >= LEGACY_ANALOG_INPUTS or any(p >= LEGACY_DIGITAL_PINS for p in pins):
            raise ValueError(
                "[PYDAQ] Upload the current firmware in Tools > Hardware Setup "
                "to use inputs above A5 or pins above D13."
            )
    else:
        if parser.order[-1] >= inputs:
            raise ValueError(
                f"[PYDAQ] {parser.board} has A0 to A{inputs - 1}; "
                f"A{parser.order[-1]} is not available."
            )
        missing = [p for p in pins if p >= digital]
        if missing:
            raise ValueError(
                f"[PYDAQ] {parser.board} has D2 to D{digital - 1}; D{missing[0]} is not available."
            )
    if not output_only and pins:
        aliases = BOARD_ANALOG_PINS.get(parser.board, {})
        pin_set = set(pins)
        for ch in parser.order:
            conflict = next((p for p in aliases.get(ch, ()) if p in pin_set), None)
            if conflict is not None:
                raise ValueError(
                    f"[PYDAQ] On {parser.board}, A{ch} and D{conflict} share the same physical pin; "
                    f"choose a different output pin or input channel."
                )
    if pwm_required:
        pwm_pins = BOARD_PWM_PINS.get(parser.board)
        if pwm_pins is not None:
            non_pwm = [p for p in pwm_required if p not in pwm_pins]
            if non_pwm:
                supported = ", ".join(f"D{p}" for p in sorted(pwm_pins))
                raise ValueError(
                    f"[PYDAQ] D{non_pwm[0]} does not support PWM on {parser.board}; "
                    f"use a PWM pin ({supported})."
                )
