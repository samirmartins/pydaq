"""Deterministic dynamic process models for industrial protocol simulators.

Provides FOPDT, nonlinear coupled Two-Tank, and Thermal Chamber models with
optional measurement noise, fault injection, and Fieldbus macrocycle gating.
Zero Qt imports.
"""

from __future__ import annotations

import math
import threading
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np


@dataclass
class FaultState:
    """Injectable plant/communication fault flags for testing robustness."""

    quality: Literal["good", "uncertain", "bad"] = "good"
    interlock_trip: bool = False
    disturbance: float = 0.0
    latency_s: float = 0.0


class DynamicPlant:
    """Base class for continuous/discrete simulated industrial plants."""

    input_specs: dict[str, tuple[str, float, float]] = {}
    output_specs: dict[str, tuple[str, float, float]] = {}

    def __init__(
        self,
        *,
        dt: float = 0.02,
        noise_std: float = 0.0,
        seed: int = 42,
        macrocycle_s: float = 0.0,
    ) -> None:
        self.dt = float(dt)
        if not math.isfinite(self.dt) or self.dt <= 0:
            raise ValueError("Plant dt must be finite and positive")
        self.noise_std = float(noise_std)
        self.macrocycle_s = max(0.0, float(macrocycle_s))
        self._rng = np.random.default_rng(seed)
        self._lock = threading.RLock()
        self.faults = FaultState()
        self.sim_time_s: float = 0.0
        self._inputs: dict[str, float] = {k: 0.0 for k in self.input_specs}
        self._outputs: dict[str, float] = {k: 0.0 for k in self.output_specs}
        self._published_outputs: dict[str, float] = dict(self._outputs)
        self._published_time_s: float = 0.0
        self._last_publish_sim_s: float = 0.0

    def _sync_published(self, *, force: bool = False) -> None:
        if force or self.macrocycle_s <= 0.0:
            self._published_outputs = dict(self._outputs)
            self._published_time_s = self.sim_time_s
            self._last_publish_sim_s = self.sim_time_s
            return
        if (self.sim_time_s - self._last_publish_sim_s) >= self.macrocycle_s - 1e-12:
            self._published_outputs = dict(self._outputs)
            self._published_time_s = self.sim_time_s
            self._last_publish_sim_s = self.sim_time_s

    def write_inputs(self, values: Mapping[str, float]) -> None:
        with self._lock:
            if not all(math.isfinite(v) for v in values.values()):
                raise ValueError("Non-finite plant input")
            for name, val in values.items():
                if name in self.input_specs:
                    _, lo, hi = self.input_specs[name]
                    self._inputs[name] = float(min(max(float(val), lo), hi))

    def read_inputs(self) -> dict[str, float]:
        with self._lock:
            return dict(self._inputs)

    def read_outputs(self) -> dict[str, float]:
        with self._lock:
            return dict(self._outputs)

    def published_snapshot(self) -> tuple[dict[str, float], float]:
        """Return ``(outputs, source_time_s)`` gated by ``macrocycle_s``."""
        with self._lock:
            return dict(self._published_outputs), self._published_time_s

    def _advance(self, dt: float) -> None:
        raise NotImplementedError

    def step(self, dt: float | None = None) -> dict[str, float]:
        step_dt = self.dt if dt is None else float(dt)
        if not math.isfinite(step_dt) or step_dt <= 0:
            raise ValueError("Step dt must be finite and positive")
        with self._lock:
            n = math.ceil(step_dt / 0.01)
            for _ in range(n):
                self._advance(step_dt / n)
                self.sim_time_s += step_dt / n
            self._sync_published()
            return dict(self._outputs)


class FOPDTPlant(DynamicPlant):
    """First-Order Plus Dead-Time process: tau * dy/dt + y = gain * u(t - dead_time) + d."""

    input_specs = {"MV_Valve": ("%", 0.0, 100.0)}
    output_specs = {"PV_Process": ("%", 0.0, 120.0)}

    def __init__(
        self,
        *,
        gain: float = 1.2,
        tau: float = 3.0,
        dead_time: float = 0.4,
        dt: float = 0.02,
        noise_std: float = 0.0,
        seed: int = 42,
        macrocycle_s: float = 0.0,
    ) -> None:
        super().__init__(dt=dt, noise_std=noise_std, seed=seed, macrocycle_s=macrocycle_s)
        self.gain = float(gain)
        self.tau = max(1e-3, float(tau))
        self.dead_time = max(0.0, float(dead_time))
        self._delay_line: deque[tuple[float, float]] = deque()
        self._delayed = 0.0
        self._y = 0.0
        self._sync_published(force=True)

    def _advance(self, dt: float) -> None:
        u_now = self._inputs["MV_Valve"]
        self._delay_line.append((self.sim_time_s + self.dead_time, u_now))
        while self._delay_line and self._delay_line[0][0] <= self.sim_time_s + 1e-12:
            self._delayed = self._delay_line.popleft()[1]
        u_delayed = self._delayed
        target = self.gain * u_delayed + self.faults.disturbance
        alpha = 1.0 - math.exp(-dt / self.tau)
        self._y += alpha * (target - self._y)
        noise = float(self._rng.normal(0.0, self.noise_std)) if self.noise_std > 0 else 0.0
        self._outputs["PV_Process"] = float(min(max(self._y + noise, 0.0), 120.0))


class TwoTankPlant(DynamicPlant):
    """Nonlinear coupled two-tank level & flow process (ideal for NARX, Pareto, and MIMO LQR)."""

    input_specs = {
        "MV_Pump1": ("%", 0.0, 100.0),
        "MV_Pump2": ("%", 0.0, 100.0),
    }
    output_specs = {
        "PV_Level1": ("cm", 0.0, 50.0),
        "PV_Level2": ("cm", 0.0, 50.0),
        "PV_Flow": ("L/min", 0.0, 10.0),
    }

    def __init__(
        self,
        *,
        dt: float = 0.02,
        noise_std: float = 0.0,
        seed: int = 42,
        macrocycle_s: float = 0.0,
    ) -> None:
        super().__init__(dt=dt, noise_std=noise_std, seed=seed, macrocycle_s=macrocycle_s)
        self._h1 = 0.0
        self._h2 = 0.0
        self._sync_published(force=True)

    def _advance(self, dt: float) -> None:
        u1 = self._inputs["MV_Pump1"]
        u2 = self._inputs["MV_Pump2"]
        dist = self.faults.disturbance
        q12 = 1.4 * math.sqrt(max(0.0, self._h1))
        q_out = 1.2 * math.sqrt(max(0.0, self._h2))
        dh1 = 0.12 * u1 - q12 + 0.05 * dist
        dh2 = q12 + 0.08 * u2 - q_out
        self._h1 = float(min(max(self._h1 + dh1 * dt, 0.0), 50.0))
        self._h2 = float(min(max(self._h2 + dh2 * dt, 0.0), 50.0))
        flow = float(min(max(0.06 * u1 + 0.04 * u2 + 0.05 * q12, 0.0), 10.0))
        n = (
            (float(self._rng.normal(0.0, self.noise_std)) for _ in range(3))
            if self.noise_std > 0
            else (0.0, 0.0, 0.0)
        )
        n1, n2, n3 = n
        self._outputs["PV_Level1"] = float(min(max(self._h1 + n1, 0.0), 50.0))
        self._outputs["PV_Level2"] = float(min(max(self._h2 + n2, 0.0), 50.0))
        self._outputs["PV_Flow"] = float(min(max(flow + n3, 0.0), 10.0))


class ThermalPlant(DynamicPlant):
    """Slow thermal chamber process around ambient temperature."""

    input_specs = {"MV_Heater": ("%", 0.0, 100.0)}
    output_specs = {"PV_Temp": ("°C", 20.0, 120.0)}

    def __init__(
        self,
        *,
        ambient: float = 25.0,
        gain: float = 0.8,
        tau: float = 12.0,
        dt: float = 0.02,
        noise_std: float = 0.0,
        seed: int = 42,
        macrocycle_s: float = 0.0,
    ) -> None:
        super().__init__(dt=dt, noise_std=noise_std, seed=seed, macrocycle_s=macrocycle_s)
        self.ambient = float(ambient)
        self.gain = float(gain)
        self.tau = max(1e-3, float(tau))
        self._temp = self.ambient
        self._outputs["PV_Temp"] = self.ambient
        self._sync_published(force=True)

    def _advance(self, dt: float) -> None:
        target = self.ambient + self.gain * self._inputs["MV_Heater"] + self.faults.disturbance
        alpha = 1.0 - math.exp(-dt / self.tau)
        self._temp += alpha * (target - self._temp)
        noise = float(self._rng.normal(0.0, self.noise_std)) if self.noise_std > 0 else 0.0
        self._outputs["PV_Temp"] = float(min(max(self._temp + noise, 20.0), 120.0))


def create_plant(name: str, **kwargs: Any) -> DynamicPlant:
    """Create a simulated industrial plant by identifier (``fopdt``, ``two_tank``, ``thermal``)."""
    key = name.strip().lower()
    factories: dict[str, type[DynamicPlant]] = {
        "fopdt": FOPDTPlant,
        "two_tank": TwoTankPlant,
        "thermal": ThermalPlant,
    }
    if key not in factories:
        raise ValueError(
            f"[PYDAQ] Unknown plant {name!r}. Choose from: {', '.join(sorted(factories))}."
        )
    return factories[key](**kwargs)
