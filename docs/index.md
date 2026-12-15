---
title: PYDAQ — Data acquisition and control with Python
description: Acquire experimental signals, identify dynamic systems and design controllers with PYDAQ, an open-source Python toolkit for Arduino and NI-DAQ.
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
<p class="eyebrow">OPEN-SOURCE SCIENTIFIC SOFTWARE</p>

# From experimental data to system identification and control. { #home }

Acquire signals, identify dynamic systems and implement controllers in Python. PYDAQ brings your laboratory workflow together in one graphical interface and reusable Python API.

<div class="hero-tags"><span>Arduino</span><span>NI-DAQ</span><span>Python</span><span>Simulation</span></div>

<div class="hero-actions"><a class="pydaq-button primary" href="getting_started/installation/">Get started <span aria-hidden="true">→</span></a><a class="pydaq-button secondary" href="getting_started/quickstart/">Read the quickstart</a></div>

<div class="install-command" markdown="1">

```console
pip install pydaq
```

</div>
<p class="hero-note">BSD-licensed · Built for engineering education and research</p>
</div>
<div class="hero-visual" markdown="1">
<figure class="experiment-preview">
<div class="experiment-top"><span class="status-dot"></span> PYDAQ / Experimental acquisition <span> A0 · voltage</span></div>
<img src="img/acquired_data_arduino.png" alt="Actual PYDAQ Arduino acquisition plot: measured voltage versus time" width="635" height="477" fetchpriority="high">
<figcaption><strong>From the laboratory to your notebook.</strong> A recorded Arduino acquisition displayed by PYDAQ.</figcaption>
</figure>
<div class="experiment-caption"><span>01 / Measure</span><span>02 / Model</span><span>03 / Control</span></div>
</div>

</section>

<section class="home-section workflow-strip" markdown="1">
<p class="eyebrow">THE EXPERIMENTAL WORKFLOW</p>

## A complete workflow, one step at a time

<div class="process-grid"><a href="get_data_arduino/"><small>01</small><strong>Acquire</strong><span>Read and record signals</span></a><a href="digital_filters_arduino/"><small>02</small><strong>Analyze</strong><span>Filter and inspect</span></a><a href="get_model_arduino/"><small>03</small><strong>Identify</strong><span>Estimate dynamic models</span></a><a href="pid_control_arduino/"><small>04</small><strong>Control</strong><span>Design and test controllers</span></a></div>

</section>

<section class="home-section" markdown="1">
<p class="eyebrow">BUILT FOR THE LABORATORY</p>

## Capabilities

Use individual tools or combine them into a complete experiment. Each workflow has a graphical interface and relevant technical guidance.

<div class="capability-grid" markdown="1">

<div class="capability-card" markdown="1">

<span class="card-symbol" aria-hidden="true">∿</span>

<h3 id="data-acquisition">Data acquisition</h3>

Acquire, visualize and save single- or multi-channel data from your device.

<div class="card-links" markdown="1">

<a href="get_data_arduino/">Arduino</a><a href="get_data_nidaq/">NI-DAQ</a>

</div>

</div>


<div class="capability-card" markdown="1">

<span class="card-symbol" aria-hidden="true">▔▁</span>

<h3 id="signal-generation">Signal generation</h3>

Send custom excitation signals and run step-response experiments.

<div class="card-links" markdown="1">

<a href="send_data_arduino/">Arduino</a><a href="send_data_nidaq/">NI-DAQ</a><a href="step_response_arduino/" id="step-response-experiments">Step response</a>

</div>

</div>


<div class="capability-card" markdown="1">

<span class="card-symbol" aria-hidden="true">ƒ</span>

<h3 id="system-identification">System identification</h3>

Generate PRBS excitation and estimate nonlinear or linear models with SysIdentPy.

<div class="card-links" markdown="1">

<a href="get_model_arduino/">Arduino</a><a href="get_model_nidaq/">NI-DAQ</a>

</div>

</div>


<div class="capability-card" markdown="1">

<span class="card-symbol" aria-hidden="true">≋</span>

<h3 id="digital-filtering">Digital filtering</h3>

Design FIR and IIR filters and apply them to acquired signals in real time.

<div class="card-links" markdown="1">

<a href="digital_filters_arduino/">Arduino</a><a href="digital_filters_nidaq/">NI-DAQ</a>

</div>

</div>


<div class="capability-card" markdown="1">

<span class="card-symbol" aria-hidden="true">↺</span>

<h3 id="pid-control">PID &amp; <span id="lqr-control">LQR control</span></h3>

Study classical and optimal control, then move from simulation to laboratory experiments.

<div class="card-links" markdown="1">

<a href="pid_control_arduino/">PID</a><a href="lqr_control_arduino/">LQR</a>

</div>

</div>


<div class="capability-card" markdown="1">

<span class="card-symbol" aria-hidden="true">ρ</span>

<h3 id="data-driven-control">Data-driven control</h3>

Estimate fixed-structure controllers from experimental data through NCbT.

<div class="card-links" markdown="1">

<a href="data_driven_control_arduino/">Arduino</a><a href="data_driven_control_nidaq/">NI-DAQ</a>

</div>

</div>

</div>

</section>

<section class="home-section" markdown="1">
<p class="eyebrow">YOUR HARDWARE, YOUR CHOICE</p>

## Documentation map

<div class="workflow-grid hardware-grid" markdown="1">

<div class="workflow-card" markdown="1">

<span class="workflow-label">PHYSICAL EXPERIMENTS</span>

<h3>Arduino</h3>

<p>Start with serial communication, unified firmware and supported input/output pins.</p>

<a href="getting_started/arduino/">Arduino setup →</a>

</div>


<div class="workflow-card" markdown="1">

<span class="workflow-label">PHYSICAL EXPERIMENTS</span>

<h3>NI-DAQ</h3>

<p>Configure NI-DAQmx, channels and acquisition parameters for your device.</p>

<a href="getting_started/nidaq/">NI-DAQ setup →</a>

</div>


<div class="workflow-card" markdown="1">

<span class="workflow-label">NO BOARD REQUIRED</span>

<h3>Simulation</h3>

<p>Explore supported control algorithms using a mathematical plant or an offline example.</p>

<a href="getting_started/simulation/">Simulate first →</a>

</div>

</div>
<p class="small-links"><a id="arduino-firmware" href="arduino_firmware/">Arduino firmware</a> · <a id="benchmarking" href="benchmarking/">Sampling &amp; benchmarking</a> · <a id="error-dictionary" href="error_dictionary/">Troubleshooting</a> · <a href="reference/">API reference</a></p>
</section>

<section class="home-section demo-section" markdown="1">
<div markdown="1">
<p class="eyebrow">SEE PYDAQ IN ACTION</p>

## Graphical user interface

Open the desktop interface, select a device and experiment, configure the sample period, then visualize your results.

```python
from pydaq.pydaq_global import PydaqGui

PydaqGui()
```

[Explore a step-response experiment →](step_response_arduino.md)

</div>
<figure id="screenshots"><img src="img/step_response_arduino.png" alt="Step-response experiment plotted in PYDAQ with input and measured output over time" width="635" height="477" loading="lazy"><figcaption>Example of a recorded step-response experiment.</figcaption></figure>
</section>

<section class="home-section" markdown="1">
<p class="eyebrow">LEARN BY DOING</p>

## Jupyter notebook examples

<div class="workflow-grid" markdown="1">

<div class="workflow-card" markdown="1">

<h3>Teaching</h3>

<p>Explore a feedback controller and observe how gains affect its behavior.</p>

<a href="getting_started/simulation/">Offline experiments →</a>

</div>


<div class="workflow-card" markdown="1">

<h3>Research</h3>

<p>Use measured inputs and outputs to estimate and validate a dynamic model.</p>

<a href="get_model_nidaq/">System identification →</a>

</div>


<div class="workflow-card" markdown="1">

<h3>Laboratory</h3>

<p>Generate excitation, acquire signals and inspect notebook-based workflows.</p>

<a href="jupyter_notebooks/">Browse examples →</a>

</div>

</div>

</section>

<section class="home-section research-panel" markdown="1">
<p class="eyebrow">SCIENTIFIC FOUNDATIONS</p>

## Citation

PYDAQ is published in the *Journal of Open Source Software*. If you use it in research, cite Samir Angelo Milani Martins (2023), DOI [10.21105/joss.05662](https://doi.org/10.21105/joss.05662).

[Publications and BibTeX →](research/publications.md) · [License and contribution →](project/contributing.md)

</section>

<section class="home-section final-cta" markdown="1">

## Installation

Start with your hardware or explore a simulation without a board.

[Install PYDAQ](getting_started/installation.md){ .pydaq-button .primary } [Browse notebooks](jupyter_notebooks.md){ .pydaq-button .secondary }

</section>
</div>
