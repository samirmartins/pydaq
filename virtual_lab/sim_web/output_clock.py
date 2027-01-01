"""Elapsed writes and confirmed output measurements for a finite actuator sequence."""
import numpy as np


class OutputClock:
    def __init__(self, engine, cfg, token, plan):
        self.engine, self.cfg, self.token, self.plan = engine, dict(cfg), token, plan
        self.applied, self.measured = [], [[] for _ in plan["inputs"]]
        self.previous = [0.] * len(plan["inputs"])
        engine.plant.reset()
        engine.scan_states = []

    def header(self):
        return dict(session=self.token, total=len(self.plan["commands"]),
                    first=self.plan["times"][0], period=self.plan["period"])

    def advance(self, count):
        engine, plan = self.engine, self.plan
        first = len(self.applied)
        index = plan["drive"] or 0
        commands = plan["commands"] if plan["paired_outputs"] else plan["nominal"][:, index]
        for k in range(first, min(first + count, len(plan["commands"]))):
            frame = engine.board.step_plant(engine.plant, float(commands[k]), plan["period"],
                                            channels=plan["inputs"], output_channel=plan["outputs"][index], rng=engine.rng)
            engine.scan_states.append(frame["raw"]["states"])
            self.applied.append(float(plan["nominal"][k, 0] if index and not plan["paired_outputs"] else frame["ao"]))
            for rows, value in zip(self.measured, frame["ai"] if plan["paired"] else self.previous):
                rows.append(float(value))
            self.previous = frame["ai"]
        end = len(self.applied)
        clocks = {name:values[first:end] for name,values in plan.get("clocks", {}).items()}
        return dict(time=plan["times"][first:end].tolist(),time_channels=clocks,applied=self.applied[first:],
                    measured={name:rows[first:] for name,rows in zip(plan["inputs"],self.measured)},
                    applied_channels=self.channel_values(first,end),states=engine.scan_states[first:end],
                    acquired=end,done=end==len(plan["commands"]))

    def channel_values(self, first, end):
        return {name:self.applied[first:end] if i==0 or self.plan["paired_outputs"] else
                self.plan["nominal"][first:end,i].tolist() for i,name in enumerate(self.plan["outputs"])}

    def result(self):
        if not self.applied:
            return None
        end=len(self.applied)
        if self.cfg["kind"] == "open_loop":
            return dict(self.engine._step_result(self.cfg,self.plan,np.asarray(self.applied),self.measured,
                        complete=end==len(self.plan["commands"])),states=list(self.engine.scan_states))
        return dict(self.engine._send_result(self.cfg,self.plan,self.plan["times"][:end],
                    np.column_stack(list(self.channel_values(0,end).values())),self.measured),
                    states=list(self.engine.scan_states))
