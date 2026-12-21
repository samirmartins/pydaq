import json
from types import SimpleNamespace

from pydaq.utils.prbs_design import design_prbs, prbs_record, save_prbs_record


def test_design_sidecar_records_the_applied_seed_and_partial_acquisition(tmp_path):
    plan = design_prbs(1.2, 4.8, 0.04, 20, periods=2)
    selection = SimpleNamespace(tau=1.2, settling_time=4.8, source="Session Step Response",
                                estimate=SimpleNamespace(delay=0.2))
    record = prbs_record(plan, seed=100, low=1, high=3, acquired=250, expected=374, selection=selection)
    save_prbs_record(tmp_path, record)
    stored = json.loads((tmp_path / "prbs_design.json").read_text())
    assert stored["mode"] == "automatic"
    assert stored["requested_seed"] == 100
    assert stored["effective_seed"] == 100 % 31
    assert stored["bit_duration_s"] == 0.24
    assert stored["analysis_samples"] == 372
    assert stored["expected_samples"] == 374
    assert stored["recorded_samples"] == 250
    assert stored["step"] == {"source": "Session Step Response", "tau_s": 1.2,
                              "settling_time_s": 4.8, "delay_s": 0.2}


def test_manual_recording_does_not_keep_old_automatic_settings(tmp_path):
    save_prbs_record(tmp_path, None)
    sidecar = tmp_path / "prbs_design.json"
    assert not sidecar.exists()
    design = design_prbs(1.2, 4.8, 0.04, 20)
    save_prbs_record(tmp_path, prbs_record(design, seed=1, low=0, high=5, acquired=186, expected=186))
    save_prbs_record(tmp_path, None)
    assert json.loads(sidecar.read_text()) == {"schema": "pydaq-prbs-design-v1", "mode": "manual"}
