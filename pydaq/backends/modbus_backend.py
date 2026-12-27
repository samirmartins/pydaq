"""Modbus TCP and RTU backend for PYDAQ powered by ``pymodbus``.

Supports all 4 Modbus areas (holding, input, coil, discrete), 7 data types,
4 byte/word endianness orders (ABCD, CDAB, BADC, DCBA), contiguous block
coalescing, atomic FC16 multi-register writes, and RS-485 bus locking.
"""

from __future__ import annotations

import inspect
import struct
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydaq.backends.types import (
    DeviceCapabilities,
    QualityCode,
    SafeStopMode,
    SampleReading,
    TagSpec,
)

AreaType = Literal["holding", "input", "coil", "discrete"]
DataType = Literal["uint16", "int16", "uint32", "int32", "float32", "float64", "bool"]
OrderType = Literal["big", "little"]

_AREA_ALIASES: dict[str, AreaType] = {
    "hr": "holding",
    "holding": "holding",
    "ir": "input",
    "input": "input",
    "coil": "coil",
    "co": "coil",
    "di": "discrete",
    "discrete": "discrete",
}

_STRUCT_SPECS: dict[str, tuple[int, str]] = {
    "uint16": (1, "H"),
    "int16": (1, "h"),
    "uint32": (2, "I"),
    "int32": (2, "i"),
    "float32": (2, "f"),
    "float64": (4, "d"),
    "bool": (1, "?"),
}

_INT_LIMITS: dict[str, tuple[int, int]] = {
    "uint16": (0, 65535),
    "int16": (-32768, 32767),
    "uint32": (0, 4294967295),
    "int32": (-2147483648, 2147483647),
}


@dataclass(frozen=True)
class ModbusConfig:
    """Connection configuration for Modbus TCP or Modbus RTU (serial)."""

    transport: Literal["tcp", "rtu"] = "tcp"
    host: str = "127.0.0.1"
    port: int = 502
    serial_port: str | None = None
    baudrate: int = 9600
    bytesize: int = 8
    parity: Literal["N", "E", "O"] = "N"
    stopbits: int = 1
    unit_id: int = 1
    timeout_s: float = 1.5
    retries: int = 1
    zero_based: bool = True
    max_batch_gap: int = 4

    def __post_init__(self) -> None:
        if not (0 <= self.unit_id <= 247):
            raise ValueError(f"[PYDAQ] Modbus unit_id must be in 0..247, got {self.unit_id}.")
        if self.transport == "rtu" and not self.serial_port:
            raise ValueError("[PYDAQ] Modbus RTU transport requires serial_port.")

    def endpoint_label(self) -> str:
        if self.transport == "rtu":
            return f"modbus-rtu://{self.serial_port}@{self.baudrate} (unit {self.unit_id})"
        return f"modbus-tcp://{self.host}:{self.port} (unit {self.unit_id})"


@dataclass(frozen=True)
class ModbusRegisterSpec:
    """Parsed Modbus register location and binary encoding descriptor."""

    area: AreaType
    address: int
    data_type: DataType = "float32"
    word_order: OrderType = "big"
    byte_order: OrderType = "big"


def register_count(data_type: DataType) -> int:
    """Return number of 16-bit registers (or coils) required by ``data_type``."""
    if data_type not in _STRUCT_SPECS:
        raise ValueError(f"[PYDAQ] Unsupported Modbus data_type: {data_type!r}.")
    return _STRUCT_SPECS[data_type][0]


def encode_registers(
    value: float,
    data_type: DataType,
    *,
    byte_order: OrderType = "big",
    word_order: OrderType = "big",
) -> list[int]:
    """Encode a numeric value into 16-bit Modbus register integers."""
    n_regs = register_count(data_type)
    if data_type == "bool":
        return [1 if bool(value) else 0]
    fmt = _STRUCT_SPECS[data_type][1]
    if data_type in _INT_LIMITS:
        iv = int(round(value))
        lo, hi = _INT_LIMITS[data_type]
        if iv < lo or iv > hi:
            raise ValueError(f"[PYDAQ] Value {iv} out of range [{lo}, {hi}] for {data_type}.")
        raw_bytes = struct.pack(f">{fmt}", iv)
    else:
        raw_bytes = struct.pack(f">{fmt}", float(value))

    words: list[int] = []
    for i in range(n_regs):
        pair = raw_bytes[2 * i : 2 * i + 2]
        if byte_order == "little":
            pair = pair[::-1]
        words.append(int.from_bytes(pair, "big"))
    if word_order == "little" and n_regs > 1:
        words.reverse()
    return words


def decode_registers(
    registers: Sequence[int],
    data_type: DataType,
    *,
    byte_order: OrderType = "big",
    word_order: OrderType = "big",
) -> float:
    """Decode 16-bit Modbus register integers into a Python float."""
    n_regs = register_count(data_type)
    if len(registers) != n_regs:
        raise ValueError(
            f"[PYDAQ] Expected {n_regs} registers for {data_type}, got {len(registers)}."
        )
    if data_type == "bool":
        return 1.0 if bool(registers[0]) else 0.0
    words = [int(r) & 0xFFFF for r in registers]
    if word_order == "little" and n_regs > 1:
        words.reverse()
    chunks = bytearray()
    for w in words:
        pair = w.to_bytes(2, "big")
        if byte_order == "little":
            pair = pair[::-1]
        chunks.extend(pair)
    fmt = _STRUCT_SPECS[data_type][1]
    return float(struct.unpack(f">{fmt}", bytes(chunks))[0])


def register_spec_from_tag(tag: TagSpec, *, zero_based: bool = True) -> ModbusRegisterSpec:
    """Parse ``TagSpec.address`` (e.g. ``'hr:10'``, ``'ir:0'``, ``'coil:0'``, ``'di:0'``)."""
    parts = tag.address.strip().split(":", 1)
    if len(parts) != 2 or parts[0].lower() not in _AREA_ALIASES:
        raise ValueError(
            f"[PYDAQ] Invalid Modbus address {tag.address!r} for tag {tag.name!r}. "
            "Expected '<area>:<address>' where area is hr, ir, coil, or di."
        )
    area = _AREA_ALIASES[parts[0].lower()]
    raw_addr = int(parts[1])
    addr = raw_addr if zero_based else max(0, raw_addr - 1)
    default_dtype: DataType = "bool" if area in ("coil", "discrete") else "float32"
    dtype: DataType = tag.metadata.get("data_type", default_dtype)
    word_order: OrderType = tag.metadata.get("word_order", "big")
    byte_order: OrderType = tag.metadata.get("byte_order", "big")
    register_count(dtype)
    return ModbusRegisterSpec(
        area=area, address=addr, data_type=dtype, word_order=word_order, byte_order=byte_order
    )


def plan_register_reads(
    items: Sequence[tuple[str, ModbusRegisterSpec]],
    *,
    max_batch_gap: int = 4,
    max_block_size: int = 125,
) -> list[tuple[AreaType, int, int, list[tuple[str, ModbusRegisterSpec]]]]:
    """Group nearby registers in the same Modbus area into contiguous batch reads."""
    by_area: dict[AreaType, list[tuple[str, ModbusRegisterSpec]]] = {}
    for name, spec in items:
        by_area.setdefault(spec.area, []).append((name, spec))

    batches: list[tuple[AreaType, int, int, list[tuple[str, ModbusRegisterSpec]]]] = []
    for area, group in by_area.items():
        ordered = sorted(group, key=lambda pair: pair[1].address)
        cur_start = ordered[0][1].address
        cur_end = cur_start + register_count(ordered[0][1].data_type)
        cur_items: list[tuple[str, ModbusRegisterSpec]] = [ordered[0]]
        for name, spec in ordered[1:]:
            span_end = spec.address + register_count(spec.data_type)
            gap = spec.address - cur_end
            if gap <= max_batch_gap and (max(cur_end, span_end) - cur_start) <= max_block_size:
                cur_end = max(cur_end, span_end)
                cur_items.append((name, spec))
            else:
                batches.append((area, cur_start, cur_end - cur_start, cur_items))
                cur_start = spec.address
                cur_end = span_end
                cur_items = [(name, spec)]
        batches.append((area, cur_start, cur_end - cur_start, cur_items))
    return batches


def _unit_kwarg(fn: Any, unit_id: int) -> dict[str, int]:
    """Return ``device_id`` (pymodbus >= 3.10) or ``slave`` (pymodbus 3.6–3.9)."""
    params = inspect.signature(fn).parameters
    return {"device_id": unit_id} if "device_id" in params else {"slave": unit_id}


class ModbusBackend:
    """Synchronous, thread-safe ``DeviceBackend`` for Modbus TCP and Modbus RTU."""

    def __init__(self, config: ModbusConfig) -> None:
        self.config = config
        self._client: Any = None
        self._connected = False
        self._origin_s: float = time.perf_counter()
        self._lock = threading.RLock()

    @property
    def is_connected(self) -> bool:
        return self._connected

    def capabilities(self) -> DeviceCapabilities:
        is_rtu = self.config.transport == "rtu"
        return DeviceCapabilities(
            protocol="modbus_rtu" if is_rtu else "modbus_tcp",
            endpoint=self.config.endpoint_label(),
            supports_browse=False,
            supports_subscription=False,
            supports_source_timestamps=False,
            supports_quality_codes=False,
            recommended_min_ts_s=0.15 if is_rtu else 0.05,
            engineering_units_native=True,
        )

    def connect(self) -> None:
        with self._lock:
            if self._connected:
                return
            from pymodbus.client import ModbusSerialClient, ModbusTcpClient

            if self.config.transport == "rtu":
                assert self.config.serial_port is not None
                client: Any = ModbusSerialClient(
                    port=self.config.serial_port,
                    baudrate=self.config.baudrate,
                    bytesize=self.config.bytesize,
                    parity=self.config.parity,
                    stopbits=self.config.stopbits,
                    timeout=self.config.timeout_s,
                    retries=self.config.retries,
                )
            else:
                client = ModbusTcpClient(
                    host=self.config.host,
                    port=self.config.port,
                    timeout=self.config.timeout_s,
                    retries=self.config.retries,
                )
            if not client.connect():
                raise ConnectionError(
                    f"[PYDAQ] Could not connect to {self.config.endpoint_label()}."
                )
            self._client = client
            self._connected = True
            self._origin_s = time.perf_counter()

    def disconnect(self) -> None:
        with self._lock:
            client, self._client = self._client, None
            self._connected = False
            if client is not None:
                client.close()

    def _require_client(self) -> Any:
        if not self._connected or self._client is None:
            raise RuntimeError("[PYDAQ] ModbusBackend is not connected. Call connect() first.")
        return self._client

    def browse(
        self, parent_address: str | None = None, *, max_depth: int = 1
    ) -> list[dict[str, Any]]:
        return []

    def inspect_tag(self, address: str) -> TagSpec:
        dummy = TagSpec(name=address, address=address, direction="input")
        spec = register_spec_from_tag(dummy, zero_based=self.config.zero_based)
        writable = spec.area in ("holding", "coil")
        return TagSpec(
            name=address,
            address=address,
            direction="output" if writable else "input",
            read_only=not writable,
            metadata={"data_type": spec.data_type, "area": spec.area},
        )

    def validate_tags(self, inputs: Sequence[TagSpec], outputs: Sequence[TagSpec]) -> None:
        for tag in inputs:
            register_spec_from_tag(tag, zero_based=self.config.zero_based)
        for tag in outputs:
            spec = register_spec_from_tag(tag, zero_based=self.config.zero_based)
            if spec.area in ("input", "discrete"):
                raise ValueError(
                    f"[PYDAQ] Modbus area {spec.area!r} is read-only and cannot be used "
                    f"for output tag {tag.name!r}."
                )

    def pre_experiment(
        self, inputs: Sequence[TagSpec], outputs: Sequence[TagSpec]
    ) -> dict[str, float]:
        self._origin_s = time.perf_counter()
        self.validate_tags(inputs, outputs)
        if not outputs:
            return {}
        out_as_inputs = [
            TagSpec(
                name=t.name,
                address=t.address,
                direction="input",
                scale=t.scale,
                offset=t.offset,
                metadata=dict(t.metadata),
            )
            for t in outputs
        ]
        return dict(self.read_sync(out_as_inputs).values)

    def _read_area(self, client: Any, area: AreaType, start: int, count: int) -> list[int]:
        readers = {
            "holding": client.read_holding_registers,
            "input": client.read_input_registers,
            "coil": client.read_coils,
            "discrete": client.read_discrete_inputs,
        }
        fn = readers[area]
        resp = fn(start, count=count, **_unit_kwarg(fn, self.config.unit_id))
        if resp.isError():
            raise OSError(f"[PYDAQ] Modbus read error ({area}@{start}, count={count}): {resp}")
        if area in ("coil", "discrete"):
            return [1 if b else 0 for b in resp.bits[:count]]
        return list(resp.registers[:count])

    def read_sync(self, inputs: Sequence[TagSpec]) -> SampleReading:
        with self._lock:
            client = self._require_client()
            if not inputs:
                return SampleReading(values={}, host_time_s=time.perf_counter() - self._origin_s)
            tag_map = {t.name: t for t in inputs}
            specs = [
                (t.name, register_spec_from_tag(t, zero_based=self.config.zero_based))
                for t in inputs
            ]
            batches = plan_register_reads(specs, max_batch_gap=self.config.max_batch_gap)
            values: dict[str, float] = {}
            qualities: dict[str, QualityCode] = {}
            t0 = time.perf_counter()
            for area, start, count, items in batches:
                raw_block = self._read_area(client, area, start, count)
                for name, spec in items:
                    off = spec.address - start
                    n_reg = register_count(spec.data_type)
                    raw_val = decode_registers(
                        raw_block[off : off + n_reg],
                        spec.data_type,
                        byte_order=spec.byte_order,
                        word_order=spec.word_order,
                    )
                    values[name] = tag_map[name].to_engineering(raw_val)
                    qualities[name] = QualityCode.GOOD
            t1 = time.perf_counter()
            return SampleReading(
                values=values,
                host_time_s=t1 - self._origin_s,
                source_times_s={t.name: None for t in inputs},
                qualities=qualities,
                rtt_s=t1 - t0,
            )

    def _write_single_spec(self, client: Any, spec: ModbusRegisterSpec, raw_val: float) -> None:
        if spec.area == "coil":
            fn = client.write_coil
            resp = fn(spec.address, bool(raw_val), **_unit_kwarg(fn, self.config.unit_id))
        else:
            regs = encode_registers(
                raw_val,
                spec.data_type,
                byte_order=spec.byte_order,
                word_order=spec.word_order,
            )
            if len(regs) == 1:
                fn = client.write_register
                resp = fn(spec.address, regs[0], **_unit_kwarg(fn, self.config.unit_id))
            else:
                fn = client.write_registers
                resp = fn(spec.address, regs, **_unit_kwarg(fn, self.config.unit_id))
        if resp.isError():
            raise OSError(f"[PYDAQ] Modbus write error ({spec.area}@{spec.address}): {resp}")

    def write_sync(self, outputs: Sequence[TagSpec], values: Mapping[str, float]) -> float:
        with self._lock:
            client = self._require_client()
            t0 = time.perf_counter()
            for tag in outputs:
                if tag.name not in values:
                    continue
                spec = register_spec_from_tag(tag, zero_based=self.config.zero_based)
                self._write_single_spec(client, spec, tag.to_raw(float(values[tag.name])))
            return time.perf_counter() - t0

    def safe_stop(
        self, outputs: Sequence[TagSpec], last_values: Mapping[str, float]
    ) -> dict[str, str]:
        outcomes: dict[str, str] = {}
        for tag in outputs:
            policy = tag.safe_stop
            if policy.mode == SafeStopMode.HOLD:
                outcomes[tag.name] = f"held_by_policy({last_values.get(tag.name)})"
                continue
            try:
                if policy.safe_value is not None:
                    self.write_sync([tag], {tag.name: policy.safe_value})
                if policy.mode == SafeStopMode.RELEASE_MODE and policy.mode_tag_address:
                    mode_tag = TagSpec(
                        name="_mode_release",
                        address=policy.mode_tag_address,
                        direction="output",
                        min_eng=-1e9,
                        max_eng=1e9,
                    )
                    self.write_sync([mode_tag], {"_mode_release": float(policy.release_mode_value)})
                outcomes[tag.name] = f"applied:{policy.mode.value}({policy.safe_value})"
            except Exception as exc:
                outcomes[tag.name] = f"failed:{exc}"
        return outcomes

    def __enter__(self) -> ModbusBackend:
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.disconnect()
