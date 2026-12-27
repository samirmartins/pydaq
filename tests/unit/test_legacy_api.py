"""Older experiment scripts remain usable during the naming transition."""

import importlib
import inspect
import warnings

import pytest


@pytest.mark.parametrize(
    "old,legacy,new,current",
    [
        ("get_data", "GetData", "data_acquisition", "DataAcquisition"),
        ("send_data", "SendData", "signal_generation", "SignalGeneration"),
        ("step_response", "StepResponse", "open_loop_experiment", "OpenLoopExperiment"),
        ("get_model", "GetModel", "system_identification", "SystemIdentification"),
    ],
)
def test_experiment_aliases(old, legacy, new, current, monkeypatch):
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        module = importlib.import_module(f"pydaq.{new}")
    with pytest.warns(DeprecationWarning, match=f"pydaq.{new}") as notices:
        alias = __import__(f"pydaq.{old}", fromlist=[legacy])
    assert notices[0].filename == __file__
    experiment = getattr(module, current)
    assert getattr(alias, legacy) is experiment
    exports = {}
    exec(f"from pydaq.{old} import *", exports)
    assert exports[legacy] is experiment
    if old == "step_response":
        assert alias.OpenLoopExperiment is experiment
        assert exports["format_pid_gains"] is alias.format_pid_gains is module.format_pid_gains
    if old == "get_model":
        assert exports["ESTIMATORS"] is alias.ESTIMATORS is module.ESTIMATORS

    obj = experiment.__new__(experiment)
    for board in ("arduino", "nidaq"):
        method = getattr(obj, f"{old}_{board}")
        target = f"{new}_{board}"
        assert inspect.signature(method) == inspect.signature(getattr(obj, target))
        marker = object()
        monkeypatch.setattr(
            experiment, target, lambda self, filter_coefs=None: (self, filter_coefs)
        )
        kwargs = {"filter_coefs": marker} if old == "get_data" else {}
        with pytest.warns(DeprecationWarning, match=target) as notices:
            assert method(**kwargs) == (obj, kwargs.get("filter_coefs"))
        assert notices[0].filename == __file__
