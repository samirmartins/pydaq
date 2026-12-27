"""Host side of the firmware-scheduled control loop."""

import gc
from types import SimpleNamespace

from pydaq.utils.arduino_schedule import enable, suspend


class _ScheduledBoard:
    timeout = 1.0

    def __init__(self):
        self.sent = []

    def write(self, data):
        self.sent.append(data)

    def readline(self):
        return b"PYDAQ3-S1\r\n"


def test_control_keeps_objects_created_before_it_out_of_full_collections():
    # A full collection paused a 170 Hz Mega session for 23 ms after about 75 s.
    board = _ScheduledBoard()
    clock = SimpleNamespace(requested=0.005, tick_us=1.0, parser=SimpleNamespace())
    try:
        enable(board, clock)
        assert gc.get_freeze_count() > 0
        clock.active = True
        suspend(board, clock)
        assert gc.get_freeze_count() == 0
    finally:
        gc.unfreeze()


def test_stopping_before_the_first_cycle_releases_the_frozen_objects():
    board = _ScheduledBoard()
    clock = SimpleNamespace(requested=0.005, tick_us=1.0, parser=SimpleNamespace())
    try:
        enable(board, clock)
        suspend(board, clock)  # never active: nothing to stop on the board
        assert gc.get_freeze_count() == 0 and board.sent == [b"H\n"]
    finally:
        gc.unfreeze()
