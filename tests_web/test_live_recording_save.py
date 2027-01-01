"""A live file contains confirmed acquisition, including the part waiting for its first fit."""
from copy import deepcopy
from io import StringIO
import json
from types import SimpleNamespace

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine
from pydaq.system_identification import SystemIdentification
from pydaq.utils.excitation import prepare_excitation


@pytest.mark.parametrize("board", ["arduino","nidaq"])
@pytest.mark.parametrize("kind", ["prbs","multisine"])
def test_live_export_matches_the_native_writer_with_confirmed_warmup(board,kind,tmp_path):
    paired=board=="arduino"
    cfg=dict(ts=.05,continuous=True,clocked=True,paired_arduino=True,start_at=.5,
             session_duration=2.,prbs_bits=5,seed=81,var_tb=1,ao_min=0.,ao_max=5.,excitation=kind)
    spec=dict(bits=5,seed=81,samples_per_bit=1,low=0.,high=5.) if kind=="prbs" else dict(
        period=2.,frequencies=[.5,1.],amplitudes=[1.125,1.125],phases=None,bias=2.5,seed=101)
    if kind!="prbs":
        cfg["source_params"]=spec
    engine=WebSessionEngine(board_family=board)
    session=engine.live_start(cfg)["session"]
    a=engine.live_next(dict(session=session,chunk=6))
    assert a==dict(warming=True,ticks=6)
    state=engine.plant.state.copy();rng=deepcopy(engine.rng.bit_generator.state)
    observed=engine.live_stop(dict(session=session,save=True))
    assert observed["stopped"]
    saved=observed["artifacts"]
    n=6-int(paired)
    # Build the native writer's history from independently timed board pairs, not the archive under test.
    source=WebSessionEngine(board_family=board)
    waveform=prepare_excitation(kind,.05,31*.05 if kind=="prbs" else 2.,spec,(0.,5.),pwm="floor" if paired else None)
    previous=0.;commands=[];response=[]
    for k in range(6):
        frame=source.board.step_plant(source.plant,waveform.applied[k],.05,channels=source._input(cfg),rng=source.rng)
        if k or not paired:
            commands.append(frame["ao"]);response.append(previous)
        previous=frame["ai"][0]
    times=(np.arange(n)+int(paired))*50000/1e6
    class History:
        count=n
        def snapshot(self,index):
            return times[index],dict(inp=np.asarray(commands)[index],out=np.asarray(response)[index])
    class Excitation:
        period=.05
        duty=waveform.applied if paired else None
        effective=waveform.effective
        values=waveform.values
        block_samples=waveform.block_samples
        def __getitem__(self,index):
            return self.values[index % (self.block_samples or len(self.values))]
    folder=tmp_path/"release-files"
    desktop=SimpleNamespace(path=folder,excitation_kind=kind,excitation_parameters=spec,identification_error=None,
                            start_save_time=.5,
                            _save_prbs_record=lambda *args,**kwargs:None)
    SystemIdentification._write_live_samples(desktop,History(),Excitation(),None)
    assert set(saved)=={p.name for p in folder.iterdir()}
    for path in folder.glob("*.dat"):
        np.testing.assert_allclose(np.loadtxt(StringIO(saved[path.name])),np.loadtxt(path),atol=1e-14,rtol=0)
    ref=json.loads((folder/"timing.json").read_text())
    timing=json.loads(saved["timing.json"])
    assert {k:timing[k] for k in ref if k!="excitation"}=={k:v for k,v in ref.items() if k!="excitation"}
    if "excitation" in ref:
        assert {k:timing["excitation"][k] for k in ("schema","kind","sample_period_s","recorded_samples","phase_samples","mode","valid")} == {
            k:ref["excitation"][k] for k in ("schema","kind","sample_period_s","recorded_samples","phase_samples","mode","valid")}
    np.testing.assert_array_equal(engine.plant.state,state);assert engine.rng.bit_generator.state==rng


def test_no_archive_when_stop_precedes_any_confirmed_pair():
    engine=WebSessionEngine()
    cfg=dict(ts=.05,continuous=True,clocked=True,paired_arduino=True)
    session=engine.live_start(cfg)["session"]
    engine.live_next(dict(session=session,chunk=1))
    assert engine.live_stop(dict(session=session,save=True))==dict(stopped=True)


@pytest.mark.timeout(140)
def test_live_stop_automatically_saves_the_recording_only_when_requested(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"live_recording_save.cjs"),server.base_url],
                       check=True,timeout=120,env=dict(os.environ,NODE_PATH=NODE_MODULES))
