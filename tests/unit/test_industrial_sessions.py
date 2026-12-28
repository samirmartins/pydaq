"""Exercise safety through the same public session API as the protocols."""

from types import SimpleNamespace

import numpy as np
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


def test_hold_and_offset():
    from pydaq.backends import QualityCode
    from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis
    from pydaq.pid_control import PIDControl

    b = plant([4.0, 4.0, SampleReading({"y": 9.0}, 1, qualities={"y": QualityCode.BAD})])
    pid = PIDControl(Kp=0.3, Ki=0.1, Kd=0.1, setpoint=4.0, period=0.1)
    pid.pid_control_backend(b, PV, MV)
    assert pid.feedback_value == 4 and pid.previous_feedback == 4
    good = pid.update_plot_backend()
    assert 0 <= pid.measurement_time <= pid.control_time
    assert pid.update_plot_backend() == good and len(b.writes) == 1
    assert np.isnan(pid.control_time)
    pid.close_backend()
    with pytest.raises(RuntimeError):
        pid.pid_control_backend(plant([float("nan")]), PV, MV)
    assert pid._backend_ctx is None
    d = DataDrivenControl(
        rho=[0.5, -0.2], beta=create_default_ncbt_basis()[:2], setpoint=4.0, period=0.1
    )
    b = plant([4.0, OSError()])
    d.data_driven_control_backend(b, PV, MV, u0=2, y0=4)
    assert d.update_plot_backend() == (4, 0, 4, 2)
    assert 0 <= d.measurement_time <= d.control_time
    assert d.update_plot_backend() == (4, 0, 4, 2) and len(b.writes) == 1
    assert np.isnan(d.control_time)
    d.close_backend()


def test_generation(tmp_path):
    from pydaq.signal_generation import SignalGeneration

    s = SignalGeneration(ts=0.01, save=True)
    b = plant()
    for signal in ([1, 12], [1, float("nan")], [[1, 2]], []):
        s.data = signal
        with pytest.raises(ValueError):
            s.signal_generation_backend(b, [MV])
        assert not b.writes
    path = tmp_path / "data.dat"
    path.touch()
    s.path = str(path)
    s.data = [[2], [3]]
    s.signal_generation_backend(b, [MV, TagSpec("other", "hr:12", "output", min_eng=0, max_eng=10)])
    assert len(s.time_var["u"]) == 2 and s.saved_time_file.is_file()
    assert b.writes[-1] == {"u": 3, "other": 3}


def test_lqr(tmp_path):
    from pydaq.lqr_control import LQRControl

    c = LQRControl(ts=0.01, session_duration=0.03, save=True)
    c.path = str(tmp_path)
    c.A = c.B = c.Q = c.R = c.C = [[1.0]]
    c.D = [[0]]
    c.use_reference = True
    c.x_ref = [1, 2, 3]
    c.u_eq = [6]
    c.lqr_control_backend(plant(), [PV], [MV])
    assert c.error_h["y"] == [0, -1, -2, -2]
    assert c.input_h["u"][1] > 6
    for f in ("states", "control", "output", "error", "time"):
        assert (c.saved_path / (f + ".dat")).is_file()
    c.Q = [[0, 0]]
    with pytest.raises(ValueError):
        c.lqr_control_backend(plant(), [PV], [MV])


def test_industrial_live_and_static():
    from pydaq.system_identification import SystemIdentification
    from pydaq.utils.live_identification import LiveExcitation, LiveHistory

    s = SystemIdentification(ts=0.01, session_duration=1, ao_min=0, ao_max=8)
    b = plant()
    s._industrial_io = (b, [PV], [MV], None)
    stop = StopEvent()
    with LiveHistory() as h:

        def read(tags):
            if h.count == 3:
                stop.set()
            return SampleReading({"y": 3}, 0)

        b.read_sync = read
        s._live_worker_backend(h, stop, LiveExcitation([1, 2], 0.01, None))
        assert len(b.writes) == 3 and h.count == 3
    with LiveHistory() as h:
        sweep = SimpleNamespace(current=4.0, period=0.01, ready=False, done=False)

        def observe(*args):
            sweep.done = True

        sweep.observe = observe
        s._static_worker_backend(h, StopEvent(), sweep)
        assert h.count == 1 and b.writes[-1] == {"u": 4.0}


@pytest.mark.parametrize(
    "error,match",
    [
        ("no_matrix", "Set LQR matrices"),
        ("riccati", "Riccati"),
        ("reference", "reference"),
        ("nonfinite", "finite Q"),
    ],
)
def test_lqr_invalid_industrial_design_never_writes(error, match):
    from pydaq.lqr_control import LQRControl

    c = LQRControl(ts=0.01, session_duration=0.05, save=False)
    c.A = c.B = c.C = c.Q = c.R = [[1.0]]
    c.D = [[0.0]]
    x_eq = [1]
    if error == "no_matrix":
        c.C = None
    elif error == "riccati":
        c.A, c.B = [[1.2]], [[0.0]]
    elif error == "reference":
        x_eq = [float("nan")]
    else:
        c.Q = [[float("nan")]]
    b = plant()
    with pytest.raises(ValueError, match=match):
        c.lqr_control_backend(b, [PV], [MV], x_eq=x_eq)
    assert not b.writes


def test_lqr_holds_confirmed_mv_after_invalid_scan():
    from pydaq.backends import QualityCode
    from pydaq.lqr_control import LQRControl

    c = LQRControl(ts=0.01, session_duration=0.03, save=False, plot_mode="no")
    c.A = c.B = c.C = c.Q = c.R = [[1.0]]
    c.D = [[0.0]]
    b = plant(
        [
            SampleReading({"y": 1.0}, 0.0),
            SampleReading({"y": 9.0}, 0.01, qualities={"y": QualityCode.BAD}),
            SampleReading({"y": 2.0}, 0.02),
        ]
    )
    c.lqr_control_backend(b, [PV], [MV], x_eq=[2], u_eq=[5])
    assert c.state_h["y"][:2] == [1, 1]
    assert c.input_h["u"][0] == c.input_h["u"][1]
    assert len(b.writes) == 3 and c.industrial_timing.quality_counts["bad"] == 1
