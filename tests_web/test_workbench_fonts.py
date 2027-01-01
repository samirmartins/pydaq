"""Exercise local workbench fonts and a failed font request in real Chromium."""

import os
from pathlib import Path
import subprocess

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_workbench_fonts_and_fallback_are_local_to_the_deployment(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "workbench_fonts.cjs"), server.base_url],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )


@pytest.mark.timeout(120)
def test_secondary_editors_use_embedded_face_without_system_noto(shared_simulator_bundle, tmp_path):
    from shutil import which
    from sys import platform

    if platform != "linux" or not which("fc-match"):
        pytest.skip("The fontconfig isolation check requires Linux.")
    font_config = tmp_path / "without-host-noto.conf"
    font_config.write_text(
        """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <include ignore_missing="no">/etc/fonts/fonts.conf</include>
  <selectfont>
    <rejectfont><pattern><patelt name="family"><string>Noto Sans</string></patelt></pattern></rejectfont>
  </selectfont>
</fontconfig>
""",
        encoding="utf-8",
    )
    env = dict(os.environ, NODE_PATH=NODE_MODULES, FONTCONFIG_FILE=str(font_config))
    system_face = subprocess.check_output(["fc-match", "-f", "%{family}", "Noto Sans"], env=env, text=True)
    assert "Noto Sans" not in system_face.split(","), system_face
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "secondary_font_fallback.cjs"), server.base_url],
            check=True, timeout=105, env=env,
        )
