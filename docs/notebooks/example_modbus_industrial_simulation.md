---
title: "Modbus TCP Industrial Simulation (Registers, Open-Loop, and PID Control) (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Modbus TCP Industrial Simulation (Registers, Open-Loop, and PID Control). Includes runnable Python code cells and..."
---

# Modbus TCP Industrial Simulation (Registers, Open-Loop, and PID Control)

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_modbus_industrial_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

This notebook runs 100% offline using PYDAQ's built-in `ModbusTcpSimServer` (`FOPDT` plant). It demonstrates:

1. Mapping `float32` (`ABCD`) and scaled `uint16` Modbus registers to engineering units.
2. Benchmarking RTT with `benchmark_modbus()`.
3. Running an open-loop step experiment and closed-loop PID control with `SafeStopPolicy`.

```python
import time
import matplotlib.pyplot as plt
from pydaq.backends import SafeStopMode, SafeStopPolicy, TagSpec, benchmark_modbus
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.pid_control import PIDControl

server = ModbusTcpSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.05)
host, port = server.start()
print(f"Modbus TCP simulator listening on {host}:{port}")
```

```text
Modbus TCP simulator listening on 127.0.0.1:45381
```

```python
backend = ModbusBackend(ModbusConfig(host=host, port=port, unit_id=1))

pv_f32 = TagSpec(
    name="PV_Process",
    address="ir:10",
    direction="input",
    unit="%",
    metadata={"data_type": "float32", "word_order": "big"},
)
pv_u16 = TagSpec(
    name="PV_Scaled",
    address="ir:0",
    direction="input",
    unit="%",
    scale=0.01,
    metadata={"data_type": "uint16"},
)
mv_f32 = TagSpec(
    name="MV_Valve",
    address="hr:10",
    direction="output",
    unit="%",
    min_eng=0.0,
    max_eng=100.0,
    max_slew_rate=40.0,
    safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
    metadata={"data_type": "float32", "word_order": "big"},
)

with backend:
    sample = backend.read_sync([pv_f32, pv_u16])
    print("Initial values:", sample.values)
    bench = benchmark_modbus(backend, [pv_f32], [mv_f32], duration_s=0.6, period_s=0.05)
    print(f"Read RTT p50: {bench['read_rtt_ms']['p50']:.2f} ms | Recommended min Ts: {bench['recommended_min_ts_s']:.3f} s")
```

```text
Initial values: {'PV_Scaled': 0.0, 'PV_Process': 0.0}
Read RTT p50: 0.37 ms | Recommended min Ts: 0.050 s
```

```python
# Open-loop step experiment on Modbus TCP (10% -> 50%)
ol = OpenLoopExperiment(
    ts=0.05,
    session_duration=2.5,
    step_time=0.5,
    step_min=10.0,
    step_max=50.0,
    plot_mode="no",
    save=False,
)
ol.open_loop_experiment_modbus(backend, [pv_f32], [mv_f32])

fig, ax = plt.subplots(figsize=(7, 3.2))
ax.plot(ol.time_var["PV_Process"], ol.output["PV_Process"], label="PV_Process (%)")
ax.step(ol.time_var["MV_Valve"], ol.input["MV_Valve"], where="post", label="MV_Valve (%)")
ax.set_xlabel("Time (s)")
ax.set_ylabel("Engineering Units (%)")
ax.set_title("Modbus TCP Open-Loop Step Response")
ax.grid(True, alpha=0.3)
ax.legend()
plt.tight_layout()
plt.show()
```

![Output figure 1 from Modbus Industrial Simulation](../img/notebooks/example_modbus_industrial_simulation_01.png)

```python
# Closed-loop PID control over Modbus TCP with SafeStop
pid = PIDControl(Kp=1.2, Ki=0.8, Kd=0.0, setpoint=40.0, period=0.05)
pid.pid_control_backend(backend, pv_f32, mv_f32, bumpless=True)
t_hist, pv_hist, mv_hist = [], [], []
try:
    for _ in range(80):
        pv_val, err_val, sp_val, mv_val = pid.update_plot_backend()
        t_hist.append(pid.measurement_time)
        pv_hist.append(pv_val)
        mv_hist.append(mv_val)
        time.sleep(0.05)
finally:
    stop_info = pid.close_backend()
    server.stop()

print("SafeStop outcome:", stop_info)
fig, ax = plt.subplots(figsize=(7, 3.2))
ax.plot(t_hist, pv_hist, label="PV_Process (%)")
ax.axhline(40.0, color="k", linestyle="--", label="Setpoint (40%)")
ax.step(t_hist, mv_hist, where="post", alpha=0.7, label="MV_Valve (%)")
ax.set_xlabel("Time (s)")
ax.set_ylabel("Engineering Units (%)")
ax.set_title("Modbus TCP Closed-Loop PID Control")
ax.grid(True, alpha=0.3)
ax.legend()
plt.tight_layout()
plt.show()
```

![Output figure 2 from Modbus Industrial Simulation](../img/notebooks/example_modbus_industrial_simulation_02.png)

```text
SafeStop outcome: {'MV_Valve': 'applied:safe_value(0.0)'}
```
