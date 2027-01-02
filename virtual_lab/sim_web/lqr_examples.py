"""Discrete LQR teaching models matched to the virtual bench at a working input."""

from __future__ import annotations

import math

import numpy as np
from scipy.optimize import brentq
from scipy.signal import cont2discrete

from .plants import PhysicalPlant


def example_matrices(plant: str, family: str, ts: float) -> dict:
    """Use zero-order hold at the requested period and one real actuator.

    Nonlinear examples use origin-to-operating-point secants, not Jacobians.
    Consequently x_ref and u_eq are equilibria in absolute model coordinates
    compatible with the desktop's unmodified u = u_eq - K (x - x_ref).
    """
    if not math.isfinite(ts) or ts <= 0:
        raise ValueError("Sample period must be finite and positive.")
    u = 2.5
    if plant == "rc_two_stage":
        k1, k2 = 1 / .22, 1 / .484
        a, b, c = [[-k1, 0], [k2, -k2]], [[k1], [0]], [[0, 1]]
        labels = ["Stage 1 voltage (V)", "Stage 2 voltage (V)"]
        scope = "Cascaded RC dynamics; the design omits the 60 ms sensor delay."
    elif plant == "dc_motor":
        drive = 2.4 if family == "arduino" else 1.2
        # Match torque saturation and dry friction at the positive-speed equilibrium.
        def residual(w):
            current = (drive * u - .095 * w) / 2.4
            return .095 * 3.5 * math.tanh(current / 3.5) - .0012 * w - .025 * math.tanh(w / .25)
        speed = brentq(residual, 0, drive * u / .095)
        current = (drive * u - .095 * speed) / 2.4
        torque_gain = .095 * 3.5 * math.tanh(current / 3.5) / current
        damping = .0012 + .025 * math.tanh(speed / .25) / speed
        a = [[-2.4 / .005, -.095 / .005], [torque_gain / .0022, -damping / .0022]]
        b, c = [[drive / .005], [0]], [[0, .045]]
        labels = ["Armature current (A)", "Speed (rad/s)"]
        scope = "Positive-speed motor model; friction and torque saturation use operating-point secants."
    elif plant == "thermal_rig":
        drive = 3.2 if family == "arduino" else 1.6
        power = (drive * u) ** 2 / 8
        ambient = 298.15
        rise = brentq(lambda t: t / 2.8 + 6.5e-10 * ((ambient + t)**4 - ambient**4) - power,
                      0, 2.8 * power)
        a, b, c = [[-power / (0.7 * rise)]], [[power / (0.7 * u)]], [[.05]]
        labels = ["Temperature rise above 25 °C (K)"]
        scope = "Heater power and radiation use operating-point secants; the design omits the 180 ms sensor delay."
    elif plant == "solenoid_hysteresis":
        # Hysteresis makes the equilibrium path dependent. Settle a separate,
        # initially demagnetized plant under the nominal step, including recoil.
        drive = 1. if family == "arduino" else .5
        u = 3.0 if family == "arduino" else 4.8
        current = drive * u / 6
        settled = PhysicalPlant(plant).step(u, 2., board_family=family)["states"]
        force = .56 * settled[3] ** 2
        position = force / 45
        inductance = .060 + .030 * position / .012
        # Position/velocity in mm avoid poor scaling of the mechanical state.
        a = [[-6 / inductance, 0, -current * (.030 / .012) / (1000 * inductance)],
             [0, 0, 1], [1000 * force / (current * .08), -45 / .08, -1.2 / .08]]
        b, c = [[drive / inductance], [0], [0]], [[0, 4.5 / 12, 0]]
        labels = ["Coil current (A)", "Position (mm)", "Velocity (mm/s)"]
        scope = "Rising-branch solenoid approximation from rest; reversal memory and mechanical stops are not in the design."
    else:
        raise ValueError(f"Unknown LQR example: {plant}")

    a, b, c = map(np.asarray, (a, b, c))
    x_ref = np.linalg.solve(-a, b[:, 0] * u)
    ad, bd, cd, dd, _ = cont2discrete((a, b, c, np.zeros((1, 1))), ts, method="zoh")
    # Penalize the observed voltage error; only attainable operating points
    # are offered. No artificial access to the nonlinear plant's hidden state.
    return dict(A=ad.tolist(), B=bd.tolist(), C=cd.tolist(), D=dd.tolist(),
                Q=(c.T @ c).tolist(), R=[[3. if plant == "solenoid_hysteresis" else 1.]], x_ref=x_ref.tolist(), u_eq=[u],
                state_labels=labels, scope=scope)
