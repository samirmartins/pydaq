"""TDD tests for Phase I-4: Unified Workbench GUI with OPC UA and Modbus."""

from __future__ import annotations

import pytest
from PySide6 import QtWidgets as W
from PySide6.QtCore import QSignalBlocker

from pydaq.backends import SafeStopMode, SafeStopPolicy, TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer


@pytest.fixture
def opcua_sim():
    srv = OpcUaSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.0)
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()


@pytest.fixture
def modbus_sim():
    srv = ModbusTcpSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.0)
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()


def test_workbench_exposes_all_4_families_and_28_routes(qtbot):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    win = PYDAQ_Global_GUI()
    qtbot.addWidget(win)
    wb = win.workbench

    family_keys = [wb.family.itemData(i) for i in range(wb.family.count())]
    assert family_keys == ["arduino", "nidaq", "opcua", "modbus"]

    visited = set()
    for fam_idx, fam_key in enumerate(family_keys):
        wb.family.setCurrentIndex(fam_idx)
        for op_idx in range(len(wb.buttons.buttons())):
            wb.buttons.button(op_idx).setChecked(True)
            wb.navigate()
            visited.add((fam_key, wb.op.key))
            assert wb.family_key == fam_key
            assert wb.forms.currentWidget() is not None
    assert len(visited) == 28

    # Verify full visual & functional parity between NI-DAQ and OPC UA / Modbus forms
    for fam_key in ("opcua", "modbus"):
        wb.family.setCurrentIndex(wb.family.findData(fam_key))
        # Data Acquisition has digital filter controls
        wb.buttons.button(0).setChecked(True)
        wb.navigate()
        assert hasattr(wb.form, "yes_radio") and hasattr(wb.form, "No_radio")
        # Open-Loop has step preview and PID auto-tuning controls
        wb.buttons.button(2).setChecked(True)
        wb.navigate()
        assert hasattr(wb.form, "step_preview_label") and hasattr(wb.form, "PID_comboBox")
        # System Identification has full PRBS / Pareto / Settings controls
        wb.buttons.button(3).setChecked(True)
        wb.navigate()
        assert hasattr(wb.form, "system_settings_button") and hasattr(wb.form, "run_static_sweep")
        # PID / LQR / DDC preserve Simulation mode + rich editors
        wb.buttons.button(4).setChecked(True)
        wb.navigate()
        assert hasattr(wb.form, "yes_simulate_radio") and hasattr(wb.form, "doubleSpinBox_kp")
        wb.buttons.button(5).setChecked(True)
        wb.navigate()
        assert hasattr(wb.form, "insert_matrices")
        wb.buttons.button(6).setChecked(True)
        wb.navigate()
        assert hasattr(wb.form, "pushButton_confirm")


def test_opcua_connection_dialog_browse_inspect_and_readonly_guard(qtbot, opcua_sim):
    from pydaq.guis.industrial_dialogs import IndustrialConnectionState, OpcUaConnectionDialog

    state = IndustrialConnectionState(protocol="opcua")
    dlg = OpcUaConnectionDialog(state)
    qtbot.addWidget(dlg)

    dlg.endpoint_edit.setText(opcua_sim.endpoint)
    assert dlg.test_connection() is True
    assert dlg.tree.topLevelItemCount() >= 1

    # Inspect read-only PV tag -> Add as Output must be disabled
    pv_spec = dlg.inspect_address(opcua_sim.node_ids["PV_Process"])
    assert pv_spec.read_only is True
    assert dlg.add_output_btn.isEnabled() is False
    dlg.add_current_as_input()
    assert not state.input_tags and len(dlg.inputs) == 1

    # Inspect writable MV tag -> Add as Output must be enabled
    mv_spec = dlg.inspect_address(opcua_sim.node_ids["MV_Valve"])
    assert mv_spec.read_only is False
    assert dlg.add_output_btn.isEnabled() is True
    dlg.add_current_as_output()
    assert not state.output_tags and len(dlg.outputs) == 1

    dlg.accept()
    assert state.backend is not None
    assert state.backend.is_connected is True
    state.disconnect()


def test_modbus_connection_dialog_register_map_and_test_read(qtbot, modbus_sim):
    from pydaq.guis.industrial_dialogs import IndustrialConnectionState, ModbusConnectionDialog

    state = IndustrialConnectionState(protocol="modbus")
    dlg = ModbusConnectionDialog(state)
    qtbot.addWidget(dlg)

    dlg.host_edit.setText(modbus_sim.host)
    dlg.port_spin.setValue(modbus_sim.port)
    assert dlg.test_connection() is True

    dlg.add_register_row(
        name="PV_Process",
        direction="input",
        address="ir:10",
        data_type="float32",
        unit="%",
        min_eng=0.0,
        max_eng=120.0,
    )
    dlg.add_register_row(
        name="MV_Valve",
        direction="output",
        address="hr:10",
        data_type="float32",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
    )
    values = dlg.test_read_all()
    assert "PV_Process" in values
    dlg.accept()
    assert len(state.input_tags) == 1
    assert len(state.output_tags) == 1
    assert state.backend is not None and state.backend.is_connected
    state.disconnect()


def test_safety_policy_dialog_updates_output_tag(qtbot):
    from pydaq.guis.industrial_dialogs import IndustrialConnectionState, SafetyPolicyDialog

    mv = TagSpec(
        name="MV_Valve",
        address="ns=2;s=MV_Valve",
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        safe_stop=SafeStopPolicy(mode=SafeStopMode.HOLD),
    )
    state = IndustrialConnectionState(protocol="opcua", output_tags=[mv])
    dlg = SafetyPolicyDialog(state)
    qtbot.addWidget(dlg)

    dlg.min_spins[0].setValue(10.0)
    dlg.max_spins[0].setValue(80.0)
    dlg.slew_spins[0].setValue(15.0)
    dlg.mode_combos[0].setCurrentIndex(dlg.mode_combos[0].findData(SafeStopMode.SAFE_VALUE.value))
    dlg.safe_val_spins[0].setValue(25.0)
    dlg.accept()

    updated = state.output_tags[0]
    assert updated.min_eng == 10.0
    assert updated.max_eng == 80.0
    assert updated.max_slew_rate == 15.0
    assert updated.safe_stop.mode == SafeStopMode.SAFE_VALUE
    assert updated.safe_stop.safe_value == 25.0


def test_industrial_simulators_dialog_starts_stops_and_wires_workbench(qtbot):
    from pydaq.guis.industrial_dialogs import IndustrialSimulatorsDialog
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    win = PYDAQ_Global_GUI()
    qtbot.addWidget(win)
    wb = win.workbench

    dlg = IndustrialSimulatorsDialog(wb, parent=win)
    qtbot.addWidget(dlg)
    try:
        dlg.start_opcua()
        assert dlg.opcua_server is not None
        assert "opc.tcp://" in dlg.opcua_endpoint_edit.text()

        dlg.use_opcua_in_workbench()
        assert wb.family_key == "opcua"
        opc_state = wb.industrial_states["opcua"]
        assert opc_state.backend is not None and opc_state.backend.is_connected
        assert len(opc_state.input_tags) >= 1
        assert len(opc_state.output_tags) >= 1

        dlg.start_modbus()
        assert dlg.modbus_server is not None
        dlg.use_modbus_in_workbench()
        assert wb.family_key == "modbus"
        mb_state = wb.industrial_states["modbus"]
        assert mb_state.backend is not None and mb_state.backend.is_connected
    finally:
        for st in wb.industrial_states.values():
            st.disconnect()
        dlg.stop_all()


@pytest.mark.timeout(60)
def test_workbench_runs_industrial_daq_and_benchmark_on_opcua_and_modbus(
    qtbot, opcua_sim, modbus_sim, monkeypatch, tmp_path, errors
):
    from pydaq.guis.industrial_forms import IndustrialBenchmarkDialog
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    win = PYDAQ_Global_GUI()
    qtbot.addWidget(win)
    wb = win.workbench

    # Wire OPC UA state directly to local simulator
    opc_state = wb.industrial_states["opcua"]
    opc_backend = OpcUaBackend(OpcUaConfig(endpoint=opcua_sim.endpoint, request_timeout_s=5.0))
    opc_backend.connect()
    opc_state.set_connection(
        backend=opc_backend,
        input_tags=[
            TagSpec(
                name="PV_Process",
                address=opcua_sim.node_ids["PV_Process"],
                direction="input",
                unit="%",
            )
        ],
        output_tags=[
            TagSpec(
                name="MV_Valve",
                address=opcua_sim.node_ids["MV_Valve"],
                direction="output",
                unit="%",
                min_eng=0.0,
                max_eng=100.0,
                safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
            )
        ],
    )

    # Wire Modbus state directly to local simulator
    mb_state = wb.industrial_states["modbus"]
    mb_backend = ModbusBackend(ModbusConfig(host=modbus_sim.host, port=modbus_sim.port))
    mb_backend.connect()
    mb_state.set_connection(
        backend=mb_backend,
        input_tags=[
            TagSpec(
                name="PV_Process",
                address="ir:10",
                direction="input",
                unit="%",
                metadata={"data_type": "float32", "word_order": "big"},
            )
        ],
        output_tags=[
            TagSpec(
                name="MV_Valve",
                address="hr:10",
                direction="output",
                unit="%",
                min_eng=0.0,
                max_eng=100.0,
                safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
                metadata={"data_type": "float32", "word_order": "big"},
            )
        ],
    )

    try:
        import numpy as np

        from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

        def run_pid(dialog):
            try:
                qtbot.waitUntil(lambda: dialog.buffer.count >= 3)
                dialog.doubleSpinBox_SetpointDialog.setValue(12)
                dialog.pushButton_apply.click()
                qtbot.waitUntil(lambda: dialog.buffer.count >= 6)
            finally:
                dialog.go_back()

        from pydaq.guis.industrial_cycle import Data_Driven_Control_Industrial_Window_Dialog

        def run_cycle(dialog):
            dialog.show()
            dialog.spin_collection_time.setValue(6)
            dialog.spin_control_time.setValue(0.5)
            dialog.spin_prbs_bits.setValue(5)
            dialog.spin_var_tb.setValue(3)
            dialog.auto_prbs.setChecked(False)
            dialog.spin_vmax.setValue(35)
            dialog.button_start.click()
            assert dialog.thread is not None, (dialog.label_status.text(), errors)
            qtbot.waitUntil(lambda: dialog.thread is None, timeout=20000)
            assert isinstance(dialog.result, dict), dialog.label_status.text()
            dialog.close()

        monkeypatch.setattr(Data_Driven_Control_Industrial_Window_Dialog, "exec", run_cycle)
        monkeypatch.setattr(PID_Control_Window_Dialog, "exec", run_pid)
        for family in ("opcua", "modbus"):
            wb.family.setCurrentIndex(wb.family.findData(family))
            wb.buttons.button(4).setChecked(True)
            wb.navigate()
            f = wb.form
            f.doubleSpinBox_period.setValue(0.05)
            f.path_line_edit.setText(str(tmp_path))
            f.yes_save_radio.setChecked(True)
            wb.sync()
            wb.execute(f.run_operation)
            pid = win.fetched_object
            assert pid is not None and pid.setpoint == 12, wb.status.text()
            assert (pid.saved_path / "timing.json").exists()
            assert pid.industrial_timing.safe_stop_results
            assert 0 <= pid.time_var[0] < 1
            wb.notice.close()
            wb.buttons.button(6).setChecked(True)
            wb.navigate()
            f = wb.form
            f.doubleSpinBox_period.setValue(0.05)
            f.doubleSpinBox_setpoint.setValue(20)
            f.spinBox_l.setValue(5)
            f.path_line_edit.setText(str(tmp_path))
            f.yes_save_radio.setChecked(True)
            wb.sync()
            wb.execute(f.run_operation)
            result = win.fetched_object
            assert isinstance(result, dict), (wb.status.text(), wb.notice.text(), errors)
            assert result["state"] == "FINISHED", result["error"]
            assert len(result["rho"]) == len(f._beta())
            assert len(result["data"]["measurement"]) >= 10
            assert max(result["data"]["collection_input"]) == 35
            assert result["timing"]["control"]["industrial"]["safe_stop"]
            assert result["units"] == {"input": "%", "output": "%"}
            assert np.ptp(result["data"]["collection_output"]) > 0.01
            recordings = sorted(tmp_path.glob("data_driven_control_*"))
            assert "applied_input" in (recordings[-1] / "prbs.dat").read_text().splitlines()[0]
            wb.notice.close()
            for idx in (0, 1, 2, 3, 5):
                wb.buttons.button(idx).setChecked(True)
                wb.navigate()
                f = wb.form
                f.Ts_in.setValue(0.025)
                f.no_plot_radio.setChecked(True)
                if idx != 1:
                    f.no_save_radio.setChecked(True)
                    f.sesh_dur_in.setValue(3 if idx == 3 else 0.25)
                if idx == 0:
                    assert f.channel_actions[0].isChecked()
                    f.filter = "FIR"
                    f.orderfir, f.type, f.design, f.cutofffir = 4, "lowpass", "Hamming", 2
                    with QSignalBlocker(f.yes_radio):
                        f.yes_radio.setChecked(True)

                elif idx == 1:
                    kind = "sine" if family == "modbus" else "prbs"
                    f.signal_source_combo.setCurrentIndex(f.signal_source_combo.findData(kind))
                    f.signal_duration_in.setValue(0.5)
                    f.out_range_max_in.setValue(22)
                    f.save_timestamps.setChecked(False)
                elif idx == 2:
                    f.step_on_s_in.setValue(0.05)
                    f.step_range_max_in.setValue(30)
                    f.no_pid_radio.setChecked(True)
                    assert "%" in f.step_preview_label.accessibleName()
                elif idx == 3:
                    f.signal_bits, f.signal_var_tb, f.prbs_high = 5, 1, 45
                    f.automatic_prbs = False
                    f.save_time_in.setValue(0)
                elif idx == 5:
                    f.A, f.B, f.C, f.D, f.Q, f.R = (
                        np.array([[x]]) for x in (0.9, 0.1, 1.0, 0.0, 1.0, 1.0)
                    )
                    f.X_ref = f.U_eq = np.array([5.0])
                    f.yes_reference_radio.setChecked(True)
                wb.sync()
                assert wb.actions.isEnabled(), wb.status.text()
                previous = win.fetched_object
                wb.execute(f.run_operation)
                obj = win.fetched_object
                assert obj is not previous, wb.status.text()
                assert obj.industrial_timing.protocol
                if idx == 0:
                    assert (
                        obj.data_filtered
                        or not obj.industrial_timing.to_timing_summary(obj.time_var["PV_Process"])[
                            "regular"
                        ]
                    )
                elif idx == 1:
                    assert len(obj.sent_data_history["MV_Valve"]) in (20, 21)
                    assert obj.ao_max == 22
                elif idx == 2:
                    assert len(obj.output["PV_Process"]) >= 2
                elif idx == 3:
                    assert obj.identification_error is None and obj.acquired_model is not None
                elif idx == 5:
                    assert obj.use_reference
                if wb.notice:
                    wb.notice.close()

        # Run IndustrialBenchmarkDialog on OPC UA
        bench = IndustrialBenchmarkDialog(opc_state, parent=win)
        qtbot.addWidget(bench)
        bench.n_samples_spin.setValue(6)
        bench.ts_spin.setValue(0.03)
        res = bench.run_benchmark()
        assert res["samples"] >= 5
        assert "recommended_min_ts_s" in res
        assert "ms" in bench.results_label.text()
    finally:
        opc_state.disconnect()
        mb_state.disconnect()
        if wb.notice is not None:
            wb.notice.close()
        W.QApplication.processEvents()


def test_industrial_dialogs_profiles_and_error_paths(qtbot, monkeypatch, tmp_path):
    from pydaq.backends import profiles as prof_mod
    from pydaq.guis.industrial_dialogs import (
        IndustrialConnectionState,
        IndustrialDeviceBar,
        ModbusConnectionDialog,
        OpcUaConnectionDialog,
        SafetyPolicyDialog,
    )
    from pydaq.guis.industrial_forms import (
        IndustrialBenchmarkDialog,
        create_industrial_form,
        run_industrial_form,
    )

    monkeypatch.setattr(prof_mod, "default_profiles_dir", lambda: tmp_path)

    # Disconnected form & benchmark error paths
    empty_state = IndustrialConnectionState(protocol="opcua")
    win_dummy = W.QMainWindow()
    qtbot.addWidget(win_dummy)
    form = create_industrial_form("get", empty_state, win_dummy)
    qtbot.addWidget(form)
    form.yes_ate_plot_radio.setChecked(True)
    with pytest.raises(RuntimeError, match="not connected"):
        run_industrial_form("get", form, empty_state, win_dummy)

    bench = IndustrialBenchmarkDialog(empty_state)
    qtbot.addWidget(bench)
    assert bench.run_benchmark() == {}
    assert "Connect" in bench.results_label.text()

    # Empty SafetyPolicyDialog
    empty_safety = SafetyPolicyDialog(empty_state)
    qtbot.addWidget(empty_safety)
    empty_safety.accept()

    # OPC UA connection failure + profile save + IndustrialDeviceBar profile load
    opc_dlg = OpcUaConnectionDialog(empty_state)
    qtbot.addWidget(opc_dlg)
    opc_dlg.endpoint_edit.setText("opc.tcp://127.0.0.1:1/unreachable")
    assert opc_dlg.test_connection() is False
    assert "Connection failed" in opc_dlg.conn_status.text()
    opc_dlg.profile_name_edit.setText("lab_opc")
    opc_dlg.accept()

    bar = IndustrialDeviceBar(empty_state)
    qtbot.addWidget(bar)
    idx = bar.profile_combo.findData("lab_opc")
    assert idx >= 0
    bar.profile_combo.setCurrentIndex(idx)
    bar._on_profile_selected()
    assert empty_state.profile_name == "lab_opc"

    # Modbus connection failure + profile save
    mb_state = IndustrialConnectionState(protocol="modbus")
    mb_dlg = ModbusConnectionDialog(mb_state)
    qtbot.addWidget(mb_dlg)
    mb_dlg.host_edit.setText("127.0.0.1")
    mb_dlg.port_spin.setValue(1)
    assert mb_dlg.test_connection() is False
    assert mb_dlg.test_read_all() == {}
    mb_dlg.add_register_row(name="PV_1", direction="input", address="ir:0", data_type="uint16")
    mb_dlg.profile_name_edit.setText("lab_mb")
    mb_dlg.accept()
    assert mb_state.profile_name == "lab_mb"


def test_workbench_industrial_actions_and_validation_branches(qtbot, monkeypatch):
    from pydaq.guis.industrial_dialogs import (
        IndustrialSimulatorsDialog,
        OpcUaConnectionDialog,
        SafetyPolicyDialog,
    )
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    win = PYDAQ_Global_GUI()
    qtbot.addWidget(win)
    wb = win.workbench

    # Open Industrial Simulators from Workbench (and reopen branch)
    wb.open_industrial_simulators()
    assert win.industrial_simulators is not None
    wb.open_industrial_simulators()
    win.industrial_simulators.close()

    # Empty simulators use_* calls are safe no-ops
    sim_dlg = IndustrialSimulatorsDialog(wb, parent=win)
    qtbot.addWidget(sim_dlg)
    sim_dlg.use_opcua_in_workbench()
    sim_dlg.use_modbus_in_workbench()

    # OPC UA dialog disconnected guards
    opc_dlg = OpcUaConnectionDialog(wb.industrial_states["opcua"])
    qtbot.addWidget(opc_dlg)
    with pytest.raises(RuntimeError, match="Connect"):
        opc_dlg.inspect_address("ns=2;s=PV")
    opc_dlg.add_current_as_input()
    opc_dlg.add_current_as_output()

    # Switch Workbench to OPC UA and exercise benchmark(), setup(), open_safety_dialog(), and validation branches
    wb.family.setCurrentIndex(wb.family.findData("opcua"))
    wb.buttons.button(2).setChecked(True)  # Open-Loop
    wb.navigate()

    wb.benchmark()
    assert win.benchmarking is not None
    win.benchmarking.close()

    monkeypatch.setattr(OpcUaConnectionDialog, "exec", lambda self: W.QDialog.Accepted)
    wb.setup()

    monkeypatch.setattr(SafetyPolicyDialog, "exec", lambda self: W.QDialog.Accepted)
    wb.form.open_safety_dialog()
    wb.industrial_bars["opcua"].open_safety_dialog()

    # Validation branches in _sync_industrial when connected
    class _FakeConnected:
        is_connected = True

        def capabilities(self):
            from pydaq.backends import DeviceCapabilities

            return DeviceCapabilities(protocol="opcua", endpoint="opc.tcp://fake")

        def disconnect(self):
            self.is_connected = False

    st = wb.industrial_states["opcua"]
    st.set_connection(
        backend=_FakeConnected(),
        input_tags=[TagSpec(name="PV", address="ns=2;s=PV", direction="input", unit="%")],
        output_tags=[
            TagSpec(
                name="MV", address="ns=2;s=MV", direction="output", unit="%", min_eng=0, max_eng=100
            )
        ],
    )
    f = wb.form
    f.yes_save_radio.setChecked(True)
    f.path_line_edit.setText("")
    wb.sync()
    assert "save folder" in wb.status.text().lower()

    f.no_save_radio.setChecked(True)
    f.step_on_s_in.setValue(f.sesh_dur_in.value())
    wb.sync()
    assert "shorter" in wb.status.text().lower()

    f.step_on_s_in.setValue(1.0)
    f.step_range_min_in.setValue(20.0)
    f.step_range_max_in.setValue(20.0)
    wb.sync()
    assert "equal" in wb.status.text().lower()
    st.disconnect()


def test_register_policy_and_cancel(qtbot):
    from pydaq.guis.industrial_dialogs import (
        IndustrialConnectionState,
        ModbusConnectionDialog,
        SafetyPolicyDialog,
    )

    tag = TagSpec(
        "MV",
        "hr:10",
        "output",
        min_eng=0,
        max_eng=100,
        max_slew_rate=2,
        safe_stop=SafeStopPolicy(SafeStopMode.RELEASE_MODE, 1, "hr:20", 2),
        metadata={"word_order": "little", "extra": 3},
    )
    state = IndustrialConnectionState("modbus", output_tags=[tag])
    dlg = ModbusConnectionDialog(state)
    qtbot.addWidget(dlg)
    updated = dlg._read_table_tags()[1][0]
    assert (
        updated.max_slew_rate == 2
        and updated.safe_stop == tag.safe_stop
        and updated.metadata["extra"] == 3
    )
    dlg.transport_combo.setCurrentText("rtu")
    dlg.serial_edit.setText("COM9")
    dlg.baudrate_spin.setValue(19200)
    assert dlg._build_config().baudrate == 19200
    dlg.reject()
    safe = SafetyPolicyDialog(state)
    qtbot.addWidget(safe)
    safe.mode_addresses[0].clear()
    safe.accept()
    assert not safe.result() and state.output_tags == [tag]
    safe.mode_addresses[0].setText("hr:19")
    safe.accept()
    assert state.output_tags[0].safe_stop.mode_tag_address == "hr:19"


def test_browser_and_async_cancel(qtbot, opcua_sim):
    from PySide6.QtCore import Qt

    from pydaq.guis.industrial_dialogs import IndustrialConnectionState, OpcUaConnectionDialog
    from pydaq.guis.industrial_forms import IndustrialBenchmarkDialog

    state = IndustrialConnectionState("opcua")
    dialog = OpcUaConnectionDialog(state)
    qtbot.addWidget(dialog)
    dialog.endpoint_edit.setText(opcua_sim.endpoint)
    dialog.show()
    assert dialog.test_connection()
    backend = dialog._backend
    try:
        tree = dialog.tree
        for name in ("PYDAQ_Plant", "Process", "PV_Process"):
            item = tree.findItems(name, Qt.MatchRecursive | Qt.MatchExactly, 0)[0]
            tree.scrollToItem(item)
            item.setExpanded(True)
        qtbot.mouseClick(tree.viewport(), Qt.LeftButton, pos=tree.visualItemRect(item).center())
        assert "Quality: good" in dialog.inspect_label.text()
        dialog.add_current_as_input()
        dialog.reject()
        assert not state.input_tags and not backend.is_connected
        backend.connect()
        state.set_connection(backend=backend, input_tags=list(dialog.inputs))
        bench = IndustrialBenchmarkDialog(state)
        qtbot.addWidget(bench)
        bench.run_btn.click()
        assert bench.worker.isRunning()
        bench.cancel_btn.click()
        qtbot.waitUntil(lambda: not bench.worker.isRunning(), timeout=5000)
    finally:
        backend.disconnect()
