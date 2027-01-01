import { openPydaqDialog } from "../components/modal";
import { PydaqPlotCanvas } from "../components/plot_canvas";
import { escapeHtml } from "../utils/math";
import type { ViewContext } from "./context";

export type SourceParams = Record<string, number | number[] | string | null>;
export interface SignalPreview { u: number[]; applied: number[]; freq_hz: number[]; mag: number[]; params: SourceParams }
interface EditorPreview extends Omit<SignalPreview, "u"> {
  summary: string;
  pwm_axis: boolean;
  nyquist_hz: number | null;
}

export const sources: Record<string, string> = {
  "file": "Data file (.dat)",
  "prbs": "PRBS",
  "aprbs": "APRBS",
  "multisine": "Multisine",
  "chirp": "Chirp",
  "band_limited_noise": "Band-limited noise",
  "ternary": "Ternary PRS",
  "double_pulse": "Double pulse",
  "sine": "Sine wave",
  "square": "Square / PWM"
};

const labels: Record<string, string> = {
  "low": "Low level (V)",
  "middle": "Middle level (V)",
  "high": "High level (V)",
  "base": "Baseline (V)",
  "bias": "Offset / bias (V)",
  "seed": "Seed",
  "min_hold": "Minimum hold (s)",
  "max_hold": "Maximum hold (s)",
  "hold": "Hold (s)",
  "period": "Period (s)",
  "frequencies": "Tone frequencies (Hz)",
  "amplitudes": "Tone amplitudes (V)",
  "phases": "Phases (degrees, blank for seeded phases)",
  "start": "Start frequency (Hz)",
  "end": "End frequency (Hz)",
  "sweep": "Sweep",
  "duration": "Sweep duration (s)",
  "amplitude": "Amplitude (V)",
  "low_frequency": "Lower cutoff (Hz)",
  "high_frequency": "Upper cutoff (Hz)",
  "rms": "AC RMS (V)",
  "first_level": "First pulse (V)",
  "second_level": "Second pulse (V)",
  "lead": "Lead time (s)",
  "first": "First pulse duration (s)",
  "gap": "Gap (s)",
  "second": "Second pulse duration (s)",
  "tail": "Recovery time (s)",
  "bits": "PRBS bits",
  "var_tb": "Samples per bit (Tb_var)",
  "frequency": "Frequency (Hz)",
  "phase": "Phase (degrees)",
  "duty": "Duty cycle (%)"
};

function spinSettings(key:string, simple:boolean) {
  if(key==="seed")return {min:0,max:2147483647,digits:0};
  if(simple && key==="bits")return {min:3,max:23,digits:0};
  if(simple && key==="var_tb")return {min:1,max:100000,digits:0};
  if(simple && key==="duty")return {min:0,max:100,digits:2};
  if(simple && key==="phase")return {min:-360,max:360,digits:2};
  return {min:simple?-1e6:-1e9,max:simple?1e6:1e9,digits:simple?6:9};
}

export function openSourceEditor(ctx: ViewContext, operation: string, kind: string, ts: number,
    duration: number, initial: SourceParams, apply: (params: SourceParams) => void, output_channel?: string, context?: { cycle_mode?: string; bounds: number[] }): void {
  const body = document.createElement("div");
  body.className = "source-editor-fields";
  body.dataset.sourceKind = kind;
  const simple = ["sine", "square", "prbs"].includes(kind);
  const fieldLabel = (key: string) => key === "bias" && !simple ? "Operating level (V)" : labels[key];
  const sidebar = document.createElement("div");
  const fields = Object.entries(initial).map(([key, value]) => {
    const id = `source-${key}`;
    const attrs = `id="${id}" data-source-field="${key}"`;
    const spin=typeof value==="number" ? spinSettings(key,simple) : undefined;
    const display=typeof value==="number" ? value.toFixed(spin!.digits) :
      Array.isArray(value) ? value.map(v=>Number(v.toPrecision(12))).join(", ") : String(value??"");
    const input = key === "sweep"
      ? `<select class="pydaq-select" ${attrs}><option>linear</option>
           <option ${value === "logarithmic" ? "selected" : ""}>logarithmic</option></select>`
      : `<input class="pydaq-input" ${attrs} type="text" ${spin ? `inputmode="decimal" min="${spin.min}" max="${spin.max}" data-spin-digits="${spin.digits}"` : ""}
           step="any" value="${escapeHtml(display)}">`;
    return `<div class="pydaq-row"><label for="${id}">${escapeHtml(fieldLabel(key))}</label>${input}</div>`;
  });
  body.innerHTML = fields.join("");
  sidebar.innerHTML = `<p role="status" data-source-summary></p><div data-source-chart></div>`;
  const status = sidebar.querySelector("p")!;
  const chart = sidebar.querySelector<HTMLElement>("[data-source-chart]")!;
  let plot: PydaqPlotCanvas | undefined;
  let spectrum: PydaqPlotCanvas | undefined;
  let revision = 0;
  let pending: number | undefined;
  let applyButton: HTMLButtonElement;
  body.oninput = () => {
    revision++;
    applyButton.disabled = true;
    plot?.destroy();
    spectrum?.destroy();
    chart.replaceChildren();
    status.textContent = "";
    window.clearTimeout(pending);
    pending = window.setTimeout(() => void evaluate(), 120);
  };
  const evaluate = async (close?: () => void) => {
    window.clearTimeout(pending);
    const request = ++revision;
    applyButton.disabled = true;
    try {
      const params: SourceParams = {};
      for (const key of Object.keys(initial)) {
        const field=body.querySelector<HTMLInputElement>(`[data-source-field="${key}"]`)!;
        const raw=field.value.trim();
        if(field.hasAttribute("data-spin-digits") && (Number(raw)<Number(field.min) || Number(raw)>Number(field.max)))
          throw new Error(`${fieldLabel(key)} must be between ${field.min} and ${field.max}.`);
        if (key === "sweep") params[key] = raw;
        else if (key === "phases" && !raw) params[key] = null;
        else {
          const list = ["frequencies", "amplitudes", "phases"].includes(key);
          const values = (list ? raw.split(/[,;\s]+/) : [raw]).map(Number);
          if (!raw || !values.every(Number.isFinite) ||
              (["bits", "var_tb", "seed"].includes(key) && !Number.isInteger(values[0]))) {
            throw new Error(`Invalid value for ${fieldLabel(key)}.`);
          }
          params[key] = list ? values : values[0];
        }
      }
      const result = await ctx.runtime.engineCall<EditorPreview>("preview_signal_source", {
        kind, ts, duration, params, output_channel, ...context, source_editor: true,
        include_optional_spectrum: !context?.cycle_mode && operation !== "Signal Generation",
      });
      if (request !== revision) return;
      if (close) {
        close();
        apply(result.params);
        return;
      }
      plot?.destroy();
      spectrum?.destroy();
      const u = result.applied;
      status.textContent = result.summary;
      if (result.nyquist_hz !== null) {
        const [primary, ...details] = result.summary.split("\n");
        const warning = document.createElement("span");
        warning.className = "source-nyquist-warning";
        warning.textContent = `Warning: Frequency at or above Nyquist (${result.nyquist_hz} Hz). Aliasing may occur.`;
        status.replaceChildren(primary, warning, details.join("\n"));
      }
      const spectral = result.freq_hz.length > 0;
      const height = kind === "multisine" ? 141 : 160;
      plot = new PydaqPlotCanvas({
        hideToolbar: true, hideLegend: true, showPwmAxis: result.pwm_axis,
        xLabel: "Time (s)", yLabel: "Output (V)", x: u.map((_, i) => i * ts),
        series: [{label: sources[kind], color: "#005452", data: u}], height: spectral ? height : 210,
      });
      spectrum = spectral ? new PydaqPlotCanvas({
        hideToolbar: true, hideLegend: true, xLabel: "Frequency (Hz)", yLabel: "Amplitude (V)",
        x: result.freq_hz, series: [{label: "AC spectrum", color: "#214788", data: result.mag}], height,
      }) : undefined;
      chart.replaceChildren(plot.element);
      if (spectrum) chart.appendChild(spectrum.element);
      applyButton.disabled = false;
    } catch (err) {
      if (request === revision) status.textContent = String(err);
    }
  };
  const { dialog, close } = openPydaqDialog({
    breadcrumb: ["PYDAQ", simple ? operation : "Excitation", sources[kind]], body, sidebar,
    width: simple ? "820px" : "870px", height: simple ? "480px" : "560px",
    onClose: () => { window.clearTimeout(pending); revision++; plot?.destroy(); spectrum?.destroy(); },
    actions: [
      {label: "Cancel", onClick: close => close()},
      {label: "Apply", attr: "data-source-apply", primary: true, disabled: true, onClick: close => void evaluate(close)},
    ],
  });
  dialog.classList.add("source-editor");
  applyButton = dialog.querySelector<HTMLButtonElement>("[data-source-apply]")!;
  body.querySelector<HTMLElement>("[data-source-field]")?.focus({ preventScroll: true });
  body.onkeydown = event => {
    if (event.key !== "Enter" || !(event.target instanceof HTMLInputElement)) return;
    event.preventDefault();
    void evaluate(close);
  };
  void evaluate();
}
