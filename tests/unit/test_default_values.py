"""Verify consistent default parameter values across PYDAQ API classes and GUI forms."""

import pytest


def test_core_api_default_values():
    from pydaq.data_acquisition import DataAcquisition
    from pydaq.data_driven_control import DataDrivenControl
    from pydaq.lqr_control import LQRControl
    from pydaq.open_loop_experiment import OpenLoopExperiment
    from pydaq.pid_control import PIDControl
    from pydaq.signal_generation import SignalGeneration
    from pydaq.system_identification import SystemIdentification
    from pydaq.utils.static_identification import StaticSweepSettings

    gd = DataAcquisition()
    assert gd.ts == pytest.approx(0.05)
    assert gd.session_duration == pytest.approx(10.0)

    sd = SignalGeneration()
    assert sd.ts == pytest.approx(0.05)

    sr = OpenLoopExperiment()
    assert sr.ts == pytest.approx(0.05)
    assert sr.session_duration == pytest.approx(10.0)
    assert sr.step_time == pytest.approx(2.0)

    gm = SystemIdentification()
    assert gm.ts == pytest.approx(0.05)
    assert gm.session_duration == pytest.approx(15.0)
    assert gm.start_save_time == pytest.approx(0.0)
    assert gm.inp_lag == 2 and gm.out_lag == 2

    sweep = StaticSweepSettings()
    assert sweep.points == 10

    pid = PIDControl(1.0, 0.0, 0.0)
    assert pid.period == pytest.approx(0.05)
    assert pid.setpoint == pytest.approx(2.5)

    lqr = LQRControl()
    assert lqr.ts == pytest.approx(0.05)
    assert lqr.session_duration == pytest.approx(10.0)
    assert lqr.step_time == pytest.approx(2.0)

    ddc = DataDrivenControl()
    assert ddc.period == pytest.approx(0.05)
    assert ddc.setpoint == pytest.approx(2.5)


def test_gui_default_values(qtbot):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
    from pydaq.guis.live_identification import LiveIdentificationWindow
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog
    from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W
    from pydaq.pydaq_global import PYDAQ_Global_GUI
    from pydaq.system_identification import SystemIdentification
    from pydaq.utils.live_identification import LiveHistory

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench

    for family in (0, 1):
        desk.family.setCurrentIndex(family)

        # Data Acquisition
        desk.buttons.button(0).click()
        assert desk.form.Ts_in.value() == pytest.approx(0.05)
        assert desk.form.sesh_dur_in.value() == pytest.approx(10.0)

        # Signal Generation
        desk.buttons.button(1).click()
        assert desk.form.Ts_in.value() == pytest.approx(0.05)

        # Step Response
        desk.buttons.button(2).click()
        assert desk.form.Ts_in.value() == pytest.approx(0.05)
        assert desk.form.sesh_dur_in.value() == pytest.approx(10.0)
        assert desk.form.step_on_s_in.value() == pytest.approx(2.0)

        # System Identification
        desk.buttons.button(3).click()
        assert desk.form.Ts_in.value() == pytest.approx(0.05)
        assert desk.form.sesh_dur_in.value() == pytest.approx(15.0)

        # PID Control
        desk.buttons.button(4).click()
        assert desk.form.doubleSpinBox_period.value() == pytest.approx(0.05)
        assert desk.form.doubleSpinBox_setpoint.value() == pytest.approx(2.5)

        # LQR Control
        desk.buttons.button(5).click()
        assert desk.form.Ts_in.value() == pytest.approx(0.05)
        assert desk.form.sesh_dur_in.value() == pytest.approx(10.0)

        # Data-Driven Control
        desk.buttons.button(6).click()
        assert desk.form.doubleSpinBox_period.value() == pytest.approx(0.05)
        assert desk.form.doubleSpinBox_setpoint.value() == pytest.approx(2.5)

    sysconfig = SysIdentConfig_W()
    qtbot.addWidget(sysconfig)
    assert sysconfig.ui.inp_lag_sysid_in.value() == 2
    assert sysconfig.ui.out_lag_sysid_in.value() == 2

    pareto = ParetoConfigDialog()
    qtbot.addWidget(pareto)
    assert pareto.points.value() == 10

    with LiveHistory() as history:
        live = LiveIdentificationWindow(SystemIdentification(), history, {}, 30)
        qtbot.addWidget(live)
        assert live.samples.value() == 200

    ddc_ino = Data_Driven_Control_Window_Dialog()
    qtbot.addWidget(ddc_ino)
    assert ddc_ino.spin_ts.value() == pytest.approx(0.05)
    assert ddc_ino.spin_setpoint.value() == pytest.approx(2.5)
    assert ddc_ino.spin_umax.value() == pytest.approx(5.0)

    ddc_ni = Data_Driven_Control_NIDAQ_Window_Dialog()
    qtbot.addWidget(ddc_ni)
    assert ddc_ni.spin_ts.value() == pytest.approx(0.05)
    assert ddc_ni.spin_setpoint.value() == pytest.approx(2.5)
