"""Check the painted decimal point as well as scientific parameters and exported data."""
import os
import subprocess

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, ROOT, StaticSubpathServer


@pytest.mark.parametrize("locale", ["pt-BR", "en-US"])
@pytest.mark.timeout(120)
def test_numeric_fields_and_recordings_preserve_the_decimal_point(locale, shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(ROOT / "tests_web/smoke_decimal_point.cjs"), server.base_url, locale],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
