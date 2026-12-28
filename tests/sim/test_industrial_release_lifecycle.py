"""Local protocol lifecycle and connection failure checks."""

import asyncio
import concurrent.futures
import socket
import time

import pytest

from pydaq.backends import BackendSessionContext, SampleReading, TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig, _AsyncLoopBridge
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from tests.unit.test_industrial_sessions import MV, PV, plant


@pytest.mark.parametrize("server_cls", [OpcUaSimServer, ModbusTcpSimServer])
def test_local_port_conflict_and_idempotent_lifecycle(server_cls):
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        reserved.listen()
        srv = server_cls(host="127.0.0.1", port=reserved.getsockname()[1])
        try:
            with pytest.raises(OSError):
                srv.start(timeout_s=5)
        finally:
            srv.stop()
            srv.stop()
    srv = server_cls(host="127.0.0.1", port=0)
    try:
        endpoint = srv.start()
        assert srv.start() == endpoint
    finally:
        srv.stop()
        srv.stop()


def test_namespace_resolution_and_write_access():
    srv = OpcUaSimServer(plant_name="fopdt")
    srv.start()
    try:
        b = OpcUaBackend(OpcUaConfig(srv.endpoint, namespace_uri="http://pydaq.org/industrial_sim"))
        with b:
            b.connect()
            address = srv.node_ids["PV_Process"].replace("ns=2", "ns=99")
            t = b.inspect_tag(address)
            assert t.unit == "%" and t.read_only
            with pytest.raises(ValueError, match="read-only|writable"):
                b.validate_tags([], [TagSpec("pv", address, "output", min_eng=0, max_eng=120)])
            reading = b.read_sync([TagSpec("y", address, "input")])
            assert "y" in reading.values
    finally:
        srv.stop()


def test_bridge_cancels_timed_out_requests():
    bridge = _AsyncLoopBridge()

    async def slow():
        await asyncio.sleep(10)

    try:
        with pytest.raises(concurrent.futures.TimeoutError):
            bridge.submit(slow(), timeout=0.01)
        assert bridge.submit(asyncio.sleep(0, result=3), timeout=1) == 3
    finally:
        bridge.close()
        bridge.close()
    with pytest.raises(RuntimeError, match="closed"):
        bridge.submit(slow(), timeout=0.01)


def test_failed_preflight_disconnects_only_owned_connection():
    b = plant()
    events = []
    b.is_connected = False

    def connect():
        b.is_connected = True
        events.append("connect")

    def disconnect():
        b.is_connected = False
        events.append("disconnect")

    def failure(*args):
        raise ValueError("invalid mapping")

    b.connect, b.disconnect, b.pre_experiment = connect, disconnect, failure
    with pytest.raises(ValueError, match="invalid mapping"):
        with BackendSessionContext(b, [PV], [MV], ts=0.1):
            pass
    assert events == ["connect", "disconnect"]
    b.is_connected = True
    with pytest.raises(ValueError):
        with BackendSessionContext(b, [PV], [MV], ts=0.1):
            pass
    assert events == ["connect", "disconnect"]


def test_bad_first_read_and_invalid_session_contracts():
    for ts in (0, -1, float("nan")):
        with pytest.raises(ValueError, match="positive"):
            BackendSessionContext(plant(), [PV], [MV], ts=ts)
    with pytest.raises(ValueError, match="unique"):
        BackendSessionContext(plant(), [PV, PV], [MV], ts=0.1)
    with BackendSessionContext(plant([OSError("timeout")]), [PV], [MV], ts=0.1) as ctx:
        with pytest.raises(OSError):
            ctx.read_step()
    with BackendSessionContext(
        plant([SampleReading({"y": float("nan")}, 0)]), [PV], [MV], ts=0.1
    ) as ctx:
        with pytest.raises(RuntimeError, match="initial"):
            ctx.read_step()


def test_modbus_simulator_exposes_flow_for_two_tank_mapping():
    sim = ModbusTcpSimServer(plant_name="two_tank", update_period_s=0.02)
    sim.start()
    try:
        backend = ModbusBackend(ModbusConfig(host=sim.host, port=sim.port))
        pump1 = TagSpec("Pump1", "hr:10", "output", min_eng=0, max_eng=100)
        pump2 = TagSpec(
            "Pump2", "hr:12", "output", min_eng=0, max_eng=100, metadata={"word_order": "little"}
        )
        flow = TagSpec("Flow", "ir:14", "input", unit="L/min", metadata={"word_order": "little"})
        with backend:
            backend.validate_tags([flow], [pump1, pump2])
            backend.write_sync([pump1, pump2], {"Pump1": 20, "Pump2": 30})
            time.sleep(0.12)
            assert backend.read_sync([flow]).values["Flow"] > 1
    finally:
        sim.stop()


def test_opcua_security_configuration_and_namespace_failure(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock, Mock

    import asyncua

    cert, key, remote = (tmp_path / name for name in ("client.der", "client.pem", "server.der"))
    for path in (cert, key, remote):
        path.touch()
    client = Mock()
    client.connect = AsyncMock()
    client.disconnect = AsyncMock()
    client.get_namespace_index = AsyncMock(return_value=8)
    client.set_security_string = AsyncMock()
    factory = Mock(return_value=client)
    monkeypatch.setattr(asyncua, "Client", factory)
    cfg = OpcUaConfig(
        "opc.tcp://127.0.0.1:12345",
        security_policy="Basic256Sha256_SignAndEncrypt",
        cert_path=str(cert),
        key_path=str(key),
        server_cert_path=str(remote),
        username="operator",
        password="dummy",
        namespace_uri="urn:test",
    )
    with OpcUaBackend(cfg) as backend:
        client.set_security_string.assert_awaited_once_with(
            f"Basic256Sha256,SignAndEncrypt,{cert},{key},{remote}"
        )
        client.set_user.assert_called_once_with("operator")
        client.set_password.assert_called_once_with("dummy")
        assert backend._namespace == 8
        assert not backend.capabilities().supports_subscription
    client.get_namespace_index.side_effect = ValueError("unknown namespace")
    with pytest.raises(ValueError, match="unknown namespace"):
        OpcUaBackend(cfg).connect()
    assert client.disconnect.await_count == 2


def test_opcua_write_only_mapping_is_allowed_without_slew(monkeypatch):
    # Exercise the access-level contract against a write-only OPC UA node mock.
    from unittest.mock import AsyncMock, Mock

    from asyncua import ua

    node = Mock()
    node.get_access_level = AsyncMock(return_value={ua.AccessLevel.CurrentWrite})
    node.read_data_type_as_variant_type = AsyncMock(return_value=ua.VariantType.Double)
    b = OpcUaBackend(OpcUaConfig("opc.tcp://127.0.0.1:12345"))
    b._bridge = _AsyncLoopBridge()
    b._client = Mock(disconnect=AsyncMock())
    b._connected = True
    monkeypatch.setattr(b, "_get_node", lambda *args: node)
    tag = TagSpec("u", "ns=2;i=1", "output", min_eng=0, max_eng=100)
    try:
        assert b.pre_experiment([], [tag]) == {}
        node.read_data_type_as_variant_type.assert_awaited_once()
        with pytest.raises(ValueError, match="readable"):
            b.validate_tags([TagSpec("bad", "ns=2;i=1", "input")], [])
        from pydaq.backends.safety import ActuatorGuard

        with pytest.raises(ValueError, match="initial"):
            ActuatorGuard(
                [TagSpec("u", "ns=2;i=1", "output", min_eng=0, max_eng=100, max_slew_rate=2)],
                initial_values={},
            )
    finally:
        b.disconnect()


def test_opcua_safe_stop_reconnect_bounds_a_stalled_disconnect(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    import asyncua

    old, new = Mock(), Mock()
    old.connect = AsyncMock()
    new.connect = AsyncMock()
    old.disconnect = lambda: asyncio.sleep(2.5)
    new.disconnect = AsyncMock()
    monkeypatch.setattr(asyncua, "Client", Mock(side_effect=[old, new]))
    backend = OpcUaBackend(OpcUaConfig("opc.tcp://127.0.0.1:12345", request_timeout_s=0.3))
    backend.connect()
    original = backend._bridge
    try:
        started = time.monotonic()
        backend.reconnect_for_stop()
        assert time.monotonic() - started < 2.0
        assert backend.is_connected and not original._thread.is_alive()
        assert backend.config.request_timeout_s == 0.3
        new.connect.assert_awaited_once()
    finally:
        backend.disconnect()


def test_opcua_real_string_mode_release_and_interlock():
    from asyncua import Server

    from pydaq.backends import InterlockChecker, SafeStopMode, SafeStopPolicy

    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    endpoint = f"opc.tcp://127.0.0.1:{port}"
    bridge = _AsyncLoopBridge()

    async def server_setup():
        server = Server()
        await server.init()
        server.set_endpoint(endpoint)
        ns = await server.register_namespace("urn:pydaq:test:mode")
        actuator = await server.nodes.objects.add_variable(ns, "Actuator", 25.0)
        mode = await server.nodes.objects.add_variable(ns, "TargetMode", "AUTO")
        await actuator.set_writable()
        await mode.set_writable()
        await server.start()
        return server, actuator.nodeid.to_string(), mode.nodeid.to_string()

    server = None
    try:
        server, mv_addr, mode_addr = bridge.submit(server_setup(), timeout=10)
        with OpcUaBackend(OpcUaConfig(endpoint)) as client:
            mv = TagSpec(
                "mv",
                mv_addr,
                "output",
                min_eng=0,
                max_eng=100,
                safe_stop=SafeStopPolicy(SafeStopMode.RELEASE_MODE, 10, mode_addr, "MANUAL"),
            )
            mode = TagSpec("mode", mode_addr, "input")
            lock = InterlockChecker(mode, "AUTO")
            lock.verify(client.read_sync([mode]))
            result = client.safe_stop([mv], {"mv": 25})
            assert result["mv"].startswith("applied:")
            state = client.read_sync([TagSpec("mv", mv_addr, "input"), mode])
            assert state.values == {"mv": 10, "mode": "MANUAL"}
            with pytest.raises(RuntimeError, match="interlock"):
                lock.verify(state)
    finally:
        if server is not None:
            bridge.submit(server.stop(), timeout=5)
        bridge.close()


@pytest.mark.parametrize("module_name", ["opcua_server", "modbus_server"])
def test_simulator_cli_starts_real_listener_and_stops_on_interrupt(
    module_name, monkeypatch, capsys
):
    import runpy
    import sys
    import threading

    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    module = "pydaq.industrial_sim." + module_name
    monkeypatch.setattr(sys, "argv", [module, "--plant", "fopdt", "--port", str(port)])
    original_wait = threading.Event.wait
    seen = []

    def interrupt_cli(event, timeout=None):
        caller = sys._getframe(1)
        if (
            timeout is None
            and caller.f_globals.get("__name__") == "__main__"
            and caller.f_code.co_filename.endswith(module_name + ".py")
        ):
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                seen.append(True)
            raise KeyboardInterrupt
        return original_wait(event, timeout)

    monkeypatch.setattr(threading.Event, "wait", interrupt_cli)
    with pytest.warns(RuntimeWarning, match="found in sys.modules"):
        runpy.run_module(module, run_name="__main__")
    assert seen == [True] and str(port) in capsys.readouterr().out
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=0.5)
