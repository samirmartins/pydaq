import importlib.util
import sys

import numpy as np
import pytest

from pydaq.guis.gui_helpers import ClickableLineEdit
from pydaq.utils import base as base_module
from pydaq.utils.base import Base


@pytest.fixture
def base(tmp_path):
    obj = Base()
    obj.path = str(tmp_path)
    return obj


def test_save_list_one_value_per_line(base, load):
    base._save_data([1.5, 2, 3], "d.dat")
    np.testing.assert_allclose(load("d.dat"), [1.5, 2, 3])


def test_save_dict_as_columns_padding_short_channels(base, load):
    base._save_data({"a0": [1, 2, 3], "a1": [4]}, "d.dat")
    np.testing.assert_allclose(load("d.dat"), [[1, 4], [2, 0], [3, 0]])


def test_save_empty_dict(base, tmp_path):
    base._save_data({}, "d.dat")
    assert (tmp_path / "d.dat").read_text() == ""


def test_save_error_only_warns(base, tmp_path):
    (tmp_path / "d.dat").mkdir()
    with pytest.warns(UserWarning, match="Error saving"):
        base._save_data([1], "d.dat")


def test_save_can_propagate_write_error(base, tmp_path):
    (tmp_path / "d.dat").mkdir()
    with pytest.raises(OSError):
        base._save_data([1], "d.dat", raise_on_error=True)


def test_save_when_folder_cannot_be_created(base, tmp_path):
    (tmp_path / "file").write_text("")
    base.path = str(tmp_path / "file")
    with pytest.warns(UserWarning, match="Error saving"):
        base._save_data([1], "d.dat")


def test_check_path(base, tmp_path):
    base.path = None
    base._check_path()
    assert base.path == str(tmp_path / "Desktop")
    base.path = str(tmp_path / "missing")
    with pytest.warns(UserWarning, match="does not exist"):
        base._check_path()


@pytest.mark.parametrize(
    "name, acronym",
    [("root_relative_squared_error", "RRSE"), ("r2_score", "R2S"), ("mean_squared_error", "MSE")],
)
def test_metric_names(name, acronym):
    assert Base.get_acronym(Base.adjust_string(name)) == acronym


def test_metric_names_from_instance(base):
    assert base.get_acronym(base.adjust_string("mean_squared_error")) == "MSE"


@pytest.mark.parametrize(
    "lines, expected",
    [
        ([b"PYDAQ2.1\r\n"], True),
        ([b"", b"noise\n", b"PYDAQ2.1\n"], True),
        ([b"PYDAQ2\n"] * 50, False),  # development firmware, which cannot schedule outputs
        ([b"hello\n"] * 50, False),
        ([b"1,2,3,4,5,6\n"] * 50, False),  # legacy v0.0.7 firmware rejected
    ],
)
def test_firmware_check(base, arduino, lines, expected):
    arduino.bad = dict(enumerate(lines, start=1))
    base.ser, arduino.timeout = arduino, 7
    assert base._verify_arduino_firmware() is expected
    assert arduino.timeout == 7 and arduino.sent[0] == "0" and "V" in arduino.sent


def test_firmware_check_without_port(base):
    assert base._verify_arduino_firmware() is False


def test_open_serial_uses_pydaq_settings(base, arduino):
    base.com_port = "COM7"
    base._open_serial()
    assert arduino.is_open and (arduino.port, arduino.baudrate, arduino.dtr) == (
        "COM7",
        500000,
        True,
    )
    assert arduino.timeout == 1.0 and arduino.write_timeout == 1.0


def _labels(base_obj):
    return [c.opts["name"] for c in base_obj.fig.plot_widget._curves.values()]


def test_update_plot_without_figure_warns(base):
    with pytest.warns(UserWarning, match="not initialized"):
        base._update_plot([0], [1])


@pytest.mark.parametrize("y2, lines", [(None, 1), ([3, 4], 2)])
def test_update_plot_single_channel(base, y2, lines):
    base._start_updatable_plot("title")
    base.title = "My run"
    base._update_plot([0, 1], [1, 2], y2)
    assert len(base.fig.plot_widget._curves) == lines and base.fig.windowTitle() == "My run"


def test_update_plot_multichannel_labels(base):
    base._start_updatable_plot()
    base.title = None
    x = {"a": [0, 1], "b": [0, 1], "c": []}
    base._update_plot(x, x, x, channel_names=["A", "B", "C"])
    assert _labels(base) == [
        "Original Data - (A)",
        "Filtered Data - (A)",
        "Original Data - (B)",
        "Filtered Data - (B)",
    ]
    base._update_plot(x, x, x, y1_label="Out", y2_label="In", y2_channel_names=["D9"])
    assert _labels(base)[:2] == ["Out - (a)", "In - (D9)"]


@pytest.mark.parametrize(
    "prefs", [None, {"y": True, "x": False, "e": False, "u": True}, {"u": True}]
)
def test_lqr_plot_follows_preferences(base, prefs):
    if prefs:
        base.plot_prefs = prefs
    base._start_updatable_plot_lqr(show_pwm_axis=True)
    data = {"ch": [1.0, 2.0]}
    base._update_plot_lqr([0, 1], data, data, data, data)
    assert list(base.ax_map) == [k for k, on in base.plot_prefs.items() if on]
    assert all(ax.listDataItems() for ax in base.ax_map.values())
    _, (low, high) = base.ax_map["u"].vb.viewRange()
    _, pwm_range = base.ax_u_pwm.viewRange()
    np.testing.assert_allclose(pwm_range, (low * 51, high * 51), rtol=1e-3, atol=1e-3)


def test_lqr_plot_with_nothing_selected(base):
    base.plot_prefs = {k: False for k in "yxeu"}
    base._start_updatable_plot_lqr()
    base._update_plot_lqr([], {}, {}, {}, {})
    assert base.fig is None


def test_error_windows_show_message(base, errors):
    base._dim_error("bad matrix")
    assert errors[0] == "bad matrix"


def test_nidaq_info(base, nidaq):
    base._nidaq_info()
    assert base.device_names == ["Dev1"] and base.device_type == ["USB-FAKE"]
    assert base.device_categories == ["USBDAQ"]


def test_without_nidaq_driver(base, no_nidaq, errors):
    base._nidaq_info()
    assert base.device_names == []
    assert base._check_nidaq_availability() is False and "NI-DAQmx" in errors[0]


def test_nidaq_available(base):
    assert base._check_nidaq_availability() is True


def test_clickable_line_edit(qtbot):
    from PySide6.QtCore import Qt

    widget = ClickableLineEdit()
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.clicked, timeout=500):
        qtbot.mouseClick(widget, Qt.LeftButton)


def test_locate_helpers_use_platform_separators(qtbot, monkeypatch, tmp_path):
    """Browse helpers must normalize paths for the current OS instead of forcing backslashes (B18)."""
    import os

    from PySide6.QtWidgets import QFileDialog, QLineEdit

    from pydaq.guis.gui_helpers import locate_dat_file, locate_directory

    line_edit = QLineEdit()
    qtbot.addWidget(line_edit)
    chosen_dir = tmp_path.as_posix()
    chosen_file = (tmp_path / "data.dat").as_posix()

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: chosen_dir)
    locate_directory(None, line_edit)
    assert line_edit.text() == os.path.normpath(chosen_dir)

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (chosen_file, ""))
    locate_dat_file(None, line_edit)
    assert line_edit.text() == os.path.normpath(chosen_file)


def test_import_without_the_driver(monkeypatch):
    """A second copy of the module, imported as if nidaqmx were not installed."""
    monkeypatch.setitem(sys.modules, "nidaqmx", None)
    spec = importlib.util.spec_from_file_location("pydaq.utils._no_driver", base_module.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert not module.NIDAQ_AVAILABLE and module.nidaqmx is None
    assert module.TerminalConfiguration.RSE == "RSE"


def test_import_does_not_probe_nidaq_driver(monkeypatch, errors):
    """Importing pydaq.utils.base must not call nidaqmx.system.System.local() (B7)."""
    import nidaqmx

    calls = []

    def failing_local():
        calls.append(True)
        raise OSError("broken NI-DAQmx driver")

    monkeypatch.setattr(nidaqmx.system.System, "local", staticmethod(failing_local))
    spec = importlib.util.spec_from_file_location("pydaq.utils._lazy_driver", base_module.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert calls == []

    obj = module.Base()
    assert obj._check_nidaq_availability() is False
    assert len(calls) >= 1
    assert "NI-DAQmx" in errors[0]

    obj._nidaq_info()
    assert obj.device_names == []


def test_package_and_utils_import_without_pyside6(monkeypatch):
    """Importing the package and core utilities must not launch or load Qt."""
    import pydaq
    from pydaq.utils import signals as signals_module

    for name in list(sys.modules):
        if name == "PySide6" or name.startswith("PySide6."):
            monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setitem(sys.modules, "PySide6", None)

    for label, mod_file in [
        ("_no_qt_pydaq", pydaq.__file__),
        ("pydaq.utils._no_qt_base", base_module.__file__),
        ("pydaq.utils._no_qt_signals", signals_module.__file__),
    ]:
        spec = importlib.util.spec_from_file_location(label, mod_file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)


def test_get_default_desktop_path(monkeypatch, tmp_path):
    """Default desktop path uses ~/Desktop, localized XDG_DESKTOP_DIR, or falls back to ~."""
    import os

    home = tmp_path / "home_user"
    home.mkdir()
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(home) if p == "~" else p)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)

    # 1. Fallback to home when neither Desktop nor user-dirs.dirs exists
    assert base_module.get_default_desktop_path() == str(home)

    # 2. Localized Linux XDG desktop (e.g., Portuguese Ubuntu)
    pt_desktop = home / "Área de trabalho"
    pt_desktop.mkdir()
    cfg_dir = home / ".config"
    cfg_dir.mkdir()
    (cfg_dir / "user-dirs.dirs").write_text(
        'XDG_DESKTOP_DIR="$HOME/Área de trabalho"\n', encoding="utf-8"
    )
    assert base_module.get_default_desktop_path() == str(pt_desktop)

    # 3. Standard ~/Desktop takes precedence when present
    en_desktop = home / "Desktop"
    en_desktop.mkdir()
    assert base_module.get_default_desktop_path() == str(en_desktop)


def test_timestamp_export_does_not_pad_incomplete_channels_or_replace_existing_file(base, tmp_path):
    target = tmp_path / "states_time.dat"
    target.write_text("0 0\n")
    with pytest.raises(ValueError, match="Unequal timestamp"):
        base._save_data({"ai0": [0, 1], "ai1": [0]}, target.name)
    assert target.read_text() == "0 0\n"


def test_calibration_accepts_signed_expressions_but_preserves_input_on_invalid_terms(base, capsys):
    assert base._eval_calibration_equation(2.0, "-x + (+0.5)", "sensor") == -1.5
    for expression, detail in (("True", "constant"), ("x + y", "variable")):
        assert base._eval_calibration_equation(2.0, expression, "sensor") == 2.0
        assert f"Unsupported {detail}" in capsys.readouterr().out


def test_align_held_input_for_plot_snaps_write_edges_to_preceding_sample():
    import numpy as np

    # Arduino: ADC read at 1.50003 s, step written 140 us later at 1.50017 s, next read at 1.51003 s
    t_ard = np.array([1.49003, 1.50003, 1.51003, 1.52003])
    u_ard = np.array([0.0, 0.0, 5.0, 5.0])
    w_ard = np.array([0.00017, 0.00017, 1.50017, 1.50017])
    x_ard, y_ard = base_module.align_held_input_for_plot(t_ard, u_ard, w_ard)
    edge_ard = x_ard[np.argmax(y_ard > 0)]
    assert edge_ard == pytest.approx(1.50003)

    # NI-DAQ software-timed: ADC read at 1.50005 s, AO written 1.15 ms later at 1.50120 s
    t_ni = np.array([1.49005, 1.50005, 1.51005])
    u_ni = np.array([0.0, 5.0, 5.0])
    w_ni = np.array([0.0, 1.50120, 1.50120])
    x_ni, y_ni = base_module.align_held_input_for_plot(t_ni, u_ni, w_ni, initial=0.0)
    edge_ni = x_ni[np.argmax(y_ni > 0)]
    assert edge_ni == pytest.approx(1.50005)

    # NI-DAQ hardware-timed: shared clock (write == read) stays unchanged
    t_hw = np.array([0.0, 0.01, 0.02])
    u_hw = np.array([0.0, 5.0, 5.0])
    x_hw, y_hw = base_module.align_held_input_for_plot(t_hw, u_hw, t_hw)
    edge_hw = x_hw[np.argmax(y_hw > 0)]
    assert edge_hw == pytest.approx(0.01)

    # Unknown commands (NaN write timestamps) remain NaN gaps
    w_gap = np.array([0.0, np.nan, 0.0201])
    x_gap, y_gap = base_module.align_held_input_for_plot(t_hw, u_hw, w_gap)
    assert np.any(np.isnan(y_gap))


def test_update_plot_never_places_step_edge_after_output_sample(qtbot, base):
    import numpy as np

    base._start_updatable_plot(title_str="Step alignment test")
    qtbot.addWidget(base.fig)
    t_read = np.array([1.49003, 1.50003, 1.51003, 1.52003])
    y_out = np.array([0.0, 0.0, 1.2, 2.5])
    u_in = np.array([0.0, 0.0, 5.0, 5.0])
    t_write = np.array([0.00017, 0.00017, 1.50017, 1.50017])

    base._update_plot(
        t_read, y_out, y2_values=u_in, y2_times=t_write, y1_label="Output", y2_label="Input"
    )
    x_in, y_in = base.fig.plot_widget.curve("y2:single").getData()
    step_x = x_in[np.argmax(y_in > 0)]
    assert step_x == pytest.approx(1.50003)
    base._close_plot_window()


def test_update_plot_does_not_duplicate_input_curve_for_extra_ai_channels(qtbot, base):
    import numpy as np

    base._start_updatable_plot(title_str="2ch step")
    qtbot.addWidget(base.fig)
    t_a0 = np.array([0.0, 0.01, 0.02])
    t_a1 = np.array([0.005, 0.015, 0.025])
    u = np.array([0.0, 5.0, 5.0])
    w = np.array([0.0, 0.0151, 0.0151])
    base._update_plot(
        {"A0": t_a0, "A1": t_a1},
        {"A0": np.array([0.0, 0.0, 1.0]), "A1": np.array([0.0, 0.0, 5.0])},
        y2_values={"A0": u, "A1": u},
        y2_times=w,
        y1_label="Output",
        y2_label="Input",
        channel_names=["A0", "A1"],
        y2_channel_names=["D9"],
    )
    curves = base.fig.plot_widget._curves
    assert "y1:A0" in curves and "y1:A1" in curves
    assert "y2:A0" in curves
    assert "y2:A1" not in curves
    assert curves["y2:A0"].opts["name"] == "Input - (D9)"
    base._close_plot_window()


def test_experiment_folder_creates_unique_timestamped_subfolders(tmp_path):
    from datetime import datetime

    from pydaq.utils.base import experiment_folder

    stamp = datetime(2026, 12, 25, 11, 15, 0)
    first = experiment_folder(tmp_path, "data_acquisition", now=stamp)
    second = experiment_folder(tmp_path, "data_acquisition", now=stamp)
    third = experiment_folder(tmp_path, "data_acquisition", now=stamp)

    assert first == tmp_path / "data_acquisition_2026-12-25_11-15-00"
    assert second == tmp_path / "data_acquisition_2026-12-25_11-15-00_02"
    assert third == tmp_path / "data_acquisition_2026-12-25_11-15-00_03"
    assert all(p.is_dir() for p in (first, second, third))


def test_save_timing_json_merges_sections_into_single_json_file(tmp_path):
    import json

    from pydaq.utils.base import build_timing_summary, save_timing_json

    summary = build_timing_summary([0.0, 0.05, 0.10, 0.15], 0.05, source="simulation", expected=4)
    assert summary["unit"] == "s"
    assert summary["source"] == "simulation"
    assert summary["samples"] == 4
    assert summary["regular"] is True and summary["complete"] is True and summary["valid"] is True
    assert summary["intervals_s"]["min"] == pytest.approx(0.05)

    save_timing_json(tmp_path, summary)
    save_timing_json(tmp_path, {"bits": 5}, section="prbs_design")
    save_timing_json(tmp_path, {"points": []}, section="static_sweep")

    json_files = list(tmp_path.glob("*.json"))
    assert [f.name for f in json_files] == ["timing.json"]
    saved = json.loads((tmp_path / "timing.json").read_text(encoding="utf-8"))
    assert saved["source"] == "simulation"
    assert saved["prbs_design"] == {"bits": 5}
    assert saved["static_sweep"] == {"points": []}
