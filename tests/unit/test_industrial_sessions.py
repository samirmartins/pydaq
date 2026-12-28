"""Exercise safety through the same public session API as the protocols."""

from types import SimpleNamespace

import pytest

from pydaq.backends import (
    BackendSessionContext,
    DeviceCapabilities,
    InterlockChecker,
    SampleReading,
    TagSpec,
)
from pydaq.backends.runner import benchmark_industrial, run_polling_io_experiment
from pydaq.utils.streaming import GrowableChannelBuffer, StopEvent

PV = TagSpec("y", "ir:10", "input")
MV = TagSpec("u", "hr:10", "output", min_eng=0, max_eng=10)
TRIP = TagSpec("trip", "di:0", "input")


def plant(values=()):
    data = iter(values)
    writes = []

    def read(tags):
        value = next(data, 1.0)
        if isinstance(value, Exception):
            raise value
        if isinstance(value, SampleReading):
            return value
        return SampleReading({t.name: value for t in tags}, 0)

    return SimpleNamespace(
        is_connected=True,
        capabilities=lambda: DeviceCapabilities("test", "mem"),
        read_sync=read,
        write_sync=lambda tags, vals: writes.append(vals) or 0.002,
        writes=writes,
        safe_stop=lambda *a: {},
        pre_experiment=lambda *a: {"u": 1.0},
    )


def test_transient():
    b = plant([2.0, OSError(), float("nan"), 3.0, OSError(), OSError(), OSError()])
    with BackendSessionContext(b, [PV], [MV], ts=0.1) as ctx:
        assert ctx.read_step()[0].values["y"] == 2
        for _ in range(2):
            reading, hold = ctx.read_step()
            assert hold and reading.values["y"] == 2
        assert not ctx.read_step()[1]
        ctx.read_step()
        ctx.read_step()
        with pytest.raises(RuntimeError, match="watchdog"):
            ctx.read_step()


def test_interlock():
    b = plant([0.0, 1.0])
    with pytest.raises(RuntimeError, match="tripped"):
        run_polling_io_experiment(
            b,
            [PV],
            [MV],
            [4],
            ts=0.1,
            buffer=GrowableChannelBuffer(["y", "u"]),
            stop_event=StopEvent(),
            interlock=InterlockChecker(TRIP, False),
        )
    assert not b.writes


def test_read_only():
    report = benchmark_industrial(
        plant(), [PV], [MV], duration_s=0.02, period_s=0.005, test_write=False
    )
    assert "control_rtt_ms" not in report


def test_plant():
    from pydaq.industrial_sim.plant_models import FOPDTPlant

    with pytest.raises(ValueError):
        FOPDTPlant(dt=0)
    p = FOPDTPlant(dt=0.1, dead_time=0.2)
    with pytest.raises(ValueError):
        p.write_inputs({"MV_Valve": float("nan")})
    p.write_inputs({"MV_Valve": 5})
    assert p.step()["PV_Process"] == 0 == p.step()["PV_Process"]
    assert p.step()["PV_Process"] > 0
