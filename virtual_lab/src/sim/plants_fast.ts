export type PlantId =
  | "rc_two_stage"
  | "dc_motor"
  | "thermal_rig"
  | "solenoid_hysteresis";

export type BoardFamily = "arduino" | "nidaq";

export interface FastPlantMetadata {
  id: PlantId;
  name: string;
  shortName: string;
  subtitle: string;
  schematicUrl: string;
  defaultTs: number;
  recommendedDuration: number;
  params: Array<{ label: string; value: string }>;
  channels: Array<{ id: string; label: string; unit: string }>;
}

export interface FastPlantStepResult {
  ch0: number;
  ch1: number;
  states: number[];
}

export const PLANT_METADATA: Record<PlantId, FastPlantMetadata> = {
  rc_two_stage: {
    id: "rc_two_stage",
    name: "Two-Stage RC Network with Buffer & Delay",
    shortName: "1. RC Network",
    subtitle: "Linear cascaded RC filter with transport delay (reference for Step, ZN, ARX, PID, LQR, NCbT)",
    schematicUrl: "./assets/plants/rc_two_stage.svg",
    defaultTs: 0.05,
    recommendedDuration: 6.0,
    params: [
      { label: "R1 / C1", value: "10 kOhm / 22 uF" },
      { label: "R2 / C2", value: "22 kOhm / 22 uF" },
      { label: "Delay", value: "0.06 s" },
    ],
    channels: [
      { id: "ch0", label: "Output Voltage v_C2", unit: "V" },
      { id: "ch1", label: "Stage 1 Voltage v_C1", unit: "V" },
    ],
  },
  dc_motor: {
    id: "dc_motor",
    name: "Armature-Controlled DC Motor Bench",
    shortName: "2. DC Motor",
    subtitle: "Multi-scale armature current + speed dynamics with dry-friction deadband and magnetic saturation",
    schematicUrl: "./assets/plants/dc_motor.svg",
    defaultTs: 0.02,
    recommendedDuration: 4.0,
    params: [
      { label: "Ra / La", value: "2.4 Ohm / 5 mH" },
      { label: "Kt = Ke", value: "0.095 V*s/rad" },
      { label: "J / B", value: "2.2e-3 kg*m2 / 1.2e-3" },
    ],
    channels: [
      { id: "ch0", label: "Tachogenerator Voltage", unit: "V" },
      { id: "ch1", label: "Shunt Current Voltage", unit: "V" },
    ],
  },
  thermal_rig: {
    id: "thermal_rig",
    name: "Thermal Power-Resistor Rig with NTC/LM35",
    shortName: "3. Thermal Rig",
    subtitle: "Nonlinear radiative heat balance with conduction dead time and analytic steady-state curve",
    schematicUrl: "./assets/plants/thermal_rig.svg",
    defaultTs: 0.2,
    recommendedDuration: 60.0,
    params: [
      { label: "C_th / R_th", value: "0.7 J/K / 2.8 K/W" },
      { label: "R_h", value: "8.0 Ohm" },
      { label: "Dead time", value: "0.18 s" },
    ],
    channels: [
      { id: "ch0", label: "Temperature Sensor Voltage", unit: "V" },
      { id: "ch1", label: "Heater Drive Monitor", unit: "V" },
    ],
  },
  solenoid_hysteresis: {
    id: "solenoid_hysteresis",
    name: "Electromagnetic Solenoid Actuator with Hysteresis",
    shortName: "4. Solenoid",
    subtitle: "Coil + Duhem magnetic hysteresis memory coupled to spring-damper armature and Hall sensor",
    schematicUrl: "./assets/plants/solenoid_hysteresis.svg",
    defaultTs: 0.02,
    recommendedDuration: 4.0,
    params: [
      { label: "R / L(x)", value: "6.0 Ohm / 60-90 mH" },
      { label: "m / c / k", value: "0.08 kg / 1.2 / 45" },
      { label: "Stroke", value: "12 mm (Duhem F~B^2)" },
    ],
    channels: [
      { id: "ch0", label: "Hall Position Voltage", unit: "V" },
      { id: "ch1", label: "Coil Current Voltage", unit: "V" },
    ],
  },
};

function clamp(val: number, lo: number, hi: number): number {
  return val < lo ? lo : val > hi ? hi : val;
}

function clampForBoard(val: number, board: BoardFamily): number {
  return board === "nidaq" ? clamp(val, -10.0, 10.0) : clamp(val, 0.0, 5.0);
}

function rk4Step(state: number[], h: number, deriv: (s: number[]) => number[]): number[] {
  const n = state.length;
  const k1 = deriv(state);
  const s2 = new Array<number>(n);
  for (let i = 0; i < n; i++) s2[i] = state[i] + 0.5 * h * k1[i];
  const k2 = deriv(s2);
  const s3 = new Array<number>(n);
  for (let i = 0; i < n; i++) s3[i] = state[i] + 0.5 * h * k2[i];
  const k3 = deriv(s3);
  const s4 = new Array<number>(n);
  for (let i = 0; i < n; i++) s4[i] = state[i] + h * k3[i];
  const k4 = deriv(s4);
  const out = new Array<number>(n);
  for (let i = 0; i < n; i++) {
    out[i] = state[i] + (h / 6.0) * (k1[i] + 2.0 * k2[i] + 2.0 * k3[i] + k4[i]);
  }
  return out;
}

class DelayLine {
  private history: Array<[number, number]>;
  constructor(private delayS: number, private initial: number) {
    this.history = [[-1.0, initial], [0.0, initial]];
  }
  reset(initial: number): void {
    this.initial = initial;
    this.history = [[-1.0, this.initial], [0.0, this.initial]];
  }
  pushAndSample(t: number, value: number): number {
    this.history.push([t, value]);
    const targetT = t - this.delayS;
    let result = this.history[this.history.length - 1][1];
    if (targetT <= this.history[0][0]) {
      result = this.history[0][1];
    } else {
      for (let i = 0; i < this.history.length - 1; i++) {
        const [t0, v0] = this.history[i];
        const [t1, v1] = this.history[i + 1];
        if (targetT >= t0 && targetT <= t1) {
          const alpha = t1 === t0 ? 0.0 : (targetT - t0) / (t1 - t0);
          result = v0 + alpha * (v1 - v0);
          break;
        }
      }
    }
    const cutoff = targetT - 0.5;
    while (this.history.length > 2 && this.history[1][0] < cutoff) {
      this.history.shift();
    }
    return result;
  }
}

export class FastPlant {
  public t = 0.0;
  public state: number[] = [];
  private delay: DelayLine;

  constructor(public readonly plantId: PlantId) {
    this.delay = new DelayLine(plantId === "rc_two_stage" ? 0.06 : 0.18, plantId === "thermal_rig" ? 25.0 : 0.0);
    this.reset();
  }

  public reset(): void {
    this.t = 0.0;
    if (this.plantId === "thermal_rig") {
      this.state = [25.0];
      this.delay.reset(25.0);
    } else if (this.plantId === "solenoid_hysteresis") {
      this.state = [0.0, 0.0, 0.0, 0.0];
    } else {
      this.state = [0.0, 0.0];
      this.delay.reset(0.0);
    }
  }

  private maxSubstep(): number {
    switch (this.plantId) {
      case "rc_two_stage": return 0.005;
      case "dc_motor": return 0.0005;
      case "thermal_rig": return 0.02;
      case "solenoid_hysteresis": return 0.002;
    }
  }

  public step(u: number, dt: number, board: BoardFamily = "arduino", disturbance = 0.0): FastPlantStepResult {
    const safeDt = Math.max(1e-6, dt);
    const uCmd = clampForBoard(u, board);
    const substeps = Math.max(1, Math.ceil(safeDt / this.maxSubstep()));
    const h = safeDt / substeps;

    let ch0 = 0.0;
    let ch1 = 0.0;

    if (this.plantId === "rc_two_stage") {
      const deriv = (s: number[]) => [
        ((uCmd - s[0]) / 10000.0) / 22e-6,
        ((s[0] - s[1]) / 22000.0 + (0.5 * disturbance) / 22000.0) / 22e-6,
      ];
      for (let i = 0; i < substeps; i++) {
        this.state = rk4Step(this.state, h, deriv);
        this.t += h;
        ch0 = this.delay.pushAndSample(this.t, this.state[1]);
      }
      ch1 = this.state[0];
    } else if (this.plantId === "dc_motor") {
      const va = board === "nidaq" ? 1.2 * uCmd : 2.4 * uCmd;
      const deriv = (s: number[]) => {
        const [ia, w] = s;
        const di = (va - 2.4 * ia - 0.095 * w) / 0.005;
        const tauEm = 0.095 * 3.5 * Math.tanh(ia / 3.5);
        const tauF = 0.025 * Math.tanh(w / 0.25);
        const dw = (tauEm - 0.0012 * w - tauF - 0.02 * disturbance) / 0.0022;
        return [di, dw];
      };
      for (let i = 0; i < substeps; i++) {
        this.state = rk4Step(this.state, h, deriv);
        this.t += h;
      }
      ch0 = clampForBoard(0.045 * this.state[1], board);
      ch1 = clampForBoard(0.8 * this.state[0], board);
    } else if (this.plantId === "thermal_rig") {
      const vh = board === "nidaq" ? 1.6 * Math.abs(uCmd) : 3.2 * uCmd;
      const pIn = (vh * vh) / 8.0 + 4.0 * disturbance;
      const tak = 25.0 + 273.15;
      const deriv = (s: number[]) => {
        const tk = s[0] + 273.15;
        return [(pIn - (s[0] - 25.0) / 2.8 - 6.5e-10 * (tk ** 4 - tak ** 4)) / 0.7];
      };
      for (let i = 0; i < substeps; i++) {
        this.state = rk4Step(this.state, h, deriv);
        this.t += h;
        const tempDel = this.delay.pushAndSample(this.t, this.state[0]);
        ch0 = clampForBoard((tempDel - 25.0) * 0.05, board);
      }
      ch1 = clampForBoard(vh / 4.0, board);
    } else {
      const uEff = board === "nidaq" ? 0.5 * Math.abs(uCmd) : Math.abs(uCmd);
      const rawAsc0 = 0.5 * (1.0 + Math.tanh(2.2 * -1.15));
      const rawDesc0 = 0.5 * (1.0 + Math.tanh(2.2 * -0.6));
      const deriv = (s: number[]) => {
        const [ic, x, v, bMem] = s;
        const xc = clamp(x, 0.0, 0.012);
        const lx = 0.06 + 0.03 * (xc / 0.012);
        const dlDx = 0.03 / 0.012;
        const di = (uEff + 0.5 * disturbance - 6.0 * ic - ic * dlDx * v) / lx;
        const hField = Math.max(0.0, ic) / 0.42;
        const dh = di / 0.42;
        const bAsc = Math.max(0.0, (0.5 * (1.0 + Math.tanh(2.2 * (hField - 1.15))) - rawAsc0) / (1.0 - rawAsc0));
        const bDesc = Math.max(0.0, (0.5 * (1.0 + Math.tanh(2.2 * (hField - 0.6))) - 0.5 * rawDesc0) / (1.0 - 0.5 * rawDesc0));
        const db = 6.0 * ((bAsc - bMem) * Math.max(dh, 0.0) + (bDesc - bMem) * Math.max(-dh, 0.0));
        const bc = clamp(bMem, 0.0, 1.0);
        const fMag = 0.56 * bc * bc;
        const dv = (fMag - 1.2 * v - 45.0 * xc) / 0.08;
        return [di, v, dv, db];
      };
      for (let i = 0; i < substeps; i++) {
        this.state = rk4Step(this.state, h, deriv);
        if (this.state[1] <= 0.0) {
          this.state[1] = 0.0;
          if (this.state[2] < 0.0) this.state[2] = 0.0;
        } else if (this.state[1] >= 0.012) {
          this.state[1] = 0.012;
          if (this.state[2] > 0.0) this.state[2] = 0.0;
        }
        this.state[3] = clamp(this.state[3], 0.0, 1.0);
        this.t += h;
      }
      ch0 = clampForBoard((this.state[1] / 0.012) * 4.5, board);
      ch1 = clampForBoard(this.state[0] * 4.0, board);
    }

    return { ch0, ch1, states: [...this.state] };
  }
}

export function createFastPlant(id: PlantId): FastPlant {
  return new FastPlant(id);
}
