"""Industrial protocol dialogs, shared connection state, and built-in simulator launcher."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from pydaq.backends import (
    ConnectionProfile,
    SafeStopMode,
    SafeStopPolicy,
    TagSpec,
    list_profiles,
    load_profile,
    save_profile,
)


@dataclass
class IndustrialConnectionState:
    """Shared live connection + tag mapping state for an industrial family in the Workbench."""

    protocol: str
    profile_name: str = ""
    backend: Any = None
    endpoint_label: str = ""
    config_dict: dict[str, Any] = field(default_factory=dict)
    input_tags: list[TagSpec] = field(default_factory=list)
    output_tags: list[TagSpec] = field(default_factory=list)
    interlock_tag: TagSpec | None = None
    expected_ok: Any = False
    last_rtt_ms: float | None = None

    @property
    def is_connected(self) -> bool:
        return self.backend is not None and bool(getattr(self.backend, "is_connected", False))

    @property
    def primary_unit(self) -> str:
        for tag in (*self.input_tags, *self.output_tags):
            if tag.unit:
                return tag.unit
        return "eng"

    def set_connection(
        self,
        *,
        backend: Any,
        input_tags: list[TagSpec] | None = None,
        output_tags: list[TagSpec] | None = None,
        endpoint_label: str | None = None,
        config_dict: dict[str, Any] | None = None,
        profile_name: str | None = None,
    ) -> None:
        if self.backend is not None and self.backend is not backend:
            self.disconnect()
        self.backend = backend
        if endpoint_label is not None:
            self.endpoint_label = endpoint_label
        elif backend is not None:
            self.endpoint_label = backend.capabilities().endpoint
        if input_tags is not None:
            self.input_tags = list(input_tags)
        if output_tags is not None:
            self.output_tags = list(output_tags)
        if config_dict is not None:
            self.config_dict = dict(config_dict)
        if profile_name is not None:
            self.profile_name = profile_name

    def disconnect(self) -> None:
        backend, self.backend = self.backend, None
        if backend is not None:
            try:
                backend.disconnect()
            except Exception:
                pass
        self.last_rtt_ms = None


class IndustrialDeviceBar(W.QWidget):
    """Unified header connection bar replacing the serial/NI-DAQ combo for industrial protocols."""

    state_changed = C.Signal()

    def __init__(
        self,
        state: IndustrialConnectionState | None = None,
        parent: W.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state if state is not None else IndustrialConnectionState(protocol="opcua")
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.profile_combo = W.QComboBox(self)
        self.profile_combo.setMinimumWidth(130)
        self.profile_combo.setAccessibleName(f"{self.state.protocol.upper()} profile")
        self.configure_btn = W.QPushButton("Connect / Configure…", self)
        self.safety_btn = W.QPushButton("Safety…", self)
        self.safety_btn.setToolTip("Configure engineering limits, slew rate, and Safe-Stop policy")
        self.status_label = W.QLabel("Disconnected", self)
        self.status_label.setMinimumWidth(110)

        layout.addWidget(self.profile_combo)
        layout.addWidget(self.configure_btn)
        layout.addWidget(self.safety_btn)
        layout.addWidget(self.status_label)

        self.configure_btn.clicked.connect(self.open_connection_dialog)
        self.safety_btn.clicked.connect(self.open_safety_dialog)
        self.profile_combo.activated.connect(self._on_profile_selected)
        self.refresh_profiles()
        self.refresh_status()

    def refresh_profiles(self) -> None:
        with C.QSignalBlocker(self.profile_combo):
            self.profile_combo.clear()
            self.profile_combo.addItem("(Ad-hoc)", "")
            for prof in list_profiles(protocol=self.state.protocol):
                self.profile_combo.addItem(prof.name, prof.name)
            idx = self.profile_combo.findData(self.state.profile_name)
            if idx >= 0:
                self.profile_combo.setCurrentIndex(idx)

    def refresh_status(self) -> None:
        if self.state.is_connected:
            rtt = (
                f" ({self.state.last_rtt_ms:.0f} ms)" if self.state.last_rtt_ms is not None else ""
            )
            self.status_label.setText(f"Connected{rtt}")
            self.status_label.setStyleSheet("color: #0E6B4B; font-weight: 600;")
        else:
            self.status_label.setText("Disconnected")
            self.status_label.setStyleSheet("color: #7A4B12; font-weight: 600;")

    def _on_profile_selected(self) -> None:
        name = self.profile_combo.currentData()
        if not name:
            self.state.profile_name = ""
            self.state_changed.emit()
            return
        try:
            prof = load_profile(str(name))
        except Exception:
            return
        self.state.disconnect()
        lock = prof.interlock or {}
        self.state.interlock_tag = _lock_tag(lock.get("address", ""), prof.protocol, prof.inputs)
        self.state.expected_ok = lock.get("expected", False)
        self.refresh_status()
        self.state.profile_name = prof.name
        self.state.endpoint_label = prof.endpoint
        self.state.config_dict = dict(prof.settings)
        self.state.input_tags = list(prof.inputs)
        self.state.output_tags = list(prof.outputs)
        self.state_changed.emit()

    def open_connection_dialog(self) -> bool:
        dlg: W.QDialog
        if self.state.protocol == "opcua":
            dlg = OpcUaConnectionDialog(self.state, parent=self)
        else:
            dlg = ModbusConnectionDialog(self.state, parent=self)
        accepted = dlg.exec() == W.QDialog.Accepted
        self.refresh_profiles()
        self.refresh_status()
        if accepted:
            self.state_changed.emit()
        return accepted

    def open_safety_dialog(self) -> bool:
        dlg = SafetyPolicyDialog(self.state, parent=self)
        accepted = dlg.exec() == W.QDialog.Accepted
        if accepted:
            self.state_changed.emit()
        return accepted


def _lock_tag(address, protocol, inputs):
    if not address:
        return None
    for tag in inputs:
        if tag.address == address:
            return tag
    meta = (
        {"data_type": "uint16"}
        if protocol == "modbus" and address.lower().startswith(("hr:", "ir:"))
        else {}
    )
    return TagSpec("_interlock", address, "input", metadata=meta)


def _scalar(text):
    try:
        value = json.loads(text)
    except ValueError:
        return text
    if isinstance(value, (dict, list)) or value is None:
        raise ValueError("Enter a scalar value")
    return value


def _profile(state):
    lock = state.interlock_tag
    return ConnectionProfile(
        state.profile_name,
        state.protocol,
        state.endpoint_label,
        state.config_dict,
        state.input_tags,
        state.output_tags,
        {"address": lock.address, "expected": state.expected_ok} if lock else None,
    )


class _ConnectionDialog(W.QDialog):
    def _interlock_row(self, form):
        self.interlock_edit = W.QComboBox()
        self.interlock_edit.setEditable(True)
        self.interlock_edit.addItems(["", *(t.address for t in self.state.input_tags)])
        if self.state.interlock_tag:
            self.interlock_edit.setCurrentText(self.state.interlock_tag.address)
        form.addRow("Interlock tag", self.interlock_edit)

    def _discard(self):
        if self._backend is not None and self._backend is not self.state.backend:
            self._backend.disconnect()
            self._backend = None

    def reject(self):
        self._discard()
        super().reject()

    def accept(self):
        try:
            cfg = self._build_config()
            inputs, outputs = self._read_table_tags()
            tags = inputs + outputs
            if len({t.name for t in tags}) != len(tags):
                raise ValueError("Tag names must be unique")
            if (
                self._backend is not None
                and self._backend.config != cfg
                and not self.test_connection()
            ):
                return
            settings = asdict(cfg)
            settings.pop("password", None)
            endpoint = cfg.endpoint if self.state.protocol == "opcua" else cfg.endpoint_label()
            lock = _lock_tag(self.interlock_edit.currentText().strip(), self.state.protocol, inputs)
            if self._backend:
                self._backend.validate_tags(inputs + ([lock] if lock else []), outputs)
            candidate = replace(
                self.state,
                backend=self._backend,
                input_tags=inputs,
                output_tags=outputs,
                config_dict=settings,
                endpoint_label=endpoint,
                interlock_tag=lock,
                profile_name=self.profile_name_edit.text().strip(),
            )
            if candidate.profile_name:
                save_profile(_profile(candidate))
        except Exception as exc:
            self.conn_status.setText(str(exc))
            return
        if self.state.backend is not self._backend:
            self.state.disconnect()
        self.state.__dict__.update(vars(candidate))
        super().accept()


class OpcUaConnectionDialog(_ConnectionDialog):
    """Connect to an OPC UA server, browse its Address Space, and map PV/MV tags."""

    def __init__(
        self,
        state: IndustrialConnectionState | None = None,
        parent: W.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if state is None:
            state = IndustrialConnectionState(protocol="opcua")
        self.state = state
        self._backend: Any = state.backend if state.is_connected else None
        self._inspected: TagSpec | None = None
        self.inputs = list(state.input_tags)
        self.outputs = list(state.output_tags)
        self.setWindowTitle("OPC UA Connection & Tag Browser")
        self.resize(780, 520)

        root = W.QVBoxLayout(self)
        form = W.QFormLayout()
        self.endpoint_edit = W.QLineEdit(
            str(
                state.config_dict.get(
                    "endpoint", state.endpoint_label or "opc.tcp://127.0.0.1:4840"
                )
            )
        )
        self.security_combo = W.QComboBox()
        self.security_combo.addItems(
            ["None", "Basic256Sha256_Sign", "Basic256Sha256_SignAndEncrypt"]
        )
        self.username_edit = W.QLineEdit(str(state.config_dict.get("username", "") or ""))
        self.password_edit = W.QLineEdit(str(state.config_dict.get("password", "") or ""))
        self.password_edit.setEchoMode(W.QLineEdit.Password)
        self.profile_name_edit = W.QLineEdit(state.profile_name)

        form.addRow("Endpoint URL:", self.endpoint_edit)
        self.security_combo.setCurrentText(state.config_dict.get("security_policy", "None"))
        form.addRow("Security Policy:", self.security_combo)
        self.paths = {}
        for key, label in (
            ("cert_path", "Client certificate"),
            ("key_path", "Private key"),
            ("server_cert_path", "Server certificate"),
            ("namespace_uri", "Namespace URI"),
        ):
            self.paths[key] = W.QLineEdit(state.config_dict.get(key) or "")
            form.addRow(label, self.paths[key])
        self._interlock_row(form)
        form.addRow("Username (optional):", self.username_edit)
        form.addRow("Password (optional):", self.password_edit)
        form.addRow("Save Profile As:", self.profile_name_edit)
        root.addLayout(form)

        conn_row = W.QHBoxLayout()
        self.test_btn = W.QPushButton("Test Connection & Browse")
        self.conn_status = W.QLabel("Not connected")
        conn_row.addWidget(self.test_btn)
        conn_row.addWidget(self.conn_status, 1)
        root.addLayout(conn_row)

        split = W.QHBoxLayout()
        self.tree = W.QTreeWidget()
        self.tree.setHeaderLabels(["Browse Name", "NodeId"])
        split.addWidget(self.tree, 1)

        right = W.QVBoxLayout()
        self.inspect_label = W.QLabel("Select a node to inspect.")
        self.inspect_label.setWordWrap(True)
        self.add_input_btn = W.QPushButton("Add as Input (PV)")
        self.add_output_btn = W.QPushButton("Add as Output (MV)")
        self.add_input_btn.setEnabled(False)
        self.add_output_btn.setEnabled(False)
        self.mapped_list = W.QListWidget()
        self.node_edit = W.QLineEdit(placeholderText="Manual NodeId")
        self.node_edit.returnPressed.connect(lambda: self._inspect(self.node_edit.text()))
        inspect = W.QPushButton("Inspect NodeId", autoDefault=False)
        inspect.clicked.connect(lambda: self._inspect(self.node_edit.text()))
        right.addWidget(self.node_edit)
        right.addWidget(inspect)
        right.addWidget(self.inspect_label)
        right.addWidget(self.add_input_btn)
        right.addWidget(self.add_output_btn)
        right.addWidget(W.QLabel("Mapped Tags:"))
        right.addWidget(self.mapped_list, 1)
        remove = W.QPushButton("Remove")
        clear = W.QPushButton("Clear")
        right.addWidget(remove)
        right.addWidget(clear)
        remove.clicked.connect(self._remove)
        clear.clicked.connect(self._clear)
        self.tree.itemExpanded.connect(self._expand)
        split.addLayout(right, 1)
        root.addLayout(split, 1)

        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        root.addWidget(buttons)

        self.test_btn.clicked.connect(self.test_connection)
        self.tree.itemClicked.connect(self._on_tree_clicked)
        self.add_input_btn.clicked.connect(self.add_current_as_input)
        self.add_output_btn.clicked.connect(self.add_current_as_output)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._refresh_mapped_list()

    def _build_config(self) -> Any:
        from pydaq.backends.opcua_backend import OpcUaConfig

        user = self.username_edit.text().strip() or None
        pwd = self.password_edit.text() if user else None
        return OpcUaConfig(
            endpoint=self.endpoint_edit.text().strip(),
            security_policy=self.security_combo.currentText(),
            username=user,
            password=pwd,
            **{key: widget.text().strip() or None for key, widget in self.paths.items()},
        )

    def test_connection(self) -> bool:
        from pydaq.backends.opcua_backend import OpcUaBackend

        try:
            cfg = self._build_config()
            if self._backend is not None and self._backend is not self.state.backend:
                self._backend.disconnect()
            backend = OpcUaBackend(cfg)
            backend.connect()
            self._backend = backend
            self.conn_status.setText(f"Connected to {cfg.endpoint}")
            self._populate_tree(backend.browse(max_depth=1))
            return True
        except Exception as exc:
            self.conn_status.setText(f"Connection failed: {exc}")
            return False

    def _populate_tree(
        self, nodes: list[dict[str, Any]], parent: W.QTreeWidgetItem | None = None
    ) -> None:
        if parent is None:
            self.tree.clear()
        for node in nodes:
            item = W.QTreeWidgetItem(
                [str(node.get("browse_name", "")), str(node.get("node_id", ""))]
            )
            item.setData(0, C.Qt.UserRole, node.get("is_variable", False))
            if not node.get("is_variable"):
                item.setChildIndicatorPolicy(W.QTreeWidgetItem.ShowIndicator)
            if parent is None:
                self.tree.addTopLevelItem(item)
            else:
                parent.addChild(item)
            children = node.get("children") or []
            if children:
                self._populate_tree(children, parent=item)

    def _expand(self, item):
        if item.childCount() or not self._backend:
            return
        try:
            self._populate_tree(self._backend.browse(item.text(1)), item)
        except Exception as exc:
            self.conn_status.setText(str(exc))

    def _on_tree_clicked(self, item):
        if item.data(0, C.Qt.UserRole):
            self._inspect(item.text(1))

    def _inspect(self, addr):
        try:
            self.inspect_address(addr)
        except Exception as exc:
            self._inspected = None
            self.add_input_btn.setEnabled(False)
            self.add_output_btn.setEnabled(False)
            self.inspect_label.setText(str(exc))

    def _remove(self):
        i = self.mapped_list.currentRow()
        if i < 0:
            return
        if i < len(self.inputs):
            self.inputs.pop(i)
        else:
            self.outputs.pop(i - len(self.inputs))
        self._refresh_mapped_list()

    def _clear(self):
        self.inputs.clear()
        self.outputs.clear()
        self._refresh_mapped_list()

    def _read_table_tags(self):
        return list(self.inputs), list(self.outputs)

    def inspect_address(self, address: str) -> TagSpec:
        if self._backend is None:
            raise RuntimeError("Connect to an OPC UA server before inspecting tags.")
        spec = self._backend.inspect_tag(address)
        self._inspected = spec
        self.add_input_btn.setEnabled(True)
        self.add_output_btn.setEnabled(not spec.read_only)
        access = "Read-Only" if spec.read_only else "Read/Write"
        self.inspect_label.setText(
            f"Name: {spec.name}\nNodeId: {spec.address}\nAccess: {access}\n"
            f"Unit: {spec.unit or '—'} | Bounds: [{spec.min_eng}, {spec.max_eng}]"
        )
        self.node_edit.setText(address)
        try:
            reading = self._backend.read_sync([replace(spec, direction="input")])
            self.inspect_label.setText(
                self.inspect_label.text()
                + f"\nValue: {reading.values[spec.name]}  Quality: {reading.qualities[spec.name].value}"
            )
        except Exception as exc:
            self.inspect_label.setText(self.inspect_label.text() + f"\n{exc}")
        return spec

    def add_current_as_input(self) -> None:
        if self._inspected is None:
            return
        tag = replace(self._inspected, direction="input")
        if all(t.address != tag.address for t in self.inputs):
            self.inputs.append(tag)
        self._refresh_mapped_list()

    def add_current_as_output(self) -> None:
        if self._inspected is None or self._inspected.read_only:
            return
        low = self._inspected.min_eng if self._inspected.min_eng is not None else 0.0
        high = self._inspected.max_eng if self._inspected.max_eng is not None else 100.0
        tag = replace(
            self._inspected,
            direction="output",
            min_eng=low,
            max_eng=high,
            safe_stop=SafeStopPolicy(mode=SafeStopMode.HOLD),
        )
        if all(t.address != tag.address for t in self.outputs):
            self.outputs.append(tag)
        self._refresh_mapped_list()

    def _refresh_mapped_list(self) -> None:
        self.mapped_list.clear()
        for t in self.inputs:
            self.mapped_list.addItem(f"[PV] {t.name} ({t.address}) [{t.unit or 'eng'}]")
        for t in self.outputs:
            self.mapped_list.addItem(
                f"[MV] {t.name} ({t.address}) [{t.min_eng}..{t.max_eng} {t.unit or 'eng'}]"
            )


class ModbusConnectionDialog(_ConnectionDialog):
    """Configure Modbus TCP/RTU transport, edit register map, and verify live reads."""

    COLUMNS = (
        "Name",
        "Direction",
        "Address",
        "DataType",
        "Unit",
        "Scale",
        "Offset",
        "Min",
        "Max",
        "Live Value",
        "ByteOrder",
        "WordOrder",
    )

    def __init__(
        self,
        state: IndustrialConnectionState | None = None,
        parent: W.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if state is None:
            state = IndustrialConnectionState(protocol="modbus")
        self.state = state
        self._backend: Any = state.backend if state.is_connected else None
        self.setWindowTitle("Modbus TCP/RTU Connection & Register Map")
        self.resize(840, 520)

        root = W.QVBoxLayout(self)
        form = W.QFormLayout()
        self.transport_combo = W.QComboBox()
        self.transport_combo.addItems(["tcp", "rtu"])
        self.host_edit = W.QLineEdit(str(state.config_dict.get("host", "127.0.0.1")))
        self.port_spin = W.QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(int(state.config_dict.get("port", 5020)))
        self.serial_edit = W.QLineEdit(str(state.config_dict.get("serial_port", "") or ""))
        self.unit_id_spin = W.QSpinBox()
        self.unit_id_spin.setRange(0, 247)
        self.unit_id_spin.setValue(int(state.config_dict.get("unit_id", 1)))
        self.zero_based_check = W.QCheckBox("0-based register addressing")
        self.zero_based_check.setChecked(bool(state.config_dict.get("zero_based", True)))
        self.profile_name_edit = W.QLineEdit(state.profile_name)

        self.transport_combo.setCurrentText(state.config_dict.get("transport", "tcp"))
        form.addRow("Transport:", self.transport_combo)
        form.addRow("Host (TCP):", self.host_edit)
        form.addRow("Port (TCP):", self.port_spin)
        form.addRow("Serial Port (RTU):", self.serial_edit)
        self.baudrate_spin = W.QSpinBox(
            minimum=1, maximum=4000000, value=state.config_dict.get("baudrate", 9600)
        )
        self.parity_combo = W.QComboBox()
        self.parity_combo.addItems(["N", "E", "O"])
        self.parity_combo.setCurrentText(state.config_dict.get("parity", "N"))
        self.stopbits_spin = W.QSpinBox(
            minimum=1, maximum=2, value=state.config_dict.get("stopbits", 1)
        )
        self.bytesize_spin = W.QSpinBox(
            minimum=5, maximum=8, value=state.config_dict.get("bytesize", 8)
        )
        form.addRow("Baud rate", self.baudrate_spin)
        form.addRow("Parity", self.parity_combo)
        form.addRow("Stop bits", self.stopbits_spin)
        form.addRow("Data bits", self.bytesize_spin)

        def toggle(mode):
            for widget in (
                self.serial_edit,
                self.baudrate_spin,
                self.parity_combo,
                self.stopbits_spin,
                self.bytesize_spin,
            ):
                form.setRowVisible(widget, mode == "rtu")
            for widget in (self.host_edit, self.port_spin):
                form.setRowVisible(widget, mode == "tcp")

        self.transport_combo.currentTextChanged.connect(toggle)
        toggle(self.transport_combo.currentText())
        self._interlock_row(form)
        form.addRow("Unit ID:", self.unit_id_spin)
        form.addRow("", self.zero_based_check)
        form.addRow("Save Profile As:", self.profile_name_edit)
        root.addLayout(form)

        bar = W.QHBoxLayout()
        self.test_btn = W.QPushButton("Test Connection")
        self.add_row_btn = W.QPushButton("Add Register")
        self.test_read_btn = W.QPushButton("Test Read All")
        self.conn_status = W.QLabel("Not connected")
        bar.addWidget(self.test_btn)
        bar.addWidget(self.add_row_btn)
        remove = W.QPushButton("Remove register")
        remove.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        bar.addWidget(remove)
        bar.addWidget(self.test_read_btn)
        bar.addWidget(self.conn_status, 1)
        root.addLayout(bar)

        self.table = W.QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        root.addWidget(self.table, 1)

        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        root.addWidget(buttons)

        self.test_btn.clicked.connect(self.test_connection)
        self.add_row_btn.clicked.connect(lambda: self.add_register_row())
        self.test_read_btn.clicked.connect(self.test_read_all)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        for tag in (*state.input_tags, *state.output_tags):
            self.add_register_row(
                name=tag.name,
                direction=tag.direction,
                address=tag.address,
                data_type=str(tag.metadata.get("data_type", "float32")),
                unit=tag.unit,
                scale=tag.scale,
                offset=tag.offset,
                min_eng=tag.min_eng,
                max_eng=tag.max_eng,
                original=tag,
            )

    def _build_config(self) -> Any:
        from pydaq.backends.modbus_backend import ModbusConfig

        transport = self.transport_combo.currentText()
        return ModbusConfig(
            transport=transport,
            baudrate=self.baudrate_spin.value(),
            bytesize=self.bytesize_spin.value(),
            parity=self.parity_combo.currentText(),
            stopbits=self.stopbits_spin.value(),
            host=self.host_edit.text().strip() or "127.0.0.1",
            port=int(self.port_spin.value()),
            serial_port=self.serial_edit.text().strip() or None,
            unit_id=int(self.unit_id_spin.value()),
            zero_based=self.zero_based_check.isChecked(),
        )

    def test_connection(self) -> bool:
        from pydaq.backends.modbus_backend import ModbusBackend

        try:
            cfg = self._build_config()
            if self._backend is not None and self._backend is not self.state.backend:
                self._backend.disconnect()
            backend = ModbusBackend(cfg)
            backend.connect()
            self._backend = backend
            self.conn_status.setText(f"Connected to {cfg.endpoint_label()}")
            return True
        except Exception as exc:
            self.conn_status.setText(f"Connection failed: {exc}")
            return False

    def add_register_row(
        self,
        *,
        name: str = "PV_1",
        direction: str = "input",
        address: str = "ir:10",
        data_type: str = "float32",
        unit: str = "%",
        scale: float = 1.0,
        offset: float = 0.0,
        min_eng: float | None = 0.0,
        max_eng: float | None = 100.0,
        original=None,
    ) -> int:
        row_idx = self.table.rowCount()
        self.table.insertRow(row_idx)
        cells = [
            name,
            direction,
            address,
            data_type,
            unit,
            str(scale),
            str(offset),
            "" if min_eng is None else str(min_eng),
            "" if max_eng is None else str(max_eng),
            "—",
            *(
                (original.metadata if original else {}).get(key, "big")
                for key in ("byte_order", "word_order")
            ),
        ]
        for col, text in enumerate(cells):
            self.table.setItem(row_idx, col, W.QTableWidgetItem(text))
        self.table.item(row_idx, 0).setData(C.Qt.UserRole, original)
        return row_idx

    def _read_table_tags(self) -> tuple[list[TagSpec], list[TagSpec]]:
        inputs: list[TagSpec] = []
        outputs: list[TagSpec] = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            direction = (self.table.item(r, 1).text() if self.table.item(r, 1) else "input").strip()
            direction = direction.lower()
            if direction not in ("input", "output"):
                raise ValueError("Direction must be input or output")
            previous = self.table.item(r, 0).data(C.Qt.UserRole)
            address = (self.table.item(r, 2).text() if self.table.item(r, 2) else "").strip()
            if not name or not address:
                continue
            data_type = (
                self.table.item(r, 3).text() if self.table.item(r, 3) else "float32"
            ).strip() or "float32"
            unit = (self.table.item(r, 4).text() if self.table.item(r, 4) else "").strip()
            scale = float(self.table.item(r, 5).text() or 1.0)
            offset = float(self.table.item(r, 6).text() or 0.0)
            min_txt = (self.table.item(r, 7).text() if self.table.item(r, 7) else "").strip()
            max_txt = (self.table.item(r, 8).text() if self.table.item(r, 8) else "").strip()
            min_eng = float(min_txt) if min_txt else (0.0 if direction == "output" else None)
            max_eng = float(max_txt) if max_txt else (100.0 if direction == "output" else None)
            tag = TagSpec(
                name=name,
                address=address,
                direction="output" if direction == "output" else "input",
                unit=unit,
                scale=scale,
                offset=offset,
                min_eng=min_eng,
                max_eng=max_eng,
                safe_stop=previous.safe_stop if previous else SafeStopPolicy(),
                max_slew_rate=previous.max_slew_rate if previous else None,
                metadata={
                    **(previous.metadata if previous else {}),
                    "data_type": data_type,
                    "byte_order": self.table.item(r, 10).text().strip().lower(),
                    "word_order": self.table.item(r, 11).text().strip().lower(),
                },
            )
            (outputs if tag.direction == "output" else inputs).append(tag)
        from pydaq.backends.modbus_backend import ModbusBackend

        ModbusBackend(self._build_config()).validate_tags(inputs, outputs)
        return inputs, outputs

    def test_read_all(self):
        try:
            return self._test_read()
        except Exception as exc:
            self.conn_status.setText(str(exc))
            return {}

    def _test_read(self) -> dict[str, float]:
        if self._backend is None and not self.test_connection():
            return {}
        inputs, outputs = self._read_table_tags()
        all_tags = [replace(t, direction="input") for t in (*inputs, *outputs)]
        if not all_tags:
            return {}
        reading = self._backend.read_sync(all_tags)
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            if name in reading.values:
                self.table.setItem(r, 9, W.QTableWidgetItem(f"{reading.values[name]:.4g}"))
        return dict(reading.values)


class SafetyPolicyDialog(W.QDialog):
    """Edit per-actuator engineering limits, slew-rate ceiling, and SafeStopPolicy."""

    def __init__(
        self,
        state: IndustrialConnectionState | None = None,
        parent: W.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if state is None:
            state = IndustrialConnectionState(protocol="opcua")
        self.state = state
        self.setWindowTitle("Industrial Safety & Safe-Stop Policy")
        self.resize(680, 360)

        root = W.QVBoxLayout(self)
        self.min_spins: list[W.QDoubleSpinBox] = []
        self.max_spins: list[W.QDoubleSpinBox] = []
        self.slew_spins: list[W.QDoubleSpinBox] = []
        self.mode_combos: list[W.QComboBox] = []
        self.mode_addresses = []
        self.release_values = []
        self.validation = W.QLabel()
        root.addWidget(self.validation)
        self.lock_edit = W.QLineEdit(state.interlock_tag.address if state.interlock_tag else "")
        self.expected_edit = W.QLineEdit(json.dumps(state.expected_ok))
        locks = W.QFormLayout()
        locks.addRow("Safety interlock tag", self.lock_edit)
        locks.addRow("Expected OK value", self.expected_edit)
        root.addLayout(locks)
        self.safe_val_spins: list[W.QDoubleSpinBox] = []

        if not state.output_tags:
            root.addWidget(W.QLabel("No output (MV) tags mapped yet."))
        else:
            grid = W.QGridLayout()
            for col, title in enumerate(
                (
                    "Tag",
                    "Min Eng",
                    "Max Eng",
                    "Max Slew (/s)",
                    "Safe-Stop Mode",
                    "Safe Value",
                    "Mode tag address",
                    "Release value",
                )
            ):
                grid.addWidget(W.QLabel(title), 0, col)
            for idx, tag in enumerate(state.output_tags, start=1):
                grid.addWidget(W.QLabel(f"{tag.name} ({tag.unit or 'eng'})"), idx, 0)
                min_sp = W.QDoubleSpinBox()
                min_sp.setRange(-1e6, 1e6)
                min_sp.setValue(tag.min_eng if tag.min_eng is not None else 0.0)
                max_sp = W.QDoubleSpinBox()
                max_sp.setRange(-1e6, 1e6)
                max_sp.setValue(tag.max_eng if tag.max_eng is not None else 100.0)
                slew_sp = W.QDoubleSpinBox()
                slew_sp.setRange(0.0, 1e6)
                slew_sp.setSpecialValueText("Unlimited")
                slew_sp.setValue(tag.max_slew_rate or 0.0)
                mode_cb = W.QComboBox()
                for m in SafeStopMode:
                    mode_cb.addItem(m.value, m.value)
                mode_cb.setCurrentIndex(mode_cb.findData(tag.safe_stop.mode.value))
                safe_sp = W.QDoubleSpinBox()
                safe_sp.setRange(-1e6, 1e6)
                safe_sp.setValue(tag.safe_stop.safe_value or 0.0)

                grid.addWidget(min_sp, idx, 1)
                grid.addWidget(max_sp, idx, 2)
                grid.addWidget(slew_sp, idx, 3)
                grid.addWidget(mode_cb, idx, 4)
                grid.addWidget(safe_sp, idx, 5)

                addr = W.QLineEdit(tag.safe_stop.mode_tag_address or "")
                value = tag.safe_stop.release_mode_value
                release = W.QLineEdit(json.dumps(value) if value is not None else "")
                self.mode_addresses.append(addr)
                self.release_values.append(release)
                grid.addWidget(addr, idx, 6)
                grid.addWidget(release, idx, 7)

                def toggle(mode, box=safe_sp, a=addr, v=release):
                    box.setEnabled(mode != "hold")
                    a.setEnabled(mode == "release_mode")
                    v.setEnabled(mode == "release_mode")

                mode_cb.currentTextChanged.connect(toggle)
                toggle(mode_cb.currentText())
                self.min_spins.append(min_sp)
                self.max_spins.append(max_sp)
                self.slew_spins.append(slew_sp)
                self.mode_combos.append(mode_cb)
                self.safe_val_spins.append(safe_sp)
            root.addLayout(grid)

        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        root.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

    def accept(self) -> None:
        try:
            self._apply_policy()
        except (ValueError, OSError, TypeError) as exc:
            self.validation.setText(str(exc))
            return
        super().accept()

    def _apply_policy(self):
        updated: list[TagSpec] = []
        for idx, tag in enumerate(self.state.output_tags):
            mode = SafeStopMode(self.mode_combos[idx].currentData())
            slew = self.slew_spins[idx].value()
            safe_val = (
                self.safe_val_spins[idx].value()
                if mode in (SafeStopMode.SAFE_VALUE, SafeStopMode.RELEASE_MODE)
                else None
            )
            updated.append(
                replace(
                    tag,
                    min_eng=self.min_spins[idx].value(),
                    max_eng=self.max_spins[idx].value(),
                    max_slew_rate=slew if slew > 0.0 else None,
                    safe_stop=replace(
                        tag.safe_stop,
                        mode=mode,
                        safe_value=safe_val,
                        mode_tag_address=self.mode_addresses[idx].text().strip() or None,
                        release_mode_value=_scalar(self.release_values[idx].text())
                        if self.release_values[idx].text().strip()
                        else None,
                    ),
                )
            )
        lock = _lock_tag(self.lock_edit.text().strip(), self.state.protocol, self.state.input_tags)
        state = replace(
            self.state,
            output_tags=updated,
            interlock_tag=lock,
            expected_ok=_scalar(self.expected_edit.text()),
        )
        if state.profile_name:
            save_profile(_profile(state))
        self.state.__dict__.update(vars(state))


class IndustrialSimulatorsDialog(W.QDialog):
    """Built-in launcher for local OPC UA and Modbus TCP simulated plants."""

    def __init__(self, workbench: Any = None, parent: W.QWidget | None = None) -> None:
        super().__init__(parent)
        self.workbench = workbench
        self.opcua_server: Any = None
        self.modbus_server: Any = None
        self._attached_backends: dict[str, Any] = {}
        self.setWindowTitle("PYDAQ Industrial Simulators (OPC UA & Modbus TCP)")
        self.resize(560, 290)

        root = W.QVBoxLayout(self)
        plant_row = W.QHBoxLayout()
        plant_row.addWidget(W.QLabel("Dynamic Plant Model:"))
        self.plant_combo = W.QComboBox()
        self.plant_combo.addItems(["fopdt", "two_tank", "thermal"])
        plant_row.addWidget(self.plant_combo, 1)
        root.addLayout(plant_row)

        # OPC UA section
        opc_box = W.QGroupBox("OPC UA Simulated Server")
        opc_lay = W.QHBoxLayout(opc_box)
        self.opcua_endpoint_edit = W.QLineEdit("Stopped")
        self.opcua_endpoint_edit.setReadOnly(True)
        self.opcua_start_btn = W.QPushButton("Start OPC UA")
        self.opcua_use_btn = W.QPushButton("Use in Workbench")
        self.opcua_use_btn.setEnabled(False)
        opc_lay.addWidget(self.opcua_endpoint_edit, 1)
        opc_lay.addWidget(self.opcua_start_btn)
        opc_lay.addWidget(self.opcua_use_btn)
        root.addWidget(opc_box)

        # Modbus section
        mb_box = W.QGroupBox("Modbus TCP Simulated Server")
        mb_lay = W.QHBoxLayout(mb_box)
        self.modbus_endpoint_edit = W.QLineEdit("Stopped")
        self.modbus_endpoint_edit.setReadOnly(True)
        self.modbus_start_btn = W.QPushButton("Start Modbus")
        self.modbus_use_btn = W.QPushButton("Use in Workbench")
        self.modbus_use_btn.setEnabled(False)
        mb_lay.addWidget(self.modbus_endpoint_edit, 1)
        mb_lay.addWidget(self.modbus_start_btn)
        mb_lay.addWidget(self.modbus_use_btn)
        root.addWidget(mb_box)

        stop_btn = W.QPushButton("Stop All Simulators")
        root.addWidget(stop_btn)

        self.opcua_start_btn.clicked.connect(self.start_opcua)
        self.opcua_use_btn.clicked.connect(self.use_opcua_in_workbench)
        self.modbus_start_btn.clicked.connect(self.start_modbus)
        self.modbus_use_btn.clicked.connect(self.use_modbus_in_workbench)
        stop_btn.clicked.connect(self.stop_all)

    def start_opcua(self) -> str:
        from pydaq.industrial_sim.opcua_server import OpcUaSimServer

        if self.opcua_server is not None:
            self._detach_backend("opcua")
            self.opcua_server.stop()
        srv = OpcUaSimServer(
            plant_name=self.plant_combo.currentText(), port=0, update_period_s=0.05
        )
        endpoint = srv.start()
        self.opcua_server = srv
        self.opcua_endpoint_edit.setText(endpoint)
        self.opcua_use_btn.setEnabled(True)
        return endpoint

    def start_modbus(self) -> tuple[str, int]:
        from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer

        if self.modbus_server is not None:
            self._detach_backend("modbus")
            self.modbus_server.stop()
        srv = ModbusTcpSimServer(
            plant_name=self.plant_combo.currentText(), port=0, update_period_s=0.05
        )
        host, port = srv.start()
        self.modbus_server = srv
        self.modbus_endpoint_edit.setText(f"{host}:{port}")
        self.modbus_use_btn.setEnabled(True)
        return host, port

    def use_opcua_in_workbench(self) -> None:
        from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig

        if self.opcua_server is None or self.workbench is None:
            return
        srv = self.opcua_server
        backend = OpcUaBackend(OpcUaConfig(endpoint=srv.endpoint, request_timeout_s=5.0))
        backend.connect()
        in_tags = [
            TagSpec(
                name=name,
                address=srv.node_ids[name],
                direction="input",
                unit=unit,
                min_eng=float(lo),
                max_eng=float(hi),
            )
            for name, (unit, lo, hi) in srv.plant.output_specs.items()
            if name in srv.node_ids
        ]
        out_tags = [
            TagSpec(
                name=name,
                address=srv.node_ids[name],
                direction="output",
                unit=unit,
                min_eng=float(lo),
                max_eng=float(hi),
                safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
            )
            for name, (unit, lo, hi) in srv.plant.input_specs.items()
            if name in srv.node_ids
        ]
        state = self.workbench.industrial_states["opcua"]
        state.set_connection(
            backend=backend,
            input_tags=in_tags,
            output_tags=out_tags,
            endpoint_label=srv.endpoint,
            config_dict={"endpoint": srv.endpoint},
            profile_name="",
        )
        state.interlock_tag = TagSpec("Interlock_Trip", srv.node_ids["Interlock_Trip"], "input")
        state.expected_ok = False
        self.workbench.industrial_bars["opcua"].refresh_profiles()
        self._attached_backends["opcua"] = backend
        self.workbench.industrial_bars["opcua"].refresh_status()
        self.workbench.family.setCurrentIndex(self.workbench.family.findData("opcua"))
        self.workbench.sync()

    def use_modbus_in_workbench(self) -> None:
        from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig

        if self.modbus_server is None or self.workbench is None:
            return
        srv = self.modbus_server
        backend = ModbusBackend(ModbusConfig(host=srv.host, port=srv.port))
        backend.connect()

        def mapped(specs, area, direction):
            return [
                TagSpec(
                    name,
                    f"{area}:{10 + i * 2}",
                    direction,
                    unit=unit,
                    min_eng=lo,
                    max_eng=hi,
                    safe_stop=SafeStopPolicy(SafeStopMode.SAFE_VALUE, lo)
                    if direction == "output"
                    else SafeStopPolicy(),
                    metadata={"data_type": "float32", "word_order": "little" if i else "big"},
                )
                for i, (name, (unit, lo, hi)) in enumerate(specs.items())
            ]

        in_tags = mapped(srv.plant.output_specs, "ir", "input")
        out_tags = mapped(srv.plant.input_specs, "hr", "output")
        state = self.workbench.industrial_states["modbus"]
        state.set_connection(
            backend=backend,
            input_tags=in_tags,
            output_tags=out_tags,
            endpoint_label=f"modbus-tcp://{srv.host}:{srv.port}",
            config_dict={"transport": "tcp", "host": srv.host, "port": srv.port},
            profile_name="",
        )
        state.interlock_tag = TagSpec("Interlock_Trip", "di:0", "input")
        state.expected_ok = False
        self.workbench.industrial_bars["modbus"].refresh_profiles()
        self._attached_backends["modbus"] = backend
        self.workbench.industrial_bars["modbus"].refresh_status()
        self.workbench.family.setCurrentIndex(self.workbench.family.findData("modbus"))
        self.workbench.sync()

    def reject(self):
        self.stop_all()
        super().reject()

    def _detach_backend(self, protocol: str) -> None:
        backend = self._attached_backends.pop(protocol, None)
        if backend is None or self.workbench is None:
            return
        state = self.workbench.industrial_states[protocol]
        if state.backend is backend:
            state.disconnect()
            self.workbench.industrial_bars[protocol].refresh_status()
            self.workbench.sync()

    def stop_all(self) -> None:
        self._detach_backend("opcua")
        self._detach_backend("modbus")
        if self.opcua_server is not None:
            self.opcua_server.stop()
            self.opcua_server = None
            self.opcua_endpoint_edit.setText("Stopped")
            self.opcua_use_btn.setEnabled(False)
        if self.modbus_server is not None:
            self.modbus_server.stop()
            self.modbus_server = None
            self.modbus_endpoint_edit.setText("Stopped")
            self.modbus_use_btn.setEnabled(False)
