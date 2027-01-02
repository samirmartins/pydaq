"""Exercise desktop model interchange with locally generated numeric fixtures."""

import base64
import pickle

import numpy as np
import pytest
from sysidentpy.basis_function import Fourier, Polynomial
from sysidentpy.model_structure_selection import FROLS

from virtual_lab.sim_web.saved_model import read_saved_model


def encode(model, protocol=5):
    return base64.b64encode(pickle.dumps(model, protocol=protocol)).decode("ascii")


@pytest.fixture
def predictor():
    model = FROLS(xlag=1, ylag=1, basis_function=Polynomial(degree=1))
    model.max_lag = np.int64(1)
    model.final_model = np.array([[1001], [2001]])
    model.theta = np.array([[.8], [.2]])
    model.pivv = np.array([0, 1])
    model.err = None
    return model


@pytest.mark.parametrize("protocol", [4, 5])
def test_numeric_predictor_roundtrip(predictor, protocol):
    restored = read_saved_model(encode(predictor, protocol))
    assert restored.max_lag == 1
    np.testing.assert_array_equal(restored.final_model, predictor.final_model)
    np.testing.assert_allclose(restored.theta, predictor.theta)
    np.testing.assert_array_equal(restored.err, [0, 0])


@pytest.mark.parametrize(("field", "value"), [
    ("model_type", "NAR"),
    ("max_lag", 0),
    ("ylag", []),
    ("xlag", [2]),
    ("theta", np.array([[np.nan], [.2]])),
    ("theta", np.ones((2, 1, 1))),
    ("theta", np.array([.1, .2], dtype=np.float16)),
    ("theta", np.ones(3)),
    ("final_model", np.array([[1001.], [2001.]])),
    ("final_model", np.array([[1001], [3001]])),
    ("basis_function", Polynomial(degree=11)),
    ("basis_function", Fourier(n=101)),
])
def test_inconsistent_model_rejected_before_prediction(predictor, field, value):
    setattr(predictor, field, value)
    with pytest.raises(ValueError, match="syspy"):
        read_saved_model(encode(predictor))


def test_excessive_basis_rejected_before_expansion(predictor):
    predictor.max_lag = predictor.xlag = predictor.ylag = 999
    predictor.basis_function = Polynomial(degree=5)
    with pytest.raises(ValueError, match="syspy"):
        read_saved_model(encode(predictor))
