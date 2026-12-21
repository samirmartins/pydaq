"""Data shared by identification and repeated fits of the same experiment."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class IdentificationRecord:
    """The aligned SISO samples and the fixed, chronological experiment split."""

    command: np.ndarray
    response: np.ndarray
    time: np.ndarray
    start: int
    split: int
    end: int
    sampling: tuple[float | None, str]
    warning: str | None

    def __post_init__(self):
        for name in ("command", "response", "time"):
            samples = np.array(getattr(self, name), dtype=float, copy=True).reshape(-1)
            samples.setflags(write=False)
            object.__setattr__(self, name, samples)

    def partitions(self):
        training = slice(self.start, self.split)
        validation = slice(self.split, self.end)
        command = self.command.reshape(-1, 1)
        response = self.response.reshape(-1, 1)
        return command[training], command[validation], response[training], response[validation]


@dataclass(frozen=True)
class IdentificationFit:
    model: object
    prediction: np.ndarray
    rrse: float
