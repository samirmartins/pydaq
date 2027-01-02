"""Browser clients may share one immutable build, never a server origin or experiment state."""
import json
from urllib.request import urlopen
from zipfile import ZipFile

from tests_web._server import ROOT, StaticSubpathServer


def test_shared_source_contains_the_current_worker_engine(shared_simulator_bundle):
    config = json.loads((shared_simulator_bundle / "runtime-config.json").read_text(encoding="utf-8"))
    source = "virtual_lab/sim_web/engine.py"
    with ZipFile(shared_simulator_bundle / config["pydaqPkgUrl"]) as package:
        assert package.read(source) == (ROOT / source).read_bytes()


def test_shared_build_does_not_share_an_http_origin(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as first, StaticSubpathServer(shared_simulator_bundle) as second:
        assert first.base_url != second.base_url
        with urlopen(first.base_url, timeout=5) as response:
            html = response.read()
            assert b"./assets/app.js" in html and b"./assets/app.css" in html
        assert first.responses and not second.responses
        with urlopen(second.base_url, timeout=5) as response:
            assert response.read() == html
        assert second.responses and first.responses is not second.responses
