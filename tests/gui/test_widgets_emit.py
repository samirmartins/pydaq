"""Each tab turns its form into a core object and runs it on the simulated hardware."""

import numpy as np
import pytest
from fakes import Plant, constant, first_order

from pydaq import system_identification
from pydaq.guis import (
    data_acquisition_arduino_widget,
    data_acquisition_nidaq_widget,
    open_loop_experiment_arduino_widget,
    open_loop_experiment_nidaq_widget,
    signal_generation_arduino_widget,
    signal_generation_nidaq_widget,
    system_identification_arduino_widget,
    system_identification_nidaq_widget,
)

DATA_ACQUISITION = {
    "arduino": data_acquisition_arduino_widget.DataAcquisition_Arduino_Widget,
    "nidaq": data_acquisition_nidaq_widget.DataAcquisition_NIDAQ_Widget,
}
SIGNAL_GENERATION = {
    "arduino": signal_generation_arduino_widget.SignalGeneration_Arduino_Widget,
    "nidaq": signal_generation_nidaq_widget.SignalGeneration_NIDAQ_Widget,
}
STEP = {
    "arduino": open_loop_experiment_arduino_widget.OpenLoopExperiment_Arduino_Widget,
    "nidaq": open_loop_experiment_nidaq_widget.OpenLoopExperiment_NIDAQ_Widget,
}
SYSTEM_IDENTIFICATION = {
    "arduino": system_identification_arduino_widget.SystemIdentification_Arduino_Widget,
    "nidaq": system_identification_nidaq_widget.SystemIdentification_NIDAQ_Widget,
}


@pytest.fixture
def make(qtbot, arduino, nidaq, clock, tmp_path):
    def build(table, board, ts=0.1, duration=1):
        widget = table[board]()
        qtbot.addWidget(widget)
        widget.path_line_edit.setText(
            str(tmp_path / ("data.dat" if table is SIGNAL_GENERATION else ""))
        )
        widget.Ts_in.setValue(ts)
        if hasattr(widget, "sesh_dur_in"):
            widget.sesh_dur_in.setValue(duration)
        widget.received = []
        if hasattr(widget, "signals"):
            widget.signals.returned.connect(widget.received.append)
        return widget

    return build


def start_button(widget):
    for name in (
        "start_data_acquisition",
        "start_signal_generation",
        "start_open_loop_experiment",
        "start_system_identification",
    ):
        if hasattr(widget, name):
            return getattr(widget, name)


def click(widget):
    start_button(widget).released.emit()


def check_only(actions, *indexes):
    for i in indexes:
        actions[i].setChecked(True)
    for i, action in enumerate(actions):
        if i not in indexes:
            action.setChecked(False)


def nothing_ran(arduino, nidaq):
    return not nidaq.tasks and not any(":" in m for m in arduino.sent)


# --- Get data ----------------------------------------------------------------


@pytest.mark.parametrize("plot", ["no_radio", "yes_rt_plot_radio", "yes_ate_plot_radio"])
@pytest.mark.parametrize("board", DATA_ACQUISITION)
def test_data_acquisition(make, arduino, nidaq, load, errors, board, plot):
    arduino.plant = nidaq.plant = constant(ch0=2.5, ch1=1.0)
    widget = make(DATA_ACQUISITION, board)
    if plot != "no_radio":
        getattr(widget, plot).setChecked(True)
    check_only(widget.channel_actions, 0, 1)
    click(widget)
    assert not errors
    data = widget.received[0]
    assert data.channels == (["A0", "A1"] if board == "arduino" else ["ai0", "ai1"])
    assert load("data.dat").shape == (11, 2)


def test_arduino_acquisition_reports_worker_period_rejection(make, errors, monkeypatch):
    from pydaq.data_acquisition import DataAcquisition

    def reject(*args, **kwargs):
        raise ValueError("The requested sample period does not fit the ADC slots")

    monkeypatch.setattr(DataAcquisition, "_acquisition_worker_arduino", reject)
    widget = make(DATA_ACQUISITION, "arduino", ts=0.001)
    widget.yes_rt_plot_radio.setChecked(True)
    with pytest.warns(UserWarning, match="does not fit the ADC slots"):
        click(widget)
    assert "does not fit the ADC slots" in errors[0] and not widget.received
    from pydaq.guis.realtime_plot import get_open_plot_windows

    assert not get_open_plot_windows()


# --- Send data ---------------------------------------------------------------


@pytest.mark.parametrize("plot", ["yes_rt_plot_radio", "yes_ate_plot_radio"])
def test_signal_generation_arduino(make, arduino, errors, tmp_path, plot):
    np.savetxt(tmp_path / "data.dat", [0, 5, 0])
    widget = make(SIGNAL_GENERATION, "arduino")
    check_only(widget.channel_actions, 7)  # D9 (list starts at D2)
    getattr(widget, plot).setChecked(True)
    click(widget)
    assert not errors and widget.received[0].channels == ["D9"]
    times = widget.received[0].saved_time_file
    assert (
        times is not None
        and times.parent.parent == tmp_path
        and times.parent.name.startswith("signal_generation_")
    )
    assert (times.parent / "timing.json").is_file()
    np.testing.assert_array_equal(np.loadtxt(times), widget.received[0].time_var["D9"])
    assert [m for m in arduino.sent if ":" in m] == ["9:0", "9:255", "9:0", "9:0"]


@pytest.mark.parametrize("plot", ["no_plot_radio", "yes_rt_plot_radio", "yes_ate_plot_radio"])
def test_signal_generation_nidaq(make, nidaq, errors, tmp_path, plot):
    np.savetxt(tmp_path / "data.dat", [[1, 2], [3, 4]])
    widget = make(SIGNAL_GENERATION, "nidaq")
    getattr(widget, plot).setChecked(True)
    check_only(widget.channel_actions, 0, 1)
    click(widget)
    waveform, final = nidaq.written  # one row per channel, then the safe value
    assert not errors and np.array_equal(waveform, [[1, 3], [2, 4]]) and list(final) == [0, 0]


@pytest.mark.parametrize("board", SIGNAL_GENERATION)
def test_signal_generation_dimension_mismatch(make, arduino, nidaq, errors, tmp_path, board):
    np.savetxt(tmp_path / "data.dat", [[1, 2], [3, 4]])
    widget = make(SIGNAL_GENERATION, board)
    with pytest.warns(UserWarning, match="Dimension mismatch"):
        click(widget)
    assert "Dimension mismatch" in errors[0] and nothing_ran(arduino, nidaq)


def test_signal_generation_out_of_range(make, arduino, nidaq, errors, tmp_path):
    np.savetxt(tmp_path / "data.dat", [99, 0])
    widget = make(SIGNAL_GENERATION, "nidaq")
    with pytest.warns(UserWarning, match="out of range"):
        click(widget)
    assert errors and nothing_ran(arduino, nidaq)


# --- Step response -----------------------------------------------------------


@pytest.mark.parametrize("plot", ["yes_rt_plot_radio", "yes_ate_plot_radio"])
@pytest.mark.parametrize("board", STEP)
def test_open_loop_experiment(make, arduino, nidaq, errors, board, plot):
    widget = make(STEP, board, duration=3)
    pin = 2 if board == "arduino" else 0  # the first output of each list is selected by default
    arduino.plant = nidaq.plant = first_order(a=0.7, pin=pin, ch=0)
    widget.step_on_s_in.setValue(1)
    getattr(widget, plot).setChecked(True)
    click(widget)
    result = widget.received[0]
    assert not errors and result.calculate_pid is False
    assert result.output[result.channels[0]][-1] == pytest.approx(5, abs=0.1)


@pytest.mark.parametrize("board", STEP)
def test_open_loop_experiment_with_tuning(make, arduino, nidaq, errors, board):
    pin = 2 if board == "arduino" else 0
    arduino.plant = nidaq.plant = Plant(A=0.9, B=0.1, inputs=(pin,), delay=6)
    widget = make(STEP, board, ts=0.05, duration=5)
    widget.step_on_s_in.setValue(1)
    widget.pid_radio_group.button(-2).click()
    widget.PID_comboBox.setCurrentIndex(2)
    click(widget)
    result = widget.received[0]
    assert not errors and result.sintony_type == 2
    assert all(g > 0 for g in result.pid_parameters[result.channels[0]])


@pytest.mark.parametrize("board", STEP)
def test_open_loop_experiment_tuning_needs_siso(make, arduino, nidaq, errors, board):
    widget = make(STEP, board)
    widget.pid_radio_group.button(-2).click()
    check_only(widget.ai_actions, 0, 1)
    with pytest.warns(UserWarning, match="SISO"):
        click(widget)
    assert "Dimension mismatch" in errors[0] and nothing_ran(arduino, nidaq)


# --- Identification ----------------------------------------------------------


@pytest.fixture
def captured_model(monkeypatch):
    """Replace the experiment by a recorder: the loop itself is tested in tests/sim."""
    seen = []
    for name in ("system_identification_arduino", "system_identification_nidaq"):
        monkeypatch.setattr(
            system_identification.SystemIdentification, name, lambda self: seen.append(self)
        )
    return seen


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_identification_form(make, captured_model, errors, board):
    widget = make(SYSTEM_IDENTIFICATION, board, duration=7)
    widget.save_time_in.setValue(2)
    widget.signal_bits, widget.signal_seed, widget.degree = 8, 55, 1
    widget.out_lag, widget.inp_lag, widget.num_info_val, widget.perc_value = 4, 5, 9, 25
    widget.yes_ate_plot_radio.setChecked(True)
    click(widget)
    model = captured_model[0]
    assert not errors
    assert (model.ts, model.session_duration, model.start_save_time) == (0.1, 7, 2)
    assert (model.prbs_bits, model.prbs_seed, model.degree, model.plot_mode) == (8, 55, 1, "end")
    assert (model.out_lag, model.inp_lag, model.num_info_val, model.perc_value) == (4, 5, 9, 25)
    assert widget.received == [model]


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_identification_failure_is_reported(make, errors, board):
    widget = make(SYSTEM_IDENTIFICATION, board, duration=0.5)
    widget.automatic_prbs = False
    with pytest.warns(UserWarning, match="could not be identified"):
        click(widget)  # too short for the default lags
    assert "not enough samples" in errors[0] and widget.received == []


def test_arduino_identification_shows_a_rejected_period(make, errors, qtbot, monkeypatch):
    def reject(model):
        raise ValueError("[PYDAQ] ts is too short. Use at least 3 ms.")

    monkeypatch.setattr(
        system_identification.SystemIdentification, "system_identification_arduino", reject
    )
    widget = make(SYSTEM_IDENTIFICATION, "arduino", ts=0.001)
    with qtbot.capture_exceptions() as raised:
        click(widget)
    assert not raised and widget.received == []
    assert "Use at least 3 ms" in errors[0]


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_signal_settings_dialog(make, monkeypatch, board):
    widget = make(SYSTEM_IDENTIFICATION, board)

    def fill(dialog):
        dialog.ui.prbs_bits_in.setValue(9)
        dialog.ui.prbs_seed_in.setText("111")  # the mask only takes 0 and 1
        dialog.ui.prbs_tb_var_in.setValue(3)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(system_identification_arduino_widget.PRBSConfig_W, "exec", fill)
    widget.config_signal_button.released.emit()
    assert (widget.signal_bits, widget.signal_seed, widget.signal_var_tb) == (9, 111, 3)


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_emptied_seed_keeps_the_previous_one(make, monkeypatch, qtbot, board):
    widget = make(SYSTEM_IDENTIFICATION, board)

    def clear_seed(dialog):
        dialog.ui.prbs_seed_in.clear()
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(system_identification_arduino_widget.PRBSConfig_W, "exec", clear_seed)
    with qtbot.capture_exceptions() as raised:
        widget.config_signal_button.released.emit()
    assert not raised and widget.signal_seed == 100


def fill_sysident(dialog):
    choices = [dialog.ui.esti_sysid_in.itemText(i) for i in range(dialog.ui.esti_sysid_in.count())]
    assert "RidgeRegression" in choices and not {"np", "Np", "warnings", "Warnings"} & set(choices)
    # Opens on the default, and keeps the previous choice when opened again (B52)
    assert dialog.ui.esti_sysid_in.currentText() in ("LeastSquares", "RidgeRegression")
    dialog.ui.esti_sysid_in.setCurrentText("RidgeRegression")
    dialog.ui.degree_sysid_in.setValue(1)
    dialog.ui.out_lag_sysid_in.setValue(2)
    dialog.ui.inp_lag_sysid_in.setValue(4)
    dialog.ui.true_ext_lsq.setChecked(True)


def open_sysident(widget, monkeypatch):
    monkeypatch.setattr(
        system_identification_arduino_widget.SysIdentConfig_W, "exec", fill_sysident
    )
    widget.open_sysident_config()
    widget.open_sysident_config()  # reopening keeps the previous choices
    assert widget.estimator == "RidgeRegression"
    return widget.degree, widget.out_lag, widget.inp_lag, widget.ext_lsq


def test_system_settings_dialog_arduino(make, monkeypatch):
    assert open_sysident(make(SYSTEM_IDENTIFICATION, "arduino"), monkeypatch) == (1, 2, 4, True)


def test_system_settings_dialog_nidaq(make, monkeypatch):
    assert open_sysident(make(SYSTEM_IDENTIFICATION, "nidaq"), monkeypatch) == (1, 2, 4, True)


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_advanced_identification_settings_reach_the_experiment(
    make, monkeypatch, captured_model, errors, board
):
    widget = make(SYSTEM_IDENTIFICATION, board, duration=7)

    def edit(dialog):
        assert dialog.method.currentData() == "frols"
        assert dialog.criterion.currentData() == "aic"
        assert dialog.basis.currentData() == "polynomial"
        dialog.advanced.setChecked(True)
        dialog.criterion.setCurrentIndex(dialog.criterion.findData("bic"))
        dialog.ui.esti_sysid_in.setCurrentText("RidgeRegression")
        dialog.estimator_fields["alpha"].setText("0.03")
        dialog.ui.true_ext_lsq.setChecked(True)
        dialog.method.setCurrentIndex(dialog.method.findData("aols"))
        dialog.aols_threshold.setText("1e-5")
        assert dialog.frols_controls.isHidden()
        assert not dialog.ui.true_ext_lsq.isEnabled() and not dialog.ui.true_ext_lsq.isChecked()
        assert "AOLS" in dialog.els_reason.text()
        dialog.method.setCurrentIndex(dialog.method.findData("frols"))
        assert dialog.criterion.currentData() == "bic"
        dialog.basis.setCurrentIndex(dialog.basis.findData("fourier"))
        dialog.fourier_harmonics.setValue(2)
        dialog.apply.click()
        return dialog.result()

    monkeypatch.setattr(system_identification_arduino_widget.SysIdentConfig_W, "exec", edit)
    widget.open_sysident_config()
    click(widget)
    assert not errors and len(captured_model) == 1
    experiment = captured_model[0]
    assert experiment.selection_method == "frols" and experiment.information_criterion == "bic"
    assert experiment.basis == "fourier" and experiment.fourier_harmonics == 2
    assert experiment.estimator == "RidgeRegression" and experiment.estimator_options == {
        "alpha": 0.03
    }
    assert experiment.aols_threshold == 1e-5
    assert not experiment.ext_lsq


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_cancel_does_not_apply_the_linear_model_preset(make, monkeypatch, board):
    widget = make(SYSTEM_IDENTIFICATION, board)

    def change(dialog):
        dialog.family.setCurrentIndex(dialog.family.findData("linear"))
        assert dialog.ui.degree_sysid_in.value() == 1
        dialog.cancel_button.click()
        return dialog.result()

    monkeypatch.setattr(system_identification_arduino_widget.SysIdentConfig_W, "exec", change)
    widget.open_sysident_config()
    assert widget.degree == 2


# --- Errors and helpers shared by the four tabs ------------------------------

TABS = [
    (t, b)
    for t in (DATA_ACQUISITION, SIGNAL_GENERATION, STEP, SYSTEM_IDENTIFICATION)
    for b in ("arduino", "nidaq")
]
TAB_IDS = [t[b].__name__ for t, b in TABS]
ARDUINO_TABS = [t for t, b in TABS if b == "arduino"]
NIDAQ_TABS = [t for t, b in TABS if b == "nidaq"]
FOUR_IDS = [
    "data_acquisition",
    "signal_generation",
    "open_loop_experiment",
    "system_identification",
]


@pytest.mark.parametrize("table", ARDUINO_TABS, ids=FOUR_IDS)
@pytest.mark.parametrize("problem", ["no port", "wrong firmware", "busy port"])
def test_arduino_problem_is_reported(
    make, arduino, nidaq, errors, tmp_path, captured_model, table, problem
):
    np.savetxt(tmp_path / "data.dat", [1, 0])
    widget = make(table, "arduino")
    if problem == "no port":
        widget.device_combo.clear()
    arduino.frame = b"hello\n" if problem == "wrong firmware" else None
    arduino.fail_open = problem == "busy port"
    with pytest.warns(UserWarning):
        click(widget)
    expected = "Missing configuration" if problem == "no port" else "Firmware not detected"
    assert expected in errors[0] and nothing_ran(arduino, nidaq) and not captured_model
    if problem == "no port":
        assert "No valid COM port selected" in errors[0]


@pytest.mark.parametrize("table, board", TABS, ids=TAB_IDS)
def test_missing_path_is_reported(make, arduino, nidaq, errors, captured_model, table, board):
    widget = make(table, board)
    widget.path_line_edit.setText("")
    with pytest.warns(UserWarning, match="Empty"):
        click(widget)
    assert "Missing configuration" in errors[0] and nothing_ran(arduino, nidaq)
    assert "Details: Missing configuration: Empty" in errors[0]


@pytest.mark.parametrize(
    "table", [DATA_ACQUISITION, SIGNAL_GENERATION, STEP, SYSTEM_IDENTIFICATION], ids=FOUR_IDS
)
def test_missing_driver_is_reported(make, no_driver, qtbot, arduino, nidaq, errors, table):
    widget = make(table, "nidaq")
    with qtbot.capture_exceptions() as raised:
        click(widget)
    assert not raised and "NI-DAQmx" in errors[0] and nothing_ran(arduino, nidaq)


@pytest.mark.parametrize("table, board", TABS, ids=TAB_IDS)
def test_browse_and_realtime_hint(make, tmp_path, monkeypatch, table, board):
    widget = make(table, board)
    widget.path_folder_browse.released.emit()  # the dialog is closed or returns tmp_path
    assert widget.path_line_edit.text() != ""
    widget.show()
    widget.yes_rt_plot_radio.setChecked(True)
    assert widget.label_warning.isVisibleTo(widget)
    widget.yes_ate_plot_radio.setChecked(True)
    assert not widget.label_warning.isVisibleTo(widget)


@pytest.mark.parametrize("table", ARDUINO_TABS, ids=FOUR_IDS)
def test_reload_keeps_the_selected_port(make, table):
    widget = make(table, "arduino")
    widget.reload_devices.released.emit()
    assert widget.device_combo.currentText() == "Fake Arduino (COM1)"


@pytest.mark.parametrize("table", NIDAQ_TABS, ids=FOUR_IDS)
def test_device_change_updates_channels(make, nidaq, table):
    nidaq.devices.append(type(nidaq.devices[0])("Dev2"))
    nidaq.devices[1].product_type = "USB-OTHER"
    widget = make(table, "nidaq")
    widget.reload_devices.released.emit()
    widget.device_combo.setCurrentIndex(1)
    combos = [
        getattr(widget, n) for n in ("channel_combo", "ai_channel_combo") if hasattr(widget, n)
    ]
    assert combos[0].currentText().startswith("Dev2/")


def test_channel_selection_never_becomes_empty(make):
    widget = make(DATA_ACQUISITION, "arduino")
    widget.channel_actions[0].setChecked(False)
    assert widget.get_selected_channels() == ["A0"]
    assert widget.channel_combo.lineEdit().text() == "A0"


@pytest.mark.parametrize("table", ARDUINO_TABS, ids=FOUR_IDS)
def test_arduino_widgets_use_port_device(
    make, monkeypatch, arduino, clock, tmp_path, equal_boards, table
):
    """Arduino widgets must open the device of the selected item, not port.name (B43)."""
    np.savetxt(tmp_path / "data.dat", [0, 5, 0])
    if table is SYSTEM_IDENTIFICATION:
        monkeypatch.setattr(
            system_identification.SystemIdentification,
            "system_identification_arduino",
            lambda self: None,
        )
    widget = make(table, "arduino")
    widget.device_combo.setCurrentIndex(1)
    equal_boards.insert(0, equal_boards[0])  # another board plugged in after the scan
    click(widget)
    assert arduino.port == "/dev/ttyACM2"
    widget.reload_devices.released.emit()
    assert widget.device_combo.currentData() == "/dev/ttyACM2"


@pytest.mark.parametrize("table", NIDAQ_TABS, ids=FOUR_IDS)
def test_reload_nidaq_devices_refreshes_channels(make, nidaq, table):
    """Reloading NI-DAQ devices must refresh channel selectors without requiring a manual index change (B48)."""
    device_cls = type(nidaq.devices[0])
    nidaq.devices.clear()
    widget = make(table, "nidaq")
    nidaq.devices.append(device_cls("Dev1"))
    widget.reload_devices.released.emit()
    combos = [
        getattr(widget, n) for n in ("channel_combo", "ai_channel_combo") if hasattr(widget, n)
    ]
    assert combos[0].currentText().startswith("Dev1/")


def test_data_acquisition_nidaq_get_selected_channels_empty_when_no_channels(make, nidaq):
    """DataAcquisition_NIDAQ_Widget.get_selected_channels must return [] instead of IndexError when no AI channels exist (B80)."""
    nidaq.devices.clear()
    widget = make(DATA_ACQUISITION, "nidaq")
    assert widget.get_selected_channels() == []


def test_arduino_widgets_exclude_uart_pins_d0_and_d1(qtbot, arduino):
    """Arduino output widgets must not offer UART RX/TX pins D0 and D1 (B40)."""
    from pydaq.guis.open_loop_experiment_arduino_widget import OpenLoopExperiment_Arduino_Widget
    from pydaq.guis.signal_generation_arduino_widget import SignalGeneration_Arduino_Widget
    from pydaq.guis.system_identification_arduino_widget import SystemIdentification_Arduino_Widget

    for cls, attr in (
        (SignalGeneration_Arduino_Widget, "available_channels"),
        (OpenLoopExperiment_Arduino_Widget, "available_ao_channels"),
        (SystemIdentification_Arduino_Widget, "available_ao_channels"),
    ):
        w = cls()
        qtbot.addWidget(w)
        pins = getattr(w, attr)
        assert "D0" not in pins and "D1" not in pins and "D2" in pins and "D13" in pins


def test_arduino_controllers_offer_only_pwm_outputs(qtbot, arduino):
    """PWM-capable widgets list only board PWM pins and pre-select the first available one."""
    from pydaq.guis.data_driven_control_arduino_widget import Data_Driven_Control_Arduino_Widget
    from pydaq.guis.gui_helpers import apply_arduino_board_pins
    from pydaq.guis.lqr_control_arduino_widget import LQRControl_Arduino_Widget
    from pydaq.guis.pid_control_arduino_widget import PID_Control_Arduino_Widget
    from pydaq.guis.system_identification_arduino_widget import SystemIdentification_Arduino_Widget

    pwm = [f"D{i}" for i in (*range(2, 14), 44, 45, 46)]
    for cls in (
        SystemIdentification_Arduino_Widget,
        PID_Control_Arduino_Widget,
        LQRControl_Arduino_Widget,
        Data_Driven_Control_Arduino_Widget,
    ):
        w = cls()
        qtbot.addWidget(w)
        offered = [a.text() for a in getattr(w, "ao_actions", [])] or [
            w.ao_channel_combo.itemText(i) for i in range(w.ao_channel_combo.count())
        ]
        assert w.available_ao_channels == offered == pwm
        assert w.ao_channel_combo.currentText() == "D3"

        for board, expected_first in (
            ("UNO", "D3"),
            ("NANO", "D3"),
            ("LEONARDO", "D3"),
            ("MEGA2560", "D2"),
            ("MEGA1280", "D2"),
        ):
            w_board = cls()
            qtbot.addWidget(w_board)
            apply_arduino_board_pins(w_board, board)
            assert w_board.available_ao_channels[0] == expected_first
            if board.startswith("MEGA"):
                # Before board detection the safe default D3 is active; MEGA keeps D3 if already valid,
                # while boards without D2 (UNO/NANO/LEONARDO) select their first PWM pin D3.
                assert w_board.ao_channel_combo.currentText() in ("D2", "D3")
            else:
                assert w_board.ao_channel_combo.currentText() == expected_first


def test_nidaq_identification_uses_the_prbs_voltage_range(make, captured_model, errors):
    widget = make(SYSTEM_IDENTIFICATION, "nidaq", duration=7)
    widget.prbs_low, widget.prbs_high = -1.0, 2.5
    click(widget)
    assert not errors and (captured_model[0].ao_min, captured_model[0].ao_max) == (-1.0, 2.5)


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_live_identification_receives_board_settings_and_reports_a_failed_start(
    make, board, errors, captured_model, monkeypatch
):
    from PySide6.QtWidgets import QComboBox

    from pydaq.guis import live_identification

    widget = make(SYSTEM_IDENTIFICATION, board, ts=0.04, duration=20)
    widget.identification_mode = QComboBox(widget)
    widget.identification_mode.addItem("Live", "live")
    widget.yes_rt_plot_radio.setChecked(True)
    widget.degree = 1
    attempts = []

    def start(experiment, selected, settings, parent):
        attempts.append((selected, experiment.ts, experiment.plot_mode, settings["degree"]))
        raise OSError("connection lost")

    monkeypatch.setattr(live_identification, "run_live_identification", start)
    click(widget)
    assert attempts == [(board, 0.04, "realtime", 1)]
    assert "connection lost" in errors[-1]
    assert not widget.received and not captured_model


@pytest.mark.parametrize("board", SYSTEM_IDENTIFICATION)
def test_identification_requires_both_channels_before_connecting(
    make, board, errors, captured_model, arduino, nidaq
):
    widget = make(SYSTEM_IDENTIFICATION, board)
    widget.ai_channel_combo.clear()
    with pytest.warns(UserWarning, match="Dimension mismatch"):
        click(widget)
    assert "Dimension mismatch" in errors[-1] and nothing_ran(arduino, nidaq)
    assert not widget.received and not captured_model


@pytest.mark.parametrize("driver_loaded", [True, False])
def test_ni_disappearing_device_clears_outputs_and_blocks_generation(
    make, monkeypatch, errors, arduino, nidaq, driver_loaded
):
    send = make(SIGNAL_GENERATION, "nidaq")
    model = make(SYSTEM_IDENTIFICATION, "nidaq")
    assert send.get_selected_channels() and model.ao_channel_combo.currentText()
    if not driver_loaded:

        def missing_driver(*args):
            raise OSError("NI driver unavailable")

        monkeypatch.setattr("pydaq.guis.gui_helpers.ni_inputs_accepting", missing_driver)
    for module, form in [
        (signal_generation_nidaq_widget, send),
        (system_identification_nidaq_widget, model),
    ]:
        if driver_loaded:
            form.device_combo.clear()
        else:
            monkeypatch.setattr(module, "NIDAQ_AVAILABLE", False)
        form.update_channels()
    assert "No analog output" in send.channel_combo.currentText()
    assert not model.ao_channel_combo.count() and not model.ai_channel_combo.count()
    with pytest.warns(UserWarning, match="device and channel"):
        click(send)
    assert errors and nothing_ran(arduino, nidaq)


def test_static_sweep_rejects_incomplete_configurations_without_changing_setup(
    make, monkeypatch, errors, arduino, nidaq
):
    from PySide6.QtWidgets import QComboBox

    from pydaq.guis import multiobjective_identification as pareto

    setup = pareto.ParetoSetup()
    form = make(SYSTEM_IDENTIFICATION, "arduino")
    form.adc_profile = QComboBox(form)
    form.adc_profile.addItem("Precision", "precision")
    form.pareto_setup = setup
    form.yes_save_radio.setChecked(True)
    form.path_line_edit.clear()
    pareto.run_workbench_static_sweep(form)
    assert "save folder" in errors[-1]
    form.device_combo.clear()
    pareto.run_workbench_static_sweep(form)
    assert "Arduino port" in errors[-1]
    form.ai_channel_combo.clear()
    pareto.run_workbench_static_sweep(form)
    assert "input and an output" in errors[-1]
    assert form.pareto_setup is setup

    def fail(experiment, board, settings, *, standalone):
        assert board == "nidaq" and standalone and settings is setup
        experiment.identification_error = "Static clock failed"

    ni = make(SYSTEM_IDENTIFICATION, "nidaq")
    ni.pareto_setup = setup
    monkeypatch.setattr(pareto, "measure_static_curve", fail)
    pareto.run_workbench_static_sweep(ni)
    assert "Static clock failed" in errors[-1]
    monkeypatch.setattr(
        system_identification.SystemIdentification, "_check_nidaq_availability", lambda self: False
    )
    pareto.run_workbench_static_sweep(ni)
    assert len(errors) == 4 and ni.pareto_setup is setup
    assert nothing_ran(arduino, nidaq)


def test_workbench_discards_nonfinite_preview_when_the_signal_file_changes(tmp_path):
    from pydaq.guis.workbench import read_signal_file

    filename = tmp_path / "signal.dat"
    assert "Select" in read_signal_file(" ")[1]
    filename.write_text("1 2\n")
    values, error = read_signal_file(str(filename))
    assert not error and not values.flags.writeable
    np.testing.assert_array_equal(values, [1, 2])
    filename.write_text("1 nan\n")
    values, error = read_signal_file(str(filename))
    assert values is None and "not finite" in error


@pytest.mark.parametrize(
    "table",
    [DATA_ACQUISITION, SIGNAL_GENERATION, SYSTEM_IDENTIFICATION],
    ids=["read", "write", "identify"],
)
def test_interrupted_firmware_handshake_releases_the_arduino_port(
    make, table, arduino, monkeypatch, tmp_path, errors
):
    from pydaq.utils.base import Base

    def disconnected(session):
        assert session.ser.is_open
        raise OSError("connection lost during handshake")

    method = "_verify_arduino_firmware" if table is SIGNAL_GENERATION else "_verify_timed_firmware"
    monkeypatch.setattr(Base, method, disconnected)
    np.savetxt(tmp_path / "data.dat", [1.0, 4.0])
    widget = make(table, "arduino")
    with pytest.warns(UserWarning, match="Firmware"):
        click(widget)
    assert "Firmware" in errors[-1] and not widget.received
    assert not arduino.is_open and not arduino.duty


def test_arduino_filter_uses_the_calibrated_scan_rate_and_reports_acquisition_failure(
    make, monkeypatch, errors
):
    from pydaq.data_acquisition import DataAcquisition

    def verify(session):
        session.ser.pydaq4 = True
        session.ser.tick_us = 1.01
        return True

    def reject(session, filter_coefs):
        raise ValueError("ADC session interrupted")

    rates = []
    monkeypatch.setattr(DataAcquisition, "_verify_timed_firmware", verify)
    monkeypatch.setattr(DataAcquisition, "data_acquisition_arduino", reject)
    monkeypatch.setattr(
        data_acquisition_arduino_widget, "design_filter", lambda form, fs: rates.append(fs) or [1.0]
    )
    widget = make(DATA_ACQUISITION, "arduino", ts=0.001)
    widget.filter = "FIR"
    widget.yes_radio.setChecked(True)
    click(widget)
    assert rates == pytest.approx([1e6 / (990 * 1.01)])
    assert "ADC session interrupted" in errors[-1] and not widget.received


def test_output_files_preserve_column_order_and_reject_a_single_scalar(make, tmp_path):
    filename = tmp_path / "signal.dat"
    np.savetxt(filename, [[2.5, 2.501], [4.9, 0.1]])
    arduino = make(SIGNAL_GENERATION, "arduino")
    ni = make(SIGNAL_GENERATION, "nidaq")
    np.testing.assert_allclose(
        arduino._prepare_data_matrix(str(filename), ["D3", "D9"]),
        [[2.5, 2.501], [4.9, 0.1]],
    )
    bad = tmp_path / "out_of_range.dat"
    np.savetxt(bad, [-0.5, 2.5])
    with pytest.raises(ValueError, match=r"\[0, 5\]"):
        arduino._prepare_data_matrix(str(bad), ["D3"])
    filename.write_text("1.5\n")
    with pytest.raises(ValueError, match="Unsupported file format"):
        arduino._prepare_data_matrix(str(filename), ["D3"])
    with pytest.raises(ValueError, match="Unsupported file format"):
        ni._prepare_data_matrix_nidaq(str(filename), ["ao0"], 0.0, 5.0)


def test_signal_generation_arduino_filters_to_board_pwm_pins_and_selects_first(qtbot, arduino):
    from pydaq.guis.gui_helpers import ARDUINO_PWM_PINS, apply_arduino_board_pins
    from pydaq.guis.signal_generation_arduino_widget import SignalGeneration_Arduino_Widget

    w_uno = SignalGeneration_Arduino_Widget()
    qtbot.addWidget(w_uno)
    assert w_uno.available_channels == list(ARDUINO_PWM_PINS)
    assert w_uno.get_selected_channels() == ["D2"]

    apply_arduino_board_pins(w_uno, "UNO")
    assert w_uno.available_channels == ["D3", "D5", "D6", "D9", "D10", "D11"]
    assert w_uno.get_selected_channels() == ["D3"]

    w_mega = SignalGeneration_Arduino_Widget()
    qtbot.addWidget(w_mega)
    apply_arduino_board_pins(w_mega, "MEGA2560")
    assert w_mega.available_channels[0] == "D2" and "D44" in w_mega.available_channels
    assert w_mega.get_selected_channels() == ["D2"]


def test_ni_acquisition_rejects_a_device_lost_during_channel_discovery(
    make, monkeypatch, errors, nidaq
):
    def missing(*args):
        raise OSError("Device no longer present")

    monkeypatch.setattr("nidaqmx.system.device.Device", missing)
    monkeypatch.setattr("pydaq.guis.gui_helpers.ni_inputs_accepting", missing)
    widget = make(DATA_ACQUISITION, "nidaq")
    widget.update_channels()
    assert not widget.get_selected_channels()
    with pytest.warns(UserWarning, match="device and channel"):
        click(widget)
    monkeypatch.setattr(data_acquisition_nidaq_widget, "NIDAQ_AVAILABLE", False)
    widget.update_channels()
    assert errors and not widget.received and not nidaq.tasks and not widget.channel_actions


@pytest.mark.parametrize(
    "table", [DATA_ACQUISITION, SIGNAL_GENERATION, STEP], ids=["read", "write", "step"]
)
def test_arduino_experiment_reuses_verified_serial_without_reopening(
    make, table, arduino, monkeypatch, tmp_path, clock, errors
):
    opens = 0
    real_open = arduino.open

    def tracked_open():
        nonlocal opens
        opens += 1
        return real_open()

    monkeypatch.setattr(arduino, "open", tracked_open)
    np.savetxt(tmp_path / "data.dat", [1.0, 4.0])
    widget = make(table, "arduino", ts=0.05, duration=0.1)
    click(widget)
    assert not errors and widget.received
    assert opens == 1
    assert not arduino.is_open


def test_arduino_filter_error_releases_the_verified_serial_port(make, arduino, monkeypatch, errors):
    def bad_filter(form, fs):
        raise ValueError("Invalid cutoff frequency")

    monkeypatch.setattr(data_acquisition_arduino_widget, "design_filter", bad_filter)
    widget = make(DATA_ACQUISITION, "arduino", ts=0.05, duration=0.1)
    widget.filter = "FIR"
    widget.yes_radio.setChecked(True)
    with pytest.warns(UserWarning, match="Invalid filter settings"):
        click(widget)
    assert "Invalid filter settings" in errors[-1]
    assert not arduino.is_open


def test_workbench_filters_arduino_pins_to_detected_board(qtbot, monkeypatch):
    from types import SimpleNamespace

    import serial.tools.list_ports

    from pydaq.pydaq_global import PYDAQ_Global_GUI

    ports = [
        SimpleNamespace(
            name="COM3",
            device="COM3",
            description="Arduino Uno",
            vid=0x2341,
            pid=0x0043,
            hwid="USB",
        ),
        SimpleNamespace(
            name="COM4",
            device="COM4",
            description="USB-SERIAL CH340",
            vid=0x1A86,
            pid=0x7523,
            hwid="USB",
        ),
    ]
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: list(ports))

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench

    # COM3 is an Arduino Uno identified immediately by USB VID/PID.
    uno_pwm = ["D3", "D5", "D6", "D9", "D10", "D11"]
    assert [a.text() for a in window.get_ino_placeholder.channel_actions] == [
        f"A{i}" for i in range(6)
    ]
    assert [a.text() for a in window.send_ino_placeholder.channel_actions] == uno_pwm
    assert [a.text() for a in window.step_ino_placeholder.ai_actions] == [f"A{i}" for i in range(6)]
    assert [a.text() for a in window.step_ino_placeholder.ao_actions] == [
        f"D{i}" for i in range(2, 14)
    ]
    assert window.getm_arduino_placeholder.available_ai_channels == [f"A{i}" for i in range(6)]
    assert window.getm_arduino_placeholder.available_ao_channels == uno_pwm
    assert window.widget_3.available_ao_channels == uno_pwm
    assert [a.text() for a in window.lqr_arduino_placeholder.ao_actions] == uno_pwm
    assert window.data_driven_arduino_placeholder.available_ao_channels == uno_pwm

    # Switch to generic CH340 port and report a Mega 2560 from the firmware precheck.
    desk.form.device_combo.setCurrentIndex(desk.form.device_combo.findData("COM4"))
    desk._firmware_worker = SimpleNamespace(
        port="COM4", ready=True, board="MEGA2560", deleteLater=lambda: None
    )
    desk._discard_firmware_result = False
    desk._firmware_precheck_finished()

    assert "A15" in [a.text() for a in window.get_ino_placeholder.channel_actions]
    assert "D46" in [a.text() for a in window.send_ino_placeholder.channel_actions]
    assert "D46" in window.widget_3.available_ao_channels

    # Select A10 on Mega, then switch back to Uno: A10 must disappear and fall back to A0.
    window.getm_arduino_placeholder.ai_channel_combo.setCurrentText("A10")
    assert window.getm_arduino_placeholder.ai_channel_combo.currentText() == "A10"
    desk.form.device_combo.setCurrentIndex(desk.form.device_combo.findData("COM3"))
    assert "A10" not in window.getm_arduino_placeholder.available_ai_channels
    assert window.getm_arduino_placeholder.ai_channel_combo.currentText() == "A0"

    # Leonardo detected by firmware precheck exposes A0-A11, D2-D13 and D13 PWM.
    desk.form.device_combo.setCurrentIndex(desk.form.device_combo.findData("COM4"))
    desk._firmware_worker = SimpleNamespace(
        port="COM4", ready=True, board="LEONARDO", deleteLater=lambda: None
    )
    desk._discard_firmware_result = False
    desk._firmware_precheck_finished()
    assert window.getm_arduino_placeholder.available_ai_channels == [f"A{i}" for i in range(12)]
    assert window.widget_3.available_ao_channels == ["D3", "D5", "D6", "D9", "D10", "D11", "D13"]


@pytest.mark.parametrize(
    "table,attribute,expected",
    [
        (DATA_ACQUISITION, "available_channels", [f"A{i}" for i in range(6)]),
        (SYSTEM_IDENTIFICATION, "available_ao_channels", ["D3", "D5", "D6", "D9", "D10", "D11"]),
    ],
)
def test_pin_selection_is_independent_of_widget_name(qtbot, arduino, table, attribute, expected):
    from pydaq.guis.gui_helpers import apply_arduino_board_pins

    class CustomForm(table["arduino"]):
        pass

    form = CustomForm()
    qtbot.addWidget(form)
    apply_arduino_board_pins(form, "UNO")
    assert getattr(form, attribute) == expected
