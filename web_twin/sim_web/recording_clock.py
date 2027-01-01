"""A fixed-duration identification acquisition, advanced on elapsed device ticks."""
from .identification_archive import confirmed_write_times


class IdentificationClock:
    def __init__(self, engine, cfg, token):
        self.engine, self.cfg, self.token = engine, dict(cfg), token
        self.ts = float(cfg.get("ts", engine.plant.metadata()["default_ts"]))
        self.metadata = {}
        self.requested = engine._excitation(cfg, self.ts, self.metadata)
        self.paired = bool(engine.board_family == "arduino" and cfg.get("paired_arduino"))
        self.include_clock = bool(cfg.get("include_raw_clock") or cfg.get("native_archive"))
        self.start = max(0, round(float(cfg.get("start_at", 0)) / self.ts))
        if len(self.requested)-self.start-int(self.paired) < 24:
            raise ValueError("Not enough samples after start time.")
        self.period = round(self.ts*1e6)/1e6 if self.paired else self.ts
        if not (self.paired and engine._resume_identification_probe(cfg)):
            engine.plant.reset()
        engine.scan_states = []
        self.time, self.u, self.y = [], [], []
        self.error = None
        self.previous = 0.

    def header(self):
        return dict(session=self.token, total=len(self.requested), period=self.period,
                    first=self.period if self.paired else 0.)

    def advance(self, count):
        begin = len(self.time)
        end = min(len(self.requested), begin+count)
        for k in range(begin, end):
            frame = self.engine.board.step_plant(self.engine.plant, float(self.requested[k]), self.ts,
                                                 channels=self.engine._input(self.cfg),
                                                 output_channel=self.cfg.get("output_channel"), rng=self.engine.rng)
            self.engine.scan_states.append(frame["raw"]["states"])
            self.u.append(float(frame["ao"]))
            value = float(frame["ai"][0])
            self.y.append(value if self.paired else self.previous)
            self.previous = value
            self.time.append((k+1)*round(self.ts*1e6)/1e6 if self.paired else k*self.ts)
        write_time = confirmed_write_times(end,self.period,paired=self.paired,start=begin).tolist()
        result = dict(time=self.time[begin:], write_time=write_time,
                      u=self.u[begin:], y=self.y[begin:], acquired=end, done=end==len(self.requested))
        if result["done"]:
            result["result"] = self.record()
        return result

    def record(self):
        engine, start, stop = self.engine, self.start, -1 if self.paired else None
        time, y = self.time[start:stop], self.y[start:stop]
        u, requested = self.u[start+int(self.paired):], self.requested[start+int(self.paired):].tolist()
        result = dict(engine._record(self.cfg,self.ts,time,u,y),requested=requested,excitation_metadata=self.metadata)
        if start:
            result["offset"] = start
        # Delay and paired-edge trimming apply to the fit, not the recorded files.
        if self.paired or self.include_clock:
            result["raw"] = self.raw(include_clock=self.include_clock)
        return result

    def raw(self, *, include_clock=True):
        return self.engine._raw_identification_record(
            self.cfg,self.ts,self.time,self.u,self.y,self.requested[:len(self.time)],self.metadata,self.paired,
            include_clock=include_clock)
