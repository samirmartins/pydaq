---
title: Releases and changelog
description: Find published PYDAQ package versions, release metadata, source history and the existing project changelog.
---
# Releases and changelog

The [PyPI package page](https://pypi.org/project/pydaq/) is the official source for published packages and version metadata.

## Recent highlights

### 0.0.10 (in development)

- [OPC UA/Fieldbus](../getting_started/opcua.md) and [Modbus TCP/RTU](../getting_started/modbus.md) using a common extensible device backend.
- Engineering-unit tag maps, industrial safety policies, communication diagnostics and simulated protocol servers.
- Acquisition, excitation, identification, and interactive PID/DDC and LQR workflows using mapped industrial tags.
- Two additional offline industrial simulation notebooks and progressive field-validation guides.

### 0.0.9

- **Python API:** [Experiment names now match the desktop interface](../reference/index.md#migrating-to-009). The previous names remain available with a deprecation warning.
- **Open-Loop Experiment (evolved from Step Response):** run classic step tests (with Ziegler-Nichols PID tuning) or apply built-in and custom waveforms (sine, square, chirp, PRBS, multisine, `.dat` files) with simultaneous acquisition and live preview.
- **Signal Generation with Arduino PWM & built-in waveforms:** drive `[0, 5] V` signals as 8-bit PWM (`0–255`) on board-filtered PWM pins, choose built-in waveforms or `.dat` files with live preview, and inspect right-hand PWM axes across Arduino output plots.
- **Automatic PRBS design & six new excitations:** enabled by default in the desktop GUI for System Identification and Data-Driven Control using an adaptive [step probe](../automatic_prbs.md), single-period planning, and timing suggestion dialogs, plus APRBS, multisine, chirp, band-limited noise, ternary PRS, and double pulse ([excitation signals](../excitation_signals.md)).
- **[Live identification](../identification_models.md#read-metrics-from-live-and-offline-identification):** starts fitting from 10 samples with exact validation splits, live model equation and RRSE trend, and synced input/output panels. Automatic offline selection reserves an independent test interval.
- **[Model comparison](../identification_models.md#read-and-compare-results) & export:** compare fits (including saved `.syspy` models) on the same recording and validation split, configure AICc, BIC, AOLS, Fourier basis and estimator options in **Model settings**, and inspect incremental H(z) and inverse Tustin H(s) transfer functions for ARX models.
- **[Multiobjective identification](../identification_models.md#multiobjective-identification):** MERR and AILS Pareto analysis defaulting to an automatic static sweep (with auto-tuned hold times), scatter operating-point plots, clear training/validation/test labels, automatic Pareto selection, and a dedicated **03 Model test** tab.
- **Unified timestamped experiment folders:** every workflow saves its `.dat` files and a single `timing.json` inside a timestamped folder (preventing overwrites across repeated runs).
- **Board-aware Arduino pins, calibration cache & benchmark:** Arduino selectors automatically filter to the detected board's pins (and PWM pins where required), clock calibration is cached per board, and Performance Benchmark reports Precision and Performance profiles for Data Acquisition, Open-Loop (Step), and System Identification.
- **Desktop startup, notebooks & Python 3.14:** branded splash screen, single-instance window reuse, lazy SysIdentPy loading, updated hardware and offline [Jupyter notebooks](../jupyter_notebooks.md), standardized practical defaults, and full Python 3.14 support on Linux and Windows.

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
- [Quickstart](../getting_started/quickstart.md)
