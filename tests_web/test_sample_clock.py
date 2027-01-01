import os
import subprocess
from pathlib import Path

from tests_web._server import NODE_BIN, NODE_MODULES


def test_plot_releases_only_elapsed_samples():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(
        [NODE_BIN, "tests_web/e2e/sample_clock.cjs"], cwd=root,
        env=dict(os.environ, NODE_PATH=NODE_MODULES), check=True,
    )
