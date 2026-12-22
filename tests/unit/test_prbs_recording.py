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


def test_live_prbs_separates_the_plan_from_complete_recorded_blocks(tmp_path):
    from pydaq.get_model import GetModel
    from pydaq.utils.live_identification import LiveHistory
    import numpy as np

    for count in (10, 190, 201):
        g = GetModel(ts=.01, start_save_time=0, save=True, prbs_seed=1)
        g.path = str(tmp_path / str(count))
        g.prbs_design = design_prbs(.05, .15, .01, 4., periods=2, min_period_samples=63)
        g.prbs_bits, g.var_tb = g.prbs_design.bits, g.prbs_design.samples_per_bit
        signal = g._live_excitation("arduino")
        with LiveHistory() as history:
            t = np.arange(count)*.01
            history.append_chunk(t, {"inp": t, "out": t})
            g._save_live_samples(history, signal)
        info = json.loads((tmp_path / str(count) / "prbs_design.json").read_text())
        assert info["periods"] == 2 and info["expected_samples"] is None
        assert info["recorded_samples"] == count
        assert info["complete_periods"] == max(0, (count - 62)//63)
        assert info["prefix_samples"] + info["analysis_samples"] + info["trailing_samples"] == count
