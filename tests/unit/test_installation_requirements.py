"""Release requirements shared by editable, wheel, and desktop installations."""

from pathlib import Path
import re


def test_identification_dependency_is_pinned_for_the_release():
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    requirements = re.search(r"(?ms)^dependencies\s*=\s*\[(.*?)^\]", pyproject.read_text(encoding="utf-8"))
    assert requirements is not None
    pins = re.findall(r'"(sysidentpy[^\"]*)"', requirements[1])
    assert pins == ["sysidentpy==0.9.1"]
