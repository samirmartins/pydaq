# PYDAQ Virtual Lab (`/virtual-lab/`)

Standalone 100% static browser simulator mirroring the PYDAQ desktop workbench using a Pyodide WebAssembly worker and four physics-based electrical engineering plants.

## Architecture

- **Layer 0 (startup screen):** Pure HTML/CSS/TypeScript UI using the official PYDAQ palette, external Virtual Lab Bench fixture with four custom technical SVG schematics, interactive `uPlot` canvas charts, and TypeScript RK4 plant/board mirrors.
- **Layer 1 (background core):** Pyodide `314.0.8` Web Worker loading `numpy`, `micropip`, `packaging`, and `assets/pydaq_pkg.zip` (pure-Python `pydaq` modules + headless `matplotlib`/`serial` stubs).
- **Layer 2 (scientific stack):** `scipy`, `sysidentpy==0.9.2`, `control==0.10.2`, and `pyncbt==0.1.13` loaded before the workbench opens.

## Four Electrical Engineering Plants

1. `rc_two_stage` — Two-Stage RC Network with Buffer & Delay (`0.06 s`)
2. `dc_motor` — Armature-Controlled DC Motor Bench (deadband + magnetic saturation)
3. `thermal_rig` — Thermal Power-Resistor Rig with NTC/LM35 (`T^4` radiation + `0.18 s` dead time)
4. `solenoid_hysteresis` — Electromagnetic Solenoid Actuator with Duhem Magnetic Hysteresis

## Local build

Run from the repository root with Python and Node.js installed. If dependencies
are missing, run `npm ci` in `virtual_lab` once. The build uses the runtime and
wheels stored in `virtual_lab/runtime/pyodide` and `virtual_lab/runtime/wheels`. It checks
the required files before assembling the application. Use `--pyodide-dir`
and `--wheels-dir` to select different local mirrors.

```bash
python scripts/build_virtual_lab.py --output virtual_lab/dist
python -m http.server --bind 127.0.0.1 --directory virtual_lab/dist 8000
```

Open `http://127.0.0.1:8000/`. The worker loads scientific dependencies
from relative URLs during startup. Restarting the worker cancels pending computations
and clears its session, including the last step response.

## Startup and cache

The desktop-style startup screen appears immediately. Its progress bar
counts completed initialization stages, independent of download size.
The workbench opens after the worker imports the scientific libraries and
creates the simulation session. If setup fails, **Try again** starts a new
worker. Cached packages still need to be installed into each Python session.

On HTTPS or localhost, the worker uses Cache Storage for the scientific
runtime and wheels. A content digest in `runtime-config.json` invalidates
older packages. If storage is unavailable, loading continues over HTTP.

## Experiment conventions

- The simulator reads y[k] before holding u[k] over the next sample interval.
  Step plots use the scan clock. The desktop reference retains exact hardware
  timestamps separately.
- Each plant has one actuator. Signal generation accepts multiple columns or
  broadcasts one column to several pins. Physical wiring on the Virtual Lab
  Bench is independent of the experiment. Each device starts with D3, A0,
  A1 (Arduino) or ao0, ai0, ai1 (NI) for the actuator and two sensors.
  Only the RC network reverses the sensor defaults (A1/A0 or ai1/ai0).
  An unselected actuator receives zero drive. Acquisition-only experiments
  use the bench bias. Other inputs simulate unwired pins. Selecting the
  other sensor's pin swaps the two leads. Wiring stays with each device
  for the page session. NI input mode limits which pins a task can read.
- Measurement noise on the Virtual Lab Bench ranges from Off to 60 through
  0 dB reference SNR in 1 dB steps (default 30 dB). Both wired inputs receive
  independent Gaussian noise before clipping and ADC quantization, with
  σ = σ_ref × 10^(-SNR/20). Off preserves quantization.
  The fixed σ_ref is the population standard deviation of the noiseless
  primary sensor during the second period of a 31-bit PRBS, sampled 20 times
  per bit from zero to the board's positive output limit. The bit duration
  depends on plant dynamics. Run `python -m tests_web.test_noise_reference`
  to regenerate the table after changing a plant. Actual SNR depends on the
  experiment and may differ from the reference, especially near clipping.
- IIR frequency responses and filtering use second-order sections. The ZIP
  includes `filter_sos.dat` (b0, b1, b2, a0, a1, a2 per section) alongside
  the desktop-compatible coefficient file. Use the sections for numerical
  replay, especially for high filter orders.
- The automatic PRBS probe waits for a stable baseline and a persistent
  measured plateau, then fits a delayed first-order model. A noisy or
  unresolved response can legitimately fail the 5% settling test. The
  thermal probe uses longer observation windows to detect slow drift.
- Live identification applies model changes at the next fit. Amber marks
  samples awaiting a fit. Live Pareto uses only the active window and
  keeps reserved testing disabled until acquisition finishes.
- In DDC simulation, enter G(z) coefficients in ascending powers of z⁻¹.
  For example, `0, 0.25` and `1, -0.75` implement y[k] = 0.75 y[k−1] +
  0.25 u[k−1]. The control loop reads the previous hold before writing.
  Collection and control advance in timed blocks. Closing or stopping the
  dialog stops requesting samples. Export is available after completion.
- PID display updates use a rolling window. Export requests retrieve the
  complete session. Identification exports preserve only acquired samples.
  The v0.0.9 excitation metadata is in the excitation section of timing.json.
  Automatic PRBS design is stored in the prbs_design section of timing.json.
- Benchmark timings are simulated. Numerical comparisons and browser tests
  do not establish calibration or timing on physical hardware.

## Verification

Install the project test dependencies and Playwright Chromium, or point
`CHROMIUM_PATH` at a local Chrome executable. The browser suite serves
temporary builds on the loopback interface.

```bash
(cd virtual_lab && npm run typecheck)
python -m pytest tests_web
python -m pytest
```

The default pytest selection excludes physical hardware tests.
To check the display target locally on a 60 Hz or faster system, run

```bash
PYDAQ_CHECK_FPS=1 python -m pytest -s tests_web/test_phase0_scaffold.py -k incremental
```

The browser test measures time to the startup screen, time to a usable
workbench, acquisition plot updates per second and HTTP response bytes.
The cold and warm visits use the same browser context.
