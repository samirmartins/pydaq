"""Linux serial loopback with an independent RTU slave, including CRC and framing."""

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from pydaq.backends import TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig


def frame(payload):
    crc = 65535
    for byte in payload:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return payload + crc.to_bytes(2, "little")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux PTY")
def test_serial(monkeypatch):
    import serial
    from serial.serialposix import Serial

    monkeypatch.setattr(serial, "Serial", Serial)
    import select

    master, slave = os.openpty()
    seen = []

    def respond():
        for _ in range(4):
            if not select.select([master], [], [], 2)[0]:
                return
            data = os.read(master, 256)
            seen.append(data)
            os.write(master, frame(bytes([1, 4, 2, 0, 42])))

    try:
        with ModbusBackend(
            ModbusConfig(transport="rtu", serial_port=os.ttyname(slave), timeout_s=0.5, retries=0)
        ) as b:
            tag = TagSpec("pv", "ir:10", "input", metadata={"data_type": "uint16"})
            thread = threading.Thread(target=respond)
            thread.start()
            with ThreadPoolExecutor(2) as pool:
                assert (
                    list(pool.map(lambda _: b.read_sync([tag]).values["pv"], range(4))) == [42] * 4
                )
            thread.join(2)
            assert seen == [frame(bytes([1, 4, 0, 10, 0, 1]))] * 4
    finally:
        os.close(master)
        os.close(slave)
