"""Pyodide worker bootstrap: lightweight headless stubs and runtime self-check."""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import types
from io import StringIO
from pathlib import Path


def _dummy_module(name: str, is_pkg: bool = False) -> types.ModuleType:
    mod = types.ModuleType(name)
    if is_pkg:
        mod.__path__ = []  # type: ignore[attr-defined]
    return mod


def install_runtime_stubs() -> None:
    """Install headless stubs for desktop-only libs (matplotlib, pyserial) before scientific imports."""
    if "matplotlib" not in sys.modules:
        mpl = _dummy_module("matplotlib", is_pkg=True)
        mpl.rcParams = {}  # type: ignore[attr-defined]
        mpl.use = lambda *a, **k: None  # type: ignore[attr-defined]

        pyplot = _dummy_module("matplotlib.pyplot")
        pyplot.rcParams = mpl.rcParams  # type: ignore[attr-defined]
        for fn in ("figure", "subplots", "plot", "show", "close", "clf", "cla", "savefig", "title", "xlabel", "ylabel", "legend", "grid"):
            setattr(pyplot, fn, lambda *a, **k: (None, None) if fn == "subplots" else None)

        axes_mod = _dummy_module("matplotlib.axes")
        axes_mod.Axes = type("Axes", (), {})  # type: ignore[attr-defined]

        lines_mod = _dummy_module("matplotlib.lines")
        lines_mod.Line2D = type("Line2D", (), {})  # type: ignore[attr-defined]

        transforms_mod = _dummy_module("matplotlib.transforms")
        transforms_mod.Affine2D = type("Affine2D", (), {})  # type: ignore[attr-defined]

        projections_mod = _dummy_module("matplotlib.projections")
        projections_mod.PolarAxes = type("PolarAxes", (), {})  # type: ignore[attr-defined]

        legend_mod = _dummy_module("matplotlib.legend_handler")
        legend_mod.HandlerTuple = type("HandlerTuple", (), {})  # type: ignore[attr-defined]

        figure_mod = _dummy_module("matplotlib.figure")
        figure_mod.Figure = type("Figure", (), {})  # type: ignore[attr-defined]

        colors_mod = _dummy_module("matplotlib.colors")
        colors_mod.to_hex = lambda c: str(c)  # type: ignore[attr-defined]

        mpl_toolkits = _dummy_module("mpl_toolkits", is_pkg=True)
        axisartist = _dummy_module("mpl_toolkits.axisartist", is_pkg=True)
        axisartist.SubplotHost = type("SubplotHost", (), {})  # type: ignore[attr-defined]

        angle_helper = _dummy_module("mpl_toolkits.axisartist.angle_helper")
        angle_helper.ExtremeFinderCycle = type("ExtremeFinderCycle", (), {})  # type: ignore[attr-defined]

        grid_helper = _dummy_module("mpl_toolkits.axisartist.grid_helper_curvelinear")
        grid_helper.GridHelperCurveLinear = type("GridHelperCurveLinear", (), {})  # type: ignore[attr-defined]

        mpl.pyplot = pyplot  # type: ignore[attr-defined]
        mpl.axes = axes_mod  # type: ignore[attr-defined]
        mpl.lines = lines_mod  # type: ignore[attr-defined]
        mpl.transforms = transforms_mod  # type: ignore[attr-defined]
        mpl.projections = projections_mod  # type: ignore[attr-defined]
        mpl.legend_handler = legend_mod  # type: ignore[attr-defined]
        mpl.figure = figure_mod  # type: ignore[attr-defined]
        mpl.colors = colors_mod  # type: ignore[attr-defined]
        mpl_toolkits.axisartist = axisartist  # type: ignore[attr-defined]
        axisartist.angle_helper = angle_helper  # type: ignore[attr-defined]
        axisartist.grid_helper_curvelinear = grid_helper  # type: ignore[attr-defined]

        for name, mod in (
            ("matplotlib", mpl),
            ("matplotlib.pyplot", pyplot),
            ("matplotlib.axes", axes_mod),
            ("matplotlib.lines", lines_mod),
            ("matplotlib.transforms", transforms_mod),
            ("matplotlib.projections", projections_mod),
            ("matplotlib.legend_handler", legend_mod),
            ("matplotlib.figure", figure_mod),
            ("matplotlib.colors", colors_mod),
            ("mpl_toolkits", mpl_toolkits),
            ("mpl_toolkits.axisartist", axisartist),
            ("mpl_toolkits.axisartist.angle_helper", angle_helper),
            ("mpl_toolkits.axisartist.grid_helper_curvelinear", grid_helper),
        ):
            sys.modules[name] = mod

    if "serial" not in sys.modules:
        serial_mod = _dummy_module("serial", is_pkg=True)
        serialutil = _dummy_module("serial.serialutil")

        class _SerialException(Exception):
            pass

        class _SerialBase:
            def __init__(self, *args, **kwargs):
                pass

        serialutil.SerialException = _SerialException  # type: ignore[attr-defined]
        serialutil.SerialBase = _SerialBase  # type: ignore[attr-defined]
        serial_mod.SerialException = _SerialException  # type: ignore[attr-defined]
        serial_mod.Serial = _SerialBase  # type: ignore[attr-defined]
        serial_mod.EIGHTBITS = 8  # type: ignore[attr-defined]
        serial_mod.PARITY_NONE = "N"  # type: ignore[attr-defined]
        serial_mod.STOPBITS_ONE = 1  # type: ignore[attr-defined]

        tools_mod = _dummy_module("serial.tools", is_pkg=True)
        list_ports_mod = _dummy_module("serial.tools.list_ports")
        virtual_port = types.SimpleNamespace(name="COM1", device="COM1", description="PYDAQ Virtual Arduino (COM1)")
        list_ports_mod.comports = lambda *a, **k: [virtual_port]  # type: ignore[attr-defined]

        serial_mod.serialutil = serialutil  # type: ignore[attr-defined]
        serial_mod.tools = tools_mod  # type: ignore[attr-defined]
        tools_mod.list_ports = list_ports_mod  # type: ignore[attr-defined]

        for name, mod in (
            ("serial", serial_mod),
            ("serial.serialutil", serialutil),
            ("serial.tools", tools_mod),
            ("serial.tools.list_ports", list_ports_mod),
        ):
            sys.modules[name] = mod


def verify_runtime_self_check() -> str:
    """Verify scientific stack imports, PYDAQ model fit, and .syspy roundtrip inside Pyodide."""
    install_runtime_stubs()
    import control
    import numpy as np
    import pyncbt
    import scipy
    import scipy.signal as sig
    import sysidentpy

    from pydaq.system_identification import SystemIdentification, _save_fitted_model
    from pydaq.utils.identification import IdentificationRecord

    rng = np.random.default_rng(7)
    n_samples = 60
    u = np.where((np.arange(n_samples) // 6) % 2 == 0, 1.0, 2.0)
    y = np.zeros(n_samples, dtype=float)
    for k in range(1, n_samples):
        y[k] = 0.72 * y[k - 1] + 0.28 * u[k - 1] + 0.002 * rng.standard_normal()
    t = np.arange(n_samples, dtype=float) * 0.1

    rec = IdentificationRecord(
        command=u,
        response=y,
        time=t,
        start=0,
        split=40,
        end=n_samples,
        sampling=(0.1, "s"),
        warning=None,
    )
    gm = SystemIdentification(
        device="Arduino",
        ts=0.1,
        plot_mode="no",
        save=False,
        degree=1,
        out_lag=1,
        inp_lag=1,
        num_info_values=2,
        ext_lsq=False,
        selection_method="frols",
    )
    fit = gm._fit_record(rec)

    with tempfile.TemporaryDirectory() as tmpdir:
        syspy_path = Path(tmpdir) / "self_check.syspy"
        _save_fitted_model(fit.model, syspy_path)
        syspy_b64 = base64.b64encode(syspy_path.read_bytes()).decode("ascii")

    tf_sys = control.tf([1.0], [1.0, 1.0])
    payload = {
        "sysidentpy_version": str(sysidentpy.__version__),
        "numpy_version": str(np.__version__),
        "scipy_version": str(scipy.__version__),
        "control_ok": bool(tf_sys is not None),
        "pyncbt_ok": callable(getattr(pyncbt, "NCbT_open", None)) and callable(getattr(pyncbt, "NCbT_closed", None)),
        "fit_err_count": int(len(fit.model.err)),
        "fir_len": int(len(sig.firwin(11, 0.25))),
        "syspy_b64": syspy_b64,
    }
    return json.dumps(payload)


def _native_numeric_rows(text: str, ndmin: int) -> str:
    """Read as the release opens a text file, with universal newlines."""
    import numpy as np

    if not any(line.partition("#")[0].strip() for line in text.splitlines()):
        raise ValueError("The file contains no rows.")
    rows = np.loadtxt(StringIO(text, newline=None), ndmin=ndmin)
    if not np.isfinite(rows).all():
        raise ValueError("The file must contain finite numbers.")
    if rows.ndim == 1:
        rows = rows.reshape(-1, 1)
    return json.dumps(rows.tolist())


def parse_lqr_reference(text: str) -> str:
    """Preserve a single row as one reference vector, as in the Qt editor."""
    return _native_numeric_rows(text, ndmin=2)


def parse_signal_file(text: str) -> str:
    """Preserve the release's distinction between a vector and a channel matrix."""
    return _native_numeric_rows(text, ndmin=1)


_ENGINE = None


def _get_engine():
    global _ENGINE
    if _ENGINE is None:
        install_runtime_stubs()
        from virtual_lab.sim_web.engine import WebSessionEngine

        _ENGINE = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    return _ENGINE


def engine_call(method: str, params_json: str = "{}") -> str:
    """Dispatch a JSON RPC call to the singleton WebSessionEngine."""
    eng = _get_engine()
    params = json.loads(params_json) if params_json else {}
    bench = params.pop("_bench", None)
    if bench:
        if eng.plant_id != bench["plant"]:
            eng.select_plant(bench["plant"])
        options = bench["options"]
        if eng.board_family != bench["family"] or any(getattr(eng.board, k, None) != v for k, v in options.items()):
            eng.select_board(bench["family"], **options)
        # Noise can change between scan batches without replacing the board.
        eng.board.wiring = bench.get("wiring")
        eng.board.noise_scale = bench.get("noise_scale", 1.0)
        eng.set_board_fault(bench["fault"])
    if "_step" in params:
        eng.last_step = params.pop("_step")
    if not hasattr(eng, method) or method.startswith("_"):
        raise ValueError(f"Unsupported engine method: {method}")
    fn = getattr(eng, method)
    if method == "select_plant":
        result = fn(str(params["plant_id"]))
    elif method == "select_board":
        family = str(params["board_family"])
        extra = {k: v for k, v in params.items() if k != "board_family"}
        result = fn(family, **extra)
    elif method == "set_board_fault":
        result = fn(params.get("fault"))
    elif method in ("reset_plant", "check_firmware", "upload_firmware"):
        result = fn()
    else:
        result = fn(params)
    if method in {"run_get_data", "run_send_data", "run_step_response"}:
        result["states"] = eng.scan_states
    if method == "run_lqr_control" and result["mode"] == "hardware":
        result["states"] = eng.scan_states
    response = {"result": result}
    if method in {"acquisition_next", "recording_next", "output_next", "run_get_data", "run_send_data", "run_step_response", "run_get_model", "live_next",
                  "run_static_sweep", "static_start", "static_next", "run_lqr_control", "lqr_next", "pid_live_step", "run_pid_control", "reset_plant",
                  "ddc_start", "ddc_next", "run_ddc_ncbt", "prbs_probe_next"}:
        response["physical"] = eng.plant.state
    return json.dumps(response)
