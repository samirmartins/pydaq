"""Release requirements shared by editable, wheel, and desktop installations."""

import re
from pathlib import Path


def test_identification_dependency_is_pinned_for_the_release():
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    requirements = re.search(
        r"(?ms)^dependencies\s*=\s*\[(.*?)^\]", pyproject.read_text(encoding="utf-8")
    )
    assert requirements is not None
    pins = re.findall(r'"(sysidentpy[^\"]*)"', requirements[1])
    assert pins == ["sysidentpy==0.9.2"]


def test_quickstart_documents_package_and_console_command():
    root = Path(__file__).resolve().parents[2]
    guide = (root / "docs/getting_started/quickstart.md").read_text(encoding="utf-8")
    project = (root / "pyproject.toml").read_text(encoding="utf-8")
    command = re.search(r'(?m)^([\w-]+)\s*=\s*"pydaq:_main"', project)
    assert command is not None
    assert "`pip install pydaq`" in guide
    assert f"`{command[1]}`" in guide
