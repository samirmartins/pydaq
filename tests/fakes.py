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
        A=np.eye(n), B=np.zeros((n, 1)),
        outputs=tuple(int(k[2:]) for k in volts), x0=list(volts.values()),
    )


def first_order(K=1.0, a=0.8, pin=9, ch=0):
    return Plant(A=a, B=(1 - a) * K, inputs=(pin,), outputs=(ch,))


class FakeArduino:
    """Stands in for serial.Serial and behaves like the PyDAQ firmware."""

    def __init__(self, plant=None):
        self.plant = plant
        self.frame = None      # forces every reading (e.g. wrong firmware)
        self.bad = {}          # {reading number: bytes} to corrupt frames
        self.fail_open = False
        self.sent, self.duty, self.reads = [], {}, 0
        self.is_open, self.timeout = False, None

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

    def reset_input_buffer(self):
        pass

    flush = reset_input_buffer

    reset_output_buffer = reset_input_buffer

    def write(self, msg):
        text = msg.decode().strip()
        self.sent.append(text)
        if text == "0":
            self.duty.clear()
            return
        for pair in text.split(","):
            if ":" not in pair:
                continue
            pin, value = map(int, pair.split(":"))
            self.duty[pin] = value
        if self.plant:
            self.plant.latch({p: v / 255 * 5 for p, v in self.duty.items()})

    def readline(self):
        self.reads += 1
        if self.reads in self.bad:
            return self.bad[self.reads]
        if self.frame is not None:
            return self.frame
        counts = [0] * 6
        for ch, volts in (self.plant.read() if self.plant else {}).items():
            counts[ch] = int(round(min(max(volts, 0), 5) / 5 * 1023))
        return (",".join(map(str, counts)) + "\r\n").encode()


class _Channels:
    def __init__(self):
        self.names, self.config = [], {}

    def add(self, names, **config):
        self.names += names.split(",")
        self.config = config

    add_ai_voltage_chan = add_ao_voltage_chan = add


def _index(name):
    return int(name.rsplit("/", 1)[-1][2:])


class FakeTask:
    def __init__(self, *args):
        self.ai_channels, self.ao_channels = _Channels(), _Channels()
        board.tasks.append(self)

    def read(self):
        state = board.plant.read() if board.plant else {}
        values = [float(state.get(_index(n), 0.0)) for n in self.ai_channels.names]
        return values[0] if len(values) == 1 else values

    def write(self, value, **kwargs):
        board.written.append(value)
        values = np.atleast_1d(value)
        if board.plant:
            board.plant.latch({_index(n): v for n, v in zip(self.ao_channels.names, values)})

    def close(self):
        board.closed += 1

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class _PhysicalChannels(list):
    """Iterates over objects with .name and exposes .channel_names, like nidaqmx."""

    def __init__(self, names):
        super().__init__(SimpleNamespace(name=n) for n in names)
        self.channel_names = [c.name for c in self]


class FakeDevice:
    product_category = "USBDAQ"
    product_type = "USB-FAKE"

    def __init__(self, name="Dev1"):
        self.name = name
        self.ai_physical_chans = _PhysicalChannels(f"{name}/ai{i}" for i in range(4))
        self.ao_physical_chans = _PhysicalChannels(f"{name}/ao{i}" for i in range(2))


class Board:
    def reset(self):
        self.plant, self.written, self.tasks, self.closed = None, [], [], 0
        self.devices = [FakeDevice("Dev1")]


board = Board()
board.reset()


def install_nidaqmx():
    """Replace only what touches the driver; constants and errors stay real."""
    import nidaqmx
    import nidaqmx.system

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
