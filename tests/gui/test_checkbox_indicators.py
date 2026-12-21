from PySide6 import QtCore as C, QtWidgets as W

from pydaq.guis.getmodel_sysconfig_arduino_widget import SysIdentConfig_W


def test_indicators_are_visible_and_respond_to_keyboard(qtbot):
    dialog = SysIdentConfig_W()
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(dialog.isVisible)
    checkbox = dialog.advanced
    option = W.QStyleOptionButton()
    checkbox.initStyleOption(option)
    bounds = checkbox.style().subElementRect(W.QStyle.SE_CheckBoxIndicator, option, checkbox)

    def image():
        return checkbox.grab(bounds).toImage()

    unchecked = image()
    assert bounds.width() >= 14
    assert len({unchecked.pixel(x, y) for x in range(bounds.width()) for y in range(bounds.height())}) >= 2
    checkbox.setFocus()
    qtbot.keyClick(checkbox, C.Qt.Key_Space)
    assert checkbox.isChecked()
    assert dialog.details.isVisible()
    checked = image()
    assert checked != unchecked
    checkbox.setEnabled(False)
    assert image() != checked
