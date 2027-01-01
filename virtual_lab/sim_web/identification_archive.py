"""Release-format fixed identification files using confirmed virtual read/write ticks."""
import json
from types import SimpleNamespace

import numpy as np

from pydaq.utils.base import build_timing_summary
from pydaq.utils.excitation import EXCITATION_HEADER
from pydaq.utils.prbs_design import PRBSDesign, PRBSSelection, prbs_record


def confirmed_prbs_metadata(cfg, period, count, expected, *, live=None):
    recipe=cfg["confirmed_ident_prbs"]
    plan=PRBSDesign(int(recipe["bits"]),int(recipe["hold"]),period,int(recipe["periods"]))
    selection=PRBSSelection(plan,recipe["tau_s"],recipe["settling_s"],recipe["source"],
                            SimpleNamespace(delay=recipe.get("delay_s")))
    return prbs_record(plan,seed=cfg.get("seed",1),low=cfg["ao_min"],high=cfg["ao_max"],acquired=count,
                       expected=expected,selection=selection,live=live)


def confirmed_write_times(count, period, *, paired, start=0):
    # Arduino confirms the output at the next scan; the default NI model co-times the edges.
    if paired:
        return np.arange(start,count)*round(period*1e6)/1e6
    return np.arange(start,count,dtype=float)*period


def add_prbs_probe(files, timing, probe):
    if probe:
        for name in ("time", "input", "output"):
            files[f"prbs_step_{name}.dat"] = "".join(f"{value:.18e}\n" for value in probe[name])
        timing["prbs_step"] = dict(samples=len(probe["time"]), source="Virtual Plant Step Probe")


def identification_archive(session):
    data = session.raw()
    time, applied, measured = (data[key] for key in ("time","u","y"))
    write = data["input_time"]
    timing=build_timing_summary(time,session.ts,source="simulation",expected=len(session.requested),
        extra=dict(board=data["board"],input_channel=data["input_channel"],output_channel=data["output_channel"],
                   sample_period_s=session.period,clock_model="virtual-held-pair" if session.paired else "virtual-scan-clock"))
    lf=chr(10)
    files={name+".dat":lf.join(map(str,values))+lf for name,values in
           (("time",time),("input_time",write),("input",applied),("output",measured))}
    if data["excitation"]!="prbs":
        columns=np.column_stack((time,data["requested"],applied,measured))
        files["excitation.dat"]="# "+EXCITATION_HEADER+lf+lf.join(
            " ".join(f"{v:.18e}" for v in row) for row in columns)+lf
        timing["excitation"]=dict(session.metadata,recorded_samples=len(time),sample_period_s=session.period,
                                  requested_sample_period_s=session.ts,command_offset_samples=int(session.paired),
                                  valid=timing["valid"])
    elif session.cfg.get("confirmed_ident_prbs"):
        add_prbs_probe(files, timing, data.get("prbs_step"))
        timing["prbs_design"]=confirmed_prbs_metadata(session.cfg,session.period,len(time),len(session.requested))
    files["timing.json"]=json.dumps(timing,indent=2)+lf
    return files
