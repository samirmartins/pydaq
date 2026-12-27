"""TDD unit tests for simulated industrial dynamic plants and Fieldbus macrocycle gating."""

from __future__ import annotations

import math

import pytest

from pydaq.industrial_sim import (
    FaultState,
    FOPDTPlant,
    ThermalPlant,
    TwoTankPlant,
    create_plant,
)


def test_fopdt_plant_respects_dead_time_and_steady_state_gain():
    plant = FOPDTPlant(gain=1.2, tau=1.0, dead_time=0.2, dt=0.05, noise_std=0.0, seed=1)
    assert math.isclose(plant.read_outputs()["PV_Process"], 0.0, abs_tol=1e-9)

    plant.write_inputs({"MV_Valve": 50.0})
    # During dead time (first 0.15 s), output remains near 0
    for _ in range(3):
        plant.step(0.05)
    assert plant.read_outputs()["PV_Process"] < 1.0

    # After ~10 * tau, steady state approaches gain * 50 = 60.0
    for _ in range(220):
        plant.step(0.05)
    assert math.isclose(plant.read_outputs()["PV_Process"], 60.0, rel_tol=0.02)


def test_two_tank_plant_is_coupled_and_nonlinear():
    plant = TwoTankPlant(dt=0.05, noise_std=0.0, seed=2)
    plant.write_inputs({"MV_Pump1": 60.0, "MV_Pump2": 0.0})
    for _ in range(100):
        plant.step(0.05)
    out = plant.read_outputs()
    assert out["PV_Level1"] > 1.0
    assert out["PV_Level2"] > 0.5
    assert out["PV_Flow"] > 0.0

    # Second pump raises Level2 directly
    level2_before = out["PV_Level2"]
    plant.write_inputs({"MV_Pump1": 60.0, "MV_Pump2": 50.0})
    for _ in range(80):
        plant.step(0.05)
    assert plant.read_outputs()["PV_Level2"] > level2_before


def test_thermal_plant_settles_at_ambient_and_heats_up():
    plant = ThermalPlant(ambient=25.0, gain=0.8, tau=2.0, dt=0.05, noise_std=0.0, seed=3)
    assert math.isclose(plant.read_outputs()["PV_Temp"], 25.0, abs_tol=1e-6)

    plant.write_inputs({"MV_Heater": 50.0})
    for _ in range(300):
        plant.step(0.05)
    assert math.isclose(plant.read_outputs()["PV_Temp"], 25.0 + 0.8 * 50.0, rel_tol=0.02)


def test_fault_state_and_fieldbus_macrocycle_gating():
    plant = FOPDTPlant(gain=1.0, tau=0.5, dead_time=0.0, dt=0.05, noise_std=0.0, macrocycle_s=0.25)
    plant.write_inputs({"MV_Valve": 40.0})
    plant.step(0.05)
    snap1, ts1 = plant.published_snapshot()
    plant.step(0.05)
    snap2, ts2 = plant.published_snapshot()
    # Within macrocycle_s=0.25, published snapshot and source timestamp stay frozen
    assert snap1 == snap2
    assert ts1 == ts2

    # Advance past macrocycle_s=0.25 -> snapshot and timestamp update
    for _ in range(5):
        plant.step(0.05)
    snap3, ts3 = plant.published_snapshot()
    assert ts3 > ts1
    assert snap3["PV_Process"] > snap1["PV_Process"]

    plant.faults = FaultState(quality="bad", interlock_trip=True, disturbance=5.0)
    assert plant.faults.quality == "bad"
    assert plant.faults.interlock_trip is True


def test_create_plant_factory_and_invalid_name():
    assert isinstance(create_plant("fopdt"), FOPDTPlant)
    assert isinstance(create_plant("two_tank"), TwoTankPlant)
    assert isinstance(create_plant("thermal"), ThermalPlant)
    with pytest.raises(ValueError, match="Unknown plant"):
        create_plant("nonexistent")
