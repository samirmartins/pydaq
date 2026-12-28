"""Regression checks for industrial boundaries and failed communications."""

import pytest

from pydaq.backends import (
    ConnectionProfile,
    IndustrialTiming,
    QualityCode,
    SafeStopMode,
    SafeStopPolicy,
    SampleReading,
    TagSpec,
    load_profile,
    save_profile,
)
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig, register_spec_from_tag


@pytest.mark.parametrize(
    "address,meta,zero",
    [
        ("hr:-1", {}, True),
        ("hr:0", {}, False),
        ("ir:65535", {}, True),
        ("coil:0", {"data_type": "float32"}, True),
        ("hr:0", {"byte_order": "bad"}, True),
        ("hr:0", {"word_order": "bad"}, True),
    ],
)
def test_invalid_registers(address, meta, zero):
    with pytest.raises(ValueError):
        register_spec_from_tag(TagSpec("pv", address, "input", metadata=meta), zero_based=zero)


def test_release_even_on_failure(monkeypatch):
    b = ModbusBackend(ModbusConfig())
    seen = []

    def send(tags, values):
        seen.append(register_spec_from_tag(tags[0]).data_type)
        if len(seen) == 1:
            raise ValueError("failed")

    monkeypatch.setattr(b, "write_sync", send)
    t = TagSpec(
        "mv", "hr:2", "output", safe_stop=SafeStopPolicy(SafeStopMode.RELEASE_MODE, 1, "hr:0", 0)
    )
    assert b.safe_stop([t], {})["mv"].startswith("failed:")
    assert seen == ["float32", "uint16"]


def test_bounds():
    with pytest.raises(ValueError):
        TagSpec("pv", "ir:1", "input", min_eng=float("nan"))
    with pytest.raises(ValueError):
        TagSpec(
            "mv", "hr:1", "output", min_eng=1, safe_stop=SafeStopPolicy(SafeStopMode.SAFE_VALUE, 0)
        )


def test_profile(tmp_path, monkeypatch):
    p = ConnectionProfile("test", "modbus", "sim", settings={"a": [{"token": "secret"}]})
    monkeypatch.chdir(tmp_path)
    path = save_profile(p, directory=tmp_path / "dir")
    assert "secret" not in path.read_text()
    (tmp_path / "test").write_text("{}")
    assert load_profile("test", directory=path.parent).name == "test"
    with pytest.raises(ValueError):
        ConnectionProfile.from_dict(dict(p.to_dict(), schema_version=0))
    p.name = ".."
    with pytest.raises(ValueError):
        save_profile(p)


def test_timing():
    t = IndustrialTiming(protocol="opcua", endpoint="local", requested_s=0.1, channels=["x"])
    for k in range(3):
        t.record_reading(SampleReading({"x": 1}, k, {"x": k}))
    assert t.estimated_source_period_s is None
    t.record_reading(SampleReading({"x": 1}, 3, {"x": 2}, {"x": QualityCode.DISCONNECTED}))
    assert t.analysis_issue() and not t.to_timing_summary([0, 0.1, 0.2, 0.3])["valid"]
    assert t.quality_counts["stale"] == 1 and "p95" in t.rtt_summary_ms()


def test_factory(monkeypatch):
    import importlib.metadata
    from types import SimpleNamespace

    from pydaq.backends.registry import BackendRegistry

    def register_backend(registry):
        registry.register_factory("plc", lambda: 123)

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda **kw: [SimpleNamespace(name="plc", load=lambda: register_backend)],
    )
    r = BackendRegistry()
    assert r.get_family("plc") in r.families() and r.create("plc") == 123


def test_opc_constraints():
    from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig

    with pytest.raises(ValueError):
        OpcUaConfig("x", security_policy="typo")
    with pytest.raises(ValueError):
        OpcUaConfig("x", security_policy="Basic256Sha256_Sign")
    with pytest.raises(ValueError):
        OpcUaConfig("x", use_subscription_for_daq=True)
    assert not OpcUaBackend(OpcUaConfig("x")).capabilities().supports_subscription
