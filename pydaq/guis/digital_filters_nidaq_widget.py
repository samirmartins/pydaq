

from ..uis.ui_PYDAQ_Digital_filterss_NIDAQ_widget import Ui_Digitalfilters_NIDAQ_widget

from pydaq.utils.base import NIDAQ_AVAILABLE, TerminalConfiguration, nidaqmx, System
from PySide6.QtWidgets import QWidget


from .gui_helpers import GuiSignals
from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon

class Digital_Filters_NIDAQ_Widget(QWidget, Ui_Digitalfilters_NIDAQ_widget):
    dataEntered = Signal(dict)
    def __init__(self, *args):
        super(Digital_Filters_NIDAQ_Widget, self).__init__()
        self.setupUi(self)
        from .presentation import editor_layout, style_dialog
        style_dialog(self)
        self.setWindowIcon(QIcon(':/imgs/imgs/favicon.ico'))
        self.signals = GuiSignals()
        self.iir_widget.hide()
        self.fir_widget.show()
        self.bd_widget.hide()
        self.fc_widget.hide()
        self.cutoff2_label.hide()
        self.fc_widget_2.hide()        
        
        # Signals 
        self.type_filter.currentTextChanged.connect(self.check_filter)
        self.type_box.currentTextChanged.connect(self.bandstop_ui)
        self.typebox_iir.currentTextChanged.connect(self.bandstop_ui_iir)
        self.save_button.clicked.connect(self.send_data)
        self.designbox_iir.currentTextChanged.connect(self.design_iir)
        self.save_button.setText("Apply filter")
        editor_layout(self, "Get data   /   Digital filter", [self.save_button],
                      "CUTOFF FREQUENCIES\n\nUse hertz. Both limits must be below half the sampling rate. "
                      "For a band, enter the lower cutoff first.", 900, 710)
        
    # Function to send the variables to get data window
    def send_data(self):
        data = {
            "numtaps_fir": self.order_fir.text(),
            "Cutoff": self.cutoff_fir.text(),
            "design": self.design_box.currentText(),
            "fr": self.yes_fr.isChecked(),
            "type": self.type_box.currentText(),
            "numtaps_iir": self.order_iir.text(),
            "Cutoff_iir": self.cutoff_iir.text(),
            "design_iir": self.designbox_iir.currentText(),
            "type_iir": self.typebox_iir.currentText(),
            "filter": self.type_filter.currentText(),
            'rp': self.rp.text(),
            'rs': self.rs.text(),
            'Fc1': self.fc1_line.text(),
            'Fc2': self.fc2_line.text(),
            'Fc1_iir': self.fc1_line_iir.text(),
            'Fc2_iir': self.fc2_line_iir.text(),
        }
        
        self.dataEntered.emit(data)
        self.close()

    def check_filter(self, text):
        if text == 'FIR':
            self.fir_widget.show()
            self.iir_widget.hide()
            
        if text == 'IIR':
            self.iir_widget.show()
            self.fir_widget.hide()
            
    def bandstop_ui(self, text):
        if text == 'bandstop' or text == 'bandpass':
            self.bd_widget.show()
            self.fc_widget.show()
            self.cof_widget.hide()
            self.cutoff_widget.hide()
        else:
            self.cof_widget.show()
            self.cutoff_widget.show()
            self.bd_widget.hide()
            self.fc_widget.hide()
            
    def bandstop_ui_iir(self, text):
        if text == 'bandstop' or text == 'bandpass':
            self.cutoff2_label.show()
            self.fc_widget_2.show()
            self.cutoff1_label.hide()
            self.cutoff1_widget.hide()
        else:
            self.cutoff2_label.hide()
            self.fc_widget_2.hide()
            self.cutoff1_label.show()
            self.cutoff1_widget.show()
            
    
    def design_iir(self, text):
            if text == 'Chebyshev Type I':
                self.rs.setDisabled(True)
                self.rs.setStyleSheet("""
            QLineEdit:disabled {
                background-color: #404040;
                color: #555555;
                    }
                """)
            else:
                self.rs.setDisabled(False)
                self.rs.setStyleSheet("")

            if text == 'Chebyshev Type II':
                self.rp.setDisabled(True)
                self.rp.setStyleSheet("""
            QLineEdit:disabled {
                background-color: #404040;
                color: #555555;
                    }
                """)
            else:
                self.rp.setDisabled(False)
                self.rp.setStyleSheet("")
    

    
            

