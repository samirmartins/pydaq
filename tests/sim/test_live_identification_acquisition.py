import numpy as np
import pytest
from fakes import Plant

from pydaq.system_identification import SystemIdentification


def test_live_identification_uses_the_actual_ni_clock(nidaq, clock, monkeypatch):
    import fakes

    from pydaq.utils.live_identification import LiveHistory

    monkeypatch.setattr(fakes._FakeTiming, "samp_clk_rate", property(lambda _: 24.75))
    nidaq.plant = Plant(0.55, 0.24, inputs=(0,))
    experiment = SystemIdentification(ts=0.04, prbs_bits=3, save=False)
    signal = experiment._live_excitation("nidaq")

    def update(session):
        if history.count >= 30:
            session.request_stop()

    with LiveHistory() as history:
        experiment._run_live_acquisition("nidaq", signal, history, update)
        assert experiment.identification_error is None
        record = experiment._record_for_live_search(history, signal, 0, 0)
        assert signal.period == pytest.approx(1 / 24.75)
        assert record.sampling[0] == pytest.approx(np.median(np.diff(record.time)))


@pytest.mark.parametrize(
    "board, hardware_ao", [("arduino", True), ("nidaq", True), ("nidaq", False)]
)
def test_live_acquisition_keeps_emitting_and_releases_after_stop(
    board, hardware_ao, arduino, nidaq, clock, tmp_path
):
    from pydaq.utils.live_identification import LiveHistory

    if board == "arduino":
        arduino.plant = Plant(0.55, 0.24, inputs=(9,))
        channels = dict(device="Arduino", ai_channels=["A0"], ao_channels=["D9"])
    else:
        nidaq.plant = Plant(0.55, 0.24, inputs=(0,))
        nidaq.ao_hw_timed = hardware_ao
        channels = dict(ai_channels=["ai0"], ao_channels=["ao0"])
    experiment = SystemIdentification(
        **channels, ts=0.04, prbs_bits=3, prbs_seed=5, session_duration=0.48, save=False
    )
    experiment.path = str(tmp_path)
    model = experiment._live_excitation(board)
    events = []

    def update(session):
        events.append(history.count)
        if history.count >= 38:
            session.request_stop()

    with LiveHistory() as history:
        experiment._run_live_acquisition(board, model, history, update)
        assert experiment.identification_error is None
        assert events
        if board == "nidaq":
            import json
            from pathlib import Path

            experiment._save_live_samples(history, model)
            folder = Path(experiment.path)
            assert folder.parent == tmp_path and folder.name.startswith("system_identification_")
            assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
            timing = json.loads((folder / "timing.json").read_text())
            assert timing["source"] == (
                "DAQmx sample clock" if hardware_ao else "host read completion"
            )
            assert bool(timing.get("fallback_reason")) == (not hardware_ao)
            assert timing["paired"] and timing["output_source"]
        t, data = history.snapshot(slice(0, 38))
    assert len(t) == 38
    np.testing.assert_allclose(np.diff(t), 0.04, atol=2e-4)
    u = data["inp"]
    np.testing.assert_allclose(u[: -model.block_samples], u[model.block_samples :])
    assert np.ptp(u) > 0
    if board == "arduino":
        assert not arduino.is_open and arduino.sent[-1] == "9:0"
    else:
        assert nidaq.written[-1] == 0 and all(not task.started for task in nidaq.tasks)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_live_signal_crosses_blocks_and_replays_the_same_fit(
    board, excitation_case, arduino, nidaq, clock, tmp_path
):
    from pydaq.utils.live_identification import LiveHistory, live_record

    kind, parameters = excitation_case
    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(0.55, 0.24, inputs=(pin,))
    experiment = SystemIdentification(
        device="Arduino" if board == "arduino" else "Dev1",
        ts=0.04,
        prbs_bits=3,
        prbs_seed=5,
        session_duration=3.2,
        save=False,
        degree=1,
        inp_lag=1,
        out_lag=1,
        num_info_values=3,
        ext_lsq=False,
    )
    experiment.excitation_kind = kind
    experiment.excitation_parameters = parameters
    signal = experiment._live_excitation(board)
    target = 3 * len(signal.values)

    def update(session):
        if history.count >= target:
            session.request_stop()

    with LiveHistory() as history:
        experiment._run_live_acquisition(board, signal, history, update)
        assert experiment.identification_error is None
        time, data = history.snapshot(slice(0, target))
        offset = int(board == "arduino")
        values = signal.duty * 5 / 255 if board == "arduino" else signal.values
        assert len(time) == target
        np.testing.assert_allclose(data["inp"], values[(np.arange(target) + offset) % len(values)])
        assert np.ptp(data["out"]) > 0

        record = live_record(
            history,
            target,
            signal.period,
            window=None,
            percent=33,
            block_samples=signal.block_samples,
            phase=offset,
        )
        settings = dict(degree=1, inp_lag=1, out_lag=1, ext_lsq=False)
        live = experiment._fit_live_record(record, settings)
        fixed = experiment._fit_record(record)
        np.testing.assert_array_equal(live.model.final_model, fixed.model.final_model)
        np.testing.assert_allclose(live.prediction, fixed.prediction, atol=1e-10)
        assert live.rrse < 0.12
        if kind != "prbs":
            import json
            from pathlib import Path

            experiment.path = str(tmp_path)
            experiment._save_live_samples(history, signal)
            folder = Path(experiment.path)
            assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
            metadata = json.loads((folder / "timing.json").read_text(encoding="utf-8"))[
                "excitation"
            ]
            assert metadata["kind"] == kind
            assert metadata["recorded_samples"] == history.count
            assert metadata["command_offset_samples"] == 0
            saved = np.loadtxt(folder / "excitation.dat")
            assert saved.shape == (history.count, 4)
            np.testing.assert_allclose(saved[:target, 0], time)
            np.testing.assert_allclose(saved[:target, 1], signal[np.arange(target) + offset])
            np.testing.assert_allclose(saved[:target, 2], data["inp"])
            np.testing.assert_allclose(saved[:target, 3], data["out"])


def test_live_recording_isolates_previous_timing_and_reports_errors(tmp_path):
    import json
    from pathlib import Path

    from pydaq.utils.live_identification import LiveHistory

    experiment = SystemIdentification(ts=0.04, prbs_bits=3, save=True)
    experiment.path = str(tmp_path)
    previous = tmp_path / "timing.json"
    previous.write_text('{"samples": 500}')
    (tmp_path / "input_time.dat").write_text("42")
    signal = experiment._live_excitation("nidaq")
    experiment.identification_error = "Connection lost"
    with LiveHistory() as history:
        t = np.arange(630) * 0.04
        history.append_chunk(t, {"inp": t, "out": t})
        experiment._save_live_samples(history, signal)
    folder = Path(experiment.path)
    assert folder != tmp_path and not (folder / "input_time.dat").exists()
    assert json.loads(previous.read_text())["samples"] == 500
    saved = json.loads((folder / "timing.json").read_text())
    assert saved["samples"] == 630 and not saved["valid"] and saved["error"] == "Connection lost"


def test_keeping_window_defers_full_record_until_search(monkeypatch):
    from types import SimpleNamespace

    from pydaq.utils.live_identification import LiveHistory, live_record

    experiment = SystemIdentification(
        degree=1, inp_lag=1, out_lag=1, ext_lsq=False, num_info_values=3
    )
    signal = experiment._live_excitation("nidaq")
    u = np.random.default_rng(9).uniform(0, 4, 1000)
    snapshots, callbacks = [], []
    original = LiveHistory.snapshot

    def snapshot(history, selection):
        snapshots.append(selection)
        return original(history, selection)

    def display(**kwargs):
        callbacks.append(kwargs["model_panel"]["offline"].func.__self__._offline_source)
        return SimpleNamespace(closed=SimpleNamespace(connect=callbacks.append))

    with LiveHistory() as history:
        history.append_chunk(
            np.arange(1000) * signal.period, {"inp": u, "out": np.roll(u, 1) * 0.5}
        )
        record = live_record(history, history.count, signal.period, window=120, percent=30)
        chosen = SimpleNamespace(
            record=record,
            fit=experiment._fit_record(record),
            settings=experiment._comparison_settings(None),
        )
        monkeypatch.setattr(LiveHistory, "snapshot", snapshot)
        monkeypatch.setattr(
            "pydaq.system_identification.plot_combined_results_with_metrics", display
        )
        experiment._show_live_model(chosen, history, signal, 0, 0)
        assert not snapshots
    np.testing.assert_allclose(callbacks[0]().command, u)
    callbacks[1]()
    with pytest.raises(ValueError):
        callbacks[0]()
