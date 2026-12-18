import pytest
from nidaqmx.constants import AcquisitionType
from pydaq.utils.nidaq_engine import SingleSampleIO
from pydaq.utils.nidaq_timing import NITiming
from fakes import FakeTask, FakeDevice, board


def loop(monkeypatch):
    ai, ao = FakeTask(), FakeTask()
    ai.ai_channels.add_ai_voltage_chan("Dev1/ai0")
    ao.ao_channels.add_ao_voltage_chan("Dev1/ao0")
    monkeypatch.setattr(FakeDevice, "ai_samp_modes", [AcquisitionType.CONTINUOUS], raising=False)
    ai.avail_samp_per_chan = 0
    ai.stop = lambda: setattr(ai, "_read_pos", 0)
    def read():
        ai._read_pos += 1
        return 1.
    ai.read = read
    clock = NITiming("Dev1", .02, ["ai0"])
    io = SingleSampleIO(ai, 1, ao, clock=clock)
    return ai, io, clock


def test_refuse_backlogged_input(monkeypatch):
    ai, io, clock = loop(monkeypatch)
    io.read()
    assert clock.strategy == "B"
    ai.avail_samp_per_chan = 3
    with pytest.raises(RuntimeError, match="backlog"):
        io.write(2.)
    assert not board.written and clock.dropped >= 3


def test_slow_computation_never_writes(monkeypatch):
    ai, io, clock = loop(monkeypatch)
    io.read()
    io.deadline -= .1
    with pytest.raises(RuntimeError, match="deadline"):
        io.write(2.)
    assert not board.written and clock.host_overruns == 1


@pytest.mark.parametrize("offset", [0, 1, -1])
def test_synchronized_output_index(monkeypatch, offset):
    ai, io, clock = loop(monkeypatch)
    io.clock.strategy = "A"
    io.read()
    generated = iter([0, 1 + offset])
    monkeypatch.setattr(FakeTask, "total_samp_per_chan_generated",
                        property(lambda task: next(generated, 1 + offset)))
    if offset:
        with pytest.raises(RuntimeError, match="generation|deadline"):
            io.write(1.)
    else:
        io.write(1.)
        assert clock.generated == 1 and io.read_time <= io.write_time < io.read_time + .02
