---
title: Experiment output files
description: Look up the files PYDAQ saves for each experiment, their column order, units, timestamps and optional model exports.
---

# Experiment output files

[Acquisition](#data-acquisition) · [Filters](#digital-filters) · [Signal generation](#signal-generation) · [Open loop](#open-loop-experiment) · [Identification](#system-identification) · [PID](#pid-control) · [LQR](#lqr-control) · [Data-driven control](#data-driven-control) · [Timing](#timing-json)

With saving enabled, each run gets a timestamped folder. Keep `timing.json` beside the data. Stopped runs may contain partial results.

Columns are listed from left to right. The `.dat` files use whitespace between values and a decimal point. When present, a `#` header names the columns.

## Data Acquisition

| File | Contents |
| --- | --- |
| `time.dat` | Measurement times (s), one column per input channel. |
| `data.dat` | Unfiltered readings (V), in the same channel order as `time.dat`. |

For example, with A0 and A1 selected in that order, column 1 is A0 and column 2 is A1. On multiplexed boards their timestamps can differ within a row.

```python
import numpy as np

t = np.loadtxt("time.dat", ndmin=2)
y = np.loadtxt("data.dat", ndmin=2)
t_A1, y_A1 = t[:, 1], y[:, 1]
```

## Digital filters

Filtering adds files to the [Data Acquisition](#data-acquisition) folder.

| File | Contents |
| --- | --- |
| `data_filtered.dat` | Filtered readings (V), when available. Use the same time and channel columns as for `data.dat`. |
| `filter_coeffs.dat` | Filter coefficients in increasing delay order, starting at index 0. A single coefficient vector occupies one column. For a pair of vectors, column 1 is the numerator b and column 2 the denominator a. |

## Signal Generation

| File | Contents |
| --- | --- |
| `time.dat` | One timestamp (s) per generated sample, shared by the output channels. |
| `timing.json` | Board, device, outputs, timing source and sample counts. |

Keep the original waveform if you need its amplitudes. **Save time.dat** records the timing only. A `data.dat` selected as the signal source is an input file.

## Open-Loop Experiment

Look for `step_response_…` for a step or `open_loop_experiment_…` for other waveforms.

| File | Contents |
| --- | --- |
| `time.dat` | Response measurement times (s), one column per measured channel. |
| `input.dat` | Excitation level (V) associated with each measurement. A common excitation can appear in several columns. |
| `output.dat` | Measured response (V), in the same channel order as `time.dat`. |

For the step instant, check `output_events_us` on Arduino or `step_time_s` on NI-DAQ in [timing.json](#timing-json). A transition can fall between measurements.

## System Identification

| File | Contents |
| --- | --- |
| `time.dat` | Response measurement times (s). |
| `input.dat` | Applied excitation (V) paired with each response. |
| `input_time.dat` | Excitation timestamps (s) in fixed-duration runs. A held level can have the same timestamp across several rows. |
| `output.dat` | Measured response (V). |
| `excitation.dat` | For [other excitation signals](excitation_signals.md), time (s), requested voltage, applied voltage and measured response (V). |

**Live identification** saves the recorded samples without a separate `input_time.dat`. Check `mode` and `sample_period_s` in `timing.json`.

### Automatic PRBS design

When PYDAQ records a preliminary step, it saves that trace separately from the identification data.

| File | Contents |
| --- | --- |
| `prbs_step_time.dat` | Preliminary measurement times (s). |
| `prbs_step_input.dat` | Step excitation (V). |
| `prbs_step_output.dat` | Response used to estimate the system dynamics (V). |

See `prbs_step` in `timing.json` for the decision and `prbs_design` for the [PRBS settings](automatic_prbs.md).

### Static sweep

A standalone sweep uses a `static_sweep_…` folder. A sweep performed as part of identification shares the experiment folder.

| File | Contents |
| --- | --- |
| `static_sweep.dat` | Time (s), input (V) and output (V) throughout the sweep, including transients. |
| `static_curve_ascending.dat` | Settled input and output pairs (V) from the rising sweep, saved after successful completion. |
| `static_curve_descending.dat` | Settled input and output pairs (V) from the return sweep, if enabled and completed. |

### Model exports

Choose a filename and destination in the [results window](identification_models.md). Saving the experiment does not automatically export a model.

| Action | File and contents |
| --- | --- |
| **Save model…** | `.syspy` — fitted SysIdentPy model for reuse. |
| **Export report…** in model results | `model_report.md` by default — model terms and fit metrics. |
| **Export report…** in automatic selection | `.json` — search settings, candidate scores and selection results. |
| **Export Pareto report** | `.json` — multiobjective candidates, weights and errors. |
| Save a selected static curve | `.dat` — input and settled output (V) for the selected branch. |

## PID Control

Each row represents one control cycle. The setpoint, measurement and error use the configured process unit.

| File | Contents |
| --- | --- |
| `time.dat` | Measurement time (s), or elapsed time in simulation. |
| `setpoint.dat` | Reference used in each cycle. |
| `measurement.dat` | Calibrated feedback or simulated output. |
| `tracking_error.dat` | Setpoint minus measurement. |
| `control_action.dat` | Controller command (V). On Arduino this is the voltage before conversion to a PWM count. |
| `control_write_time.dat` | NI-DAQ output write times (s). On Arduino, check confirmed writes in `timing.json` when available. |

## LQR Control

Columns follow state order for states and errors, actuator order for commands and output equation order for outputs. Simulations use the units of the state-space model.

| File | Contents |
| --- | --- |
| `time.dat` | One time (s) per cycle, based on the first measurement or the simulation step. |
| `states.dat` | State vector x, measured in volts on hardware. |
| `states_time.dat` | Per-state timestamps (s) for multichannel Arduino scans or when NI-DAQ channel timing is available. |
| `error.dat` | State minus state reference, one column per state. |
| `control.dat` | Control vector u, one column per actuator (V on hardware). |
| `control_time.dat` | Write times (s) for NI-DAQ or confirmed command groups on periodic Arduino firmware. |
| `output.dat` | Computed output y = Cx + Du. |

## Data-Driven Control

**Collection and control have separate time origins.** Use the first column of the collection file for the open-loop data. Use `time.dat` only for closed-loop data.

| File | Columns in order |
| --- | --- |
| `prbs.dat` | Collection time (s), applied input (V), measured output (V). |
| `excitation.dat` | Replaces `prbs.dat` for other excitations. Collection time (s), requested input (V), applied input (V), measured output (V). |
| `time.dat` | Closed-loop measurement time (s). Empty if control never started. |
| `measurement.dat` | Setpoint (V), measured output (V). |
| `control_action.dat` | Applied action first. The Arduino workflow also saves the command before limits (V) in column 2. |

Read the header of `control_action.dat` before plotting. Arduino hardware stores `pwm_count` (0–255). Convert to nominal volts with `5 * count / 255`. Arduino simulation and NI-DAQ store `applied_voltage_v` directly.

In `timing.json`, `collection` and `control` describe each phase when available. `controller_basis` contains the basis functions β and `controller_coefficients` the estimated coefficients ρ. Check `diagnostics` for additional counters and NI-DAQ write times.

## Reading timing.json { #timing-json }

Fields depend on the board, experiment and clock. A missing field means the information was not recorded. Check the time source before comparing measurements with commands.

| Fields | How to read them |
| --- | --- |
| `source`, `output_source`, `strategy` | Clock or event used for the timestamps and, when available, the output timing and feedback strategy. |
| `requested_s`, `programmed_us`, `rate_hz` | Requested period (s), programmed Arduino period (µs) or effective NI-DAQ hardware rate (Hz). |
| `intervals_s`, `intervals_us` | Statistics of successive timestamps. Arduino reports these per channel. The 99th percentile is `p99`. |
| `samples`, `complete`, `valid`, `regular` | Sample count, completion, timing checks and interval regularity. A complete run can still have irregular timing. |
| `dropped`, `host_overruns`, `pauses`, `error` | Missing samples or frames, missed host deadlines, pauses and reported errors. |
| `output_events_us`, `output_events_s` | Pairs of command index and event time in microseconds or seconds. Multiple measurements can share a command. |
| `prbs_step`, `prbs_design`, `excitation`, `static_sweep` | Optional sections for the preliminary step, PRBS design, waveform settings and static operating points. |

For board-specific details, see [Arduino recording times](arduino_firmware.md#reading-a-recording) and [NI-DAQ timestamps](data_acquisition_nidaq.md#reading-ni-timestamps).

**Plot images.** Where available, **Save PNG** exports the current plot as an image. Keep the numeric files for analysis.
