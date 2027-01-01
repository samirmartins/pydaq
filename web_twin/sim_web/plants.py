"""First-principles physics models for four electrical engineering laboratory plants."""

from __future__ import annotations

from collections import deque
import math
from typing import Any, Callable

import numpy as np

PLANT_IDS = (
    "rc_two_stage",
    "dc_motor",
    "thermal_rig",
    "solenoid_hysteresis",
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _clamp_for_board(val: float, board_family: str) -> float:
    return _clamp(val, -10.0, 10.0) if board_family == "nidaq" else _clamp(val, 0.0, 5.0)


def _rk4_step(state: list[float], h: float, deriv: Callable[[list[float], float], list[float]], t_local: float) -> list[float]:
    n = len(state)
    k1 = deriv(state, t_local)
    s2 = [state[i] + 0.5 * h * k1[i] for i in range(n)]
    k2 = deriv(s2, t_local + 0.5 * h)
    s3 = [state[i] + 0.5 * h * k2[i] for i in range(n)]
    k3 = deriv(s3, t_local + 0.5 * h)
    s4 = [state[i] + h * k3[i] for i in range(n)]
    k4 = deriv(s4, t_local + h)
    return [state[i] + (h / 6.0) * (k1[i] + 2.0 * k2[i] + 2.0 * k3[i] + k4[i]) for i in range(n)]


class _DelayLine:
    """Continuous-time transport delay buffer supporting arbitrary step sizes."""

    def __init__(self, delay_s: float, initial: float = 0.0) -> None:
        self.delay_s = float(delay_s)
        self.initial = float(initial)
        self._history = deque([(-1.0, self.initial), (0.0, self.initial)])

    def reset(self, initial: float | None = None) -> None:
        if initial is not None:
            self.initial = float(initial)
        self._history = deque([(-1.0, self.initial), (0.0, self.initial)])

    def push_and_sample(self, t: float, value: float) -> float:
        self._history.append((t, value))
        target_t = t - self.delay_s
        while len(self._history) > 2 and self._history[1][0] <= target_t:
            self._history.popleft()
        t0, v0 = self._history[0]
        t1, v1 = self._history[1]
        if target_t <= t0:
            return v0
        result = v0 + (target_t - t0) * (v1 - v0) / (t1 - t0)
        return result


PLANT_SPECS: dict[str, dict[str, Any]] = {
    "rc_two_stage": {
        "id": "rc_two_stage",
        "name": "Two-Stage RC Network with Buffer & Delay",
        "short_name": "1. RC Network",
        "subtitle": "Linear cascaded RC filter with transport delay (reference for Step, ZN, ARX, PID, LQR, NCbT)",
        "default_ts": 0.05,
        "recommended_duration": 6.0,
        "arduino_range": [0.0, 5.0],
        "nidaq_range": [-10.0, 10.0],
        "supports_static_curve": True,
        "states_labels": ["v_C1 (V)", "v_C2 (V)"],
        "channels": [
            {"id": "ch0", "label": "Output Voltage v_C2", "unit": "V"},
            {"id": "ch1", "label": "Stage 1 Voltage v_C1", "unit": "V"},
        ],
        "params": [
            {"label": "R1 / C1", "value": "10 kOhm / 22 uF"},
            {"label": "R2 / C2", "value": "22 kOhm / 22 uF"},
            {"label": "Delay", "value": "0.06 s"},
        ],
    },
    "dc_motor": {
        "id": "dc_motor",
        "name": "Armature-Controlled DC Motor Bench",
        "short_name": "2. DC Motor",
        "subtitle": "Multi-scale armature current + speed dynamics with dry-friction deadband and magnetic saturation",
        "default_ts": 0.02,
        "recommended_duration": 4.0,
        "arduino_range": [0.0, 5.0],
        "nidaq_range": [-10.0, 10.0],
        "supports_static_curve": True,
        "states_labels": ["i_a (A)", "omega (rad/s)"],
        "channels": [
            {"id": "ch0", "label": "Tachogenerator Voltage", "unit": "V"},
            {"id": "ch1", "label": "Shunt Current Voltage", "unit": "V"},
        ],
        "params": [
            {"label": "Ra / La", "value": "2.4 Ohm / 5 mH"},
            {"label": "Kt = Ke", "value": "0.095 V*s/rad"},
            {"label": "J / B", "value": "2.2e-3 kg*m2 / 1.2e-3"},
        ],
    },
    "thermal_rig": {
        "id": "thermal_rig",
        "name": "Thermal Power-Resistor Rig with NTC/LM35",
        "short_name": "3. Thermal Rig",
        "subtitle": "Nonlinear radiative heat balance with conduction dead time and analytic steady-state curve",
        "default_ts": 0.2,
        "recommended_duration": 60.0,
        "arduino_range": [0.0, 5.0],
        "nidaq_range": [-10.0, 10.0],
        "supports_static_curve": True,
        "states_labels": ["T (deg C)"],
        "channels": [
            {"id": "ch0", "label": "Temperature Sensor Voltage", "unit": "V"},
            {"id": "ch1", "label": "Heater Drive Monitor", "unit": "V"},
        ],
        "params": [
            {"label": "C_th / R_th", "value": "0.7 J/K / 2.8 K/W"},
            {"label": "R_h", "value": "8.0 Ohm"},
            {"label": "Dead time", "value": "0.18 s"},
        ],
    },
    "solenoid_hysteresis": {
        "id": "solenoid_hysteresis",
        "name": "Electromagnetic Solenoid Actuator with Hysteresis",
        "short_name": "4. Solenoid",
        "subtitle": "Coil + Duhem magnetic hysteresis memory coupled to spring-damper armature and Hall sensor",
        "default_ts": 0.02,
        "recommended_duration": 4.0,
        "arduino_range": [0.0, 5.0],
        "nidaq_range": [-10.0, 10.0],
        "supports_static_curve": True,
        "states_labels": ["i_coil (A)", "x (m)", "v (m/s)", "b_mem"],
        "channels": [
            {"id": "ch0", "label": "Hall Position Voltage", "unit": "V"},
            {"id": "ch1", "label": "Coil Current Voltage", "unit": "V"},
        ],
        "params": [
            {"label": "R / L(x)", "value": "6.0 Ohm / 60-90 mH"},
            {"label": "m / c / k", "value": "0.08 kg / 1.2 / 45"},
            {"label": "Stroke", "value": "12 mm (Duhem F~B^2)"},
        ],
    },
}


class PhysicalPlant:
    """Sub-stepped RK4 continuous-time simulator for one of the four EE bench plants."""

    def __init__(self, plant_id: str) -> None:
        if plant_id not in PLANT_SPECS:
            raise ValueError(f"Unknown plant '{plant_id}'. Expected one of {PLANT_IDS}.")
        self.plant_id = plant_id
        self._spec = PLANT_SPECS[plant_id]
        self.t = 0.0
        self.state: list[float] = []
        self._delay = _DelayLine(0.06 if plant_id == "rc_two_stage" else 0.18, 0.0)
        self.reset()

    def metadata(self) -> dict[str, Any]:
        return {
            **self._spec,
            "schematic_url": f"./assets/plants/{self.plant_id}.svg",
        }

    def reset(self) -> None:
        self.t = 0.0
        if self.plant_id == "thermal_rig":
            self.state = [25.0]
            self._delay.reset(25.0)
        elif self.plant_id == "solenoid_hysteresis":
            self.state = [0.0, 0.0, 0.0, 0.0]
        else:
            self.state = [0.0, 0.0]
            self._delay.reset(0.0)

    def _max_substep(self) -> float:
        return {
            "rc_two_stage": 0.005,
            "dc_motor": 0.0005,
            "thermal_rig": 0.02,
            "solenoid_hysteresis": 0.002,
        }[self.plant_id]

    def static_curve(self, u_values: np.ndarray | list[float], board_family: str = "arduino",
                     channel: str = "ch0") -> np.ndarray:
        """Return the theoretical steady-state voltage of the selected sensor."""
        pin = channel.split("/")[-1].lower()
        monitor = pin in ("a1", "ai1", "ch1")
        if not monitor and pin not in ("a0", "ai0", "ch0"):
            raise ValueError("No theoretical static curve for an unwired channel.")
        arr = np.asarray(u_values, dtype=float).reshape(-1)
        out = np.zeros_like(arr)
        asc0 = 0.5 * (1.0 + math.tanh(2.2 * (-0.875)))
        for idx, raw_u in enumerate(arr):
            u = _clamp_for_board(float(raw_u), board_family)
            if self.plant_id == "rc_two_stage":
                out[idx] = u
            elif self.plant_id == "thermal_rig":
                v_h = 3.2 * u if board_family != "nidaq" else 1.6 * abs(u)
                p_in = (v_h * v_h) / 8.0
                t_amb = 25.0
                t_c = t_amb + p_in * 2.8
                for _ in range(12):
                    tk = t_c + 273.15
                    tak = t_amb + 273.15
                    f_val = p_in - (t_c - t_amb) / 2.8 - 6.5e-10 * (tk**4 - tak**4)
                    df = -1.0 / 2.8 - 4.0 * 6.5e-10 * (tk**3)
                    t_c -= f_val / df
                out[idx] = _clamp_for_board(v_h / 4 if monitor else (t_c - t_amb) * 0.05, board_family)
            elif self.plant_id == "dc_motor":
                va = 2.4 * u if board_family != "nidaq" else 1.2 * u
                w = va / 0.12 if abs(va) > 0.3 else 0.0
                for _ in range(80):
                    i_a = (va - 0.095 * w) / 2.4
                    tau_em = 0.095 * 3.5 * math.tanh(i_a / 3.5)
                    tau_f = 0.025 * math.tanh(w / 0.25)
                    w += 0.25 * (tau_em - 0.0012 * w - tau_f) / 0.005
                out[idx] = _clamp_for_board(0.8 * i_a if monitor else 0.045 * w, board_family)
            else:
                i_coil = abs(u) / 6.0 if board_family != "nidaq" else abs(u) / 12.0
                h_field = i_coil / 0.42
                raw_mid = 0.5 * (1.0 + math.tanh(2.2 * (h_field - 0.875)))
                b_mid = max(0.0, (raw_mid - asc0) / (1.0 - asc0))
                x = min(0.012, (0.56 * (b_mid * b_mid)) / 45.0)
                out[idx] = _clamp_for_board(4 * i_coil if monitor else (x / 0.012) * 4.5, board_family)
        return out

    def step(
        self,
        u: float,
        dt: float,
        disturbance: float = 0.0,
        board_family: str = "arduino",
        noise_std: float = 0.0,
        rng: np.random.Generator | None = None,
    ) -> dict[str, Any]:
        """Advance the plant ODE by dt seconds with sub-stepped RK4 integration."""
        dt = max(1e-6, float(dt))
        u_cmd = _clamp_for_board(float(u), board_family)
        substeps = max(1, math.ceil(dt / self._max_substep()))
        h = dt / substeps

        if self.plant_id == "rc_two_stage":
            def deriv(s: list[float], _t: float) -> list[float]:
                v1, v2 = s
                dv1 = ((u_cmd - v1) / 10_000.0) / 22e-6
                dv2 = ((v1 - v2) / 22_000.0 + (0.5 * disturbance) / 22_000.0) / 22e-6
                return [dv1, dv2]
            for _ in range(substeps):
                self.state = _rk4_step(self.state, h, deriv, self.t)
                self.t += h
                v2_del = self._delay.push_and_sample(self.t, self.state[1])
            ch0, ch1 = v2_del, self.state[0]
            physical = {"v_c1_v": self.state[0], "v_c2_v": self.state[1], "v_c2_delayed_v": v2_del}

        elif self.plant_id == "dc_motor":
            va = 2.4 * u_cmd if board_family != "nidaq" else 1.2 * u_cmd
            def deriv(s: list[float], _t: float) -> list[float]:
                ia, w = s
                di = (va - 2.4 * ia - 0.095 * w) / 0.005
                tau_em = 0.095 * 3.5 * math.tanh(ia / 3.5)
                tau_f = 0.025 * math.tanh(w / 0.25)
                dw = (tau_em - 0.0012 * w - tau_f - 0.02 * disturbance) / 0.0022
                return [di, dw]
            for _ in range(substeps):
                self.state = _rk4_step(self.state, h, deriv, self.t)
                self.t += h
            ch0 = _clamp_for_board(0.045 * self.state[1], board_family)
            ch1 = _clamp_for_board(0.8 * self.state[0], board_family)
            physical = {"current_a": self.state[0], "omega_rad_s": self.state[1], "armature_v": va}

        elif self.plant_id == "thermal_rig":
            v_h = 3.2 * u_cmd if board_family != "nidaq" else 1.6 * abs(u_cmd)
            p_in = (v_h * v_h) / 8.0 + 4.0 * disturbance
            tak = 25.0 + 273.15
            def deriv(s: list[float], _t: float) -> list[float]:
                temp = s[0]
                tk = temp + 273.15
                return [(p_in - (temp - 25.0) / 2.8 - 6.5e-10 * (tk**4 - tak**4)) / 0.7]
            for _ in range(substeps):
                self.state = _rk4_step(self.state, h, deriv, self.t)
                self.t += h
                temp_del = self._delay.push_and_sample(self.t, self.state[0])
            ch0 = _clamp_for_board((temp_del - 25.0) * 0.05, board_family)
            ch1 = _clamp_for_board(v_h / 4.0, board_family)
            physical = {"temp_c": self.state[0], "temp_delayed_c": temp_del, "heater_w": p_in}

        else:  # solenoid_hysteresis
            u_eff = abs(u_cmd) if board_family != "nidaq" else 0.5 * abs(u_cmd)
            raw_asc0 = 0.5 * (1.0 + math.tanh(2.2 * (-1.15)))
            raw_desc0 = 0.5 * (1.0 + math.tanh(2.2 * (-0.60)))
            def deriv(s: list[float], _t: float) -> list[float]:
                i_c, x, v, b_mem = s
                x_c = _clamp(x, 0.0, 0.012)
                l_x = 0.060 + 0.030 * (x_c / 0.012)
                dl_dx = 0.030 / 0.012
                di = (u_eff + 0.5 * disturbance - 6.0 * i_c - i_c * dl_dx * v) / l_x
                h_field = max(0.0, i_c) / 0.42
                dh = di / 0.42
                b_asc = max(0.0, (0.5 * (1.0 + math.tanh(2.2 * (h_field - 1.15))) - raw_asc0) / (1.0 - raw_asc0))
                b_desc = max(0.0, (0.5 * (1.0 + math.tanh(2.2 * (h_field - 0.60))) - 0.5 * raw_desc0) / (1.0 - 0.5 * raw_desc0))
                db = 6.0 * ((b_asc - b_mem) * max(dh, 0.0) + (b_desc - b_mem) * max(-dh, 0.0))
                b_c = _clamp(b_mem, 0.0, 1.0)
                f_mag = 0.56 * (b_c * b_c)
                dv = (f_mag - 1.2 * v - 45.0 * x_c) / 0.08
                return [di, v, dv, db]
            for _ in range(substeps):
                self.state = _rk4_step(self.state, h, deriv, self.t)
                if self.state[1] <= 0.0:
                    self.state[1] = 0.0
                    if self.state[2] < 0.0:
                        self.state[2] = 0.0
                elif self.state[1] >= 0.012:
                    self.state[1] = 0.012
                    if self.state[2] > 0.0:
                        self.state[2] = 0.0
                self.state[3] = _clamp(self.state[3], 0.0, 1.0)
                self.t += h
            ch0 = _clamp_for_board((self.state[1] / 0.012) * 4.5, board_family)
            ch1 = _clamp_for_board(self.state[0] * 4.0, board_family)
            physical = {"coil_a": self.state[0], "position_mm": self.state[1] * 1000.0, "flux_pu": self.state[3]}

        if noise_std > 0.0 and rng is not None:
            ch0 = _clamp_for_board(ch0 + float(rng.normal(0.0, noise_std)), board_family)
            ch1 = _clamp_for_board(ch1 + float(rng.normal(0.0, noise_std)), board_family)

        return {
            "ch0": float(ch0),
            "ch1": float(ch1),
            "states": [float(v) for v in self.state],
            "physical": physical,
        }


def create_plant(plant_id: str) -> PhysicalPlant:
    return PhysicalPlant(plant_id)


def list_plant_metadata() -> list[dict[str, Any]]:
    return [PhysicalPlant(pid).metadata() for pid in PLANT_IDS]
