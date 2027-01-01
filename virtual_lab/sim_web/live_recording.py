"""Write confirmed live DAQ history in the release file format."""
from io import StringIO
import json

import numpy as np

from pydaq.utils.excitation import EXCITATION_HEADER


def live_files(state, *, error=None):
    phase = int(state["paired"])
    period = round(state["ts"]*1e6)/1e6 if phase else state["ts"]
    prefix = state["history"]
    u = prefix[0] + state["u"]
    y = prefix[1] + state["y"]
    if not u:
        return {}
    indices = np.arange(len(u)) + phase
    t = indices*round(period*1e6)/1e6 if phase else indices*period

    def table(values, *, header=""):
        file = StringIO()
        np.savetxt(file, values, header=header)
        return file.getvalue()

    cfg = state["cfg"]
    timing = dict(mode="live", unit="s", samples=len(u), sample_period_s=period,
                  command_offset_samples=0, valid=error is None, error=error)
    files = {"time.dat":table(t), "input.dat":table(u), "output.dat":table(y)}
    if cfg.get("excitation", "prbs") != "prbs":
        requested = np.take(state["excitation"], indices, mode="wrap")
        files["excitation.dat"] = table(np.column_stack((t, requested, u, y)), header=EXCITATION_HEADER)
        timing["excitation"] = dict(state["metadata"], recorded_samples=len(t), phase_samples=phase,
                                    sample_period_s=period, valid=timing["valid"])
    elif cfg.get("confirmed_ident_prbs"):
        from .identification_archive import add_prbs_probe, confirmed_prbs_metadata

        add_prbs_probe(files, timing, cfg["confirmed_ident_prbs"].get("probe"))
        timing["prbs_design"]=confirmed_prbs_metadata(cfg,period,len(t),None,live=(state["offset"],phase,None))
    files["timing.json"] = json.dumps(timing, indent=2) + "\n"
    return files
