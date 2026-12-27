"""IEC 62541 OPC UA backend for PYDAQ powered by ``asyncua`` over a thread-safe bridge.

Encapsulates all ``asyncio`` execution inside a dedicated daemon event-loop thread so
callers (``AcquisitionSession``, controllers, Qt GUI, and scripts) interact through a
100% synchronous ``DeviceBackend`` interface.
"""

from __future__ import annotations

import asyncio
import datetime
import threading
import time
from collections.abc import Coroutine, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from pydaq.backends.types import (
    DeviceCapabilities,
    QualityCode,
    SafeStopMode,
    SampleReading,
    TagSpec,
)

T = TypeVar("T")


@dataclass(frozen=True)
class OpcUaConfig:
    """Connection and security configuration for an OPC UA server."""

    endpoint: str
    security_policy: Literal["None", "Basic256Sha256_Sign", "Basic256Sha256_SignAndEncrypt"] = (
        "None"
    )
    cert_path: str | None = None
    key_path: str | None = None
    server_cert_path: str | None = None
    username: str | None = None
    password: str | None = None
    session_timeout_ms: int = 30_000
    request_timeout_s: float = 3.0
    namespace_uri: str | None = None
    use_subscription_for_daq: bool = False
    subscription_interval_ms: int = 100


class _AsyncLoopBridge:
    """Runs an ``asyncio`` event loop on a dedicated daemon thread with sync dispatch."""

    def __init__(self, *, name: str = "pydaq-opcua-loop") -> None:
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._closed = False
        self._thread = threading.Thread(target=self._run_loop, name=name, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()

    def submit(self, coro: Coroutine[Any, Any, T], *, timeout: float) -> T:
        if self._closed:
            raise RuntimeError("[PYDAQ] OPC UA event loop bridge is already closed.")
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=3.0)
        if not self._loop.is_closed():
            self._loop.close()


def _map_status_code(status_code: Any) -> QualityCode:
    if status_code is None:
        return QualityCode.GOOD
    if status_code.is_good():
        return QualityCode.GOOD
    if status_code.is_bad():
        return QualityCode.BAD
    return QualityCode.UNCERTAIN


def _cast_for_variant(value: float, variant_type: Any, ua: Any) -> Any:
    if variant_type == ua.VariantType.Boolean:
        return bool(value)
    if variant_type in (
        ua.VariantType.SByte,
        ua.VariantType.Byte,
        ua.VariantType.Int16,
        ua.VariantType.UInt16,
        ua.VariantType.Int32,
        ua.VariantType.UInt32,
        ua.VariantType.Int64,
        ua.VariantType.UInt64,
    ):
        return int(round(value))
    return float(value)


def _timestamp_to_epoch(ts: Any) -> float | None:
    if ts is None:
        return None
    if isinstance(ts, datetime.datetime):
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=datetime.timezone.utc)
        return float(ts.timestamp())
    return None


class OpcUaBackend:
    """Synchronous ``DeviceBackend`` implementation for IEC 62541 OPC UA servers."""

    def __init__(self, config: OpcUaConfig) -> None:
        self.config = config
        self._bridge: _AsyncLoopBridge | None = None
        self._client: Any = None
        self._connected = False
        self._origin_s: float = time.perf_counter()
        self._variant_types: dict[str, Any] = {}
        self._lock = threading.RLock()

    @property
    def is_connected(self) -> bool:
        return self._connected

    def capabilities(self) -> DeviceCapabilities:
        return DeviceCapabilities(
            protocol="opcua",
            endpoint=self.config.endpoint,
            supports_browse=True,
            supports_subscription=True,
            supports_source_timestamps=True,
            supports_quality_codes=True,
            recommended_min_ts_s=0.1,
            engineering_units_native=True,
        )

    def connect(self) -> None:
        with self._lock:
            if self._connected:
                return
            self._bridge = _AsyncLoopBridge()
            try:
                self._bridge.submit(
                    self._connect_async(), timeout=max(5.0, self.config.request_timeout_s * 2)
                )
            except Exception:
                self._bridge.close()
                self._bridge = None
                raise
            self._connected = True
            self._origin_s = time.perf_counter()

    def disconnect(self) -> None:
        with self._lock:
            bridge, self._bridge = self._bridge, None
            client, self._client = self._client, None
            self._connected = False
            self._variant_types.clear()
            if bridge is not None:
                try:
                    if client is not None:
                        bridge.submit(client.disconnect(), timeout=3.0)
                except Exception:
                    pass
                finally:
                    bridge.close()

    def _require_bridge(self) -> _AsyncLoopBridge:
        if not self._connected or self._bridge is None or self._client is None:
            raise RuntimeError("[PYDAQ] OpcUaBackend is not connected. Call connect() first.")
        return self._bridge

    async def _connect_async(self) -> None:
        from asyncua import Client

        client = Client(
            url=self.config.endpoint,
            timeout=self.config.request_timeout_s,
        )
        client.session_timeout = self.config.session_timeout_ms
        if self.config.username is not None:
            client.set_user(self.config.username)
            if self.config.password is not None:
                client.set_password(self.config.password)
        if self.config.security_policy != "None":
            policy, mode = self.config.security_policy.split("_", 1)
            sec = f"{policy},{mode},{self.config.cert_path or ''},{self.config.key_path or ''}"
            if self.config.server_cert_path:
                sec += f",{self.config.server_cert_path}"
            await client.set_security_string(sec)
        await client.connect()
        self._client = client

    def browse(
        self, parent_address: str | None = None, *, max_depth: int = 1
    ) -> list[dict[str, Any]]:
        bridge = self._require_bridge()
        return bridge.submit(
            self._browse_async(parent_address, max_depth=max_depth),
            timeout=max(5.0, self.config.request_timeout_s * 2),
        )

    def _get_node(self, address: str, ua: Any) -> Any:
        return self._client.get_node(ua.NodeId.from_string(address))

    async def _browse_async(
        self, parent_address: str | None, *, max_depth: int
    ) -> list[dict[str, Any]]:
        from asyncua import ua

        parent = (
            self._get_node(parent_address, ua) if parent_address else self._client.nodes.objects
        )
        children = await parent.get_children()
        items: list[dict[str, Any]] = []
        for node in children:
            bname = await node.read_browse_name()
            dname = await node.read_display_name()
            nclass = await node.read_node_class()
            entry: dict[str, Any] = {
                "node_id": node.nodeid.to_string(),
                "browse_name": bname.Name,
                "display_name": dname.Text or bname.Name,
                "node_class": nclass.name,
                "is_variable": nclass == ua.NodeClass.Variable,
            }
            if max_depth > 1 and nclass == ua.NodeClass.Object:
                entry["children"] = await self._browse_async(
                    entry["node_id"], max_depth=max_depth - 1
                )
            items.append(entry)
        return items

    def inspect_tag(self, address: str) -> TagSpec:
        bridge = self._require_bridge()
        return bridge.submit(
            self._inspect_tag_async(address),
            timeout=max(5.0, self.config.request_timeout_s),
        )

    async def _inspect_tag_async(self, address: str) -> TagSpec:
        from asyncua import ua

        node = self._get_node(address, ua)
        dname = await node.read_display_name()
        dv = await node.read_data_value()
        access = await node.get_access_level()
        writable = ua.AccessLevel.CurrentWrite in access
        vtype = dv.Value.VariantType if dv.Value is not None else ua.VariantType.Double

        unit = ""
        min_eng: float | None = None
        max_eng: float | None = None
        for prop in await node.get_properties():
            pname = (await prop.read_browse_name()).Name
            if pname == "EURange":
                rng = await prop.read_value()
                if hasattr(rng, "Low") and hasattr(rng, "High") and rng.Low < rng.High:
                    min_eng, max_eng = float(rng.Low), float(rng.High)
            elif pname == "EngineeringUnits":
                eu = await prop.read_value()
                if hasattr(eu, "DisplayName") and getattr(eu.DisplayName, "Text", None):
                    unit = str(eu.DisplayName.Text)

        self._variant_types[address] = vtype
        return TagSpec(
            name=dname.Text or address,
            address=address,
            direction="output" if writable else "input",
            unit=unit,
            min_eng=min_eng,
            max_eng=max_eng,
            read_only=not writable,
            metadata={"variant_type": vtype.name},
        )

    def validate_tags(self, inputs: Sequence[TagSpec], outputs: Sequence[TagSpec]) -> None:
        bridge = self._require_bridge()
        bridge.submit(
            self._validate_tags_async(inputs, outputs),
            timeout=max(5.0, self.config.request_timeout_s * 2),
        )

    async def _validate_tags_async(
        self, inputs: Sequence[TagSpec], outputs: Sequence[TagSpec]
    ) -> None:
        from asyncua import ua

        for tag in inputs:
            node = self._get_node(tag.address, ua)
            access = await node.get_access_level()
            if ua.AccessLevel.CurrentRead not in access:
                raise ValueError(
                    f"[PYDAQ] OPC UA input tag {tag.name!r} ({tag.address}) is not readable."
                )
        for tag in outputs:
            node = self._get_node(tag.address, ua)
            access = await node.get_access_level()
            if ua.AccessLevel.CurrentWrite not in access:
                raise ValueError(
                    f"[PYDAQ] OPC UA output tag {tag.name!r} ({tag.address}) is not writable."
                )
            dv = await node.read_data_value()
            if dv.Value is not None:
                self._variant_types[tag.address] = dv.Value.VariantType

    def pre_experiment(
        self, inputs: Sequence[TagSpec], outputs: Sequence[TagSpec]
    ) -> dict[str, float]:
        self._origin_s = time.perf_counter()
        self.validate_tags(inputs, outputs)
        if not outputs:
            return {}
        # Read initial output values for bumpless start and ActuatorGuard slew-rate baseline.
        out_as_inputs = [
            TagSpec(
                name=t.name,
                address=t.address,
                direction="input",
                scale=t.scale,
                offset=t.offset,
            )
            for t in outputs
        ]
        reading = self.read_sync(out_as_inputs)
        return dict(reading.values)

    def read_sync(self, inputs: Sequence[TagSpec]) -> SampleReading:
        bridge = self._require_bridge()
        t0 = time.perf_counter()
        dvs = bridge.submit(
            self._read_batch_async([t.address for t in inputs]),
            timeout=self.config.request_timeout_s,
        )
        t1 = time.perf_counter()
        values: dict[str, float] = {}
        source_times: dict[str, float | None] = {}
        qualities: dict[str, QualityCode] = {}
        for tag, dv in zip(inputs, dvs):
            qualities[tag.name] = _map_status_code(dv.StatusCode)
            raw_val = (
                dv.Value.Value
                if (dv.Value is not None and dv.Value.Value is not None)
                else float("nan")
            )
            values[tag.name] = tag.to_engineering(float(raw_val))
            src_ts = _timestamp_to_epoch(dv.SourceTimestamp)
            if src_ts is None:
                src_ts = _timestamp_to_epoch(dv.ServerTimestamp)
            source_times[tag.name] = src_ts
        return SampleReading(
            values=values,
            host_time_s=t1 - self._origin_s,
            source_times_s=source_times,
            qualities=qualities,
            rtt_s=t1 - t0,
        )

    async def _read_batch_async(self, addresses: Sequence[str]) -> list[Any]:
        from asyncua import ua

        nodes = [self._get_node(addr, ua) for addr in addresses]
        return list(await self._client.read_attributes(nodes, attr=ua.AttributeIds.Value))

    def write_sync(self, outputs: Sequence[TagSpec], values: Mapping[str, float]) -> float:
        bridge = self._require_bridge()
        pairs: list[tuple[str, float]] = []
        for tag in outputs:
            if tag.name in values:
                pairs.append((tag.address, tag.to_raw(float(values[tag.name]))))
        if not pairs:
            return 0.0
        t0 = time.perf_counter()
        bridge.submit(self._write_batch_async(pairs), timeout=self.config.request_timeout_s)
        return time.perf_counter() - t0

    async def _write_batch_async(self, pairs: Sequence[tuple[str, float]]) -> None:
        from asyncua import ua

        for address, raw_value in pairs:
            node = self._get_node(address, ua)
            vtype = self._variant_types.get(address)
            if vtype is None:
                dv_cur = await node.read_data_value()
                vtype = (
                    dv_cur.Value.VariantType if dv_cur.Value is not None else ua.VariantType.Double
                )
                self._variant_types[address] = vtype
            casted = _cast_for_variant(raw_value, vtype, ua)
            # Never send SourceTimestamp/ServerTimestamp on writes (many industrial servers reject them).
            await node.write_attribute(
                ua.AttributeIds.Value, ua.DataValue(ua.Variant(casted, vtype))
            )

    def safe_stop(
        self, outputs: Sequence[TagSpec], last_values: Mapping[str, float]
    ) -> dict[str, str]:
        outcomes: dict[str, str] = {}
        for tag in outputs:
            policy = tag.safe_stop
            if policy.mode == SafeStopMode.HOLD:
                held = last_values.get(tag.name)
                outcomes[tag.name] = f"held_by_policy({held})"
                continue
            try:
                if policy.safe_value is not None:
                    self.write_sync([tag], {tag.name: policy.safe_value})
                if policy.mode == SafeStopMode.RELEASE_MODE and policy.mode_tag_address:
                    bridge = self._require_bridge()
                    bridge.submit(
                        self._write_batch_async(
                            [(policy.mode_tag_address, float(policy.release_mode_value))]
                        ),
                        timeout=self.config.request_timeout_s,
                    )
                outcomes[tag.name] = f"applied:{policy.mode.value}({policy.safe_value})"
            except Exception as exc:
                outcomes[tag.name] = f"failed:{exc}"
        return outcomes

    def __enter__(self) -> OpcUaBackend:
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.disconnect()
