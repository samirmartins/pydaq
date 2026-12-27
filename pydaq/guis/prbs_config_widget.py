from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog

from ..uis.ui_PRBS_Info_widget import Ui_PRBS_Info


class PRBSConfig_W(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.ui = Ui_PRBS_Info()
        self.ui.setupUi(self)
        from .presentation import editor_layout, style_dialog

        style_dialog(self)
        editor_layout(
            self,
            "System Identification   /   Excitation",
            [],
            "PRBS\n\nSet sequence length, initial state and bit duration.",
            760,
            425,
        )
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))

    def close_dialog(self):
        self.close()
