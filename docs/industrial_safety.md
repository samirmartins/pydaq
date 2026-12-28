---
title: Industrial safety and extensibility
description: Engineering limits, slew-rate limiting, SafeStop policies, communication watchdogs, interlocks, and custom DeviceBackend plugins in PYDAQ.
---
# Industrial Safety and Extensibility

Unlike benchtop boards where writing `0 V` on stop is usually harmless, industrial actuators (valves, pumps, heaters, VFDs) require explicit operational boundaries. Every industrial backend in PYDAQ (`OpcUaBackend`, `ModbusBackend`, and custom plugins) enforces a shared safety layer in `pydaq/backends/safety.py`.

## Safety Primitives

| Component | Purpose |
| --- | --- |
| **`ActuatorGuard`** | Requires finite `[min_eng, max_eng]` on every output `TagSpec`, rejects `NaN`/`Inf`, clamps commands to engineering bounds, and enforces `max_slew_rate` (units/second). |
| **`SafeStopPolicy`** | Executed in `finally:` on normal completion, user stop, or exception. Supports `HOLD` (keep last command), `SAFE_VALUE` (write explicit safe command), and `RELEASE_MODE` (write safe value and release controller mode tag). |
| **`CommunicationWatchdog`** | Monitors read quality (`GOOD` / `UNCERTAIN` / `BAD`) and consecutive failures; holds the last valid state for transient `BAD` or `DISCONNECTED` readings and aborts with `safe_stop()` after `max_consecutive_bad` consecutive failures (default 3). `UNCERTAIN` is recorded but does not count as a failed cycle. |
| **`InterlockChecker`** | Polls an optional safety interlock tag before actuation and on every cycle, aborting immediately if tripped. |
| **`ConnectionProfile`** | Saves reusable connection + tag maps as versioned JSON under `~/.pydaq/connections/` while automatically stripping secrets (`password`, `token`, `secret`). |

## Built-in Protocol Simulators

`pydaq/industrial_sim/` ships real protocol servers (not mocks) backed by deterministic dynamic plant models (`fopdt`, `two_tank`, `thermal`):

- `OpcUaSimServer` (`pydaq.industrial_sim.opcua_server`) - real `asyncua` server with `Float` 32-bit and `Double` 64-bit tags, `EURange`, `EngineeringUnits`, simulated Fieldbus `macrocycle_s`, and fault injection (`set_quality`, `trigger_interlock`).
- `ModbusTcpSimServer` (`pydaq.industrial_sim.modbus_server`) - real `pymodbus` TCP server exposing `uint16`, `float32 ABCD`, `float32 CDAB`, coils, and discrete interlock inputs.

## Registering Custom Backends via `entry_points`

Third-party packages can plug additional industrial or laboratory hardware into PYDAQ's `BackendRegistry` without modifying PYDAQ's core by declaring an entry point in `pyproject.toml`:

```toml
[project.entry-points."pydaq.backends"]
my_protocol = "my_package.backend:register_backend"
```

A callable named `register_backend(registry)` receives the registry and can register a `DeviceFamily` and factory. Alternatively, the entry point may reference a backend factory directly; the registry assigns the entry-point name as the family key.

## Field acceptance

Run one protocol module at a time, in order, in one pytest process. Use
`pytest -m fieldbus -o faulthandler_timeout=0 -x -s tests/hardware/test_fieldbus_opcua.py` or
`pytest -m fieldbus -o faulthandler_timeout=0 -x -s tests/hardware/test_fieldbus_modbus.py`.
Each invocation starts with read-only validation. A skipped gate provides no acceptance evidence.
Use the prefix `PYDAQ_OPCUA_` or `PYDAQ_MODBUS_` for the settings below.
The two write permissions use the separate `PYDAQ_FIELDBUS_` prefix.

- **A — Read only.** Leave both write permissions unset. Set `ENDPOINT` and `PV_NODE` for OPC UA.
  For signed sessions set `SECURITY`, `CERT_PATH`, `KEY_PATH` and optionally `SERVER_CERT_PATH`.
  For Modbus set `HOST` or `SERIAL_PORT`, and `PV_ADDR`. Verify `DTYPE`, `BYTE_ORDER`,
  `WORD_ORDER` and `ZERO_BASED` against an independent plant reading.
  Set `TS` in seconds. Acquisition lasts at least 60 s (`GATE_A_DURATION`).
  The test checks the saved samples and timing report. OPC UA requires a measurable
  source period from repeated timestamps during the benchmark.
- **B — Open loop.** After operator approval, set `PYDAQ_FIELDBUS_ALLOW_WRITE=1`.
  Set `MV_NODE` or `MV_ADDR`, `MV_MIN`, `MV_MAX`, `MV_SLEW` (units/s),
  `GATE_B_DELTA` (maximum excursion from the measured command) and `MV_TOLERANCE`
  (absolute readback tolerance, below both the excursion and one slew increment).
  The step lasts 20 sample periods and PRBS lasts 80. The ARX fit must meet
  `MAX_RRSE` (default 0.35). Review model performance against independent plant data.
- **C — Closed loop.** Keep the write permission and additionally set
  `PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP=1`. Configure `INTERLOCK` and `INTERLOCK_OK`
  (JSON value, e.g. `false` for a Boolean trip signal, using a discrete input or coil
  on Modbus). This interlock also runs during B when configured.
  Use plant-specific JSON arrays for `PID_GAINS` (Kp, Ki, Kd), `LQR_ABQR`
  (discrete scalar A, B, Q, R in deviation coordinates with measured state)
  and `RHO` (two coefficients for the first two default NCbT basis functions).
  Set `SP_DELTA`, `STEPS` per controller, `SETTLE_S` for recovery and `PV_TOLERANCE`
  in process units. Every sample in the final fifth (at least three samples)
  must be within tolerance for each controller.

The tests check command bounds and slew per sample, stop status and MV register/tag
readback. Verify actual actuator position independently, including after operator
cancellation and Stop/Close. Record these observations separately for field acceptance.
