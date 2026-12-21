"""Waveforms shared by experiment previews and acquisition workers."""

from dataclasses import dataclass

import numpy as np

from .signals import Signal


@dataclass(frozen=True)
class ExcitationWaveform:
    values: np.ndarray
    block_samples: int


def generate_excitation(kind, samples, sample_period, **parameters):
    """Generate samples at the acquisition period, starting at time zero."""
    if kind != "prbs":
        raise ValueError(f"Unknown excitation signal: {kind}.")
    signal = Signal(parameters["bits"], parameters["seed"], parameters["samples_per_bit"])
    values = signal.prbs_final(samples, parameters["high"], parameters["low"])
    return ExcitationWaveform(np.asarray(values, dtype=float), len(signal.sinal_prbs))
