"""Exploratory Pareto families fitted on each published live identification window."""

from dataclasses import dataclass, replace

from .identification import IdentificationFit
from .multiobjective_identification import ParetoResult, evaluate_family, pareto_weights


@dataclass(frozen=True)
class ParetoPreviewFit:
    """A live Pareto front that behaves like the fit of its selected point."""

    result: ParetoResult
    selection: int
    lag: int

    @property
    def point(self):
        return self.result.points[self.selection]

    @property
    def model(self):
        return self.point.candidate.model

    @property
    def prediction(self):
        """Free-run prediction over ``result.validation``, after the common lag history."""
        return self.point.dynamic_prediction.reshape(-1, 1)

    @property
    def rrse(self):
        return self.point.objectives[0]

    @property
    def method(self):
        # AILS keeps the FROLS structure and only changes its coefficients.
        return "merr" if self.point.candidate.method == "merr" else "frols"

    def select(self, index):
        if not 0 <= index < len(self.result.points):
            raise IndexError("Select a point of the published Pareto front.")
        return replace(self, selection=index)

    def identification(self, record):
        """Record and fit for the results window, scored on the same validation samples."""
        return (
            replace(record, validation_warmup=self.lag),
            IdentificationFit(
                self.model, self.prediction, self.rrse, self.method, self.point.candidate.method
            ),
        )


def fit_pareto_preview(experiment, record, settings, setup, *, cancelled=lambda: False):
    """Fit the live weight grid on the training part and score it on the validation part."""
    if setup.curve is None:
        raise ValueError(
            "Measure or import the static curve before live multiobjective identification."
        )
    lag = max(
        int(settings.get("inp_lag", experiment.inp_lag)),
        int(settings.get("out_lag", experiment.out_lag)),
    )
    training = slice(record.start, record.split)
    validation = slice(record.split + lag, record.end)
    if validation.stop - validation.start < 2:
        raise ValueError("Waiting for validation samples after the largest lag.")
    result = evaluate_family(
        experiment,
        record,
        training,
        validation,
        setup.curve,
        setup.method,
        pareto_weights(setup.preview_count),
        settings=dict(settings),
        cancelled=cancelled,
    )
    return ParetoPreviewFit(result, result.suggestion, lag)
