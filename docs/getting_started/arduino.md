---
title: Arduino setup
description: Connect a supported Arduino, upload the unified PYDAQ firmware, select appropriate pins and run a first acquisition safely.
---
# Arduino setup

## Requirements

- A compatible Arduino board and USB data cable.
- A recognized serial device and the [PYDAQ unified firmware](../arduino_firmware.md).
- A signal inside the board's specified electrical limits and a common reference where appropriate.

## Prepare the device

1. Verify that the operating system detects the board. If the port does not appear in PYDAQ, install the USB/serial driver of the board, such as the Arduino IDE drivers or the CH340/CH341 driver of compatible boards, and reconnect it.
2. Upload the unified firmware using the PYDAQ GUI uploader (**Tools → Hardware Setup** with Arduino selected, supported on both Windows and Linux with on-demand `arduino-cli` download), or follow the manual Arduino IDE procedure in the [firmware guide](../arduino_firmware.md). On Linux, make sure your user has serial port permissions (e.g., membership in the `dialout` group).
3. Launch the PYDAQ interface, choose **Arduino** in the device family list at the top and select the serial port matching your board.
4. Choose an analog input and a sampling period. For outputs, use pins supported by your board; avoid the serial RX/TX pins and choose PWM-capable pins for PWM. Do not assume all digital pins produce analog voltages.

## First experiment

Open [Data Acquisition](../data_acquisition_arduino.md). Select a known safe input and acquire a short session. Confirm the voltage and time axes. PYDAQ defaults to a 10-bit, 0–5 V ADC range; verify that this matches your board and configuration.

Next: [Signal Generation](../signal_generation_arduino.md), [Open-Loop Experiment](../open_loop_experiment_arduino.md), [System Identification](../system_identification_arduino.md), [Performance Benchmark](../performance_benchmark.md).
