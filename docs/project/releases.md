---
title: Releases and changelog
description: Find published PYDAQ package versions, release metadata, source history and the existing project changelog.
---
# Releases and changelog

The [PyPI package page](https://pypi.org/project/pydaq/) is the official source for published packages and version metadata.

## Recent highlights

### 0.0.8

**Data-Driven Control.** Controllers estimated directly from data with NCbT ([pyncbt](https://pypi.org/project/pyncbt/)), on Arduino, NI-DAQ and offline simulation: PRBS collection, controller estimation and real-time control in one cycle. This module was developed by [João Pedro](https://github.com/JoaoLeroy/).

**New desktop interface.** One window with every experiment in a left rail, a session summary beside each form, an end-of-session notice with the save folder, the timing quality and the Ziegler-Nichols gains, and a Help button that opens the matching guide. Run `pydaq` in a terminal or `pydaq.gui()` in Python. In a script, `pydaq.gui()` returns the result of the last session (identified model, PID session, data-driven result, among others); in Jupyter or Spyder it reuses the Qt session already running ([details](../reference/index.md#desktop-interface)).

**Desktop apps.** Each version tag builds a Windows `.exe` and a Linux `.AppImage`, and checks that both open.

**Arduino firmware and timing.**

- New firmware (PYDAQ4): the board times every sample and sends binary frames with a checksum; continuous timer-triggered ADC blocks, two ADC profiles (maximum precision and maximum performance) and UART rates negotiated up to 2 Mbaud, kept at 1 Mbaud when the board clock is more than 1% off. Upload the firmware again: boards with the 0.0.7 firmware are no longer recognized.
- Up to 6 inputs at once from `A0` to `A15` and outputs from `D2` to `D53` on boards that have them, such as the Mega; the interface blocks the pins a board lacks.
- Upload from the interface on Windows and Linux, with `arduino-cli` downloaded on demand, which cut the PyPI package by about 94%.
- Output changes of Step Response and System Identification are applied at their exact samples, so the USB delay no longer distorts the identified model; lost samples are reported and no longer shift `time.dat`.
- PID, LQR and Data-Driven control run with a board-timed schedule and confirmed outputs; a computer pause skips one PID cycle instead of ending the session.

**NI-DAQ.** Hardware-timed acquisition and signal generation, with software timing for devices without an output clock (e.g. USB-6008); outputs return to 0 V after a session, with a warning if that fails; the input lists offer only the inputs that accept the selected terminal configuration; the Data-Driven cycle estimates ρ from recorded files and reports cancelled or failed sessions.

**Performance Benchmark.** Separate limits for acquisition and closed-loop control on Arduino and NI-DAQ, with repeated confirmation, a safety margin, both ADC profiles compared, and recommendations stored per board, firmware and computer.

**Experiments and plots.**

- System Identification: one results window with the model, H[z], the ERR table, validation and residuals, **Copy LaTeX** and a Markdown report; PRBS preview; sessions too short to train or validate are blocked.
- PID: control action plotted with a saturation indicator and live P, I and D terms; changing Ki keeps the integral action.
- LQR: the matrix editor shows the gain K and the closed-loop poles as you type; channels must match the matrices.
- Plots: reset view, crosshair and PNG export on every window; live plots can follow the last 10 or 30 s and show the sample count, measured period and gaps; the filter response shows every channel and |H(f)| in linear or dB.
- Recordings save a `timing.json` that describes the clock, the intervals and whether the timing is valid. Data-Driven files on NI-DAQ use the Arduino names.

**Documentation and examples.** New documentation site with screenshots and recordings from real Arduino sessions, an error dictionary, and publications (JOSS 2023, SBAI 2025, CBA 2026). Fourteen Jupyter notebooks: 5 offline simulations and 9 hardware experiments, most for Arduino or NI-DAQ by changing `board`.

**Requirements and quality.** Python `>=3.10` with unused dependencies removed. More than 80 bugs fixed across acquisition, identification, PID, LQR, Data-Driven Control, filters and the interface, including protection of the serial pins `D0`/`D1` and PWM clamping. More than 1,500 automated tests run on Linux and Windows, with every notebook executed on simulated boards.

### Earlier versions

- **0.0.7 / 0.0.7.1 (June 2026):** LQR control with reference/trajectory tracking, multi-board Arduino firmware upload, and improved hardware error handling.
- **0.0.6 / 0.0.6.1:** Real-time FIR/IIR digital filters, PID control, sampling-rate benchmarking, and unified multi-channel Arduino firmware.
- **0.0.5:** Real-time system identification (`GetModel`) integrated with SysIdentPy.

## Links

- [Full project changelog](https://github.com/samirmartins/pydaq/blob/main/CHANGELOG)
- [GitHub Releases](https://github.com/samirmartins/pydaq/releases)
- [Installation and compatibility](../getting_started/installation.md)
