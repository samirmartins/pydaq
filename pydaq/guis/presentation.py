"""Shared workbench presentation for desktop dialogs."""

from PySide6.QtCore import QLocale
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox, QTableWidget


class _DecimalValidator(QValidator):
    """Normalize before Qt can interpret a comma as a thousands separator."""

    def validate(self, text, position):
        return self.parent().validate(text.replace(",", "."), position)

    def fixup(self, text):
        return self.parent().fixup(text.replace(",", "."))


def normalize_decimal_cell(item):
    """Accept a pasted decimal comma in a single numeric cell, never in a vector."""
    text = item.text()
    if text.count(",") == 1 and "." not in text:
        item.setText(text.replace(",", "."))


def numeric_format(widget):
    """Keep PYDAQ numbers independent of the host application's locale."""
    widget.setLocale(QLocale.c())
    for field in widget.findChildren(QDoubleSpinBox):
        field.lineEdit().setValidator(_DecimalValidator(field))
    for table in widget.findChildren(QTableWidget):
        table.itemChanged.connect(normalize_decimal_cell)


def style_dialog(dialog):
    """Apply the compact palette locally so host applications keep their own style."""
    from PySide6.QtWidgets import QWidget

    numeric_format(dialog)
    # Resolve the generated form style before replacing it in an active Qt session.
    dialog.ensurePolished()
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


def editor_layout(dialog, title, actions, context, width=990, height=650):
    """Give an existing Qt form a workbench header, context and fixed actions."""
    from PySide6 import QtCore as C, QtWidgets as W

    body = W.QWidget()
    body.setLayout(dialog.layout())
    body.setStyleSheet(dialog.styleSheet())
    dialog.setMinimumSize(0, 0)
    dialog.setMaximumSize(16777215, 16777215)
    layout = W.QGridLayout(dialog)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    header = W.QLabel("PYDAQ     /     " + title)
    header.setStyleSheet("background:#16325F; color:white; font-size:18px; font-weight:bold; padding:16px 22px;")
    layout.addWidget(header, 0, 0, 1, 2)
    dialog.editor_scroll = W.QScrollArea()
    dialog.editor_scroll.setWidgetResizable(True)
    dialog.editor_scroll.setFrameShape(W.QFrame.NoFrame)
    dialog.editor_scroll.setWidget(body)
    layout.addWidget(dialog.editor_scroll, 1, 0)
    dialog.context = W.QLabel(context)
    dialog.context.setTextFormat(C.Qt.PlainText)
    dialog.context.setWordWrap(True)
    dialog.context.setAlignment(C.Qt.AlignTop)
    dialog.context.setStyleSheet("background:#F0F5F7; padding:20px; color:#16325F; font-size:14px;")
    dialog.context.setFixedWidth(252)
    dialog.context.setSizePolicy(W.QSizePolicy.Fixed, W.QSizePolicy.Ignored)
    layout.addWidget(dialog.context, 1, 1)
    layout.setRowStretch(1, 1)
    footer = W.QFrame()
    footer.setStyleSheet("QFrame {background:#E7F0F4;}")
    buttons = W.QHBoxLayout(footer)
    buttons.setContentsMargins(18, 12, 18, 12)
    buttons.addStretch()
    if not actions:
        apply = W.QPushButton("Apply", objectName="applySettings")
        apply.clicked.connect(dialog.accept)
        actions = [apply]
    if len(actions) == 1:
        dialog.cancel_button = W.QPushButton("Cancel")
        dialog.cancel_button.clicked.connect(dialog.reject if isinstance(dialog, W.QDialog) else dialog.close)
        buttons.addWidget(dialog.cancel_button)
    for button in actions:
        button.setMaximumSize(16777215, 16777215)
        button.setMinimumHeight(34)
        button.setMinimumWidth(104)
        buttons.addWidget(button)
    actions[-1].setStyleSheet("QPushButton:enabled {background:#007574;color:white;font-weight:bold;padding:6px 14px;}")
    layout.addWidget(footer, 2, 0, 1, 2)
    dialog.resize(width, height)


def style_cycle(dialog, board):
    """Keep cycle navigation and status visible as the worker switches tabs."""
    from PySide6.QtWidgets import QLabel

    style_dialog(dialog)
    dialog.setMinimumSize(760, 490)
    dialog.resize(1160, 700)
    dialog.cycle_heading = QLabel(f"Data-driven control   /   {board}")
    dialog.cycle_heading.setStyleSheet("background:#16325F; color:white; font-size:18px; font-weight:bold; padding:10px;")
    dialog.layout().insertWidget(0, dialog.cycle_heading)
    dialog.cycle_summary = QLabel()
    dialog.cycle_summary.setStyleSheet("background:#E7F0F4; padding:6px;")
    dialog.layout().insertWidget(dialog.layout().count() - 1, dialog.cycle_summary)
    dialog.file_groups = ("Collection: tc, uc, yc   /   Control: tt, rr, yt, ut" if board == "NI-DAQ"
                          else "Collection: time, input, output   /   Control: time, reference, measurement, action")
    dialog.cycle_summary.setText(dialog.file_groups)
    dialog.windowTitleChanged.connect(dialog.cycle_heading.setText)
    for page, title in ((dialog.tab_prbs, "01   PRBS collection"), (dialog.tab_ncbt, "02   NCbT estimation"),
                        (dialog.tab_control, "03   Closed-loop control")):
        dialog.tabs.setTabText(dialog.tabs.indexOf(page), title)
    dialog.tabs.tabBar().setStyleSheet("QTabBar::tab { padding: 8px 14px; font-weight:bold; }")
    dialog.button_start.setStyleSheet("QPushButton:enabled { background: #007574; color: white; padding: 7px; }")
    dialog.button_stop.setStyleSheet("QPushButton:enabled { background: #983720; color: white; }")


def finish_cycle(dialog, result, collection_key, control_key):
    """Report only recorded samples and successful writes, including partial runs."""
    from PySide6.QtWidgets import QMessageBox

    data = result.get("data", {})
    count = len(data.get(collection_key, ()))
    controlled = len(data.get(control_key, ()))
    destination = "Memory only"
    path = dialog.edit_path.text().strip()
    if dialog.check_save.isChecked() and path:
        try:
            dialog.save_data(path)
        except (OSError, ValueError) as exc:
            destination = "Save incomplete"
            QMessageBox.critical(dialog, "Save data", str(exc))
        else:
            destination = "Saved"
    dialog.cycle_summary.setText(f"Collection {count} samples   /   Control {controlled} samples   /   {destination}")
