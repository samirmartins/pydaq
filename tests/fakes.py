"""Simulated hardware: discrete plant, Arduino (.ino firmware), NI-DAQ and clock."""

import threading
import time
from collections import deque
from types import SimpleNamespace

import numpy as np
import serial

_real_sleep = time.sleep


class Plant:
    """x[k+1] = A x[k] + B u[k-delay+1]. Readings are the state itself, in volts.

    `inputs` are Arduino pins (or ao indexes) and `outputs` are the channels read back.
    """

    def __init__(self, A=0.0, B=0.0, inputs=(9,), outputs=(0,), x0=0.0, delay=1):
        self.A = np.atleast_2d(np.asarray(A, float))
        n = len(self.A)
        self.B = np.asarray(B, float).reshape(n, len(inputs))
        self.inputs, self.outputs = inputs, outputs
        self.x = np.broadcast_to(np.asarray(x0, float), (n,)).copy()
        self.held = np.zeros(len(inputs))
        self.pipe = deque([np.zeros(len(inputs))] * (delay - 1))

    def latch(self, volts):
        """Advance one period with the held input, then hold the new one."""
        self.pipe.append(self.held)
        self.x = self.A @ self.x + self.B @ self.pipe.popleft()
        self.held = np.array([volts.get(i, 0.0) for i in self.inputs], float)

    def read(self):
        return dict(zip(self.outputs, self.x))


def constant(**volts):
    """Plant that only returns fixed voltages: constant(ch0=2.5, ch2=1.0)."""
    n = len(volts)
    return Plant(
        A=np.eye(n),
        B=np.zeros((n, 1)),
        outputs=tuple(int(k[2:]) for k in volts),
        x0=list(volts.values()),
    )


def first_order(K=1.0, a=0.8, pin=9, ch=0):
    return Plant(A=a, B=(1 - a) * K, inputs=(pin,), outputs=(ch,))


class FakeArduino:
    """Stands in for serial.Serial and behaves like the PyDAQ v2 (and legacy) firmware."""

    def __init__(self, plant=None):
        self.plant = plant
        self.frame = None  # forces every reading (e.g. wrong firmware)
        self.bad = {}  # {reading number: bytes} to corrupt frames
        self.lost = ()  # numbers of the stream frames that never reach the computer
        self.command_delay = 0  # samples that a command takes to reach a board that is streaming
        self.late_output = False
        self.fail_open = False
        self.legacy_firmware = False
        self.timing_supported = True
        self.board = (
            "UNO,6,20"  # name, analog inputs and digital pins it reports; "UNO" for older firmware
        )
        self.inputs = None  # inputs read into the channels of the frame, set by A:
        self.session = self.event = None
        self.jitter = {}
        self.sent, self.duty, self.reads = [], {}, 0
        self.is_open, self.timeout, self.write_timeout = False, None, None
        self.baudrate = 500000
        self._rx_buf = bytearray()
        self._stream_mask = 0
        self._stream_period_us = 1000
        self._seq = 0
        self._pending_lines = deque()
        self._queue = deque()  # (sample, pin, value) applied by the board itself
        self._cable = deque()  # (sample of arrival, command)

    def __call__(self, *args, **kwargs):
        if args:
            self.port = args[0]
            self.open()
        return self

    def open(self):
        if self.fail_open:
            raise serial.SerialException("port busy")
        self.is_open = True

    def isOpen(self):
        return self.is_open

    def close(self):
        self.is_open = False
        self._stream_mask = 0

    def reset_input_buffer(self):
        self._rx_buf.clear()
        self._pending_lines.clear()

    flush = reset_input_buffer
    reset_output_buffer = reset_input_buffer

    @property
    def in_waiting(self):
        return len(self._rx_buf)

    def _current_counts(self):
        counts = [0] * 16
        for ch, volts in (self.plant.read() if self.plant else {}).items():
            counts[ch] = int(round(min(max(volts, 0), 5) / 5 * 1023))
        return [counts[i] for i in self.inputs] if self.inputs else counts

    def _make_v2_frame(self, mask):
        from pydaq.utils.arduino_protocol import build_binary_frame, mask_to_channels

        self.reads += 1
        if self.reads in self.bad:
            if self._stream_mask:
                self._tick()
            self._seq = (self._seq + 1) & 0xFFFF  # the board counts it, but it arrives corrupted
            return self.bad[self.reads]
        if self.frame is not None:
            return self.frame
        while self._stream_mask and self._seq in self.lost:
            self._tick()
            self._seq += 1
        event = self.event
        if self._stream_mask:
            self._tick()
        counts = self._current_counts()
        chs = mask_to_channels(mask)
        frame = build_binary_frame(mask, self._seq, [counts[c] for c in chs], self.late_output)
        if self.session is not None:
            import binascii
            import struct

            tick = 10000 + self._seq * self._stream_period_us + self.jitter.get(self._seq, 0)
            index, stamp = event or (0, 0)
            payload = struct.pack(
                "<BHIIIBI",
                mask | 128 | (64 if self.late_output else 0),
                self._seq & 65535,
                self.session,
                tick & 0xFFFFFFFF,
                index,
                int(event is not None),
                stamp & 0xFFFFFFFF,
            )
            payload += b"".join(struct.pack("<H", 60 * i) for i in range(1, len(chs)))
            payload += frame[5:-1]
            frame = b"\xaa\x55" + payload + struct.pack(">H", binascii.crc_hqx(payload, 65535))
        self._seq += 1
        return frame

    def _tick(self):
        """One sample of the stream: commands that arrive, outputs that are due, then the plant."""
        while self._cable and self._cable[0][0] <= self._seq:
            self._execute(self._cable.popleft()[1])
        while self._queue and self._queue[0][0] <= self._seq:
            sample, pin, value = self._queue.popleft()
            self.event = (sample, self._seq * self._stream_period_us + 10100)
            self.late_output |= sample < self._seq
            self.duty[pin] = value
        if self.plant:
            self.plant.latch({p: v / 255 * 5 for p, v in self.duty.items()})

    def _apply_pairs(self, pairs_str):
        for pair in pairs_str.split(","):
            if ":" not in pair:
                continue
            pin, value = map(int, pair.split(":"))
            self.duty[pin] = value
        if self.plant and not self._stream_mask:
            self.plant.latch({p: v / 255 * 5 for p, v in self.duty.items()})

    def write(self, msg):
        for text in msg.decode().split():
            self.sent.append(text)
            if self._stream_mask and self.command_delay and text != "0":
                self._cable.append((self._seq + self.command_delay, text))
            else:
                self._execute(text)

    def _execute(self, text):
        if text.startswith("T:"):
            if self.timing_supported:
                self.session = int(text[2:])
                self.event = None
                self._seq = 0
                self.inputs = None
                self._pending_lines.append(f"PYDAQ3,{self.session},{self.board}\n".encode())
            return
        if text == "V":
            if self.frame is not None:
                self._pending_lines.append(self.frame)
            elif not self.legacy_firmware:
                self._pending_lines.append(b"PYDAQ2.1\r\n")
            else:
                self._pending_lines.append(b"0,0,0,0,0,0\r\n")
            return
        if text.startswith("A:") and self.board.count(",") == 2:
            self.inputs = [int(i) for i in text[2:].split(",")]
            return
        if text == "0":
            self.session = None
            self.inputs = None
            self._stream_mask = 0
            self.duty.clear()
            self._rx_buf.clear()
            self._queue.clear()
            self.late_output = False
            self._cable.clear()
            return
        if text.startswith("S:"):
            parts = text[2:].split(",")
            self._stream_period_us = int(parts[0])
            self._stream_mask = int(parts[1]) & 0x3F
            self._seq = 0
            return
        if text.startswith("Q:"):
            sample, pairs = text[2:].split(",", 1)
            for pair in pairs.split(","):
                pin, value = map(int, pair.split(":"))
                self._queue.append((int(sample), pin, value))
            assert len(self._queue) <= 128, "the board only keeps 128 output changes"
            return
        if text.startswith("W:"):
            if self.session is not None:
                self.event = (self._seq - 1, 10100 + (self._seq - 1) * self._stream_period_us)
            self._apply_pairs(text[2:])
            return
        if text.startswith("P:"):
            body = text[2:]
            if "|" in body:
                mask_s, pairs_s = body.split("|", 1)
                self._apply_pairs(pairs_s)
            else:
                mask_s = body
            if "," in mask_s:
                mask_s, request = mask_s.split(",")
                self._seq = int(request)
                if "|" in body:
                    self.event = (self._seq, 9996 + self._seq * self._stream_period_us)
            mask = int(mask_s) & 0x3F
            if mask:
                self._rx_buf.extend(self._make_v2_frame(mask))
            return
        self._apply_pairs(text)

    def read(self, size=1):
        size = max(1, int(size))
        if self._stream_mask and len(self._rx_buf) < size:
            # Generate enough streaming frames to satisfy requested bytes
            while len(self._rx_buf) < size:
                self._rx_buf.extend(self._make_v2_frame(self._stream_mask))
        out = bytes(self._rx_buf[:size])
        del self._rx_buf[:size]
        return out

    def readline(self):
        self.reads += 1
        if self.reads in self.bad:
            return self.bad[self.reads]
        if self.frame is not None:
            return self.frame
        if self._pending_lines:
            return self._pending_lines.popleft()
        return b""  # like the firmware v2, says nothing by itself


class _Channels:
    def __init__(self):
        self.names, self.config = [], {}

    def add(self, names, **config):
        self.names += names.split(",")
        self.config = config

    add_ai_voltage_chan = add_ao_voltage_chan = add

    def __iter__(self):
        for name in self.names:
            yield SimpleNamespace(
                name=name,
                ai_term_cfg=self.config.get("terminal_config"),
                ai_min=self.config.get("min_val", -10.0),
                ai_max=self.config.get("max_val", 10.0),
            )


def _index(name):
    return int(name.rsplit("/", 1)[-1][2:])


class _FakeTiming:
    @property
    def samp_clk_rate(self):
        return self.rate

    def __init__(self, task):
        self._task = task
        self.rate = None
        self.sample_mode = None
        self.samps_per_chan = None
        self.configured = False

    def cfg_samp_clk_timing(
        self, rate, source="", active_edge=None, sample_mode=None, samps_per_chan=1000
    ):
        if self._task.ao_channels.names and not board.ao_hw_timed:
            from nidaqmx.errors import DaqError

            raise DaqError(
                "Requested value is not a supported value for this property (AO hardware timing unsupported).",
                -200077,
            )
        self.source = source
        self.rate = float(rate)
        self.sample_mode = sample_mode
        self.samps_per_chan = int(samps_per_chan)
        self.configured = True


class _FakeStartTrigger:
    def __init__(self):
        self.source = None

    def cfg_dig_edge_start_trig(self, trigger_source, trigger_edge=None):
        self.source = trigger_source


class FakeTask:
    avail_samp_per_chan = 0

    @property
    def curr_read_pos(self):
        return self._read_pos

    def __init__(self, *args):
        self.ai_channels, self.ao_channels = _Channels(), _Channels()
        self._read_pos = 0
        self.timing = _FakeTiming(self)
        self.triggers = SimpleNamespace(start_trigger=_FakeStartTrigger())
        self.started = False
        self._ao_buffer = None
        self._ao_cursor = 0
        board.tasks.append(self)

    @property
    def in_stream(self):
        return self

    out_stream = in_stream

    def start(self):
        self.started = True

    def stop(self):
        self.started = False

    @property
    def total_samp_per_chan_generated(self):
        return self._ao_buffer.shape[-1]

    def is_task_done(self):
        return True

    def read(self, number_of_samples_per_channel=None, timeout=10.0):
        if number_of_samples_per_channel is None:
            state = board.plant.read() if board.plant else {}
            values = [float(state.get(_index(n), 0.0)) for n in self.ai_channels.names]
            return values[0] if len(values) == 1 else values

        # The driver blocks without the GIL until the samples exist. Yield it too, or a
        # thread reading in a loop starves the Qt thread.
        _real_sleep(0)
        n = int(number_of_samples_per_channel)
        self._read_pos += n
        n_ch = len(self.ai_channels.names)
        # If an AO task on this board buffered a waveform, step the plant per sample
        ao_wave = getattr(board, "_active_ao_wave", None)
        ao_names = getattr(board, "_active_ao_names", None)
        if n_ch == 1:
            ch_idx = _index(self.ai_channels.names[0])
            out = []
            for _ in range(n):
                if ao_wave is not None and getattr(board, "_active_ao_repeats", False):
                    board._active_ao_cursor %= ao_wave.shape[-1]
                if ao_wave is not None and board._active_ao_cursor < ao_wave.shape[-1]:
                    cur = board._active_ao_cursor
                    board._active_ao_cursor += 1
                    if board.plant and ao_names:
                        if ao_wave.ndim == 1:
                            board.plant.latch({_index(ao_names[0]): float(ao_wave[cur])})
                        else:
                            board.plant.latch(
                                {
                                    _index(name): float(ao_wave[i, cur])
                                    for i, name in enumerate(ao_names)
                                }
                            )
                state = board.plant.read() if board.plant else {}
                out.append(float(state.get(ch_idx, 0.0)))
            return out

        out = [[] for _ in range(n_ch)]
        ch_indices = [_index(name) for name in self.ai_channels.names]
        for _ in range(n):
            if ao_wave is not None and board._active_ao_cursor < ao_wave.shape[-1]:
                cur = board._active_ao_cursor
                board._active_ao_cursor += 1
                if board.plant and ao_names:
                    if ao_wave.ndim == 1:
                        board.plant.latch({_index(ao_names[0]): float(ao_wave[cur])})
                    else:
                        board.plant.latch(
                            {
                                _index(name): float(ao_wave[i, cur])
                                for i, name in enumerate(ao_names)
                            }
                        )
            state = board.plant.read() if board.plant else {}
            for i, ci in enumerate(ch_indices):
                out[i].append(float(state.get(ci, 0.0)))
        return out

    def write(self, value, **kwargs):
        arr = np.asarray(value, dtype=float)
        per_channel = (
            arr.shape[-1] if arr.ndim == 2 or len(self.ao_channels.names) == 1 and arr.ndim else 1
        )
        if self.timing.configured and per_channel < 2:
            from nidaqmx.errors import DaqError

            raise DaqError(
                "Generation cannot be started because the selected buffer size is too small.",
                -200609,
            )
        board.written.append(value)
        if self.timing.configured and (
            arr.ndim == 2 or (arr.ndim == 1 and len(self.ao_channels.names) == 1 and arr.size > 1)
        ):
            # Buffered hardware-timed AO write
            self._ao_buffer = arr
            board._active_ao_wave = arr
            board._active_ao_names = list(self.ao_channels.names)
            board._active_ao_cursor = 0
            board._active_ao_repeats = (
                getattr(self.timing.sample_mode, "name", None) == "CONTINUOUS"
            )
            board.ao_now.update(zip(self.ao_channels.names, np.atleast_2d(arr)[:, -1].tolist()))
            return arr.shape[-1]
        values = np.atleast_1d(arr)
        board.ao_now.update(zip(self.ao_channels.names, values.tolist()))
        if board.plant:
            board.plant.latch({_index(n): float(v) for n, v in zip(self.ao_channels.names, values)})
        return 1

    def close(self):
        self.started = False
        if (
            self._ao_buffer is not None
            and getattr(board, "_active_ao_wave", None) is self._ao_buffer
        ):
            board._active_ao_wave = None
            board._active_ao_names = None
            board._active_ao_cursor = 0
            board._active_ao_repeats = False
        board.closed += 1

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FakeReader:
    """Like nidaqmx.stream_readers.AnalogMultiChannelReader, fills an array of the right shape."""

    def __init__(self, in_stream):
        self.task = in_stream

    def read_one_sample(self, data, timeout=10):
        assert data.shape == (len(self.task.ai_channels.names),) and data.dtype == np.float64
        data[:] = self.task.read()


class FakeWriter:
    def __init__(self, out_stream):
        self.task = out_stream

    def write_one_sample(self, data, timeout=10):
        assert data.shape == (len(self.task.ao_channels.names),) and data.dtype == np.float64
        self.task.write(data.tolist() if data.size > 1 else float(data[0]))


class _PhysicalChannels(list):
    """Iterates over objects with .name and exposes .channel_names, like nidaqmx."""

    def __init__(self, names):
        super().__init__(SimpleNamespace(name=n) for n in names)
        self.channel_names = [c.name for c in self]


class FakeDevice:
    is_simulated = True
    ai_simultaneous_sampling_supported = True
    product_category = "USBDAQ"
    product_type = "USB-FAKE"

    def __init__(self, name="Dev1"):
        from nidaqmx.constants import TerminalConfiguration as Terminal

        self.name = name
        self.ai_physical_chans = _PhysicalChannels(f"{name}/ai{i}" for i in range(4))
        for channel in self.ai_physical_chans:
            channel.ai_term_cfgs = board.ai_term_cfgs.get(
                channel.name, [Terminal.DIFF, Terminal.RSE, Terminal.NRSE]
            )
        self.ao_physical_chans = _PhysicalChannels(f"{name}/ao{i}" for i in range(2))


class Board:
    def reset(self):
        self.plant, self.written, self.tasks, self.closed = None, [], [], 0
        self.ai_term_cfgs = {}
        self.devices = [FakeDevice("Dev1")]
        self.ao_hw_timed = True
        self.ao_now = {}  # voltage each analog output holds
        self._active_ao_wave = None
        self._active_ao_names = None
        self._active_ao_cursor = 0
        self._active_ao_repeats = False


board = Board()
board.reset()


def install_nidaqmx():
    """Replace only what touches the driver; constants and errors stay real."""
    import nidaqmx
    import nidaqmx.stream_readers
    import nidaqmx.stream_writers
    import nidaqmx.system

    nidaqmx.stream_readers.AnalogMultiChannelReader = FakeReader
    nidaqmx.stream_writers.AnalogMultiChannelWriter = FakeWriter

    class System:
        @staticmethod
        def local():
            return SimpleNamespace(devices=board.devices)

    nidaqmx.Task = FakeTask
    nidaqmx.system.System = nidaqmx.system.system.System = System
    nidaqmx.system.Device = nidaqmx.system.device.Device = FakeDevice


class Clock:
    """Virtual time: only sleeps in acquisition threads move the clock."""

    def __init__(self):
        self.now = 0.0

    def perf_counter(self):
        return self.now

    def sleep(self, seconds):
        if threading.current_thread() is threading.main_thread():
            _real_sleep(0.0005)
        else:
            self.now += seconds
            _real_sleep(0)
