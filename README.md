<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/samirmartins/pydaq/99ca0aa7c4a4a7bfc4878a9d7af34110e0fd12aa/logo/svg/signature-dark.svg">
    <img src="https://raw.githubusercontent.com/samirmartins/pydaq/99ca0aa7c4a4a7bfc4878a9d7af34110e0fd12aa/logo/svg/signature-light.svg" alt="PYDAQ - Data Acquisition and Experimental Analysis with Python" width="55%">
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

<h2 align="center">
  <a href="https://www.pydaq.org">www.pydaq.org</a> 
</h2>

PYDAQ is a Python package for data acquisition, signal generation, system identification, digital filtering, and real-time control using Arduino, NI-DAQ, OPC UA/Fieldbus and Modbus TCP/RTU devices.

It provides a unified graphical interface, a Python API, and Jupyter notebook examples for laboratory experiments, rapid prototyping, teaching, and research workflows.

---

## Capabilities

PYDAQ supports the following experimental workflows:

| Capability | Description |
| :--- | :--- |
| Data Acquisition | Acquire, plot, and save single- or multi-channel data from Arduino, NI-DAQ or industrial tags |
| Signal Generation | Send built-in waveforms (step, sine, square, chirp, PRBS, multisine) or `.dat` files with live preview (analog, digital, and Arduino 0–255 PWM) |
| Open-Loop Experiment | Run step-response tests (with Ziegler-Nichols PID tuning) or apply arbitrary custom waveforms while acquiring simultaneously |
| Excitation design | Design a PRBS from a step response or choose APRBS, multisine, chirp, band-limited noise, ternary PRS or double pulse |
| System Identification | Fit ARX and NARX models with [SysIdentPy](https://www.sysidentpy.org), compare live or offline fits, explore Pareto fronts and export models |
| Digital filtering | Apply FIR and IIR filters directly to acquired data in real time |
| PID Control | Run real-time or simulated P, PI, PD, and PID control with anti-windup and sensor calibration |
| LQR Control | Simulate or implement Linear Quadratic Regulator control with reference and trajectory tracking |
| Data-Driven Control | Estimate fixed-structure controllers directly from data using NCbT ([pyncbt](https://pypi.org/project/pyncbt/)) |
| Cross-platform Arduino firmware | One-click automated Arduino firmware upload on Windows and Linux (on-demand `arduino-cli`) |
| Performance Benchmark | Estimate the maximum reliable sampling frequency supported by the local system |

Arduino acquisition and control support PYDAQ3 and the bundled [PYDAQ4 firmware](https://pydaq.org/arduino_firmware/). Upload PYDAQ4 for timer-triggered continuous input and the two ADC benchmark profiles. Saved Arduino measurement times come from the board, and every experiment saves its data and `timing.json` inside a timestamped folder.

Further details about benchmarking are available in the [Performance Benchmark documentation](https://pydaq.org/performance_benchmark/).

---

## Using PYDAQ

PYDAQ can be used through its graphical interface (GUI) or programmatically from the command line, Python scripts, and Jupyter notebooks.

- **PYDAQ Virtual Lab:** Try PYDAQ online with virtual Arduino and NI-DAQ boards and four simulated plants (RC Network, DC Motor, Thermal Rig, and Solenoid) at [pydaq.org/virtual-lab](https://pydaq.org/virtual-lab/) - no installation or hardware required.
- **Standalone application:** Download the Windows `.exe` or Linux `.AppImage` from [GitHub Releases](https://github.com/samirmartins/pydaq/releases/latest). No Python installation is required.
- **Python package:** Install PYDAQ with `pip`:

```bash
pip install pydaq
```

Launch the GUI by running `pydaq` in a terminal or directly from Python:

```python
import pydaq
pydaq.gui()
```

Alternatively, use the [Python API](https://pydaq.org/reference/) to run experiments without the GUI. See the [0.0.9 migration guide](https://pydaq.org/reference/#migrating-to-009) for renamed classes and methods.

**Industrial devices:** Connect to [OPC UA/Fieldbus](https://pydaq.org/getting_started/opcua/) or [Modbus TCP/RTU](https://pydaq.org/getting_started/modbus/) through engineering-unit tag maps. The same seven operations, benchmarking, safety policies and built-in protocol simulators are available from the Workbench and Python API.

**Hardware notes:**

- Arduino supports automated firmware upload on Windows and Linux (`arduino-cli` is downloaded on demand).
- NI-DAQ requires the [NI-DAQmx drivers](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html).

The Python package requires **Python 3.10 or newer**. See the [Quickstart](https://pydaq.org/getting_started/quickstart/) for additional details.

More details are available in the [documentation](https://pydaq.org) and in the [18 Jupyter notebook examples](https://github.com/samirmartins/pydaq/blob/main/examples/README.md) (including 11 offline simulation notebooks that require no hardware).

---

## Screenshots

<p align="center">
  <img src="https://raw.githubusercontent.com/samirmartins/pydaq/main/docs/img/pydaq_overview.gif" alt="PYDAQ interface preview covering data acquisition, filtering, signal generation, open-loop experiments, identification and control" class="center" width="90%">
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

## Acknowledgments

The author acknowledges support from OpenAI through the ChatGPT for Academic Researchers program.
