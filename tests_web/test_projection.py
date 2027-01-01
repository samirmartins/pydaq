"""Regressions against the published v0.0.9 Linux x86-64 (Haswell) FROLS engine."""
import hashlib

import numpy as np
import pytest


@pytest.mark.parametrize("seed,digest", [
    (1, "cdd68bdf053a3851bd5ffcfbfe56216ff53323422fd5e70049a499cd035f8457"),
    (433, "f7e5b01dd804e6c65fea975fdc4d1c219388920a06fbf023105e2680d0fc9398"),
    (2026, "907f47b5247d015bf287b1eac1ac16b083bd4bf2f595778f7a9a27d310dc8e4f"),
])
def test_projection_is_bit_exact_for_release_matrix_sizes_strides_and_tails(seed, digest):
    from virtual_lab.sim_web.projection import projected_column

    rng = np.random.default_rng(seed)
    actual = hashlib.sha256()
    for rows in (1, 4, 7, 13, 20, 93, 127):
        for cols in (1, 2, 3, 4, 8, 11, 16, 27):
            for pad in (0, 1, 5):
                matrix = rng.normal(size=(rows, cols + pad))[:, :cols]
                target = rng.normal(size=rows)
                actual.update(np.array([projected_column(matrix, target, j)
                                        for j in range(cols)], dtype="<f8").tobytes())
    assert actual.hexdigest() == digest


@pytest.mark.parametrize("seed,length,expected", [
    (5, 65, [[1001, 0], [2002, 2002], [1002, 0], [2001, 1003]]),
    (2, 90, [[1001, 0], [2002, 0], [1002, 0], [2002, 1002]]),
    (81, 135, [[1001, 0], [2002, 2002], [1002, 0], [1003, 1002]]),
    (33, 247, [[1001, 0], [2002, 2002], [1002, 0]]),
    (30, 510, [[1001, 0], [2002, 2002], [1002, 0]]),
])
def test_web_fit_resolves_collinear_binary_terms_like_the_release(seed, length, expected):
    from virtual_lab.sim_web.engine import WebSessionEngine
    from sysidentpy.model_structure_selection import FROLS

    rng = np.random.default_rng(seed)
    x, y = rng.choice([0., 5.], length), np.zeros(length)
    for i in range(2, length):
        y[i] = .7*y[i-1] + .15*y[i-2] + .18*x[i-2] + rng.normal(0, .01)
    experiment = WebSessionEngine()._model(dict(degree=2, inp_lag=3, out_lag=3, num_info_values=7), .05)
    model = experiment._estimate_model(x[:, None], y[:, None])
    assert type(model) is FROLS
    assert "error_reduction_ratio" not in vars(model)  # Keep .syspy compatible with desktop.
    assert model.final_model.tolist() == expected
