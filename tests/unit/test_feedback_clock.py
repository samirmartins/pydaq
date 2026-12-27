import pytest
from fakes import FakeDevice, FakeTask, board
from nidaqmx.constants import AcquisitionType

from pydaq.utils.nidaq_engine import SingleSampleIO
from pydaq.utils.nidaq_timing import NITiming


def loop(monkeypatch, *, buffered=0):
    ai, ao = FakeTask(), FakeTask()
    ai.ai_channels.add_ai_voltage_chan("Dev1/ai0")
    ao.ao_channels.add_ao_voltage_chan("Dev1/ao0")
    monkeypatch.setattr(FakeDevice, "ai_samp_modes", [AcquisitionType.CONTINUOUS], raising=False)
    monkeypatch.setattr(FakeTask, "avail_samp_per_chan", buffered, raising=False)
    ai.stop = lambda: setattr(ai, "_read_pos", 0)

    def read():
        ai._read_pos += 1
        return 1.0

    ai.read = read
    clock = NITiming("Dev1", 0.02, ["ai0"])
    io = SingleSampleIO(ai, 1, ao, clock=clock)
    return ai, io, clock


def test_refuse_backlogged_input(monkeypatch):
    ai, io, clock = loop(monkeypatch)
    io.read()
    assert clock.strategy == "B"
    ai.avail_samp_per_chan = 3
    with pytest.raises(RuntimeError, match="backlog"):
        io.write(2.0)
    assert not board.written and clock.dropped >= 3


def test_slow_computation_never_writes(monkeypatch):
    ai, io, clock = loop(monkeypatch)
    io.read()
    io.deadline -= 0.1
    with pytest.raises(RuntimeError, match="deadline"):
        io.write(2.0)
    assert not board.written and clock.host_overruns == 1


@pytest.mark.parametrize("offset", [0, 1, -1])
def test_synchronized_output_index(monkeypatch, offset):
    ai, io, clock = loop(monkeypatch)
    io.clock.strategy = "A"
    io.read()
    generated = iter([0, 1 + offset])
    monkeypatch.setattr(
        FakeTask,
        "total_samp_per_chan_generated",
        property(lambda task: next(generated, 1 + offset)),
    )
    if offset:
        with pytest.raises(RuntimeError, match="generation|deadline"):
            io.write(1.0)
    else:
        io.write(1.0)
        assert clock.generated == 1 and io.read_time <= io.write_time < io.read_time + 0.02


@pytest.mark.parametrize("supported", [True, False])
def test_driver_must_accept_combined_tasks(monkeypatch, supported):
    from nidaqmx.errors import DaqError

    point = AcquisitionType.HW_TIMED_SINGLE_POINT
    monkeypatch.setattr(
        FakeDevice, "ai_samp_modes", [point, AcquisitionType.CONTINUOUS], raising=False
    )
    monkeypatch.setattr(FakeDevice, "ao_samp_modes", [point], raising=False)

    class Input(FakeTask):
        avail_samp_per_chan = 0

        def start(self):
            self._read_pos = 0
            super().start()

        def read(self):
            self._read_pos += 1
            return 1.0

    class Output(FakeTask):
        def start(self):
            self.generated = 0
            super().start()

        def write(self, values):
            self.generated += 1

        @property
        def total_samp_per_chan_generated(self):
            return self.generated

    ai, ao = Input(), Output()
    ai.ai_channels.add_ai_voltage_chan("Dev1/ai0")
    ao.ao_channels.add_ao_voltage_chan("Dev1/ao0")
    if not supported:

        def reject(*args, **kwargs):
            raise DaqError("unsupported shared route", -200077)

        ao.timing.cfg_samp_clk_timing = reject
    clock = NITiming("Dev1", 0.01, ["ai0"])
    io = SingleSampleIO(ai, 1, ao, clock=clock)
    assert clock.strategy == ("A" if supported else "B")
    assert not clock.host_events
    io.read()
    io.write(1.0)
    assert clock.position == 1 and len(clock.host_events) == 1
    io.pause()
    io.read()
    io.write(1.0)
    assert len(clock.host_events) == 2
    if supported:
        io.pause()
        monkeypatch.setattr(io, "_probe_shared_clock", lambda: None)
        with pytest.raises(RuntimeError, match="could not be restored"):
            io.read()
        assert not io.started


@pytest.mark.parametrize("buffered", [0, 2])
def test_feedback_falls_back_to_host_clock_before_driving_the_plant(monkeypatch, buffered):
    from nidaqmx.errors import DaqError

    from pydaq.utils import nidaq_engine

    start = FakeTask.start

    def reject_reused_task(task):
        if getattr(task, "ran_continuous", False):
            raise DaqError("Cannot restart continuous AI on demand", -88700)
        task.ran_continuous = task.timing.configured
        start(task)

    monkeypatch.setattr(FakeTask, "start", reject_reused_task)
    monkeypatch.setattr(FakeDevice, "ci_physical_chans", ["ctr0", "ctr1"], raising=False)
    if not buffered:
        monkeypatch.setattr(nidaq_engine, "configure_ai_continuous", lambda *a: False)
    ai, io, clock = loop(monkeypatch, buffered=buffered)
    assert clock.capabilities["ci_physical_chans"] == 2
    assert not io.hardware and clock.strategy == "C"
    assert clock.rate_hz is None and clock.source == "host read completion"
    assert ("groups of scans" if buffered else "configuration rejected") in clock.fallback
    assert not board.written
    assert io.read()[0] == 1.0
    if buffered:
        assert board.closed == 1 and not ai.timing.configured


def test_ddc_reuses_verified_clock_between_collection_and_control(monkeypatch):
    ai, io, clock = loop(monkeypatch)
    io.read()
    io.pause()
    probes = board.closed
    control = NITiming("Dev1", clock.requested_s, ["ai0"])
    io.begin(control, shared_clock=False)
    io.read()
    assert board.closed == probes
    assert control.strategy == "B" and control.position == 1
    assert control.rate_hz == clock.rate_hz


def test_gap_between_feedback_reads_stops_before_another_output(monkeypatch):
    ai, io, clock = loop(monkeypatch)
    io.read()
    ai._read_pos += 1
    with pytest.raises(RuntimeError, match="scan gap"):
        io.read()
    assert clock.dropped == 1 and clock.error == "NI-DAQ scan gap"
    assert not board.written and len(clock.host_events) == 1
