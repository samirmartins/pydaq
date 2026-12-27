"""Unit tests for industrial ConnectionProfile persistence and secret stripping."""

from __future__ import annotations

import json

import pytest

from pydaq.backends import (
    ConnectionProfile,
    SafeStopMode,
    SafeStopPolicy,
    TagSpec,
    delete_profile,
    list_profiles,
    load_profile,
    save_profile,
)


def test_connection_profile_roundtrip_strips_secrets(tmp_path):
    pv = TagSpec(name="LIT_101", address="ns=2;s=LIT", direction="input", unit="cm")
    mv = TagSpec(
        name="FV_101",
        address="ns=2;s=FV",
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        max_slew_rate=10.0,
        safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=25.0),
    )
    profile = ConnectionProfile(
        name="Lab Fieldbus PD3",
        protocol="opcua",
        endpoint="opc.tcp://192.168.1.50:4840",
        settings={
            "username": "operator",
            "password": "super-secret-password",
            "nested": {"token": "abc123", "security_policy": "Basic256Sha256_Sign"},
        },
        inputs=[pv],
        outputs=[mv],
        interlock={"tag": "Trip", "expected": False},
    )

    path = save_profile(profile, directory=tmp_path)
    raw_text = path.read_text(encoding="utf-8")
    assert "super-secret-password" not in raw_text
    assert "abc123" not in raw_text

    loaded = load_profile("Lab Fieldbus PD3", directory=tmp_path)
    assert loaded.name == "Lab Fieldbus PD3"
    assert loaded.settings["username"] == "operator"
    assert "password" not in loaded.settings
    assert loaded.outputs[0].safe_stop == SafeStopPolicy(
        mode=SafeStopMode.SAFE_VALUE, safe_value=25.0
    )
    assert loaded.interlock == {"tag": "Trip", "expected": False}

    listed = list_profiles(protocol="opcua", directory=tmp_path)
    assert len(listed) == 1 and listed[0].name == "Lab Fieldbus PD3"
    assert list_profiles(protocol="modbus", directory=tmp_path) == []

    assert delete_profile("Lab Fieldbus PD3", directory=tmp_path) is True
    assert delete_profile("Lab Fieldbus PD3", directory=tmp_path) is False


def test_connection_profile_error_handling(tmp_path):
    assert list_profiles(directory=tmp_path / "missing") == []

    with pytest.raises(FileNotFoundError):
        load_profile("nonexistent", directory=tmp_path)

    with pytest.raises(ValueError, match="alphanumeric"):
        save_profile(
            ConnectionProfile(name="   ", protocol="opcua", endpoint="x"), directory=tmp_path
        )

    bad_json = tmp_path / "bad.json"
    bad_json.write_text('["not-a-dict"]', encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid connection profile"):
        load_profile(bad_json)
    assert list_profiles(directory=tmp_path) == []

    future = tmp_path / "future.json"
    future.write_text(
        json.dumps({"schema_version": 99, "name": "x", "protocol": "opcua", "endpoint": "y"})
    )
    with pytest.raises(ValueError, match="Unsupported profile schema_version"):
        load_profile(future)
