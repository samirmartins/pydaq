function clamp(val: number, lo: number, hi: number): number {
  return val < lo ? lo : val > hi ? hi : val;
}

export function quantizeArduinoAI(voltage: number): number {
  const clamped = clamp(voltage, 0.0, 5.0);
  const code = Math.round((clamped / 5.0) * 1023.0);
  return (code / 1023.0) * 5.0;
}

// Python rounds exactly halfway codes to the nearest even integer.
function outputCode(value: number): number {
  return value % 1 === 0.5 ? 2 * Math.round(value / 2) : Math.round(value);
}

export function quantizeArduinoAO(voltage: number): number {
  const clamped = clamp(voltage, 0.0, 5.0);
  const code = outputCode((clamped / 5.0) * 255.0);
  return (code / 255.0) * 5.0;
}

export function quantizeNidaqAI(voltage: number, resolutionBits: 12 | 16 = 12): number {
  const clamped = clamp(voltage, -10.0, 10.0);
  const levels = (1 << resolutionBits) - 1;
  const code = Math.round(((clamped + 10.0) / 20.0) * levels);
  return (code / levels) * 20.0 - 10.0;
}

export function quantizeNidaqAO(voltage: number, resolutionBits: 12 | 16 = 12, aoMin = 0.0, aoMax = 5.0): number {
  const clamped = clamp(voltage, aoMin, aoMax);
  const levels = (1 << resolutionBits) - 1;
  const span = aoMax - aoMin;
  const code = outputCode(((clamped - aoMin) / span) * levels);
  return (code / levels) * span + aoMin;
}

export function arduinoMinScanUs(profile: "precision" | "performance", width: number): number {
  const divider = profile === "precision" ? 7 : 4;
  const floor = Math.floor(((27 << (divider - 4)) + 1) / 2) + 3;
  return Math.max(1, width) * floor;
}
