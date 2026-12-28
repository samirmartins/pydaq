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
