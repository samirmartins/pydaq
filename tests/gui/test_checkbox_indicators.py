import pytest
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from pydaq.guis.data_driven_control_nidaq_window_dialog import (
    Data_Driven_Control_NIDAQ_Window_Dialog,
)
from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
from pydaq.guis.gui_helpers import open_prbs_config_dialog
from pydaq.guis.multiobjective_identification import ParetoConfigDialog
from pydaq.guis.prbs_config_widget import PRBSConfig_W
from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W
from pydaq.pydaq_global import PYDAQ_Global_GUI


def _indicator_image(checkbox):
    option = W.QStyleOptionButton()
    checkbox.initStyleOption(option)
    bounds = checkbox.style().subElementRect(W.QStyle.SE_CheckBoxIndicator, option, checkbox)
    assert bounds.width() >= 12 and bounds.height() >= 12
    return checkbox.grab(bounds).toImage()


def _assert_checkbox_states(qtbot, checkbox, *, test_keyboard=True):
    """Verify visible indicator contrast across unchecked, checked, and disabled states."""
    assert checkbox.isVisible()
    original_checked = checkbox.isChecked()
    original_enabled = checkbox.isEnabled()
    checkbox.setEnabled(True)
    checkbox.setChecked(False)
    qtbot.wait(5)
    unchecked = _indicator_image(checkbox)
    assert (
        len(
            {
                unchecked.pixel(x, y)
                for x in range(unchecked.width())
                for y in range(unchecked.height())
            }
        )
        >= 2
    )

    if test_keyboard:
        checkbox.setFocus()
        qtbot.keyClick(checkbox, C.Qt.Key_Space)
        assert checkbox.isChecked()
    else:
        checkbox.setChecked(True)
    qtbot.wait(5)
    checked = _indicator_image(checkbox)
    assert checked != unchecked

    checkbox.setEnabled(False)
    qtbot.wait(5)
    disabled_checked = _indicator_image(checkbox)
    assert disabled_checked != checked

    checkbox.setEnabled(original_enabled)
    checkbox.setChecked(original_checked)


@pytest.mark.parametrize("style_name", ["Fusion", "Windows"])
def test_indicators_are_visible_and_respond_to_keyboard(qtbot, style_name):
    style = W.QStyleFactory.create(style_name)
    if style is None:
        pytest.skip(f"The {style_name} Qt style is unavailable")
    dialog = SysIdentConfig_W()
    qtbot.addWidget(dialog)
    style.setParent(dialog)
    for widget in [dialog, *dialog.findChildren(W.QCheckBox)]:
        widget.setStyle(style)
    dialog.show()
    qtbot.waitUntil(dialog.isVisible)
    _assert_checkbox_states(qtbot, dialog.advanced)
    dialog.advanced.setChecked(True)
    assert dialog.details.isVisible()
    _assert_checkbox_states(qtbot, dialog.ui.true_ext_lsq)

    # Basis-specific checkboxes when Fourier and univariate bases are active.
    dialog.basis.setCurrentIndex(dialog.basis.findData("fourier"))
    qtbot.wait(5)
    _assert_checkbox_states(qtbot, dialog.fourier_ensemble)
    dialog.basis.setCurrentIndex(dialog.basis.findData("legendre"))
    qtbot.wait(5)
    _assert_checkbox_states(qtbot, dialog.basis_ensemble)
    _assert_checkbox_states(qtbot, dialog.basis_bias)

    # Verify tristate indeterminate rendering uses a distinct visual state.
    dialog.advanced.setTristate(True)
    dialog.advanced.setCheckState(C.Qt.CheckState.Unchecked)
    unchecked = _indicator_image(dialog.advanced)
    dialog.advanced.setCheckState(C.Qt.CheckState.Checked)
    checked = _indicator_image(dialog.advanced)
    dialog.advanced.setCheckState(C.Qt.CheckState.PartiallyChecked)
    partial = _indicator_image(dialog.advanced)
    assert partial != unchecked and partial != checked


def test_workbench_checkbox_indicators_are_visible_across_screens(qtbot, arduino, nidaq):
    """Audit checkboxes across Workbench operations (Arduino and NI-DAQ) in a compact window."""
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.resize(760, 480)
    window.show()
    qtbot.waitUntil(window.isVisible)
    desk = window.workbench

    for family in (0, 1):
        desk.family.setCurrentIndex(family)
        # Signal Generation (save_timestamps)
        desk.buttons.button(1).click()
        _assert_checkbox_states(qtbot, desk.form.save_timestamps)

        # System Identification (multiobjective; offline_selection lives in Model settings)
        desk.buttons.button(3).click()
        _assert_checkbox_states(qtbot, desk.form.multiobjective)

        # LQR Control (plot axes checkboxes)
        desk.buttons.button(5).click()
        for name in ("chk_plot_y", "chk_plot_x", "chk_plot_e", "chk_plot_u"):
            _assert_checkbox_states(qtbot, getattr(desk.form, name))

    for family, operation in ((0, 0), (1, 0), (1, 1)):
        desk.family.setCurrentIndex(family)
        desk.buttons.button(operation).click()
        action = desk.form.channel_actions[1]
        _assert_menu_indicator(qtbot, window, desk.form.channel_menu, action)

    # Arduino output uses a scrollable list of checkbox widgets.
    desk.family.setCurrentIndex(0)
    desk.buttons.button(1).click()
    ao_menu = desk.form.channel_menu
    ao_menu.popup(window.mapToGlobal(C.QPoint(20, 20)))
    qtbot.waitUntil(ao_menu.isVisible)
    menu_boxes = ao_menu.findChildren(W.QCheckBox)
    assert len(menu_boxes) >= 2
    _assert_checkbox_states(qtbot, menu_boxes[1], test_keyboard=False)
    ao_menu.hide()


def _assert_menu_indicator(qtbot, window, menu, action):
    menu.popup(window.mapToGlobal(C.QPoint(20, 20)))
    qtbot.waitUntil(menu.isVisible)
    original = action.isChecked()
    try:
        action.setChecked(False)
        qtbot.wait(5)
        unchecked = menu.grab(menu.actionGeometry(action)).toImage()
        action.setChecked(True)
        qtbot.wait(5)
        checked = menu.grab(menu.actionGeometry(action)).toImage()
        assert checked != unchecked
    finally:
        menu.hide()
        action.setChecked(original)


def test_dialog_checkbox_indicators_are_visible(qtbot, monkeypatch, arduino, nidaq):
    """Audit checkboxes in Pareto, PRBS, and Data-Driven Control dialogs."""
    pareto = ParetoConfigDialog()
    qtbot.addWidget(pareto)
    pareto.show()
    qtbot.waitUntil(pareto.isVisible)
    _assert_checkbox_states(qtbot, pareto.advanced_toggle)
    pareto.advanced_toggle.setChecked(True)
    _assert_checkbox_states(qtbot, pareto.gain)
    pareto.source.setCurrentIndex(pareto.source.findData("sweep"))
    qtbot.wait(5)
    _assert_checkbox_states(qtbot, pareto.return_sweep)

    # PRBSConfig_W via open_prbs_config_dialog
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.family.setCurrentIndex(0)
    window.workbench.buttons.button(3).click()
    form = window.workbench.form
    captured = []

    def inspect_prbs(self):
        self.show()
        qtbot.waitUntil(self.isVisible)
        _assert_checkbox_states(qtbot, self.auto_design)
        captured.append(self.auto_design.text())
        return 0

    monkeypatch.setattr(PRBSConfig_W, "exec", inspect_prbs)
    open_prbs_config_dialog(form, PRBSConfig_W)
    assert captured == ["Auto-design PRBS"]

    # DDC cycle dialogs hide check_save by design (recording summary is shown instead)
    for cls in (Data_Driven_Control_Window_Dialog, Data_Driven_Control_NIDAQ_Window_Dialog):
        dlg = cls()
        qtbot.addWidget(dlg)
        dlg.show()
        qtbot.waitUntil(dlg.isVisible)
        assert not dlg.check_save.isVisible()


def test_buttons_define_pressed_visual_feedback(qtbot):
    import numpy as np
    from PySide6.QtWidgets import QPushButton

    from pydaq.guis import presentation, workbench
    from pydaq.guis.error_window_gui import Error_window
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog
    from pydaq.guis.realtime_plot import show_identification_comparison
    from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W

    assert "QPushButton:pressed" in presentation.DESKTOP_STYLE
    assert "#footer QPushButton:pressed" in workbench.STYLE
    assert "#rail QPushButton:pressed" in workbench.STYLE
    assert 'QRadioButton[segment="true"]:pressed' in workbench.STYLE

    button = QPushButton("Action")
    button.setStyleSheet(presentation.DESKTOP_STYLE)
    qtbot.addWidget(button)
    button.show()
    qtbot.waitUntil(button.isVisible)
    idle = button.grab().toImage()
    button.setDown(True)
    qtbot.wait(5)
    pressed = button.grab().toImage()
    assert pressed != idle

    err = Error_window()
    qtbot.addWidget(err)
    assert ":pressed" in err.dismiss.styleSheet()

    editor = SysIdentConfig_W()
    qtbot.addWidget(editor)
    assert ":pressed" in editor.apply.styleSheet()

    ddc = Data_Driven_Control_Window_Dialog()
    qtbot.addWidget(ddc)
    assert ":pressed" in ddc.button_start.styleSheet()
    assert ":pressed" in ddc.button_stop.styleSheet()

    pid = PID_Control_Window_Dialog()
    qtbot.addWidget(pid)
    pid.paused = False
    pid._update_pause_action()
    assert ":pressed" in pid.pushButton_startstop.styleSheet()

    main = PYDAQ_Global_GUI()
    qtbot.addWidget(main)
    assert ":pressed" in main.workbench.board_setup.styleSheet()

    t = np.array([0.0, 0.1])
    cmp_win = show_identification_comparison(
        t, t, (t, t), [("A", 1, 0.0), ("B", 1, 0.0)], lambda _: None, None
    )
    qtbot.addWidget(cmp_win)
    assert "QPushButton:pressed" in cmp_win.centralWidget().styleSheet()
