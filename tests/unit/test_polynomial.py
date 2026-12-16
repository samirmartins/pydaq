"""String parsing and calibration shared by the PID and data-driven controllers."""

import pytest

from pydaq.data_driven_control import DataDrivenControl
from pydaq.pid_control import PIDControl


@pytest.fixture(params=["pid", "ddc"])
def controller(request):
    return PIDControl(1, 0, 0) if request.param == "pid" else DataDrivenControl()


@pytest.mark.parametrize(
    "text, coefficients",
    [
        ("s+0.2", [1, 0.2]),
        ("2*s**2 + 3*s - 1", [2, 3, -1]),
        ("-s**3+4", [-1, 0, 0, 4]),
        ("-s+1", [-1, 1]),
        ("3s - s", [2, 0]),
        ("5", [5]),
        ("s++2", [1, 2]),
        ("s**2+s", [1, 1, 0]),
        ("1e-3*s + 2.5E-2", [1e-3, 2.5e-2]),
        ("-1e-2*s**2 - 3e-4", [-1e-2, 0.0, -3e-4]),
        ("1e+3*s + 2.5E+1", [1e3, 25.0]),
        ("-1e+2*s**2+s-3", [-1e2, 1, -3]),
    ],
)
def test_parse_polynomial(controller, text, coefficients):
    assert controller.parse_polynomial(text) == coefficients


def test_parse_invalid_degree(controller):
    with pytest.raises(ValueError, match="Invalid term"):
        controller.parse_polynomial("s**x")


@pytest.mark.parametrize("which", ["calibrationuv", "calibrationvu"])
@pytest.mark.parametrize(
    "equation, expected",
    [
        ("2*x+1", 7.0),
        ("sqrt(x + 1)", 2.0),
        (None, 3),
        ("   ", 3),
        ("x+", 3),
        ("__import__('os').system('exit 1')", 3),
        ("100 if ().__class__.__base__.__subclasses__() else 0", 3),
        ("x.real + 10", 3),
        ("x**2 + 1", 10.0),
        ("9**9**9", 3),  # would freeze the program with integers (B61)
    ],
)
def test_calibration(controller, which, equation, expected):
    setattr(controller, which.replace("calibration", "calibration_equation_"), equation)
    assert getattr(controller, which)(3) == expected
