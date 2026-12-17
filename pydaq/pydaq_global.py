import sys

from PySide6 import QtWidgets
from PySide6.QtGui import QAction, QIcon
from .uis import resources_1_rc  # noqa: F401
from .guis.workbench import Workbench
from .guis.getdata_arduino_widget import GetData_Arduino_Widget
from .guis.getdata_nidaq_widget import GetData_NIDAQ_Widget
from .guis.getmodel_arduino_widget import GetModel_Arduino_Widget
from .guis.getmodel_nidaq_widget import GetModel_Nidaq_Widget
from .guis.lqr_control_nidaq_widget import LQRControl_NIDAQ_Widget
from .guis.lrq_control_arduino_widget import LQRControl_Arduino_Widget
from .guis.pid_control_arduino_widget import PID_Control_Arduino_Widget
from .guis.pid_control_nidaq_widget import PID_Control_NIDAQ_Widget
from .guis.data_driven_control_arduino_widget import Data_Driven_Control_Arduino_Widget
from .guis.data_driven_control_nidaq_widget import Data_Driven_Control_NIDAQ_Widget
from .guis.senddata_arduino_widget import SendData_Arduino_Widget
from .guis.senddata_nidaq_widget import SendData_NIDAQ_Widget
from .guis.stepresponse_arduino_widget import StepResponse_Arduino_Widget
from .guis.stepresponse_nidaq_widget import StepResponse_NIDAQ_Widget
from pydaq.guis.benchmarking_widget import BenchmarkingWidget 
from pydaq.guis.firmware_arduino_widget import FirmwareUploadWidget 
from pydaq.guis.benchmarking_widget import BenchmarkingNIWidget
import webbrowser
from pydaq.utils.base import NIDAQ_AVAILABLE, is_nidaq_available


class PYDAQ_Global_GUI(QtWidgets.QMainWindow):
    def __init__(self):
        super(PYDAQ_Global_GUI, self).__init__()
        self.setObjectName("PydaqGlobal")
        self.setWindowTitle("PYDAQ Global")
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))
        self.logo = QtWidgets.QPushButton(QIcon(":/imgs/imgs/logo.png"), "", self, objectName="logo")
        self.interface_radio = QtWidgets.QButtonGroup(self)
        self.radioButton = QtWidgets.QRadioButton(self, objectName="radioButton")
        self.radioButton_2 = QtWidgets.QRadioButton(self, objectName="radioButton_2")
        for button in (self.radioButton, self.radioButton_2):
            self.interface_radio.addButton(button)
            button.hide()
        self.radioButton.setChecked(True)
        for name in ("actionArduino_3", "actionArduino_1", "actionNIDAQ_1",
                     "actionNIDAQ_3", "actionDocumentation"):
            setattr(self, name, QAction(self, objectName=name))

        # Preserve public form names without constructing the obsolete tab tree.
        forms = {
            "get_nidaq_placeholder": GetData_NIDAQ_Widget,
            "send_nidaq_placeholder": SendData_NIDAQ_Widget,
            "step_nidaq_placeholder": StepResponse_NIDAQ_Widget,
            "getm_nidaq_placeholder": GetModel_Nidaq_Widget,
            "widget_4": PID_Control_NIDAQ_Widget,
            "data_driven_nidaq_placeholder": Data_Driven_Control_NIDAQ_Widget,
            "lqr_nidaq_placeholder": LQRControl_NIDAQ_Widget,
            "get_ino_placeholder": GetData_Arduino_Widget,
            "send_ino_placeholder": SendData_Arduino_Widget,
            "step_ino_placeholder": StepResponse_Arduino_Widget,
            "getm_arduino_placeholder": GetModel_Arduino_Widget,
            "widget_3": PID_Control_Arduino_Widget,
            "data_driven_arduino_placeholder": Data_Driven_Control_Arduino_Widget,
            "lqr_arduino_placeholder": LQRControl_Arduino_Widget,
        }
        for name, factory in forms.items():
            form = factory(self)
            form.setObjectName(name)
            form.hide()
            setattr(self, name, form)

        self.logo.released.connect(self.open_pydaq_website)

        # Connecting Signals to access data
        self.fetched_object = None

        self.get_ino_placeholder.signals.returned.connect(self.fetch_object)
        self.get_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.send_ino_placeholder.signals.returned.connect(self.fetch_object)
        self.send_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.step_ino_placeholder.signals.returned.connect(self.fetch_object)
        self.step_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.lqr_arduino_placeholder.signals.returned.connect(self.fetch_object)
        self.lqr_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.actionArduino_3.triggered.connect(self.open_firmware_upload_arduino)
        self.actionArduino_1.triggered.connect(self.open_benchmarking_arduino)
        self.actionNIDAQ_1.triggered.connect(self.open_benchmarking_nidaq)
        self.actionNIDAQ_3.triggered.connect(self.open_nidaq_drivers_website)
        self.actionDocumentation.triggered.connect(self.open_pydaq_website)

        # NIDAQ WARNING CONTROL
        self.nidaq_warning_shown = False
        self.radioButton_2.toggled.connect(self._check_nidaq_on_click)
        self.workbench = Workbench(self)

    def fetch_object(self, fetched_obj):
        self.fetched_object = fetched_obj

    def open_pydaq_website(self):
        url = "https://pydaq.org/"
        webbrowser.open(url)

    def open_nidaq_drivers_website(self):
        url = "https://www.ni.com/en-us/support/downloads/drivers/download.ni-daqmx.html"
        webbrowser.open(url)

    def open_benchmarking_arduino(self):
        self.benchmarking = BenchmarkingWidget()
        self.benchmarking.show()

    def open_firmware_upload_arduino(self):
        self.firmware_upload = FirmwareUploadWidget()
        self.workbench.bind_firmware(self.firmware_upload)
        self.firmware_upload.show()

    def open_benchmarking_nidaq(self):
        self.benchmarking = BenchmarkingNIWidget()
        self.benchmarking.show()

    def _check_nidaq_on_click(self, checked):
        """The warning is triggered only if the user attempts to access the NIDAQ tab without the drivers."""
        if checked and (not NIDAQ_AVAILABLE or not is_nidaq_available()) and not self.nidaq_warning_shown:
            QtWidgets.QMessageBox.warning(
                self,
                "Missing NI-DAQmx Drivers",
                "PyDAQ could not find the National Instruments drivers (NI-DAQmx).\n\n"
                "Arduino and Simulation features will work perfectly, but NI-DAQ hardware execution will be blocked.\n"
                "Please install NI-MAX if you intend to use National Instruments hardware."
            )
            # Marca como verdadeiro para não avisar de novo caso ele fique clicando nos botões
            self.nidaq_warning_shown = True


def PydaqGui():
    if not QtWidgets.QApplication.instance():
        app = QtWidgets.QApplication(sys.argv)
    else:
        app = QtWidgets.QApplication.instance()
    window = PYDAQ_Global_GUI()
    window.show()
    app._pydaq_gui_active = True

    try:
        app.exec()
        return window.fetched_object
    except SystemExit:
        print("")
    finally:
        app._pydaq_gui_active = False