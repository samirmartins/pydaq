import numpy as np


def test_open_loop_experiment_switches_modes_pins_and_runs(qtbot, arduino, nidaq, clock, tmp_path):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    app_win = PYDAQ_Global_GUI()
    qtbot.addWidget(app_win)
    desk = app_win.workbench
    desk.family.setCurrentIndex(0)  # Arduino
    desk.buttons.button(2).click()  # Open-Loop Experiment
    form = desk.form

    # Default mode is Step: digital pins available, PID tuning visible
    assert desk.op.title == "Open-Loop Experiment"
    assert form.signal_source_combo.currentData() == "step"
    assert form.step_on_s_in.isVisibleTo(desk.forms.currentWidget())
    assert form.yes_pid_radio.isVisibleTo(desk.forms.currentWidget())
    assert not form.signal_config_button.isVisibleTo(desk.forms.currentWidget())

    # Simulate UNO board detection
    desk._port_boards["COM1"] = "UNO"
    desk._sync_arduino_pins()
    assert form.available_ao_channels == [f"D{i}" for i in range(2, 14)]

    # Switch to Chirp: switches Arduino AO pins to UNO PWM pins, hides PID and Step time
    form.signal_source_combo.setCurrentIndex(form.signal_source_combo.findData("chirp"))
    assert form.available_ao_channels == ["D3", "D5", "D6", "D9", "D10", "D11"]
    assert not form.step_on_s_in.isVisibleTo(desk.forms.currentWidget())
    assert not form.yes_pid_radio.isVisibleTo(desk.forms.currentWidget())
    assert form.signal_config_button.isVisibleTo(desk.forms.currentWidget())
    assert "Chirp" in form.open_loop_preview.accessibleName()
    assert "PWM (0–255)" in form.open_loop_preview.accessibleName()
    assert desk.actions.isEnabled()

    # Run Arduino Open-Loop Experiment with built-in Sine wave
    form.signal_source_combo.setCurrentIndex(form.signal_source_combo.findData("sine"))
    form.Ts_in.setValue(0.1)
    form.sesh_dur_in.setValue(0.5)
    form.no_plot_radio.setChecked(True)
    form.no_save_radio.setChecked(True)
    emitted = []
    form.signals.returned.connect(emitted.append)
    form.start_func_open_loop_experiment()
    assert len(emitted) == 1
    assert emitted[0].input_signal is not None
    assert len(emitted[0].output["A0"]) == 5

    # Switch to Data file mode
    stim_file = tmp_path / "stim.dat"
    np.savetxt(stim_file, [0.0, 2.5, 5.0, 2.5, 0.0])
    form.signal_source_combo.setCurrentIndex(form.signal_source_combo.findData("file"))
    assert not form.sesh_dur_in.isEnabled()
    form.stimulus_file_edit.setText(str(stim_file))
    assert "Stimulus file" in form.open_loop_preview.accessibleName()
    assert desk.actions.isEnabled()

    # Switch back to Step: restores digital pins and PID controls
    form.signal_source_combo.setCurrentIndex(form.signal_source_combo.findData("step"))
    assert form.available_ao_channels == [f"D{i}" for i in range(2, 14)]
    assert form.step_on_s_in.isVisibleTo(desk.forms.currentWidget())
    assert form.sesh_dur_in.isEnabled()

    # Switch to NI-DAQ and run Open-Loop Experiment with built-in Chirp
    desk.family.setCurrentIndex(1)
    desk.buttons.button(2).click()
    form_ni = desk.form
    form_ni.signal_source_combo.setCurrentIndex(form_ni.signal_source_combo.findData("chirp"))
    form_ni.Ts_in.setValue(0.1)
    form_ni.sesh_dur_in.setValue(1.0)
    form_ni.no_plot_radio.setChecked(True)
    form_ni.no_save_radio.setChecked(True)
    emitted_ni = []
    form_ni.signals.returned.connect(emitted_ni.append)
    form_ni.start_func_open_loop_experiment()
    assert len(emitted_ni) == 1
    assert emitted_ni[0].input_signal is not None
    assert len(emitted_ni[0].output["ai0"]) >= 5


def test_open_loop_experiment_plot_titles_use_open_loop_label(arduino, nidaq, clock, monkeypatch):
    import pydaq.guis.realtime_plot as rp_mod
    from pydaq.open_loop_experiment import OpenLoopExperiment

    captured_titles = []
    monkeypatch.setattr(
        rp_mod, "_show_window_blocking", lambda w: captured_titles.append(w.windowTitle())
    )

    sr_ard = OpenLoopExperiment(
        com="COM1",
        ai_channels=["A0"],
        ao_channels=["D3"],
        ts=0.1,
        session_duration=0.4,
        step_time=0.1,
        plot_mode="end",
        save=False,
    )
    sr_ard.calculate_pid = False
    sr_ard.open_loop_experiment_arduino()
    assert "Open-Loop Experiment" in sr_ard.title
    assert "Step Response" not in sr_ard.title

    sr_ni = OpenLoopExperiment(
        device="Dev1",
        ai_channels=["ai0"],
        ao_channels=["ao0"],
        terminal="Diff",
        ts=0.1,
        session_duration=0.4,
        step_time=0.1,
        plot_mode="end",
        save=False,
    )
    sr_ni.calculate_pid = False
    sr_ni.open_loop_experiment_nidaq()
    assert "Open-Loop Experiment" in sr_ni.title
    assert "Step Response" not in sr_ni.title
    assert all("Open-Loop Experiment" in t for t in captured_titles)
