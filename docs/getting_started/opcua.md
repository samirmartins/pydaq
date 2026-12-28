---
title: OPC UA (IEC 62541 / Fieldbus) setup
description: Connect PYDAQ to any IEC 62541 OPC UA server or Fieldbus gateway, browse tags, configure safety limits, and run acquisition, identification, or control.
---
# OPC UA (IEC 62541 / Fieldbus) Setup

PYDAQ includes native **OPC UA (IEC 62541)** support out of the box (`pip install pydaq` installs `asyncua` automatically, loaded lazily only when you use OPC UA). It works with any standard OPC UA server - PLCs, SCADA/DCS gateways, Foundation Fieldbus / PROFIBUS gateways (such as Smar System302 / DFI302 DF63/DF75), Kepware, CODESYS, or PYDAQ's built-in OPC UA simulator.

## Quickstart with the Built-in Simulator

In the **PYDAQ Workbench** desktop app:

1. Open **Tools > Industrial Simulators** and click **Start OPC UA** (choose `fopdt`, `two_tank`, or `thermal`).
2. Click **Use in Workbench** to switch to the **OPC UA** family with pre-mapped input (`PV`) and output (`MV`) tags.
3. Run any of the 7 operations (Data Acquisition, Signal Generation, Open-Loop, System Identification, PID, LQR, or Data-Driven Control) or **Tools > Performance Benchmark**.

## Python API Example

```python
import time

from pydaq.backends import SafeStopMode, SafeStopPolicy, TagSpec, benchmark_opcua
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.data_acquisition import DataAcquisition
from pydaq.pid_control import PIDControl

backend = OpcUaBackend(OpcUaConfig(endpoint="opc.tcp://127.0.0.1:4840"))

pv = TagSpec(name="PV_Level", address="ns=2;s=PV_Level", direction="input", unit="cm")
mv = TagSpec(
    name="MV_Valve",
    address="ns=2;s=MV_Valve",
    direction="output",
    unit="%",
    min_eng=10.0,
    max_eng=80.0,
    max_slew_rate=10.0,
    safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=30.0),
)

# 1. Measure RTT and detect Fieldbus macrocycle before choosing Ts
bench = benchmark_opcua(backend, [pv], duration_s=5.0, period_s=0.2, test_write=False)
print(bench["read_rtt_ms"], bench["recommended_min_ts_s"])

# 2. Acquire data in engineering units
daq = DataAcquisition(ts=0.5, session_duration=30.0, plot_mode="realtime", save=True)
daq.data_acquisition_opcua(backend, [pv])

# 3. Closed-loop PID with bumpless transfer and guaranteed SafeStop
pid = PIDControl(Kp=1.2, Ki=0.4, Kd=0.0, setpoint=25.0, period=0.5)
pid.pid_control_backend(backend, pv, mv, bumpless=True)
try:
    for _ in range(60):
        pv_value, error, setpoint, mv_value = pid.update_plot_backend()
        time.sleep(pid.period)
finally:
    pid.close_backend()
```

## Fieldbus Macrocycles and Stale Data

When polling an OPC UA gateway faster than the underlying Fieldbus macrocycle, repeated samples share the same `SourceTimestamp`. PYDAQ tracks `SourceTimestamp` on every read, records `stale_ratio` and `estimated_source_period_s` in `timing.json`, and reports the recommended minimum `Ts` in `benchmark_opcua()`.

## Progressive Field Validation (Gates A, B, and C)

For live industrial plants (e.g., Smar PD3 with DF63/DF75), PYDAQ provides a progressive 3-gate validation suite in `tests/hardware/test_fieldbus_opcua.py` and an example profile in `examples/profiles/smar_pd3_df63_opcua.json`:

- **Gate A (Read-Only):** Browse, inspect tags, benchmark RTT/macrocycle, and acquire `PV` with zero writes.
- **Gate B (Safe Open-Loop, `PYDAQ_FIELDBUS_ALLOW_WRITE=1`):** Confined step and PRBS around the current operating point `u0` with slew-rate limit and verified command readback at `u0`.
- **Gate C (Closed-Loop, both write permission and `PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP=1`):** Bumpless PID, LQR around `(x_eq, u_eq)`, and DDC/NCbT with safe-stop on exit.

See [Industrial Safety & Extensibility](../industrial_safety.md) for details on `ActuatorGuard`, `SafeStopPolicy`, and `CommunicationWatchdog`.

See the [field acceptance settings](../industrial_safety.md#field-acceptance) for mandatory limits, interlock and controller parameters.
