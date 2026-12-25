---
title: Interface gallery
description: Real desktop recordings of every PYDAQ v0.0.9 workflow on Arduino hardware, from acquisition and filtering to identification and closed-loop control.
---

# Interface gallery

Recorded live on an Arduino Mega 2560 connected to an RC circuit (`D3` → 2 kΩ → 22 µF → `GND`, voltage read on `A0`). Each clip walks through parameter setup and real hardware execution in PYDAQ v0.0.9.

## Acquisition and filtering

### Data Acquisition

Real-time analog acquisition on `A0` with timestamped board timing. See the [Arduino guide](data_acquisition_arduino.md).

![PYDAQ Data Acquisition live recording on Arduino](img/demos/data_acquisition.gif)

### Digital filtering

Real-time low-pass filtering applied to the acquired signal during the session. See the [Arduino guide](digital_filters_arduino.md).

![PYDAQ Digital Filtering live recording on Arduino](img/demos/digital_filters.gif)

## Signal Generation and Open-Loop Experiment

### Signal Generation

Built-in waveform generation (`PWM` / chirp / PRBS / sine / file) with live preview and board-filtered PWM pins. See the [Arduino guide](signal_generation_arduino.md).

![PYDAQ Signal Generation live recording on Arduino](img/demos/signal_generation.gif)

### Open-Loop Experiment — Step

Step excitation with automatic RC fit and real-time response plot. See the [Arduino guide](open_loop_experiment_arduino.md).

![PYDAQ Open-Loop Experiment step response live recording on Arduino](img/demos/open_loop_step.gif)

### Open-Loop Experiment — Chirp

Built-in chirp excitation and simultaneous response recording. See the [Arduino guide](open_loop_experiment_arduino.md).

![PYDAQ Open-Loop Experiment chirp live recording on Arduino](img/demos/open_loop_chirp.gif)

## System Identification

### Offline PRBS identification

Standard PRBS excitation followed by NARX / ARX model identification and free-run validation. See the [Arduino guide](system_identification_arduino.md).

![PYDAQ System Identification offline PRBS live recording on Arduino](img/demos/sysid_offline_prbs.gif)

### Automatic PRBS design

Step-based settling-time measurement that computes PRBS parameters automatically before identification. See the [Automatic PRBS design guide](automatic_prbs.md).

![PYDAQ Automatic PRBS design live recording on Arduino](img/demos/sysid_auto_prbs.gif)

### Live identification

Continuous streaming acquisition with rolling model updates and live free-run forecast. See the [Arduino guide](system_identification_arduino.md).

![PYDAQ Live Identification recording on Arduino](img/demos/sysid_live.gif)

### Multiobjective identification (Pareto)

Automatic static operating-point sweep, validation Pareto front (`01 Pareto front`), validation fit (`02 Model fit`), and on-demand independent test evaluation (`03 Model test`). See the [Arduino guide](system_identification_arduino.md).

![PYDAQ Multiobjective Identification Pareto front and Model test live recording on Arduino](img/demos/sysid_multiobjective.gif)

## Closed-Loop Control

### PID Control

Live transition from P to PI control on the RC plant followed by an online setpoint step (`2.5 V` → `3.5 V`). See the [Arduino guide](pid_control_arduino.md).

![PYDAQ PID Control live recording on Arduino](img/demos/pid_control.gif)

### LQR Control

Discrete-time LQR reference trajectory tracking (`0 V` → `2.0 V` → `3.5 V`) with real-time state and control plots. See the [Arduino guide](lqr_control_arduino.md).

![PYDAQ LQR Control live recording on Arduino](img/demos/lqr_control.gif)

### Data-Driven Control (NCbT)

Open-loop ZOH PRBS collection, one-shot NCbT estimation with default unit-delay reference model, and live closed-loop setpoint tracking (`2.5 V` → `3.5 V`). See the [Arduino guide](data_driven_control_arduino.md).

![PYDAQ Data-Driven Control NCbT live recording on Arduino](img/demos/data_driven_control.gif)

## Hardware tools

### Hardware Setup (Arduino firmware)

Detecting the connected board and checking the installed `PYDAQ4` firmware from **Tools → Hardware Setup**. See the [Arduino firmware guide](arduino_firmware.md).

![PYDAQ Hardware Setup firmware check live recording on Arduino](img/demos/firmware_upload.gif)

### Performance Benchmark

Measuring verified acquisition (`Precision` / `Performance`) and closed-loop control sampling limits on the connected board. See the [Performance Benchmark guide](performance_benchmark.md).

![PYDAQ Performance Benchmark live recording on Arduino](img/demos/benchmark.gif)
