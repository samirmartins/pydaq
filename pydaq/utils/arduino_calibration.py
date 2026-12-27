"""Keep only matching host, board, channel and workload measurements."""

import hashlib
import json
import os
import platform
import tempfile
import warnings
from pathlib import Path

import serial.tools.list_ports


def directory():
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pydaq" / "benchmarks"


def _path(config):
    ports = serial.tools.list_ports.comports()
    device = next((p for p in ports if p.device == config["port"]), None)
    identity = getattr(device, "serial_number", None)
    if not identity or sum(getattr(p, "serial_number", None) == identity for p in ports) != 1:
        return None
    key = [
        platform.node(),
        platform.system(),
        platform.release(),
        platform.machine(),
        platform.python_version(),
        serial.VERSION,
        identity,
        device.vid,
        device.pid,
        device.location,
        {k: v for k, v in config.items() if k != "baud"},
    ]
    return directory() / (
        hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest() + ".json"
    )


def save(config, peak_us, recommended_us):
    try:
        path = _path(config)
        if path is None:
            return False
        if peak_us is None or recommended_us is None:
            path.unlink(missing_ok=True)
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
            json.dump(dict(config=config, peak_us=peak_us, recommended_us=recommended_us), out)
        os.replace(out.name, path)
        return True
    except OSError as exc:
        warnings.warn(f"Could not save Arduino calibration: {exc}", stacklevel=2)
        return False


def read(config):
    try:
        path = _path(config)
        if path:
            record = json.loads(path.read_text())
            if record["config"] == config and 0 < record["peak_us"] <= record["recommended_us"]:
                return record
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def preferred_link(config):
    """Re-probe at the most recent passing speed for this workload."""
    for baud in (2000000, 1000000, 500000):
        if read(dict(config, baud=baud)):
            return baud
    return 2000000


def settings(port, board, inputs, outputs, baud, profile, load):
    return dict(
        port=getattr(port, "port", None),
        board=board,
        firmware=port.pydaq_version,
        inputs=list(inputs),
        outputs=list(outputs),
        baud=baud,
        profile=profile,
        load=load,
    )


def warn_if_fast(config, period):
    record = read(config)
    if record and period < record["recommended_us"]:
        warnings.warn(
            f"Arduino {config['load']} benchmark recommends at least {record['recommended_us']} µs "
            f"for this configuration. Requested {period} µs.",
            stacklevel=2,
        )
