---
title: Modbus TCP and RTU setup
description: Connect PYDAQ to Modbus TCP PLCs, remote I/O, or RS-485 RTU devices with full data-type, endianness, and engineering-unit scaling support.
---
# Modbus TCP and RTU Setup

PYDAQ includes native **Modbus TCP and Modbus RTU (RS-485)** support out of the box (`pip install pydaq` installs `pymodbus` automatically, loaded lazily only when you use Modbus).

## Address Format and Data Types

Each `TagSpec` maps a Modbus register using `<area>:<address>`:

| Area prefix | Function codes | Access | Example |
| --- | --- | --- | --- |
| `hr:` | FC03 / FC06 / FC16 | Read / Write | `hr:10` (Holding Register) |
| `ir:` | FC04 | Read-Only | `ir:10` (Input Register) |
| `coil:` | FC01 / FC05 | Read / Write | `coil:0` (Coil) |
| `di:` | FC02 | Read-Only | `di:0` (Discrete Input) |

Configure data type and byte/word order via `TagSpec.metadata`:

- `data_type`: `uint16`, `int16`, `uint32`, `int32`, `float32`, `float64`, `bool`
- `byte_order` / `word_order`: `"big"` or `"little"` (supporting all 4 industrial orders: `ABCD`, `CDAB`, `BADC`, `DCBA`)
- `scale` and `offset`: linear conversion `eng = raw * scale + offset`
- `ModbusConfig(zero_based=True)` (default) or `zero_based=False` for 1-based PLC register maps

## Python API Example

```python
from pydaq.backends import SafeStopMode, SafeStopPolicy, TagSpec, benchmark_modbus
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.open_loop_experiment import OpenLoopExperiment

cfg = ModbusConfig(transport="tcp", host="192.168.0.10", port=502, unit_id=1)
backend = ModbusBackend(cfg)

pv = TagSpec(
    name="PV_Level",
    address="ir:10",
    direction="input",
    unit="cm",
    metadata={"data_type": "float32", "word_order": "big"},
)
mv = TagSpec(
    name="MV_Valve",
    address="hr:10",
    direction="output",
    unit="%",
    min_eng=10.0,
    max_eng=80.0,
    max_slew_rate=10.0,
    safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=30.0),
    metadata={"data_type": "float32", "word_order": "big"},
)

bench = benchmark_modbus(backend, [pv], duration_s=3.0, period_s=0.1, test_write=False)
print(bench["read_rtt_ms"], bench["recommended_min_ts_s"])

ol = OpenLoopExperiment(
    ts=0.2,
    session_duration=20.0,
    step_time=4.0,
    step_min=30.0,
    step_max=45.0,
    plot_mode="realtime",
    save=True,
)
ol.open_loop_experiment_modbus(backend, [pv], [mv])
```

For **Modbus RTU (RS-485)**, set `ModbusConfig(transport="rtu", serial_port="/dev/ttyUSB0", baudrate=9600, parity="N", stopbits=1, unit_id=1)`. PYDAQ serializes half-duplex RS-485 access automatically with a reentrant lock.

## Workbench GUI and Simulator

In the **PYDAQ Workbench**, open **Tools > Industrial Simulators** to launch a local **Modbus TCP** simulated plant (`fopdt`, `two_tank`, or `thermal`) and click **Use in Workbench**, or click **Connect / Configure...** to edit register maps and click **Test Read All** to verify endianness and scaling before starting an experiment.

For live field validation on PLCs or gateways (such as Smar DF63/DFI302), see `tests/hardware/test_fieldbus_modbus.py` and `examples/profiles/smar_pd3_df63_modbus.json`.
