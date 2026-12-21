"""Data shared by identification and repeated fits of the same experiment."""

from dataclasses import dataclass
from functools import lru_cache
from inspect import Parameter, signature
from math import comb, isfinite
from numbers import Integral, Real

import numpy as np


_ESTIMATOR_PARAMETERS = {
    "alpha", "delta", "lam", "mu", "offset_covariance", "eps", "gama", "weight",
    "damp", "atol", "btol", "tol", "uiter",
}
_KEYWORD = {Parameter.KEYWORD_ONLY, Parameter.POSITIONAL_OR_KEYWORD}
INFORMATION_CRITERIA = {"aic": "AIC", "aicc": "AICc", "bic": "BIC", "fpe": "FPE", "lilc": "LILC", "apress": "APRESS"}
SELECTION_METHODS = {"frols": "FROLS", "aols": "AOLS", "osf": "OSF", "oif": "OIF", "oos": "OOS", "o2s": "O2S (alias of OOS)"}
ORDER_SELECTION_METHODS = frozenset(SELECTION_METHODS) - {"aols"}
METHOD_PARAMETERS = {
    "oos": {"max_search_depth": (3, 1, 16)},
    "o2s": {"max_search_depth": (3, 1, 16)},
}
METHOD_PARAMETER_LABELS = {"max_search_depth": "Maximum search depth"}
BASES = {"polynomial": "Polynomial", "fourier": "Fourier"}


def aicc_sample_issue(training_samples, max_lag, term_limit):
    usable = training_samples - max_lag
    if usable <= term_limit + 1:
        return (f"AICc needs more training samples after the lags ({usable} available for a {term_limit}-term limit). "
                "Increase the training data or lower the term limit.")
    return None


def criterion_keywords(criterion, apress_lambda):
    if not isinstance(criterion, str) or criterion not in INFORMATION_CRITERIA:
        raise ValueError("Select a FROLS information criterion: " + ", ".join(INFORMATION_CRITERIA.values()) + ".")
    if criterion != "apress":
        return {}
    if (isinstance(apress_lambda, bool) or not isinstance(apress_lambda, Real)
            or not isfinite(apress_lambda) or apress_lambda <= 0):
        raise ValueError("APRESS lambda must be finite and positive.")
    return {"apress_lambda": float(apress_lambda)}


def criterion_sample_issue(criterion, training_samples, max_lag, term_limit, apress_lambda=1.0):
    if criterion == "aicc":
        return aicc_sample_issue(training_samples, max_lag, term_limit)
    usable = training_samples - max_lag
    minimum = apress_lambda * term_limit if criterion == "apress" else term_limit if criterion == "fpe" else 1
    if usable <= minimum:
        return (f"{INFORMATION_CRITERIA[criterion]} needs more training samples after the lags "
                f"({usable} available for a {term_limit}-term limit). Increase the training data "
                "or lower the term limit.")
    return None


def method_keywords(method, options):
    parameters = METHOD_PARAMETERS.get(method, {})
    for name in options.keys() - parameters.keys():
        raise ValueError(f"{SELECTION_METHODS[method]} does not offer {name}.")
    kwargs = {}
    for name, (default, minimum, maximum) in parameters.items():
        value = options.get(name, default)
        if (isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value)
                or not minimum <= value <= maximum or isinstance(default, int) and int(value) != value):
            number = "an integer" if isinstance(default, int) else "a number"
            raise ValueError(f"{name} must be {number} between {minimum} and {maximum}.")
        kwargs[name] = type(default)(value)
    return kwargs


def aols_keywords(terms, group_size, threshold, unbiased):
    if unbiased:
        raise ValueError("AOLS does not apply extended least squares.")
    if isinstance(terms, bool) or not isinstance(terms, Integral) or terms < 1:
        raise ValueError("AOLS term limit must be a positive integer.")
    if isinstance(group_size, bool) or not isinstance(group_size, Integral) or group_size < 1:
        raise ValueError("AOLS group size must be a positive integer.")
    if isinstance(threshold, bool) or not isinstance(threshold, Real) or not isfinite(threshold) or threshold < 0:
        raise ValueError("AOLS residual threshold must be finite and nonnegative.")
    return {"k": int(terms), "L": int(group_size), "threshold": float(threshold)}


def fourier_keywords(harmonics, period, ensemble):
    if isinstance(harmonics, bool) or not isinstance(harmonics, Integral) or harmonics < 1:
        raise ValueError("Fourier harmonics must be a positive integer.")
    if isinstance(period, bool) or not isinstance(period, Real) or not isfinite(period) or period <= 0:
        raise ValueError("The Fourier basis period must be finite and positive.")
    if not isinstance(ensemble, bool):
        raise ValueError("Select whether to include polynomial terms with the Fourier harmonics.")
    return {"n": int(harmonics), "p": float(period), "ensemble": ensemble}


def regressor_count(input_lag, output_lag, degree, fourier=None):
    polynomial = comb(input_lag + output_lag + degree, degree)
    if fourier:
        return (polynomial - 1) * (2 * fourier["n"] + fourier["ensemble"])
    return polynomial


def estimator_defaults(estimator):
    """Return numeric settings understood by this PyDAQ and SysIdentPy version."""
    return {name: field.default for name, field in signature(estimator).parameters.items()
            if name in _ESTIMATOR_PARAMETERS and field.kind in _KEYWORD and isinstance(field.default, Real)}


def supports_extended_least_squares(estimator):
    option = signature(estimator).parameters.get("unbiased")
    return (option is not None and option.kind in _KEYWORD
            and callable(getattr(estimator, "unbiased_estimator", None)))


@lru_cache(maxsize=None)
def estimator_issue(estimator):
    """Check the known NNLS dependency mismatch without relying on release numbers."""
    if estimator.__name__ == "NonNegativeLeastSquares" and estimator.__module__.startswith("sysidentpy."):
        from scipy.optimize import nnls

        if "atol" not in signature(nnls).parameters:
            try:
                estimator().optimize(np.ones((1, 1)), np.ones((1, 1)))
            except TypeError as error:
                if "atol" not in str(error):
                    raise
                return "SciPy's nnls no longer accepts the atol argument passed by this SysIdentPy version."
    return None


def estimator_keywords(estimator, options, unbiased):
    """Validate visible settings before opening the experiment or constructing the estimator."""
    issue = estimator_issue(estimator)
    if issue:
        raise ValueError(f"{estimator.__name__}: {issue}")
    supports_els = supports_extended_least_squares(estimator)
    if unbiased and not supports_els:
        raise ValueError(f"{estimator.__name__} does not support extended least squares.")
    defaults = estimator_defaults(estimator)
    kwargs = {}
    for name, value in options.items():
        if name not in defaults:
            raise ValueError(f"{estimator.__name__} does not offer the {name} setting.")
        if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value) or value < 0:
            raise ValueError(f"{estimator.__name__}: {name} must be a finite nonnegative number.")
        if name in {"delta", "lam", "mu", "tol", "uiter"} and value == 0:
            raise ValueError(f"{estimator.__name__}: {name} must be positive.")
        if name in {"lam", "weight"} and value > 1:
            raise ValueError(f"{estimator.__name__}: {name} must be at most one.")
        if name == "uiter" and int(value) != value:
            raise ValueError(f"{estimator.__name__}: extended least squares iterations must be an integer.")
        kwargs[name] = int(value) if name == "uiter" else float(value)
    if supports_els:
        kwargs["unbiased"] = bool(unbiased)
    return kwargs


@dataclass(frozen=True)
class IdentificationRecord:
    """The aligned SISO samples and the fixed, chronological experiment split."""

    command: np.ndarray
    response: np.ndarray
    time: np.ndarray
    start: int
    split: int
    end: int
    sampling: tuple[float | None, str]
    warning: str | None

    def __post_init__(self):
        for name in ("command", "response", "time"):
            samples = np.array(getattr(self, name), dtype=float, copy=True).reshape(-1)
            samples.setflags(write=False)
            object.__setattr__(self, name, samples)

    def partitions(self):
        training = slice(self.start, self.split)
        validation = slice(self.split, self.end)
        command = self.command.reshape(-1, 1)
        response = self.response.reshape(-1, 1)
        return command[training], command[validation], response[training], response[validation]


@dataclass(frozen=True)
class IdentificationFit:
    model: object
    prediction: np.ndarray
    rrse: float
    method: str
