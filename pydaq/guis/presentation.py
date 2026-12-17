"""Single opt-in switch while the desktop migration is under validation."""

import os


def workbench_enabled():
    return os.environ.get("PYDAQ_WORKBENCH") == "1"


def style_dialog(dialog):
    """Apply the compact palette locally so host applications keep their own style."""
    if not workbench_enabled():
        return
    from PySide6.QtWidgets import QWidget

    for widget in dialog.findChildren(QWidget):
        if widget.styleSheet():
            widget.setStyleSheet("")
    dialog.setStyleSheet("""
        QWidget { background: white; color: #16325F; }
        QLabel, QCheckBox, QRadioButton { background: transparent; }
        QLineEdit, QAbstractSpinBox, QComboBox, QTableView, QTextEdit {
            border: 1px solid #8096AB; border-radius: 3px; selection-background-color: #007574;
        }
        QAbstractSpinBox QLineEdit, QComboBox QLineEdit { border: none; }
        QHeaderView::section, QTabBar::tab { background: #E7F0F4; padding: 5px; }
        QGroupBox { font-weight: bold; border: 1px solid #CBD7DF; margin-top: 12px; padding-top: 8px; }
        QGroupBox::title { subcontrol-origin: margin; left: 8px; }
        QPushButton { background: #E7F0F4; border: 1px solid #8096AB; border-radius: 4px; padding: 4px; }
        QPushButton:hover { border-color: #007574; }
        QProgressBar::chunk, QTabBar::tab:selected, #start_button, #upload_button,
        #pushButton_startstop, #save_button { background: #007574; color: white; }
        QWidget:disabled { color: #64748B; background: #EDF2F5; }
        QWidget:focus { border: 2px solid #007574; }
    """)
