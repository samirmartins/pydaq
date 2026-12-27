"""Data shared by identification and repeated fits of the same experiment."""

from dataclasses import dataclass
from functools import cache, lru_cache
from inspect import Parameter, signature
from math import comb, isfinite
from numbers import Integral, Real

import numpy as np


def multiobjective_version_issue():
    import sysidentpy

    if sysidentpy.__version__ != "0.9.2":
        return (
            f"SysIdentPy {sysidentpy.__version__} is loaded. For MERR and Pareto analysis, "
            "install sysidentpy==0.9.2 in this environment and restart PYDAQ."
        )
    return None


_ESTIMATOR_PARAMETERS = {
    "alpha",
    "delta",
    "lam",
    "mu",
    "offset_covariance",
    "eps",
    "gama",
    "weight",
    "damp",
    "atol",
    "btol",
    "tol",
    "uiter",
}
_KEYWORD = {Parameter.KEYWORD_ONLY, Parameter.POSITIONAL_OR_KEYWORD}
INFORMATION_CRITERIA = {
    "aic": "AIC",
    "aicc": "AICc",
    "bic": "BIC",
    "fpe": "FPE",
    "lilc": "LILC",
    "apress": "APRESS",
}
SELECTION_CHOICES = {
    "frols": "FROLS",
    "aols": "AOLS",
    "osf": "OSF",
    "oif": "OIF",
    "oos": "OOS (O2S)",
    "er": "ER",
    "metamss": "MetaMSS",
    "rmss": "RMSS",
    "uofr": "UOFR",
    "merr": "MERR",
}
SELECTION_METHODS = {**SELECTION_CHOICES, "o2s": SELECTION_CHOICES["oos"]}
ORDER_SELECTION_METHODS = frozenset(SELECTION_METHODS) - {"aols", "er", "metamss"}
NO_EXTENDED_LEAST_SQUARES = {"aols", "er"}
NO_ERR = {"aols", "er", "metamss"}
METHOD_PARAMETERS = {
    "oos": {"max_search_depth": (3, 1, 16)},
    "o2s": {"max_search_depth": (3, 1, 16)},
    "er": {
        "n_perm": (32, 1, 200),
        "random_state": (42, 0, 2**32 - 1),
        "q": (0.99, 0.01, 0.999),
        "k": (2, 1, 20),
        "h": (0.01, 0.0, 1.0),
    },
    "metamss": {
        "maxiter": (15, 1, 60),
        "n_agents": (10, 2, 30),
        "random_state": (42, 0, 2**32 - 1),
        "test_size": (0.25, 0.05, 0.5),
        "p_value": (0.05, 0.001, 0.5),
    },
    "rmss": {
        "resampling": ("bootstrap", "loo"),
        "error_measure": ("mae", "mse", "phi3", "rmse_ratio"),
        "n_subsets": (10, 1, 40),
        "subset_size": (20, 3, 2000),
        "random_state": (42, 0, 2**32 - 1),
    },
    "uofr": {
        "sobolev_order": (2, 0, 6),
        "test_support": (11, 3, 101),
        "modulating_function": ("bspline", "gaussian"),
        "gaussian_sigma": (1.0, 0.01, 10.0),
    },
    "merr": {"static_weight": (0.5, 0.0, 1.0)},
}
METHOD_PARAMETER_LABELS = {
    "max_search_depth": "Maximum search depth",
    "n_perm": "Permutations",
    "random_state": "Random seed",
    "q": "Noise quantile",
    "k": "Nearest neighbors",
    "h": "Coefficient threshold",
    "maxiter": "Iterations",
    "n_agents": "Agents",
    "test_size": "Internal validation fraction",
    "p_value": "Significance level",
    "resampling": "Resampling",
    "error_measure": "Resampling error",
    "n_subsets": "Bootstrap samples",
    "subset_size": "Bootstrap sample size",
    "sobolev_order": "Sobolev order",
    "test_support": "Test function width (samples)",
    "modulating_function": "Modulating function",
    "gaussian_sigma": "Gaussian sigma",
    "static_weight": "Static weight",
}
UNIVARIATE_BASES = {
    "legendre": "Legendre",
    "hermite": "Hermite",
    "hermitenormalized": "HermiteNormalized",
    "laguerre": "Laguerre",
    "bernstein": "Bernstein",
}
UNIVARIATE_SYMBOLS = {
    "Legendre": "P",
    "Hermite": "H",
    "HermiteNormalized": "He",
    "Laguerre": "L",
    "Bernstein": "B",
}
BASES = {
    "polynomial": "Polynomial",
    "fourier": "Fourier",
    **UNIVARIATE_BASES,
    "bilinear": "Bilinear",
}


def aicc_sample_issue(training_samples, max_lag, term_limit):
    usable = training_samples - max_lag
    if usable <= term_limit + 1:
        return (
            f"AICc needs more training samples after the lags ({usable} available for a {term_limit}-term limit). "
            "Increase the training data or lower the term limit."
        )
    return None


def criterion_keywords(criterion, apress_lambda):
    if not isinstance(criterion, str) or criterion not in INFORMATION_CRITERIA:
        raise ValueError(
            "Select a FROLS information criterion: "
            + ", ".join(INFORMATION_CRITERIA.values())
            + "."
        )
    if criterion != "apress":
        return {}
    if (
        isinstance(apress_lambda, bool)
        or not isinstance(apress_lambda, Real)
        or not isfinite(apress_lambda)
        or apress_lambda <= 0
    ):
        raise ValueError("APRESS lambda must be finite and positive.")
    return {"apress_lambda": float(apress_lambda)}


def criterion_sample_issue(criterion, training_samples, max_lag, term_limit, apress_lambda=1.0):
    if criterion == "aicc":
        return aicc_sample_issue(training_samples, max_lag, term_limit)
    usable = training_samples - max_lag
    minimum = (
        apress_lambda * term_limit
        if criterion == "apress"
        else term_limit
        if criterion == "fpe"
        else 1
    )
    if usable <= minimum:
        return (
            f"{INFORMATION_CRITERIA[criterion]} needs more training samples after the lags "
            f"({usable} available for a {term_limit}-term limit). Increase the training data "
            "or lower the term limit."
        )
    return None


def method_compatibility_issue(method, basis, unbiased):
    if method in {"metamss", "merr"} and basis != "polynomial":
        return f"{SELECTION_METHODS[method]} requires the Polynomial basis in SysIdentPy 0.9.2."
    if method in NO_EXTENDED_LEAST_SQUARES and unbiased:
        return f"{SELECTION_METHODS[method]} does not apply extended least squares."
    if basis in UNIVARIATE_BASES and method not in {"frols", "aols"}:
        return f"Use FROLS or AOLS with the {BASES[basis]} basis."
    if basis == "bilinear" and method != "frols":
        return "Use FROLS with the Bilinear basis."
    return None


def method_parameter_visible(method, name, options):
    if name not in METHOD_PARAMETERS.get(method, {}):
        return False
    if method == "rmss" and name in {"n_subsets", "subset_size", "random_state"}:
        return options.get("resampling", "bootstrap") == "bootstrap"
    if method == "uofr" and name == "gaussian_sigma":
        return options.get("modulating_function", "bspline") == "gaussian"
    return True


def method_keywords(method, options):
    parameters = METHOD_PARAMETERS.get(method, {})
    for name in options.keys() - parameters.keys():
        raise ValueError(f"{SELECTION_METHODS[method]} does not offer {name}.")
    kwargs = {}
    for name, spec in parameters.items():
        if not method_parameter_visible(method, name, options):
            continue
        default = spec[0]
        value = options.get(name, default)
        if isinstance(default, str):
            if value not in spec:
                raise ValueError(f"Select {name} from {', '.join(spec)}.")
            kwargs[name] = value
            continue
        minimum, maximum = spec[1:]
        if (
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not isfinite(value)
            or not minimum <= value <= maximum
            or isinstance(default, int)
            and int(value) != value
        ):
            number = "an integer" if isinstance(default, int) else "a number"
            raise ValueError(f"{name} must be {number} between {minimum} and {maximum}.")
        kwargs[name] = type(default)(value)
    if method == "uofr":
        if kwargs["test_support"] % 2 == 0:
            raise ValueError("UOFR test_support must be odd.")
        if kwargs["modulating_function"] == "bspline" and kwargs["sobolev_order"] > 3:
            raise ValueError("The B-spline modulating function supports Sobolev order 0 to 3.")
    return kwargs


def aols_keywords(terms, group_size, threshold, unbiased):
    if unbiased:
        raise ValueError("AOLS does not apply extended least squares.")
    if isinstance(terms, bool) or not isinstance(terms, Integral) or terms < 1:
        raise ValueError("AOLS term limit must be a positive integer.")
    if isinstance(group_size, bool) or not isinstance(group_size, Integral) or group_size < 1:
        raise ValueError("AOLS group size must be a positive integer.")
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, Real)
        or not isfinite(threshold)
        or threshold < 0
    ):
        raise ValueError("AOLS residual threshold must be finite and nonnegative.")
    return {"k": int(terms), "L": int(group_size), "threshold": float(threshold)}


def fourier_keywords(harmonics, period, ensemble):
    if isinstance(harmonics, bool) or not isinstance(harmonics, Integral) or harmonics < 1:
        raise ValueError("Fourier harmonics must be a positive integer.")
    if (
        isinstance(period, bool)
        or not isinstance(period, Real)
        or not isfinite(period)
        or period <= 0
    ):
        raise ValueError("The Fourier basis period must be finite and positive.")
    if not isinstance(ensemble, bool):
        raise ValueError("Select whether to include polynomial terms with the Fourier harmonics.")
    return {"n": int(harmonics), "p": float(period), "ensemble": ensemble}


def basis_keywords(basis, options):
    if not isinstance(basis, str) or basis not in BASES:
        raise ValueError("Select an available basis function.")
    allowed = {}
    if basis in UNIVARIATE_BASES or basis == "bilinear":
        allowed["include_bias"] = True
    if basis in UNIVARIATE_BASES:
        allowed["ensemble"] = False
    for name, value in options.items():
        if name not in allowed or not isinstance(value, bool):
            raise ValueError(f"{BASES[basis]} does not offer {name} with this value.")
        allowed[name] = value
    return allowed


def regressor_count(
    input_lag, output_lag, degree, fourier=None, *, basis="polynomial", basis_options=None
):
    if basis in UNIVARIATE_BASES:
        options = basis_keywords(basis, basis_options or {})
        return (input_lag + output_lag) * (degree + options["ensemble"]) + options["include_bias"]
    polynomial = comb(input_lag + output_lag + degree, degree)
    if basis == "bilinear":
        options = basis_keywords(basis, basis_options or {})
        return (
            polynomial
            - comb(input_lag + degree - 1, degree)
            - comb(output_lag + degree - 1, degree)
            - int(not options["include_bias"])
        )
    if fourier:
        return (polynomial - 1) * (2 * fourier["n"] + fourier["ensemble"])
    return polynomial


@lru_cache(maxsize=1)
def physical_memory_bytes():
    """Upper bound for a dense regression matrix on the current host."""
    import os

    if os.name == "nt":
        import ctypes

        kib = ctypes.c_ulonglong()
        if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kib)):
            return kib.value * 1024
    elif "SC_PHYS_PAGES" in os.sysconf_names:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return None


def estimator_defaults(estimator):
    """Return numeric settings understood by this PyDAQ and SysIdentPy version."""
    return {
        name: field.default
        for name, field in signature(estimator).parameters.items()
        if name in _ESTIMATOR_PARAMETERS
        and field.kind in _KEYWORD
        and isinstance(field.default, Real)
    }


def supports_extended_least_squares(estimator):
    option = signature(estimator).parameters.get("unbiased")
    return (
        option is not None
        and option.kind in _KEYWORD
        and callable(getattr(estimator, "unbiased_estimator", None))
    )


@cache
def estimator_issue(estimator):
    """Check the known NNLS dependency mismatch without relying on release numbers."""
    if estimator.__name__ == "NonNegativeLeastSquares" and estimator.__module__.startswith(
        "sysidentpy."
    ):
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
        if (
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not isfinite(value)
            or value < 0
        ):
            raise ValueError(f"{estimator.__name__}: {name} must be a finite nonnegative number.")
        if name in {"delta", "lam", "mu", "tol", "uiter"} and value == 0:
            raise ValueError(f"{estimator.__name__}: {name} must be positive.")
        if name in {"lam", "weight"} and value > 1:
            raise ValueError(f"{estimator.__name__}: {name} must be at most one.")
        if name == "uiter" and int(value) != value:
            raise ValueError(
                f"{estimator.__name__}: extended least squares iterations must be an integer."
            )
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
    block_samples: int | None = None
    offset: int = 0
    validation_warmup: int = 0

    def __post_init__(self):
        for name in ("command", "response", "time"):
            samples = np.array(getattr(self, name), dtype=float, copy=True).reshape(-1)
            samples.setflags(write=False)
            object.__setattr__(self, name, samples)

    def partitions(self):
        training = slice(self.start, self.split)
        validation = slice(self.split + self.validation_warmup, self.end)
        command = self.command.reshape(-1, 1)
        response = self.response.reshape(-1, 1)
        return command[training], command[validation], response[training], response[validation]


@dataclass(frozen=True)
class IdentificationFit:
    model: object
    prediction: np.ndarray
    rrse: float
    method: str
    pareto_method: str | None = None
