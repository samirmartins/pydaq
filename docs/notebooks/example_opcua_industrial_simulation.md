---
title: "OPC UA Industrial Simulation (Acquisition, Open-Loop, and PID Control) (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: OPC UA Industrial Simulation (Acquisition, Open-Loop, and PID Control). Includes runnable Python code cells and ou..."
---

# OPC UA Industrial Simulation (Acquisition, Open-Loop, and PID Control)

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_opcua_industrial_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

This notebook runs 100% offline using PYDAQ's built-in `OpcUaSimServer` (`FOPDT` plant). It demonstrates:

1. Starting a real local OPC UA server and inspecting tags (`EURange`, `AccessLevel`, `Unit`).
2. Running `benchmark_opcua()` to measure RTT and recommended minimum sample period `Ts`.
3. Running an open-loop step experiment in engineering units (`%`).
4. Running closed-loop `PIDControl` with bumpless transfer and `SafeStopPolicy`.

```python
import time
import matplotlib.pyplot as plt
from pydaq.backends import SafeStopMode, SafeStopPolicy, TagSpec, benchmark_opcua
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.pid_control import PIDControl

# Start a real local OPC UA server backed by a FOPDT dynamic plant
server = OpcUaSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.05)
endpoint = server.start()
print("OPC UA endpoint:", endpoint)
```

```text
OPC UA endpoint: opc.tcp://127.0.0.1:47527/pydaq/plant
```

```python
# Connect and inspect PV (read-only) and MV (read/write, 32-bit Float)
backend = OpcUaBackend(OpcUaConfig(endpoint=endpoint, request_timeout_s=5.0))
pv_tag = TagSpec(name="PV_Process", address=server.node_ids["PV_Process"], direction="input", unit="%")
mv_tag = TagSpec(
    name="MV_Valve",
    address=server.node_ids["MV_Valve"],
    direction="output",
    unit="%",
    min_eng=0.0,
    max_eng=100.0,
    max_slew_rate=40.0,
    safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
)

with backend:
    inspected_pv = backend.inspect_tag(pv_tag.address)
    inspected_mv = backend.inspect_tag(mv_tag.address)
    print(f"PV: {inspected_pv.name} | read_only={inspected_pv.read_only} | unit={inspected_pv.unit}")
    print(f"MV: {inspected_mv.name} | read_only={inspected_mv.read_only} | unit={inspected_mv.unit}")
    bench = benchmark_opcua(backend, [pv_tag], [mv_tag], duration_s=0.6, period_s=0.05)
    print(f"Read RTT p50: {bench['read_rtt_ms']['p50']:.2f} ms | Recommended min Ts: {bench['recommended_min_ts_s']:.3f} s")
```

```text
PV: PV_Process | read_only=True | unit=%
MV: MV_Valve | read_only=False | unit=%
Read RTT p50: 0.51 ms | Recommended min Ts: 0.100 s
```

```python
# Open-loop step experiment in engineering units (10% -> 50%)
ol = OpenLoopExperiment(
    ts=0.05,
    session_duration=2.5,
    step_time=0.5,
    step_min=10.0,
    step_max=50.0,
    plot_mode="no",
    save=False,
)
ol.open_loop_experiment_opcua(backend, [pv_tag], [mv_tag])

fig, ax = plt.subplots(figsize=(7, 3.2))
ax.plot(ol.time_var["PV_Process"], ol.output["PV_Process"], label="PV_Process (%)")
ax.step(ol.time_var["MV_Valve"], ol.input["MV_Valve"], where="post", label="MV_Valve (%)")
ax.set_xlabel("Time (s)")
ax.set_ylabel("Engineering Units (%)")
ax.set_title("OPC UA Open-Loop Step Response")
ax.grid(True, alpha=0.3)
ax.legend()
plt.tight_layout()
plt.show()
```

![Output figure 1 from Opcua Industrial Simulation](../img/notebooks/example_opcua_industrial_simulation_01.png)

```python
# Closed-loop PID control with bumpless transfer and SafeStop
pid = PIDControl(Kp=1.2, Ki=0.8, Kd=0.0, setpoint=40.0, period=0.05)
pid.pid_control_backend(backend, pv_tag, mv_tag, bumpless=True)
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
ax.set_title("OPC UA Closed-Loop PID Control")
ax.grid(True, alpha=0.3)
ax.legend()
plt.tight_layout()
plt.show()
```

![Output figure 2 from Opcua Industrial Simulation](../img/notebooks/example_opcua_industrial_simulation_02.png)

```text
SafeStop outcome: {'MV_Valve': 'applied:safe_value(0.0)'}
```
