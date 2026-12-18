"""Exercise the shipped sketch against a deterministic serial peer, without a USB port."""

import ctypes
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture(scope="module")
def firmware(tmp_path_factory):
    if not shutil.which("g++"):
        pytest.skip("native sketch tests require g++")
    root = Path(__file__).resolve().parents[2]
    target = tmp_path_factory.mktemp("avr") / "board.so"
    subprocess.run(["g++", "-shared", "-fPIC", "-x", "c++",
                    "-I", str(root / "tests/avr"), str(root / "pydaq/arduino_code/arduino_code.ino"),
                    "-o", str(target)], check=True)
    return ctypes.CDLL(str(target))


class Port:
    timeout = .1
    is_open = True

    def __init__(self, firmware):
        self.firmware = firmware
        self.rx = b""
        self.write(b"0\n")

    def write(self, command, dt=0):
        buf = ctypes.create_string_buffer(4096)
        size = self.firmware.step(dt, command, buf)
        self.rx += buf.raw[:size]
        return len(command)

    def read(self, n):
        result, self.rx = self.rx[:n], self.rx[n:]
        return result

    def readline(self):
        return self.read(len(self.rx))

    def reset_input_buffer(self):
        self.rx = b""


def test_extension(firmware):
    port = Port(firmware)
    port.write(b"H\n")
    assert port.readline() == b"PYDAQ3-S1\n"


def test_queue_faults_and_stop(firmware):
    from pydaq.utils.arduino_schedule import packet, confirm
    from pydaq.utils.arduino_protocol import negotiate_timing
    port = Port(firmware)
    for failure in ("overflow", "underrun", "stop", "CRC"):
        s = negotiate_timing(port, [0]).session
        port.write(packet("G", s, 0, "000003E808000000065"))
        block = packet("B", s, 0, "080" * 32)
        if failure == "CRC":
            port.write(block.replace(b"080", b"081"))
            with pytest.raises(RuntimeError, match="invalid"):
                confirm(port, s, 0)
        elif failure == "overflow":
            port.write(block)
            port.write(packet("B", s, 32, "080" * 32))
            port.write(packet("B", s, 64, "080"))
            with pytest.raises(RuntimeError, match="overflow"):
                confirm(port, s, 0)
        else:
            port.write(packet("B", s, 0, "080" * (2 if failure == "stop" else 1)))
            port.write(packet("R", s, 0))
            confirm(port, s, 0)
            assert firmware.pin(9) == 255
            if failure == "stop":
                port.write(b"0\n", 1000)
                assert not port.rx
            else:
                port.write(b"", 1000)
                with pytest.raises(RuntimeError, match="underrun"):
                    confirm(port, s, 1)
        assert firmware.pin(9) == 0


@pytest.mark.parametrize("fault", ["late", "stale", "duplicate", "disconnect"])
def test_feedback_watchdog(firmware, fault):
    from pydaq.utils.arduino_schedule import packet, confirm
    from pydaq.utils.arduino_protocol import negotiate_timing
    port = Port(firmware)
    parser = negotiate_timing(port, [1, 0])
    s = parser.session
    port.write(packet("C", s, 0, "0000271003"))
    assert parser.feed(port.read(parser.size))[0].times == (56, 0)
    cmd = packet("A", s, 0, "9FF")
    port.write(cmd)
    confirm(port, s, 0)
    assert firmware.pin(9) == 255
    if fault == "duplicate":
        port.write(cmd)
    else:
        port.write(b"", 9888)
        assert parser.feed(port.read(parser.size))[0].applied == 0
        if fault == "disconnect":
            port.write(b"", 10000)
        elif fault == "late":
            port.write(packet("A", s, 1, "901"), 10000)
        else:
            port.write(cmd)
    with pytest.raises(RuntimeError, match="deadline|invalid"):
        confirm(port, s, 1)
    assert firmware.pin(9) == 0
