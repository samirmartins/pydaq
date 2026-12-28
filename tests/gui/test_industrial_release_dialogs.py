"""Exercise industrial operator actions and cleanup without physical devices."""

from PySide6 import QtWidgets as W

from pydaq.backends import ConnectionProfile, SafeStopMode, SafeStopPolicy, TagSpec, save_profile
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.guis.industrial_dialogs import (
    IndustrialConnectionState,
    IndustrialDeviceBar,
    IndustrialSimulatorsDialog,
    ModbusConnectionDialog,
    OpcUaConnectionDialog,
    SafetyPolicyDialog,
)
from pydaq.guis.industrial_forms import IndustrialBenchmarkDialog
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from pydaq.pydaq_global import PYDAQ_Global_GUI


def test_simulator_restart_and_close_release_hardware_mapping(qtbot):
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    wb = window.workbench
    dialog = IndustrialSimulatorsDialog(wb, parent=window)
    qtbot.addWidget(dialog)
    dialog.show()
    try:
        dialog.start_modbus()
        dialog.use_modbus_in_workbench()
        state = wb.industrial_states["modbus"]
        old_backend = state.backend
        assert old_backend.is_connected
        dialog.start_modbus()
        assert not old_backend.is_connected and state.backend is None
        dialog.use_modbus_in_workbench()
        backend = state.backend
        dialog.start_opcua()
        dialog.use_opcua_in_workbench()
        opc_state = wb.industrial_states["opcua"]
        opc_backend = opc_state.backend
        dialog.start_opcua()
        assert not opc_backend.is_connected and opc_state.backend is None
        dialog.use_opcua_in_workbench()
        opc_backend = opc_state.backend
        dialog.close()
        assert not backend.is_connected and not opc_backend.is_connected
        assert state.backend is None and opc_state.backend is None
    finally:
        dialog.stop_all()
        for state in wb.industrial_states.values():
            state.disconnect()


def test_profile_switch_interlock_and_safety_edit(qtbot, monkeypatch, tmp_path):
    from pydaq.backends import profiles

    monkeypatch.setattr(profiles, "default_profiles_dir", lambda: tmp_path)
    mv = TagSpec("MV", "hr:10", "output", min_eng=0, max_eng=100)
    trip = TagSpec("Trip", "di:0", "input")
    save_profile(
        ConnectionProfile(
            "target",
            "modbus",
            "loopback",
            settings={"transport": "tcp"},
            inputs=[trip],
            outputs=[mv],
            interlock={"address": "di:0", "expected": False},
        )
    )
    state = IndustrialConnectionState("modbus")
    server = ModbusTcpSimServer(plant_name="fopdt")
    server.start()
    backend = ModbusBackend(ModbusConfig(host=server.host, port=server.port))
    backend.connect()
    try:
        state.set_connection(backend=backend, profile_name="other")
        bar = IndustrialDeviceBar(state)
        qtbot.addWidget(bar)
        state.last_rtt_ms = 5
        bar.refresh_status()
        assert "5 ms" in bar.status_label.text()
        bar.profile_combo.setCurrentIndex(bar.profile_combo.findData("target"))
        bar._on_profile_selected()
        assert not backend.is_connected and state.backend is None
        assert state.interlock_tag == trip
        safety = SafetyPolicyDialog(state)
        qtbot.addWidget(safety)
        safety.expected_edit.setText("[false]")
        safety.accept()
        assert "scalar" in safety.validation.text()
        safety.expected_edit.setText("false")
        safety.mode_combos[0].setCurrentText("safe_value")
        safety.safe_val_spins[0].setValue(25)
        safety.accept()
        assert state.output_tags[0].safe_stop == SafeStopPolicy(SafeStopMode.SAFE_VALUE, 25)
        assert profiles.load_profile("target").outputs == state.output_tags
        bar.profile_combo.setCurrentIndex(0)
        bar._on_profile_selected()
        assert state.profile_name == ""
        assert state.interlock_tag == trip
    finally:
        backend.disconnect()
        server.stop()


def test_manual_node_mapping_remove_clear_and_invalid_endpoint(qtbot):
    sim = OpcUaSimServer(plant_name="fopdt")
    sim.start()
    state = IndustrialConnectionState("opcua")
    dialog = OpcUaConnectionDialog(state)
    qtbot.addWidget(dialog)
    try:
        dialog.endpoint_edit.setText(sim.endpoint)
        assert dialog.test_connection()
        dialog._inspect("bad node address")
        assert not dialog.add_input_btn.isEnabled()
        dialog.node_edit.setText(sim.node_ids["PV_Process"])
        dialog.node_edit.returnPressed.emit()
        dialog.add_current_as_input()
        dialog.node_edit.setText(sim.node_ids["MV_Valve"])
        dialog.node_edit.returnPressed.emit()
        dialog.add_current_as_output()
        assert len(dialog.inputs) == len(dialog.outputs) == 1
        dialog.mapped_list.setCurrentRow(1)
        dialog._remove()
        assert not dialog.outputs
        dialog._clear()
        assert not dialog.inputs
        dialog._remove()
        assert not state.input_tags
        # Change the endpoint after a successful test; invalid reconnect cannot be accepted.
        dialog.endpoint_edit.setText("opc.tcp://127.0.0.1:1")
        dialog.accept()
        assert dialog.result() != W.QDialog.Accepted
    finally:
        dialog.reject()
        sim.stop()


def test_modbus_register_table_validation_and_benchmark_cancel(qtbot):
    sim = ModbusTcpSimServer(plant_name="fopdt")
    sim.start()
    state = IndustrialConnectionState("modbus")
    dialog = ModbusConnectionDialog(state)
    qtbot.addWidget(dialog)
    bench = IndustrialBenchmarkDialog(state)
    qtbot.addWidget(bench)
    try:
        bench.start_benchmark()
        assert "Connect" in bench.results_label.text()
        dialog.host_edit.setText(sim.host)
        dialog.port_spin.setValue(sim.port)
        assert dialog.test_connection()
        assert dialog.test_read_all() == {}
        dialog.add_register_row(name="PV", direction="input", address="ir:10")
        dialog.table.item(0, 1).setText("bad-direction")
        assert dialog.test_read_all() == {}
        assert "Direction" in dialog.conn_status.text()
        dialog.table.item(0, 1).setText("input")
        dialog.add_register_row(name="PV", direction="input", address="ir:0", data_type="uint16")
        dialog.accept()
        assert "unique" in dialog.conn_status.text()
        dialog.table.removeRow(1)
        dialog.accept()
        assert state.is_connected
        bench.run_btn.click()
        assert bench.worker.isRunning()
        bench.reject()
        assert not bench.worker.isRunning()
    finally:
        dialog.reject()
        state.disconnect()
        sim.stop()


def test_simulators_never_reuse_a_real_connection_profile(qtbot):
    import pytest

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    wb = window.workbench
    dialog = IndustrialSimulatorsDialog(wb, parent=window)
    qtbot.addWidget(dialog)
    try:
        for protocol in ("opcua", "modbus"):
            state = wb.industrial_states[protocol]
            state.profile_name = "real-plant"
            state.interlock_tag = TagSpec("old", "di:99", "input")
            state.expected_ok = True
            getattr(dialog, f"start_{protocol}")()
            getattr(dialog, f"use_{protocol}_in_workbench")()
            assert state.profile_name == ""
            assert state.expected_ok is False
            assert state.interlock_tag.name != "old"
            assert all(
                tag.min_eng is not None and tag.max_eng is not None for tag in state.input_tags
            )
            from pydaq.backends import InterlockChecker
            from pydaq.backends.runner import BackendSessionContext

            simulator = getattr(dialog, f"{protocol}_server")
            with BackendSessionContext(
                state.backend,
                state.input_tags[:1],
                state.output_tags[:1],
                ts=0.1,
                interlock=InterlockChecker(state.interlock_tag, False),
            ) as ctx:
                assert not ctx.read_step()[1]
                simulator.trigger_interlock()
                qtbot.wait(200)
                with pytest.raises(RuntimeError, match="[Ii]nterlock"):
                    ctx.read_step()
            assert ctx.timing.safe_stop_results[state.output_tags[0].name].startswith(
                "applied:safe_value"
            )
    finally:
        dialog.stop_all()


def test_device_bar_accepts_dialogs_and_missing_profile_does_not_replace_state(
    qtbot, monkeypatch, tmp_path
):
    from pydaq.backends import profiles

    monkeypatch.setattr(profiles, "default_profiles_dir", lambda: tmp_path)
    for protocol, dialog_cls in [
        ("opcua", OpcUaConnectionDialog),
        ("modbus", ModbusConnectionDialog),
    ]:
        state = IndustrialConnectionState(protocol, endpoint_label="configured")
        state.interlock_tag = TagSpec(
            "trip", "hr:20" if protocol == "modbus" else "ns=2;i=2", "input"
        )
        bar = IndustrialDeviceBar(state)
        qtbot.addWidget(bar)
        events = []
        bar.state_changed.connect(lambda events=events: events.append(True))
        monkeypatch.setattr(dialog_cls, "exec", lambda dialog: W.QDialog.Accepted)
        monkeypatch.setattr(SafetyPolicyDialog, "exec", lambda dialog: W.QDialog.Accepted)
        assert bar.open_connection_dialog() and bar.open_safety_dialog()
        assert events == [True, True]
        monkeypatch.setattr(SafetyPolicyDialog, "exec", lambda dialog: W.QDialog.Rejected)
        assert not bar.open_safety_dialog() and events == [True, True]
        bar.profile_combo.addItem("missing", "missing")
        bar.profile_combo.setCurrentIndex(bar.profile_combo.findData("missing"))
        bar._on_profile_selected()
        assert state.endpoint_label == "configured" and state.interlock_tag is not None


def test_opcua_nested_browse_and_error_remain_visible(qtbot, monkeypatch):
    sim = OpcUaSimServer(plant_name="fopdt")
    sim.start()
    state = IndustrialConnectionState("opcua")
    dialog = OpcUaConnectionDialog(state)
    qtbot.addWidget(dialog)
    try:
        dialog.endpoint_edit.setText(sim.endpoint)
        assert dialog.test_connection()
        dialog._populate_tree(dialog._backend.browse(max_depth=3))
        from PySide6.QtCore import Qt

        assert dialog.tree.findItems("PV_Process", Qt.MatchRecursive | Qt.MatchExactly, 0)
        dialog._populate_tree(dialog._backend.browse(max_depth=1))
        parent = dialog.tree.findItems("PYDAQ_Plant", Qt.MatchExactly, 0)[0]

        def fail(*a, **kw):
            raise OSError("browse network unavailable")

        monkeypatch.setattr(dialog._backend, "browse", fail)
        dialog._expand(parent)
        assert "browse network unavailable" in dialog.conn_status.text()
    finally:
        dialog.reject()
        sim.stop()
