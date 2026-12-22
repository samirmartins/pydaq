---
title: Releases and changelog
description: Find published PYDAQ package versions, release metadata, source history and the existing project changelog.
---
# Releases and changelog

The [PyPI package page](https://pypi.org/project/pydaq/) is the official source for published packages and version metadata.

## Recent highlights

### 0.0.9

- **Excitation design** for System Identification and Data-Driven Control. [Design a PRBS from a step](../automatic_prbs.md) or choose from [six additional signals](../excitation_signals.md).
- **System Identification** with live fitting, offline selection on separate training, validation and test intervals, and [MERR and AILS Pareto analysis](../identification_models.md#multiobjective-identification).
- **Model comparison and export** with configurable term selection, basis functions and estimators, incremental H(z) and inverse Tustin H(s) for ARX models, and SysIdentPy `.syspy` files.
- **Three [offline notebooks](../jupyter_notebooks.md#offline-system-identification-examples)** covering excitation design, ARX models and multiobjective identification.
- **Desktop startup** with a splash screen, reuse of the open window and on-demand loading of SysIdentPy. Python 3.14 joins the Linux and Windows test matrix.

### 0.0.8.1

- Arduino firmware detection and clock calibration fixes on Windows.
- NI-DAQ device detection fix in desktop builds.

### 0.0.8

- **Data-Driven Control** with NCbT ([pyncbt](https://pypi.org/project/pyncbt/)) on Arduino, NI-DAQ and simulation, developed by [João Pedro](https://github.com/JoaoLeroy/).
- **New desktop interface:** one window with every experiment, session summaries and help for each guide. Launch with `pydaq` or `pydaq.gui()`.
- **Desktop apps:** Windows `.exe` and Linux `.AppImage` built for each release.
- **New Arduino firmware (PYDAQ4):** board-timed sampling, faster USB link, inputs up to `A15` and pins up to `D53`, and upload from the interface (package ~94% smaller). Upload it again after updating.
- **More accurate experiments:** output changes applied at the exact sample, lost samples reported, and a `timing.json` with every recording.
- **NI-DAQ:** hardware-timed acquisition and generation, outputs back to 0 V after each session, and inputs filtered by terminal configuration.
- **Performance Benchmark** for acquisition and control on Arduino and NI-DAQ.
- **Better results and plots:** identification report with LaTeX export, live PID terms, LQR gain and poles while editing, and reset view, crosshair and PNG export on every plot.
- **Documentation and examples:** new site with real Arduino sessions, error dictionary, and 12 Jupyter notebooks.
- **Python ≥ 3.10**, 80+ bug fixes and more than 1,500 automated tests on Linux and Windows.

### Earlier versions

- **0.0.7 / 0.0.7.1 (June 2026):** LQR control with reference/trajectory tracking, multi-board Arduino firmware upload, and improved hardware error handling.
- **0.0.6 / 0.0.6.1:** Real-time FIR/IIR digital filters, PID control, sampling-rate benchmarking, and unified multi-channel Arduino firmware.
- **0.0.5:** Real-time system identification (`GetModel`) integrated with SysIdentPy.

## Links

- [Full project changelog](https://github.com/samirmartins/pydaq/blob/main/CHANGELOG)
- [GitHub Releases](https://github.com/samirmartins/pydaq/releases)
- [Installation and compatibility](../getting_started/installation.md)
