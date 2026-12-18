"""Independent wire vectors for the PYDAQ4 continuous stream."""
import struct
from binascii import crc_hqx

import pytest

from pydaq.utils.arduino_blocks import BlockParser


def block(seq=0, tick=0xfffffff0, status=0, session=42):
    header = struct.pack("<IIIH4B", session, seq, tick, 40, 5, 2, status, 1)
    payload = header + struct.pack("<4H", 1023, 0, 100, 300)
    return b"\xd4\x4b" + payload + struct.pack(">H", crc_hqx(payload, 65535))


def test_split_and_join_across_rollover_in_requested_channel_order():
    p = BlockParser(42, [2, 0], 40)
    assert p.feed(block()[:7]) == []
    frames = p.feed(block()[7:] + block(2, 64))
    assert [f.seq for f in frames] == list(range(4))
    assert [f.times for f in frames] == [(20, 0), (60, 40), (100, 80), (140, 120)]
    assert frames[0].values == {0: 5., 2: 0.}
    assert p.high_water == 1


@pytest.mark.parametrize("bad", [block(3, 104), block(), block(2, 80), block(2, 64, 1),
                                 block(2, 64, session=41), block(2, 64)[:-1] + b"x"])
def test_bad_block_never_creates_a_valid_nominal_timeline(bad):
    p = BlockParser(42, [0, 2], 40)
    p.feed(block())
    with pytest.raises(RuntimeError):
        p.feed(bad)
    assert p.rejected or p.overflow or p.checksum_errors or p.dropped_frames
    assert p.frames_received == 2
