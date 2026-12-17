from PySide6.QtWidgets import QDialog

from ..uis.ui_PyDAQ_get_model_sysconfig_Arduino_widget import Ui_Arduino_GetModel_W
from ..utils import *
from PySide6.QtGui import QIcon

class SysIdentConfig_W(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.ui = Ui_Arduino_GetModel_W()
        self.ui.setupUi(self)
        from .presentation import style_dialog
        style_dialog(self)
        self.setWindowIcon(QIcon(':/imgs/imgs/favicon.ico'))
    def close_dialog(self):
        self.close()
