<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/samirmartins/pydaq/99ca0aa7c4a4a7bfc4878a9d7af34110e0fd12aa/logo/svg/signature-dark.svg">
    <img src="https://raw.githubusercontent.com/samirmartins/pydaq/99ca0aa7c4a4a7bfc4878a9d7af34110e0fd12aa/logo/svg/signature-light.svg" alt="PYDAQ — Data Acquisition and Experimental Analysis with Python" width="55%">
  </picture>
</p>

<div align="center">

[![PyPI version](https://img.shields.io/pypi/v/pydaq?color=007574)](https://pypi.org/project/pydaq/)
[![License](https://img.shields.io/pypi/l/pydaq?color=007574)](https://opensource.org/licenses/BSD-3-Clause)
[![python](https://img.shields.io/pypi/pyversions/pydaq?color=007574)](https://pypi.org/project/pydaq/)
[![status](https://img.shields.io/pypi/status/pydaq?color=007574)](https://pypi.org/project/pydaq/)
[![tests](https://github.com/samirmartins/pydaq/actions/workflows/tests.yml/badge.svg)](https://github.com/samirmartins/pydaq/actions/workflows/tests.yml)
[![coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/samirmartins/pydaq/badges/coverage.json)](https://github.com/samirmartins/pydaq/actions/workflows/tests.yml)
[![contributors](https://img.shields.io/github/contributors/samirmartins/pydaq?color=007574)](https://github.com/samirmartins/pydaq/graphs/contributors)
[![downloads](https://static.pepy.tech/badge/pydaq/month)](https://pepy.tech/projects/pydaq)
[![openissues](https://img.shields.io/github/issues/samirmartins/pydaq?color=007574)](https://github.com/samirmartins/pydaq/issues)
[![issuesclosed](https://img.shields.io/github/issues-closed-raw/samirmartins/pydaq?color=007574)](https://github.com/samirmartins/pydaq/issues)
[![forks](https://img.shields.io/github/forks/samirmartins/pydaq?color=007574&style=social)](https://github.com/samirmartins/pydaq/network/members)
[![stars](https://img.shields.io/github/stars/samirmartins/pydaq?color=007574&style=social)](https://github.com/samirmartins/pydaq/stargazers)

</div>

<h3 align="center">
  <a href="https://www.pydaq.org">www.pydaq.org</a>
</h3>

PYDAQ is a Python package for data acquisition, signal generation, system identification, digital filtering, and real-time control using Arduino and NI-DAQ devices.

It provides a unified graphical interface, a Python API, and Jupyter notebook examples for laboratory experiments, rapid prototyping, teaching, and research workflows.

---

## Capabilities

PYDAQ supports the following experimental workflows:

| Capability | Description |
| :--- | :--- |
| Data Acquisition | Acquire, plot, and save single- or multi-channel data from Arduino or NI-DAQ boards |
| Signal Generation | Send user-defined 1D or 2D multi-channel input signals (analog, digital, and PWM) |
| Step Response | Run automatic step-response tests with Ziegler-Nichols PID gain estimation |
| Excitation design | Design a PRBS from a step response or choose APRBS, multisine, chirp, band-limited noise, ternary PRS or double pulse |
| System Identification | Fit ARX and NARX models with [SysIdentPy](https://www.sysidentpy.org), compare live or offline fits, explore Pareto fronts and export models |
| Digital filtering | Apply FIR and IIR filters directly to acquired data in real time |
| PID Control | Run real-time or simulated P, PI, PD, and PID control with anti-windup and sensor calibration |
| LQR Control | Simulate or implement Linear Quadratic Regulator control with reference and trajectory tracking |
| Data-Driven Control | Estimate fixed-structure controllers directly from data using NCbT ([pyncbt](https://pypi.org/project/pyncbt/)) |
| Cross-platform Arduino firmware | One-click automated Arduino firmware upload on Windows and Linux (on-demand `arduino-cli`) |
| Performance Benchmark | Estimate the maximum reliable sampling frequency supported by the local system |

Arduino acquisition and control support PYDAQ3 and the bundled [PYDAQ4 firmware](https://pydaq.org/arduino_firmware/). Upload PYDAQ4 for timer-triggered continuous input and the two ADC benchmark profiles. Saved Arduino measurement times come from the board. Check `timing.json` for sampling intervals and losses.

Further details about benchmarking are available in the [Performance Benchmark documentation](https://pydaq.org/benchmarking/).

---

## Installation

Install PYDAQ with `pip`:

```console
pip install pydaq
```

Main dependencies include `numpy`, `scipy`, `pyqtgraph`, `pyserial`, `nidaqmx`, `PySide6-Essentials`, `sysidentpy`, and `pyncbt`. This release pins SysIdentPy to `0.9.2` so model selection and exports use the same release of the library. Use separate Python environments for projects that require a different SysIdentPy. Matplotlib is included in the optional test dependencies.

**Hardware notes:**

- Arduino workflows do not require NI-DAQmx drivers and support automated firmware upload on both Windows and Linux (`arduino-cli` is downloaded on demand).
- NI-DAQ workflows require the [NI-DAQmx drivers](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html#494676).

PYDAQ requires **Python 3.10 or newer** (`>=3.10`). The CI matrix covers Python 3.10, 3.13, and 3.14 on Linux and Windows. See the [installation guide](https://pydaq.org/getting_started/installation/) for compatibility and hardware requirements.

---

## Graphical user interface

After installation, run this command in your terminal:

```console
pydaq
```

Or open the same interface from Python:

```python
import pydaq

pydaq.gui()
```

More details are available in the [documentation](https://pydaq.org) and in the [15 Jupyter notebook examples](https://github.com/samirmartins/pydaq/blob/main/examples/README.md) (including 8 offline simulation notebooks that require no hardware).

---

## Screenshots

<p align="center">
  <img src="https://raw.githubusercontent.com/samirmartins/pydaq/99ca0aa7c4a4a7bfc4878a9d7af34110e0fd12aa/docs/img/pydaq_overview.gif" alt="PYDAQ interface preview covering data acquisition, filtering, signal generation, identification and control" class="center" width="90%">
</p>

---

## Contributing

Contributions are welcome. Please read the [contribution guide](https://github.com/samirmartins/pydaq/blob/main/CONTRIBUTING.md) before submitting a pull request.

---

## Citation

[![DOI](https://joss.theoj.org/papers/10.21105/joss.05662/status.svg)](https://doi.org/10.21105/joss.05662)

This is the **seminal publication** of the PYDAQ project and should be cited in any work that uses PYDAQ.

- Martins, S. A. M. (2023). *PYDAQ: Data Acquisition and Experimental Analysis with Python*. Journal of Open Source Software, 8(92), 5662. https://doi.org/10.21105/joss.05662

```bibtex
@article{Martins_PYDAQ_Data_Acquisition_2023,
  author  = {Martins, Samir Angelo Milani},
  doi     = {10.21105/joss.05662},
  journal = {Journal of Open Source Software},
  month   = dec,
  number  = {92},
  pages   = {5662},
  title   = {{PYDAQ: Data Acquisition and Experimental Analysis with Python}},
  url     = {https://joss.theoj.org/papers/10.21105/joss.05662},
  volume  = {8},
  year    = {2023}
}
```

Additional related publications (SBAI 2025 and CBA 2026) are listed on the [publications and citation page](https://pydaq.org/research/publications/).
