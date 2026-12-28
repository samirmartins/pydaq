"""Keep millisecond simulation steps independent of the Windows tick clock."""

import asyncio
import sys
import time


def new_simulator_loop() -> asyncio.AbstractEventLoop:
    if sys.platform == "win32" and sys.version_info < (3, 13):
        # Older asyncio uses GetTickCount64 and may dispatch a 10 ms timer
        # immediately because it falls inside the clock's 15.6 ms resolution.
        class SimulationLoop(asyncio.ProactorEventLoop):
            def __init__(self) -> None:
                super().__init__()
                self._clock_resolution = time.get_clock_info("perf_counter").resolution

            def time(self) -> float:
                return time.perf_counter()

        return SimulationLoop()
    return asyncio.new_event_loop()
