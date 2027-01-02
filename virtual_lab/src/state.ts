import noiseReferenceMv from "./noise_reference_mv.json";
import type { BoardFamily, PlantId } from "./sim/plants_fast";

export type OperationId = "get" | "send" | "step" | "model" | "pid" | "lqr" | "ddc";
export type PlotMode = "realtime" | "end" | "off";

export interface ModelHistoryEntry {
  id: number;
  label: string;
  metrics: { rrse: number; rmse: number; mae: number; r2: number };
  equationLatex: string;
  timeValid: number[];
  yValid: number[];
  yhatValid: number[];
  settings: Record<string, unknown>;
  syspyB64?: string;
}

export interface SummaryRow {
  label: string;
  value: string;
}

export interface Wiring {
  actuator: string;
  primary: string;
  secondary: string;
}

export function benchWiring(state: AppState): Wiring {
  const device = deviceShortCode(state.boardFamily, state.device);
  const rc = state.plantId === "rc_two_stage";
  const arduino = state.boardFamily === "arduino";
  const input = arduino ? "A" : `${device}/ai`;
  const defaults = {
    actuator: arduino ? "D3" : `${device}/ao0`,
    primary: input + (rc ? "1" : "0"),
    secondary: input + (rc ? "0" : "1"),
  };
  return {...defaults, ...state.wiring[device]};
}

export interface AppState {
  wiring: Record<string, Partial<Wiring>>;
  plantId: PlantId;
  physical?: number[];
  boardFamily: BoardFamily;
  device: string;
  extraArduinos: boolean;
  adcProfile: "precision" | "performance";
  terminal: "Diff" | "RSE" | "NRSE";
  resolutionBits: 12 | 16;
  benchBiasV: number;
  referenceSnrDb: number | null;
  activeOp: OperationId;
  plotMode: PlotMode;
  saveData: boolean;
  savePath: string;
  runtimeLayer: number;
  runtimeStage: string;
  runtimeMessage: string;
  footerNotice: string;
  ctaDisabled: boolean;
  ctaLabel: string;
  boardFault: string | null;
  verifiedFirmware: string | null;
  lastStep: any | null;
  lastModel: any | null;
  lastStaticSweep: any | null;
  modelHistory: ModelHistoryEntry[];
  artifacts: Record<string, string>;
  summaryRows: SummaryRow[];
  sampleSpacingMs: number | null;
  filterConfig: {
    enabled: boolean;
    kind: "fir" | "iir";
    design: string;
    mode: "lowpass" | "highpass" | "bandpass" | "bandstop";
    order: number;
    cutoff1: number;
    cutoff2: number;
    rp: number;
    rs: number;
    plotFreqResp: boolean;
  };
  lqrMatricesReady: boolean;
  lqrMatrices: {
    states: number;
    inputs: number;
    A: number[][];
    B: number[][];
    C: number[][];
    D: number[][];
    Q: number[][];
    R: number[][];
  };
  lqrReferenceEnabled: boolean;
  lqrReference: {
    mode: "manual" | "file";
    xRef: number[];
    uEq: number[];
    trajectory: number[][] | null;
  };
}

export function measurementNoiseMv(state: AppState): number {
  if (state.referenceSnrDb === null) return 0;
  const board = state.boardFamily === "arduino" ? "arduino" : state.device.includes("Dev2") ? "Dev2" : "Dev1";
  return noiseReferenceMv[board][state.plantId] * 10 ** (-state.referenceSnrDb / 20);
}

// The Python board accepts a multiplier of its nominal terminal noise.
export function measurementNoiseScale(state: AppState): number {
  const base = state.boardFamily === "arduino" ? 4 : { Diff: 2.5, NRSE: 5.5, RSE: 11 }[state.terminal];
  return measurementNoiseMv(state) / base;
}

export const ARDUINO_DEVICES = ["Arduino Uno (COM1)", "Arduino Mega 2560 (COM3)", "Arduino Uno (ttyACM0)"];
export const NIDAQ_DEVICES = ["USB-6008 (Dev1)", "USB-6211 (Dev2)"];

export const ARDUINO_ANALOG_PINS = Array.from({ length: 16 }, (_, i) => `A${i}`);
export const ARDUINO_PWM_OUT_PINS = ["D3", "D5", "D6", "D9", "D10", "D11", "D44", "D45", "D46"];
export const NIDAQ_AI_INDICES = Array.from({ length: 8 }, (_, i) => `ai${i}`);
export const NIDAQ_AO_INDICES = ["ao0", "ao1"];

export function nidaqTerminalOptions(device: string): AppState["terminal"][] {
  return device === "Dev2" ? ["Diff", "RSE", "NRSE"] : ["Diff", "RSE"];
}

export function nidaqInputPins(device: string, terminal: AppState["terminal"]): string[] {
  const count = device === "Dev2" ? (terminal === "Diff" ? 8 : 16) : ({ Diff: 4, RSE: 8, NRSE: 0 })[terminal];
  return Array.from({ length: count }, (_, index) => `${device}/ai${index}`);
}

export function connectedDevices(state: AppState): string[] {
  if (state.boardFamily === "nidaq") return NIDAQ_DEVICES;
  return state.extraArduinos ? ARDUINO_DEVICES : ARDUINO_DEVICES.slice(0, 1);
}

export function arduinoPins(device: string) {
  const mega = device.includes("Mega");
  const pwm = mega ? [...Array.from({ length: 12 }, (_, i) => `D${i + 2}`), "D44", "D45", "D46"] : ARDUINO_PWM_OUT_PINS.slice(0, 6);
  const digital = Array.from({ length: mega ? 52 : 12 }, (_, i) => "D" + (i + 2))
    .map(pin => pwm.includes(pin) ? pin + " (PWM)" : pin);
  return { analog: ARDUINO_ANALOG_PINS.slice(0, mega ? 16 : 6), pwm, digital };
}

export function deviceShortCode(family: BoardFamily, deviceLabel: string): string {
  if (family === "nidaq") {
    return deviceLabel.includes("Dev2") ? "Dev2" : "Dev1";
  }
  const m = deviceLabel.match(/\(([^)]+)\)/);
  return m ? m[1] : "COM1";
}

// The desktop simulation example has two inputs. Hardware uses its first column.
export const LQR_DEFAULT_B = [[.009882, .000948], [.000654, .125858]];

export function createInitialState(): AppState {
  return {
    wiring: {},
    plantId: "rc_two_stage",
    boardFamily: "arduino",
    device: ARDUINO_DEVICES[0],
    extraArduinos: false,
    adcProfile: "precision",
    terminal: "Diff",
    resolutionBits: 12,
    benchBiasV: 2.5,
    referenceSnrDb: 30,
    activeOp: "get",
    plotMode: "realtime",
    saveData: true,
    savePath: "Browser downloads",
    runtimeLayer: 0,
    runtimeStage: "init",
    runtimeMessage: "Preparing scientific runtime…",
    footerNotice: "",
    ctaDisabled: false,
    ctaLabel: "Start acquisition",
    boardFault: null,
    verifiedFirmware: null,
    lastStep: null,
    lastModel: null,
    lastStaticSweep: null,
    modelHistory: [],
    artifacts: {},
    summaryRows: [],
    sampleSpacingMs: 50,
    filterConfig: {
      enabled: false,
      kind: "fir",
      design: "Hamming",
      mode: "lowpass",
      order: 10,
      cutoff1: 0.1,
      cutoff2: 0.2,
      rp: 2,
      rs: 1,
      plotFreqResp: true,
    },
    lqrMatricesReady: false,
    lqrMatrices: {
      states: 2,
      inputs: 2,
      A: [
        [0.976745, 0.012426],
        [0.124256, 0.749233],
      ],
      B: LQR_DEFAULT_B.map(row => [...row]),
      C: [[1.0, 0.0], [0.0, 1.0]],
      D: [[0.0,0.0], [0.0,0.0]],
      Q: [
        [1.0, 0.0],
        [0.0, 1.0],
      ],
      R: [[1,0],[0,1]],
    },
    lqrReferenceEnabled: false,
    lqrReference: {
      mode: "manual",
      xRef: [0, 0],
      uEq: [0, 0],
      trajectory: null,
    },
  };
}
