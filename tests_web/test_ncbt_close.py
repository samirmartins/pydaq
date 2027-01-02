"""Confirm an active Arduino experiment before closing it; idle windows close directly."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN,NODE_MODULES,PYODIDE_CACHE,WHEELS_CACHE,StaticSubpathServer


@pytest.mark.timeout(100)
def test_active_arduino_session_defaults_to_continuing_collection(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"ncbt_close.cjs"),server.base_url],
                       check=True,timeout=85,env=dict(os.environ,NODE_PATH=NODE_MODULES))


def test_stopping_the_worker_keeps_the_last_frame_exportable_without_advancing_again():
    from virtual_lab.sim_web.engine import WebSessionEngine
    engine=WebSessionEngine()
    run=engine.ddc_start(dict(mode="hardware",ts=.05,prbs_bits=5,var_tb=1,collect_duration=8.,
                              control_duration=2.,setpoint=2.,l=20))
    count=len(run["collect"]["time"])
    assert count>0
    engine.ddc_stop({})
    with pytest.raises(ValueError,match="No active NCbT"):
        engine.ddc_next({})
    files=engine.ddc_export(dict(collection=count,control=0))
    assert files
