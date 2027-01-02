"""Static identification above voltage ranges and headless industrial API contracts."""

import json
import os
import subprocess
import sys

import numpy as np
import pytest

from pydaq.guis.multiobjective_identification import ParetoConfigDialog, ParetoSetup
from pydaq.guis.static_sweep_dialog import measure_static_curve
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from pydaq.system_identification import SystemIdentification
from pydaq.utils.static_identification import StaticSweepSettings
from tests.sim.test_industrial_release_results import connect, tags


def test_industrial_pareto_editor_and_sweep_bounds(qtbot):
    dialog = ParetoConfigDialog(
        excitation_range=(20, 40), engineering_bounds=(10, 80), input_unit="%", output_unit="cm"
    )
    qtbot.addWidget(dialog)
    dialog.source.setCurrentIndex(dialog.source.findData("sweep"))
    dialog.low.setValue(20)
    dialog.high.setValue(50)
    _, settings = dialog._static_reference()
    assert dialog.low.suffix() == " %" and dialog.tolerance.suffix() == " cm"
    assert (settings.low, settings.high) == (20, 50)
    sweep = settings.plan(
        0.05,
        arduino=False,
        bounds=(10, 80),
        output_bounds=(0, 50),
        input_unit="%",
        output_unit="cm",
    )
    assert (sweep.levels[0], sweep.levels[-1]) == (20, 50)
    assert "%" in dialog.coverage.text()


@pytest.mark.parametrize("protocol", ["opcua", "modbus"])
def test_real_static_curve_above_ten_engineering_units(protocol, qtbot, tmp_path):
    cls = OpcUaSimServer if protocol == "opcua" else ModbusTcpSimServer
    sim = cls(plant_name="fopdt", update_period_s=0.01)
    sim.plant.tau, sim.plant.dead_time = 0.18, 0.02
    sim.start()
    try:
        backend = connect(protocol, sim)
        pv, mv = tags(protocol, sim, ["PV_Process"], ["MV_Valve"])
        sid = SystemIdentification(ts=0.05, session_duration=6.0, plot_mode="no", save=True)
        sid.path = str(tmp_path)
        sid._industrial_io = (backend, pv, mv, None)
        settings = StaticSweepSettings(
            low=20, high=50, points=4, min_hold=0.4, max_hold=2.5, tolerance=0.2
        )
        setup = ParetoSetup(curve=None, sweep=settings)
        result = measure_static_curve(sid, "industrial", setup)
        assert result is not None, sid.identification_error
        np.testing.assert_allclose(result.curve.samples[:, 0], [20, 30, 40, 50])
        np.testing.assert_allclose(result.curve.samples[:, 1], [24, 36, 48, 60], atol=0.8)
        timing_file = next(tmp_path.rglob("timing.json"))
        summary = json.loads(timing_file.read_text())["static_sweep"]
        assert summary["complete"] and summary["engineering_units"] == {"input": "%", "output": "%"}
    finally:
        sim.stop()


@pytest.mark.timeout(60)
def test_industrial_identification_can_run_without_importing_qt():
    # Guard this process against Qt imports rather than relying on an offscreen display.
    code = """
import importlib.abc
import sys
if sys.platform == "win32":
    import ctypes
    ctypes.windll.winmm.timeBeginPeriod(1)
    import atexit
    atexit.register(ctypes.windll.winmm.timeEndPeriod, 1)
    from pydaq.utils import timing
    timing._SLEEP_ERROR_S = min(timing._SLEEP_ERROR_S, 0.001)
class NoQt(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('PySide6','pyqtgraph'):
            raise ImportError('GUI unavailable')
sys.meta_path.insert(0, NoQt())
from pydaq.backends import TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.system_identification import SystemIdentification
sim = ModbusTcpSimServer(plant_name='fopdt', update_period_s=0.01)
sim.plant.tau, sim.plant.dead_time = 0.35, 0.05
sim.start()
try:
    backend = ModbusBackend(ModbusConfig(host=sim.host, port=sim.port))
    pv = TagSpec('PV','ir:10','input',metadata={'data_type':'float32','word_order':'big'})
    mv = TagSpec('MV','hr:10','output',min_eng=0,max_eng=100,metadata={'data_type':'float32','word_order':'big'})
    sid = SystemIdentification(ts=0.1, session_duration=12, degree=1, out_lag=2, inp_lag=3,
                               ao_min=10, ao_max=40, automatic_prbs=True, plot_mode='no', save=False)
    assert sid.system_identification_backend(backend,[pv],[mv]), sid.identification_error
    assert sid.identification_error is None and sid.acquired_model is not None, sid.identification_error
    assert not any(n.startswith('PySide6') for n in sys.modules)
finally:
    sim.stop()
"""
    with subprocess.Popen(
        [sys.executable, "-B", "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=dict(os.environ, MPLBACKEND="Agg"),
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=45)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
        assert process.returncode == 0, stdout + stderr


def test_mapped_units_are_visible_in_pareto_and_live_analysis(qtbot):
    from pydaq.backends import TagSpec
    from pydaq.guis.live_identification import LiveIdentificationWindow
    from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow
    from pydaq.utils.identification import IdentificationRecord
    from pydaq.utils.live_identification import LiveHistory
    from pydaq.utils.static_identification import StaticCurve

    sid = SystemIdentification(degree=1)
    sid._industrial_io = (
        None,
        [TagSpec("Tank level", "ir:10", "input", unit="cm")],
        [TagSpec("Valve", "hr:10", "output", unit="%", min_eng=0, max_eng=100)],
        None,
    )
    sid.pareto_setup = ParetoSetup(curve=StaticCurve.from_polynomial([0, 0.4], 20, 80, 8))
    u = np.linspace(20, 80, 40)
    record = IdentificationRecord(
        u, 0.4 * u, np.arange(len(u)) * 0.1, 0, 30, len(u), (0.1, "industrial"), None
    )
    dashboard = ParetoAnalysisWindow(sid, record, sid.pareto_setup, previously_seen=False)
    qtbot.addWidget(dashboard)
    assert "cm" in dashboard.plot.front_plot.panel("front").getAxis("left").labelText
    assert "%" in dashboard.plot.details.panel("static").getAxis("bottom").labelText
    assert "cm" in dashboard.test_plot.panel("test").getAxis("left").labelText
    with LiveHistory() as history:
        live = LiveIdentificationWindow(sid, history, sid._comparison_settings(None), 30)
        qtbot.addWidget(live)
        assert "cm" in live.plot.panel("live").getAxis("left").labelText
        assert "%" in live.plot.panel("input").getAxis("left").labelText
