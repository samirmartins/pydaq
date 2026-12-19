

from ..uis.ui_PYDAQ_Digital_filterss_NIDAQ_widget import Ui_Digitalfilters_NIDAQ_widget

from PySide6.QtWidgets import QWidget


from types import SimpleNamespace
import numpy as np
from scipy.signal import freqz
from PySide6.QtWidgets import QComboBox, QLineEdit, QVBoxLayout
from .gui_helpers import FirOrderError, GuiSignals, apply_filter_config, design_filter
from .realtime_plot import RealtimePlotWidget
from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon

class Digital_Filters_NIDAQ_Widget(QWidget, Ui_Digitalfilters_NIDAQ_widget):
    dataEntered = Signal(dict)
    def __init__(self, *args):
        super(Digital_Filters_NIDAQ_Widget, self).__init__()
        self.setupUi(self)
        from .presentation import editor_layout, style_dialog
        style_dialog(self)
        for field in (self.cutoff_fir, self.cutoff_iir, self.fc1_line, self.fc2_line,
                      self.fc1_line_iir, self.fc2_line_iir, self.rp, self.rs):
            field.textChanged.connect(self._normalize_decimal)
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
        self.design_iir(self.designbox_iir.currentText())
        self.save_button.setText("Apply filter")
        editor_layout(self, "Data Acquisition   /   Digital filter", [self.save_button],
                      "CUTOFF FREQUENCIES\n\nUse hertz. Both limits must be below half the sampling rate. "
                      "For a band, enter the lower cutoff first.", 900, 710)
        
    def _normalize_decimal(self, text):
        if "," in text:
            field = self.sender()
            cursor = field.cursorPosition()
            field.setText(text.replace(",", "."))
            field.setCursorPosition(cursor)

    def enable_preview(self, period):
        self.period = period
        if hasattr(self, "response"):
            self.preview()
            return
        panel = QVBoxLayout()
        self.layout().removeWidget(self.context)
        self.context.setFixedWidth(350)
        panel.addWidget(self.context, 1)
        self.response = RealtimePlotWidget(parent=self)
        plot = self.response.add_panel("filter", ylabel="Gain")
        plot.getAxis("bottom").enableAutoSIPrefix(False)
        plot.getAxis("bottom").setStyle(showValues=False)
        phase_plot = self.response.add_panel("phase", ylabel="Phase (°)", xlabel="Frequency (Hz)",
                                             link_x_to="filter")
        phase_plot.getAxis("bottom").enableAutoSIPrefix(False)
        phase_plot.setDownsampling(auto=False)
        curve = self.response.add_curve("filter", "gain", label="Magnitude")
        curve.setData([], [], antialias=True)
        curve = self.response.add_curve("phase", "phase", label="Phase")
        curve.setData([], [], connect="finite", antialias=True)
        self.response.setFixedWidth(350)
        self.response.setMinimumHeight(300)
        panel.addWidget(self.response, 3)
        self.layout().addLayout(panel, 1, 1)
        for field in self.editor_scroll.findChildren(QLineEdit):
            field.textChanged.connect(self.preview)
        for combo in self.editor_scroll.findChildren(QComboBox):
            combo.currentTextChanged.connect(self.preview)
        self.preview()

    def preview(self):
        if self.period <= 0:
            self._clear_response()
            self.context.setText("Set a positive sample period to preview the filter.")
            return
        fs = 1 / self.period
        config = SimpleNamespace()
        try:
            apply_filter_config(config, self.settings())
            coeffs = design_filter(config, fs, preview=True)
            b, a = (coeffs, 1) if config.filter == "FIR" else coeffs
            frequency, response = freqz(b, a, worN=512, fs=fs)
        except (ValueError, OverflowError, FloatingPointError) as exc:
            self._clear_response()
            order_error = isinstance(exc, FirOrderError)
            self.save_button.setEnabled(not order_error)
            self.context.setText(str(exc) if order_error else f"Check settings below {fs / 2:g} Hz.\n\n{exc}")
            return
        self.save_button.setEnabled(True)
        magnitude = np.abs(response)
        phase = np.angle(response, deg=True)
        # Leave gaps at effectively zero gain and between wrapped phase segments.
        phase[~np.isfinite(magnitude) | (magnitude <= 1e-12)] = np.nan
        wraps = np.flatnonzero(np.abs(np.diff(phase)) > 180) + 1
        self.response.update_curve("gain", frequency, magnitude)
        self.response.update_curve("phase", np.insert(frequency, wraps, frequency[wraps]),
                                   np.insert(phase, wraps, np.nan))
        size = f"{len(b)} taps" if config.filter == "FIR" else config.design_iir
        self.context.setText(f"FILTER RESPONSE\n\n{config.filter}   /   {size}\n\nNyquist frequency   {fs / 2:g} Hz")

    def _clear_response(self):
        self.response.update_curve("gain", [], [])
        self.response.update_curve("phase", [], [])

    def settings(self):
        return {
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
        
    def load(self, settings):
        """Show the design last applied, so reopening the editor does not reset it."""
        for name, key in (("order_fir", "numtaps_fir"), ("cutoff_fir", "Cutoff"), ("order_iir", "numtaps_iir"),
                          ("cutoff_iir", "Cutoff_iir"), ("rp", "rp"), ("rs", "rs"), ("fc1_line", "Fc1"),
                          ("fc2_line", "Fc2"), ("fc1_line_iir", "Fc1_iir"), ("fc2_line_iir", "Fc2_iir")):
            getattr(self, name).setText(settings[key])
        for name, key in (("design_box", "design"), ("type_box", "type"), ("designbox_iir", "design_iir"),
                          ("typebox_iir", "type_iir"), ("type_filter", "filter")):
            getattr(self, name).setCurrentText(settings[key])
        (self.yes_fr if settings["fr"] else self.no_fr).setChecked(True)

    def send_data(self):
        self.dataEntered.emit(self.settings())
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
        self.rs.setDisabled(text in ('Chebyshev Type I', 'Butterworth'))
        self.rp.setDisabled(text in ('Chebyshev Type II', 'Butterworth'))
