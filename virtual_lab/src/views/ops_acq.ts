import { bindChannelPicker } from "../components/channel_picker";
import { recordingDestination } from "../utils/download";
import { signalTimingFiles } from "../utils/recorded_timing";
import { numericValue } from "../utils/decimal";
import { sessionNotice } from "../components/session_notice";
import { heldSignalPreview } from "../components/held_signal_preview";
import { openPlantReference } from "./plant_reference";
import { openSourceEditor, sources, type SourceParams, type SignalPreview } from "./signal_source";
import { showStates } from "./bench_bar";
import { installPlotWindowActions } from "../components/plot_window_actions";
import { openPydaqDialog } from "../components/modal";
import { PydaqMultiPlot, PydaqPlotCanvas, type PlotSeries } from "../components/plot_canvas";
import { PLANT_METADATA } from "../sim/plants_fast";
import {
  arduinoPins,
  deviceShortCode,
  NIDAQ_AO_INDICES,
  type AppState,
} from "../state";
import { downloadText, downloadZip, type ArchiveDelivery } from "../utils/download";
import { escapeHtml } from "../utils/math";
import { driveOutput, deferredOutput, type OutputHeader } from "../components/clocked_output";
import { clockAcquisition, deferredAdc } from "../components/clocked_acquisition";
import { waitForAcquisition } from "../components/sampled_operation";
import { startPlotStream, type StreamHandle } from "../utils/stream_plot";
import {
  bindOutputSectionEvents,
  formatRate,
  formatSpacing,
  renderOutputSectionHtml,
  type ViewContext,
} from "./context";

export type { ViewContext } from "./context";

function stdDev(values: number[]): number {
  if (!values.length) return 0;
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  return Math.sqrt(values.reduce((acc, v) => acc + (v - mean) ** 2, 0) / values.length);
}

/* ============================================================================
   DIGITAL FILTER DIALOG — PYDAQ / Data Acquisition / Digital filter
   ============================================================================ */
const FIR_DESIGNS = ["Hamming", "Hann", "Blackman", "Bartlett-Hann", "Kaiser", "Gauss"];
const IIR_DESIGNS = ["Butterworth", "Chebyshev Type I", "Chebyshev Type II", "Elliptic"];

interface FilterResponse {
  freq_hz: number[];
  phase_freq_hz: number[];
  taps: number;
  mag_lin: number[];
  mag_db: number[];
  phase_deg_wrapped: (number | null)[];
}

interface AcquisitionSpectra {
  kind: "fir" | "iir";
  freq_hz: number[];
  orig_mag: Record<string, number[]>;
  filt_mag: Record<string, number[]>;
  orig_db: Record<string, number[]>;
  filt_db: Record<string, number[]>;
  bode: FilterResponse;
}

function frequencyPanels() {
  const element = document.createElement("div");
  element.innerHTML = `
    <div class="pydaq-segment-group" role="group" aria-label="Magnitude scale">
      <button type="button" class="pydaq-segment-btn" data-bode-scale="linear" aria-pressed="true">Linear</button>
      <button type="button" class="pydaq-segment-btn" data-bode-scale="db" aria-pressed="false">dB</button>
    </div>
    <div data-bode-plot></div>`;
  const host = element.querySelector<HTMLElement>("[data-bode-plot]")!;
  const details = document.createElement("details");
  details.className = "filter-scale-options";
  details.innerHTML = "<summary>Magnitude scale</summary>";
  details.append(element.querySelector(".pydaq-segment-group")!);
  element.append(details);
  const plots: PydaqPlotCanvas[] = [];
  let current: FilterResponse | undefined;
  let db = false;
  function clear() {
    current = undefined;
    plots.splice(0).forEach(plot => plot.destroy());
    host.replaceChildren();
  }
  function show(data: FilterResponse) {
    clear();
    current = data;
    const axis = {desktopAxes:true, releaseGrid:true};
    plots.push(new PydaqPlotCanvas({
      ...axis, axisInsets:{left:73,top:10,right:9,bottom:15},
      onZoomX:(min,max)=>plots[1]?.setExternalXScale(min,max),
      xLabel: "Frequency (Hz)", yLabel: db ? "Gain (dB)" : "Gain",
      x: data.freq_hz, height: 185, hideToolbar: true, hideXLabel:true, hideXValues:true,
      series: [{ label: "Magnitude", color: "#005452",
        data: db ? data.mag_db : data.mag_lin }],
    }), new PydaqPlotCanvas({
      ...axis, axisInsets:{left:73,top:10,right:9,bottom:48},
      onZoomX:(min,max)=>plots[0]?.setExternalXScale(min,max),
      xLabel: "Frequency (Hz)", yLabel: "Phase (°)",
      x: data.phase_freq_hz, height: 177, hideToolbar: true,
      series: [{ label: "Phase", data: data.phase_deg_wrapped, color: "#005452", preciseGaps:true }],
    }));
    host.append(...plots.map(plot => plot.element));
  }
  const buttons = element.querySelectorAll<HTMLButtonElement>("[data-bode-scale]");
  buttons.forEach(button => button.onclick = () => {
    db = button.dataset.bodeScale === "db";
    buttons.forEach(b => b.setAttribute("aria-pressed", String(b === button)));
    if (current) show(current);
  });
  return { element, clear, show };
}

function acquisitionSpectraPlot(spectra: AcquisitionSpectra): PydaqMultiPlot {
  const bode = spectra.bode;
  const colors = ["#005452", "#214788", "#562E85", "#811C39"];
  const optionsFor = (db: boolean) => {
    const yLabel = db ? "Magnitude (dB)" : spectra.kind === "fir" ? "Magnitude (%)" : "Magnitude";
    const common = {xLabel: "Frequency (Hz)", height: 130, releaseGrid: true};
    const spectrum = (source: "orig" | "filt", title: string) => ({
      ...common, title, yLabel, hideXLabel: true, x: spectra.freq_hz,
      series: Object.entries(spectra[`${source}_${db ? "db" : "mag"}`])
        .map(([label, data], i) => ({label, data, color:colors[i % colors.length]})),
    });
    return [
      spectrum("orig", "Original signal"), spectrum("filt", "Filtered signal"),
      {...common, title:"Filter response", yLabel:db ? "Gain (dB)" : "Gain", hideXLabel:true, x:bode.freq_hz,
        series:[{label:"|H(f)|", data: db ? bode.mag_db : bode.mag_lin}]},
      {...common, yLabel:"Phase (°)", x:bode.phase_freq_hz,
        series:[{label:"Phase", data:bode.phase_deg_wrapped, preciseGaps:true}]},
    ];
  };
  const initial = optionsFor(false);
  const attachDescription = (panel: PydaqPlotCanvas, options: typeof initial[number]) => {
    panel.element.setAttribute("role", "group");
    panel.element.setAttribute("aria-label", "title" in options ? `${options.title} — ${options.yLabel}` : options.yLabel);
  };
  const stack = new PydaqMultiPlot({
    title: "Frequency Response", panels: initial, linkX: true, linkXByPixel: true, showDbToggle: true,
    onDbToggle: db => {
      for (const [index, options] of optionsFor(db).slice(0, 3).entries()) {
        const panel = stack.panels[index];
        panel.update({yLabel: options.yLabel, series:options.series});
        attachDescription(panel, options);
      }
    },
  });
  stack.panels.forEach((panel, index) => attachDescription(panel, initial[index]));
  stack.element.setAttribute("data-bode-plot", "");
  return stack;
}

type FilterKind = AppState["filterConfig"]["kind"];
type FilterMode = AppState["filterConfig"]["mode"];
type FilterDraft = {
  design: string;
  mode: FilterMode;
  order: string;
  single: string;
  lower: string;
  upper: string;
  ripple: string;
  attenuation: string;
};

const committedFilterDrafts = new WeakMap<AppState, Record<FilterKind, FilterDraft>>();
const isBandFilter = (mode: FilterMode) => mode === "bandpass" || mode === "bandstop";

function openFilterDialog(ctx: ViewContext, ts: number, onClosed: () => void): void {
  const f = { ...ctx.state.filterConfig };
  const response = frequencyPanels();
  let revision = 0;
  const saved = committedFilterDrafts.get(ctx.state);
  const makeDraft = (kind: FilterKind): FilterDraft => {
    if (saved) return { ...saved[kind] };
    return {
      design: kind === "fir" ? "Hamming" : "Chebyshev Type I",
      mode: "lowpass", order: kind === "fir" ? "10" : "2",
      single: "0.1", lower: "0.1", upper: "0.2",
      ripple: String(f.rp), attenuation: String(f.rs),
    };
  };
  const drafts: Record<FilterKind, FilterDraft> = { fir: makeDraft("fir"), iir: makeDraft("iir") };
  if (!saved) {
    const active = drafts[f.kind];
    active.design = f.design;
    active.mode = f.mode;
    active.order = String(f.order);
    if (isBandFilter(f.mode)) {
      active.lower = String(f.cutoff1);
      active.upper = String(f.cutoff2);
    } else active.single = String(f.cutoff1);
  }

  const body = document.createElement("div");
  body.setAttribute("data-filter-modal", "true");
  body.innerHTML = `
    <div class="pydaq-row" style="margin-top:0" data-filter-line="kind">
      <label class="pydaq-label" for="flt-kind">Filter</label>
      <select id="flt-kind" class="pydaq-select" data-filter-kind>
        <option value="fir" ${f.kind === "fir" ? "selected" : ""}>FIR</option>
        <option value="iir" ${f.kind === "iir" ? "selected" : ""}>IIR</option>
      </select>
    </div>
    <div class="pydaq-row" data-filter-line="plot">
      <span class="pydaq-label">Plot frequency response</span>
      <div class="pydaq-radio-group">
        <label class="pydaq-radio"><input type="radio" name="flt-plot" value="yes" data-filter-plot="yes" ${f.plotFreqResp ? "checked" : ""} /> Yes</label>
        <label class="pydaq-radio"><input type="radio" name="flt-plot" value="no" data-filter-plot="no" ${!f.plotFreqResp ? "checked" : ""} /> No</label>
      </div>
    </div>

    <div class="pydaq-section">
      <div class="pydaq-row" style="margin-top:0" data-filter-line="design">
        <label class="pydaq-label" for="flt-design">Filter design</label>
        <select id="flt-design" class="pydaq-select" data-filter-design></select>
      </div>
      <div class="pydaq-row" data-filter-line="order">
        <label class="pydaq-label" for="flt-order">Order</label>
        <input id="flt-order" class="pydaq-input" type="number" min="1" max="127" step="1" data-filter-order value="${f.order}" />
      </div>
      <div class="pydaq-row" data-filter-line="mode">
        <label class="pydaq-label" for="flt-mode">Type</label>
        <select id="flt-mode" class="pydaq-select" data-filter-mode>
          <option value="lowpass" ${f.mode === "lowpass" ? "selected" : ""}>lowpass</option>
          <option value="highpass" ${f.mode === "highpass" ? "selected" : ""}>highpass</option>
          <option value="bandpass" ${f.mode === "bandpass" ? "selected" : ""}>bandpass</option>
          <option value="bandstop" ${f.mode === "bandstop" ? "selected" : ""}>bandstop</option>
        </select>
      </div>
      <div class="pydaq-row" data-filter-line="cutoff">
        <label class="pydaq-label" data-filter-cutoff-label for="flt-cut1">Cutoff (Hz)</label>
        <div class="filter-cutoff-inputs">
          <input id="flt-cut1" class="pydaq-input" type="text" inputmode="decimal" min="0" step="any" data-filter-cut1 value="${f.cutoff1}" />
          <span data-filter-band-separator aria-hidden="true" hidden>to</span>
          <input id="flt-cut2" class="pydaq-input" type="text" inputmode="decimal" min="0" step="any" aria-label="Upper cutoff (Hz)"
                 data-filter-cut2 value="${f.cutoff2}" hidden />
        </div>
      </div>
      <div class="pydaq-row" data-filter-line="rp" data-rp-row style="display:none">
        <label class="pydaq-label" for="flt-rp">Passband ripple (dB)</label>
        <input id="flt-rp" class="pydaq-input" type="text" inputmode="decimal" min="0.1" step="0.1" data-filter-rp value="${f.rp}" />
      </div>
      <div class="pydaq-row" data-filter-line="rs" data-rs-row style="display:none">
        <label class="pydaq-label" for="flt-rs">Stopband attenuation (dB)</label>
        <input id="flt-rs" class="pydaq-input" type="number" min="1" step="1" data-filter-rs value="${f.rs}" />
      </div>
    </div>

  `;

  const modeSel = body.querySelector<HTMLSelectElement>("[data-filter-mode]")!;
  const kindSel = body.querySelector<HTMLSelectElement>("[data-filter-kind]")!;
  const designSel = body.querySelector<HTMLSelectElement>("[data-filter-design]")!;
  const bandEnd = body.querySelector<HTMLInputElement>("[data-filter-cut2]")!;
  const bandSeparator = body.querySelector<HTMLElement>("[data-filter-band-separator]")!;
  const cutoffLabel = body.querySelector<HTMLLabelElement>("[data-filter-cutoff-label]")!;
  const fieldGroup = body.querySelector(".pydaq-section")!;
  const rpRow = body.querySelector<HTMLElement>("[data-rp-row]")!;
  const rsRow = body.querySelector<HTMLElement>("[data-rs-row]")!;
  const ripple = body.querySelector<HTMLInputElement>("[data-filter-rp]")!;
  const attenuation = body.querySelector<HTMLInputElement>("[data-filter-rs]")!;

  const syncDesignOptions = () => {
    const opts = kindSel.value === "iir" ? IIR_DESIGNS : FIR_DESIGNS;
    const prev = designSel.value || f.design;
    designSel.innerHTML = opts.map((d) => `<option value="${d}" ${prev === d ? "selected" : ""}>${d}</option>`).join("");
    if (!opts.includes(prev)) designSel.value = opts[0];
    syncRippleVisibility();
  };

  const syncRippleVisibility = () => {
    const isBand = isBandFilter(modeSel.value as FilterMode);
    const isIir = kindSel.value === "iir";
    body.toggleAttribute("data-filter-band", isBand);
    bandEnd.hidden = bandSeparator.hidden = !isBand;
    cutoffLabel.textContent = isIir ? "Cutoff" : "Cutoff (Hz)";
    if (body.dataset.filterLayout !== kindSel.value) {
      body.dataset.filterLayout = kindSel.value;
      const order = isIir ? ["order", "design", "rp", "rs", "mode", "cutoff"] :
        ["design", "order", "mode", "cutoff", "rp", "rs"];
      for (const field of order) {
        fieldGroup.append(fieldGroup.querySelector(`[data-filter-line="${field}"]`)!);
      }
    }
    const d = designSel.value;
    rpRow.style.display = rsRow.style.display = isIir ? "grid" : "none";
    ripple.disabled = !isIir || d === "Butterworth" || d === "Chebyshev Type II";
    attenuation.disabled = !isIir || d === "Butterworth" || d === "Chebyshev Type I";
  };

  const order = body.querySelector<HTMLInputElement>("[data-filter-order]")!;
  const lower = body.querySelector<HTMLInputElement>("[data-filter-cut1]")!;
  const upper = body.querySelector<HTMLInputElement>("[data-filter-cut2]")!;
  const readForm = () => ({
    enabled: true,
    kind: kindSel.value as "fir" | "iir",
    design: designSel.value,
    mode: modeSel.value as typeof f.mode,
    order: order.valueAsNumber,
    cutoff1: numericValue(lower),
    cutoff2: numericValue(upper),
    rp: numericValue(ripple),
    rs: numericValue(attenuation),
    plotFreqResp: body.querySelector<HTMLInputElement>('[data-filter-plot="yes"]')!.checked,
  });

  const { dialog } = openPydaqDialog({
    breadcrumb: ["PYDAQ", "Data Acquisition", "Digital filter"],
    body,
    sidebar: `
      <div class="filter-response-caption" data-filter-response-caption role="status"></div>
    `,
    width: "900px",
    sidebarWidth: "350px",
    onClose: () => {
      revision++;
      response.clear();
      onClosed();
    },
    actions: [
      { label: "Cancel", onClick: close => close() },
      {
        label: "Apply filter",
        primary: true,
        attr: "data-filter-apply",
        onClick: (close) => {
          saveDraft();
          committedFilterDrafts.set(ctx.state, drafts);
          ctx.state.filterConfig = readForm();
          close();
        },
      },
    ],
  });
  dialog.style.height = "710px";
  dialog.classList.add("filter-editor");
  let currentKind = f.kind;
  let currentMode = f.mode;
  const saveDraft = () => {
    const draft = drafts[currentKind];
    draft.mode = currentMode;
    draft.design = designSel.value;
    draft.order = order.value;
    draft.ripple = ripple.value;
    draft.attenuation = attenuation.value;
    if (isBandFilter(currentMode)) {
      draft.lower = lower.value;
      draft.upper = upper.value;
    } else draft.single = lower.value;
  };
  const restoreLimits = () => {
    const draft = drafts[currentKind];
    modeSel.value = currentMode;
    lower.value = isBandFilter(currentMode) ? draft.lower : draft.single;
    upper.value = draft.upper;
  };
  const restoreDraft = () => {
    const draft = drafts[currentKind];
    currentMode = draft.mode;
    order.value = draft.order;
    ripple.value = draft.ripple;
    attenuation.value = draft.attenuation;
    restoreLimits();
    syncDesignOptions();
    designSel.value = draft.design;
    syncRippleVisibility();
  };
  restoreDraft();
  const apply = dialog.querySelector<HTMLButtonElement>("[data-filter-apply]")!;
  const side = dialog.querySelector(".pydaq-dialog-side")!;
  const warning = document.createElement("p");
  warning.setAttribute("role", "alert");
  side.append(warning, response.element);
  const validate = () => {
    const cfg = readForm();
    const band = cfg.mode === "bandpass" || cfg.mode === "bandstop";
    const nyquist = 0.5 / ts;
    order.max = cfg.kind === "fir" ? "8192" : "32";
    let error = "";
    if (!Number.isInteger(cfg.order) || !order.validity.valid) error = `Enter an order from 1 to ${order.max}.`;
    else if (cfg.kind === "fir" && ["highpass", "bandstop"].includes(cfg.mode) && cfg.order % 2)
      error = "Highpass and bandstop FIR filters require an even order.";
    else if (!(cfg.cutoff1 > 0 && cfg.cutoff1 < nyquist && (!band || (cfg.cutoff1 < cfg.cutoff2 && cfg.cutoff2 < nyquist))))
      error = `Enter increasing cutoff frequencies above 0 and below ${nyquist} Hz.`;
    else if ((!ripple.disabled && !(cfg.rp >= 0.1)) || (!attenuation.disabled && !(cfg.rs >= 1)))
      error = "Check passband ripple and stopband attenuation.";
    warning.textContent = error;
    const caption = side.querySelector<HTMLElement>("[data-filter-response-caption]")!;
    caption.textContent = error ? "" : "FILTER RESPONSE";
    apply.disabled = Boolean(error);
    const ticket = ++revision;
    response.clear();
    if (error) return;
    // Coalesce input/change events and discard responses from older drafts.
    requestAnimationFrame(async () => {
      if (ticket !== revision) return;
      try {
        const data = await ctx.runtime.engineCall("preview_filter", {
          ...cfg, ts, cutoff: band ? [cfg.cutoff1, cfg.cutoff2] : [cfg.cutoff1],
        });
        if (ticket === revision) {
          caption.textContent = `FILTER RESPONSE\n\n${cfg.kind.toUpperCase()}   /   ${cfg.kind === "fir" ? data.taps + " taps" : cfg.design}\n\nNyquist frequency   ${nyquist} Hz`;
          response.show(data);
        }
      } catch (err) {
        if (ticket === revision) warning.textContent = err instanceof Error ? err.message : String(err);
      }
    });
  };
  kindSel.addEventListener("change", () => {
    saveDraft();
    currentKind = kindSel.value as FilterKind;
    restoreDraft();
    validate();
  });
  modeSel.addEventListener("change", () => {
    const nextMode = modeSel.value as FilterMode;
    saveDraft();
    currentMode = nextMode;
    restoreLimits();
    syncRippleVisibility();
    validate();
  });
  designSel.addEventListener("change", () => {
    syncRippleVisibility();
    validate();
  });
  body.addEventListener("input", event => {
    if (event.target !== kindSel && event.target !== modeSel && event.target !== designSel) validate();
  });
  validate();
}

/* ============================================================================
   1. DATA ACQUISITION (1:1 match to arduino_data_acquisition.png & nidaq)
   ============================================================================ */
// Only the visible prefix belongs to a stopped session. Keep filter coefficients intact.
type RecordingDelivery = Promise<ArchiveDelivery | "save-failed"> | undefined;

function finishRecording(ctx: ViewContext, files: Record<string, string>, shown: number, stopped: boolean, autosave?:string): RecordingDelivery {
  if (stopped) {
    for (const name of ["time.dat", "input.dat", "output.dat", "data.dat", "data_filtered.dat"]) {
      if (files[name]) files[name] = files[name].split("\n", shown).join("\n") + "\n";
    }
    if (files["timing.json"]) {
      const timing = JSON.parse(files["timing.json"]);
      files["timing.json"] = JSON.stringify({...timing, samples: shown, complete: false}, null, 2);
    }
  }
  ctx.state.artifacts = files;
  if (autosave && shown > 0) {
    return downloadZip(autosave, files).catch(() => {
      ctx.setFooterStatus("Could not save the recording archive.", "alert");
      return "save-failed" as const;
    });
  }
}

function acquisitionNotice(shown:number, total:number, stopped:boolean, paired=false, saving?:RecordingDelivery) {
  const publish = (delivery?: ArchiveDelivery | "save-failed") => {
    const saveError = delivery === "folder-failed" || delivery === "save-failed";
    const heading = stopped ? "Session cancelled" : saveError ? "Session complete with save errors" : "Session complete";
    const deliveryMessage = delivery === "folder-failed"
      ? "Could not write the selected folder. A ZIP download was requested instead."
      : delivery === "save-failed" ? "Could not save the recording archive." : "";
    sessionNotice(heading, [
      `${shown}/${total} ${paired?"paired ":""}samples per channel`,
      shown ? "Data in browser memory · Available for download" : "No samples were collected.",
      deliveryMessage,
      "Timing: simulated sample clock",
    ], stopped || saveError ? "warning" : "information");
  };
  if (saving) void saving.then(publish);
  else publish();
}

let acquisitionPlant = "";
let stepPlant = "";
const standardPlotHeight=()=>Math.max(180,Math.min(440,Math.round(window.innerHeight*.9)-125));
const gdState = { ts: 0.05, dur: 6.0, device: "", channels: [] as string[] };
type AdcFloors = Record<AppState["adcProfile"], number[]>;
const adcFloorRequests = new WeakMap<ViewContext["runtime"], Promise<AdcFloors>>();

function acquisitionAdcFloors(runtime: ViewContext["runtime"]): Promise<AdcFloors> {
  const cached = adcFloorRequests.get(runtime);
  if (cached) return cached;
  const request = runtime.engineCall<AdcFloors>("acquisition_adc_limits").catch(error => {
    adcFloorRequests.delete(runtime);
    throw error;
  });
  adcFloorRequests.set(runtime, request);
  return request;
}

function niAcquisitionPins(dev: string, terminal: "Diff" | "RSE" | "NRSE"): string[] {
  // Differential inputs use pairs; the USB-6008 has no NRSE reference terminal.
  const count = dev === "Dev2" ? (terminal === "Diff" ? 8 : 16) : ({ Diff: 4, RSE: 8, NRSE: 0 })[terminal];
  return Array.from({length: count}, (_, i) => `${dev}/ai${i}`);
}

export function renderGetDataView(pane: HTMLElement, ctx: ViewContext): void {
  const meta = PLANT_METADATA[ctx.state.plantId];
  const isArd = ctx.state.boardFamily === "arduino";
  const dev = deviceShortCode(ctx.state.boardFamily, ctx.state.device);
  const terminal = ctx.state.terminal;
  const chOptions = isArd ? arduinoPins(ctx.state.device).analog : niAcquisitionPins(dev, terminal);
  const changedDevice = gdState.device !== ctx.state.device;
  const removed = changedDevice ? [] : gdState.channels.filter(c => !chOptions.includes(c));
  gdState.channels = changedDevice ? chOptions.slice(0, 1) : gdState.channels.filter(c => chOptions.includes(c));
  gdState.device = ctx.state.device;
  if (acquisitionPlant !== meta.id) {
    acquisitionPlant = meta.id;
    gdState.ts = meta.defaultTs;
    gdState.dur = meta.id === "rc_two_stage" ? 10 : meta.recommendedDuration;
  }

  const flt = ctx.state.filterConfig;

  pane.innerHTML = `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Analog inputs</h3>
      <div class="pydaq-grid-2">
        <div class="pydaq-field">
          <label id="gd-ch-label">Channels</label>
          <details class="generation-channels" data-gd-channels>
            <summary aria-labelledby="gd-ch-label gd-ch-summary"><span id="gd-ch-summary"></span></summary>
            <div role="group" aria-label="Available input channels">
              ${chOptions.map(c => `<label><input type="checkbox" value="${c}" ${gdState.channels.includes(c) ? "checked" : ""}>${c}</label>`).join("")}
            </div>
          </details>
        </div>
        ${
          isArd
            ? `<div class="pydaq-field">
                <label for="gd-adc">ADC profile · PYDAQ4</label>
                <select id="gd-adc" class="pydaq-select" data-gd-adc>
                  <option value="precision" ${ctx.state.adcProfile === "precision" ? "selected" : ""}>Maximum precision</option>
                  <option value="performance" ${ctx.state.adcProfile === "performance" ? "selected" : ""}>Maximum performance</option>
                </select>
              </div>`
            : `<div class="pydaq-field">
                <label for="gd-term">Terminal configuration</label>
                <select id="gd-term" class="pydaq-select" data-gd-term>
                  <option value="Diff" ${ctx.state.terminal === "Diff" ? "selected" : ""}>Diff</option>
                  <option value="RSE" ${ctx.state.terminal === "RSE" ? "selected" : ""}>RSE</option>
                  <option value="NRSE" ${ctx.state.terminal === "NRSE" ? "selected" : ""}>NRSE</option>
                </select>
              </div>`
        }
      </div>
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Sampling</h3>
      <div class="pydaq-grid-2">
        <div class="pydaq-field">
          <label for="gd-ts">Sample period (s)</label>
          <input id="gd-ts" class="pydaq-input" data-gd-ts type="text" inputmode="decimal" required step="0.001" min="0.000001" data-relative-step-digits="6" value="${gdState.ts}" />
        </div>
        <div class="pydaq-field">
          <label for="gd-dur">Session duration (s)</label>
          <input id="gd-dur" class="pydaq-input" data-gd-dur type="text" inputmode="decimal" required step="0.2" min="0.2" value="${gdState.dur}" />
        </div>
      </div>
      <div class="pydaq-row">
        <span class="pydaq-label">Digital filter</span>
        <div class="pydaq-radio-group">
          <label class="pydaq-radio"><input type="radio" name="gd-flt" value="off" data-gd-filter-off ${!flt.enabled ? "checked" : ""} /> Off</label>
          <label class="pydaq-radio"><input type="radio" name="gd-flt" value="on" data-open-filter-dialog ${flt.enabled ? "checked" : ""} /> Configure…</label>
        </div>
      </div>
    </div>

    ${renderOutputSectionHtml(ctx.state, { idPrefix: "gd" })}
    <div data-gd-output></div>
  `;

  const tsInput = pane.querySelector<HTMLInputElement>("[data-gd-ts]")!;
  const durInput = pane.querySelector<HTMLInputElement>("[data-gd-dur]")!;
  const chMenu = pane.querySelector<HTMLDetailsElement>("[data-gd-channels]")!;
  bindChannelPicker(chMenu);
  chMenu.title = removed.length ? `Removed: ${removed.join(", ")} do not accept ${terminal}.` : "";

  const requiredTime = (field: HTMLInputElement) => {
    const value = numericValue(field);
    // Compute from the current text, not from the preceding asynchronous ADC verdict.
    return Number.isFinite(value) && value >= Number(field.min) ? value : undefined;
  };
  let adcFloors: AdcFloors | undefined;
  let adcRequested = false;
  let adcUnavailable = false;
  const syncSummary = () => {
    const ts = requiredTime(tsInput), duration = requiredTime(durInput);
    const selectedCount = gdState.channels.length;
    let checkingRate = false;
    let rateError = "";
    // All released profiles allow a millisecond for up to six channels.
    // Query the exact firmware limits only for the faster settings.
    if (isArd && ts !== undefined && ts < 0.001 && selectedCount >= 1 && selectedCount <= 6) {
      const profile = ctx.state.adcProfile;
      const minimumUs = adcFloors?.[profile][selectedCount - 1];
      if (minimumUs !== undefined) {
        if (ts * 1e6 < minimumUs) rateError = `Choose at least ${minimumUs} µs for the ${profile} profile.`;
      } else if (adcUnavailable) {
        rateError = "Could not check the Arduino ADC limits. Reopen Data Acquisition and try again.";
      } else {
        checkingRate = true;
        if (!adcRequested) {
          adcRequested = true;
          void acquisitionAdcFloors(ctx.runtime).then(floors => { adcFloors = floors; }).catch(() => {
            adcUnavailable = true;
          }).finally(() => {
            if (tsInput.isConnected) syncSummary();
          });
        }
      }
    }
    const checkingNotice = checkingRate ? "Checking the Arduino ADC sample limit…" : "";
    tsInput.setCustomValidity(ts === undefined ? `Enter a sample period of at least ${tsInput.min} s.`
      : rateError || checkingNotice);
    tsInput.setAttribute("aria-invalid", String(ts === undefined || Boolean(rateError)));
    durInput.setAttribute("aria-invalid", String(duration === undefined));
    if (ts !== undefined) gdState.ts = ts;
    if (duration !== undefined) gdState.dur = duration;
    const selected = gdState.channels.join(", ");
    chMenu.querySelector("#gd-ch-summary")!.textContent = selected || (chOptions.length ? "Select channels" : "No channels available");
    const timingError = ts === undefined ? `Enter a sample period of at least ${tsInput.min} s.`
      : duration === undefined ? `Enter a session duration of at least ${durInput.min} s.` : "";
    const error = !selected ? "Select an available analog input."
      : isArd && selectedCount > 6 ? "Arduino reads at most 6 analog inputs at once." : timingError || rateError;
    ctx.setCtaState("Start acquisition", Boolean(error) || checkingRate, error || checkingNotice);
    if (error && (error === timingError || error === rateError)) ctx.setFooterStatus(error, "alert");
    const fLabel = ctx.state.filterConfig.enabled
      ? `${ctx.state.filterConfig.kind.toUpperCase()} ${ctx.state.filterConfig.mode} ${ctx.state.filterConfig.cutoff1} Hz`
      : "Off";
    ctx.setSummary(
      [
        { label: "Inputs", value: selected },
        { label: "Requested rate", value: ts === undefined ? "—" : formatRate(ts) },
        { label: "Sample spacing", value: ts === undefined ? "—" : formatSpacing(ts) },
        { label: "Duration", value: duration === undefined ? "—" : `${duration} s` },
        { label: "Filter", value: fLabel },
        { label: "Save to", value: ctx.state.saveData ? recordingDestination(ctx.state.savePath) : "Off" },
      ],
      ts !== undefined ? ts * 1000 : undefined,
    );
    return !error && !checkingRate;
  };
  syncSummary();

  tsInput.addEventListener("input", syncSummary);
  durInput.addEventListener("input", syncSummary);
  chMenu.addEventListener("change", () => {
    const boxes = [...chMenu.querySelectorAll<HTMLInputElement>("input")];
    if (!boxes.some(box => box.checked) && boxes[0]) boxes[0].checked = true;
    gdState.channels = boxes.filter(box => box.checked).map(box => box.value);
    chMenu.title = "";
    syncSummary();
  });
  bindOutputSectionEvents(pane, ctx, syncSummary);

  pane.querySelector("[data-gd-adc]")?.addEventListener("change", (e) => {
    ctx.state.adcProfile = (e.target as HTMLSelectElement).value as "precision" | "performance";
    ctx.rerender();
  });
  pane.querySelector("[data-gd-term]")?.addEventListener("change", (e) => {
    ctx.state.terminal = (e.target as HTMLSelectElement).value as "Diff" | "RSE" | "NRSE";
    ctx.rerender();
  });
  pane.querySelector("[data-gd-filter-off]")!.addEventListener("change", () => {
    ctx.state.filterConfig.enabled = false;
    syncSummary();
  });
  pane.querySelector("[data-open-filter-dialog]")!.addEventListener("click", () => {
    openFilterDialog(ctx, gdState.ts, () => {
      const selected = ctx.state.filterConfig.enabled ? "[data-open-filter-dialog]" : "[data-gd-filter-off]";
      pane.querySelector<HTMLInputElement>(selected)!.checked = true;
      syncSummary();
    });
  });

  ctx.setFooterAction(async () => {
    if (!syncSummary()) return;
    const channels = gdState.channels.map(s => s.replace(/^Dev\d+\//, ""));
    const f = ctx.state.filterConfig;
    const filter = f.enabled
      ? {
          kind: f.kind,
          design: f.design,
          mode: f.mode,
          order: f.order,
          cutoff: f.mode === "bandpass" || f.mode === "bandstop" ? [f.cutoff1, f.cutoff2] : [f.cutoff1],
          rp: f.rp,
          rs: f.rs,
        }
      : null;

    const showFrequencyResponse = (spectra: AcquisitionSpectra | null | undefined) => {
      if (!pane.isConnected || !filter || !f.plotFreqResp || !spectra) return;
      const panels = acquisitionSpectraPlot(spectra);
      openPydaqDialog({
        breadcrumb: ["PYDAQ", "Data Acquisition", "Frequency Response"],
        width: "900px", height: "840px",
        body: panels.element,
        onClose: () => panels.destroy(),
      });
    };
    const runDuration = gdState.dur;
    const autosave=ctx.state.saveData?"data_acquisition":undefined;
    ctx.setFooterStatus("Running Data Acquisition…");
    const outHost = pane.querySelector<HTMLElement>("[data-gd-output]")!;
    outHost.replaceChildren();
    try {
      const cfg={ts:gdState.ts,session_duration:runDuration,channels,u_bias:ctx.state.benchBiasV,filter};
      const streaming=Boolean(ctx.runtime.layer)&&ctx.state.plotMode==="realtime";
      let res;
      if(streaming) {
        const traces=()=>Object.fromEntries(channels.map(ch=>[ch,[] as number[]]));
        res={time:[] as number[],channels:traces(),time_channels:traces(),channels_filtered:traces(),artifacts:{}};
      } else if(ctx.runtime.layer && ctx.state.plotMode!=="realtime") {
        const collected=await deferredAdc(pane,ctx,cfg);
        if(!pane.isConnected)return;
        if(collected.stopped) {
          const shown = collected.result?.time.length ?? 0;
          const saving = collected.result && finishRecording(ctx, collected.result.artifacts, shown, true, autosave);
          acquisitionNotice(shown, collected.total, true, false, saving ?? undefined);
          ctx.setFooterStatus(`Data Acquisition stopped (${collected.result?.time.length??0} samples).`);
          return;
        }
        res=collected.result;
      } else {
        res=await ctx.runtime.engineCall("run_get_data",cfg);
        if(!await waitForAcquisition(pane,ctx,"Data Acquisition",res.time,runDuration))return;
      }
      const first = channels[0];
      const raw: number[] = res.channels[first];
      const stats = (count: number) => {
        const start = Math.floor(count * 0.5);
        const rawStd = stdDev(res.channels[first].slice(start, count));
        const summary = `Samples: ${count} | Raw std: ${rawStd.toFixed(4)} V`;
        if (!f.enabled) return summary;
        const fltStd = stdDev(res.channels_filtered[first].slice(start, count));
        return summary + ` | Filtered std: ${fltStd.toFixed(4)} V${fltStd < rawStd ? " (Ripple std reduced)" : ""}`;
      };
      if (ctx.state.plotMode === "off") {
        const saving = finishRecording(ctx,res.artifacts,res.time.length,false,autosave);
        outHost.innerHTML = `
          <div class="pydaq-section" style="margin-top:12px">
            <div data-gd-stats style="margin-bottom:8px;font-family:var(--font-mono);font-size:12.5px">${escapeHtml(stats(raw.length))}</div>
            <div class="pydaq-row-inline">
              <button type="button" class="pydaq-btn" data-gd-inline-zip>Export ZIP (.dat)</button>
            </div>
          </div>
        `;
        outHost.querySelector("[data-gd-inline-zip]")!.addEventListener("click", () => void downloadZip("data_acquisition", res.artifacts));
        acquisitionNotice(raw.length,raw.length,false,false,saving);
        ctx.setFooterStatus(`Acquisition finished (${raw.length} samples, plot Off).`);
        if (raw.length >= 2) showFrequencyResponse(res.freq_response);
        return;
      }

      const isRt = ctx.state.plotMode === "realtime";
      const dlgBody = document.createElement("div");
      const dlgPlots: PydaqPlotCanvas[] = [];
      dlgBody.innerHTML = `
        <div data-gd-stats style="margin-bottom:4px;font-family:var(--font-mono);font-size:12.5px">${escapeHtml(stats(isRt ? Math.min(2,raw.length) : raw.length))}</div>
        <div data-gd-stream-msg style="margin-bottom:8px;font-size:12px;color:var(--ink-muted)">${isRt ? "Streaming live samples…" : "Complete session plotted."}</div>
        <div data-gd-plot></div>
      `;
      const colors = ["#005452", "#214788", "#562E85", "#811C39"];
      const fullSeries: PlotSeries[] = [];
      channels.forEach((ch, idx) => {
        fullSeries.push({ label: `Original Data - (${ch})`, data: res.channels[ch], clock: idx ? res.time_channels[ch] : undefined, color: colors[idx % colors.length] });
        if (f.enabled) fullSeries.push({ label: `Filtered Data - (${ch})`, data: res.channels_filtered[ch], clock: idx ? res.time_channels[ch] : undefined, color: "#973909", dash: idx > 0 ? [4, 3] : undefined });
      });

      const p = new PydaqPlotCanvas({
        title: `PYDAQ - ${isRt ? "" : "Final "}Data Acquisition: ${isArd ? "Arduino, Port: " : ""}${dev}`,
        live:true,desktopAxes:true,releaseGrid:true,acquisitionEnvelope:true,
        xLabel: "Time (s)",
        yLabel: "Voltage (V)",
        x: isRt ? [] : res.time,
        series: fullSeries.map((s) => ({ ...s, data: isRt ? [] : s.data })),
        height: standardPlotHeight(),
      });
      dlgPlots.push(p);
      dlgBody.querySelector("[data-gd-plot]")!.appendChild(p.element);

      let streamHandle: StreamHandle | null = null;
      const msgEl = dlgBody.querySelector<HTMLElement>("[data-gd-stream-msg]")!;
      let completedSpectra: AcquisitionSpectra | null | undefined;
      const { dialog } = openPydaqDialog({
        breadcrumb: ["PYDAQ", "Data Acquisition", isRt ? "Real-time plot" : "Plot"],
        body: dlgBody,
        width: "960px", height: "560px",
        onClose: () => {
          streamHandle?.stop();
          dlgPlots.forEach((pl) => pl.destroy());
          showFrequencyResponse(completedSpectra);
        },
        actions: [
          ...(isRt ? [{ label: "Stop", attr: "data-stream-stop", onClick: () => streamHandle?.stop() }] : []),
          { label: "Plant Reference", attr: "data-gd-reference", onClick: () => openPlantReference(ctx.state) },
          { label: "Save time.dat", attr: "data-recording-save", disabled: isRt, onClick: () => downloadText("time.dat", res.artifacts["time.dat"] || "") },
          { label: "Save data.dat", attr: "data-recording-save", disabled: isRt, onClick: () => downloadText("data.dat", res.artifacts["data.dat"] || "") },
          { label: "Export ZIP", attr: "data-recording-save", disabled: isRt, onClick: () => void downloadZip("data_acquisition", res.artifacts) },
          { label: "Close", primary: true, onClick: (c) => c() },
        ],
      });
      dialog.classList.add("release-standard-plot");
    installPlotWindowActions(dialog);
      const stopBtn = dialog.querySelector<HTMLButtonElement>("[data-stream-stop]");
      const completed = (stopped:boolean, shown:number, total:number) => {
          if (stopBtn) stopBtn.disabled = true;
          const saving = shown ? finishRecording(ctx, res.artifacts, shown, stopped, autosave) : undefined;
          acquisitionNotice(shown,total,stopped,false,saving);
          dialog.querySelectorAll<HTMLButtonElement>("[data-recording-save]").forEach(button => button.disabled = !shown);
          dlgBody.querySelector("[data-gd-stats]")!.textContent = stats(shown);
          ctx.setFooterStatus(`Acquisition ${stopped ? "stopped" : "finished"} (${shown} samples).`);
          if (!stopped && shown >= 2) completedSpectra = res.freq_response;
          if (isRt) msgEl.textContent = stopped ? `Stopped at sample ${shown} / ${total}.` : `Acquisition complete (${res.time.length} samples).`;
      };
      if(streaming) {
        const controller=new AbortController();
        let total=0, running=true;
        const requestStop=()=>{
          if(!running || controller.signal.aborted)return;
          if(stopBtn)stopBtn.disabled=true;
          msgEl.textContent="Stopping acquisition…";
          controller.abort();
        };
        streamHandle={stop:requestStop,destroy:requestStop,isRunning:()=>running};
        try {
          const run=await clockAcquisition(ctx,cfg,controller.signal,header=>{total=header.total;},frame=>{
            res.time.push(...frame.time);
            for(const ch of channels) {
              res.channels[ch].push(...frame.channels[ch]);
              res.channels_filtered[ch].push(...frame.channels_filtered[ch]);
              res.time_channels[ch].push(...frame.time_channels[ch]);
            }
            p.setSeriesData(res.time,fullSeries.map(s=>s.data));
            msgEl.textContent=`Streaming sample ${frame.acquired} / ${total} (${frame.time.at(-1)!.toFixed(2)} s)`;
          });
          // A scan already submitted when Stop was pressed is part of the confirmed physical prefix.
          if(run.result) {
            for(const ch of channels) {
              res.channels[ch]=run.result.channels[ch];res.channels_filtered[ch]=run.result.channels_filtered[ch];
              res.time_channels[ch]=run.result.time_channels[ch];
            }
            res.artifacts=run.result.artifacts;res.freq_response=run.result.freq_response;res.time=run.result.time;
            if(dialog.isConnected) {
              const finalSeries=channels.flatMap(ch=>f.enabled?[res.channels[ch],res.channels_filtered[ch]]:[res.channels[ch]]);
              const clocks = channels.flatMap((ch,i)=>{
                const clock = i ? res.time_channels[ch] : undefined;
                return f.enabled ? [clock,clock] : [clock];
              });
              p.setSeriesData(res.time, finalSeries, undefined, undefined, clocks);
            }
          }
          completed(run.stopped,run.result?.time.length??0,run.total);
        } finally {running=false;}
        return;
      }
      streamHandle = startPlotStream({
        targets: [{ plot: p, x: res.time, ys: fullSeries.map((s) => s.data) }],
        totalSamples: res.time.length,
        realtime: isRt, duration: runDuration,
        onProgress: (shown, total) => {
          if (res.states?.[shown-1]) showStates(ctx.state, res.states[shown - 1]);
          if (isRt) msgEl.textContent = `Streaming sample ${shown} / ${total} (${(res.time[Math.min(shown - 1, res.time.length - 1)] || 0).toFixed(2)} s)`;
        },
        onFinish: (stopped,shown)=>completed(stopped,shown,res.time.length),
      });
    } catch (err) {
      outHost.innerHTML = `<div class="pydaq-notice-warn">${escapeHtml(err instanceof Error ? err.message : String(err))}</div>`;
      ctx.setFooterStatus(String(err), "alert");
      if (ctx.state.boardFault) document.querySelector<HTMLElement>("[data-hw-fault]")?.focus();
    }
  });
}

/* ============================================================================
   2. SIGNAL GENERATION (1:1 match to arduino_signal_generation.png)
   ============================================================================ */
function previewSine(n: number, ts: number, duration: number): number[] {
  const frequency = Number((1 / Math.max(duration / 3, 4 * ts)).toFixed(6));
  return Array.from({length:n},(_,i)=>2.5 + 2 * Math.sin(2 * Math.PI * i * ts * frequency));
}

async function parseSignalFile(text: string, runtime: ViewContext["runtime"]): Promise<number[][]> {
  const content = text.replace(/^\uFEFF/, "");
  const lines = content.split(/\r\n?|\n/).map(line => line.split("#", 1)[0].trim()).filter(Boolean);
  if (!lines.length) throw new Error("Signal file is empty.");
  // Delimited data is a web extension; native whitespace uses the shared
  // release reader, which distinguishes a sample vector from channel rows.
  const delimiter = lines[0].includes(",") ? "," : lines[0].includes(";") ? ";" : null;
  const problem = "Select at least two finite numeric rows with the same number of columns.";
  let rows: number[][];
  if (delimiter) {
    const decimal = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
    rows = lines.map(line => line.split(delimiter).map(value =>
      decimal.test(value.trim()) ? Number(value.trim()) : NaN));
  } else {
    try {
      rows = await runtime.call<number[][]>("parse_signal_file", {text:content});
    } catch {
      throw new Error(problem);
    }
  }
  if (rows.length < 2 || !rows.every(row => row.length === rows[0].length && row.every(Number.isFinite))) {
    throw new Error(problem);
  }
  return rows;
}

type SignalOutputResult = {
  time: number[];
  states: number[][];
  applied_channels: Record<string, number[]>;
  artifacts: Record<string, string>;
  timing_artifacts?: Record<string, string> | null;
};

function downloadSignalReplay(result: SignalOutputResult): Promise<ArchiveDelivery> {
  // Keep the runtime trace unchanged. The released reader accepts whitespace
  // waveform tables and saved timestamps should retain release precision.
  const files = {...result.artifacts};
  if (files["input.dat"]) files["input.dat"] = files["input.dat"].replaceAll(",", " ");
  if (files["time.dat"] && result.timing_artifacts) files["time.dat"] = result.timing_artifacts["time.dat"];
  return downloadZip("signal_generation_replay", files);
}

const sdState = { plant: "", duration: 3, settings: new Map<string, SourceParams>(), ts: 0.05, channels: ["D2"], preset: "file", saveTime: true, fileName: "", fileProblem: "", customWave: null as number[][] | null,
  loadingFile: false, fileRevision: 0,
  ranges: new Map<string, { min: string; max: string }>(),
};

export function renderSendDataView(pane: HTMLElement, ctx: ViewContext): void {
  if (sdState.plant !== ctx.state.plantId) {
    sdState.plant = ctx.state.plantId;
    sdState.ts = PLANT_METADATA[ctx.state.plantId].defaultTs;
  }
  const isArd = ctx.state.boardFamily === "arduino";
  const dev = deviceShortCode(ctx.state.boardFamily, ctx.state.device);
  const physicalRange: [number, number] = isArd || ctx.state.device.includes("6008") ? [0, 5] : [-10, 10];
  const range = sdState.ranges.get(dev) ?? { min: "0", max: "5" };
  const arduino = isArd ? arduinoPins(ctx.state.device) : undefined;
  const outOpts = arduino?.digital ?? NIDAQ_AO_INDICES.map((p) => `${dev}/${p}`);
  sdState.channels = sdState.channels.filter(c => outOpts.includes(c));
  if (!sdState.channels.length) sdState.channels = [outOpts[0]];

  let previewPlot: PydaqPlotCanvas | null = null;
  const pm = ctx.state.plotMode;

  pane.innerHTML = `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Signal routing</h3>
      <div class="pydaq-grid-2">
        <div class="pydaq-field">
          <label id="sd-ch-label">Output channels</label>
          <details class="generation-channels" data-sd-picker>
            <summary data-sd-ch-summary aria-labelledby="sd-ch-label sd-summary-text"><span id="sd-summary-text"></span></summary>
            <div role="group" aria-label="Available output channels">
              ${outOpts.map(c=>`<label><input type="checkbox" data-sd-channel value="${escapeHtml(c)}" ${sdState.channels.includes(c)?"checked":""}>${escapeHtml(c)}</label>`).join("")}
            </div>
          </details>
        </div>
      <div class="pydaq-field">
        <label for="sd-preset">Signal source</label>
        <select id="sd-preset" class="pydaq-select" data-sd-preset>
          ${Object.entries(sources).map(([value, label]) =>
            `<option value="${value}">${label}</option>`).join("")}
        </select>
      </div>
      ${isArd ? "" : `
        <div class="pydaq-field">
          <label for="sd-min">Minimum voltage (V)</label>
          <input id="sd-min" class="pydaq-input" type="text" inputmode="decimal" data-sd-min
                 min="${physicalRange[0]}" max="${physicalRange[1]}" step="0.01" value="${escapeHtml(range.min)}">
        </div>
        <div class="pydaq-field">
          <label for="sd-max">Maximum voltage (V)</label>
          <input id="sd-max" class="pydaq-input" type="text" inputmode="decimal" data-sd-max
                 min="${physicalRange[0]}" max="${physicalRange[1]}" step="0.01" value="${escapeHtml(range.max)}">
        </div>`}
      </div>
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Sampling</h3>
      <div class="pydaq-grid-2">
        <div class="pydaq-field">
          <label for="sd-ts">Sample period (s)</label>
          <input id="sd-ts" class="pydaq-input" data-sd-ts type="text" inputmode="decimal" step="0.0005" min="0.0005" value="${sdState.ts}" />
        </div>
        <div class="pydaq-field" data-sd-duration-field hidden>
          <label for="sd-duration">Session duration (s)</label>
          <input id="sd-duration" type="text" inputmode="decimal" class="pydaq-input"
                 min="0.001" step="any" data-sd-duration value="${sdState.duration}">
        </div>
      </div>
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title" data-sd-source-heading>Signal file</h3>
      <div class="pydaq-row">
        <span class="pydaq-label">Plot data</span>
        <div class="pydaq-segment-group" role="group" aria-label="Plot data">
          <button type="button" class="pydaq-segment-btn" data-plot-mode="realtime" aria-pressed="${pm === "realtime"}">Real time</button>
          <button type="button" class="pydaq-segment-btn" data-plot-mode="end" aria-pressed="${pm === "end"}">At the end</button>
          <button type="button" class="pydaq-segment-btn" data-plot-mode="off" aria-pressed="${pm === "off"}">Off</button>
        </div>
      </div>
      <div class="pydaq-row" data-sd-time-row>
        <span></span>
        <label class="pydaq-check"><input type="checkbox" data-sd-savetime ${sdState.saveTime ? "checked" : ""} /> Save time.dat</label>
      </div>
      <div class="pydaq-row" data-sd-generator-settings>
        <span data-sd-source-description></span>
        <button class="pydaq-btn" type="button" data-sd-configure>Configure source…</button>
      </div>
      <div class="pydaq-path-row" data-sd-file-row>
        <input type="text" class="pydaq-input" data-sd-path readonly value="${escapeHtml(sdState.fileName)}" aria-label="Signal file path" />
        <button type="button" class="pydaq-btn" data-sd-browse>Browse</button>
        <input type="file" data-sd-file accept=".dat,.csv,.txt" hidden>
      </div>
      ${pm === "realtime" ? `<div class="pydaq-notice-warn">Real-time plots can affect timing. Select At the end for faster sampling.</div>` : ""}
      <div data-sd-error role="alert"></div>
      <div data-sd-preview style="margin-top:12px"></div>
    </div>
  `;

  const tsInput = pane.querySelector<HTMLInputElement>("[data-sd-ts]")!;
  const picker=pane.querySelector<HTMLDetailsElement>("[data-sd-picker]")!;
  const channelBoxes=Array.from(picker.querySelectorAll<HTMLInputElement>("[data-sd-channel]"));
  const summary=picker.querySelector<HTMLElement>("summary")!;
  bindChannelPicker(picker);
  const presetSel = pane.querySelector<HTMLSelectElement>("[data-sd-preset]")!;

  presetSel.value = sdState.preset;
  const duration = pane.querySelector<HTMLInputElement>("[data-sd-duration]")!;
  const minimum = pane.querySelector<HTMLInputElement>("[data-sd-min]");
  const maximum = pane.querySelector<HTMLInputElement>("[data-sd-max]");
  const fileInput = pane.querySelector<HTMLInputElement>("[data-sd-file]")!;
  const browseFile = pane.querySelector<HTMLButtonElement>("[data-sd-browse]")!;
  browseFile.onclick = () => fileInput.click();
  const configure = pane.querySelector<HTMLButtonElement>("[data-sd-configure]")!;
  const key = () => `${ctx.state.device}:${sdState.preset}`;
  let currentWave: number[][] = [];
  let revision = 0;
  const syncAll = async () => {
    if (!presetSel.isConnected) return;
    const request = ++revision;
    pane.querySelector("[data-sd-complete]")?.remove();
    sdState.ts = Math.max(0.0005, Number(tsInput.value) || 0.05);
    sdState.channels=channelBoxes.filter(c=>c.checked).map(c=>c.value);
    summary.firstElementChild!.textContent=sdState.channels.join(", ") || "Select channels";
    sdState.preset = presetSel.value;
    sdState.saveTime = pane.querySelector<HTMLInputElement>("[data-sd-savetime]")!.checked;
    sdState.duration = numericValue(duration);
    const { preset, ts } = sdState;
    let bounds = physicalRange;
    let rangeError = "";
    if (minimum && maximum) {
      sdState.ranges.set(dev, { min: minimum.value, max: maximum.value });
      bounds = [numericValue(minimum), numericValue(maximum)];
      if (!bounds.every(Number.isFinite)) rangeError = "Enter minimum and maximum voltage values.";
      else if (bounds[0] >= bounds[1]) rangeError = "Minimum voltage must be lower than maximum voltage.";
      else if (bounds[0] < physicalRange[0] || bounds[1] > physicalRange[1])
        rangeError = `Use a voltage range within ${physicalRange[0]} to ${physicalRange[1]} V for this device.`;
      for (const field of [minimum, maximum]) field.setAttribute("aria-invalid", String(Boolean(rangeError)));
    }
    const edit = (initial: SourceParams) => {
      configure.disabled = false;
      configure.onclick = () => openSourceEditor(ctx, "Signal Generation", preset, ts, sdState.duration,
        initial, params => { sdState.settings.set(key(), params); void syncAll(); }, sdState.channels[0],
        isArd ? undefined : { bounds });
    };
    const file = preset === "file";
    duration.disabled = file;
    pane.querySelector<HTMLElement>("[data-sd-duration-field]")!.hidden = file;
    pane.querySelector<HTMLElement>("[data-sd-source-heading]")!.textContent = file ? "Signal file" : "Signal parameters";
    pane.querySelector<HTMLElement>("[data-sd-source-description]")!.textContent = sources[preset] ?? preset;
    pane.querySelector<HTMLElement>("[data-sd-generator-settings]")!.hidden=file;
    pane.querySelector<HTMLElement>("[data-sd-file-row]")!.hidden=!file;
    configure.disabled = true;
    pane.querySelector<HTMLInputElement>("[data-sd-path]")!.value = file ? sdState.fileName : "";
    currentWave = [];
    let error = "";
    const summaryRows = [
      { label: "Outputs", value: sdState.channels.join(", ") },
      { label: "Requested rate", value: formatRate(sdState.ts) },
      { label: "Sample spacing", value: formatSpacing(sdState.ts) },
      { label: "Clock", value: isArd ? "Firmware G2 or S1 if supported, otherwise host" : "Hardware timed" },
      ...(isArd
        ? [
            {
              label: "Digital output",
              value: sdState.channels.some(c => c.includes("PWM")) ? "8-bit PWM (0–5 V)" : "Digital 0 or 5 V",
            },
          ]
        : []),
      { label: file ? "Signal file" : "Signal source", value: file ? sdState.fileName : sources[preset] ?? preset },
    ];
    ctx.setSummary([...summaryRows], ts * 1000);
    let wave: number[][] = [];
    ctx.setCtaState("Signal Generation", true, "Preparing source…");
    try {
      if (rangeError) throw new Error(rangeError);
      if (file) {
        if (sdState.fileProblem) throw new Error(sdState.fileProblem);
        wave = sdState.customWave ?? [];
      } else if (!ctx.runtime.layer && preset === "sine" && !sdState.settings.has(key())) {
        const count = Math.floor(sdState.duration / ts);
        if (!(count >= 2 && count <= 1000000)) throw new Error("Select 2 to 1,000,000 samples.");
        wave = previewSine(count, ts, sdState.duration).map(v => [v]);
      } else {
        const result = await ctx.runtime.engineCall<SignalPreview>("preview_signal_source",
          { kind: preset, ts, duration: sdState.duration, params: sdState.settings.get(key()),
            ...(!isArd ? { bounds } : {}), output_channel: sdState.channels[0] });
        if (revision !== request || !presetSel.isConnected) return;
        wave = result.u.map(v => [v]);
        edit(result.params);
      }
    } catch (err) {
      if (revision !== request || !presetSel.isConnected) return;
      error = err instanceof Error ? err.message : String(err);
      const previous = sdState.settings.get(key());
      if (previous && !rangeError) edit(previous);
    }
    let low=Infinity, high=-Infinity;
    for(const row of wave)for(const v of row){low=Math.min(low,v);high=Math.max(high,v);}
    if (file && wave.length) {
      const columns = wave[0].length;
      ctx.setSummary([
        ...summaryRows,
        ...(sdState.saveTime ? [{label:"Save to", value:recordingDestination(ctx.state.savePath)}] : []),
        {label:"Signal", value:`${wave.length} samples × ${columns} ${columns === 1 ? "column" : "columns"}`},
        {label:"Duration", value:`${Number((wave.length * ts).toPrecision(6))} s`},
        {label:"Range", value:`${Number(low.toPrecision(3))} to ${Number(high.toPrecision(3))} V`},
      ], ts * 1000);
    }
    if (wave.length && (low < bounds[0] || high > bounds[1])) {
      error=`Signal values from ${low} to ${high} V are outside the ${isArd?"Arduino 0–5 V range":"output range"}.`;
    }
    const matchingColumns = sdState.channels.length > 0 && wave.length > 0 &&
      (wave[0].length === 1 || wave[0].length === sdState.channels.length);
    if (!error && !matchingColumns && (!file || (sdState.fileName && !sdState.loadingFile))) {
      error = "Select outputs matching the number of finite signal columns.";
    }
    if (!error && matchingColumns && arduino) {
      // The released generator allows a digital-only pin only when its
      // assigned samples are 0 or 5 V. One input column feeds every output.
      const digitalOnly = sdState.channels.find((pin, index) =>
        !pin.endsWith(" (PWM)") && wave.some(row => {
          const value = row[row.length === 1 ? 0 : index];
          return value > 0 && value < 5;
        }));
      if (digitalOnly) {
        const board = ctx.state.device.includes("Mega") ? "MEGA2560" : "UNO";
        error = `${digitalOnly} does not support PWM on ${board}. Use only 0 or 5 V on this pin, or select a PWM pin (${arduino.pwm.join(", ")}).`;
      }
    }
    const invalid = !!error || !matchingColumns;
    currentWave = wave;
    pane.querySelector<HTMLElement>("[data-sd-error]")!.textContent = error;
    const pending = file && sdState.loadingFile;
    ctx.setCtaState("Signal Generation", invalid, error ||
      (pending ? "Reading signal file…" : invalid ? "Choose a local signal file." : ""));
    previewPlot?.destroy();
    const host = pane.querySelector<HTMLElement>("[data-sd-preview]")!;
    host.innerHTML = "";
    if (!wave.length) { host.textContent=file && !sdState.fileName ? "Select a signal file." : ""; return; }
    const details=document.createElement("details");
    details.className="signal-thumbnail";
    details.innerHTML='<summary aria-label="Show interactive signal preview" title="Show interactive signal preview">'+
      heldSignalPreview(wave,isArd,file?"Signal file":sources[preset]??preset,low,high)+'</summary>';
    host.append(details);
    details.ontoggle=()=>{
      if(!details.open || details.querySelector(".pydaq-plot-wrap"))return;
      previewPlot = ctx.registerPlot(new PydaqPlotCanvas({
        title:"Signal preview", xLabel:"Time (s)", yLabel:"Voltage (V)",
        x:wave.map((_,i)=>i*sdState.ts), series:wave[0].map((_,i)=>({
          label:sdState.channels[i], data:wave.map(row=>row[i]), stepMode:true,
          color:["#005452","#16325F","#8A5A00","#7A2E5C"][i%4]})), height:155,
      }));
      details.append(previewPlot.element);
    };

  };
  syncAll();

  tsInput.addEventListener("input", syncAll);
  channelBoxes.forEach(c=>c.addEventListener("change",syncAll));
  presetSel.addEventListener("change", syncAll);
  duration.oninput = syncAll;
  if (minimum) minimum.oninput = syncAll;
  if (maximum) maximum.oninput = syncAll;
  pane.querySelector("[data-sd-savetime]")!.addEventListener("change", syncAll);
  bindOutputSectionEvents(pane, ctx, syncAll);
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files?.[0];
    if (!file) return; // Closing the picker is not a new selection.
    const request = ++sdState.fileRevision;
    sdState.fileName = file.name;
    sdState.customWave = null;
    sdState.loadingFile = true;
    sdState.fileProblem = "";
    presetSel.value = "file";
    void syncAll(); // Do not allow the previous file to run while reading the replacement.
    let wave: number[][] | null = null;
    let problem = "";
    try {
      wave = await parseSignalFile(await file.text(), ctx.runtime);
    } catch (error) {
      problem = error instanceof Error ? error.message : "Could not read the chosen signal file.";
    }
    if (request !== sdState.fileRevision) return;
    sdState.customWave = wave;
    sdState.fileProblem = problem;
    sdState.loadingFile = false;
    if (sdState.preset !== "file" || ctx.state.activeOp !== "send") return;
    if (!presetSel.isConnected) {
      // A plot-mode or board change may replace the view while the file is read.
      ctx.rerender();
      return;
    }
    void syncAll();
    if (problem) {
      fileInput.value = "";
      ctx.setFooterStatus(problem, "alert");
      browseFile.focus();
    }
  });

  ctx.setFooterAction(async () => {
    const wave = currentWave;
    const runDuration = sdState.preset === "file" ? wave.length*sdState.ts : sdState.duration;
    pane.querySelector("[data-sd-complete]")?.remove();
    ctx.setFooterStatus("Running Signal Generation…");
    const cfg={ts:sdState.ts,waveform:wave,output_channels:sdState.channels,save_time:sdState.saveTime};
    const saveTiming=async({time, timing_artifacts}: Pick<SignalOutputResult, "time" | "timing_artifacts">)=>{
      if(!cfg.save_time||!time.length)return;
      try {
        const files = timing_artifacts ?? signalTimingFiles(time, cfg.ts, wave.length,
          isArd ? "Arduino" : "NI-DAQ", dev, cfg.output_channels);
        await downloadZip("signal_generation",files);
      } catch(error){ctx.setFooterStatus(String(error),"alert");}
    };
    const header=ctx.runtime.layer?await ctx.runtime.engineCall<OutputHeader>("output_start",{...cfg,kind:"signal"}):undefined;
    const streaming=Boolean(header && ctx.state.plotMode==="realtime");
    let res: SignalOutputResult;
    if(header && !streaming){
      const entry=await deferredOutput(pane,ctx,"Signal Generation",header,runDuration);
      if(!pane.isConnected)return;
      if(entry.stopped){
        if(entry.result)finishRecording(ctx,entry.result.artifacts,entry.result.time.length,true);
        ctx.setFooterStatus(`Signal Generation stopped (${entry.result?.time.length??0} samples).`);
        if(entry.result)await saveTiming(entry.result);
        return;
      }
      res=entry.result;
    } else if(streaming){
      res={time:[],states:[],applied_channels:Object.fromEntries(sdState.channels.map(ch=>[ch,[]])),artifacts:{}};
    } else {
      res=await ctx.runtime.engineCall("run_send_data",cfg);
      if(!await waitForAcquisition(pane,ctx,"Signal Generation",res.time,runDuration))return;
    }
    if (ctx.state.plotMode === "off") {
      ctx.state.artifacts = res.artifacts;
      pane.querySelector("[data-sd-complete]")?.remove();
      const save = document.createElement("button");
      save.className = "pydaq-btn";
      save.dataset.sdComplete = "true";
      save.textContent = `Export ZIP (${res.time.length} samples)`;
      save.onclick = () => void downloadSignalReplay(res);
      pane.querySelector("[data-sd-preview]")!.after(save);
      acquisitionNotice(res.time.length,res.time.length,false);
      ctx.setFooterStatus(`Signal Generation complete (${res.time.length} samples on ${sdState.channels.join(", ")}, plot Off).`);
      await saveTiming(res);
      return;
    }

    const isRt = ctx.state.plotMode === "realtime";
    const isPwm = isArd;
    const fullSeries = sdState.channels.flatMap((name, i) => {
      const data: number[] = res.applied_channels[name];
      const requested = wave.map(row => row[row.length === 1 ? 0 : i]);
      return [
        ...((streaming ? header?.quantized?.[i] : requested.some((v, index) => Math.abs(v - data[index]) > 1e-9))
          ? [{ label: `Requested (${name})`, data: requested, color: "#667487", dash: [5, 4], stepMode:true,initiallyHidden:true }] : []),
        { label: "Sent Data - (" + name.replace(/ \(PWM\)$/,"") + ")", data, stepMode:true,color: ["#005452", "#973909", "#24598D"][i%3] },
      ];
    });

    const dlgBody = document.createElement("div");
    dlgBody.setAttribute("data-sd-result", "true");
    dlgBody.innerHTML = `<div data-sd-stream-msg style="margin-bottom:8px;font-size:12px;color:var(--ink-muted)">${isRt ? "Streaming output waveform…" : "Signal sent."}</div>`;
    const p = new PydaqPlotCanvas({
      title: `PYDAQ - ${isRt ? "" : "Final "}Signal Generation (${isArd ? "Arduino" : dev})`,
      live:true,desktopAxes:true,releaseGrid:true,
      xLabel: "Time (s)",
      yLabel: "Voltage (V)",
      x: isRt ? [] : res.time,
      series: fullSeries.map((s) => ({ ...s, data: isRt ? [] : s.data })),
      showPwmAxis: isPwm,
      height: standardPlotHeight(),
    });
    dlgBody.appendChild(p.element);

    let streamHandle: StreamHandle | null = null;
    const controller=new AbortController();
    const msgEl = dlgBody.querySelector<HTMLElement>("[data-sd-stream-msg]")!;
    const { dialog } = openPydaqDialog({
      breadcrumb: ["PYDAQ", "Signal Generation", isRt ? "Real-time plot" : "Plot"],
      body: dlgBody,
      width: "960px", height: "560px",
      onClose: () => { controller.abort(); streamHandle?.stop(); p.destroy(); },
      actions: [
        ...(isRt ? [{ label: "Stop", attr: "data-stream-stop", onClick: () => {controller.abort();streamHandle?.stop();} }] : []),
        { label: "Export ZIP", attr: "data-recording-save", disabled: isRt, onClick: () => void downloadSignalReplay(res) },
        { label: "Close", primary: true, onClick: (c) => c() },
      ],
    });
    dialog.classList.add("release-standard-plot");
    installPlotWindowActions(dialog);
    const stopBtn = dialog.querySelector<HTMLButtonElement>("[data-stream-stop]");
    if(streaming && header){
      const entry=await driveOutput(ctx,header,runDuration,controller.signal,frame=>{
        res.time.push(...frame.time);
        for(const name of sdState.channels)res.applied_channels[name].push(...frame.applied_channels[name]);
        p.setSeriesData(res.time,fullSeries.map(series=>series.data.slice(0,frame.acquired)));
        msgEl.textContent=`Sending sample ${frame.acquired} / ${header.total} on ${sdState.channels.join(", ")}`;
      });
      if(stopBtn)stopBtn.disabled=true;
      if(!pane.isConnected)return;
      res=entry.result??{time:[],states:[],applied_channels:{},artifacts:{}};
      const shown=res.time.length;
      if(shown)finishRecording(ctx,res.artifacts,shown,entry.stopped);
      if(dialog.isConnected){
        dialog.querySelector<HTMLButtonElement>("[data-recording-save]")!.disabled=!shown;
        msgEl.textContent=entry.stopped?`Stopped at sample ${shown} / ${header.total}.`:`Signal Generation complete (${shown} samples).`;
        acquisitionNotice(shown,header.total,entry.stopped);
        ctx.setFooterStatus(msgEl.textContent);
      }
      await saveTiming(res);
      return;
    }
    streamHandle = startPlotStream({
      targets: [{ plot: p, x: res.time, ys: fullSeries.map((s) => s.data) }],
      totalSamples: res.time.length,
      realtime: isRt, duration: runDuration,
      onProgress: (shown, total) => {
        showStates(ctx.state, res.states[shown - 1]);
        if (isRt) msgEl.textContent = `Sending sample ${shown} / ${total} on ${sdState.channels.join(", ")}`;
      },
      onFinish: (stopped, shown) => {
        if (stopBtn) stopBtn.disabled = true;
        finishRecording(ctx, res.artifacts, shown, stopped);
          acquisitionNotice(shown,res.time.length,stopped);
        dialog.querySelector<HTMLButtonElement>("[data-recording-save]")!.disabled = false;
        msgEl.textContent = stopped ? `Stopped at sample ${shown} / ${res.time.length}.` : `Signal Generation complete (${shown} samples).`;
        ctx.setFooterStatus(msgEl.textContent);
        void saveTiming(shown === res.time.length ? res : {time: res.time.slice(0, shown)});
      },
    });
  });
}

/* ============================================================================
   3. STEP RESPONSE (1:1 match to arduino_step_response.png & nidaq)
   ============================================================================ */
const openLoopSources: Record<string,string> = {step: "Step", ...sources};
type OpenLoopStimulusFile = {name: string; values: number[]};

let srState = {
  inputs: ["A0"],
  outputs: ["D2"],
  device: "",
  stepTime: 2,
  uInit: 0.0,
  uFinal: 5.0,
  ts: 0.05,
  dur: 10,
  estimatePid: false,
  controllerType: "P",
  stimulusKind: "step",
  file: null as OpenLoopStimulusFile | null,
  fileProblem: "",
  fileRevision: 0,
  settings: new Map<string, SourceParams>(),
};

function renderStepPreviewSvg(uInit: number, uFinal: number, stepTime: number, dur: number, isArd: boolean): string {
  if(dur<=0 || stepTime>=dur) return '<p data-step-preview-box>Requested step outside session duration</p>';
  const right=isArd?266:306, x=Math.round(14+(right-14)*stepTime/dur);
  const [from,to]=uInit<uFinal?[72,36]:uInit>uFinal?[36,72]:[54,54];
  const caption=`Requested step: ${uInit} → ${uFinal} V at ${stepTime} s`;
  return `<svg data-step-preview-box class="requested-step" viewBox="0 0 320 90" width="320" height="90" role="img"
    aria-label="${caption}${isArd?" · PWM 0–255":""}"><title>${caption}</title>
    <text x="12" y="20">${caption}</text>
    ${isArd?'<text x="273" y="20">PWM</text><path d="M266 36V72" stroke="#16325F"/><text x="273" y="41">255</text><text x="273" y="77">0</text>':""}
    <polyline points="14,${from} ${x},${from} ${x},${to} ${right},${to}" fill="none" stroke="#005452" stroke-width="3"/></svg>`;
}

export function renderStepResponseView(pane: HTMLElement, ctx: ViewContext): void {
  const isArd = ctx.state.boardFamily === "arduino";
  const dev = deviceShortCode(ctx.state.boardFamily, ctx.state.device);
  const inOpts = isArd ? arduinoPins(ctx.state.device).analog : niAcquisitionPins(dev, ctx.state.terminal);
  const outOpts = isArd ? [...arduinoPins(ctx.state.device).digital] : NIDAQ_AO_INDICES.map((p) => `${dev}/${p}`);
  if (stepPlant !== ctx.state.plantId) {
    stepPlant = ctx.state.plantId;
    srState.ts = PLANT_METADATA[ctx.state.plantId].defaultTs;
    srState.dur = ctx.state.plantId === "rc_two_stage" ? 10 : PLANT_METADATA[ctx.state.plantId].recommendedDuration;
  }
  const changedDevice = srState.device !== ctx.state.device;
  srState.inputs = changedDevice ? inOpts.slice(0, 1) : srState.inputs.filter(ch => inOpts.includes(ch));
  srState.outputs = changedDevice ? outOpts.slice(0, 1) : srState.outputs.filter(ch => outOpts.includes(ch));
  srState.device = ctx.state.device;
  const menu = (key: string, label: string) => `<label id="sr-${key}-label">${label}</label>
    <details class="generation-channels" data-sr-${key}>
      <summary aria-labelledby="sr-${key}-label sr-${key}-text"><span id="sr-${key}-text"></span></summary>
      <div role="group" aria-label="${label}"></div>
    </details>`;

  pane.innerHTML = `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Signal routing</h3>
      <div class="pydaq-grid-2">
        <div class="pydaq-field">
          ${menu("in", "Input channels")}
        </div>
        <div class="pydaq-field">
          ${menu("out", "Output channels")}
        </div>
        <div class="pydaq-field">
          <label for="sr-stimulus">Input signal</label>
          <select id="sr-stimulus" class="pydaq-select" data-sr-stimulus>
            ${Object.entries(openLoopSources).map(([key,label]) => `<option value="${key}" ${srState.stimulusKind === key ? "selected" : ""}>${label}</option>`).join("")}
          </select>
        </div>
        ${
          isArd
            ? `<div class="pydaq-field">
                <label for="sr-adc">ADC profile · PYDAQ4</label>
                <select id="sr-adc" class="pydaq-select" data-sr-adc>
                  <option value="precision" ${ctx.state.adcProfile === "precision" ? "selected" : ""}>Maximum precision</option>
                  <option value="performance" ${ctx.state.adcProfile === "performance" ? "selected" : ""}>Maximum performance</option>
                </select>
              </div>`
            : `<div class="pydaq-field">
                <label for="sr-term">Terminal configuration</label>
                <select id="sr-term" class="pydaq-select" data-sr-term>
                  <option value="Diff" ${ctx.state.terminal === "Diff" ? "selected" : ""}>Diff</option>
                  <option value="RSE" ${ctx.state.terminal === "RSE" ? "selected" : ""}>RSE</option>
                  <option value="NRSE" ${ctx.state.terminal === "NRSE" ? "selected" : ""}>NRSE</option>
                </select>
              </div>`
        }

        ${isArd ? "" : `        <div class="pydaq-field" data-sr-ni-range>
          <label for="sr-uinit">Initial voltage (V)</label>
          <input id="sr-uinit" class="pydaq-input" data-sr-uinit type="text" inputmode="decimal" step="0.2" value="${srState.uInit}" />
        </div>
        <div class="pydaq-field" data-sr-ni-range>
          <label for="sr-ufinal">Final voltage (V)</label>
          <input id="sr-ufinal" class="pydaq-input" data-sr-ufinal type="text" inputmode="decimal" step="0.2" value="${srState.uFinal}" />
        </div>`}
      </div>
    </div>
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Sampling</h3>
      <div class="pydaq-grid-2">
        <div class="pydaq-field">
          <label for="sr-ts">Sample period (s)</label>
          <input id="sr-ts" class="pydaq-input" data-sr-ts type="text" inputmode="decimal" step="0.01" min="0.002" value="${srState.ts}" />
        </div>
        <div class="pydaq-field">
          <label for="sr-dur">Session duration (s)</label>
          <input id="sr-dur" class="pydaq-input" data-sr-dur type="text" inputmode="decimal" step="0.5" min="0.5" value="${srState.dur}" />
        </div>
        <label for="sr-steptime" class="pydaq-label" data-sr-step-only>Step time (s)</label>
        <input id="sr-steptime" class="pydaq-input" data-sr-step-only data-sr-steptime type="text" inputmode="decimal" step="0.1" min="0" value="${srState.stepTime}" />
        <div class="pydaq-field" data-sr-file-row style="display:none">
          <label for="sr-file">Stimulus file</label>
          <input type="file" id="sr-file" data-sr-file accept=".dat,.txt,text/plain" />
          <span data-sr-file-name></span>
        </div>
        <div class="pydaq-field" data-sr-waveform-editor-row style="display:${srState.stimulusKind === "step" ? "none" : "flex"};align-items:end">
          <button type="button" class="pydaq-btn" data-sr-waveform-editor>Configure waveform…</button>
        </div>

      </div>
      <div class="pydaq-row" data-sr-step-only>
        <span class="pydaq-label">Estimate PID parameters</span>
        <div class="pydaq-row-inline step-pid-controls">
          <div class="pydaq-radio-group">
            <label class="pydaq-radio"><input type="radio" name="sr-pid" value="yes" data-sr-pid-yes ${srState.estimatePid ? "checked" : ""} /> Yes</label>
            <label class="pydaq-radio"><input type="radio" name="sr-pid" value="no" data-sr-pid-no ${!srState.estimatePid ? "checked" : ""} /> No</label>
          </div>
          <select class="pydaq-select" data-sr-ctype aria-label="PID controller type" ${srState.estimatePid ? "" : "disabled"}>
            <option value="P" ${srState.controllerType === "P" ? "selected" : ""}>P</option>
            <option value="PI" ${srState.controllerType === "PI" ? "selected" : ""}>PI</option>
            <option value="PID" ${srState.controllerType === "PID" ? "selected" : ""}>PID</option>
          </select>
        </div>
      </div>
      <div data-sr-preview-host></div>
    </div>

    ${renderOutputSectionHtml(ctx.state, { idPrefix: "sr" })}
    <div data-sr-inline-result></div>
  `;

  const inlineResult = pane.querySelector<HTMLElement>("[data-sr-inline-result]")!;
  const sourceKey = () => `${ctx.state.device}:${srState.stimulusKind}`;
  const sessionDuration = () => srState.stimulusKind === "file" && srState.file
    ? srState.file.values.length * srState.ts : srState.dur;
  const stimulus = () => srState.stimulusKind === "file"
    ? {kind:"file", waveform:srState.file?.values}
    : {kind:srState.stimulusKind, params:srState.settings.get(sourceKey())};
  const fileIssue = () => {
    if (!srState.file) return srState.fileProblem || "Select a local stimulus file.";
    const unipolar = isArd || ctx.state.device.includes("6008");
    const low = isArd ? 0 : Math.max(unipolar ? 0 : -10, Math.min(srState.uInit,srState.uFinal));
    const high = isArd ? 5 : Math.min(unipolar ? 5 : 10, Math.max(srState.uInit,srState.uFinal));
    return srState.file.values.some(v=>v < low || v > high) ? `Stimulus file exceeds the output range [${low}, ${high}] V.` : "";
  };
  let previewId = 0;
  const refreshStimulusPreview = async () => {
    const request = ++previewId;
    const host = pane.querySelector<HTMLElement>("[data-sr-preview-host]")!;
    if (srState.stimulusKind === "step") {
      host.innerHTML = renderStepPreviewSvg(srState.uInit, srState.uFinal, srState.stepTime, srState.dur, isArd);
      return;
    }
    const problem = srState.stimulusKind === "file" ? fileIssue() : "";
    if (problem) { host.textContent = problem; return; }
    try {
      const prev = await ctx.runtime.engineCall<{ input: number[]; stimulus_summary: string }>("preview_step_stimulus", {
        u_init:srState.uInit, u_final:srState.uFinal,
        ts: srState.ts,
        session_duration: sessionDuration(),
        output_channel: srState.outputs[0],
        stimulus: stimulus(),
      });
      if (request !== previewId) return;
      let low=Infinity, high=-Infinity;
      for (const v of prev.input) {low=Math.min(low,v); high=Math.max(high,v);}
      host.innerHTML = heldSignalPreview(prev.input.map(v=>[v]),isArd,
        srState.stimulusKind === "file" ? "Stimulus file" : openLoopSources[srState.stimulusKind],low,high);
    } catch (err) {
      if (request === previewId) host.textContent = String(err);
    }
  };

  const inputMenu = pane.querySelector<HTMLDetailsElement>("[data-sr-in]")!;
  const outputMenu = pane.querySelector<HTMLDetailsElement>("[data-sr-out]")!;
  function updateMenu(el: HTMLDetailsElement, options: string[], selected: string[]) {
    const list = el.querySelector<HTMLElement>("[role=group]")!;
    if (el.dataset.options !== options.join(",")) {
      list.innerHTML = options.map(opt =>
        `<label><input type="checkbox" value="${opt}" ${selected.includes(opt) ? "checked" : ""}>${opt}</label>`).join("");
      el.dataset.options = options.join(",");
    }
    el.querySelector("summary span")!.textContent = selected.join(", ") || (options.length ? "Select channels" : "No channels available");
  }
  for (const [el, key] of [[inputMenu,"inputs"],[outputMenu,"outputs"]] as const) {
    bindChannelPicker(el);
    el.onchange = () => {
      const boxes = [...el.querySelectorAll<HTMLInputElement>("input")];
      if (!boxes.some(b => b.checked) && boxes[0]) boxes[0].checked = true;
      srState[key] = boxes.filter(b => b.checked).map(b => b.value);
      syncStep();
    };
  }

  const syncStep = () => {
    inlineResult.replaceChildren();
    srState.stimulusKind = pane.querySelector<HTMLSelectElement>("[data-sr-stimulus]")?.value ?? "step";
    const isStep = srState.stimulusKind === "step";
    const allowed = isArd && !isStep ? arduinoPins(ctx.state.device).pwm.map(pin => pin + " (PWM)") : outOpts;
    srState.outputs = srState.outputs.filter(ch => allowed.includes(ch));
    if (!srState.outputs.length) srState.outputs = allowed.slice(0, 1);
    updateMenu(outputMenu, allowed, srState.outputs);
    updateMenu(inputMenu, inOpts, srState.inputs);
    pane.querySelectorAll<HTMLElement>("[data-sr-step-only]").forEach((el) => {
      el.style.display = isStep ? "" : "none";
    });
    const editorRow = pane.querySelector<HTMLElement>("[data-sr-waveform-editor-row]");
    const isFile = srState.stimulusKind === "file";
    if (editorRow) editorRow.style.display = isStep || isFile ? "none" : "flex";
    pane.querySelector<HTMLElement>("[data-sr-file-row]")!.style.display = isFile ? "flex" : "none";
    pane.querySelector<HTMLElement>("[data-sr-file-name]")!.textContent = srState.file?.name ?? "";
    pane.querySelectorAll<HTMLElement>("[data-sr-ni-range]").forEach(row => row.style.display = isStep || isFile ? "" : "none");
    srState.stepTime = Math.max(0, Number(pane.querySelector<HTMLInputElement>("[data-sr-steptime]")!.value) || 0);
    srState.uInit = isArd ? 0 : Number(pane.querySelector<HTMLInputElement>("[data-sr-uinit]")!.value) || 0;
    srState.uFinal = isArd ? 5 : Number(pane.querySelector<HTMLInputElement>("[data-sr-ufinal]")!.value) || 0;
    srState.ts = Math.max(0.002, Number(pane.querySelector<HTMLInputElement>("[data-sr-ts]")!.value) || 0.05);
    const duration = pane.querySelector<HTMLInputElement>("[data-sr-dur]")!;
    // Only replace the editable duration when switching to or from a file.
    // Writing it on every keystroke drops the decimal point in an unfinished "1.".
    if (isFile) {
      duration.value = srState.file ? String(Number(sessionDuration().toPrecision(12))) : "";
    } else if (duration.disabled) {
      duration.value = String(srState.dur);
      duration.setCustomValidity("");
    } else if (duration.value && duration.validity.valid) {
      srState.dur = numericValue(duration);
    }
    duration.disabled = isFile;
    srState.estimatePid = pane.querySelector<HTMLInputElement>("[data-sr-pid-yes]")!.checked;
    const cSel = pane.querySelector<HTMLSelectElement>("[data-sr-ctype]")!;
    cSel.disabled = !srState.estimatePid || !isStep;
    pane.querySelectorAll<HTMLInputElement>('[name="sr-pid"]').forEach(radio => radio.disabled = !isStep);
    const problem = !srState.inputs.length ? "Select an available analog input." :
      isArd && srState.inputs.length > 6 ? "Arduino reads at most 6 analog inputs at once." :
      isStep && srState.estimatePid && (srState.inputs.length !== 1 || srState.outputs.length !== 1) ?
        "PID tuning requires exactly one input and one output (SISO)." : isFile ? fileIssue() : "";
    ctx.setCtaState("Open-Loop Experiment", !!problem, problem);
    srState.controllerType = cSel.value;

    void refreshStimulusPreview();
    ctx.setSummary([
      { label: "Stimulus", value: openLoopSources[srState.stimulusKind] },
      ...(isStep
        ? [
            { label: "Step time", value: `${srState.stepTime} s` },
            { label: "Step", value: `${srState.uInit} → ${srState.uFinal} V` },
          ]
        : []),
      { label: "Inputs", value: srState.inputs.join(", ") },
      { label: "Outputs", value: srState.outputs.join(", ") },
      { label: "Requested rate", value: formatRate(srState.ts) },
      { label: "Sample spacing", value: formatSpacing(srState.ts) },
      { label: "Duration", value: duration.value ? `${duration.value} s` : "Select a file" },
      { label: "Save to", value: ctx.state.saveData ? recordingDestination(ctx.state.savePath) : "Off" },
    ], srState.ts * 1000);
  };
  syncStep();

  pane.querySelectorAll("input,select").forEach((el) => {
    if (el.closest("[data-sr-in],[data-sr-out]") || el.hasAttribute("data-sr-file") || el.hasAttribute("data-sr-adc") || el.hasAttribute("data-sr-term")) return;
    el.addEventListener("input", syncStep);
    el.addEventListener("change", syncStep);
  });
  const fileInput = pane.querySelector<HTMLInputElement>("[data-sr-file]")!;
  fileInput.addEventListener("change", async () => {
    const selected = fileInput.files?.[0];
    if (!selected) return; // Cancelling Browse is not a replacement.
    const rev = ++srState.fileRevision;
    srState.file = null;
    srState.fileProblem = "Reading stimulus file…";
    syncStep();
    let stimulusFile: OpenLoopStimulusFile | null = null;
    let problem = "";
    try {
      const rows = await parseSignalFile(await selected.text(), ctx.runtime);
      if (rows.length > 1_000_000 || rows.some(row => row.length !== 1))
        throw Error("Provide one waveform containing 2 to 1,000,000 finite samples.");
      stimulusFile = {name:selected.name, values:rows.map(row => row[0])};
    } catch (err) {
      problem = err instanceof Error ? err.message : "Could not read the stimulus file.";
    }
    if (rev !== srState.fileRevision) return;
    srState.file = stimulusFile;
    srState.fileProblem = problem;
    if (ctx.state.activeOp !== "step" || srState.stimulusKind !== "file") return;
    if (!fileInput.isConnected) {
      // Selecting a plot mode replaces the pane, not the imported samples.
      ctx.rerender();
      return;
    }
    if (problem) fileInput.value = "";
    syncStep();
  });
  pane.querySelector("[data-sr-adc]")?.addEventListener("change", (e) => {
    ctx.state.adcProfile = (e.target as HTMLSelectElement).value as "precision" | "performance";
    ctx.rerender();
  });
  pane.querySelector("[data-sr-term]")?.addEventListener("change", (e) => {
    ctx.state.terminal = (e.target as HTMLSelectElement).value as "Diff" | "RSE" | "NRSE";
    ctx.rerender();
  });
  bindOutputSectionEvents(pane, ctx, syncStep);

  pane.querySelector("[data-sr-waveform-editor]")?.addEventListener("click", async () => {
    const key = sourceKey();
    const {stimulusKind: kind, ts, dur: duration, outputs: [outCh]} = srState;
    try {
      const initial = srState.settings.get(key) ?? (await ctx.runtime.engineCall<SignalPreview>(
        "preview_signal_source", {kind, ts, duration})).params;
      if (pane.isConnected && key === sourceKey()) {
        openSourceEditor(ctx, "Open-Loop Experiment", kind, ts, duration, initial, params => {
          srState.settings.set(key, params);
          void refreshStimulusPreview();
        }, outCh);
      }
    } catch (err) {
      ctx.setFooterStatus(String(err));
    }
  });

  ctx.setFooterAction(async () => {
    syncStep();
    const runDuration = sessionDuration();
    const isStep = srState.stimulusKind === "step";
    const title = isStep ? "Step Response" : "Open-Loop Experiment";
    const autosave=ctx.state.saveData?(isStep?"step_response":"open_loop_experiment"):undefined;
    const tune = isStep && srState.estimatePid;
    ctx.setFooterStatus(`Running ${title}…`);
    const cfg = {
      ts: srState.ts,
      session_duration: runDuration,
      u_init: srState.uInit,
      u_final: srState.uFinal,
      step_time: srState.stepTime,
      stimulus: stimulus(),
      input_channel: srState.inputs[0], output_channel: srState.outputs[0],
      input_channels: srState.inputs, output_channels: srState.outputs,
      controller_type: srState.controllerType, calculate_pid: tune,
    };
    const isRt = ctx.state.plotMode === "realtime";
    const header=ctx.runtime.layer?await ctx.runtime.engineCall<OutputHeader>("output_start",{...cfg,kind:"open_loop"}):undefined;
    ctx.state.lastStep = null;
    type StepTrace = {time:number[];input:number[];output:number[];time_channels:Record<string,number[]>;
      measured_channels:Record<string,number[]>;applied_channels:Record<string,number[]>;states:number[][];
      artifacts:Record<string,string>;zn?:any;settling_s?:number|null;step_time_s?:number|null};
    let res:StepTrace;
    if(header && !isRt){
      const entry=await deferredOutput(pane,ctx,title,header,runDuration);
      if(!pane.isConnected)return;
      if(entry.stopped){
        if(entry.result) {
          const saving = finishRecording(ctx,entry.result.artifacts,entry.result.time.length,true,autosave);
          acquisitionNotice(entry.result.time.length,header.total,true,isArd && isStep,saving);
        }
        ctx.setFooterStatus(`${title} stopped (${entry.result?.time.length??0} samples).`);return;
      }
      res=entry.result;
    } else if(header){
      const byChannel=(names:string[])=>Object.fromEntries(names.map(name=>[name,[] as number[]]));
      res={time:[],input:[],output:[],time_channels:byChannel(srState.inputs),measured_channels:byChannel(srState.inputs),
          applied_channels:byChannel(srState.outputs),artifacts:{},states:[]};
    } else {
      res=await ctx.runtime.engineCall("run_step_response",cfg);
      if(!await waitForAcquisition(pane,ctx,title,res.time,runDuration))return;
    }
    const siso = srState.inputs.length === 1 && srState.outputs.length === 1;
    const fullSeries: PlotSeries[] = [
      ...srState.inputs.map((pin, i) => ({
        label: `Output - (${pin})`, data: res.measured_channels?.[pin] ?? res.output,
        clock: i ? res.time_channels[pin] : undefined, color: ["#005452","#214788","#562e85"][i % 3],
      })),
      ...srState.outputs.map((pin, i): PlotSeries => ({
        label: `Input - (${pin.replace(/ \(PWM\)$/,"")})`, data: res.applied_channels?.[pin] ?? res.input,
        color: ["#811c39","#973909","#36550e"][i % 3], dash: [4,3], stepMode: isArd ? "preceding" : true,
      })),
    ];

    const appendTangent = (zn: any) => {
      if (zn?.tangent_t.length !== 2) return;
      const [left, right] = zn.tangent_t;
      const [low, high] = zn.tangent_y;
      const data = res.time.map((t: number) =>
        t < left || t > right ? null : low + (high - low) * (t - left) / (right - left));
      fullSeries.push({ label: "Ziegler–Nichols tangent", data, color: "#9a6718", dash: [5, 3] });
    };


    const dlgBody = document.createElement("div");
    if (ctx.state.plotMode !== "off") {
      dlgBody.innerHTML = `<div data-sr-stream-msg style="margin-bottom:8px;font-size:12px;color:var(--ink-muted)">${isRt ? "Streaming samples…" : title + " complete."}</div>`;
    }
    const plot =
      ctx.state.plotMode === "off"
        ? null
        : new PydaqPlotCanvas({
            title: `PYDAQ - Open-Loop Experiment: ${isArd ? "Arduino, Port: " : ""}${dev}`,
            live:true,desktopAxes:true,releaseGrid:true,
            xLabel: "Time (s)",
            yLabel: "Voltage (V)",
            x: isRt ? [] : res.time,
            series: fullSeries.map((s) => ({ ...s, data: isRt ? [] : s.data })),
            showPwmAxis: isArd,
            height: standardPlotHeight(),
          });
    if (plot) dlgBody.appendChild(plot.element);
    const showTuning = (zn: any) => {
      const tbl = document.createElement("div");
      tbl.innerHTML = `
        <h4 style="margin:10px 0 6px;color:var(--ink-heading)">Ziegler–Nichols Parameters (${escapeHtml(srState.controllerType)})</h4>
        ${zn.warnings.map((message: string) => `<p class="pydaq-notice-warn">${escapeHtml(message)}</p>`).join("")}
        <table class="data-table" data-zn-table>
          <thead><tr><th>K</th><th>L (s)</th><th>tau (s)</th><th>Kp</th><th>Ki</th><th>Kd</th></tr></thead>
          <tbody>
            <tr>
              <td>${zn.K.toFixed(4)}</td>
              <td>${zn.L.toFixed(4)}</td>
              <td>${zn.tau.toFixed(4)}</td>
              <td data-zn-kp>${zn.Kp.toFixed(4)}</td>
              <td>${zn.Ki.toFixed(4)}</td>
              <td>${zn.Kd.toFixed(4)}</td>
            </tr>
          </tbody>
        </table>
      `;
      dlgBody.appendChild(tbl);
    };
    const finish = (stopped: boolean, shown: number) => {
      const saving = shown ? finishRecording(ctx, res.artifacts, shown, stopped, autosave) : undefined;
      acquisitionNotice(shown,header?.total??res.time.length,stopped,isArd && isStep,saving);
      ctx.setFooterStatus(`${title} ${stopped ? "stopped" : "finished"} (${shown} samples).`);
      if (stopped || !isStep || !siso) return;
      ctx.state.lastStep = res;
      const settling = document.createElement("p");
      settling.dataset.stepSettling = "true";
      settling.textContent = res.settling_s == null ? "Settling time unavailable." :
        `Settling time (5%): ${res.settling_s.toFixed(4)} s`;
      dlgBody.appendChild(settling);
      if (!tune) return;
      const display = (result: any) => {
        if (result.Kp > 0) {
          appendTangent(result);
          plot?.update({series: fullSeries});
          showTuning(result);
        } else {
          const warning = document.createElement("p");
          warning.textContent = result.warnings.join(" ") || "PID tuning unavailable.";
          dlgBody.appendChild(warning);
        }
      };
      if (res.zn) return display(res.zn);
      const notice = document.createElement("p");
      notice.textContent = "Tuning the recorded step when SciPy is ready…";
      dlgBody.appendChild(notice);
      void ctx.runtime.engineCall("tune_recorded_step", {
        time: res.time, input: res.input, output: res.output, step_time_s: res.step_time_s, controller_type: srState.controllerType,
      }).then(tuning => {
        if (!dlgBody.isConnected) return;
        notice.remove();
        display(tuning);
      }).catch(err => { notice.textContent = String(err); });
    };
    if (!isStep && !plot) {
      finish(false, res.time.length);
      if (res.time.length) {
        const exportButton = document.createElement("button");
        exportButton.className = "pydaq-btn";
        exportButton.type = "button";
        exportButton.dataset.srInlineExport = "true";
        exportButton.textContent = "Export ZIP";
        exportButton.onclick = () => void downloadZip("open_loop_experiment", res.artifacts);
        inlineResult.append(exportButton);
      }
      return;
    }
    const controller=new AbortController();
    let streamHandle: StreamHandle | null = null;
    const msgEl = dlgBody.querySelector<HTMLElement>("[data-sr-stream-msg]");
    const { dialog } = openPydaqDialog({
      breadcrumb: ["PYDAQ", title, isRt ? "Real-time plot" : "Results"],
      body: dlgBody,
      width: "960px", height: "560px",
      onClose: () => { controller.abort(); streamHandle?.stop(); plot?.destroy(); },
      actions: [
        ...(isRt && plot ? [{ label: "Stop", attr: "data-stream-stop", onClick: () => {controller.abort();streamHandle?.stop();} }] : []),
        { label: "Export ZIP", attr: "data-step-save", disabled: isRt, onClick: () => void downloadZip(isStep ? "step_response" : "open_loop_experiment", res.artifacts) },
        { label: "Close", primary: true, onClick: (c) => c() },
      ],
    });
    dialog.classList.add("release-standard-plot");
    installPlotWindowActions(dialog);
    if (header && plot && isRt) {
      const stopBtn=dialog.querySelector<HTMLButtonElement>("[data-stream-stop]")!;
      const entry=await driveOutput(ctx,header,runDuration,controller.signal,frame=>{
        res.time.push(...frame.time);
        for(const name of cfg.input_channels){
          res.measured_channels[name].push(...frame.measured[name]);
          res.time_channels[name].push(...frame.time_channels[name]);
        }
        for(const name of cfg.output_channels)res.applied_channels[name].push(...frame.applied_channels[name]);
        plot.setSeriesData(res.time,fullSeries.map(series=>series.data));
        if(msgEl)msgEl.textContent=`Streaming sample ${frame.acquired} / ${header.total}`;
      });
      if(!pane.isConnected)return;
      if(entry.result)res=entry.result;
      const shown=res.time.length;
      stopBtn.disabled=true;
      dialog.querySelector<HTMLButtonElement>("[data-step-save]")!.disabled=!shown;
      if(msgEl)msgEl.textContent=entry.stopped?`Stopped at sample ${shown} / ${header.total}.`:`${title} complete (${shown} samples).`;
      finish(entry.stopped,shown);
    } else if (plot) {
      const stopBtn = dialog.querySelector<HTMLButtonElement>("[data-stream-stop]");
      streamHandle = startPlotStream({
        targets: [{ plot, x: res.time, ys: fullSeries.map((s) => s.data) }],
        totalSamples: res.time.length,
        realtime: isRt, duration: runDuration,
        onProgress: (shown, total) => {
          showStates(ctx.state, res.states[shown - 1]);
          if (isRt && msgEl) msgEl.textContent = `Streaming sample ${shown} / ${total}`;
        },
        onFinish: (stopped, shown) => {
          if (stopBtn) stopBtn.disabled = true;
          dialog.querySelector<HTMLButtonElement>("[data-step-save]")!.disabled = false;
          if (isRt && msgEl) msgEl.textContent = stopped ? `Stopped at sample ${shown} / ${res.time.length}.` : `${title} complete (${shown} samples).`;
          finish(stopped, shown);
        },
      });
    } else finish(false, res.time.length);
  });
}
