"""Release requirements shared by editable, wheel, and desktop installations."""

from pathlib import Path
import re


def test_identification_dependency_is_pinned_for_the_release():
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    requirements = re.search(r"(?ms)^dependencies\s*=\s*\[(.*?)^\]", pyproject.read_text(encoding="utf-8"))
    assert requirements is not None
    pins = re.findall(r'"(sysidentpy[^\"]*)"', requirements[1])
    assert pins == ["sysidentpy==0.9.2"]


def test_installation_guide_documents_sysidentpy_pin_and_separate_venv():
    guide = (Path(__file__).resolve().parents[2] / "docs" / "getting_started" / "installation.md").read_text(
        encoding="utf-8"
    )
    assert "sysidentpy==0.9.2" in guide
    assert "separate virtual environment" in guide.lower()
