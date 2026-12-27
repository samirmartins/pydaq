"""AVR firmware targets supported by PyDAQ and their identification methods."""

import os
import subprocess
from pathlib import Path

# Keys match the board names returned by the PYDAQ3 timing handshake.
BOARDS = {
    "UNO": ("Arduino Uno", "arduino:avr:uno"),
    "MEGA2560": ("Arduino Mega 2560", "arduino:avr:mega:cpu=atmega2560"),
    "MEGA1280": ("Arduino Mega (ATmega1280)", "arduino:avr:mega:cpu=atmega1280"),
    "NANO_OLD": ("Arduino Nano (Old Bootloader)", "arduino:avr:nano:cpu=atmega328old"),
    "NANO_NEW": ("Arduino Nano (New Bootloader)", "arduino:avr:nano"),
    "LEONARDO": ("Arduino Leonardo", "arduino:avr:leonardo"),
}
NANO = ("NANO_OLD", "NANO_NEW")

# Arduino AVR core boards.txt. Generic USB bridges do not identify the MCU.
USB_IDS = {
    "UNO": {(0x2341, pid) for pid in (0x0043, 0x0001, 0x0243, 0x006A)} | {(0x2A03, 0x0043)},
    "MEGA2560": {(0x2341, pid) for pid in (0x0010, 0x0042, 0x0210, 0x0242)}
    | {(0x2A03, 0x0010), (0x2A03, 0x0042)},
    "LEONARDO": {(vid, pid) for vid in (0x2341, 0x2A03) for pid in (0x0036, 0x8036)},
}

_MEGA_PWM = tuple(f"D{i}" for i in (*range(2, 14), 44, 45, 46))
_UNO_PWM = ("D3", "D5", "D6", "D9", "D10", "D11")
_LEONARDO_PWM = ("D3", "D5", "D6", "D9", "D10", "D11", "D13")

# Dedicated header pins for each supported board: (analog_count, max_digital_pin, pwm_pins).
BOARD_PINS = {
    "UNO": (6, 13, _UNO_PWM),
    "NANO": (8, 13, _UNO_PWM),
    "NANO_OLD": (8, 13, _UNO_PWM),
    "NANO_NEW": (8, 13, _UNO_PWM),
    "MEGA2560": (16, 53, _MEGA_PWM),
    "MEGA1280": (16, 53, _MEGA_PWM),
    "LEONARDO": (12, 13, _LEONARDO_PWM),
}


def board_pins(board):
    """Return ``(analog_inputs, digital_pins, pwm_pins)`` for a detected Arduino board."""
    key = board.strip().upper() if isinstance(board, str) else None
    analog_count, max_digital, pwm = BOARD_PINS.get(key, (16, 53, _MEGA_PWM))
    return (
        [f"A{i}" for i in range(analog_count)],
        [f"D{i}" for i in range(2, max_digital + 1)],
        list(pwm),
    )


def usb_model(port):
    identity = getattr(port, "vid", None), getattr(port, "pid", None)
    return next((key for key, ids in USB_IDS.items() if identity in ids), None)


def probe_bootloader(cli, sketch, port, flags):
    """Check AVR signatures without writing. Opening the port resets the board."""
    properties = subprocess.run(
        [cli, "compile", "--show-properties", "--fqbn", BOARDS["MEGA2560"][1], sketch],
        capture_output=True,
        text=True,
        creationflags=flags,
    )
    prefix = "runtime.tools.avrdude.path="
    location = next(
        (line[len(prefix) :] for line in properties.stdout.splitlines() if line.startswith(prefix)),
        None,
    )
    if not location:
        return ()
    root = Path(location)
    tool = root / "bin" / ("avrdude.exe" if os.name == "nt" else "avrdude")
    for chip, protocol, speed, models in (
        ("atmega2560", "wiring", "115200", ("MEGA2560",)),
        ("atmega328p", "arduino", "115200", ("UNO", "NANO_NEW")),
        ("atmega328p", "arduino", "57600", ("NANO_OLD",)),
        ("atmega1280", "arduino", "57600", ("MEGA1280",)),
    ):
        try:
            result = subprocess.run(
                [
                    str(tool),
                    "-C",
                    str(root / "etc" / "avrdude.conf"),
                    "-n",
                    "-p",
                    chip,
                    "-c",
                    protocol,
                    "-b",
                    speed,
                    "-P",
                    port,
                ],
                capture_output=True,
                timeout=3,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired:
            continue
        except OSError:
            return ()
        if result.returncode == 0:
            return models
    return ()
