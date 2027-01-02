"""Direct parity and isolation tests for Virtual Lab adapters over unmodified PYDAQ v0.0.9."""

from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pydaq.guis import offline_identification as desktop_offline
from pydaq.guis import presentation as desktop_presentation
from pydaq.guis import realtime_plot as desktop_plot
from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationFit, IdentificationRecord
from pydaq.utils.offline_identification import CandidateResult, OfflinePartition, OfflineSearchResult
from virtual_lab.sim_web import pydaq_adapter as adapter

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_pydaq_package_remains_isolated_and_at_v0010():
    """The Virtual Lab lives strictly outside pydaq/ and never enters packaging or alters version."""
    assert not (REPO_ROOT / "pydaq" / "sim_web").exists()

    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["version"] == "0.0.10"

    pkg_cfg = config["tool"]["setuptools"]["packages"]["find"]
    assert pkg_cfg["include"] == ["pydaq*"]
    root = REPO_ROOT / pkg_cfg["where"][0]
    all_pkgs = sorted(
        ".".join(p.parent.relative_to(root).parts)
        for p in root.rglob("__init__.py")
        if not any(part.startswith(".") or part == "node_modules" for part in p.relative_to(root).parts)
    )
    discovered = [
        name for name in all_pkgs
        if any(fnmatch.fnmatchcase(name, pat) for pat in pkg_cfg["include"])
        and not any(fnmatch.fnmatchcase(name, pat) for pat in pkg_cfg["exclude"])
    ]
    assert discovered
    assert all(name == "pydaq" or name.startswith("pydaq.") for name in discovered)
    assert all("sim_web" not in name and "virtual_lab" not in name for name in discovered)


def test_twin_system_identification_does_not_mutate_pydaq_or_sysidentpy():
    """Fitting with VirtualLabSystemIdentification leaves desktop SystemIdentification and SysIdentPy clean."""
    from sysidentpy.model_structure_selection import FROLS, MERR

    orig_estimate = SystemIdentification._estimate_model
    orig_show = SystemIdentification._show_identification
    orig_frols_fit = FROLS.fit
    orig_merr_fit = MERR.fit

    rng = np.random.default_rng(11)
    n = 90
    u = np.where((np.arange(n) // 5) % 2 == 0, 1.0, 3.0)
    y = np.zeros(n, dtype=float)
    for k in range(1, n):
        y[k] = 0.7 * y[k - 1] + 0.3 * u[k - 1] + 0.005 * rng.standard_normal()
    t = np.arange(n, dtype=float) * 0.1
    record = IdentificationRecord(u, y, t, 0, 60, n, (0.1, "s"), None)

    twin = adapter.VirtualLabSystemIdentification(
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
    fit = twin._fit_record(record)
    assert "fit" not in fit.model.__dict__
    assert "error_reduction_ratio" not in fit.model.__dict__
    assert "optimize" not in fit.model.estimator.__dict__

    payload = twin._identification_result(record, fit)
    assert "model_panel" in payload and "metrics_namelist" in payload

    assert SystemIdentification._estimate_model is orig_estimate
    assert SystemIdentification._show_identification is orig_show
    assert FROLS.fit is orig_frols_fit
    assert MERR.fit is orig_merr_fit


def test_comparison_result_validation_and_saved_label():
    """Comparison helper validates interval length, prediction length, and .syspy labels."""
    u = np.linspace(0.5, 4.5, 20)
    y = 0.5 * u
    t = np.arange(20, dtype=float) * 0.1
    twin = adapter.VirtualLabSystemIdentification(
        device="Arduino", ts=0.1, plot_mode="no", save=False, degree=1, out_lag=1, inp_lag=1
    )

    class _StubModel:
        def __init__(self, lag, offset=0.0, bad_len=False):
            self.max_lag = lag
            self.n_terms = 1
            self.estimator = SimpleNamespace()
            self.basis_function = SimpleNamespace(label="Polynomial")
            self._offset = offset
            self._bad_len = bad_len

        def predict(self, X, y):
            out = np.asarray(y, dtype=float) + self._offset
            return out[:-1] if self._bad_len else out

    short_rec = IdentificationRecord(u, y, t, 0, 17, 20, (0.1, "s"), None)
    m_lag2 = _StubModel(lag=2)
    with pytest.raises(ValueError, match="at least two validation samples"):
        twin._comparison_result(short_rec, IdentificationFit(m_lag2, None, 0.0, "frols"),
                                IdentificationFit(m_lag2, None, 0.0, "frols"))

    full_rec = IdentificationRecord(u, y, t, 0, 10, 20, (0.1, "s"), None)
    with pytest.raises(ValueError, match="shared validation interval"):
        twin._comparison_result(full_rec, IdentificationFit(_StubModel(1), None, 0.0, "frols"),
                                IdentificationFit(_StubModel(1, bad_len=True), None, 0.0, "frols"))

    time_v, measured, preds, rows = twin._comparison_result(
        full_rec,
        IdentificationFit(_StubModel(1, 0.01), None, 0.0, "frols"),
        IdentificationFit(_StubModel(1, 0.02), None, 0.0, "syspy"),
        saved_name="plant.syspy",
    )
    assert len(time_v) == len(measured) == len(preds[0]) == len(preds[1])
    assert rows[1][0] == "Saved .syspy · plant.syspy · lag 1"


def test_write_ddc_recording_matches_desktop_byte_for_byte(tmp_path):
    """Virtual Lab write_ddc_recording produces identical files to pydaq.guis.presentation._write_ddc_recording."""
    class _Clock:
        def summary(self):
            return {"count": 3, "period_s": 0.1}

    cases = [
        (
            "hardware_clock",
            {
                "data": {
                    "collection_time": [0.0, 0.1, 0.2],
                    "collection_input": [1.0, 2.0, 1.0],
                    "collection_output": [0.5, 0.8, 0.9],
                    "collection_write_time": [0.0, 0.1, 0.2],
                    "control_time": [0.0, 0.1, 0.2],
                    "control_write_time": [0.0, 0.1, 0.2],
                    "reference": [2.0, 2.0, 2.0],
                    "measurement": [1.1, 1.6, 1.9],
                    "pwm_level": [100, 120, 110],
                    "control_action": [2.0, 2.4, 2.2],
                    "raw_control": [2.0, 2.5, 2.2],
                    "requested_prbs": [1.0, 2.0, 1.0],
                    "requested_control": [2.0, 2.4, 2.2],
                },
                "clocks": {"collection": _Clock(), "control": _Clock()},
                "rho": np.array([0.4, -0.1]),
                "beta": None,
                "prbs_design": {"bits": 5, "tb": 1},
            },
            "[1, -1]",
        ),
        (
            "simulation_excitation",
            {
                "ok": True,
                "data": {
                    "collection_time": [0.0, 0.1, 0.2],
                    "requested_prbs": [1.0, 2.0, 1.0],
                    "collection_input": [1.0, 2.0, 1.0],
                    "collection_output": [0.4, 0.7, 0.8],
                    "control_time": [0.0, 0.1],
                    "reference": [2.5, 2.5],
                    "measurement": [1.2, 2.1],
                    "control_action": [1.5, 1.8],
                    "raw_control": [1.5, 1.8],
                },
                "excitation": {"kind": "aprbs", "parameters": {"seed": 7}, "recorded_samples": 3},
                "rho": np.array([0.3]),
                "beta": [1],
            },
            None,
        ),
    ]

    for label, payload, basis in cases:
        desktop_dir = tmp_path / f"{label}_desktop"
        twin_dir = tmp_path / f"{label}_twin"
        desktop_dir.mkdir()
        twin_dir.mkdir()

        def _clone(d):
            out = dict(d)
            out["data"] = {k: list(v) for k, v in d["data"].items()}
            return out

        desktop_presentation._write_ddc_recording(desktop_dir, _clone(payload), basis)
        adapter.write_ddc_recording(twin_dir, _clone(payload), basis)

        desktop_files = sorted(p.name for p in desktop_dir.iterdir())
        twin_files = sorted(p.name for p in twin_dir.iterdir())
        assert twin_files == desktop_files
        for name in desktop_files:
            assert (twin_dir / name).read_bytes() == (desktop_dir / name).read_bytes(), f"Mismatch in {label}/{name}"


def test_identification_report_matches_desktop_byte_for_byte(tmp_path, monkeypatch, qtbot):
    """Virtual Lab validation_text and identification_report match pydaq.guis.realtime_plot exactly."""
    from PySide6 import QtWidgets

    validation = {"model": "FROLS · AIC", "rrse": 0.04215, "training": 120, "validation": 40}
    assert adapter.validation_text(validation) == desktop_plot._validation_text(validation)

    nan_validation = {"model": "FROLS · AIC", "rrse": float("nan"), "training": 120, "validation": 40}
    assert adapter.validation_text(nan_validation) == desktop_plot._validation_text(nan_validation)

    panel = {
        "validation": validation,
        "warning": "Sample warning",
        "equation_texts": ["Mathematical Model", "$y_k = 0.7 y_{k-1} + 0.3 x_{k-1}$"],
        "transfers": {
            "Discrete-time": {"latex": "$H(z) = \\frac{0.3 z^{-1}}{1 - 0.7 z^{-1}}$", "note": "Ts = 0.1 s"},
            "Continuous-time": {"note": "Not available"},
        },
        "err_rows": [["Regressors", "Parameters", "ERR"], ["y(k-1)", "0.7", "0.95"]],
    }
    metric_rows = [["RRSE", "0.0421"], ["RMSE", "0.0150"]]

    table = QtWidgets.QTableWidget(len(metric_rows), 2)
    qtbot.addWidget(table)
    for r, row in enumerate(metric_rows):
        for c, val in enumerate(row):
            table.setItem(r, c, QtWidgets.QTableWidgetItem(val))

    dest = tmp_path / "desktop_report.md"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(dest), "Markdown (*.md)"))
    desktop_plot._export_model_report(None, table, panel)

    assert adapter.identification_report(panel, metric_rows) == dest.read_text(encoding="utf-8")


def test_offline_helpers_match_desktop_and_validate_edges():
    """Offline candidate grid, labels, display, report, and plan_partition match desktop semantics."""
    options = [("frols", "polynomial", "aic", "LeastSquares"), ("aols", "bilinear", "aic", "LeastSquares")]
    ranges = ([1, 2], [1, 2], [1, 2])
    assert list(adapter._balanced_grid(options, ranges)) == list(desktop_offline._balanced_grid(options, ranges))

    current = {"selection_method": "frols", "basis": "polynomial", "estimator": "LeastSquares",
               "method_options": {}, "basis_options": {}, "estimator_options": {}}
    with pytest.raises(ValueError, match="compatible method"):
        adapter.candidate_grid(current, ranges, ["merr"], ["fourier"], ["aic"], ["LeastSquares"], 10)
    with pytest.raises(ValueError, match="No compatible model"):
        adapter.candidate_grid(current, ([1], [1], [1]), ["frols"], ["bilinear"], ["aic"], ["LeastSquares"], 10)
    ext_candidates, ext_total = adapter.candidate_grid(
        current, ranges, ["merr"], ["fourier"], ["aic"], ["LeastSquares"], 10, external=True
    )
    assert ext_candidates == [] and ext_total == 0

    candidates, total = adapter.candidate_grid(
        current, ranges, ["frols", "aols"], ["polynomial", "bilinear"], ["aic"], ["LeastSquares"], 6
    )
    assert len(candidates) == 6 and total > 6
    assert adapter.candidate_label({"selection_method": "syspy", "label": "saved.syspy"}) == "Saved .syspy · saved.syspy"
    assert "AOLS" in adapter.candidate_label(
        {"selection_method": "aols", "basis": "polynomial", "estimator": "LeastSquares",
         "inp_lag": 1, "out_lag": 1, "degree": 1}
    )

    t = np.arange(30, dtype=float) * 0.1
    rec = IdentificationRecord(np.ones(30), np.ones(30), t, 0, 0, 30, (0.1, "s"), None)
    part = OfflinePartition(slice(0, 18), slice(18, 24), slice(24, 30), lag=1)
    stub = SimpleNamespace(n_terms=2)
    search_res = OfflineSearchResult(
        partition=part,
        ranked=(CandidateResult(candidates[0], stub, 0.05, np.ones(5)),),
        rejected=((candidates[1], "failed"),),
        skipped=1,
        elapsed=0.25,
        test_rrse=None,
        test_prediction=None,
        test_issue="constant output",
    )
    rows, test_label, status = adapter.search_display(rec, search_res, exploratory=True)
    assert len(rows) == 2
    assert test_label.startswith("Exploratory · Reserved test unavailable · constant output")
    assert "1 ranked / 1 rejected / 1 skipped" in status
    report = adapter.search_report(rec, search_res, exploratory=True)
    assert report["schema"] == "pydaq-offline-identification-v1"
    assert report["test_issue"] == "constant output"

    with pytest.raises(ValueError, match="total 100%"):
        adapter.plan_partition(0, 100, None, 1, shares=(50, 50, 10))
    planned = adapter.plan_partition(0, 100, None, 1, shares=(60, 20, 20))
    assert sum(planned.counts) == 100
