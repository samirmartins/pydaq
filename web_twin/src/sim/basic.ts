import { channelClock } from "./scan_clock";
import { arduinoPins, benchWiring, deviceShortCode, measurementNoiseMv, type AppState } from "../state";
import { FastPlant, PLANT_METADATA } from "./plants_fast";
import { arduinoMinScanUs, quantizeArduinoAI, quantizeArduinoAO, quantizeNidaqAI, quantizeNidaqAO } from "./boards_fast";

type Params = Record<string, any>;

function scanCount(duration: number, period: number): number {
  const value = new Float64Array([duration / period]);
  // As in pydaq.utils.timing.sample_count, step one ULP toward +infinity.
  const bits = new BigUint64Array(value.buffer);
  bits[0] += 1n;
  return 1 + Math.floor(value[0]);
}

function dat(rows: (number | number[])[], delimiter = ","): string {
  return rows.map(row => Array.isArray(row) ? row.join(delimiter) : row).join("\n") + "\n";
}

function noise(sigma: number): number {
  return sigma * Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());
}

/** Browser-only scans while the scientific worker is booting. */
export class BasicSession {
  readonly plant: FastPlant;
  private readonly arduino: boolean;
  private readonly pins;
  private readonly low: number;
  private readonly high: number;
  private readonly ts: number;
  private integral = 0;
  private previous?: number;
  private feedback = 0;
  private history = { time: [] as number[], output: [] as number[], error: [] as number[],
    setpoint: [] as number[], control: [] as number[], saturated: [] as boolean[] };

  constructor(private state: AppState, private cfg: Params) {
    this.plant = new FastPlant(state.plantId);
    this.arduino = state.boardFamily === "arduino";
    this.pins = arduinoPins(state.device);
    this.low = !this.arduino && state.resolutionBits === 16 ? -10 : 0;
    this.high = this.low ? 10 : 5;
    this.ts = cfg.ts ?? PLANT_METADATA[state.plantId].defaultTs;
    if (!(this.ts > 0)) throw Error("Choose a positive sample period.");
    if (state.boardFault && state.boardFault !== "legacy_firmware" && cfg.mode !== "simulation") throw Error("Check hardware setup: " + state.boardFault);
  }

  private drive(v: number, channel?: string): number {
    if (this.cfg.mode === "simulation") return v;
    if (!this.arduino) {
      if (channel && !/^(.*\/)?ao[01]$/.test(channel)) throw Error("Invalid analog output.");
      return quantizeNidaqAO(v, this.state.resolutionBits, this.low, this.high);
    }
    const pin = channel?.split(" ")[0];
    if (pin && !this.pins.digital.some(p => p.split(" ")[0] === pin)) throw Error("Invalid digital output.");
    if (pin && !this.pins.pwm.includes(pin)) return v > 2.5 ? 5 : 0;
    return quantizeArduinoAO(v);
  }

  private sense(scan: {ch0: number; ch1: number}, channel: string): number {
    const pin = channel.split("/").pop()!.toLowerCase();
    if (this.cfg.mode === "simulation") return pin === "a1" || pin === "ai1" ? scan.ch1 : scan.ch0;
    const wiring = benchWiring(this.state);
    const sensor = [wiring.primary, wiring.secondary].findIndex(name => name.split("/").pop()!.toLowerCase() === pin);
    const measured = sensor < 0 ? .015 * scan.ch0 + noise(this.arduino ? .015 : .008)
      : (sensor === 0 ? scan.ch0 : scan.ch1) + noise(measurementNoiseMv(this.state) / 1000);
    return this.arduino ? quantizeArduinoAI(measured) : quantizeNidaqAI(measured, this.state.resolutionBits);
  }

  run(method: string) {
    const { cfg, ts, state } = this;
    const get = method === "run_get_data";
    const send = method === "run_send_data";
    const paired = !get && !send && this.arduino;
    const duration = cfg.session_duration ?? PLANT_METADATA[state.plantId].recommendedDuration;
    const waveform = cfg.waveform ?? [0, 2, 2, 0];
    const period = paired ? Math.round(ts * 1e6) / 1e6 : ts;
    if (!get && !send && !(duration / period >= 1 && duration / period <= 1_000_000))
      throw Error("Choose a finite duration of at least one period and at most one million samples.");
    const n = send ? waveform.length : scanCount(duration, period) - Number(paired);
    const inputs: string[] = cfg.input_channels ?? cfg.channels ?? [cfg.input_channel ?? (this.arduino ? "A0" : "ai0")];
    const outputs: string[] = cfg.output_channels ?? [cfg.output_channel ?? (this.arduino ? (send ? "D9" : "D3") : "ao0")];
    if (new Set(outputs.map(p => p?.split(" ")[0].split("/").pop())).size !== outputs.length)
      throw Error("Select distinct output channels.");
    if (!n || !Number.isFinite(n)) throw Error("Choose a finite, nonempty recording.");
    if (get && this.arduino && ts * 1e6 < arduinoMinScanUs(state.adcProfile, inputs.length))
      throw Error("Sample period too short for the selected ADC profile.");
    const {u_init: low = 0, u_final: high = 3, step_time: edge = Math.min(.5, duration / 10)} = {...cfg, ...(cfg.stimulus?.params ?? cfg.stimulus_params)};
    if (!send && !get && (Math.min(low, high) < (this.arduino ? 0 : -10) || Math.max(low, high) > (this.arduino ? 5 : 10)))
      throw Error("Step voltage outside the board range.");
    const open = !get && !send;
    if (open) {
      const short = (name:string)=>name.split(" ")[0].split("/").pop()!;
      if (!inputs.length || !outputs.length || new Set(inputs.map(short)).size!==inputs.length)
        throw Error("Select at least one and only distinct channels for each route.");
      if (cfg.calculate_pid!==false && (inputs.length!==1 || outputs.length!==1))
        throw Error("PID tuning requires exactly one input and one output (SISO).");
      if (this.arduino && (inputs.length>6 || !inputs.every(ch=>this.pins.analog.includes(ch))))
        throw Error("Select up to six supported Arduino inputs.");
      if (!this.arduino) {
        const dev=deviceShortCode("nidaq",state.device);
        const n=dev==="Dev2" ? (state.terminal==="Diff"?8:16) : {Diff:4,RSE:8,NRSE:0}[state.terminal];
        if (inputs.some(ch=>!Array.from({length:n},(_,i)=>"ai"+i).includes(short(ch))) ||
            [...inputs,...outputs].some(ch=>ch.includes("/") && ch.split("/")[0]!==dev))
          throw Error("Channel unavailable for the selected device and terminal configuration.");
      }
    }
    const pwm = (low!==0 && low!==5) || (high!==0 && high!==5);
    const clock = open ? channelClock(Array.from({length:n},(_,k)=>(k+Number(paired))*period),
      inputs, state, period, outputs, pwm) : null;
    const actual = clock?.info.programmed_period_s ?? period;
    const time = Array.from({length:n}, (_, k) => k * period);
    const drive = outputs.findIndex(pin => pin.split(" ")[0].split("/").pop() === benchWiring(state).actuator.split("/").pop());
    const requested: number[] = [];
    const measured = inputs.map(() => [] as number[]);
    const applied = outputs.map(() => [] as number[]);
    const states: number[][] = [];
    let previous = inputs.map(() => 0);
    for (const [k, t] of time.entries()) {
      const row = send ? waveform[k] : get ? cfg.u_bias ?? (this.arduino ? 2.5 : 3) : t >= edge ? high : low;
      const values = Array.isArray(row) ? row : [row];
      if ((values.length !== 1 && values.length !== outputs.length) || !values.every(Number.isFinite))
        throw Error("Supply one finite signal column or one per output channel.");
      requested.push(values[0]);
      outputs.forEach((pin, j) => {
        const value = values[j] ?? values[0];
        const name = pin.split(" ")[0];
        if (send && this.arduino && this.pins.digital.includes(name) && !this.pins.pwm.includes(name) && value > 0 && value < 5) {
          const board = state.device.includes("Mega") ? "MEGA2560" : "UNO";
          throw Error(`[PYDAQ] ${name} does not support PWM on ${board}; use a PWM pin (${this.pins.pwm.join(", ")}).`);
        }
        applied[j].push(this.drive(value, pin));
      });
      if (!paired) previous.forEach((v, j) => measured[j].push(v));
      const scan = this.plant.step(get ? applied[0][k] : applied[drive]?.[k] ?? 0, actual, state.boardFamily);
      states.push(scan.states);
      previous = inputs.map(pin => this.sense(scan, pin));
      if (paired) previous.forEach((v, j) => measured[j].push(v));
    }
    if (paired) time.forEach((_, i) => { time[i] = (i + 1) * period; });
    const artifacts: Record<string,string> = {};
    if (!send || cfg.save_time !== false) artifacts["time.dat"] = dat(time);
    const common = { time, states, artifacts };
    if (get) {
      const channels = Object.fromEntries(inputs.map((pin, j) => [pin, measured[j]]));
      const {timeChannels, info} = channelClock(time, inputs, state, ts);
      artifacts["time.dat"] = dat(time.map((_, k) => inputs.map(pin => timeChannels[pin][k])), " ");
      artifacts["data.dat"] = dat(time.map((_, k) => measured.map(col => col[k])), " ");
      const code = deviceShortCode(state.boardFamily, state.device);
      const board = code + (this.arduino ? " (PYDAQ4)" : code === "Dev1" ? " (USB-6008)" : " (USB-6211)");
      artifacts["timing.json"] = JSON.stringify({board, adc_profile: this.arduino ? state.adcProfile : null,
        terminal: this.arduino ? null : state.terminal, resolution_bits: this.arduino ? 10 : state.resolutionBits,
        plant: state.plantId, ts_s: ts, samples: n, channels: inputs, ...info, mode:"virtual-web-twin"});
      return {...common, channels, time_channels:timeChannels, channels_filtered:channels, bode:null, freq_response:null};
    }
    artifacts["input.dat"] = dat(time.map((_, k) => applied.map(col => col[k])));
    artifacts["output.dat"] = dat(measured[0]);
    if (send) {
      artifacts["routing.json"] = JSON.stringify({outputs, actuator:outputs[drive] ?? null, ts});
      return {...common, requested, applied: applied[0], measured: measured[0],
        applied_channels: Object.fromEntries(outputs.map((pin, j) => [pin, applied[j]]))};
    }
    const {timeChannels, info} = clock!;
    const matrix = (cols:number[][], voltage=false)=>cols.length===1 ? dat(cols[0]) :
      cols[0].map((_,i)=>cols.map(col=>voltage?col[i].toFixed(6):col[i]).join(" ")).join("\n")+"\n";
    artifacts["time.dat"]=matrix(inputs.map(ch=>timeChannels[ch]));
    artifacts["input.dat"]=matrix(inputs.map(()=>applied[0]),true);
    artifacts["output.dat"]=matrix(measured,true);
    const transition = applied[0].findIndex(v => v !== applied[0][0]);
    artifacts["timing.json"] = JSON.stringify({valid:true, complete:true, unit:"s", channels:inputs,outputs,...info,
      samples:n, sample_period_s:ts, step_time_s:transition < 0 ? null : time[transition] - (paired ? period : 0)});
    return {...common, time:timeChannels[inputs[0]], time_channels:timeChannels,
      measured_channels:Object.fromEntries(inputs.map((ch,i)=>[ch,measured[i]])),
      applied_channels:Object.fromEntries(outputs.map((ch,i)=>[ch,applied[i]])),
      input:applied[0], output:measured[0], pwm_pct:this.arduino ? applied[0].map(v => v*20) : [],
      step_route:{plant:state.plantId, family:state.boardFamily,device:deviceShortCode(state.boardFamily,state.device),
        profile:this.arduino?state.adcProfile:null,terminal:this.arduino?null:state.terminal,
        ts,input_channel:inputs[0],output_channel:outputs[0],ao_min:Math.min(low,high),ao_max:Math.max(low,high)},
      step_time_s:transition < 0 ? null : transition*period, stimulus_kind:"step", stimulus_summary:`Step ${low} -> ${high} V at ${edge} s`, zn:null};
  }

  update(changes: Params) {
    if (changes.ki > 1e-9) this.integral *= this.cfg.ki / changes.ki;
    Object.assign(this.cfg, changes);
    return {ok:true, ...this.cfg};
  }

  step(args: Params) {
    const {cfg, ts, history:h} = this;
    const start = args.delta === false ? 0 : h.time.length;
    const input = cfg.input_channel ?? (this.arduino ? "A0" : "ai0");
    const primary = cfg.mode === "simulation" ? (this.arduino ? "A0" : "ai0") : benchWiring(this.state).primary;
    const thermal = cfg.unit === "Temperature (C)";
    const speed = cfg.unit === "Speed (rpm)";
    if ((thermal && this.state.plantId !== "thermal_rig") || (speed && this.state.plantId !== "dc_motor")
        || ((thermal || speed) && input.split("/").pop() !== primary.split("/").pop())) throw Error("Choose the primary sensor and matching unit.");
    for (let i=0; i<Math.min(500, args.steps ?? 8); i++) {
      const y = thermal ? 25 + 20*this.feedback : speed ? 60*this.feedback/(2*Math.PI*.045) : this.feedback;
      const err = cfg.setpoint - y;
      const derivative = this.previous === undefined ? 0 : (this.previous-y)/ts;
      this.previous = y;
      const ki = cfg.type.includes("I") ? cfg.ki : 0;
      const kd = cfg.type.includes("D") ? cfg.kd : 0;
      this.integral = ki ? this.integral + err*ts : 0;
      const raw = cfg.kp*err + ki*this.integral + kd*derivative;
      const clamped = Math.min(this.high, Math.max(this.low, raw));
      if (ki && ((raw >= this.high && err > 0) || (raw <= this.low && err < 0))) this.integral -= err*ts;
      const u = this.drive(clamped, cfg.output_channel);
      const connected = cfg.mode === "simulation" || !cfg.output_channel ||
        cfg.output_channel.split(" ")[0].split("/").pop() === benchWiring(this.state).actuator.split("/").pop();
      this.feedback = this.sense(this.plant.step(connected ? u : 0, ts, this.state.boardFamily, cfg.disturbance), input);
      h.time.push(h.time.length*ts);
      h.output.push(y);
      h.control.push(u);
      h.error.push(err);
      h.setpoint.push(cfg.setpoint);
      h.saturated.push(Math.abs(raw-clamped) > 1e-9);
    }
    return {...Object.fromEntries(Object.entries(h).map(([key, v]) => [key, v.slice(start)])),
      cycles:h.time.length, saturated_now:h.saturated.at(-1), artifacts:args.delta === false ? this.export() : undefined};
  }

  export() {
    const h = this.history;
    return {"time.dat":dat(h.time), "output.dat":dat(h.output), "error.dat":dat(h.error),
      "setpoint.dat":dat(h.setpoint), "controls.dat":dat(h.control)};
  }
}
