import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES


def test_arduino_quantization_and_clamping():
    from virtual_lab.sim_web.boards import VirtualArduinoBoard

    board = VirtualArduinoBoard(port="COM1", adc_profile="precision")
    # 8-bit PWM output quantization
    assert board.quantize_ao(-2.0) == pytest.approx(0.0)
    assert board.quantize_ao(9.0) == pytest.approx(5.0)
    code = round((2.31 / 5.0) * 255)
    assert board.quantize_ao(2.31) == pytest.approx((code / 255.0) * 5.0, abs=1e-9)

    # 10-bit ADC input quantization
    adc_code = round((1.73 / 5.0) * 1023)
    assert board.quantize_ai(1.73) == pytest.approx((adc_code / 1023.0) * 5.0, abs=1e-9)
    assert board.quantize_ai(-0.5) == pytest.approx(0.0)
    assert board.quantize_ai(6.0) == pytest.approx(5.0)


def test_arduino_adc_scan_floor_matches_desktop_helper():
    from virtual_lab.sim_web.boards import VirtualArduinoBoard
    from pydaq.utils.arduino_blocks import adc_scan_floor

    board = VirtualArduinoBoard(adc_profile="precision")
    assert board.min_scan_period_us(2) == adc_scan_floor("precision", 2)
    board_perf = VirtualArduinoBoard(adc_profile="performance")
    assert board_perf.min_scan_period_us(2) == adc_scan_floor("performance", 2)
    assert board_perf.min_scan_period_us(2) < board.min_scan_period_us(2)

    with pytest.raises(ValueError, match="Sample period too short"):
        board.validate_period(board.min_scan_period_us(2) * 1e-6 * 0.5, num_channels=2)
    # Valid period passes silently
    board.validate_period(0.01, num_channels=2)

    with pytest.raises(ValueError, match="ADC profile"):
        VirtualArduinoBoard(adc_profile="invalid")


def test_arduino_firmware_check_upload_and_fault_injection():
    from virtual_lab.sim_web.boards import VirtualArduinoBoard

    board = VirtualArduinoBoard()
    assert board.firmware_version == "PYDAQ4"
    status = board.check_firmware()
    assert status["ok"] is True and status["version"] == "PYDAQ4"

    board.set_fault("missing_firmware")
    bad = board.check_firmware()
    assert bad["ok"] is False and "PYDAQ4" in bad["message"]
    with pytest.raises(RuntimeError, match="PYDAQ4"):
        board.ensure_ready()

    # Upload restores PYDAQ4 cleanly
    uploaded = board.upload_firmware()
    assert uploaded["ok"] is True and uploaded["version"] == "PYDAQ4"
    assert board.check_firmware()["ok"] is True

    # Upload fault
    board.set_fault("upload_failed")
    failed = board.upload_firmware()
    assert failed["ok"] is False

    # Disconnected fault
    board.set_fault("disconnected")
    with pytest.raises(ConnectionError, match="disconnected"):
        board.ensure_ready()


def test_nidaq_resolution_terminals_and_fault_injection():
    from virtual_lab.sim_web.boards import VirtualNidaqBoard

    usb6008 = VirtualNidaqBoard(device="Dev1", resolution_bits=12, terminal="Diff")
    usb6211 = VirtualNidaqBoard(device="Dev2", resolution_bits=16, terminal="RSE")
    assert usb6008.device_label == "Dev1 (USB-6008)"
    assert usb6211.device_label == "Dev2 (USB-6211)"

    # 12-bit AI step ~= 20/4095 ~= 4.88 mV, 16-bit step ~= 20/65535 ~= 0.305 mV
    assert abs(usb6008.quantize_ai(3.14159) - 3.14159) <= 20.0 / 4095.0
    assert abs(usb6211.quantize_ai(3.14159) - 3.14159) <= 20.0 / 65535.0
    # USB-6008 AO is unipolar 0-5 V (12-bit), whereas USB-6211 AO is bipolar +/-10 V (16-bit)
    assert usb6008.ao_min == 0.0 and usb6008.ao_max == 5.0
    assert usb6008.quantize_ao(-2.0) == pytest.approx(0.0)
    assert usb6008.quantize_ao(9.0) == pytest.approx(5.0)
    assert usb6211.ao_min == -10.0 and usb6211.ao_max == 10.0
    assert usb6211.quantize_ao(-12.0) == pytest.approx(-10.0)
    assert usb6211.quantize_ao(12.0) == pytest.approx(10.0)

    # Terminal configs expose distinct common-mode noise/offset
    assert usb6008.terminal_noise_std() < VirtualNidaqBoard(terminal="NRSE").terminal_noise_std()
    assert VirtualNidaqBoard(terminal="NRSE").terminal_noise_std() < VirtualNidaqBoard(terminal="RSE").terminal_noise_std()

    with pytest.raises(ValueError, match="terminal"):
        VirtualNidaqBoard(terminal="INVALID")
    with pytest.raises(ValueError, match="12 or 16"):
        VirtualNidaqBoard(resolution_bits=14)

    # Fault scenarios
    usb6008.set_fault("driver_missing")
    with pytest.raises(RuntimeError, match="NI-DAQmx"):
        usb6008.ensure_ready()
    usb6008.set_fault("timeout")
    with pytest.raises(TimeoutError, match="timed out"):
        usb6008.ensure_ready()
    usb6008.set_fault("disconnected")
    with pytest.raises(ConnectionError, match="disconnected"):
        usb6008.ensure_ready()


def test_board_read_write_over_physical_plant():
    from virtual_lab.sim_web.boards import create_virtual_board
    from virtual_lab.sim_web.plants import create_plant

    plant = create_plant("rc_two_stage")
    board = create_virtual_board("arduino", adc_profile="precision")
    out = board.step_plant(plant, u=2.5, dt=0.05)
    assert len(out["ai"]) == 2
    assert 0.0 <= out["ai"][0] <= 5.0
    assert 0.0 <= out["ao"] <= 5.0

    ni = create_virtual_board("nidaq", device="Dev2", resolution_bits=16, terminal="Diff")
    plant.reset()
    out_ni = ni.step_plant(plant, u=-3.0, dt=0.05, channels=["ai0"])
    assert len(out_ni["ai"]) == 1
    assert -10.0 <= out_ni["ai"][0] <= 10.0


def test_full_board_pins_floating_channels_and_digital_non_pwm():
    import numpy as np
    from virtual_lab.sim_web.boards import (
        ARDUINO_ANALOG_PINS,
        ARDUINO_DIGITAL_PINS,
        NIDAQ_AI_PINS,
        VirtualArduinoBoard,
        VirtualNidaqBoard,
    )
    from virtual_lab.sim_web.plants import create_plant

    assert len(ARDUINO_ANALOG_PINS) == 16 and ARDUINO_ANALOG_PINS[-1] == "A15"
    assert "D2" in ARDUINO_DIGITAL_PINS and "D46" in ARDUINO_DIGITAL_PINS
    assert len(NIDAQ_AI_PINS) == 8 and NIDAQ_AI_PINS[-1] == "ai7"

    ard = VirtualArduinoBoard()
    # Non-PWM digital pin snaps at 2.5 V threshold (matches desktop PYDAQ)
    assert ard.quantize_ao(1.8, output_channel="D2") == pytest.approx(0.0)
    assert ard.quantize_ao(3.2, output_channel="D2") == pytest.approx(5.0)
    # PWM pin uses 8-bit PWM quantization
    assert 1.7 < ard.quantize_ao(1.8, output_channel="D9 (PWM)") < 1.9

    plant = create_plant("rc_two_stage")
    rng = np.random.default_rng(42)
    for _ in range(100):
        step = ard.step_plant(plant, u=3.0, dt=0.05, channels=["A0", "A1", "A5"], output_channel="D9 (PWM)", rng=rng)
    assert len(step["ai"]) == 3
    # A0 and A1 are wired to the RC network (~3.0 V); A5 is unwired and floats near 0 V
    assert step["ai"][0] > 2.5 and step["ai"][1] > 2.5
    assert step["ai"][2] < 0.25

    ni = VirtualNidaqBoard(device="Dev2", resolution_bits=16, terminal="Diff")
    plant.reset()
    for _ in range(100):
        ni_step = ni.step_plant(plant, u=4.0, dt=0.05, channels=["Dev2/ai0", "Dev2/ai4"], rng=rng)
    assert ni_step["ai"][0] > 3.5
    assert abs(ni_step["ai"][1]) < 0.3


def test_ts_fast_boards_match_python_quantization(tmp_path):
    from virtual_lab.sim_web.boards import VirtualArduinoBoard, VirtualNidaqBoard

    bundle_js = tmp_path / "boards_fast.cjs"
    env = dict(os.environ, NODE_PATH=NODE_MODULES)
    subprocess.run(
        [
            NODE_BIN,
            "-e",
            (
                "require('esbuild').buildSync({"
                f"entryPoints: [{json.dumps(str(REPO_ROOT / 'virtual_lab' / 'src' / 'sim' / 'boards_fast.ts'))}],"
                f"bundle: true, format: 'cjs', outfile: {json.dumps(str(bundle_js))}"
                "});"
            ),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    proc = subprocess.run(
        [
            NODE_BIN,
            "-e",
            (
                f"const m = require({json.dumps(str(bundle_js))});"
                "console.log(JSON.stringify({"
                "ard_ai: m.quantizeArduinoAI(1.73),"
                "ard_ao: m.quantizeArduinoAO(2.31),"
                "half_codes: [m.quantizeArduinoAO(5 / 510), m.quantizeNidaqAO(5 / 8190)],"
                "ni12_ai: m.quantizeNidaqAI(3.14159, 12),"
                "ni12_ao: m.quantizeNidaqAO(2.75, 12, 0, 5),"
                "ni16_ai: m.quantizeNidaqAI(-4.271, 16),"
                "ni16_ao: m.quantizeNidaqAO(-4.271, 16, -10, 10)"
                "}));"
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(proc.stdout.strip())
    assert res["half_codes"] == [0, 0]
    ard = VirtualArduinoBoard()
    assert res["ard_ai"] == pytest.approx(ard.quantize_ai(1.73), abs=1e-9)
    assert res["ard_ao"] == pytest.approx(ard.quantize_ao(2.31), abs=1e-9)
    assert res["ni12_ai"] == pytest.approx(VirtualNidaqBoard(device="Dev1", resolution_bits=12).quantize_ai(3.14159), abs=1e-9)
    assert res["ni12_ao"] == pytest.approx(VirtualNidaqBoard(device="Dev1", resolution_bits=12).quantize_ao(2.75), abs=1e-9)
    assert res["ni16_ai"] == pytest.approx(VirtualNidaqBoard(device="Dev2", resolution_bits=16).quantize_ai(-4.271), abs=1e-9)
    assert res["ni16_ao"] == pytest.approx(VirtualNidaqBoard(device="Dev2", resolution_bits=16).quantize_ao(-4.271), abs=1e-9)


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("plant_id", ["rc_two_stage", "dc_motor", "thermal_rig", "solenoid_hysteresis"])
def test_measurement_noise_scales_without_changing_the_physical_state(family, plant_id):
    import numpy as np
    from virtual_lab.sim_web.boards import create_virtual_board
    from virtual_lab.sim_web.plants import create_plant

    board = create_virtual_board(family)
    baseline = board.terminal_noise_std()
    readings = []
    for scale in (0, 1, 1.5, 10):
        board.noise_scale = scale
        assert board.terminal_noise_std() == pytest.approx(baseline * scale)
        plant = create_plant(plant_id)
        rng = np.random.default_rng(19)
        readings.append([board.step_plant(plant, 2.5, .01, rng=rng)["ai"][0] for _ in range(100)])
        if scale == 0:
            reference = list(plant.state)
        np.testing.assert_array_equal(plant.state, reference)
    assert not np.array_equal(readings[0], readings[-1])
