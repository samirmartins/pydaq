"""Virtual Lab adapters over unmodified PYDAQ v0.0.9 modules.

PYDAQ desktop is the single source of truth. This module isolates the browser
runtime adaptations (headless result capture, release-order OFR projection,
and headless mirrors of Qt-coupled desktop helpers) so that pydaq/ remains
100% unchanged.
"""

from __future__ import annotations

import ast
import builtins
from importlib.metadata import version
from itertools import islice, product
from types import FunctionType, MethodType, SimpleNamespace

import numpy as np
from sysidentpy.metrics import root_relative_squared_error
from sysidentpy.model_structure_selection import FROLS

from pydaq.system_identification import SystemIdentification
from pydaq.utils.base import save_timing_json
from pydaq.utils.excitation import save_excitation_record
from pydaq.utils.identification import (
    BASES,
    INFORMATION_CRITERIA,
    ORDER_SELECTION_METHODS,
    SELECTION_METHODS,
    method_compatibility_issue,
)
from pydaq.utils.offline_identification import plan_partition as _pydaq_plan_partition

from .projection import fit_selector

SEARCH_SECONDS = 90


def _local(function, bindings):
    clone = FunctionType(
        function.__code__,
        {**function.__globals__, **bindings},
        function.__name__,
        function.__defaults__,
        function.__closure__,
    )
    clone.__kwdefaults__ = function.__kwdefaults__
    return clone


def _release_fit_once(model, **data):
    del model.fit
    return fit_selector(model, **data)


def _release_selector(cls):
    def _create(*args, **kwargs):
        model = cls(*args, **kwargs)
        model.fit = MethodType(_release_fit_once, model)
        return model

    return _create


class _SelectorModuleProxy:
    def __init__(self, module):
        self._module = module
        self.MERR = _release_selector(module.MERR)

    def __getattr__(self, name):
        return getattr(self._module, name)


def _estimate_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name == "sysidentpy" and fromlist and "model_structure_selection" in fromlist and level == 0:
        from sysidentpy import model_structure_selection

        return SimpleNamespace(model_structure_selection=_SelectorModuleProxy(model_structure_selection))
    return builtins.__import__(name, globals, locals, fromlist, level)


_ORIG_ESTIMATE_MODEL = SystemIdentification._estimate_model

_estimate_with_release_projection = _local(
    _ORIG_ESTIMATE_MODEL,
    {
        "FROLS": _release_selector(FROLS),
        "__builtins__": {**vars(builtins), "__import__": _estimate_import},
    },
)

_capture_identification = _local(
    SystemIdentification._show_identification,
    {
        "display_formated_results": lambda _rows: None,
        "plot_combined_results_with_metrics": lambda **kwargs: kwargs,
    },
)


class VirtualLabSystemIdentification(SystemIdentification):
    """SystemIdentification subclass with headless capture and release-order projection."""

    def _estimate_model(self, *args, **kwargs):
        current = SystemIdentification._estimate_model
        if current is _ORIG_ESTIMATE_MODEL:
            return _estimate_with_release_projection(self, *args, **kwargs)
        return current(self, *args, **kwargs)

    def _identification_result(self, record, fit):
        """Prepare the validation plots and model panel without opening a Qt window."""
        _capture_identification(self, record, fit)
        return self.results_window

    def _comparison_result(self, record, original, alternative, saved_name=None):
        """Evaluate both models over the same validation samples and initial conditions."""
        models = original.model, alternative.model
        warmup = max(model.max_lag for model in models)
        _, command, _, response = record.partitions()
        measured = response[warmup:].ravel()
        if len(measured) < 2:
            raise ValueError("Comparison needs at least two validation samples after the largest lag.")
        rows, predictions = [], []
        for fit, model in zip((original, alternative), models):
            start = warmup - model.max_lag
            prediction = model.predict(X=command[start:], y=response[start:])[model.max_lag:].ravel()
            if len(prediction) != len(measured):
                raise ValueError("The model did not predict over the shared validation interval.")
            predictions.append(prediction)
            rrse = root_relative_squared_error(measured, prediction) if np.ptp(measured) else np.nan
            if fit is alternative and saved_name:
                label = f"Saved .syspy · {saved_name} · lag {model.max_lag}"
            else:
                estimator = type(model.estimator).__name__
                label = f"{self._fit_label(fit)} · {estimator} · lag {model.max_lag}"
            rows.append((label, model.n_terms, rrse))
        time = record.time[record.split + warmup:record.end]
        return time, measured, predictions, rows


def write_ddc_recording(folder, result, basis):
    """Headless mirror of pydaq.guis.presentation._write_ddc_recording."""
    data = result.get("data", {}).copy()
    excitation = result.get("excitation")
    if excitation is not None:
        save_excitation_record(
            folder,
            excitation,
            data.pop("collection_time"),
            data.pop("requested_prbs"),
            data.pop("collection_input"),
            data.pop("collection_output"),
        )
    time = data.pop("control_time", [])
    clocks = result.get("clocks", {})
    timing = result.get("timing", {}).copy()
    timing.update({phase: clock.summary() for phase, clock in clocks.items()})
    for key in ("requested_prbs", "requested_control", "control_action" if clocks else "pwm_level"):
        data.pop(key, None)
    for phase in ("collection", "control"):
        # Arduino keeps the original firmware events. NI simulation uses the read time for both.
        if phase in clocks or timing.get(phase, {}).get("source") == "simulation":
            data.pop(f"{phase}_write_time", None)

    applied = ("pwm_count", "pwm_level") if clocks else ("applied_voltage_v", "control_action")
    tables = {
        "prbs.dat": (
            ("time_s", "collection_time"),
            ("applied_voltage_v", "collection_input"),
            ("measurement_v", "collection_output"),
        ),
        "measurement.dat": (("setpoint_v", "reference"), ("measurement_v", "measurement")),
        "control_action.dat": (applied, ("before_limits_v", "raw_control")),
    }
    for name, fields in tables.items():
        columns = {label: data.pop(key) for label, key in fields if key in data}
        if columns:
            np.savetxt(folder / name, np.column_stack(list(columns.values())), header=" ".join(columns))
    np.savetxt(folder / "time.dat", time)
    if not timing and result.get("ok"):
        timing["source"] = "simulation"
    rho = result.get("rho")
    beta = result.get("beta")
    timing.update(
        controller_basis=beta if beta is not None else ast.literal_eval(basis),
        controller_coefficients=np.asarray(rho).tolist() if rho is not None else None,
        diagnostics=data,
    )
    save_timing_json(folder, timing)
    if excitation is None and result.get("prbs_design") is not None:
        save_timing_json(folder, result["prbs_design"], section="prbs_design")


def validation_text(validation):
    """Format the validation summary identically to pydaq.guis.realtime_plot._validation_text."""
    rrse = validation["rrse"]
    score = f"{rrse:.4g}" if np.isfinite(rrse) else "Unavailable"
    return (
        f"{validation['model']}\nValidation RRSE {score}\n"
        f"{validation['training']} training samples · {validation['validation']} validation samples"
    )


def identification_report(panel, metric_rows):
    """Format the markdown identification report identically to pydaq.guis.realtime_plot."""
    def table(rows):
        rows = [[str(v).strip() for v in row] for row in rows]
        return "\n".join(
            [
                "| " + " | ".join(rows[0]) + " |",
                "|" + " --- |" * len(rows[0]),
                *("| " + " | ".join(row) + " |" for row in rows[1:]),
            ]
        )

    metrics = [["Metric", "Value"], *metric_rows]
    parts = ["# PYDAQ identification report", ""]
    if panel.get("validation"):
        parts += ["## Validation summary", "", *validation_text(panel["validation"]).splitlines(), ""]
    if panel.get("warning"):
        parts += [f"> {panel['warning']}", ""]
    parts += ["## Model", "", *(f"{text}\n" for text in panel["equation_texts"][1:])]
    for domain, section in panel.get("transfers", {}).items():
        parts += [f"### {domain}", ""]
        if "latex" in section:
            parts += [section["latex"], ""]
        parts += [section["note"], ""]
    parts += ["## Regressors", "", table(panel["err_rows"]), "", "## Validation metrics", "", table(metrics), ""]
    return "\n".join(parts)


def _balanced_grid(options, ranges):
    """Rotate methods and visit opposite ends of each order range first."""
    inputs, outputs, degrees = ranges

    def spread(values):
        for i in range(len(values)):
            yield values[i // 2 if i % 2 == 0 else -(i // 2) - 1]

    def candidates(choices):
        for k, out, inp in product(range(len(degrees)), range(len(outputs)), range(len(inputs))):
            for i, choice in enumerate(choices):
                orders = bilinear if choice[1] == "bilinear" else degree_order
                if k < len(orders):
                    # Cyclic offsets preserve the full Cartesian product for each choice.
                    yield (
                        orders[(k + inp + out + i) % len(orders)],
                        input_order[(inp + i) % len(inputs)],
                        output_order[(out + inp + i) % len(outputs)],
                        choice,
                    )

    input_order, output_order = tuple(spread(inputs)), tuple(spread(outputs))
    degree_order = tuple(spread(degrees))
    bilinear = tuple(d for d in degree_order if d >= 2)
    groups = {}
    for choice in options:
        groups.setdefault(choice[0], []).append(choice)
    active = [candidates(group) for group in groups.values()]
    while active:
        for stream in active.copy():
            item = next(stream, None)
            if item is None:
                active.remove(stream)
            else:
                yield item


def candidate_grid(current, ranges, methods, bases, criteria, estimators, budget, *, external=False):
    """Build the balanced, budgeted candidate stream mirroring pydaq.guis.offline_identification."""
    compatible = [
        (method, basis, criterion, estimator)
        for method, basis in product(methods, bases)
        if not method_compatibility_issue(method, basis, False)
        for criterion in (criteria if method in ORDER_SELECTION_METHODS else ("aic",))
        for estimator in estimators
    ]
    if not compatible and not external:
        raise ValueError("Choose at least one compatible method, basis, criterion and estimator.")

    def make(method, basis, criterion, estimator, inp, out, degree):
        method_options = current.get("method_options", {}) if method == current.get("selection_method") else {}
        basis_options = current.get("basis_options", {}) if basis == current.get("basis") else {}
        estimator_options = current.get("estimator_options", {}) if estimator == current.get("estimator") else {}
        return {
            **current,
            "inp_lag": inp,
            "out_lag": out,
            "degree": degree,
            "selection_method": method,
            "basis": basis,
            "information_criterion": criterion,
            "estimator": estimator,
            "ext_lsq": False,
            "method_options": method_options,
            "basis_options": basis_options,
            "estimator_options": estimator_options,
        }

    if compatible:
        spaces = _balanced_grid(compatible, ranges)
        candidates = [make(*choice, inp, out, degree) for degree, inp, out, choice in islice(spaces, budget)]
    else:
        candidates = []
    if not candidates and not external:
        raise ValueError("No compatible model matches these ranges.")
    n_lags = len(ranges[0]) * len(ranges[1])
    total = sum(
        n_lags * (len(ranges[2]) - int(basis == "bilinear" and 1 in ranges[2]))
        for _, basis, _, _ in compatible
    )
    return candidates, total


def candidate_label(settings):
    method = settings["selection_method"]
    if method == "syspy":
        return f"Saved .syspy · {settings['label']}"
    name = SELECTION_METHODS[method]
    if method in ORDER_SELECTION_METHODS:
        name += " / " + INFORMATION_CRITERIA[settings["information_criterion"]]
    return (
        f"{name} · {BASES[settings['basis']]} · {settings['estimator']} · "
        f"input lag {settings['inp_lag']} · output lag {settings['out_lag']} · degree {settings['degree']}"
    )


def search_display(record, result, exploratory):
    rows = [(candidate_label(item.settings), str(item.model.n_terms), f"{item.rrse:.6g}") for item in result.ranked]
    rows += [(candidate_label(settings), "—", reason) for settings, reason in result.rejected]
    part = result.partition
    measured = part.test_score
    details = (
        f"{measured.stop - measured.start} scored samples · "
        f"{record.time[measured.start]:.4g}–{record.time[measured.stop - 1]:.4g} s"
    )
    score = (
        f"Reserved test RRSE {result.test_rrse:.6g}"
        if result.test_rrse is not None
        else f"Reserved test unavailable · {result.test_issue}"
    )
    prefix = "Exploratory · " if exploratory else ""
    test_label = f"{prefix}{score} · {details}"
    status = (
        f"{len(result.ranked)} ranked / {len(result.rejected)} rejected / "
        f"{result.skipped} skipped · {result.elapsed:.3g} s"
    )
    return rows, test_label, status


def search_report(record, result, exploratory):
    part = result.partition
    intervals = {}
    for label in ("training", "validation", "test", "validation_score", "test_score"):
        region = getattr(part, label)
        intervals[label] = {
            "indices": [record.offset + region.start, record.offset + region.stop],
            "count": region.stop - region.start,
            "time_s": [float(record.time[region.start]), float(record.time[region.stop - 1])],
        }
    return dict(
        schema="pydaq-offline-identification-v1",
        exploratory=exploratory,
        versions={package: version(package) for package in ("sysidentpy", "numpy", "scipy")},
        intervals=intervals,
        lag_warmup=part.lag,
        skipped=result.skipped,
        seconds=result.elapsed,
        test_rrse=result.test_rrse,
        test_issue=result.test_issue,
        ranking=[
            dict(model=item.settings, n_terms=int(item.model.n_terms), validation_rrse=item.rrse)
            for item in result.ranked
        ],
        rejected=[dict(model=settings, reason=reason) for settings, reason in result.rejected],
    )


def plan_partition(start, end, block_samples, lag, shares=(60, 20, 20)):
    """Validate shares before delegating to pydaq.utils.offline_identification.plan_partition."""
    if len(shares) != 3 or not all(np.isfinite(shares)) or min(shares) <= 0 or not np.isclose(sum(shares), 100):
        raise ValueError("Training, validation and test shares must be positive and total 100%.")
    return _pydaq_plan_partition(start, end, block_samples, lag, shares)
