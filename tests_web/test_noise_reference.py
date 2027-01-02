"""Recompute the bench calibration with python -m tests_web.test_noise_reference."""

import json
from pathlib import Path

import numpy as np
import pytest
from scipy.signal import max_len_seq

from virtual_lab.sim_web.plants import PhysicalPlant

TABLE = Path(__file__).resolve().parents[1] / "virtual_lab/src/noise_reference_mv.json"
# Bit durations in seconds, chosen for the dynamics of each plant.
BIT_TIME = {"rc_two_stage": 1., "dc_motor": .5, "thermal_rig": 2.,
            "solenoid_hysteresis": .25}


def calibration():
    bits = max_len_seq(5)[0]
    result = {}
    for board, high in (("arduino", 5), ("Dev1", 5), ("Dev2", 10)):
        family = "arduino" if board == "arduino" else "nidaq"
        result[board] = {}
        for name, duration in BIT_TIME.items():
            plant = PhysicalPlant(name)
            # Warm up for one full period and sample the second before the ADC.
            for _ in range(2):
                samples = [plant.step(float(bit) * high, duration / 20, board_family=family)["ch0"]
                           for bit in bits for _ in range(20)]
            result[board][name] = round(float(np.std(samples)) * 1000, 6)
    return result


def test_noise_reference_matches_noiseless_prbs():
    stored = json.loads(TABLE.read_text())
    for board, values in calibration().items():
        assert stored[board] == pytest.approx(values, abs=.001)


if __name__ == "__main__":
    TABLE.write_text(json.dumps(calibration(), indent=2) + "\n")
