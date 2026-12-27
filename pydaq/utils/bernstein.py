"""Bernstein features in physical units with a training-only input domain."""

import numpy as np
from sysidentpy.basis_function import Bernstein


class ScaledBernstein(Bernstein):
    # Keep the canonical upstream feature order when OFR inspects the subclass.
    _get_feature_codes = Bernstein._get_feature_codes
    label = "Bernstein"

    def __init__(self, degree, *, command, response, include_bias=True, ensemble=False):
        super().__init__(degree=degree, include_bias=include_bias, ensemble=ensemble)
        self.lower = np.array([np.min(response), np.min(command)])
        self.span = np.array([np.ptp(response), np.ptp(command)])
        if not np.all(np.isfinite(self.lower) & np.isfinite(self.span) & (self.span > 0)):
            raise ValueError(
                "Bernstein needs finite, varying training input and output for scaling."
            )

    def fit(self, data, max_lag=1, ylag=1, xlag=1, model_type="NARMAX", predefined_regressors=None):
        n_output = ylag if isinstance(ylag, int) else len(ylag)
        normalized = np.asarray(data, dtype=float).copy()
        for column, start, end in ((0, 1, n_output + 1), (1, n_output + 1, None)):
            values = normalized[:, start:end]
            np.clip((values - self.lower[column]) / self.span[column], 0, 1, out=values)
        features = super().fit(normalized, max_lag, ylag, xlag, model_type)
        if self.ensemble:
            features[:, : data.shape[1] - 1] = data[max_lag:, 1:]
        return features if predefined_regressors is None else features[:, predefined_regressors]
