---
title: PYDAQ - Data acquisition and control with Python
description: Acquire experimental signals, identify dynamic systems and design controllers with PYDAQ, an open-source Python toolkit for Arduino, NI-DAQ, OPC UA and Modbus.
template: home.html
hide:
  - navigation
  - toc
  - path
  - footer
---

<div class="pydaq-home" markdown="1">

<section class="pydaq-hero" markdown="1">
<div class="hero-copy" markdown="1">

# Data acquisition and control with Python { #home }

Record signals with Arduino, NI-DAQ, OPC UA or Modbus, identify models and test controllers in PYDAQ.

<div class="install-command" id="installation" markdown="1">

```console
pip install pydaq
```

</div>
<div class="hero-actions">
  <a class="pydaq-button primary" id="desktop-download" href="https://pypi.org/project/pydaq/">Install with pip</a>
  <a class="pydaq-button secondary" href="getting_started/quickstart/">Quickstart</a>
</div>
<p class="home-links download-options">
  <span id="desktop-download-format" hidden></span>
  <a href="https://github.com/samirmartins/pydaq/releases/latest">All download options</a>
</p>
<p class="home-links">
  <a id="simulation" href="getting_started/simulation/">Try a simulation</a>
  <a href="reference/">Python API</a>
  <a href="experiment_output_files/">Output files</a>
</p>
</div>
<figure>
  <a href="img/pydaq_overview.gif"><picture><source media="(max-width: 540px)" srcset="img/pydaq_overview_poster_mobile.webp" type="image/webp"><img src="img/pydaq_overview_poster.webp" data-animated="img/pydaq_overview.gif" alt="Open the full-size preview of data acquisition, filtering, signal generation, open-loop experiments, identification and control" width="680" height="400" fetchpriority="high"></picture></a>
  <figcaption><strong>Fig. 1</strong> Acquisition, open-loop experiments, identification and control · Interface preview</figcaption>
</figure>
</section>

<section class="vlab-band" id="virtual-lab" aria-labelledby="virtual-lab-heading">
  <div>
    <h2 id="virtual-lab-heading">Try the PYDAQ Virtual Lab</h2>
    <p class="vlab-band__desc">
      Explore virtual Arduino and NI-DAQ experiments across four simulated plants -
      <strong>RC Network</strong>, <strong>DC Motor</strong>, <strong>Thermal Rig</strong>, and <strong>Solenoid</strong> -
      using the same PYDAQ v0.0.9 algorithms.
    </p>
  </div>
  <div class="vlab-band__cta">
    <a class="pydaq-button primary" href="/virtual-lab/" target="_blank" rel="noopener noreferrer">Launch Virtual Lab <span aria-hidden="true">↗</span></a>
    <small>Works offline after first load</small>
  </div>
</section>

<section class="home-section" id="a-complete-workflow-one-step-at-a-time">
  <div class="experiment-heading">
    <h2 id="capabilities">Experiment guides</h2>
    <p id="documentation-map" class="home-links">
      <strong>Hardware Setup</strong>
      <a id="arduino" href="getting_started/arduino/">Arduino</a>
      <a id="ni-daq" href="getting_started/nidaq/">NI-DAQ</a>
      <a href="getting_started/opcua/">OPC UA / Fieldbus</a>
      <a href="getting_started/modbus/">Modbus</a>
    </p>
  </div>
  <ul class="experiments">
    <li id="data-acquisition">
      <strong>Data Acquisition</strong>
      <a href="data_acquisition_arduino/" aria-label="Data Acquisition with Arduino">Arduino</a>
      <a href="data_acquisition_nidaq/" aria-label="Data Acquisition with NI-DAQ">NI-DAQ</a>
    </li>
    <li id="signal-generation">
      <strong>Signal Generation</strong>
      <a href="signal_generation_arduino/" aria-label="Signal Generation with Arduino">Arduino</a>
      <a href="signal_generation_nidaq/" aria-label="Signal Generation with NI-DAQ">NI-DAQ</a>
    </li>
    <li id="step-response-experiments">
      <strong>Open-Loop Experiment</strong>
      <a href="open_loop_experiment_arduino/" aria-label="Open-Loop Experiment with Arduino">Arduino</a>
      <a href="open_loop_experiment_nidaq/" aria-label="Open-Loop Experiment with NI-DAQ">NI-DAQ</a>
    </li>
    <li id="digital-filtering">
      <strong>Digital filtering</strong>
      <a href="digital_filters_arduino/" aria-label="Digital filtering with Arduino">Arduino</a>
      <a href="digital_filters_nidaq/" aria-label="Digital filtering with NI-DAQ">NI-DAQ</a>
    </li>
    <li id="system-identification">
      <strong>System Identification</strong>
      <a href="system_identification_arduino/" aria-label="System Identification with Arduino">Arduino</a>
      <a href="system_identification_nidaq/" aria-label="System Identification with NI-DAQ">NI-DAQ</a>
    </li>
    <li id="pid-control">
      <strong>PID Control</strong>
      <a href="pid_control_arduino/" aria-label="PID Control with Arduino">Arduino</a>
      <a href="pid_control_nidaq/" aria-label="PID Control with NI-DAQ">NI-DAQ</a>
    </li>
    <li id="lqr-control">
      <strong>LQR Control</strong>
      <a href="lqr_control_arduino/" aria-label="LQR Control with Arduino">Arduino</a>
      <a href="lqr_control_nidaq/" aria-label="LQR Control with NI-DAQ">NI-DAQ</a>
    </li>
    <li id="data-driven-control">
      <strong>Data-Driven Control</strong>
      <a href="data_driven_control_arduino/" aria-label="Data-Driven Control with Arduino">Arduino</a>
      <a href="data_driven_control_nidaq/" aria-label="Data-Driven Control with NI-DAQ">NI-DAQ</a>
    </li>
  </ul>
</section>

<section class="home-section demo-section" markdown="1">
<div markdown="1">

## Graphical user interface

Run `pydaq` in your terminal or open the desktop interface from Python. Select a device and experiment, then set the sample period.

```python
import pydaq

pydaq.gui()
```

<p><a href="getting_started/quickstart/#1-launch-pydaq">Open the interface</a> · <a href="interface_gallery/">Interface gallery</a></p>

</div>
<figure id="screenshots">
  <a href="open_loop_experiment_arduino/"><img src="img/open_loop_experiment_arduino_gui.png" alt="Arduino Open-Loop Experiment settings in the PYDAQ interface preview" width="1360" height="800" loading="lazy"></a>
  <figcaption><strong>Fig. 2</strong> <a href="open_loop_experiment_arduino/">Interface preview · Arduino Open-Loop Experiment</a></figcaption>
</figure>
</section>

<section class="home-section resources">
  <div>
    <h2 id="jupyter-notebook-examples">Jupyter notebook examples</h2>
    <ul>
      <li><a href="jupyter_notebooks/#offline-system-identification-examples">Offline system identification</a></li>
      <li id="teaching"><a href="jupyter_notebooks/#offline-control-and-filtering-examples">Offline control and filtering</a></li>
      <li id="laboratory"><a href="jupyter_notebooks/#hardware-experiments-arduino-ni-daq">Arduino and NI-DAQ experiments</a></li>
      <li><a href="jupyter_notebooks/">All notebooks</a></li>
    </ul>
  </div>
  <div>
    <h2>Lab resources</h2>
    <ul>
      <li id="arduino-firmware"><a href="arduino_firmware/">Arduino firmware</a></li>
      <li id="benchmarking"><a href="performance_benchmark/">Performance Benchmark</a></li>
      <li id="error-dictionary"><a href="error_dictionary/">Error dictionary</a></li>
    </ul>
  </div>
</section>

<section class="home-section" id="research" markdown="1">

## Citation

PYDAQ is published in the *Journal of Open Source Software*. If you use it in research, cite Samir Angelo Milani Martins (2023), DOI [10.21105/joss.05662](https://doi.org/10.21105/joss.05662).

[Publications and BibTeX](research/publications.md) · [License and contribution](project/contributing.md)

</section>
</div>
