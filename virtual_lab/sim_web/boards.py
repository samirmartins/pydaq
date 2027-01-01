"""Virtual Arduino (0-5 V, 10-bit ADC, 8-bit PWM) and NI-DAQ (+/-10 V, 12/16-bit) boards."""

from __future__ import annotations

from typing import Any

import numpy as np

from pydaq.utils.arduino_blocks import ADC_PROFILES, adc_scan_floor

from .plants import PhysicalPlant

TERMINAL_NOISE_STD = {
    "Diff": 0.0025,
    "NRSE": 0.0055,
    "RSE": 0.0110,
}

NIDAQ_MODELS = {
    "Dev1": ("USB-6008", 12, 0.0, 5.0),
    "Dev2": ("USB-6211", 16, -10.0, 10.0),
}

ARDUINO_PORTS = (
    {"port": "COM1", "label": "COM1 — Arduino Uno (PYDAQ4)"},
    {"port": "COM3", "label": "COM3 — Arduino Mega 2560 (PYDAQ4)"},
    {"port": "ttyACM0", "label": "ttyACM0 — Arduino Uno (Linux)"},
)


ARDUINO_ANALOG_PINS = tuple(f"A{i}" for i in range(16))
UNO_PWM_PINS = ("D3", "D5", "D6", "D9", "D10", "D11")
ARDUINO_PWM_PINS = tuple(f"D{i}" for i in (*range(2, 14), 44, 45, 46))
ARDUINO_DIGITAL_PINS = tuple(f"D{i}" for i in range(2, 54))
NIDAQ_AI_PINS = tuple(f"ai{i}" for i in range(8))
NIDAQ_AO_PINS = ("ao0", "ao1")


def _normalize_pin(pin: str) -> str:
    return pin.strip().split(" ")[0].split("/")[-1]


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def actuator_index(board, outputs: list[str]) -> int | None:
    """Standalone tasks without a bench retain their original first-output route."""
    if not board.wiring:
        return 0
    return next((i for i, name in enumerate(outputs)
                 if _normalize_pin(name) == _normalize_pin(board.wiring["actuator"])), None)


def _sample_channel_voltage(
    pin: str,
    res: dict[str, Any],
    *,
    is_nidaq: bool,
    wiring: dict[str, str] | None,
    rng: np.random.Generator | None,
) -> float:
    norm = _normalize_pin(pin).lower()
    if wiring:
        for sensor, key in (("primary", "ch0"), ("secondary", "ch1")):
            if norm == _normalize_pin(wiring[sensor]).lower():
                return float(res[key])
    elif norm in ("a0", "ai0", "ch0"):
        return float(res["ch0"])
    elif norm in ("a1", "ai1", "ch1"):
        return float(res["ch1"])
    # Unwired analog pin: tiny board crosstalk + open-channel thermal noise
    crosstalk = 0.015 * float(res["ch0"])
    sigma = 0.008 if is_nidaq else 0.015
    noise = float(rng.normal(0.0, sigma)) if rng is not None else 0.0
    return crosstalk + noise


class VirtualArduinoBoard:
    """Emulates an Arduino Uno/Mega running PYDAQ4 over a physical plant model."""

    family = "arduino"
    ao_min = 0.0
    ao_max = 5.0

    def __init__(self, port: str = "COM1", adc_profile: str = "precision", firmware_version: str = "PYDAQ4") -> None:
        if adc_profile not in ADC_PROFILES:
            raise ValueError(f"Invalid ADC profile '{adc_profile}'. Choose 'precision' or 'performance'.")
        self.port = port
        mega = port == "COM3"
        self.analog = ARDUINO_ANALOG_PINS if mega else ARDUINO_ANALOG_PINS[:6]
        self.digital = ARDUINO_DIGITAL_PINS if mega else ARDUINO_DIGITAL_PINS[:12]
        self.pwm = ARDUINO_PWM_PINS if mega else UNO_PWM_PINS
        self.adc_profile = adc_profile
        self.firmware_version = firmware_version
        self._fault: str | None = None

    @property
    def device_label(self) -> str:
        return f"{self.port} ({self.firmware_version})"

    def quantize_ai(self, voltage: float) -> float:
        clamped = _clamp(float(voltage), 0.0, 5.0)
        code = round((clamped / 5.0) * 1023.0)
        return code * (5.0 / 1023.0)

    def quantize_ao(self, voltage: float, output_channel: str | None = None) -> float:
        clamped = _clamp(float(voltage), 0.0, 5.0)
        pin = _normalize_pin(output_channel).upper() if output_channel else None
        if pin and pin not in self.digital:
            raise ValueError(f"Output {pin} unavailable on {self.port}.")
        if pin and pin not in self.pwm:
            # Non-PWM digital pin: 5 V above 2.5 V, otherwise 0 V (matches desktop PYDAQ)
            return 5.0 if clamped > 2.5 else 0.0
        code = round((clamped / 5.0) * 255.0)
        return (code / 255.0) * 5.0

    def min_scan_period_us(self, num_channels: int = 1) -> int:
        return int(adc_scan_floor(self.adc_profile, max(1, int(num_channels))))

    def validate_period(self, ts_s: float, num_channels: int = 1) -> None:
        min_us = self.min_scan_period_us(num_channels)
        if float(ts_s) * 1e6 < min_us:
            raise ValueError(
                f"Sample period too short for the {self.adc_profile} ADC profile. "
                f"Choose at least {min_us:g} us."
            )

    def set_fault(self, fault: str | None) -> None:
        self._fault = fault

    def check_firmware(self) -> dict[str, Any]:
        if self._fault == "disconnected":
            return {"ok": False, "version": None, "message": f"Port {self.port} is disconnected."}
        model = "Arduino Mega 2560" if self.port == "COM3" else "Arduino Uno"
        if self._fault == "legacy_firmware" or self.firmware_version == "PYDAQ3":
            return dict(ok=True, version="PYDAQ3", board_model=model,
                        message=f"Firmware verified: PYDAQ3 · {model}. Simulate an upload to enable PYDAQ4 ADC profiles.")
        if self._fault == "missing_firmware" or self.firmware_version != "PYDAQ4":
            return {
                "ok": False,
                "version": None,
                "message": "PYDAQ4 firmware not detected on this virtual board.",
            }
        if self._fault == "unknown_board_model":
            return dict(ok=True, version="PYDAQ4", message="PYDAQ4 firmware verified, but the board model was not detected.")
        return {"ok": True, "version": "PYDAQ4", "board_model": model, "message": f"PYDAQ4 firmware verified · {model}."}

    def upload_firmware(self, *, board_model: str | None = None) -> dict[str, Any]:
        if self._fault == "upload_failed":
            return {"ok": False, "version": None, "message": "Simulated avrdude upload failure: sync timed out."}
        if self._fault == "disconnected":
            return {"ok": False, "version": None, "message": f"Cannot upload: port {self.port} is disconnected."}
        model = "Arduino Mega 2560" if self.port == "COM3" else "Arduino Uno"
        if self._fault == "unknown_board_model" and not board_model:
            return dict(ok=False, version=None, needs_board_model=True,
                        message="No firmware written. Select the board model, then click Upload firmware.")
        if board_model and board_model != model:
            return dict(ok=False, version=None, message="Select the matching virtual board model.")
        self.firmware_version = "PYDAQ4"
        self._fault = None
        return dict(ok=True, version="PYDAQ4", board_model=model, message="PYDAQ4 firmware uploaded successfully.")

    def ensure_ready(self) -> None:
        if self._fault == "disconnected":
            raise ConnectionError(f"Arduino board on {self.port} is disconnected.")
        if self._fault == "missing_firmware":
            raise RuntimeError("PYDAQ4 firmware not detected! Open Tools > Hardware Setup to upload firmware.")

    wiring: dict[str, str] | None = None
    noise_scale = 1.0

    def terminal_noise_std(self) -> float:
        return 0.004 * self.noise_scale

    def step_plant(
        self,
        plant: PhysicalPlant,
        u: float,
        dt: float,
        *,
        channels: list[str] | None = None,
        output_channel: str | None = None,
        disturbance: float = 0.0,
        rng: np.random.Generator | None = None,
    ) -> dict[str, Any]:
        self.ensure_ready()
        for pin in channels or []:
            if _normalize_pin(pin).upper() not in self.analog:
                raise ValueError(f"Input {pin} unavailable on {self.port}.")
        ao_v = self.quantize_ao(u, output_channel=output_channel)
        res = plant.step(
            ao_v if not output_channel or actuator_index(self, [output_channel]) is not None else 0.,
            dt,
            disturbance=disturbance,
            board_family=self.family,
            noise_std=self.terminal_noise_std(),
            rng=rng,
        )
        selected = channels or ["A0", "A1"]
        ai_vals = [
            self.quantize_ai(_sample_channel_voltage(pin, res, wiring=self.wiring, is_nidaq=False, rng=rng))
            for pin in selected
        ]
        return {"ao": ao_v, "ai": ai_vals, "raw": res}


class VirtualNidaqBoard:
    """Emulates an NI-DAQ USB-6008 (12-bit, AI +/-10 V, AO 0-5 V) or USB-6211 (16-bit, +/-10 V)."""

    family = "nidaq"
    ai_min = -10.0
    ai_max = 10.0

    def __init__(self, device: str = "Dev1", resolution_bits: int | None = None, terminal: str = "Diff") -> None:
        if terminal not in TERMINAL_NOISE_STD:
            raise ValueError(f"Invalid terminal config '{terminal}'. Choose Diff, RSE, or NRSE.")
        model_name, default_bits, ao_min, ao_max = NIDAQ_MODELS.get(device, ("USB-6008", 12, 0.0, 5.0))
        bits = default_bits if resolution_bits is None else int(resolution_bits)
        if bits not in (12, 16):
            raise ValueError("NI-DAQ resolution_bits must be 12 or 16.")
        self.device = device
        self.model_name = model_name
        self.resolution_bits = bits
        self.terminal = terminal
        self.ao_min = float(ao_min)
        self.ao_max = float(ao_max)
        self._fault: str | None = None

    @property
    def device_label(self) -> str:
        return f"{self.device} ({self.model_name})"

    def _quantize_range(self, voltage: float, lo: float, hi: float) -> float:
        clamped = _clamp(float(voltage), lo, hi)
        levels = float((1 << self.resolution_bits) - 1)
        span = hi - lo
        code = round(((clamped - lo) / span) * levels)
        return (code / levels) * span + lo

    def quantize_ai(self, voltage: float) -> float:
        return self._quantize_range(voltage, self.ai_min, self.ai_max)

    def quantize_ao(self, voltage: float) -> float:
        return self._quantize_range(voltage, self.ao_min, self.ao_max)

    wiring: dict[str, str] | None = None
    noise_scale = 1.0

    def terminal_noise_std(self) -> float:
        return TERMINAL_NOISE_STD[self.terminal] * self.noise_scale

    def set_fault(self, fault: str | None) -> None:
        self._fault = fault

    def ensure_ready(self) -> None:
        if self._fault == "driver_missing":
            raise RuntimeError("NI-DAQmx drivers not detected (simulated fault).")
        if self._fault == "disconnected":
            raise ConnectionError(f"NI-DAQ device {self.device} is disconnected.")
        if self._fault == "timeout":
            raise TimeoutError(f"NI-DAQ read on {self.device} timed out.")

    def step_plant(
        self,
        plant: PhysicalPlant,
        u: float,
        dt: float,
        *,
        channels: list[str] | None = None,
        output_channel: str | None = None,
        disturbance: float = 0.0,
        rng: np.random.Generator | None = None,
        output_limits: tuple[float, float] | None = None,
    ) -> dict[str, Any]:
        self.ensure_ready()
        # A native task may configure a narrower range than the device's full range.
        ao_v = self._quantize_range(u, *output_limits) if output_limits else self.quantize_ao(u)
        res = plant.step(
            ao_v if not output_channel or actuator_index(self, [output_channel]) is not None else 0.,
            dt,
            disturbance=disturbance,
            board_family=self.family,
            noise_std=self.terminal_noise_std(),
            rng=rng,
        )
        selected = channels or ["ai0", "ai1"]
        ai_vals = [
            self.quantize_ai(_sample_channel_voltage(pin, res, wiring=self.wiring, is_nidaq=True, rng=rng))
            for pin in selected
        ]
        return {"ao": ao_v, "ai": ai_vals, "raw": res}


def create_virtual_board(family: str, **kwargs: Any) -> VirtualArduinoBoard | VirtualNidaqBoard:
    if family == "arduino":
        return VirtualArduinoBoard(**kwargs)
    if family == "nidaq":
        return VirtualNidaqBoard(**kwargs)
    raise ValueError(f"Unknown board family '{family}'. Choose 'arduino' or 'nidaq'.")
