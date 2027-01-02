"""A discrete LQR controller stepped on observed device deadlines."""
import numpy as np


class LqrClock:
    def __init__(self, engine, cfg, token, plan):
        self.engine, self.cfg, self.token, self.plan = engine, dict(cfg), token, plan
        self.time = np.arange(len(plan["ref"]))*plan["ts"]
        self.state, self.measured = np.zeros(plan["nx"]), 0.
        self.states, self.outputs, self.controls, self.applied = [], [], [], []
        self.engine._lqr_recording = None
        self.engine.scan_states = []
        if plan["mode"] == "hardware":
            self.engine.plant.reset()

    def header(self):
        plan = self.plan
        return dict(session=self.token, total=len(self.time), period=plan["ts"], first=0.,
                    columns=dict(x=plan["nx"], state_error=plan["nx"], outputs=len(plan["c"]), inputs=plan["k"].shape[0]))

    def advance(self, count):
        engine,p = self.engine,self.plan
        state,measured = self.state,self.measured
        begin = len(self.states)
        end = min(begin+count,len(self.time))
        # The released NI LQR task configures 0–5 V even on a bipolar device.
        limits = (0., 5.) if engine.board_family == "nidaq" else (engine.board.ao_min, engine.board.ao_max)
        task_options = {"output_limits": limits} if engine.board_family == "nidaq" else {}
        route = p["route"]
        if route is not None:
            index = route["output_channels"].index(route["plant_actuator_output"]) if route["plant_actuator_output"] else 0
        for k in range(begin,end):
            control = p["feedforward"][k] - p["k"] @ state
            if route is not None:
                # The released full-state worker feeds ordered ADC voltages into the
                # control law, clips each channel, and records the pre-converter effort.
                control = np.clip(control, *limits)
                if engine.board_family == "arduino":
                    applied = [int(v / 5. * 255.) * (5. / 255.) for v in control]
                else:
                    applied = [engine.board._quantize_range(v, *limits) for v in control]
                scan = engine.board.step_plant(engine.plant, applied[index], p["ts"], channels=route["input_channels"],
                    output_channel=route["output_channels"][index], rng=engine.rng, **task_options)
                applied[index] = scan["ao"]
                engine.scan_states.append(scan["raw"]["states"])
                self.states.append(state.tolist())
                self.outputs.append((p["c"] @ state + p["d"] @ control).tolist())
                self.controls.append(control.tolist())
                self.applied.append(applied)
                # The new plant response arrives at the next scan, not this one.
                state = np.asarray(scan["ai"], dtype=float)
                continue
            if p["observer"] is not None:
                control = np.clip(control, *limits)
                scan = engine.board.step_plant(engine.plant,control[0],p["ts"],channels=engine._input(self.cfg),
                            output_channel=self.cfg.get("output_channel"),rng=engine.rng,**task_options)
                control[0] = scan["ao"]
                engine.scan_states.append(scan["raw"]["states"])
            elif p["output_mode"] == "arduino_pwm":
                control = np.clip(control,0,5)
            self.states.append(state.tolist())
            estimate = p["c"] @ state + p["d"] @ control
            state = p["a"] @ state + p["b"] @ control
            if p["observer"] is not None:
                self.outputs.append([measured])
                state += p["observer"][:,0]*(measured-estimate[0])
                measured = scan["ai"][0]
            else:
                self.outputs.append(estimate.tolist())
            self.controls.append(control.tolist())
        self.state,self.measured = state,measured
        segment = slice(begin,end)
        return dict(time=self.time[segment].tolist(), x=self.states[segment], outputs=self.outputs[segment],
                    state_error=(np.asarray(self.states[segment])-p["x_ref"][segment]).tolist(),
                    inputs=self.controls[segment], acquired=end, done=end==len(self.time))

    def result(self, error=None):
        end=len(self.states)
        if not end:
            return None
        e,p=self.engine,self.plan
        time=self.time[:end]
        primary=np.asarray(self.outputs)[:,0]
        x_ref,u_eq=p["x_ref"][:end],p["u_eq"][:end]
        state_error=np.asarray(self.states)-x_ref
        data=dict(time=time,states=self.states,error=state_error,control=self.controls,
                  output=self.outputs,x_ref=x_ref,u_eq=u_eq)
        if p["route"]:
            data["routing"] = p["route"]
        e._lqr_recording=p["ts"],data,len(self.time),error
        artifacts=e.lqr_export({"desktop": self.cfg.get("desktop_archive", False)})
        e.artifacts.update(artifacts)
        return dict(mode=p["mode"],time=time.tolist(),y=primary.tolist(),outputs=self.outputs,x=self.states,
                    x_ref=x_ref.tolist(),u_eq=u_eq.tolist(),e=(p["ref"][:end]-primary).tolist(),
                    state_error=state_error.tolist(),inputs=self.controls,u=[row[0] for row in self.controls],
                    design=p["design"],artifacts=artifacts,
                    **({"applied_inputs": self.applied} if p["route"] else {}))
