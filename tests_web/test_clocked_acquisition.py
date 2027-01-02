"""Only elapsed ADC scans can advance the virtual plant or appear in a recording."""
import json

import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("ts,duration", [(.004, .043), (.02,.2), (.05,3.), (.1,1.05)])
def test_chunked_scan_matches_the_release_recording_without_computing_future_samples(family, ts, duration):
    engine = WebSessionEngine(board_family=family)
    channels = ["A0","A1"] if family == "arduino" else ["ai0","ai1"]
    cfg = dict(ts=ts, session_duration=duration, channels=channels, u_bias=2.5)
    reference = WebSessionEngine(board_family=family).run_get_data(cfg)
    active = engine.acquisition_start(cfg)
    assert active["total"] == len(reference["time"])
    assert not engine.artifacts and not engine.scan_states
    for count in [1, 3, 2, active["total"]]:
        frame = engine.acquisition_next(dict(session=active["session"], count=count))
        assert len(engine.scan_states) == frame["acquired"]
        if not frame["done"]:
            assert "result" not in frame
            assert "data.dat" not in engine.artifacts
    assert frame["result"] == reference
    if ts == .05:
        assert active["total"] == 61


def test_bias_change_and_stop_affect_only_scans_after_the_current_one():
    engine = WebSessionEngine()
    cfg = dict(ts=.05,session_duration=4.,u_bias=0.)
    a = engine.acquisition_start(cfg)
    prefix = engine.acquisition_next(dict(session=a["session"],count=5))
    at_change = engine.plant.state.copy()
    assert prefix["acquired"] == 5
    next_frame = engine.acquisition_next(dict(session=a["session"], count=10, u_bias=4.))
    assert next_frame["acquired"] == 15
    assert not np.allclose(engine.plant.state, at_change)
    final_state = engine.plant.state.copy()
    result = engine.acquisition_stop(dict(session=a["session"]))
    assert len(result["time"]) == len(result["channels"]["A0"]) == 15
    assert json.loads(result["artifacts"]["timing.json"])["samples"] == 15
    assert result["channels"]["A0"][:5] == prefix["channels"]["A0"]
    unchanged = WebSessionEngine().run_get_data(dict(cfg,session_duration=.7))
    assert result["channels"]["A0"][-1] != unchanged["channels"]["A0"][-1]
    np.testing.assert_array_equal(engine.plant.state,final_state)
    b = engine.acquisition_start(cfg)
    with pytest.raises(ValueError,match="active acquisition"):
        engine.acquisition_next(dict(session=a["session"],count=1))
    assert engine.acquisition_next(dict(session=b["session"],count=1))["acquired"] == 1


@pytest.mark.timeout(100)
def test_workbench_applies_mid_session_bias_before_later_measurements(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent/"e2e"/"adc_clock.cjs"), server.base_url],
                       check=True,timeout=85,env=dict(os.environ,NODE_PATH=NODE_MODULES))


@pytest.mark.parametrize("kind,design", [("fir","Hamming"),("iir","Butterworth")])
def test_each_realtime_frame_exposes_only_new_filtered_samples_and_channel_clocks(kind,design):
    engine = WebSessionEngine()
    cfg = dict(ts=.02,session_duration=.36,channels=["A1","A0"],u_bias=2.5,
               filter=dict(kind=kind,design=design,order=3,mode="lowpass",cutoff=[5]))
    reference = WebSessionEngine().run_get_data(cfg)
    active = engine.acquisition_start(cfg)
    start = 0
    for count in [2,6,11]:
        frame = engine.acquisition_next(dict(session=active["session"],count=count))
        end = frame["acquired"]
        for channel in cfg["channels"]:
            for key in ["time_channels","channels_filtered"]:
                np.testing.assert_allclose(frame[key][channel],reference[key][channel][start:end],rtol=1e-14,atol=1e-14)
        start = end
    assert end == len(reference["time"])


@pytest.mark.timeout(100)
def test_delayed_adc_batches_keep_the_supply_of_each_elapsed_scan(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent / "e2e" / "adc_bias_gap.cjs"), server.base_url],
                       check=True, timeout=85, env=dict(os.environ, NODE_PATH=NODE_MODULES))


@pytest.mark.timeout(80)
def test_dual_board_recordings_keep_released_timestamp_precision_and_completion(shared_simulator_bundle, tmp_path):
    import io
    import os
    import subprocess
    from pathlib import Path
    from types import SimpleNamespace
    from zipfile import ZipFile

    from scipy.signal import lfilter

    from pydaq.guis.gui_helpers import design_filter
    from pydaq.utils.arduino_blocks import adc_scan_floor
    from pydaq.utils.base import Base
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "acquisition_recording_roundtrip.cjs"),
             server.base_url, str(tmp_path)],
            check=True, timeout=65, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
    for family, names in [("arduino", ["A0", "A2"]), ("nidaq", ["Dev1/ai0", "Dev1/ai2"])]:
        for case in ["complete", "manual", "stopped"]:
            with ZipFile(tmp_path / f"{family}-{case}.zip") as archive:
                tables = {name: archive.read(name) for name in (
                    "time.dat", "data.dat", "timing.json", "data_filtered.dat", "filter_coeffs.dat"
                )}
            receipt = json.loads(tables["timing.json"])
            reading = np.loadtxt(io.BytesIO(tables["data.dat"]), ndmin=2)
            filtered = np.loadtxt(io.BytesIO(tables["data_filtered.dat"]), ndmin=2)
            coefficients = np.loadtxt(io.BytesIO(tables["filter_coeffs.dat"]))
            rows = len(reading)
            assert reading.shape == filtered.shape == (rows, 2) and np.isfinite(reading).all()
            if family == "arduino":
                b = design_filter(SimpleNamespace(filter="FIR", type="lowpass", orderfir=4, cutofffir=3.,
                                                  design="Gauss", design_iir=""), 20.)
                a = np.array([1.])
                np.testing.assert_allclose(coefficients, b, atol=5e-8, rtol=0)
            else:
                b, a = design_filter(SimpleNamespace(filter="IIR", type_irr="bandpass", orderiir=4,
                                                    fc1_iir=2., fc2_iir=6., design_iir="Elliptic", rp=.7, rs=35.), 20.)
                np.testing.assert_allclose(coefficients, np.column_stack((b, a)), atol=1e-12, rtol=0)
            np.testing.assert_allclose(filtered, lfilter(b, a, reading, axis=0), atol=1e-7, rtol=0)
            if case == "stopped":
                assert 5 <= rows < 51
            else:
                assert rows == 8
            # The virtual receipt names its board separately; the ordered
            # channel names are the same physical routes without that prefix.
            assert ("COM1" if family == "arduino" else "Dev1") in receipt["board"]
            assert receipt["channels"] == [name.split("/")[-1] for name in names]
            assert receipt["samples"] == rows
            sample_starts = np.arange(rows) * .05
            offset = adc_scan_floor("precision", 1) / 1e6 if family == "arduino" else 0.0
            expected_times = dict(zip(names, [sample_starts.tolist(), (sample_starts + offset).tolist()], strict=True))
            # Feed the same modeled timestamps to the exact released native
            # writer; external .dat precision is independent of the plot.
            Base._save_data(SimpleNamespace(path=tmp_path), expected_times, "time.dat", raise_on_error=True)
            assert tables["time.dat"] == (tmp_path / "time.dat").read_bytes(), (family, case)
            assert receipt["source"] == "simulation" and receipt["unit"] == "s"
            assert receipt["complete"] is (case != "stopped")
            assert receipt["valid"] is (case != "stopped")
            if case == "complete":
                automatic_tables = tables
            if case == "manual":
                assert tables == automatic_tables


@pytest.mark.parametrize(("kind", "design", "mode", "order"), [
    ("fir", "Hamming", "lowpass", 4),
    ("fir", "Hann", "highpass", 4),
    ("fir", "Blackman", "bandpass", 4),
    ("fir", "Bartlett-Hann", "bandstop", 4),
    ("fir", "Kaiser", "lowpass", 6),
    ("fir", "Gauss", "bandpass", 6),
    ("iir", "Butterworth", "lowpass", 4),
    ("iir", "Chebyshev Type I", "highpass", 3),
    ("iir", "Chebyshev Type II", "bandstop", 4),
    ("iir", "Elliptic", "bandpass", 4),
])
def test_filter_family_response_matches_the_released_designer(kind, design, mode, order):
    from types import SimpleNamespace

    from scipy.signal import freqz

    from pydaq.guis.gui_helpers import design_filter, filter_phase_data

    band = mode in {"bandpass", "bandstop"}
    configured = SimpleNamespace(
        filter=kind.upper(), design=design, design_iir=design, type=mode, type_irr=mode,
        orderfir=order, orderiir=order, cutofffir=8., cutoffiir=8.,
        fc1=8., fc2=12., fc1_iir=8., fc2_iir=12., rp=.7, rs=40.,
    )
    coefficients = design_filter(configured, 50., preview=True)
    b, a = (coefficients, [1.]) if kind == "fir" else coefficients
    frequency, response = freqz(b, a, worN=512, fs=50.)
    magnitude = np.abs(response)
    phase_frequency, wrapped = filter_phase_data(frequency, response, magnitude)

    actual = WebSessionEngine().preview_filter(dict(
        kind=kind, design=design, mode=mode, order=order, cutoff=[8., 12.] if band else [8.],
        rp=.7, rs=40., ts=.02,
    ))
    np.testing.assert_allclose(actual["freq_hz"], frequency, rtol=1e-14)
    np.testing.assert_allclose(actual["mag_lin"], magnitude, rtol=1e-9, atol=1e-12)
    np.testing.assert_allclose(actual["mag_db"], 20 * np.log10(np.maximum(magnitude, 1e-12)), atol=1e-7)
    np.testing.assert_allclose(actual["phase_freq_hz"], phase_frequency, rtol=1e-14)
    np.testing.assert_allclose(np.asarray(actual["phase_deg_wrapped"], dtype=float), wrapped, atol=1e-6)


@pytest.mark.timeout(90)
@pytest.mark.parametrize("script", ["measurement_noise.cjs", "physical_wiring.cjs"])
def test_bench_sensor_controls(shared_simulator_bundle, script):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent / "e2e" / script), server.base_url],
                       check=True, timeout=75, env=dict(os.environ, NODE_PATH=NODE_MODULES))
