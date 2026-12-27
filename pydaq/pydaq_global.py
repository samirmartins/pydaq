import sys
import webbrowser

from PySide6 import QtCore, QtWidgets
from PySide6.QtGui import QIcon

from pydaq.guis.benchmarking_widget import BenchmarkingNIWidget, BenchmarkingWidget
from pydaq.guis.firmware_arduino_widget import FirmwareUploadWidget
from pydaq.utils.base import NIDAQ_AVAILABLE, is_nidaq_available

from .guis.data_acquisition_arduino_widget import DataAcquisition_Arduino_Widget
from .guis.data_acquisition_nidaq_widget import DataAcquisition_NIDAQ_Widget
from .guis.data_driven_control_arduino_widget import Data_Driven_Control_Arduino_Widget
from .guis.data_driven_control_nidaq_widget import Data_Driven_Control_NIDAQ_Widget
from .guis.lqr_control_nidaq_widget import LQRControl_NIDAQ_Widget
from .guis.lrq_control_arduino_widget import LQRControl_Arduino_Widget
from .guis.open_loop_experiment_arduino_widget import OpenLoopExperiment_Arduino_Widget
from .guis.open_loop_experiment_nidaq_widget import OpenLoopExperiment_NIDAQ_Widget
from .guis.pid_control_arduino_widget import PID_Control_Arduino_Widget
from .guis.pid_control_nidaq_widget import PID_Control_NIDAQ_Widget
from .guis.signal_generation_arduino_widget import SignalGeneration_Arduino_Widget
from .guis.signal_generation_nidaq_widget import SignalGeneration_NIDAQ_Widget
from .guis.system_identification_arduino_widget import SystemIdentification_Arduino_Widget
from .guis.system_identification_nidaq_widget import SystemIdentification_NIDAQ_Widget
from .guis.workbench import Workbench
from .uis import resources_1_rc  # noqa: F401


class PYDAQ_Global_GUI(QtWidgets.QMainWindow):
    def __init__(self):
        super(PYDAQ_Global_GUI, self).__init__()
        self.setObjectName("PydaqGlobal")
        self.setWindowTitle("PYDAQ")
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))
        self.logo = QtWidgets.QPushButton(
            QIcon(":/imgs/imgs/logo.png"), "", self, objectName="logo"
        )

        # Preserve public form names without constructing the obsolete tab tree.
        forms = {
            "get_nidaq_placeholder": DataAcquisition_NIDAQ_Widget,
            "send_nidaq_placeholder": SignalGeneration_NIDAQ_Widget,
            "step_nidaq_placeholder": OpenLoopExperiment_NIDAQ_Widget,
            "getm_nidaq_placeholder": SystemIdentification_NIDAQ_Widget,
            "widget_4": PID_Control_NIDAQ_Widget,
            "data_driven_nidaq_placeholder": Data_Driven_Control_NIDAQ_Widget,
            "lqr_nidaq_placeholder": LQRControl_NIDAQ_Widget,
            "get_ino_placeholder": DataAcquisition_Arduino_Widget,
            "send_ino_placeholder": SignalGeneration_Arduino_Widget,
            "step_ino_placeholder": OpenLoopExperiment_Arduino_Widget,
            "getm_arduino_placeholder": SystemIdentification_Arduino_Widget,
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
        self.prbs_step = None

        self.get_ino_placeholder.signals.returned.connect(self.fetch_object)
        self.get_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.send_ino_placeholder.signals.returned.connect(self.fetch_object)
        self.send_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.step_ino_placeholder.signals.returned.connect(self.fetch_object)
        self.step_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.lqr_arduino_placeholder.signals.returned.connect(self.fetch_object)
        self.lqr_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.getm_arduino_placeholder.signals.returned.connect(self.fetch_object)
        self.getm_nidaq_placeholder.signals.returned.connect(self.fetch_object)
        self.widget_3.signals.returned.connect(self.fetch_object)
        self.widget_4.signals.returned.connect(self.fetch_object)
        self.data_driven_arduino_placeholder.signals.returned.connect(self.fetch_object)
        self.data_driven_nidaq_placeholder.signals.returned.connect(self.fetch_object)

        self.nidaq_warning_shown = False
        self.workbench = Workbench(self)

    def fetch_object(self, fetched_obj):
        from .open_loop_experiment import OpenLoopExperiment

        self.fetched_object = fetched_obj
        if isinstance(fetched_obj, OpenLoopExperiment):
            self.prbs_step = fetched_obj

    def open_pydaq_website(self):
        url = "https://pydaq.org/"
        webbrowser.open(url)

    def open_nidaq_drivers_website(self):
        url = "https://www.ni.com/en-us/support/downloads/drivers/download.ni-daqmx.html"
        webbrowser.open(url)

    def open_benchmarking_arduino(self):
        self.benchmarking = BenchmarkingWidget()
        combo = self.benchmarking.device_box
        combo.setCurrentIndex(combo.findData(self.workbench.form.device_combo.currentData()))
        self.benchmarking.firmware_setup.connect(self.workbench.bind_firmware)
        self.benchmarking.show()

    def open_firmware_upload_arduino(self):
        self.firmware_upload = FirmwareUploadWidget()
        self.workbench.bind_firmware(self.firmware_upload)
        self.firmware_upload.show()

    def open_benchmarking_nidaq(self):
        self.benchmarking = BenchmarkingNIWidget()
        self.benchmarking.show()

    def check_nidaq_drivers(self):
        """Warn once when NI-DAQ is selected without the drivers."""
        if (not NIDAQ_AVAILABLE or not is_nidaq_available()) and not self.nidaq_warning_shown:
            QtWidgets.QMessageBox.warning(
                self,
                "Missing NI-DAQmx Drivers",
                "PyDAQ could not find the National Instruments drivers (NI-DAQmx).\n\n"
                "Arduino and Simulation features will work perfectly, but NI-DAQ hardware execution will be blocked.\n"
                "Please install NI-MAX if you intend to use National Instruments hardware.",
            )
            self.nidaq_warning_shown = True

    def closeEvent(self, event):
        super().closeEvent(event)
        app = QtWidgets.QApplication.instance()
        if event.isAccepted() and getattr(app, "_pydaq_window", None) is self:
            app._pydaq_window = None


def PydaqGui(*, _window_ready=None):
    """Run standalone or let the existing Qt host dispatch window events."""
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    window = getattr(app, "_pydaq_window", None)
    if window is not None:
        window.raise_()
        window.activateWindow()
        return window

    # IPython's input hook can be between Qt iterations while a cell runs.
    get_ipython = getattr(sys.modules.get("IPython"), "get_ipython", None)
    shell = get_ipython() if get_ipython else None
    hosted = app.thread().loopLevel() > 0 or getattr(shell, "active_eventloop", None) in (
        "qt",
        "qt5",
        "qt6",
    )
    window = PYDAQ_Global_GUI()
    if hosted:
        window.setAttribute(QtCore.Qt.WA_QuitOnClose, False)
        window.setAttribute(QtCore.Qt.WA_DeleteOnClose)
    window.show()
    app._pydaq_window = window  # Keep the window alive even for a bare pydaq.gui() call.
    window.workbench.enable_firmware_precheck()
    if _window_ready is not None:
        _window_ready(window)
    if hosted:
        return window

    try:
        app.exec()
        return window.fetched_object
    except SystemExit:
        print("")
    finally:
        app._pydaq_window = None
