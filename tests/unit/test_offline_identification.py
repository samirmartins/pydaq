from dataclasses import replace

import numpy as np
import pytest

from pydaq.utils.identification import IdentificationRecord


@pytest.fixture
def recording():
    time = np.arange(302) * .04
    command = np.random.default_rng(46).uniform(-1, 1, len(time))
    response = np.r_[0., .3 * command[:-1]]
    return IdentificationRecord(command, response, time, 2, 212, len(time), (.04, "simulation"), None)


def test_offline_split_counts_samples_after_the_prefix(recording):
    from pydaq.utils.offline_identification import offline_partition

    parts = offline_partition(recording, (60, 20, 20), lag=4)
    assert parts.training == slice(2, 182)
    assert parts.validation == slice(182, 242)
    assert parts.test == slice(242, 302)
    assert parts.validation_score == slice(186, 242)
    assert parts.test_score == slice(246, 302)


def test_offline_split_needs_three_complete_blocks(recording):
    from pydaq.utils.offline_identification import offline_partition

    with pytest.raises(ValueError, match="2 complete.*3"):
        offline_partition(replace(recording, end=202, block_samples=100), (60, 20, 20), lag=3)
    parts = offline_partition(replace(recording, block_samples=100), (60, 20, 20), lag=3)
    assert (parts.training, parts.validation, parts.test) == (slice(2, 102), slice(102, 202), slice(202, 302))
    with pytest.raises(ValueError, match="largest lag"):
        offline_partition(replace(recording, block_samples=100), (60, 20, 20), lag=99)


def test_offline_split_refuses_a_sample_gap(recording):
    from pydaq.utils.offline_identification import offline_partition

    time = recording.time.copy()
    time[40:] += .04
    with pytest.raises(ValueError, match="irregular"):
        offline_partition(replace(recording, time=time), (60, 20, 20), lag=1)


@pytest.mark.parametrize("reverse", [False, True])
def test_offline_ranking_is_independent_of_test_and_predicts_it_once(recording, reverse):
    from pydaq.utils.offline_identification import offline_partition, search_offline

    parts = offline_partition(recording, (60, 20, 20), lag=5)
    candidates = [
        {"label": "wide", "coefficient": .30000001, "lag": 3, "terms": 3},
        {"label": "simple", "coefficient": .3, "lag": 1, "terms": 1},
        {"label": "miss", "coefficient": .7, "lag": 5, "terms": 2},
        {"label": "nonfinite", "coefficient": np.nan, "lag": 2, "terms": 3},
    ]
    traffic = []

    class Model:
        def __init__(self, params):
            self.params = params
            self.n_terms = params["terms"]
            self.max_lag = params["lag"]

        def predict(self, *, X, y):
            assert len(y) == self.max_lag
            traffic.append((self.params["label"], X[0, 0], self.max_lag))
            return np.r_[np.zeros(self.max_lag), self.params["coefficient"] * X[self.max_lag - 1:-1, 0]]

    def fit(params, command, response):
        np.testing.assert_array_equal(command[:, 0], recording.command[parts.training])
        np.testing.assert_array_equal(response[:, 0], recording.response[parts.training])
        return Model(params)

    order = candidates[::-1] if reverse else candidates
    first = search_offline(recording, parts, order, fit)
    changed = recording.response.copy()
    changed[parts.test_score] *= -2
    second = search_offline(replace(recording, response=changed), parts, order, fit)
    assert [entry.settings["label"] for entry in first.ranked] == ["simple", "wide", "miss"]
    assert [entry.settings["label"] for entry in second.ranked] == ["simple", "wide", "miss"]
    assert first.ranked[0].rrse == second.ranked[0].rrse
    assert second.test_rrse > first.test_rrse
    assert first.rejected[0][0]["label"] == "nonfinite"
    assert [label for label, start, lag in traffic
            if start == recording.command[parts.test_score.start - lag]] == ["simple", "simple"]


def test_offline_cancellation_prevents_access_to_test(recording):
    from threading import Event

    from pydaq.utils.offline_identification import SearchCancelled, offline_partition, search_offline

    stop = Event()
    parts = offline_partition(recording, (60, 20, 20), lag=1)

    def fit(*args):
        stop.set()
        return object()

    with pytest.raises(SearchCancelled):
        search_offline(recording, parts, [{}], fit, cancelled=stop.is_set)


def test_offline_search_fits_actual_sysidentpy_without_scored_output_in_predict(recording):
    from pydaq.get_model import GetModel
    from pydaq.utils.offline_identification import offline_partition, search_offline

    model = GetModel(degree=1, inp_lag=1, out_lag=1, ext_lsq=False)
    partition = offline_partition(recording, (60, 20, 20), lag=2)
    result = search_offline(recording, partition, [{"degree": 1, "inp_lag": 1, "out_lag": 1}],
                            model._fit_offline_candidate)
    assert result.ranked[0].rrse < 1e-10
    assert result.test_rrse < 1e-10


@pytest.mark.parametrize("change, shares, reason", [
    ({}, (60, 20, 10), "total 100"),
    (dict(end=400), (60, 20, 20), "incomplete"),
    (dict(time=np.zeros(302)), (60, 20, 20), "order"),
    (dict(end=4), (60, 20, 20), "more samples"),
])
def test_invalid_partition_sources(recording, change, shares, reason):
    from pydaq.utils.offline_identification import offline_partition

    with pytest.raises(ValueError, match=reason):
        offline_partition(replace(recording, **change), shares, lag=1)


def test_bad_test_data_cannot_change_the_winner_or_extend_the_budget(recording):
    from types import SimpleNamespace
    from pydaq.utils.offline_identification import offline_partition, search_offline

    parts = offline_partition(recording, (60, 20, 20), lag=1)
    model = SimpleNamespace(max_lag=1, n_terms=1, predict=lambda X, y: np.r_[0, .3 * X[:-1, 0]])

    def fit(settings, x, y):
        return model

    with pytest.raises(ValueError, match="eligible"):
        search_offline(recording, parts, [], fit)
    with pytest.raises(ValueError, match="Training needs"):
        search_offline(replace(recording, response=np.zeros(302)), parts, [{}], fit)
    for lag, reason in [(2, "more lag"), (-1, "initialized")]:
        model.max_lag = lag
        with pytest.raises(ValueError, match=reason):
            search_offline(recording, parts, [{}], fit)
    model.max_lag = 1
    for value, reason in [(np.nan, "nonfinite"), (1., "varying")]:
        y = recording.response.copy()
        y[parts.test] = value
        result = search_offline(replace(recording, response=y), parts, [{"id": 1}, {"id": 2}], fit,
                                seconds=1., clock=iter([0., 2., 3.]).__next__)
        assert result.skipped == 1 and result.ranked[0].settings["id"] == 1
        assert result.test_rrse is None and reason in result.test_issue
