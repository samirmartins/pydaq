"""Release NCbT archives and legacy vectors through the real Python worker API."""
import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from virtual_lab.sim_web.ncbt_files import load_vector_file


@pytest.mark.parametrize("name", ["prbs.dat", "EXCITATION.DAT"])
def test_combined_recording_reopens_with_the_applied_input_not_the_requested_input(name):
    text = ("\ufeff# time_s requested_voltage_v applied_voltage_v measurement_v\n"
            "0 5 4.8 0.1\n0.05 0 0.1 0.2\n0.1 2 1.95 0.25\n")
    engine = WebSessionEngine()
    assert engine.read_ddc_recording(dict(name=name, key="u", text=text)) == {
        "t": [0., .05, .1], "u": [4.8, .1, 1.95], "y": [.1, .2, .25],
    }
    assert engine.read_ddc_recording(dict(name=name, key="y", text=text)) == {"y": [.1, .2, .25]}


@pytest.mark.parametrize("key,expected", [
    ("t", [0., .05]), ("y", [.1, .2]), ("r", [1.5, 2.5]),
])
def test_measurement_archive_supplies_distinct_named_closed_loop_series(key, expected):
    text = "# time_s measurement_v setpoint_v\n0 0.1 1.5\n0.05 0.2 2.5\n"
    assert WebSessionEngine().read_ddc_recording(dict(name="measurement.dat", key=key, text=text)) == {key: expected}


def test_control_archive_converts_legacy_pwm_but_prefers_explicit_applied_voltage():
    engine = WebSessionEngine()
    pwm = "# pwm_count\n0\n128\n255\n"
    measured = "# applied_voltage_v pwm_count\n0 255\n2.25 0\n5 0\n"
    from_pwm = engine.read_ddc_recording(dict(name="control_action.dat", key="u", text=pwm))
    np.testing.assert_array_equal(from_pwm["u"], np.array([0, 128, 255]) * 5. / 255)
    assert engine.read_ddc_recording(dict(name="control_action.dat", key="u", text=measured)) == {"u": [0., 2.25, 5.]}


@pytest.mark.parametrize("name,text", [
    ("old.csv.dat", "0,1.25\n2.5,5\n"),
    ("input.dat", "0 1.25\n2.5 5\n"),
    ("prbs.dat", "# unlabelled legacy recording\n0 1.25\n2.5 5\n"),
])
def test_old_whitespace_and_csv_vectors_keep_their_row_order(name, text):
    assert WebSessionEngine().read_ddc_recording(dict(name=name, key="u", text=text)) == {"u": [0., 1.25, 2.5, 5.]}


@pytest.mark.parametrize("name,key,text,reason", [
    ("measurement.dat", "u", "# time_s measurement_v\n0 1\n", "applied_voltage_v column"),
    ("prbs.dat", "u", "# time_s applied_voltage_v\n0 1\n", "measurement_v column"),
    ("input.dat", "u", "# No samples were confirmed\n", "file is empty"),
    ("input.dat", "u", "0\nNaN\n", "invalid values"),
    ("input.csv", "u", "0\n1\n", r"valid NCbT \.dat"),
    ("input.dat", "unknown", "0\n1\n", r"valid NCbT \.dat"),
])
def test_unusable_recordings_are_rejected_without_a_partial_series(name, key, text, reason):
    with pytest.raises(ValueError, match=reason):
        WebSessionEngine().read_ddc_recording(dict(name=name, key=key, text=text))


def test_native_reader_reports_missing_and_unsupported_recording_paths(tmp_path):
    with pytest.raises(ValueError, match="cannot be empty"):
        load_vector_file(" \t ", "u")
    with pytest.raises(ValueError, match="Only PyDAQ .dat"):
        load_vector_file(str(tmp_path / "wrong.csv"), "u")
    with pytest.raises(ValueError, match="File not found"):
        load_vector_file(str(tmp_path / "missing.dat"), "u")
