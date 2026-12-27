"""Chronological partitions and model selection for completed experiments."""

from dataclasses import dataclass

import numpy as np


def load_syspy_model(filename):
    """Load a fitted SysIdentPy ``.syspy`` model and verify its prediction interface."""
    from pathlib import Path

    from sysidentpy.utils.save_load import load_model

    path = Path(filename)
    try:
        model = load_model(file_name=str(path))
    except Exception as exc:
        raise ValueError(f"Could not load '{path.name}': {exc}") from exc
    max_lag = getattr(model, "max_lag", None)
    n_terms = getattr(model, "n_terms", None)
    if (
        not callable(getattr(model, "predict", None))
        or not isinstance(max_lag, (int, np.integer))
        or max_lag < 0
        or n_terms is None
    ):
        raise ValueError(f"'{path.name}' is not a fitted SysIdentPy model.")
    return model


def save_search_report(filename, report):
    """Leave an existing report intact on serialization or write failure."""
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory

    target = Path(filename).with_suffix(".json")
    with TemporaryDirectory(dir=target.parent, prefix=target.name + ".") as directory:
        staged = Path(directory) / target.name
        staged.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        staged.replace(target)


@dataclass(frozen=True)
class OfflinePartition:
    training: slice
    validation: slice
    test: slice
    lag: int

    @property
    def validation_score(self):
        return slice(self.validation.start + self.lag, self.validation.stop)

    @property
    def test_score(self):
        return slice(self.test.start + self.lag, self.test.stop)

    @property
    def counts(self):
        return tuple(part.stop - part.start for part in (self.training, self.validation, self.test))


def offline_partition(record, shares, *, lag, check_data=True):
    """Reserve one chronological partition per share and one common warmup per evaluation."""
    if (
        len(shares) != 3
        or not all(np.isfinite(shares))
        or min(shares) <= 0
        or not np.isclose(sum(shares), 100)
    ):
        raise ValueError("Training, validation and test shares must be positive and total 100%.")
    end = record.end
    if not 0 <= record.start < end <= len(record.time) or not (
        record.time.shape == record.command.shape == record.response.shape
    ):
        raise ValueError("The identification recording has incomplete input, output or timestamps.")
    if check_data:
        times = record.time[record.start : end]
        if np.any(~np.isfinite(times)) or np.any(np.diff(times) <= 0):
            raise ValueError("The recording timestamps are invalid or out of order.")
        period = record.sampling[0] or np.median(np.diff(times))
        if not np.all(np.abs(np.diff(times) - period) <= max(16e-6, 0.1 * period)):
            raise ValueError("The recording has irregular or missing sample times.")
    return plan_partition(record.start, end, record.block_samples, lag, shares)


def plan_partition(start, end, block_samples, lag, shares=(60, 20, 20)):
    """Plan the same complete blocks before and after acquisition."""
    width = block_samples or 1
    units = max(0, end - start) // width
    if units < 3:
        if block_samples:
            raise ValueError(
                f"The recording has {units} complete excitation blocks. Record at least 3 for offline selection."
            )
        raise ValueError("Record more samples to reserve training, validation and test intervals.")
    split = min(units - 2, max(1, int(units * shares[0] / 100)))
    test = min(units - 1, max(split + 1, int(units * (shares[0] + shares[1]) / 100)))
    start, split, test, end = (start + index * width for index in (0, split, test, units))
    result = OfflinePartition(slice(start, split), slice(split, test), slice(test, end), lag)
    if min(result.counts) < lag + 2:
        raise ValueError(
            f"Each partition needs at least two usable samples after the largest lag ({lag}). "
            "Reduce the lag range or record more data."
        )
    return result


RRSE_TIE = 1e-6


class SearchCancelled(Exception):
    """The run stopped before reporting a new test result."""


@dataclass(frozen=True)
class CandidateResult:
    settings: dict
    model: object
    rrse: float
    prediction: np.ndarray


@dataclass(frozen=True)
class OfflineSearchResult:
    partition: OfflinePartition
    ranked: tuple[CandidateResult, ...]
    rejected: tuple
    test_rrse: float | None
    test_prediction: np.ndarray | None
    test_issue: str | None
    skipped: int
    elapsed: float


def _score(record, model, interval):
    if model.max_lag < 0 or interval.start < model.max_lag:
        raise ValueError("The model cannot be initialized from this interval.")
    start = interval.start - model.max_lag
    x = record.command[start : interval.stop, None]
    history = record.response[start : interval.start, None]
    observed = record.response[interval]
    if (
        not np.all(np.isfinite(x))
        or not np.all(np.isfinite(history))
        or not np.all(np.isfinite(observed))
    ):
        raise ValueError("This interval contains nonfinite samples.")
    if len(observed) < 2 or np.ptp(observed) <= 1e-12 or np.ptp(record.command[interval]) <= 1e-12:
        raise ValueError("The scored interval needs varying measured input and output.")
    # SysIdentPy receives only the measured lag history, followed by the complete input horizon.
    with np.errstate(over="ignore", invalid="ignore"):
        predicted = np.asarray(model.predict(X=x, y=history)).reshape(-1)[model.max_lag :]
        if len(predicted) != len(observed) or not np.all(np.isfinite(predicted)):
            raise ValueError("Free-run prediction diverged or did not cover the scored interval.")
        score = np.linalg.norm(observed - predicted) / np.linalg.norm(observed - np.mean(observed))
    if not np.isfinite(score):
        raise ValueError("Free-run prediction did not produce a finite RRSE.")
    return float(score), predicted


def search_offline(
    record,
    partition,
    candidates,
    fit,
    *,
    external_models=(),
    cancelled=lambda: False,
    progress=lambda *_: None,
    seconds=90.0,
    clock=None,
):
    """Fit candidates on training only and open the test interval after fixing the winner."""
    from time import monotonic

    clock = monotonic if clock is None else clock
    candidates = tuple(candidates)
    external_models = tuple(external_models)
    if not candidates and not external_models:
        raise ValueError("Select at least one eligible model to search.")
    started = clock()
    if candidates:
        training_command = record.command[partition.training, None]
        training_response = record.response[partition.training, None]
        for data in (training_command, training_response):
            if not np.all(np.isfinite(data)) or np.ptp(data) <= 1e-12:
                raise ValueError("Training needs finite, varying input and output samples.")

    scored, rejected = [], []
    total = len(candidates) + len(external_models)

    def check_stop():
        if cancelled():
            raise SearchCancelled()

    for index, settings in enumerate(candidates):
        check_stop()
        if index and clock() - started >= seconds:
            break
        progress(index, total, settings)
        try:
            model = fit(settings, training_command, training_response)
            check_stop()
            if model.max_lag > partition.lag:
                raise ValueError("The candidate requires more lag history than reserved.")
            score, prediction = _score(record, model, partition.validation_score)
            scored.append(CandidateResult(settings, model, score, prediction))
        except SearchCancelled:
            raise
        except (ArithmeticError, RuntimeError, ValueError, TypeError, np.linalg.LinAlgError) as exc:
            rejected.append((settings, str(exc)))

    for offset, (settings, model) in enumerate(external_models):
        check_stop()
        progress(len(candidates) + offset, total, settings)
        try:
            if model.max_lag > partition.lag:
                raise ValueError("The saved model requires more lag history than reserved.")
            score, prediction = _score(record, model, partition.validation_score)
            scored.append(CandidateResult(settings, model, score, prediction))
        except SearchCancelled:
            raise
        except (ArithmeticError, RuntimeError, ValueError, TypeError, np.linalg.LinAlgError) as exc:
            rejected.append((settings, str(exc)))

    check_stop()
    if not scored:
        reason = rejected[0][1] if rejected else "The search budget was exhausted."
        raise ValueError(f"No candidate produced a usable validation prediction. {reason}")

    # Within each tolerance group the smallest model wins. Candidate order breaks exact ties.
    order = [*candidates, *(settings for settings, _ in external_models)]
    scored.sort(key=lambda result: result.rrse)
    ranked = []
    while scored:
        threshold = scored[0].rrse + RRSE_TIE
        end = next((i for i, result in enumerate(scored) if result.rrse > threshold), len(scored))
        ranked.extend(
            sorted(
                scored[:end],
                key=lambda result: (result.model.n_terms, order.index(result.settings)),
            )
        )
        del scored[:end]
    skipped = total - len(ranked) - len(rejected)
    progress(total - skipped, total, None)
    check_stop()
    test_rrse, prediction, issue = None, None, None
    try:
        test_rrse, prediction = _score(record, ranked[0].model, partition.test_score)
    except (ArithmeticError, RuntimeError, ValueError, TypeError, np.linalg.LinAlgError) as exc:
        issue = str(exc)
    check_stop()
    return OfflineSearchResult(
        partition,
        tuple(ranked),
        tuple(rejected),
        test_rrse,
        prediction,
        issue,
        skipped,
        clock() - started,
    )
