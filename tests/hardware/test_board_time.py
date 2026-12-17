"""Explicit opt-in. Uno with A0 at 5 V, all other pins unloaded."""
import binascii
import os
import struct
import time

import pytest
import serial

pytestmark = pytest.mark.hardware


@pytest.fixture
def uno():
    port = os.getenv("PYDAQ_UNLOADED_UNO")
    if not port:
        pytest.skip("Set PYDAQ_UNLOADED_UNO only for the specified wiring")
    with serial.Serial(port, 500000, timeout=1) as board:
        time.sleep(2)
        try:
            board.write(b"0\nT:123\n")
            assert board.readline().strip() == b"PYDAQ3,123,UNO"
            yield board
        finally:
            board.write(b"0\n")


def test_wire_layout(uno):
    uno.write(b"Q:0,9:127,10:127\nS:5000,5\n")
    for i in range(2):
        raw = uno.read(30)
        assert raw[:2] == b"\xaa\x55"
        assert int.from_bytes(raw[-2:], "big") == binascii.crc_hqx(raw[2:-2], 65535)
        mask, seq, session, tick, event, flags, stamp, offset, a0, _ = struct.unpack("<BHIIIBIHHH", raw[2:-2])
        assert (mask, seq, session, event, flags) == (133, i, 123, 0, i)
        assert 0 < offset < 5000 and a0 >= 1000
        if i:
            assert 0 < (tick - stamp) % 2**32 < 5000
