from dataclasses import replace

import numpy as np
import pytest

from pydaq.utils.identification import IdentificationRecord


@pytest.fixture
def recording():
    time = np.arange(302) * .04
    command = np.random.default_rng(46).uniform(-1, 1, len(time))
    response = np.r_[0., .3 * command[:-1]]
    return IdentificationRecord(command, response, time, 2, 212, len(time), (.04, "simulation"), None)


def test_offline_split_counts_samples_after_the_prefix(recording):
    from pydaq.utils.offline_identification import offline_partition

    parts = offline_partition(recording, (60, 20, 20), lag=4)
    assert parts.training == slice(2, 182)
    assert parts.validation == slice(182, 242)
    assert parts.test == slice(242, 302)
    assert parts.validation_score == slice(186, 242)
    assert parts.test_score == slice(246, 302)


def test_offline_split_needs_three_complete_blocks(recording):
    from pydaq.utils.offline_identification import offline_partition

    with pytest.raises(ValueError, match="2 complete.*3"):
        offline_partition(replace(recording, end=202, block_samples=100), (60, 20, 20), lag=3)
    parts = offline_partition(replace(recording, block_samples=100), (60, 20, 20), lag=3)
    assert (parts.training, parts.validation, parts.test) == (slice(2, 102), slice(102, 202), slice(202, 302))
    with pytest.raises(ValueError, match="largest lag"):
        offline_partition(replace(recording, block_samples=100), (60, 20, 20), lag=99)


def test_offline_split_refuses_a_sample_gap(recording):
    from pydaq.utils.offline_identification import offline_partition

    time = recording.time.copy()
    time[40:] += .04
    with pytest.raises(ValueError, match="irregular"):
        offline_partition(replace(recording, time=time), (60, 20, 20), lag=1)
