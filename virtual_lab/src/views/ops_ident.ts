import { recordingDestination } from "../utils/download";
import { numericValue } from "../utils/decimal";
import { collectIdentification } from "../components/clocked_recording";
import { sessionNotice } from "../components/session_notice";
import { paretoSetup } from "./pareto_setup";
import { designPrbs } from "./prbs_design";
import { openSourceEditor, type SourceParams, type SignalPreview } from "./signal_source";
import { openPydaqDialog } from "../components/modal";
import { PydaqPlotCanvas } from "../components/plot_canvas";
import { PLANT_METADATA } from "../sim/plants_fast";
import {
  arduinoPins,
  deviceShortCode,
  NIDAQ_AI_INDICES,
  NIDAQ_AO_INDICES,
} from "../state";
import { downloadBase64, downloadText, downloadZip } from "../utils/download";
import { escapeHtml, renderLatex } from "../utils/math";
import {
  bindOutputSectionEvents,
  formatRate,
  formatSpacing,
  renderOutputSectionHtml,
  type ViewContext,
} from "./context";

const EXCITATIONS: Array<[string, string]> = [
  ["prbs", "PRBS"],
  ["aprbs", "APRBS"],
  ["multisine", "Multisine"],
  ["chirp", "Chirp"],
  ["band_limited_noise", "Band-limited noise"],
  ["ternary", "Ternary PRS"],
  ["double_pulse", "Double pulse"],
];

const METHODS: Array<[string, string]> = [
  ["frols", "FROLS"],
  ["aols", "AOLS"],
  ["osf", "OSF"],
  ["oif", "OIF"],
  ["oos", "OOS (O2S)"],
  ["er", "ER"],
  ["metamss", "MetaMSS"],
  ["rmss", "RMSS"],
  ["uofr", "UOFR"],
  ["merr", "MERR"],
];

const CRITERIA: Array<[string, string]> = [
  ["aic", "AIC"],
  ["aicc", "AICc"],
  ["bic", "BIC"],
  ["fpe", "FPE"],
  ["lilc", "LILC"],
  ["apress", "APRESS"],
];

const BASES: Array<[string, string]> = [
  ["polynomial", "Polynomial"],
  ["fourier", "Fourier"],
  ["legendre", "Legendre"],
  ["hermite", "Hermite"],
  ["hermitenormalized", "HermiteNormalized"],
  ["laguerre", "Laguerre"],
  ["bilinear", "Bilinear"],
  ["bernstein", "Bernstein"],
];

export interface IdentSettings {
  inCh: string;
  outCh: string;
  structure: "arx" | "narx";
  showAdvanced: boolean;
  method: string;
  criterion: string;
  apressLambda: number;
  numInfoValues: number;
  basis: string;
  degree: number;
  outLag: number;
  inpLag: number;
  validPct: number;
  estimator: string;
  extLsq: boolean;
  methodOptions: Record<string, number | string>;
  aolsTerms: number;
  aolsGroupSize: number;
  aolsThreshold: number;
  fourierHarmonics: number;
  fourierPeriod: number;
  fourierEnsemble: boolean;
  basisEnsemble: boolean;
  includeBias: boolean;
  merrStaticCurve: string;
  merrSamples: number[][];
  estimatorOptions: Record<string, number>;
  estimatorDrafts: Record<string, Record<string, number>>;
  excitation: string;
  automaticPrbs: boolean;
  prbsBits: number;
  prbsSeed: number;
  varTb: number;
  aoMin: number;
  aoMax: number;
  sourceParams: Record<string, SourceParams>;
  startAt: number;
  ts: number;
  duration: number;
  mode: "fixed" | "live";
  autoSelect: boolean;
  multiobjective: boolean;
}

let modelPlant = "";
type ConfirmedRecipe=NonNullable<Awaited<ReturnType<typeof designPrbs>>>["recipe"];
let acceptedRecipe:ConfirmedRecipe|undefined;
let acceptedPrbsContext = "";
let acceptedProbeState = false;
let acceptedSettling: number | undefined;
const identCfg: IdentSettings = {
  inCh: "A0",
  outCh: "D3 (PWM)",
  structure: "narx",
  showAdvanced: false,
  method: "frols",
  criterion: "aic",
  apressLambda: 1.0,
  numInfoValues: 6,
  basis: "polynomial",
  degree: 2,
  outLag: 3,
  inpLag: 3,
  validPct: 30,
  estimator: "LeastSquares",
  extLsq: false,
  methodOptions: {},
  aolsTerms: 3,
  aolsGroupSize: 1,
  aolsThreshold: 1e-9,
  fourierHarmonics: 1,
  fourierPeriod: 2 * Math.PI,
  fourierEnsemble: true,
  basisEnsemble: false,
  includeBias: true,
  merrStaticCurve: "",
  merrSamples: [],
  estimatorOptions: {},
  estimatorDrafts: {},
  excitation: "prbs",
  automaticPrbs: true,
  prbsBits: 6,
  prbsSeed: 100,
  varTb: 1,
  aoMin: 0,
  aoMax: 5,
  sourceParams: {},
  startAt: 0,
  ts: 0.05,
  duration: 10.0,
  mode: "fixed",
  autoSelect: false,
  multiobjective: false,
};

function prbsContext(ctx:ViewContext,ts:number,duration:number,low:number,high:number) {
  return JSON.stringify([ctx.state.plantId,ctx.state.device,ctx.state.adcProfile,ctx.state.terminal,
    identCfg.inCh,identCfg.outCh,ts,duration,identCfg.startAt,low,high,identCfg.inpLag,identCfg.outLag]);
}

export function confirmedSweepSettling(ctx:ViewContext,low:number,high:number) {
  return acceptedPrbsContext===prbsContext(ctx,identCfg.ts,identCfg.duration,low,high) ? acceptedSettling : undefined;
}

export function identificationArgs(settings = identCfg) {
  return modelArguments(settings);
}

function modelArguments(identCfg: IdentSettings) {
  return {
    ts: identCfg.ts,
    session_duration: identCfg.duration,
    start_at: identCfg.startAt,
    input_channel: identCfg.inCh,
    output_channel: identCfg.outCh,
    excitation: identCfg.excitation,
    prbs_bits: identCfg.prbsBits,
    var_tb: identCfg.varTb,
    seed: identCfg.prbsSeed,
    ao_min: identCfg.aoMin,
    ao_max: identCfg.aoMax,
    ...(identCfg.excitation === "prbs" ? {} : {source_params: identCfg.sourceParams[identCfg.excitation] ?? {}}),
    degree: identCfg.degree,
    out_lag: identCfg.outLag,
    inp_lag: identCfg.inpLag,
    num_info_values: identCfg.numInfoValues,
    train_ratio: 1 - identCfg.validPct / 100,
    selection_method: identCfg.method,
    information_criterion: identCfg.criterion,
    apress_lambda: identCfg.apressLambda,
    method_options: identCfg.methodOptions,
    basis: identCfg.basis,
    basis_options:
      identCfg.basis === "bilinear"
        ? { include_bias: identCfg.includeBias }
        : UNIVARIATE_BASES.has(identCfg.basis)
          ? { ensemble: identCfg.basisEnsemble, include_bias: identCfg.includeBias }
          : {},
    aols_terms: identCfg.aolsTerms,
    aols_group_size: identCfg.aolsGroupSize,
    aols_threshold: identCfg.aolsThreshold,
    fourier_harmonics: identCfg.fourierHarmonics,
    fourier_period: identCfg.fourierPeriod,
    fourier_ensemble: identCfg.fourierEnsemble,
    merr_static_curve: identCfg.merrStaticCurve,
    merr_samples: identCfg.merrSamples,
    estimator: identCfg.estimator,
    estimator_options: identCfg.estimatorOptions,
    ext_lsq: identCfg.extLsq,
  };
}

let phase7Handlers: {
  openLive?: (ctx: ViewContext, cfg: IdentSettings, session: ReturnType<typeof identificationArgs>, note:string) => void;
  configurePareto?: (ctx: ViewContext, cfg: IdentSettings, onApply: () => void) => void;
  preparePareto?: (ctx: ViewContext) => Promise<boolean>;
  openPareto?: (ctx: ViewContext, cfg: IdentSettings, recording: unknown, fresh?: boolean) => void;
  openStaticSweep?: (ctx: ViewContext, cfg: IdentSettings) => void;
} = {};

export function registerPhase7Handlers(handlers: typeof phase7Handlers): void {
  phase7Handlers = { ...phase7Handlers, ...handlers };
}

function openConfigureSignalDialog(ctx: ViewContext): void {
  const plots: PydaqPlotCanvas[] = [];
  const kind = identCfg.excitation;
  if (kind !== "prbs") {
    const {ts, duration, outCh} = identCfg;
    const edit = (initial: SourceParams) => openSourceEditor(ctx, "System Identification",
      kind, ts, duration, initial, params => { identCfg.sourceParams[kind] = params; ctx.rerender(); }, outCh);
    if (identCfg.sourceParams[kind]) edit(identCfg.sourceParams[kind]);
    else void ctx.runtime.engineCall<SignalPreview>("preview_signal_source", {kind, ts, duration})
      .then(result => { if (kind === identCfg.excitation) edit(result.params); })
      .catch(err => ctx.setFooterStatus(String(err)));
    return;
  }
  const body = document.createElement("div");
  body.setAttribute("data-signal-config-modal", "true");
  const arduino = ctx.state.boardFamily === "arduino";
  const lower = arduino || ctx.state.device.includes("6008") ? 0 : -10;
  const upper = lower === 0 ? 5 : 10;
  const sidebar = document.createElement("div");
  sidebar.innerHTML = '<p data-prbs-summary role="status"></p><div data-sig-plot-host></div>';
  const summary = sidebar.querySelector("p")!;
  const host = sidebar.querySelector<HTMLElement>("[data-sig-plot-host]")!;
  body.innerHTML = `
    <div class="pydaq-field">
      <strong class="prbs-input-heading">PRBS - Input Informations</strong>
      <label for="sig-bits">Bits</label>
      <input id="sig-bits" class="pydaq-input" data-sig-bits type="number" required min="3" max="23" value="${identCfg.prbsBits}">
      <label for="sig-seed">Seed</label>
      <input id="sig-seed" class="pydaq-input" data-sig-seed type="number" required value="${identCfg.prbsSeed}">
      <label for="sig-tb">Tb_var</label>
      <input id="sig-tb" class="pydaq-input" data-sig-tb type="number" required min="1" value="${identCfg.varTb}">
      <label class="pydaq-check"><input type="checkbox" data-prbs-auto>Auto-design PRBS</label>
    </div>
    <div data-prbs-levels>
      <label for="sig-min">Low level (V)</label>
      <input id="sig-min" class="pydaq-input" data-sig-min type="text" inputmode="decimal" required min="${lower}" max="${upper}" step="any" value="${identCfg.aoMin.toFixed(3)}">
      <label for="sig-max">High level (V)</label>
      <input id="sig-max" class="pydaq-input" data-sig-max type="text" inputmode="decimal" required min="${lower}" max="${upper}" step="any" value="${identCfg.aoMax.toFixed(3)}">
    </div>
    <fieldset class="pydaq-groupbox" data-prbs-options>
      <legend>Step response</legend>
      <label>Step time limit (s)
        <input type="text" inputmode="decimal" class="pydaq-input" data-prbs-limit min="0.01" step="any"
          value="${Math.max(20, 5 * PLANT_METADATA[ctx.state.plantId].recommendedDuration)}">
      </label>
      <div class="pydaq-row-inline">
        <button type="button" class="pydaq-btn" data-sig-autodesign>Run step response…</button>
        <button type="button" class="pydaq-btn" data-prbs-last>Use last step</button>
        <label class="pydaq-btn">Load step recording…
          <input type="file" data-prbs-files multiple accept=".dat,.json" hidden>
        </label>
      </div>
      <p data-sig-auto-out role="status"></p>
    </fieldset>
    <label class="pydaq-check"><input type="checkbox" data-sig-preview>Show AC spectrum</label>
  `;

  const field = (name: string) => body.querySelector<HTMLInputElement>(`[data-${name}]`)!;
  const bits = field("sig-bits"), seed = field("sig-seed"), hold = field("sig-tb");
  const low = field("sig-min"), high = field("sig-max"), auto = field("prbs-auto");
  const options = body.querySelector<HTMLFieldSetElement>("[data-prbs-options]")!;
  const levels = body.querySelector<HTMLElement>("[data-prbs-levels]")!;
  const out = body.querySelector<HTMLElement>("[data-sig-auto-out]")!;
  let {ts, duration} = identCfg;
  const fitHost = document.createElement("div");
  fitHost.dataset.prbsFit = "";
  sidebar.append(fitHost);
  let fitPlot: PydaqPlotCanvas | undefined;
  let revision = 0;
  const designContext = () => prbsContext(ctx,ts,duration,numericValue(low),numericValue(high));
  let designed = acceptedPrbsContext === designContext();
  let measured = designed && acceptedProbeState;
  let settling = designed ? acceptedSettling : undefined;
  let recipe=designed?acceptedRecipe:undefined;
  auto.checked = identCfg.automaticPrbs;
  const limits = () => arduino && !auto.checked ? [0, 5] : [numericValue(low), numericValue(high)];
  const clearPlots = () => {
    plots.splice(0).forEach(plot => plot.destroy());
    host.replaceChildren();
  };
  const design = async (options: Record<string, unknown>) => {
    const request = ++revision;
    apply.disabled = true;
    designed = false;
    clearPlots();
    out.textContent = "Estimating step response…";
    fitPlot?.destroy();
    fitHost.replaceChildren();
    try {
      const result = await designPrbs(ctx, {
        identification_probe:true, ts, session_duration: duration, start_at: identCfg.startAt, inp_lag:identCfg.inpLag, out_lag:identCfg.outLag, input_channel: identCfg.inCh, output_channel: identCfg.outCh,
        ao_min: numericValue(body.querySelector<HTMLInputElement>("[data-sig-min]")!),
        ao_max: numericValue(body.querySelector<HTMLInputElement>("[data-sig-max]")!),
        ...options,
      });
      if (request !== revision) return;
      if (!result) {
        out.textContent = "Automatic PRBS design cancelled.";
        return;
      }
      const {plan, timing} = result;
      recipe=result.recipe;
      ({ts, duration} = timing);
      const probe = plan.step_probe;
      // The fit validates a single step. Imported and reused records can
      // have a different write/read convention from the selected board.
      const input: number[] = probe.input;
      const edge = input.findIndex(v => Math.abs(v - input[0]) > Math.abs(v - input[input.length - 1]));
      const paired = probe.step_time_s < probe.time[edge];
      fitPlot = new PydaqPlotCanvas({
        title: "Step response", xLabel: "Time (s)", yLabel: "Voltage (V)", x: probe.time,
        series: [
          {label: "Input", data: input, color: "#214788", stepMode: paired ? "preceding" : true},
          {label: "Measured", data: probe.output, color: "#005452"},
          {label: "Fit", data: probe.model, color: "#973909", dash: [5, 3]},
        ], height: 185,
      });
      fitHost.append(fitPlot.element);
      bits.value = String(timing.bits);
      hold.value = String(timing.hold);
      measured = plan.source === "Virtual Plant Step Probe";
      settling = plan.settling_s;
      designed = true;
      apply.disabled = false;
      summary.textContent = `Designed PRBS · ${timing.bits} bits · ${timing.hold} samples per bit`;
      out.textContent = `${plan.source} · Delay ${plan.delay_s.toPrecision(3)} s · Bit range ${plan.bit_min_s.toPrecision(3)}–${plan.bit_max_s.toPrecision(3)} s · Auto-PRBS: bits=${timing.bits}, var_tb=${timing.hold} (τ=${plan.tau_s.toFixed(2)} s, settled within 5% at ${plan.settling_s.toFixed(2)} s, Ts ${ts} s, duration ${duration} s)`;
    } catch (err) {
      if (request === revision) out.textContent = err instanceof Error ? err.message : String(err);
    }
  };
  body.querySelector<HTMLButtonElement>("[data-sig-autodesign]")!.onclick = () =>
    void design({probe_duration: numericValue(body.querySelector<HTMLInputElement>("[data-prbs-limit]")!)});
  body.querySelector<HTMLButtonElement>("[data-prbs-last]")!.onclick = () => void design({use_last_step: true});
  const upload = body.querySelector<HTMLInputElement>("[data-prbs-files]")!;
  upload.onchange = async () => {
    const request = ++revision;
    const files = Array.from(upload.files ?? []);
    upload.value = "";
    try {
      const entries = await Promise.all(files.map(async file => [file.name, await file.text()]));
      if (request === revision) await design({step_files: Object.fromEntries(entries)});
    } catch (err) {
      if (request === revision) out.textContent = String(err);
    }
  };

  const refresh = async () => {
    const token = ++revision;
    clearPlots();
    apply.disabled = true;
    const automatic = auto.checked;
    options.hidden = !automatic;
    levels.hidden = arduino && !automatic;
    bits.disabled = hold.disabled = automatic;
    field("sig-preview").parentElement!.hidden = automatic;
    const [min, max] = limits();
    const valid = seed.checkValidity() && Number.isSafeInteger(seed.valueAsNumber) &&
      (levels.hidden || (low.checkValidity() && high.checkValidity())) && min < max;
    const code = (v: number) => Math.trunc(v / 5 * 255);
    const distinct = !arduino || code(min) !== code(max);
    field("sig-autodesign").disabled = field("prbs-last").disabled = upload.disabled = !valid || !distinct;
    if (!valid || !bits.checkValidity() || !hold.checkValidity()) {
      summary.textContent = "Enter integer PRBS settings and increasing levels within the board range.";
      return;
    }
    if (!distinct) {
      summary.textContent = "Choose distinct applied levels for the step.";
      return;
    }
    if (automatic) {
      const short = ts <= 0 || duration / ts < 50;
      const applied = (value: number) => arduino ? +(code(value)*5/255).toPrecision(4) : value;
      summary.textContent = designed ? "Step design ready." : short
        ? "Increase the session duration or decrease the sample period for the step."
        : `Applied step   ${applied(min)} → ${applied(max)} V\n\nUp to ${duration} s to verify settling. The PRBS preview depends on the measured step.`;
      // There is no PRBS to preview until a step has actually been measured.
      plots.push(new PydaqPlotCanvas({hideToolbar:true,xLabel:"Time (s)",yLabel:"Output (V)",
        showPwmAxis:arduino,desktopAxes:true,releaseGrid:true,axisInsets:{left:73,top:8,right:9,bottom:40},
        x:[0,1],yRange:[0,1],series:[{label:"PRBS",data:[null,null],color:"#005452",stepMode:true}],height:126}));
      host.append(plots[0].element);
      apply.disabled = !designed && short;
      return;
    }
    try {
      const prev = await ctx.runtime.engineCall("preview_excitation", {
        waveform: kind, ts, duration, ao_min: min, ao_max: max, prbs_bits: bits.valueAsNumber,
        var_tb: hold.valueAsNumber, seed: seed.valueAsNumber, output_channel: identCfg.outCh,
      });
      if (token !== revision) return;
      summary.textContent = `Sequence of ${prev.prbs_seq_samples} samples (${prev.prbs_seq_s.toPrecision(4)} s). ` +
        `The session holds ${prev.prbs_periods.toPrecision(3)} periods.`;
      plots.push(new PydaqPlotCanvas({
        hideToolbar: true, hideLegend: true, xLabel: "Time (s)", yLabel: "Output (V)",
        showPwmAxis: arduino && identCfg.outCh.includes("PWM"), x: prev.time, height: 180,
        series: [{label: "PRBS", data: prev.u, color: "#005452", stepMode: true}],
      }));
      if (field("sig-preview").checked) plots.push(new PydaqPlotCanvas({
        hideToolbar: true, hideLegend: true, xLabel: "Frequency (Hz)", yLabel: "Amplitude (V)",
        x: prev.freq_hz, height: 150, series: [{label: "Spectrum", data: prev.mag, color: "#214788"}],
      }));
      host.append(...plots.map(plot => plot.element));
      apply.disabled = false;
    } catch (err) {
      if (token === revision) summary.textContent = String(err);
    }
  };
  body.oninput = event => {
    if (event.target === upload) return;
    if ([auto, low, high].includes(event.target as HTMLInputElement)) {
      designed = false;
      fitPlot?.destroy();
      fitHost.replaceChildren();
      out.textContent = "";
      ({ts, duration} = identCfg);
      bits.value = String(identCfg.prbsBits);
      hold.value = String(identCfg.varTb);
    }
    void refresh();
  };
  const {dialog} = openPydaqDialog({
    breadcrumb: ["PYDAQ", "System Identification", "Excitation"], body, sidebar,
    sidebarWidth: "350px", width: "760px", height: "425px",
    onClose: () => { revision++; fitPlot?.destroy(); clearPlots(); },
    actions: [
      {label: "Cancel", onClick: close => close()},
      {
        label: "Apply", attr: "data-prbs-apply", primary: true, disabled: true,
        onClick: close => {
          const [aoMin, aoMax] = limits();
          acceptedPrbsContext = auto.checked && designed ? designContext() : "";
          acceptedProbeState = auto.checked && designed && measured;
          acceptedSettling = auto.checked && designed ? settling : undefined;
          acceptedRecipe = auto.checked && designed ? recipe : undefined;
          identCfg.automaticPrbs=auto.checked;
          Object.assign(identCfg, {ts, duration, aoMin, aoMax, prbsBits: bits.valueAsNumber,
            varTb: hold.valueAsNumber, prbsSeed: seed.valueAsNumber});
          close();
          ctx.rerender();
        },
      },
    ],
  });
  dialog.classList.add("prbs-editor");
  const apply = dialog.querySelector<HTMLButtonElement>("[data-prbs-apply]")!;
  void refresh();
}

type MethodParamSpec =
  | { label: string; default: number; min: number; max: number }
  | { label: string; default: string; choices: string[] };

const METHOD_PARAMETERS: Record<string, Record<string, MethodParamSpec>> = {
  oos: { max_search_depth: { label: "Maximum search depth", default: 3, min: 1, max: 16 } },
  o2s: { max_search_depth: { label: "Maximum search depth", default: 3, min: 1, max: 16 } },
  er: {
    n_perm: { label: "Permutations", default: 32, min: 1, max: 200 },
    random_state: { label: "Random seed", default: 42, min: 0, max: 4294967295 },
    q: { label: "Noise quantile", default: 0.99, min: 0.01, max: 0.999 },
    k: { label: "Nearest neighbors", default: 2, min: 1, max: 20 },
    h: { label: "Coefficient threshold", default: 0.01, min: 0, max: 1 },
  },
  metamss: {
    maxiter: { label: "Iterations", default: 15, min: 1, max: 60 },
    n_agents: { label: "Agents", default: 10, min: 2, max: 30 },
    random_state: { label: "Random seed", default: 42, min: 0, max: 4294967295 },
    test_size: { label: "Internal validation fraction", default: 0.25, min: 0.05, max: 0.5 },
    p_value: { label: "Significance level", default: 0.05, min: 0.001, max: 0.5 },
  },
  rmss: {
    resampling: { label: "Resampling", default: "bootstrap", choices: ["bootstrap", "loo"] },
    error_measure: { label: "Resampling error", default: "mae", choices: ["mae", "mse", "phi3", "rmse_ratio"] },
    n_subsets: { label: "Bootstrap samples", default: 10, min: 1, max: 40 },
    subset_size: { label: "Bootstrap sample size", default: 20, min: 3, max: 2000 },
    random_state: { label: "Random seed", default: 42, min: 0, max: 4294967295 },
  },
  uofr: {
    sobolev_order: { label: "Sobolev order", default: 2, min: 0, max: 6 },
    test_support: { label: "Test function width (samples)", default: 11, min: 3, max: 101 },
    modulating_function: { label: "Modulating function", default: "bspline", choices: ["bspline", "gaussian"] },
    gaussian_sigma: { label: "Gaussian sigma", default: 1, min: 0.01, max: 10 },
  },
  merr: { static_weight: { label: "Static weight", default: 0.5, min: 0, max: 1 } },
};

const ORDER_SELECTION_METHODS = new Set(["frols", "osf", "oif", "oos", "o2s", "rmss", "uofr", "merr"]);
const UNIVARIATE_BASES = new Set(["legendre", "hermite", "hermitenormalized", "laguerre", "bernstein"]);
const NO_EXTENDED_LEAST_SQUARES = new Set(["aols", "er"]);

const ESTIMATOR_LABELS: Record<string, string> = {
  alpha: "Regularization",
  delta: "Initial covariance scale",
  lam: "Forgetting factor",
  mu: "Adaptation step",
  uiter: "Extended least squares iterations",
  offset_covariance: "Covariance offset",
  gama: "Leakage",
  eps: "Numerical offset",
  weight: "Mixing weight",
  damp: "Damping",
  atol: "Absolute tolerance",
  btol: "Relative tolerance",
  tol: "Tolerance",
};

interface EstimatorCatalogEntry {
  name: string;
  defaults: Record<string, number>;
  supports_els: boolean;
  issue: string | null;
}

interface ModelSettingsCatalog {
  estimators: EstimatorCatalogEntry[];
}

function savedModelBytes(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!file.name.toLowerCase().endsWith(".syspy") || file.size > 9_000_000 || !file.size) {
      reject(new Error("Select a nonempty .syspy model up to 9 MB."));
      return;
    }
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read the selected model."));
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.readAsDataURL(file);
  });
}

export function openModelSettingsDialog(ctx: ViewContext, onApply?: (saved?: string, name?: string) => void, candidate?: IdentSettings): void {
  editSettings(ctx, candidate ?? identCfg, onApply, Boolean(candidate));
}

function editSettings(ctx: ViewContext, identCfg: IdentSettings, onApply: ((saved?: string, name?: string) => void) | undefined, comparing: boolean) {
  const allowOffline = identCfg.mode === "fixed" && !identCfg.multiobjective && !onApply;
  const body = document.createElement("div");
  body.setAttribute("data-model-settings-modal", "true");
  body.innerHTML = `
    <div class="pydaq-row" style="margin-top:0">
      <label class="pydaq-label" for="ms-struct">Model</label>
      <select id="ms-struct" class="pydaq-select" data-ms-struct>
        <option value="arx" ${identCfg.structure === "arx" ? "selected" : ""}>Linear (ARX)</option>
        <option value="narx" ${identCfg.structure === "narx" ? "selected" : ""}>Nonlinear (NARX)</option>
      </select>
    </div>
    <div class="pydaq-row">
      <label class="pydaq-label" for="ms-nu">Input lag limit</label>
      <input id="ms-nu" class="pydaq-input" type="number" min="1" max="999" step="1" data-ms-nu value="${identCfg.inpLag}" />
    </div>
    <div class="pydaq-row">
      <label class="pydaq-label" for="ms-ny">Output lag limit</label>
      <input id="ms-ny" class="pydaq-input" type="number" min="1" max="999" step="1" data-ms-ny value="${identCfg.outLag}" />
    </div>
    <div class="pydaq-row">
      <label class="pydaq-label" for="ms-val">Validation (%)</label>
      <input id="ms-val" class="pydaq-input" type="number" min="1" max="99" step="1" data-ms-val value="${identCfg.validPct}" />
    </div>

    ${allowOffline ? `<label class="pydaq-check"><input type="checkbox" data-ms-offline ${identCfg.autoSelect ? "checked" : ""} /> Automatic model selection</label>` : ""}
    <div class="model-advanced-toggle">
      <label class="pydaq-check"><input type="checkbox" data-ms-show-adv ${identCfg.showAdvanced ? "checked" : ""} /> Advanced settings</label>
    </div>

    <fieldset class="pydaq-groupbox" data-ms-adv-box style="display:${identCfg.showAdvanced ? "block" : "none"}">
      <legend>Term selection</legend>
      <div class="pydaq-row" style="margin-top:0">
        <label class="pydaq-label" for="ms-method">Method</label>
        <select id="ms-method" class="pydaq-select" data-ms-method>
          ${METHODS.map(([k, l]) => `<option value="${k}" ${identCfg.method === k ? "selected" : ""}>${l}</option>`).join("")}
        </select>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="ms-basis">Basis</label>
        <select id="ms-basis" class="pydaq-select" data-ms-basis>
          ${BASES.map(([k, l]) => `<option value="${k}" ${identCfg.basis === k ? "selected" : ""}>${l}</option>`).join("")}
        </select>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="ms-degree">Polynomial degree</label>
        <input id="ms-degree" class="pydaq-input" type="number" min="1" step="1" data-ms-degree value="${identCfg.degree}" />
      </div>
      <div data-ms-frols-controls>
        <div class="pydaq-row">
          <label class="pydaq-label" for="ms-criterion">Information criterion</label>
          <select id="ms-criterion" class="pydaq-select" data-ms-criterion>
            ${CRITERIA.map(([k, l]) => `<option value="${k}" ${identCfg.criterion === k ? "selected" : ""}>${l}</option>`).join("")}
          </select>
        </div>
        <div class="pydaq-row">
          <label class="pydaq-label" for="ms-infoval">Maximum terms to evaluate</label>
          <input id="ms-infoval" class="pydaq-input" type="number" min="1" step="1" data-ms-infoval value="${identCfg.numInfoValues}" />
        </div>
      </div>
      <div class="pydaq-row" data-ms-apress-controls style="display:none">
        <label class="pydaq-label" for="ms-lambda">APRESS lambda</label>
        <input id="ms-lambda" class="pydaq-input" type="text" inputmode="decimal" step="0.1" data-ms-lambda value="${identCfg.apressLambda}" />
      </div>
      <div data-ms-aols-controls style="display:none">
        <div class="pydaq-row">
          <label class="pydaq-label" for="ms-aols-terms">Term limit</label>
          <input id="ms-aols-terms" class="pydaq-input" type="number" min="1" step="1" data-ms-aols-terms value="${identCfg.aolsTerms}" />
        </div>
        <div class="pydaq-row">
          <label class="pydaq-label" for="ms-aols-group">Terms per iteration</label>
          <input id="ms-aols-group" class="pydaq-input" type="number" min="1" step="1" data-ms-aols-group value="${identCfg.aolsGroupSize}" />
        </div>
        <div class="pydaq-row">
          <label class="pydaq-label" for="ms-aols-threshold">Residual threshold</label>
          <input id="ms-aols-threshold" class="pydaq-input" type="text" inputmode="decimal" step="any" data-ms-aols-threshold value="${identCfg.aolsThreshold}" />
        </div>
      </div>
      <div data-ms-fourier-controls style="display:none">
        <div class="pydaq-row">
          <label class="pydaq-label" for="ms-fourier-harmonics">Harmonics</label>
          <input id="ms-fourier-harmonics" class="pydaq-input" type="number" min="1" step="1" data-ms-fourier-harmonics value="${identCfg.fourierHarmonics}" />
        </div>
        <div class="pydaq-row">
          <label class="pydaq-label" for="ms-fourier-period">Fourier basis period</label>
          <input id="ms-fourier-period" class="pydaq-input" type="text" inputmode="decimal" step="any" data-ms-fourier-period value="${identCfg.fourierPeriod}" />
        </div>
        <div class="pydaq-row">
          <label class="pydaq-check"><input type="checkbox" data-ms-fourier-ensemble ${identCfg.fourierEnsemble ? "checked" : ""} /> Include polynomial terms</label>
        </div>
      </div>
      <div data-ms-basis-controls style="display:none">
        <div class="pydaq-row" data-ms-ensemble-row>
          <label class="pydaq-check"><input type="checkbox" data-ms-ensemble ${identCfg.basisEnsemble ? "checked" : ""} /> Include lagged variables</label>
        </div>
        <div class="pydaq-row">
          <label class="pydaq-check"><input type="checkbox" data-ms-include-bias ${identCfg.includeBias ? "checked" : ""} /> Include intercept</label>
        </div>
      </div>
      <div data-ms-method-params></div>
      <div class="pydaq-row" data-ms-merr-controls style="display:none">
        <label class="pydaq-label" for="ms-merr-curve">Measured static curve</label>
        <input id="ms-merr-curve" class="pydaq-input" type="text" readonly data-ms-merr-curve value="${escapeHtml(identCfg.merrStaticCurve)}" />
        <input type="file" accept=".dat,.csv,.txt" data-ms-merr-file style="display:none" />
        <button type="button" class="pydaq-btn" data-ms-merr-browse>Browse…</button>
      </div>
    </fieldset>

    <fieldset class="pydaq-groupbox" data-ms-estimation>
      <legend>Estimation</legend>
      <div class="pydaq-row" style="margin-top:0">
        <label class="pydaq-label" for="ms-est">Estimator</label>
        <select id="ms-est" class="pydaq-select" data-ms-est>
          <option value="LeastSquares" ${identCfg.estimator === "LeastSquares" ? "selected" : ""}>LeastSquares</option>
        </select>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-check"><input type="checkbox" data-ms-els ${identCfg.extLsq ? "checked" : ""} /> Extended least squares</label>
      </div>
      <p data-ms-els-reason style="display:none;font-size:12.5px;color:var(--err)"></p>
      <div data-ms-estimator-options></div>
    </fieldset>

  `;

  if (comparing) {
    const validation = body.querySelector<HTMLInputElement>("[data-ms-val]")!;
    validation.disabled = true;
    validation.title = "Comparison uses the original validation samples.";
  }
  const num = (sel: string, fallback: number) => {
    const v = Number(body.querySelector<HTMLInputElement>(sel)?.value);
    return Number.isFinite(v) ? v : fallback;
  };

  const readMethodOptions = (): Record<string, number | string> => {
    const out: Record<string, number | string> = {};
    body.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-ms-method-param]").forEach((el) => {
      const key = el.dataset.msMethodParam!;
      const raw = el.value.trim();
      if (raw === "") return;
      out[key] = el instanceof HTMLSelectElement ? raw : Number(raw);
    });
    return out;
  };

  const methodDrafts = { [identCfg.method]: identCfg.methodOptions };
  let renderedMethod = "";
  const renderMethodParams = () => {
    const method = body.querySelector<HTMLSelectElement>("[data-ms-method]")!.value;
    const host = body.querySelector<HTMLElement>("[data-ms-method-params]")!;
    const specs = METHOD_PARAMETERS[method] ?? {};
    if (renderedMethod === method) return;
    if (renderedMethod) methodDrafts[renderedMethod] = readMethodOptions();
    renderedMethod = method;
    host.innerHTML = Object.entries(specs)
      .map(([key, spec]) => {
        const value = methodDrafts[method]?.[key] ?? spec.default;
        if ("choices" in spec) {
          return `<div class="pydaq-row"><label class="pydaq-label" for="ms-p-${key}">${spec.label}</label>
            <select id="ms-p-${key}" class="pydaq-select" data-ms-method-param="${key}">
              ${spec.choices.map((c) => `<option value="${c}" ${value === c ? "selected" : ""}>${c}</option>`).join("")}
            </select></div>`;
        }
        return `<div class="pydaq-row"><label class="pydaq-label" for="ms-p-${key}">${spec.label}</label>
          <input id="ms-p-${key}" class="pydaq-input" type="text" inputmode="decimal" step="any" min="${spec.min}" max="${spec.max}" data-ms-method-param="${key}" value="${value}" /></div>`;
      })
      .join("");
  };

  const readEstimatorOptions = (): Record<string, number> => {
    const out: Record<string, number> = {};
    body.querySelectorAll<HTMLInputElement>("[data-ms-estimator-option]").forEach((el) => {
      const v = Number(el.value);
      if (Number.isFinite(v)) out[el.dataset.msEstimatorOption!] = v;
    });
    return out;
  };

  const estimator = body.querySelector<HTMLSelectElement>("[data-ms-est]")!;
  const estimatorDrafts = { ...identCfg.estimatorDrafts };
  let renderedEstimator = "";
  const renderEstimatorOptions = (catalog: ModelSettingsCatalog | null) => {
    const host = body.querySelector<HTMLElement>("[data-ms-estimator-options]")!;
    const entry = catalog?.estimators.find((e) => e.name === estimator.value);
    if (!entry) return;
    if (renderedEstimator === entry.name) {
      const row = host.querySelector<HTMLElement>("#ms-eo-uiter")?.parentElement;
      if (row) row.style.display = body.querySelector<HTMLInputElement>("[data-ms-els]")!.checked ? "" : "none";
      return;
    }
    if (renderedEstimator) estimatorDrafts[renderedEstimator] = readEstimatorOptions();
    renderedEstimator = entry.name;
    const drafts = estimatorDrafts[entry.name] ?? {};
    host.innerHTML = entry
      ? Object.entries(entry.defaults)
          .map(([key, def]) => {
            const hideUiter = key === "uiter" && !body.querySelector<HTMLInputElement>("[data-ms-els]")!.checked;
            return `<div class="pydaq-row" ${hideUiter ? 'style="display:none"' : ""}>
              <label class="pydaq-label" for="ms-eo-${key}">${ESTIMATOR_LABELS[key] ?? key}</label>
              <input id="ms-eo-${key}" class="pydaq-input" type="text" inputmode="decimal" step="any" data-ms-estimator-option="${key}" value="${drafts[key] ?? def}" /></div>`;
          })
          .join("")
      : "";
  };

  const validate = (): string | null => {
    for (const input of body.querySelectorAll<HTMLInputElement>("input[type=number], input[inputmode=decimal]")) {
      // Collapsing a fieldset does not deactivate the selected model's parameters.
      let group = input.parentElement;
      while (group && group !== body && group.tagName !== "FIELDSET" && group.style.display !== "none") {
        group = group.parentElement;
      }
      if (input.disabled || (group?.tagName !== "FIELDSET" && group?.style.display === "none")) continue;
      if (!input.value || !input.validity.valid) return `Check ${input.labels?.[0]?.textContent ?? "numeric settings"}.`;
    }
    const method = body.querySelector<HTMLSelectElement>("[data-ms-method]")!.value;
    const basis = body.querySelector<HTMLSelectElement>("[data-ms-basis]")!.value;
    const degree = num("[data-ms-degree]", 1);
    const extLsq = body.querySelector<HTMLInputElement>("[data-ms-els]")!.checked;
    const criterion = body.querySelector<HTMLSelectElement>("[data-ms-criterion]")!.value;
    if ((method === "metamss" || method === "merr") && basis !== "polynomial") {
      return `${METHODS.find((m) => m[0] === method)?.[1] ?? method} requires the Polynomial basis in SysIdentPy 0.9.2.`;
    }
    if (NO_EXTENDED_LEAST_SQUARES.has(method) && extLsq) {
      return `${METHODS.find((m) => m[0] === method)?.[1] ?? method} does not apply extended least squares.`;
    }
    if (UNIVARIATE_BASES.has(basis) && !["frols", "aols"].includes(method)) {
      return `Use FROLS or AOLS with the ${BASES.find((b) => b[0] === basis)?.[1] ?? basis} basis.`;
    }
    if (basis === "bilinear" && method !== "frols") return "Use FROLS with the Bilinear basis.";
    if (basis === "bilinear" && degree < 2) return "Use degree 2 or greater with Bilinear.";
    if (method === "merr" && !body.querySelector<HTMLInputElement>("[data-ms-merr-curve]")!.value.trim()) {
      return "Select a measured static curve with input and output columns for MERR.";
    }
    if (ORDER_SELECTION_METHODS.has(method) && criterion === "apress") {
      const lam = num("[data-ms-lambda]", NaN);
      if (!Number.isFinite(lam) || lam <= 0) return "APRESS lambda must be finite and positive.";
    }
    if (method === "aols") {
      const threshold = num("[data-ms-aols-threshold]", NaN);
      if (!Number.isFinite(threshold) || threshold < 0) return "Enter a number for the AOLS residual threshold.";
    }
    if (basis === "fourier") {
      const period = num("[data-ms-fourier-period]", NaN);
      if (!Number.isFinite(period) || period <= 0) return "Enter a number for the Fourier basis period.";
    }
    for (const [key, value] of Object.entries(readMethodOptions())) {
      const spec = (METHOD_PARAMETERS[method] ?? {})[key];
      if (!spec) continue;
      if ("choices" in spec) {
        if (!spec.choices.includes(value as string)) return `Select ${key} from ${spec.choices.join(", ")}.`;
      } else if (typeof value !== "number" || !Number.isFinite(value) || value < spec.min || value > spec.max) {
        return `${key} must be a number between ${spec.min} and ${spec.max}.`;
      }
    }
    return null;
  };

  let catalog: ModelSettingsCatalog | null = null;
  const refresh = () => {
    const structSel = body.querySelector<HTMLSelectElement>("[data-ms-struct]")!;
    const methodSel = body.querySelector<HTMLSelectElement>("[data-ms-method]")!;
    const basisSel = body.querySelector<HTMLSelectElement>("[data-ms-basis]")!;
    const degreeInp = body.querySelector<HTMLInputElement>("[data-ms-degree]")!;
    const showAdv = body.querySelector<HTMLInputElement>("[data-ms-show-adv]")!.checked;
    body.querySelector<HTMLElement>("[data-ms-estimation]")!.hidden = !showAdv;
    body.querySelector<HTMLElement>("[data-ms-adv-box]")!.style.display = showAdv ? "block" : "none";

    if (structSel.value === "arx") {
      basisSel.value = "polynomial";
      degreeInp.value = "1";
    } else if (basisSel.value === "polynomial" && Number(degreeInp.value) === 1) {
      degreeInp.value = "2";
    }
    const isLinear = basisSel.value === "polynomial" && Number(degreeInp.value) === 1;
    structSel.value = isLinear ? "arx" : "narx";

    const method = methodSel.value;
    const basis = basisSel.value;
    const criterion = body.querySelector<HTMLSelectElement>("[data-ms-criterion]")!.value;
    body.querySelector<HTMLElement>("[data-ms-frols-controls]")!.style.display = ORDER_SELECTION_METHODS.has(method) ? "" : "none";
    body.querySelector<HTMLElement>("[data-ms-apress-controls]")!.style.display =
      ORDER_SELECTION_METHODS.has(method) && criterion === "apress" ? "" : "none";
    body.querySelector<HTMLElement>("[data-ms-aols-controls]")!.style.display = method === "aols" ? "" : "none";
    body.querySelector<HTMLElement>("[data-ms-fourier-controls]")!.style.display = basis === "fourier" ? "" : "none";
    body.querySelector<HTMLElement>("[data-ms-basis-controls]")!.style.display =
      UNIVARIATE_BASES.has(basis) || basis === "bilinear" ? "" : "none";
    const ensembleRow = body.querySelector<HTMLElement>("[data-ms-ensemble-row]");
    if (ensembleRow) ensembleRow.style.display = UNIVARIATE_BASES.has(basis) ? "" : "none";
    body.querySelector<HTMLElement>("[data-ms-merr-controls]")!.style.display = method === "merr" ? "" : "none";
    renderMethodParams();

    const elsChk = body.querySelector<HTMLInputElement>("[data-ms-els]")!;
    const entry = catalog?.estimators.find((e) => e.name === estimator.value);
    let elsReason = "";
    if (NO_EXTENDED_LEAST_SQUARES.has(method)) {
      elsReason = `${METHODS.find((m) => m[0] === method)?.[1] ?? method} does not apply extended least squares.`;
    } else if (entry && !entry.supports_els) {
      elsReason = "Extended least squares is unavailable for this estimator.";
    }
    if (elsReason) elsChk.checked = false;
    elsChk.disabled = Boolean(elsReason);
    const reasonEl = body.querySelector<HTMLElement>("[data-ms-els-reason]")!;
    reasonEl.textContent = elsReason;
    reasonEl.style.display = elsReason ? "" : "none";
    renderEstimatorOptions(catalog);

    const contextEl = dialog.querySelector<HTMLElement>("[data-ms-context]")!;
    const issue = validate();
    const applyBtn = dialog.querySelector<HTMLButtonElement>("[data-ms-apply]");
    if (issue) {
      contextEl.textContent = issue;
      if (applyBtn) applyBtn.disabled = true;
    } else {
      const selection = `${METHODS.find((m) => m[0] === method)?.[1] ?? method}${ORDER_SELECTION_METHODS.has(method) ? ` · ${CRITERIA.find((c) => c[0] === criterion)?.[1] ?? criterion}` : ""}`;
      const note = body.querySelector<HTMLInputElement>("[data-ms-offline]")?.checked
        ? "Automatic model selection reserves a separate test set."
        : "The validation portion is held out of fitting.";
      contextEl.textContent = `${selection}\n${BASES.find((b) => b[0] === basis)?.[1] ?? basis} basis\n${body.querySelector<HTMLSelectElement>("[data-ms-est]")!.value}\n\n${note}`;
      if (applyBtn) applyBtn.disabled = false;
    }
  };
  body.addEventListener("input", refresh);
  body.addEventListener("change", refresh);
  body.querySelector("[data-ms-merr-browse]")?.addEventListener("click", () => {
    body.querySelector<HTMLInputElement>("[data-ms-merr-file]")?.click();
  });
  let merrSamples = identCfg.merrSamples;
  body.querySelector<HTMLInputElement>("[data-ms-merr-file]")?.addEventListener("change", async (e) => {
    const file = (e.target as HTMLInputElement).files?.[0];
    if (!file) return;
    merrSamples = (await file.text()).trim().split(/\r?\n/).filter(line => line.trim() && !line.trim().startsWith("#"))
      .map(line => line.trim().split(/\s*[,;]\s*|\s+/).map(v => v ? Number(v) : NaN));
    const valid = merrSamples.length >= 2 && merrSamples.every(row => row.length === 2 && row.every(Number.isFinite));
    body.querySelector<HTMLInputElement>("[data-ms-merr-curve]")!.value = valid ? file.name : "";
    refresh();
  });

  const { dialog, close } = openPydaqDialog({
    breadcrumb: ["PYDAQ", "System Identification / Model"],
    body,
    sidebar: `
      <p data-ms-context aria-live="polite" style="white-space:pre-line"></p>
      <p data-ms-catalog-status>Loading estimator catalog…</p>
    `,
    width: "870px",
    actions: [
      ...(comparing ? [] : [{ label: "Cancel", onClick: (close: () => void) => close() }]),
      {
        label: "Apply",
        primary: true,
        attr: "data-ms-apply",
        onClick: (c) => {
          if (validate()) return;
          if (allowOffline) identCfg.autoSelect = body.querySelector<HTMLInputElement>("[data-ms-offline]")!.checked;
          identCfg.structure = body.querySelector<HTMLSelectElement>("[data-ms-struct]")!.value as "arx" | "narx";
          identCfg.showAdvanced = body.querySelector<HTMLInputElement>("[data-ms-show-adv]")!.checked;
          identCfg.method = body.querySelector<HTMLSelectElement>("[data-ms-method]")!.value;
          identCfg.criterion = body.querySelector<HTMLSelectElement>("[data-ms-criterion]")!.value;
          identCfg.numInfoValues = Math.max(1, Math.round(num("[data-ms-infoval]", 6)));
          identCfg.apressLambda = num("[data-ms-lambda]", 1.0);
          identCfg.basis = body.querySelector<HTMLSelectElement>("[data-ms-basis]")!.value;
          identCfg.degree = Math.max(1, Math.round(num("[data-ms-degree]", 1)));
          identCfg.outLag = Math.max(1, Math.round(num("[data-ms-ny]", 2)));
          identCfg.inpLag = Math.max(1, Math.round(num("[data-ms-nu]", 2)));
          identCfg.validPct = Math.max(1, Math.min(99, Math.round(num("[data-ms-val]", 30))));
          identCfg.estimator = body.querySelector<HTMLSelectElement>("[data-ms-est]")!.value;
          identCfg.extLsq = body.querySelector<HTMLInputElement>("[data-ms-els]")!.checked;
          identCfg.methodOptions = readMethodOptions() as Record<string, number | string>;
          identCfg.aolsTerms = Math.max(1, Math.round(num("[data-ms-aols-terms]", 3)));
          identCfg.aolsGroupSize = Math.max(1, Math.round(num("[data-ms-aols-group]", 1)));
          identCfg.aolsThreshold = num("[data-ms-aols-threshold]", 1e-9);
          identCfg.fourierHarmonics = Math.max(1, Math.round(num("[data-ms-fourier-harmonics]", 1)));
          identCfg.fourierPeriod = num("[data-ms-fourier-period]", 2 * Math.PI);
          identCfg.fourierEnsemble = body.querySelector<HTMLInputElement>("[data-ms-fourier-ensemble]")!.checked;
          identCfg.basisEnsemble = body.querySelector<HTMLInputElement>("[data-ms-ensemble]")!.checked;
          identCfg.includeBias = body.querySelector<HTMLInputElement>("[data-ms-include-bias]")!.checked;
          identCfg.merrSamples = merrSamples;
          identCfg.merrStaticCurve = body.querySelector<HTMLInputElement>("[data-ms-merr-curve]")!.value.trim();
          const estimatorOptions = readEstimatorOptions();
          const entry = catalog?.estimators.find((e) => e.name === identCfg.estimator);
          identCfg.estimatorOptions = entry
            ? Object.fromEntries(Object.entries(estimatorOptions).filter(([k, v]) => v !== entry.defaults[k]))
            : estimatorOptions;
          identCfg.estimatorDrafts[identCfg.estimator] = estimatorOptions;
          c();
          if (onApply) onApply();
          else ctx.rerender();
        },
      },
    ],
  });

  dialog.setAttribute("aria-label", comparing ? "System Identification — Comparison candidate" : "System Identification — Model Settings");
  dialog.classList.add("model-settings-editor");
  dialog.style.height = "565px";
  if (comparing) {
    const load = document.createElement("button");
    load.type = "button";
    load.className = "pydaq-btn";
    load.textContent = "Load .syspy…";
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".syspy";
    input.hidden = true;
    input.dataset.candidateFile = "";
    load.onclick = () => input.click();
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      try {
        const bytes = await savedModelBytes(file);
        if (!dialog.isConnected) return;
        close();
        onApply?.(bytes, file.name);
      } catch (error) {
        dialog.querySelector("[data-ms-context]")!.textContent = String(error);
      }
    };
    dialog.querySelector(".pydaq-dialog-footer-actions")!.prepend(load, input);
  }
  void (async () => {
    try {
      catalog = await ctx.runtime.engineCall<ModelSettingsCatalog>("model_settings_catalog");
      if (!body.isConnected) return;
      const estSel = body.querySelector<HTMLSelectElement>("[data-ms-est]")!;
      estSel.innerHTML = catalog.estimators
        .map((e) => `<option value="${escapeHtml(e.name)}" ${identCfg.estimator === e.name ? "selected" : ""}${e.issue ? " disabled" : ""}>${escapeHtml(e.name)}</option>`)
        .join("");
      estSel.value = identCfg.estimator;
      const status = dialog.querySelector<HTMLElement>("[data-ms-catalog-status]");
      if (status) {
        status.textContent = `${catalog.estimators.length} estimators available.`;
        status.hidden = true;
      }
    } catch (err) {
      const status = dialog.querySelector<HTMLElement>("[data-ms-catalog-status]");
      if (status) status.textContent = `Estimator catalog unavailable: ${err instanceof Error ? err.message : String(err)}`;
    }
    refresh();
  })();
  refresh();
}

interface Comparison {
  time: number[];
  measured: number[];
  rows: { label: string; description: string; score: string; estimator: string; lag: number; terms: number; rrse: number | null; prediction: number[] }[];
  syspy_b64: string;
}

function openCompareDialog(ctx: ViewContext, parent: HTMLElement): void {
  const candidate = structuredClone(identCfg);
  const trigger = parent.querySelector<HTMLButtonElement>("[data-open-compare]")!;
  openModelSettingsDialog(ctx, async (saved, name) => {
    trigger.disabled = true;
    try {
      const result = await ctx.runtime.engineCall<Comparison>("compare_models", saved ? {saved_model: saved, saved_name: name} : identificationArgs(candidate));
      if (!parent.isConnected) return;
      const rows = result.rows.map((row, index) => `<tr><th scope="row">${index ? "Candidate" : "Original"}</th>
        ${[row.description, String(row.terms), row.score].map(value =>
          `<td title="${escapeHtml(value)}">${escapeHtml(value)}</td>`).join("")}</tr>`).join("");
      const plot = new PydaqPlotCanvas({
        xLabel: "Experiment time (s)", yLabel: "Output", x: result.time, height: 383, hideToolbar: true, desktopAxes:true, releaseGrid:true,
        axisInsets:{left:71,top:8,right:7,bottom:50}, desktopTickLabels:true,
        series: [
          {label: "Measured", data: result.measured},
          {label: "Original", data: result.rows[0].prediction, dash: [8, 4]},
          {label: "Candidate", data: result.rows[1].prediction, dash: [8, 4]},
        ],
      });
      trigger.disabled = false;
      trigger.focus({ preventScroll: true });
      const { dialog } = openPydaqDialog({
        breadcrumb: ["PYDAQ", "System Identification", "Compare models"],
        width: "920px", height: "620px",
        body: `<p data-comparison-summary>${result.time.length} shared validation samples · Free-run prediction</p>
          <div data-comparison-plot></div><table data-compare-table>
          <thead><tr><th></th><th scope="col">Model</th><th scope="col">Terms</th><th scope="col">Validation RRSE</th></tr></thead>
          <tbody>${rows}</tbody></table>`,
        actions: [{label: "Save candidate model…", attr: "data-save-candidate",
                   onClick: () => downloadBase64("model.syspy", result.syspy_b64)}],
        onClose: () => plot.destroy(),
      });
      dialog.classList.add("comparison-results-window");
      dialog.setAttribute("aria-label", "PYDAQ - Compare identification models");
      dialog.querySelector("[data-comparison-plot]")!.append(plot.element);
    } catch (error) {
      if (parent.isConnected) openPydaqDialog({
        breadcrumb: ["PYDAQ", "Could not compare models"],
        body: `<p role="alert">${escapeHtml(error instanceof Error ? error.message : String(error))}</p>`,
      });
    } finally {
      trigger.disabled = false;
    }
  }, candidate);
}

export async function prepareIdentificationSession(ctx: ViewContext) {
  const args = {...identificationArgs(), paired_arduino:true, resume_prbs_probe:false, confirmed_ident_prbs:undefined as ConfirmedRecipe|undefined};
  let prbsNote="";
  const context = prbsContext(ctx,identCfg.ts,identCfg.duration,identCfg.aoMin,identCfg.aoMax);
  args.resume_prbs_probe = identCfg.automaticPrbs && acceptedPrbsContext === context && acceptedProbeState;
  if(identCfg.automaticPrbs&&acceptedPrbsContext===context)args.confirmed_ident_prbs=acceptedRecipe;
  acceptedProbeState = false;
  if (identCfg.excitation === "prbs" && identCfg.automaticPrbs && acceptedPrbsContext !== context) {
    const design = await designPrbs(ctx, {...args, identification_probe:true, probe_duration:identCfg.duration});
    if (!design) {ctx.setFooterStatus("Automatic PRBS design cancelled."); return;}
    const {timing,plan,recipe} = design;
    args.confirmed_ident_prbs=recipe;
    args.resume_prbs_probe = plan.source === "Virtual Plant Step Probe";
    Object.assign(args,{ts:timing.ts,session_duration:timing.duration,prbs_bits:timing.bits,var_tb:timing.hold});
    prbsNote=`Automatic PRBS · τ ${Number(plan.tau_s).toPrecision(4)} s · Settling ${Number(plan.settling_s).toPrecision(4)} s · ${timing.bits} bits · ${timing.hold} samples per bit · ${Number(((2**timing.bits-1)*timing.hold*timing.ts).toPrecision(6))} s per period`;
  }
  return {args,prbsNote};
}

export function openOfflineSearchDialog(ctx: ViewContext, recording: any, args = identificationArgs(), exploratory = true): void {
  const body = document.createElement("div");
  body.setAttribute("data-offline-modal", "true");
  const spin = (id: string, value: number, min: number, max: number, attr: string) =>
    `<input id="${id}" class="pydaq-input" type="number" min="${min}" max="${max}" step="1" data-offline-${attr} value="${value}" />`;
  const range = (label: string, a: string, b: string, low: number, high: number, max: number) =>
    `<div class="offline-range"><span>${label}</span><div>${spin("off-"+a, low, 1, max, a)}${spin("off-"+b, high, 1, max, b)}</div></div>`;
  const choices = (name: string, label: string, entries: [string, string][], defaults: string[]) =>
    `<label class="offline-choice">${label}<select aria-label="${label}" multiple size="6" data-offline-${name}>
       ${entries.map(([k, l]) => `<option value="${k}" ${defaults.includes(k) ? "selected" : ""}
       ${k === "merr" && !identCfg.merrStaticCurve ? 'disabled title="Select a measured static curve in the model settings to search MERR."' : ""}>${l}</option>`).join("")}</select></label>`;
  body.innerHTML = `
    <p data-offline-independence></p>
    <fieldset data-offline-setup>
      ${range("Training / validation share (%)", "train", "val", 60, 20, 99)}
      ${range("Input lag range", "in-min", "in-max", 1, identCfg.inpLag, 100)}
      ${range("Output lag range", "out-min", "out-max", 1, identCfg.outLag, 100)}
      ${range("Degree range (1 for linear ARX)", "deg-min", "deg-max", 1, identCfg.degree, 8)}
      <span data-offline-reserved></span><label for="off-budget">Max. candidates</label>${spin("off-budget", 24, 1, 64, "budget")}<span></span>
      ${choices("methods", "Methods", METHODS, ["frols", identCfg.method])}
      ${choices("bases", "Bases", BASES, ["polynomial", identCfg.basis])}
      ${choices("criteria", "Information criteria", CRITERIA, ["aic", identCfg.criterion])}
      ${choices("estimators", "Estimators", [["LeastSquares", "LeastSquares"]], ["LeastSquares"])}
      <div class="offline-model-files">Saved .syspy models
        <button type="button" data-offline-add>Add .syspy…</button><input type="file" accept=".syspy" multiple hidden data-offline-import />
        <button type="button" disabled data-offline-clear>Clear</button><span data-offline-files>None</span></div>
    </fieldset>
    <p data-offline-preview></p><p role="status" data-offline-status></p>
    <div class="offline-ranking"><table data-offline-table>
      <thead><tr><td class="ranking-corner" aria-hidden="true"></td><th scope="col">Model configuration</th><th scope="col">Terms</th><th scope="col">Validation RRSE</th></tr></thead><tbody></tbody>
    </table></div>
    <p data-offline-test-label></p>
    <div class="offline-actions">
      <button type="button" data-offline-start>Start search</button><button type="button" data-offline-cancel>Close</button>
      <button type="button" data-offline-inspect disabled>View best model…</button>
      <button type="button" data-offline-save disabled>Save model…</button>
      <button type="button" data-offline-report disabled>Export report…</button>
    </div>`;
  body.querySelectorAll<HTMLElement>(".offline-range").forEach(group => group.querySelectorAll("input").forEach(
    input => input.setAttribute("aria-label", group.firstElementChild!.textContent!)));
  let lastResult: any = null;
  let active: AbortController | undefined;
  const setup = body.querySelector("fieldset")!;

  const num = (attr: string, fallback: number) => {
    const v = Number(body.querySelector<HTMLInputElement>(`[data-offline-${attr}]`)?.value);
    return Number.isFinite(v) ? v : fallback;
  };
  const selected = (attr: string): string[] =>
    [...body.querySelectorAll<HTMLSelectElement>(`[data-offline-${attr}]`)[0].selectedOptions].map((o) => o.value);

  const files = new Map<string, string>();
  const input = body.querySelector<HTMLInputElement>("[data-offline-import]")!;
  const clear = body.querySelector<HTMLButtonElement>("[data-offline-clear]")!;
  const fileNames = body.querySelector<HTMLElement>("[data-offline-files]")!;
  body.querySelector<HTMLButtonElement>("[data-offline-add]")!.onclick = () => input.click();
  input.onchange = async () => {
    try {
      const issues: string[] = [];
      for (const file of Array.from(input.files ?? [])) {
        try {
          const content = await savedModelBytes(file);
          if (!files.has(content)) {
            await ctx.runtime.engineCall("inspect_offline_model", {content});
            files.set(content, file.name);
          }
        } catch (error) { issues.push(file.name + ": " + (error instanceof Error ? error.message : String(error))); }
      }
      await refreshPreview();
      clear.disabled = !files.size;
      body.querySelector("[data-offline-status]")!.textContent = issues.join(" ");
    } catch (error) {
      body.querySelector("[data-offline-status]")!.textContent = String(error);
    } finally {
      input.value = "";
    }
  };
  clear.onclick = () => {
    files.clear();
    fileNames.textContent = "None";
    clear.disabled = true;
    refreshPreview();
  };
  const configuration = () => ({
    ...args, recording, exploratory,
    saved_models: Array.from(files, ([content, name]) => ({ content, name })),
    training_pct: num("train", 60),
    validation_pct: num("val", 20),
    inp_lag_min: num("in-min", 1),
    inp_lag_max: num("in-max", 3),
    out_lag_min: num("out-min", 1),
    out_lag_max: num("out-max", 3),
    degree_min: num("deg-min", 1),
    degree_max: num("deg-max", 2),
    budget: num("budget", 24),
    methods: selected("methods"),
    bases: selected("bases"),
    criteria: selected("criteria"),
    estimators: selected("estimators"),

  });
  let previewRevision = 0;
  const refreshPreview = async () => {
    if (active || lastResult) return;
    body.querySelector("[data-offline-independence]")!.textContent = exploratory
      ? "Exploratory search · Some samples have already been used or viewed."
      : "Reserved test · Evaluated once after choosing the winner.";
    const train = num("train", 60);
    const val = num("val", 20);
    const reserved = 100 - train - val;
    body.querySelector<HTMLElement>("[data-offline-reserved]")!.textContent = `Reserved test ${reserved}%`;
    const revision = ++previewRevision;
    const startBtn = body.querySelector<HTMLButtonElement>("[data-offline-start]")!;
    const preview = body.querySelector<HTMLElement>("[data-offline-preview]")!;
    startBtn.disabled = true;
    try {
      const plan = await ctx.runtime.engineCall<{text:string; files:string[]}>("preview_offline_search", configuration());
      if (revision !== previewRevision || active || lastResult) return;
      preview.textContent = plan.text;
      fileNames.textContent = plan.files.join(", ") || "None";
      startBtn.disabled = false;
    } catch (error) {
      if (revision !== previewRevision || active || lastResult) return;
      preview.textContent = error instanceof Error ? error.message : String(error);
    }
  };
  body.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input:not([type=file]), select").forEach(el => {
    // Number fields emit change again on blur, between the pointer press and release on Start.
    el.addEventListener(el.type === "number" ? "input" : "change", refreshPreview);
  });
  refreshPreview();

  void (async () => {
    try {
      const catalog = await ctx.runtime.engineCall<ModelSettingsCatalog>("model_settings_catalog");
      const sel = body.querySelector<HTMLSelectElement>("[data-offline-estimators]")!;
      sel.innerHTML = catalog.estimators
        .filter((e) => !e.issue)
        .map((e) => `<option value="${escapeHtml(e.name)}" ${["LeastSquares", identCfg.estimator].includes(e.name) ? "selected" : ""}>${escapeHtml(e.name)}</option>`)
        .join("");
    } catch {
      /* Keep the LeastSquares fallback when the runtime is not ready. */
    }
    refreshPreview();
  })();

  const { close, dialog } = openPydaqDialog({
    breadcrumb: ["PYDAQ", "System Identification", "Automatic offline model selection"],
    body,
    width: "900px", height: "670px",
    onClose: () => active?.abort(),
    actions: [{ label: "Close", onClick: (c) => c() }],
  });

  dialog.classList.add("offline-search-window");
  dialog.setAttribute("aria-label", "PYDAQ — Automatic offline model selection");
  dialog.querySelector(".pydaq-dialog-footer")?.remove();
  const cancel = body.querySelector<HTMLButtonElement>("[data-offline-cancel]")!;
  cancel.onclick = () => {
    if (active) { active.abort(); cancel.disabled = true; }
    else close();
  };
  body.querySelector("[data-offline-start]")!.addEventListener("click", async () => {
    const status = body.querySelector<HTMLElement>("[data-offline-status]")!;
    const startBtn = body.querySelector<HTMLButtonElement>("[data-offline-start]")!;
    if (active || lastResult) return;
    active = new AbortController();
    const { signal } = active;
    setup.disabled = startBtn.disabled = true;
    cancel.disabled = false;
    cancel.textContent = "Cancel search";
    status.textContent = "Checking the recording…";
    try {
      signal.throwIfAborted();
      const result = await ctx.runtime.offlineSearch(configuration(), signal);
      signal.throwIfAborted();
      lastResult = { ...result, exploratory };
      exploratory = true;
      const table = body.querySelector<HTMLTableElement>("[data-offline-table]")!;
      table.style.display = "";
      table.querySelector("tbody")!.innerHTML = lastResult.ranking_rows.map((row: string[],i:number) =>
        `<tr><th scope="row">${i+1}</th>${row.map(value => `<td title="${escapeHtml(value)}">${escapeHtml(value)}</td>`).join("")}</tr>`).join("");
      table.tBodies[0].rows[0]?.setAttribute("aria-selected", "true");
      body.querySelector<HTMLElement>("[data-offline-test-label]")!.textContent = lastResult.test_text;
      status.textContent = lastResult.status_text;
      body.querySelector<HTMLButtonElement>("[data-offline-inspect]")!.disabled = false;
      body.querySelector<HTMLButtonElement>("[data-offline-save]")!.disabled = false;
      body.querySelector<HTMLButtonElement>("[data-offline-report]")!.disabled = false;
    } catch (err) {
      status.textContent = signal.aborted ? "Search cancelled." : err instanceof Error ? err.message : String(err);
    } finally {
      active = undefined;
      setup.disabled = Boolean(lastResult);
      cancel.disabled = false;
      cancel.textContent = "Close";
      if (!lastResult) refreshPreview();
    }
  });
  body.querySelector("[data-offline-inspect]")!.addEventListener("click", () => {
    if (!lastResult?.winner) return;
    openResultsDialog(ctx, { ...lastResult.winner, recording: lastResult.recording }, true);
  });
  body.querySelector("[data-offline-save]")!.addEventListener("click", () => {
    if (lastResult?.winner?.syspy_b64) downloadBase64("offline_winner.syspy", lastResult.winner.syspy_b64);
  });
  body.querySelector("[data-offline-report]")!.addEventListener("click", () => {
    if (lastResult) downloadText("offline_search.json", JSON.stringify(lastResult.report, null, 2) + "\n", "application/json");
  });
}


export function openResultsDialog(ctx: ViewContext, res: any, winner: boolean | "pareto" = false): void {
  const plots: PydaqPlotCanvas[] = [];
  const validation = res.validation;
  const score = Number.isFinite(validation.rrse) ? String(Number(validation.rrse.toPrecision(4))) : "Unavailable";
  const warning = (res.warnings || []).map((w: string) => `<div class="pydaq-notice-warn">${escapeHtml(w)}</div>`).join("");
  const table = (attr: string, header: string[], rows: string[][]) => `
    <div class="result-table-scroll"><table ${attr}>
      <thead><tr>${header.map(text => `<th>${escapeHtml(text)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(row => `<tr>${row.map(text => `<td>${escapeHtml(String(text).trim())}</td>`).join("")}</tr>`).join("")}</tbody>
    </table></div>`;
  const sections: Record<string, { note: string; latex?: string }> = res.transfer_sections;
  const equations: string[] = res.equation_texts.slice(1);
  const strip = (latex: string) => latex.replace(/^\$|\$$/g, "");
  const eqHtml = equations.map(tex => `<div>${renderLatex(strip(tex))}</div>`).join("");
  const body = document.createElement("div");
  body.setAttribute("data-gm-results", "true");
  body.innerHTML = `
    <div data-gm-plots></div>
    <section data-model-details>
      <div data-validation-summary aria-label="Validation summary">${escapeHtml(validation.model)}<br>
        <span data-validation-rrse="${validation.rrse}">Validation RRSE ${score}</span><br>
        ${validation.training} training samples · ${validation.validation} validation samples
      </div>
      ${warning}
      ${table("data-gm-metrics", ["Metrics", "Values"], res.metric_rows)}
      <div class="result-equations">
        ${Object.keys(sections).length ? `<div role="tablist" aria-label="Model equation and transfer functions">
          <button type="button" role="tab" data-eq-tab="arx" aria-selected="true">ARX equation</button>
          ${Object.keys(sections).map(domain => `<button type="button" role="tab" data-eq-tab="${domain === "H(z)" ? "hz" : "hs"}"
            tabindex="-1" aria-selected="false">${escapeHtml(domain)}</button>`).join("")}</div>` : ""}
        <div data-gm-eq-box>${eqHtml}</div>
      </div>
      ${table("data-gm-err-table", res.err_rows[0], res.err_rows.slice(1))}
      <div class="result-file-actions">
        <button type="button" data-copy-latex>Copy LaTeX</button>
        <button type="button" data-export-md>Export report…</button>
        <button type="button" data-save-syspy>Save model…</button>
      </div>
      <button type="button" data-open-compare>Compare models…</button>
      <button type="button" data-open-offline>Automatic selection…</button>
      <button type="button" data-res-open-pareto>Pareto analysis…</button>
    </section>`;

  if (winner) {
    body.setAttribute(winner === "pareto" ? "data-pareto-diagnostics" : "data-offline-winner", "true");
    if (winner === "pareto") body.querySelector("[data-res-open-pareto]")?.remove();
    // Comparison belongs to the original fit in the bench worker.
    body.querySelectorAll("[data-open-compare], [data-open-offline]").forEach(button => button.remove());
  }
  const tabs = Array.from(body.querySelectorAll<HTMLButtonElement>("[data-eq-tab]"));
  const eqBox = body.querySelector<HTMLElement>("[data-gm-eq-box]")!;
  for (const [i, tab] of tabs.entries()) {
    tab.onclick = () => {
      for (const other of tabs) {
        other.setAttribute("aria-selected", String(other === tab));
        other.tabIndex = other === tab ? 0 : -1;
      }
      const part = sections[tab.textContent!.trim()];
      eqBox.innerHTML = part ? `<div>${escapeHtml(part.note)}</div>${part.latex ? renderLatex(strip(part.latex)) : ""}` : eqHtml;
    };
    tab.onkeydown = event => {
      const target = {ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i + tabs.length - 1) % tabs.length,
        Home: 0, End: tabs.length - 1}[event.key];
      if (target === undefined) return;
      event.preventDefault();
      tabs[target].focus();
      tabs[target].click();
    };
  }
  body.querySelector("[data-copy-latex]")!.addEventListener("click", async () => {
    try {
      const latex = equations.concat(Object.values(sections).flatMap(s => s.latex ? [s.latex] : []));
      await navigator.clipboard.writeText(latex.map(strip).join("\n"));
      ctx.setFooterStatus("Equation LaTeX copied to clipboard.");
    } catch {
      ctx.setFooterStatus("Clipboard unavailable. Select the equation to copy it manually.");
    }
  });
  body.querySelector("[data-export-md]")!.addEventListener("click", () => {
    downloadText("model_report.md", res.report_md || "", "text/markdown");
  });
  body.querySelector("[data-save-syspy]")!.addEventListener("click", () => {
    downloadBase64("model.syspy", res.syspy_b64);
  });
  body.querySelector("[data-open-compare]")?.addEventListener("click", () => openCompareDialog(ctx, body));
  body.querySelector("[data-open-offline]")?.addEventListener("click", () => openOfflineSearchDialog(ctx, res.recording));
  body.querySelector("[data-res-open-pareto]")?.addEventListener("click", () => phase7Handlers.openPareto?.(ctx, identCfg, res.recording));

  const plotsHost = body.querySelector<HTMLElement>("[data-gm-plots]")!;
  const autoVals: number[] = res.autocorr.values;
  const crossVals: number[] = res.crosscorr.values;
  const p1 = new PydaqPlotCanvas({
    title: "Validation — measured vs predicted (free run)", desktopAxes:true, releaseGrid:true,
    axisInsets:{left:48,top:4,right:7,bottom:48},
    xLabel: "Samples",
    yLabel: "y, ŷ",
    x: res.time_valid.map((_: number, i: number) => i),
    series: [
      { label: "Measured", data: res.y_valid, color: "#005452" },
      { label: "Predicted", data: res.yhat_valid, color: "#973909", dash: [5, 3] },
    ],
    height: 296, hideToolbar: true,
  });
  const p2 = new PydaqPlotCanvas({
    title: "Residues", desktopAxes:true, releaseGrid:true,
    axisInsets:{left:62,top:0,right:3,bottom:49},
    xLabel: "Lag",
    yLabel: "e²",
    x: autoVals.map((_, i) => i),
    series: [
      { label: "Autocorr", data: autoVals, color: "#005452" },
    ],
    shadedYBand: [-res.autocorr.conf, res.autocorr.conf],
    // Correlation bounds are [-1,1]. The first native Qt view has 2% padding.
    yRange: [-1.04, 1.04],
    hideToolbar: true,
    hideLegend: true,
    height: 294,
  });
  const p3 = new PydaqPlotCanvas({
    title: "Residues", desktopAxes:true, releaseGrid:true,
    axisInsets:{left:56,top:0,right:6,bottom:49},
    xLabel: "Lag",
    yLabel: "x₁e",
    x: crossVals.map((_, i) => i),
    series: [
      { label: "Cross-corr", data: crossVals, color: "#005452" },
    ],
    shadedYBand: [-res.crosscorr.conf, res.crosscorr.conf],
    // The second native view is initialized with Qt's maximum 10% padding.
    yRange: [-1.2, 1.2],
    hideToolbar: true,
    hideLegend: true,
    height: 294,
  });
  plots.push(p1, p2, p3);
  plotsHost.append(p1.element, p2.element, p3.element);
  const resizePlots = () => {
    // When the released two-column view has less vertical room, fit the canvases
    // to their plot rows instead of covering the x axes with the next row.
    const cramped = window.innerWidth > 980 && window.innerHeight < 680;
    plots.forEach((plot, index) => {
      const canvas = plot.getCanvas();
      if (!canvas) return;
      const normal = index === 0 ? 296 : 294;
      const room = plot.element.getBoundingClientRect().bottom - canvas.getBoundingClientRect().top;
      plot.setHeight(cramped ? Math.min(normal, room) : normal);
    });
  };
  const resultFrame = new ResizeObserver(resizePlots);

  const {dialog} = openPydaqDialog({
    breadcrumb: ["PYDAQ", "System Identification", winner === "pareto" ? "Pareto model" : winner ? "Best model" : "Results"],
    body,
    width: "1360px", height: "720px",
    footerLeft: '<button type="button" class="pydaq-btn" data-export-model-zip>Export recording…</button>',
    onClose: () => {
      resultFrame.disconnect();
      plots.forEach(p => p.destroy());
    },
  });
  dialog.classList.add("model-result-window");
  resultFrame.observe(plotsHost);
  dialog.querySelector("[data-export-model-zip]")!.addEventListener("click", async () => {
    downloadZip("system_identification", await ctx.runtime.engineCall("model_export", {recording: res.recording}));
  });
}

/* ============================================================================
   SYSTEM IDENTIFICATION MAIN FORM (1:1 match to arduino_system_identification.png)
   ============================================================================ */
export function renderGetModelView(pane: HTMLElement, ctx: ViewContext): void {
  const isArd = ctx.state.boardFamily === "arduino";
  const dev = deviceShortCode(ctx.state.boardFamily, ctx.state.device);
  const inOpts = isArd ? [...arduinoPins(ctx.state.device).analog] : NIDAQ_AI_INDICES.map((p) => `${dev}/${p}`);
  const outOpts = isArd ? [...arduinoPins(ctx.state.device).digital] : NIDAQ_AO_INDICES.map((p) => `${dev}/${p}`);
  if (modelPlant !== ctx.state.plantId) {
    modelPlant = ctx.state.plantId;
    const meta = PLANT_METADATA[ctx.state.plantId];
    identCfg.ts = meta.defaultTs;
    identCfg.duration = ctx.state.plantId === "rc_two_stage" ? 15 : Math.max(meta.recommendedDuration, 200 * meta.defaultTs);
  }
  if (!inOpts.includes(identCfg.inCh)) identCfg.inCh = inOpts[0];
  if (!outOpts.includes(identCfg.outCh)) identCfg.outCh = isArd ? "D3 (PWM)" : outOpts[0];

  pane.innerHTML = `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Signal routing</h3>
      <div class="pydaq-grid-2 identification-routing">
        <div class="pydaq-field">
          <label for="gm-in">Input channels</label>
          <select id="gm-in" class="pydaq-select" data-gm-in>
            ${inOpts.map((c) => `<option value="${c}" ${identCfg.inCh === c ? "selected" : ""}>${c}</option>`).join("")}
          </select>
        </div>
        <div class="pydaq-field">
          <label for="gm-out">Output channels</label>
          <select id="gm-out" class="pydaq-select" data-gm-out>
            ${outOpts.map((c) => `<option value="${c}" ${identCfg.outCh === c ? "selected" : ""}>${c}</option>`).join("")}
          </select>
        </div>
        <div class="pydaq-field">
          <label for="gm-exc">Excitation</label>
          <select id="gm-exc" class="pydaq-select" data-gm-excitation>
            ${EXCITATIONS.map(([k, l]) => `<option value="${k}" ${identCfg.excitation === k ? "selected" : ""}>${l}</option>`).join("")}
          </select>
        </div>
        ${
          isArd
            ? `<div class="pydaq-field">
                <label for="gm-adc">ADC profile · PYDAQ4</label>
                <select id="gm-adc" class="pydaq-select" data-gm-adc>
                  <option value="precision" ${ctx.state.adcProfile === "precision" ? "selected" : ""}>Maximum precision</option>
                  <option value="performance" ${ctx.state.adcProfile === "performance" ? "selected" : ""}>Maximum performance</option>
                </select>
              </div>`
            : `<div class="pydaq-field">
                <label for="gm-term">Terminal configuration</label>
                <select id="gm-term" class="pydaq-select" data-gm-term>
                  <option value="Diff" ${ctx.state.terminal === "Diff" ? "selected" : ""}>Diff</option>
                  <option value="RSE" ${ctx.state.terminal === "RSE" ? "selected" : ""}>RSE</option>
                  <option value="NRSE" ${ctx.state.terminal === "NRSE" ? "selected" : ""}>NRSE</option>
                </select>
              </div>`
        }
      </div>
      <div class="pydaq-grid-2 identification-buttons">
        <button type="button" class="pydaq-btn" data-open-exc-preview>Configure signal</button>
        <button type="button" class="pydaq-btn" data-open-model-settings>Model settings</button>
      </div>
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Sampling</h3>
      <div class="pydaq-grid-2 identification-routing">
        <div class="pydaq-field">
          <label for="gm-start">Start identification at (s)</label>
          <input id="gm-start" class="pydaq-input" data-gm-start type="text" inputmode="decimal" step="0.5" min="0" value="${identCfg.startAt}" />
        </div>
        <div class="pydaq-field">
          <label for="gm-ts">Sample period (s)</label>
          <input id="gm-ts" class="pydaq-input" data-gm-ts type="text" inputmode="decimal" step="0.01" min="0.002" value="${identCfg.ts}" />
        </div>
      </div>

      <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px">
        <div class="pydaq-row-inline identification-methods">
          <label class="pydaq-check"><input type="checkbox" data-gm-multiobj ${identCfg.multiobjective ? "checked" : ""} /> Multiobjective identification</label>
          <button type="button" class="pydaq-btn" data-open-pareto ${identCfg.multiobjective ? "" : "hidden disabled"}>Pareto settings...</button>
          <button type="button" class="pydaq-btn" data-open-static-sweep ${identCfg.multiobjective ? "" : "hidden disabled"}>Static sweep only</button>
        </div>
      </div>

      <div class="pydaq-grid-2 identification-routing" style="margin-top:10px">
        <div class="pydaq-field">
          <label for="gm-mode">Mode</label>
          <select id="gm-mode" class="pydaq-select" data-gm-mode>
            <option value="fixed" ${identCfg.mode === "fixed" ? "selected" : ""}>Fixed duration</option>
            <option value="live" ${identCfg.mode === "live" ? "selected" : ""}>Live identification</option>
          </select>
        </div>
        <div class="pydaq-field">
          <label for="gm-dur">Session duration (s)</label>
          <input id="gm-dur" class="pydaq-input" data-gm-dur type="text" inputmode="decimal" step="0.5" min="1" value="${identCfg.duration}" ${identCfg.mode === "live" ? "disabled" : ""} />
        </div>
      </div>
    </div>

    ${renderOutputSectionHtml(ctx.state, { idPrefix: "gm" })}
    <div data-gm-inline-err></div>
  `;

  let lastRangeRequest = "";
  let rangeValid = true;
  const checkParetoRange = () => {
    const err = pane.querySelector<HTMLElement>("[data-gm-inline-err]")!;
    if (!identCfg.multiobjective) {
      if (lastRangeRequest) err.textContent = "";
      lastRangeRequest = "";
      rangeValid = true;
      ctx.setCtaState("System Identification", false);
      return;
    }
    const setup = paretoSetup(ctx);
    const limits = setup.curve ? [Math.min(...setup.curve.u),Math.max(...setup.curve.u)]
      : [setup.low,setup.high].map(v => ctx.state.boardFamily === "arduino" ? Math.trunc(v / 5 * 255)*5/255 : v);
    const args = identificationArgs();
    const key = JSON.stringify([limits,args,ctx.state.device,ctx.state.plantId]);
    if (key === lastRangeRequest) return;
    lastRangeRequest = key;
    rangeValid = false;
    ctx.setCtaState("System Identification", true);
    const complete = (issue:string) => {
      if (lastRangeRequest !== key || !err.isConnected) return;
      rangeValid = !issue;
      err.textContent = issue;
      ctx.setCtaState("System Identification", !rangeValid);
    };
    void ctx.runtime.engineCall<[number,number]>("pareto_input_range",args).then(([low,high]) => {
      const range = (values:number[]) => values.map(v=>Number(v.toPrecision(6))).join("–");
      complete(low < limits[0]-1e-9 || high > limits[1]+1e-9 ?
        `The static range (${range(limits)} V) does not cover the applied excitation (${range([low,high])} V). Extend the static curve or reduce the excitation range.` : "");
    }).catch(error => complete(String(error)));
  };
  const syncSummary = () => {
    identCfg.inCh = pane.querySelector<HTMLSelectElement>("[data-gm-in]")!.value;
    identCfg.outCh = pane.querySelector<HTMLSelectElement>("[data-gm-out]")!.value;
    identCfg.excitation = pane.querySelector<HTMLSelectElement>("[data-gm-excitation]")!.value;
    identCfg.startAt = Math.max(0, Number(pane.querySelector<HTMLInputElement>("[data-gm-start]")!.value) || 0);
    identCfg.ts = Math.max(0.002, Number(pane.querySelector<HTMLInputElement>("[data-gm-ts]")!.value) || 0.05);
    identCfg.duration = Math.max(1.0, Number(pane.querySelector<HTMLInputElement>("[data-gm-dur]")!.value) || 10.0);
    identCfg.mode = pane.querySelector<HTMLSelectElement>("[data-gm-mode]")!.value as "fixed" | "live";
    identCfg.multiobjective = pane.querySelector<HTMLInputElement>("[data-gm-multiobj]")!.checked;

    pane.querySelector<HTMLInputElement>("[data-gm-dur]")!.disabled = identCfg.mode === "live";
    for(const button of pane.querySelectorAll<HTMLButtonElement>("[data-open-pareto],[data-open-static-sweep]")) {
      button.hidden=button.disabled=!identCfg.multiobjective ||
        (button.hasAttribute("data-open-static-sweep") && paretoSetup(ctx).source !== "sweep");
    }

    const automatic = identCfg.excitation==="prbs" && identCfg.automaticPrbs;
    const totalSamples = Math.max(10, Math.round(identCfg.duration / identCfg.ts));
    const nVal = Math.max(5, Math.round((totalSamples * identCfg.validPct) / 100));
    const nTrain = totalSamples - nVal;
    const maxLag = Math.max(identCfg.outLag, identCfg.inpLag);
    const basisTitle = BASES.find(([k]) => k === identCfg.basis)?.[1] ?? identCfg.basis;

    ctx.setSummary([
      { label: "Excitation", value: EXCITATIONS.find(([k]) => k === identCfg.excitation)?.[1] ?? identCfg.excitation },
      ...(identCfg.excitation === "prbs" && !automatic
        ? [{label:"Bits",value:`${identCfg.prbsBits} / Seed ${identCfg.prbsSeed}`}] : []),
      { label: "Levels", value: `${identCfg.aoMin} → ${identCfg.aoMax} V` },
      ...(identCfg.multiobjective ? [{label:"Multiobjective", value:paretoSetup(ctx).method.toUpperCase()},
        {label:"Weight combinations", value:String(identCfg.mode === "live" ? paretoSetup(ctx).preview : paretoSetup(ctx).count)}] : []),
      { label: "Estimator", value: identCfg.estimator },
      { label: "Model", value: `${identCfg.method.toUpperCase()} · ${identCfg.criterion.toUpperCase()} · ${basisTitle}` },
      ...(automatic && identCfg.duration/identCfg.ts>=50 ? [{label:"Automatic PRBS",value:`Up to ${identCfg.duration} s for the step and ${identCfg.duration} s for PRBS`}] : []),
      ...(identCfg.mode==="live" ? [{label:"Live window",value:`${identCfg.validPct}% validation target`}] :
        automatic ? [identCfg.autoSelect || identCfg.multiobjective ?
          {label:"Split",value:"60% train / 20% valid / 20% test (1 PRBS period)"} :
          {label:"Validation",value:`${identCfg.validPct}% chronological split (1 PRBS period)`}] :
        [{label:"Planned samples",value:`${nTrain} training / ${nVal} validation`},
         {label:"Validation",value:`${Math.max(1,nVal-maxLag)} forecasts after ${maxLag} initial samples`}]),
      { label: "Start identification at", value: `${identCfg.startAt} s` },
      { label: "Inputs", value: identCfg.inCh },
      { label: "Outputs", value: identCfg.outCh },
      { label: "Requested rate", value: formatRate(identCfg.ts) },
      { label: "Sample spacing", value: formatSpacing(identCfg.ts) },
      { label: "Duration", value: identCfg.mode === "live" ? "Live" : `${identCfg.duration} s` },
      { label: "Save to", value: ctx.state.saveData ? recordingDestination(ctx.state.savePath) : "Off" },
    ], identCfg.ts * 1000);
    checkParetoRange();
  };
  syncSummary();

  pane.querySelectorAll("input,select").forEach((el) => {
    if (el.hasAttribute("data-gm-adc") || el.hasAttribute("data-gm-term")) return;
    el.addEventListener("input", syncSummary);
    el.addEventListener("change", syncSummary);
  });
  pane.querySelector("[data-gm-adc]")?.addEventListener("change", (e) => {
    ctx.state.adcProfile = (e.target as HTMLSelectElement).value as "precision" | "performance";
    ctx.rerender();
  });
  pane.querySelector("[data-gm-term]")?.addEventListener("change", (e) => {
    ctx.state.terminal = (e.target as HTMLSelectElement).value as "Diff" | "RSE" | "NRSE";
    ctx.rerender();
  });
  bindOutputSectionEvents(pane, ctx, syncSummary);

  pane.querySelector("[data-open-exc-preview]")!.addEventListener("click", () => openConfigureSignalDialog(ctx));
  pane.querySelector("[data-open-model-settings]")!.addEventListener("click", () => openModelSettingsDialog(ctx));
  pane.querySelector("[data-open-pareto]")!.addEventListener("click", () => phase7Handlers.configurePareto?.(ctx, identCfg, syncSummary));
  pane.querySelector("[data-open-static-sweep]")!.addEventListener("click", () => phase7Handlers.openStaticSweep?.(ctx, identCfg));

  ctx.setFooterAction(async () => {
    syncSummary();
    if (!rangeValid) return;
    const save=ctx.state.saveData;
    const errHost = pane.querySelector<HTMLElement>("[data-gm-inline-err]")!;
    errHost.innerHTML = "";
    ctx.setFooterStatus(`Identifying ${identCfg.structure.toUpperCase()} model (${identCfg.method.toUpperCase()})…`);
    try {
      if (identCfg.multiobjective && !await phase7Handlers.preparePareto?.(ctx)) return;
      if (!pane.isConnected) return;
      const session = await prepareIdentificationSession(ctx);
      if (!session || !pane.isConnected) return;
      const {args,prbsNote} = session;
      if(identCfg.mode==="live"){
        phase7Handlers.openLive?.(ctx,identCfg,args,prbsNote);return;
      }
      ctx.setFooterStatus("Collecting identification data…");
      const offline = identCfg.autoSelect && !identCfg.multiobjective;
      const recording=await collectIdentification(pane,ctx,args,identCfg.multiobjective?"pareto":offline?"offline":"ordinary",save);
      if (!pane.isConnected) return;
      if (!recording) { ctx.setFooterStatus("Identification stopped. No model fitted."); return; }
      if (offline) {
        openOfflineSearchDialog(ctx,recording,args,false);
        ctx.setFooterStatus("Identification data collected.");
        return;
      }
      if (identCfg.multiobjective) {
        phase7Handlers.openPareto?.(ctx, identCfg, recording, true);
        ctx.setFooterStatus("Identification data collected.");
        return;
      }
      ctx.setFooterStatus("Fitting the collected samples…");
      const res = await ctx.runtime.engineCall("run_get_model", {...args,recording});
      // A completed fit belongs to the original view and bench, not the current workbench.
      if (!pane.isConnected) return;
      ctx.state.lastModel = res;
      ctx.state.modelHistory.push({
        id: ctx.state.modelHistory.length + 1,
        label: `#${ctx.state.modelHistory.length + 1} ${identCfg.method.toUpperCase()} (${identCfg.basis}, d=${identCfg.degree})`,
        metrics: res.metrics,
        equationLatex: res.equation_latex,
        timeValid: res.time_valid,
        yValid: res.y_valid,
        yhatValid: res.yhat_valid,
        settings: res.settings,
        syspyB64: res.syspy_b64,
      });
      openResultsDialog(ctx, res);
      sessionNotice("Session complete",[prbsNote,`${res.time_valid.length} validation samples`,"Model and recording in browser memory","Timing: simulated sample clock"]);
      ctx.setFooterStatus(`Identification complete (RRSE = ${res.metrics.rrse.toFixed(5)}).`);
    } catch (err) {
      if (!pane.isConnected) return;
      errHost.innerHTML = `<div class="pydaq-notice-warn">${escapeHtml(err instanceof Error ? err.message : String(err))}</div>`;
      ctx.setFooterStatus("Identification failed.", "alert");
    }
  });
}
