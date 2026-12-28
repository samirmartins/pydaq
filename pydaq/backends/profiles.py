"""Versioned JSON connection profiles for industrial backends (never stores passwords)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from pydaq.backends.types import SafeStopMode, SafeStopPolicy, TagSpec

SCHEMA_VERSION = 1
_SECRET_KEYS = frozenset({"password", "passwd", "secret", "token", "private_key_passphrase"})


def default_profiles_dir() -> Path:
    """Return the user-scoped directory for saved industrial connection profiles."""
    return Path.home() / ".pydaq" / "connections"


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", name.strip()).strip("_")
    if not slug.strip("."):
        raise ValueError("[PYDAQ] Profile name must contain alphanumeric characters.")
    return slug


def _strip_secrets(mapping: Any) -> Any:
    if isinstance(mapping, (list, tuple)):
        return [_strip_secrets(x) for x in mapping]
    if isinstance(mapping, dict):
        return {k: _strip_secrets(v) for k, v in mapping.items() if k.lower() not in _SECRET_KEYS}
    return mapping


def _tag_to_dict(tag: TagSpec) -> dict[str, Any]:
    raw = asdict(tag)
    raw["safe_stop"]["mode"] = tag.safe_stop.mode.value
    return dict(_strip_secrets(raw))


def _tag_from_dict(data: dict[str, Any]) -> TagSpec:
    stop_data = data.get("safe_stop") or {}
    policy = SafeStopPolicy(
        mode=SafeStopMode(stop_data.get("mode", SafeStopMode.HOLD.value)),
        safe_value=stop_data.get("safe_value"),
        mode_tag_address=stop_data.get("mode_tag_address"),
        release_mode_value=stop_data.get("release_mode_value"),
        mode_tag_data_type=stop_data.get("mode_tag_data_type"),
        mode_tag_metadata=dict(stop_data.get("mode_tag_metadata") or {}),
    )
    return TagSpec(
        name=data["name"],
        address=data["address"],
        direction=data["direction"],
        unit=data.get("unit", ""),
        min_eng=data.get("min_eng"),
        max_eng=data.get("max_eng"),
        scale=float(data.get("scale", 1.0)),
        offset=float(data.get("offset", 0.0)),
        max_slew_rate=data.get("max_slew_rate"),
        safe_stop=policy,
        read_only=bool(data.get("read_only", False)),
        metadata=dict(data.get("metadata") or {}),
    )


@dataclass
class ConnectionProfile:
    """Serializable industrial connection + tag mapping profile."""

    name: str
    protocol: str
    endpoint: str
    settings: dict[str, Any] = field(default_factory=dict)
    inputs: list[TagSpec] = field(default_factory=list)
    outputs: list[TagSpec] = field(default_factory=list)
    interlock: dict[str, Any] | None = None
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "protocol": self.protocol,
            "endpoint": self.endpoint,
            "settings": _strip_secrets(dict(self.settings)),
            "inputs": [_tag_to_dict(t) for t in self.inputs],
            "outputs": [_tag_to_dict(t) for t in self.outputs],
            "interlock": _strip_secrets(self.interlock) if self.interlock is not None else None,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ConnectionProfile:
        version = int(payload.get("schema_version", 1))
        if version <= 0 or version > SCHEMA_VERSION:
            raise ValueError(
                f"[PYDAQ] Unsupported profile schema_version {version} (max {SCHEMA_VERSION})."
            )
        return cls(
            schema_version=version,
            name=str(payload["name"]),
            protocol=str(payload["protocol"]),
            endpoint=str(payload["endpoint"]),
            settings=_strip_secrets(dict(payload.get("settings") or {})),
            inputs=[_tag_from_dict(item) for item in payload.get("inputs") or ()],
            outputs=[_tag_from_dict(item) for item in payload.get("outputs") or ()],
            interlock=dict(payload["interlock"]) if payload.get("interlock") is not None else None,
        )


def save_profile(profile: ConnectionProfile, *, directory: Path | None = None) -> Path:
    """Atomically write ``profile`` to JSON, stripping any secret fields."""
    root = Path(directory) if directory is not None else default_profiles_dir()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{_slugify(profile.name)}.json"
    handle = NamedTemporaryFile(mode="w", dir=root, encoding="utf-8", delete=False)
    tmp_path = Path(handle.name)
    try:
        with handle:
            json.dump(profile.to_dict(), handle, indent=2)
            handle.write("\n")
        tmp_path.replace(target)
    finally:
        tmp_path.unlink(missing_ok=True)
    return target


def load_profile(path_or_name: str | Path, *, directory: Path | None = None) -> ConnectionProfile:
    """Load a ``ConnectionProfile`` by explicit file path or profile name."""
    candidate = Path(path_or_name)
    if candidate.parent == Path(".") and candidate.suffix != ".json":
        root = Path(directory) if directory is not None else default_profiles_dir()
        named = root / f"{_slugify(str(path_or_name))}.json"
        if named.is_file() or directory is not None:
            candidate = named
    if not candidate.is_file():
        raise FileNotFoundError(f"[PYDAQ] Connection profile not found: {candidate}")
    payload = json.loads(candidate.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"[PYDAQ] Invalid connection profile JSON: {candidate}")
    return ConnectionProfile.from_dict(payload)


def list_profiles(
    *, protocol: str | None = None, directory: Path | None = None
) -> list[ConnectionProfile]:
    """List saved connection profiles, optionally filtered by protocol key."""
    root = Path(directory) if directory is not None else default_profiles_dir()
    if not root.is_dir():
        return []
    profiles: list[ConnectionProfile] = []
    for path in sorted(root.glob("*.json")):
        try:
            prof = load_profile(path)
        except (OSError, ValueError, KeyError):
            continue
        if protocol is None or prof.protocol == protocol:
            profiles.append(prof)
    return profiles


def delete_profile(name: str, *, directory: Path | None = None) -> bool:
    """Delete a saved profile by name; return True if a file was removed."""
    root = Path(directory) if directory is not None else default_profiles_dir()
    target = root / f"{_slugify(name)}.json"
    if target.is_file():
        target.unlink()
        return True
    return False
