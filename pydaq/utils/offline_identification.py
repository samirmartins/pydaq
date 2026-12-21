"""Chronological partitions and model selection for completed experiments."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class OfflinePartition:
    training: slice
    validation: slice
    test: slice
    lag: int

    @property
    def validation_score(self):
        return slice(self.validation.start + self.lag, self.validation.stop)

    @property
    def test_score(self):
        return slice(self.test.start + self.lag, self.test.stop)

    @property
    def counts(self):
        return tuple(part.stop - part.start for part in (self.training, self.validation, self.test))


def offline_partition(record, shares, *, lag, check_data=True):
    """Reserve one chronological partition per share and one common warmup per evaluation."""
    if len(shares) != 3 or not all(np.isfinite(shares)) or min(shares) <= 0 or not np.isclose(sum(shares), 100):
        raise ValueError("Training, validation and test shares must be positive and total 100%.")
    end = record.end
    if not 0 <= record.start < end <= len(record.time) or not (
        record.time.shape == record.command.shape == record.response.shape
    ):
        raise ValueError("The identification recording has incomplete input, output or timestamps.")
    if check_data:
        times = record.time[record.start:end]
        if np.any(~np.isfinite(times)) or np.any(np.diff(times) <= 0):
            raise ValueError("The recording timestamps are invalid or out of order.")
        period = record.sampling[0] or np.median(np.diff(times))
        if not np.all(np.abs(np.diff(times) - period) <= max(16e-6, .1 * period)):
            raise ValueError("The recording has irregular or missing sample times.")
    width = record.block_samples or 1
    units = (end - record.start) // width
    if units < 3:
        if record.block_samples:
            raise ValueError(f"The recording has {units} complete excitation blocks. Record at least 3 for offline selection.")
        raise ValueError("Record more samples to reserve training, validation and test intervals.")
    split = min(units - 2, max(1, int(units * shares[0] / 100)))
    test = min(units - 1, max(split + 1, int(units * (shares[0] + shares[1]) / 100)))
    start, split, test, end = (record.start + index * width for index in (0, split, test, units))
    result = OfflinePartition(slice(start, split), slice(split, test), slice(test, end), lag)
    if min(result.counts) < lag + 2:
        raise ValueError(f"Each partition needs at least two usable samples after the largest lag ({lag}). "
                         "Reduce the lag range or record more data.")
    return result
