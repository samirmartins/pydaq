import type { AppState } from "../state";

type Listener = (voltage: number, when: number) => void;
const observers = new WeakMap<AppState, Set<Listener>>();

export function setBenchSupply(state: AppState, voltage: number): void {
  if (state.benchBiasV === voltage) return;
  const when = performance.now();
  state.benchBiasV = voltage;
  observers.get(state)?.forEach(listener => listener(voltage, when));
}

export function observeBenchSupply(state: AppState, listener: Listener): () => void {
  const listeners = observers.get(state) ?? new Set<Listener>();
  observers.set(state, listeners);
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (!listeners.size) observers.delete(state);
  };
}
