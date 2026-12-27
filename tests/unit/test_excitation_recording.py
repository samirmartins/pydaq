import json

import numpy as np

from pydaq.guis.data_driven_control_arduino_widget import load_vector_file
from pydaq.utils.excitation import excitation_metadata, prepare_excitation, save_excitation_record


def test_new_recording_saves_partial_data_and_can_be_loaded_as_ncbt_vectors(tmp_path):
    params = dict(low=0, high=4, base=2, min_hold=0.1, max_hold=0.3, seed=19)
    waveform = prepare_excitation("aprbs", 0.1, 2, params, (0, 5), pwm="floor")
    count = 7
    time = np.arange(count) * 0.1
    y = np.sin(time)
    metadata = excitation_metadata("aprbs", params, 0.1, waveform, count)
    save_excitation_record(
        tmp_path, metadata, time, waveform.values[:count], waveform.applied[:count], y
    )
    assert [f.name for f in tmp_path.glob("*.json")] == ["timing.json"]
    record = json.loads((tmp_path / "timing.json").read_text())["excitation"]
    assert record["kind"] == "aprbs" and record["parameters"]["seed"] == 19
    assert record["recorded_samples"] == count < record["planned_samples"]
    table = tmp_path / "excitation.dat"
    np.testing.assert_allclose(np.loadtxt(table)[:, 1], waveform.values[:count])
    np.testing.assert_allclose(load_vector_file(str(table), "u"), waveform.applied[:count])
    np.testing.assert_allclose(load_vector_file(str(table), "y"), y)
    np.testing.assert_allclose(load_vector_file(str(table), "t"), time)
