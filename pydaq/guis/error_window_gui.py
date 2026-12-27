from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QPushButton

from ..uis.ui_Error_window import Ui_error_window_dialog


class Error_window(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.ui = Ui_error_window_dialog()
        self.ui.setupUi(self)
        from .presentation import style_dialog

        style_dialog(self)
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))
        self.ui.confirm.released.connect(self.close_dialog)

        self.ui.confirm.hide()
        self.setWindowTitle("PYDAQ")
        self.setMaximumSize(16777215, 16777215)
        self.resize(580, 260)
        heading = QLabel("PYDAQ   /   Check the experiment")
        heading.setStyleSheet("color:#16325F; font-size:18px; font-weight:bold; padding:10px;")
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setAccessibleName("Error details")
        self.details.setStyleSheet("background:#D0DFE9; border:none; padding:12px;")
        self.dismiss = QPushButton("Close")
        self.dismiss.setStyleSheet(
            "QPushButton { background:#007574; color:white; padding:8px; }"
            "QPushButton:hover { background:#008B8A; }"
            "QPushButton:pressed { background:#004B4A; padding:9px 7px 7px 9px; }"
        )
        self.dismiss.clicked.connect(self.close_dialog)
        self.layout().addWidget(heading, 1, 0)
        self.layout().addWidget(self.details, 2, 0)
        self.layout().addWidget(self.dismiss, 3, 0)

    def showEvent(self, event):
        self.details.setPlainText(self.ui.confirm.text())
        super().showEvent(event)

    def close_dialog(self):
        self.close()
