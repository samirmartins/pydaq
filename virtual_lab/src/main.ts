import "uplot/dist/uPlot.min.css";
import "katex/dist/katex.min.css";
import "./styles/tokens.css";
import "./styles/compact_workbench.css";

import { closeBoardTools, openPydaqDialog, raiseTool } from "./components/modal";
import { PydaqPlotCanvas } from "./components/plot_canvas";
import { railIconSvg } from "./icons";
import { PLANT_METADATA, type PlantId } from "./sim/plants_fast";
import {
  ARDUINO_DEVICES,
  connectedDevices,
  createInitialState,
  deviceShortCode,
  benchWiring,
  measurementNoiseScale,
  nidaqTerminalOptions,
  NIDAQ_DEVICES,
  type OperationId,
  type SummaryRow,
} from "./state";
import { installDecimalFields, numericValue } from "./utils/decimal";
import { escapeHtml } from "./utils/math";
import { renderBenchBar, showStates } from "./views/bench_bar";
import { renderSampleSpacingSvg, type ViewContext } from "./views/context";
import { renderGetDataView, renderSendDataView, renderStepResponseView } from "./views/ops_acq";
import {
  NI_DRIVERS,
  renderBenchmarkView,
  renderDdcView,
  renderHardwareSetupView,
  renderLqrView,
  renderPidView,
} from "./views/ops_control_tools";
import { renderGetModelView } from "./views/ops_ident";
import { initPhase7Handlers } from "./views/ops_live_pareto";
import { PyodideRuntimeClient, type RuntimeStateEvent } from "./worker/runtime_client";

declare global {
  interface Window {
    __PYDAQ_VIRTUAL_LAB__?: {
      selfCheck: () => Promise<unknown>;
      engineCall: (method: string, args?: Record<string, unknown>) => Promise<unknown>;
      getLayer: () => number;
      getState: () => unknown;
    };
  }
}

const GUIDES: Record<OperationId, string> = {
  get: "data_acquisition", send: "signal_generation", step: "open_loop_experiment",
  model: "system_identification", pid: "pid_control", lqr: "lqr_control", ddc: "data_driven_control",
};

const OP_META: Record<OperationId, { title: string; defaultCta: string; group: "exp" | "ctl" }> = {
  get: { title: "Data Acquisition", defaultCta: "Start acquisition", group: "exp" },
  send: { title: "Signal Generation", defaultCta: "Signal Generation", group: "exp" },
  step: { title: "Open-Loop Experiment", defaultCta: "Open-Loop Experiment", group: "exp" },
  model: { title: "System Identification", defaultCta: "System Identification", group: "exp" },
  pid: { title: "PID Control", defaultCta: "Start hardware", group: "ctl" },
  lqr: { title: "LQR Control", defaultCta: "Start hardware", group: "ctl" },
  ddc: { title: "Data-Driven Control", defaultCta: "Open hardware", group: "ctl" },
};

const state = createInitialState();
const root = document.getElementById("app-root")!;
let activePlots: PydaqPlotCanvas[] = [];
let footerAction: (() => Promise<void> | void) | null = null;

function clearPlots(): void {
  for (const p of activePlots) p.destroy();
  activePlots = [];
}

function registerPlot(plot: PydaqPlotCanvas): PydaqPlotCanvas {
  activePlots.push(plot);
  return plot;
}

const runtime = new PyodideRuntimeClient((evt: RuntimeStateEvent) => {
  state.runtimeLayer = evt.layer;
  state.runtimeStage = evt.stage;
  state.runtimeMessage = evt.message;
  const splash = root.querySelector<HTMLElement>(".vlab-splash");
  if (splash) {
    if (evt.stage === "ready") {
      renderApp();
      root.querySelector<HTMLElement>("#experiment")?.focus({ preventScroll: true });
      // A cache is optional; a valid online session must not wait for installation.
      if ("serviceWorker" in navigator && !navigator.serviceWorker.controller) {
        void navigator.serviceWorker.register(new URL("../offline-worker.js", import.meta.url), {
          updateViaCache: "none",
        }).catch(() => {});
      }
      return;
    }
    const wasFailed = splash.dataset.runtimeStage === "error";
    const failed = evt.stage === "error";
    splash.dataset.runtimeStage = evt.stage;
    const progress = splash.querySelector("progress")!;
    progress.hidden = failed;
    progress.value = evt.completed ?? 0;
    const message = splash.querySelector<HTMLElement>("[data-startup-message]")!;
    message.setAttribute("role", failed ? "alert" : "status");
    message.textContent = failed ? "PYDAQ could not start. Check your connection and try again." : evt.message;
    const retry = splash.querySelector<HTMLButtonElement>("[data-runtime-retry]")!;
    retry.hidden = !failed;
    if (failed && !wasFailed) retry.focus({ preventScroll: true });
    return;
  }
  const retry = document.querySelector<HTMLButtonElement>("[data-runtime-retry]");
  if (retry) retry.hidden = evt.stage !== "error";
  const pill = document.querySelector<HTMLElement>("[data-runtime-status]");
  if (pill) {
    pill.textContent = evt.message;
    pill.title = evt.detail || evt.message;
    pill.dataset.runtimeLayer = String(evt.layer);
    pill.dataset.runtimeStage = evt.stage;
  }
}, state, () => {
  const code = deviceShortCode(state.boardFamily, state.device);
  return {
    wiring: benchWiring(state),
    plant: state.plantId, family: state.boardFamily, fault: state.boardFault, noise_scale: measurementNoiseScale(state),
    options: state.boardFamily === "arduino"
      ? { port: code, adc_profile: state.adcProfile }
      : { device: code, resolution_bits: state.resolutionBits, terminal: state.terminal },
  };
});

function simulatedControls(): boolean {
  return Boolean(document.querySelector(
    '[data-pid-mode="simulation"][aria-pressed="true"],[data-lqr-mode="simulation"][aria-pressed="true"],[data-ddc-mode="simulation"][aria-pressed="true"]'));
}

function updateSummaryDom(): void {
  const simulation = simulatedControls();
  document.querySelector<HTMLElement>("[data-pydaq-shell]")?.toggleAttribute("data-simulation", simulation);
  const device = document.querySelector<HTMLElement>(".summary-device");
  if (device) device.textContent = simulation ? "Simulation" : state.device;
  const listEl = document.querySelector<HTMLElement>("[data-summary-list]");
  if (listEl) {
    const rows = simulation
      ? [{label:"Hardware inactive",value:""}, ...state.summaryRows.filter(r => r.label !== "Inputs" && r.label !== "Outputs")]
      : state.summaryRows;
    listEl.innerHTML = rows
      .map((r) => `<div class="summary-item"><span>${escapeHtml(r.label)}</span> <strong>${escapeHtml(r.value)}</strong></div>`)
      .join("");
  }
  const spacingHost = document.querySelector<HTMLElement>("[data-summary-spacing]");
  if (spacingHost) {
    spacingHost.innerHTML =
      state.activeOp === "get" && state.sampleSpacingMs !== null
        ? renderSampleSpacingSvg(state.sampleSpacingMs)
        : "";
  }
}

let pendingAction = false;
function updateFooterDom(role: "status" | "alert" = "status"): void {
  const left = document.querySelector<HTMLElement>("[data-footer-status]");
  if (left) {
    const fam = state.boardFamily === "arduino" ? "Arduino" : "NI-DAQ";
    left.setAttribute("role", role);
    left.textContent = state.footerNotice || `${fam}  /  ${simulatedControls() ? "Simulation" : state.device}`;
  }
  const cta = document.querySelector<HTMLButtonElement>("[data-footer-cta]");
  if (cta) {
    cta.textContent = state.ctaLabel;
    cta.disabled = pendingAction || state.ctaDisabled;
  }
}

function makeViewContext(): ViewContext {
  return {
    state,
    runtime,
    registerPlot,
    setFooterStatus: (msg, role) => {
      state.footerNotice = msg;
      updateFooterDom(role);
    },
    setFooterAction: (fn) => {
      footerAction = fn;
    },
    setCtaState: (label: string, disabled = false, notice = "") => {
      state.ctaLabel = label;
      state.ctaDisabled = disabled;
      state.footerNotice = notice;
      updateFooterDom();
    },
    setSummary: (rows: SummaryRow[], sampleSpacingMs: number | null = null) => {
      state.summaryRows = rows;
      state.sampleSpacingMs = sampleSpacingMs;
      updateSummaryDom();
    },
    openBenchmark: () => openToolDialog("benchmark"),
    openHardwareSetup: (device) => openToolDialog("hardware",device),
    rerender: () => renderApp(),
  };
}

function openToolDialog(tool: "benchmark" | "hardware",device?:string): void {
  const ctx = makeViewContext();
  if (!device && (tool === "benchmark" || state.boardFamily === "nidaq") && raiseTool(tool)) return;
  const host = document.createElement("div");
  if (tool === "benchmark") {
    let buttons: HTMLElement;
    const handles = renderBenchmarkView(host, ctx, (ready, running) => {
      buttons.querySelector<HTMLButtonElement>("[data-bm-copy]")!.disabled = !ready;
      buttons.querySelector<HTMLButtonElement>("[data-bm-cancel]")!.disabled = !running;
      buttons.querySelector<HTMLButtonElement>("[data-bench-start]")!.disabled = running;
    });
    const { dialog } = openPydaqDialog({
      tool,
      onClose: handles.cancel,
      breadcrumb: ["PYDAQ", "Performance Benchmark", state.boardFamily === "arduino" ? "Arduino" : "NI-DAQ"],
      body: host,
      sidebar: `
        <div class="dialog-side-heading">WHAT IT MEASURES</div>
        <p>Acquisition: virtual scans per second, constrained by the modeled ADC limit where available.</p>
        <p>Control: measured virtual read, compute and write cycles. The suggested period is not a hardware calibration.</p>
        <p>Cancel stops the simulation. No hardware is accessed.</p>
      `,
      width: "980px",
      height: "680px",
      sidebarWidth: "252px",
      actions: [
        { label: "Close", onClick: (c) => c() },
        { label: "Copy report", disabled: true, attr: "data-bm-copy", onClick: () => handles.copyReport() },
        { label: "Cancel", disabled: true, attr: "data-bm-cancel", onClick: () => handles.cancel() },
        { label: "Start", primary: true, attr: "data-bench-start", onClick: () => { void handles.start(); } },
      ],
    });
    dialog.classList.add("benchmark-release-window");
    buttons = dialog;
    return;
  }

  const isNidaq = state.boardFamily === "nidaq";
  const selectedDevice=device??state.device;
  const sidebar = document.createElement("div");
  sidebar.innerHTML = isNidaq
    ? `<div class="dialog-side-heading">DEVICE STATUS</div><p><strong data-device-target>${escapeHtml(state.device)}</strong></p>
       <p>NI-DAQ hardware uses NI-DAQmx drivers. Check device tests the virtual board only.</p>`
    : `<div class="dialog-side-heading">UPLOAD TARGET</div><p><strong data-device-target>${escapeHtml(deviceShortCode(state.boardFamily,selectedDevice))}</strong></p>
       <p data-target-model>Auto-detect on upload or choose a model.</p>`;
  const hwHandles = renderHardwareSetupView(host, ctx, sidebar, updateFirmwareStatus,selectedDevice);
  const {dialog}=openPydaqDialog({
    // Released Arduino firmware management blocks the entire workbench.
    // NI-DAQ's separate virtual diagnostics remains an independent tool.
    tool: isNidaq && !device ? tool : undefined,
    beforeClose: async () => !hwHandles.busy(),
    onClose: updateFirmwareStatus,
    breadcrumb: ["PYDAQ", "Hardware Setup", isNidaq ? "NI-DAQ" : "Arduino"],
    body: host,
    sidebar,
    width: "920px",
    height: "540px",
    sidebarWidth: "252px",
    actions: isNidaq
      ? [{ label: "Close", primary: true, attr:"data-hw-close", onClick: c => c() }]
      : [
          { label: "Close", attr:"data-hw-close", onClick: c => c() },
          { label: "Upload firmware", primary: true, attr: "data-hw-upload",
            onClick: close => { if(hwHandles.finished())close();else void hwHandles.upload(); } },
        ],
  });
  dialog.classList.add("hardware-release-window");
  if(!isNidaq)dialog.setAttribute("aria-label","PyDAQ - Firmware Manager");
}

function renderActiveOperation(pane: HTMLElement): void {
  const ctx = makeViewContext();
  state.ctaLabel = OP_META[state.activeOp].defaultCta;
  state.ctaDisabled = false;
  state.footerNotice = "";
  footerAction = null;

  if (state.activeOp === "get") renderGetDataView(pane, ctx);
  else if (state.activeOp === "send") renderSendDataView(pane, ctx);
  else if (state.activeOp === "step") renderStepResponseView(pane, ctx);
  else if (state.activeOp === "model") renderGetModelView(pane, ctx);
  else if (state.activeOp === "pid") renderPidView(pane, ctx);
  else if (state.activeOp === "lqr") renderLqrView(pane, ctx);
  else renderDdcView(pane, ctx);

  updateSummaryDom();
  updateFooterDom();
}

function updateFirmwareStatus(): void {
  const button = document.querySelector("button[data-summary-hw-btn]");
  if (!button) return;
  button.className = "summary-hw-btn " + (state.verifiedFirmware ? "verified" : "pending");
  button.textContent = state.verifiedFirmware ? `Hardware Setup · ${state.verifiedFirmware} verified` : "Hardware Setup · Check firmware";
}

function renderApp(): void {
  const controlOperation = ["pid", "lqr", "ddc"].includes(state.activeOp);
  if (controlOperation && state.boardFamily === "nidaq" &&
      !nidaqTerminalOptions(deviceShortCode("nidaq", state.device)).includes(state.terminal)) {
    state.terminal = "Diff";
  }
  clearPlots();
  const devices = connectedDevices(state);
  if (!devices.includes(state.device)) state.device = devices[0];

  root.innerHTML = `
    <main class="workbench-stage" id="experiment" tabindex="-1">
      <div class="pydaq-shell" data-pydaq-shell>
        <nav class="pydaq-rail" aria-label="PYDAQ Operations">
          <a class="pydaq-rail-logo" href="https://pydaq.org/" target="_blank" rel="noopener noreferrer" aria-label="PYDAQ website">
            <img src="./assets/workbench-logo.png" alt="PYDAQ" />
          </a>

          <div class="pydaq-rail-group">Experiments</div>
          ${(["get", "send", "step", "model"] as OperationId[])
            .map(
              (op) =>
                `<button type="button" class="pydaq-rail-btn" data-nav-op="${op}" aria-current="${state.activeOp === op ? "page" : "false"}">${railIconSvg(op)}<span>${OP_META[op].title}</span></button>`,
            )
            .join("")}

          <div class="pydaq-rail-group">Control</div>
          ${(["pid", "lqr", "ddc"] as OperationId[])
            .map(
              (op) =>
                `<button type="button" class="pydaq-rail-btn" data-nav-op="${op}" aria-current="${state.activeOp === op ? "page" : "false"}">${railIconSvg(op)}<span>${OP_META[op].title}</span></button>`,
            )
            .join("")}

          <div class="pydaq-rail-group">Tools</div>
          <button type="button" class="pydaq-rail-btn" data-tool-btn="benchmark">${railIconSvg("benchmark")}<span>Performance Benchmark</span></button>
          ${state.boardFamily==="nidaq"
            ? `<a class="pydaq-rail-btn" data-tool-btn="hardware" href="${NI_DRIVERS}" target="_blank" rel="noopener noreferrer">${railIconSvg("hardware")}<span>Hardware Setup</span></a>`
            : `<button type="button" class="pydaq-rail-btn" data-tool-btn="hardware">${railIconSvg("hardware")}<span>Hardware Setup</span></button>`}
          <a class="pydaq-rail-btn" data-tool-btn="docs" href="https://pydaq.org/" target="_blank" rel="noopener noreferrer">${railIconSvg("docs")}<span>Documentation</span></a>
          <div class="rail-lab-links">
            <a class="pydaq-rail-btn bench-jump" href="#virtual-lab">Virtual lab bench <span aria-hidden="true">↘</span></a>
            <a class="pydaq-rail-btn bench-reference-jump" href="#virtual-lab">Experiments &amp; Plant Reference</a>
          </div>
        </nav>

        <section class="pydaq-workspace">
          <header class="pydaq-header">
            <h2 class="pydaq-header-title">${OP_META[state.activeOp].title}</h2>
            <div class="pydaq-header-controls">
              <select class="pydaq-select pydaq-header-select" data-family-select aria-label="Device family">
                <option value="arduino" ${state.boardFamily === "arduino" ? "selected" : ""}>Arduino</option>
                <option value="nidaq" ${state.boardFamily === "nidaq" ? "selected" : ""}>NI-DAQ</option>
              </select>
              <select class="pydaq-select pydaq-header-select" data-device-select aria-label="Device">
                ${devices.map((d) => `<option value="${escapeHtml(d)}" ${d === state.device ? "selected" : ""}>${escapeHtml(d)}</option>`).join("")}
              </select>
              <button type="button" class="pydaq-btn" data-refresh-devices>Refresh</button>
              ${state.boardFamily==="nidaq"
                ? `<a class="pydaq-btn compact-hw-btn" data-compact-hw href="${NI_DRIVERS}" target="_blank" rel="noopener noreferrer">NI-DAQmx</a>`
                : '<button type="button" class="pydaq-btn compact-hw-btn" data-compact-hw>Hardware Setup</button>'}
              <a class="pydaq-btn" data-help-btn target="_blank" rel="noopener noreferrer"
                 href="https://pydaq.org/${GUIDES[state.activeOp]}_${state.boardFamily}/">Help</a>
            </div>
          </header>

          <div class="pydaq-body">
            <div class="pydaq-form-pane" data-form-pane data-experiment="${state.activeOp}"></div>
            <aside class="pydaq-summary-pane" aria-label="Session summary">
              <div class="summary-scroll" data-summary-scroll role="region" tabindex="0" aria-label="Summary details">
                <h3 class="summary-heading">SESSION SUMMARY</h3>
                <div class="summary-device">${escapeHtml(state.device)}</div>
                <div class="summary-list" data-summary-list></div>
                <div data-summary-spacing></div>
              </div>
              ${state.boardFamily === "nidaq"
                ? `<a class="summary-hw-btn nidaq" href="${NI_DRIVERS}" data-summary-hw-btn target="_blank" rel="noopener noreferrer">NI-DAQmx drivers ↗</a>`
                : '<button type="button" class="summary-hw-btn" data-summary-hw-btn></button>'}
            </aside>
          </div>
        </section>

        <footer class="pydaq-footer">
          <span class="pydaq-footer-left" data-footer-status></span>
          <button type="button" class="pydaq-btn-primary" data-footer-cta>${OP_META[state.activeOp].defaultCta}</button>
        </footer>
      </div>
    </main>
    <section id="virtual-lab" tabindex="-1" class="bench-bar" data-bench-bar aria-label="Virtual Lab Bench"></section>
  `;

  renderBenchBar(root.querySelector<HTMLElement>("[data-bench-bar]")!, state, {
    experiments: Object.entries(OP_META).map(([id, op]) => ({ id: id as OperationId, title: op.title })),
    onSelectExperiment: (id: OperationId) => {
      state.activeOp = id;
      renderApp();
      document.getElementById("experiment")?.focus();
    },
    onSelectPlant: (id: PlantId) => {
      state.plantId = id;
      state.physical = undefined;
      state.lastStep = state.lastModel = state.lastStaticSweep = null;
      renderApp();
    },
    onInventoryChange: () => {
      closeBoardTools();
      if (!connectedDevices(state).includes(state.device)) {
        state.device = connectedDevices(state)[0];
        state.verifiedFirmware = state.boardFault = state.lastStep = state.lastModel = state.lastStaticSweep = null;
      }
      renderApp();
    },
    onResetPlant: () => {
      state.lastStep = state.lastModel = state.lastStaticSweep = null;
      showStates(state);
      if (state.runtimeLayer >= 1) void runtime.engineCall("reset_plant");
      state.footerNotice = `Reset ${PLANT_METADATA[state.plantId].shortName} to equilibrium.`;
      updateFooterDom();
    },
  });

  root.querySelectorAll<HTMLButtonElement>("[data-nav-op]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeOp = btn.dataset.navOp as OperationId;
      renderApp();
    });
  });

  root.querySelectorAll<HTMLButtonElement>("button[data-tool-btn]").forEach((btn) => {
    btn.addEventListener("click", () => openToolDialog(btn.dataset.toolBtn as "benchmark" | "hardware"));
  });

  root.querySelector<HTMLSelectElement>("[data-family-select]")!.addEventListener("change", (evt) => {
    closeBoardTools();
    state.boardFamily = (evt.target as HTMLSelectElement).value as "arduino" | "nidaq";
    state.device = state.boardFamily === "arduino" ? ARDUINO_DEVICES[0] : NIDAQ_DEVICES[0];
    state.resolutionBits = state.device.includes("6211") ? 16 : 12;
    state.verifiedFirmware = state.boardFault = state.lastStep = state.lastModel = state.lastStaticSweep = null;
    renderApp();
  });

  root.querySelector<HTMLSelectElement>("[data-device-select]")!.addEventListener("change", (evt) => {
    closeBoardTools();
    state.device = (evt.target as HTMLSelectElement).value;
    state.resolutionBits = state.device.includes("6211") ? 16 : 12;
    state.verifiedFirmware = state.boardFault = state.lastStep = state.lastModel = state.lastStaticSweep = null;
    renderApp();
  });

  root.querySelector("[data-runtime-retry]")!.addEventListener("click", () => runtime.restart());
  root.querySelector("[data-refresh-devices]")!.addEventListener("click", () => {
    state.verifiedFirmware = null;
    updateFirmwareStatus();
    state.footerNotice = `Refreshed ${state.boardFamily === "arduino" ? "serial ports" : "NI-DAQ devices"}.`;
    updateFooterDom();
  });

  root.querySelector("[data-virtual-diagnostics]")?.addEventListener("click",()=>openToolDialog("hardware"));
  root.querySelector("button[data-compact-hw]")?.addEventListener("click", () => openToolDialog("hardware"));
  updateFirmwareStatus();
  root.querySelector("[data-hw-fault]")!.addEventListener("change", updateFirmwareStatus);
  root.querySelector("button[data-summary-hw-btn]")?.addEventListener("click", () => {
    openToolDialog("hardware");
  });

  renderActiveOperation(root.querySelector<HTMLElement>("[data-form-pane]")!);
  const start = root.querySelector<HTMLButtonElement>("[data-footer-cta]")!;
  start.disabled = pendingAction || state.ctaDisabled;
  start.addEventListener("click", async () => {
    if (!footerAction || state.ctaDisabled || pendingAction) return;
    const timing = root.querySelectorAll<HTMLInputElement>(
      '[data-form-pane] input:is([id$="-ts"], [id$="-dur"], [id$="-duration"]):enabled');
    for (const input of timing) {
      if (!input.getClientRects().length) continue;
      if (!Number.isFinite(numericValue(input)) || !input.validity.valid) {
        const label = input.labels?.[0]?.textContent?.trim() || "Timing";
        state.footerNotice = `${label} requires a valid number${input.min ? " ≥ " + input.min : ""}.`;
        updateFooterDom("alert");
        input.focus();
        return;
      }
    }
    pendingAction = true;
    start.dataset.workbenchActionPending="";
    start.disabled = true;
    try {
      await footerAction();
    } catch (err) {
      state.footerNotice = String(err);
      updateFooterDom("alert");
    } finally {
      pendingAction = false;
      const button = root.querySelector<HTMLButtonElement>("[data-footer-cta]");
      if (button) button.disabled = state.ctaDisabled;
      delete start.dataset.workbenchActionPending;
      start.dispatchEvent(new Event("workbench-action-settled"));
    }
  });
}

installDecimalFields();
initPhase7Handlers();
root.querySelector("[data-runtime-retry]")!.addEventListener("click", () => runtime.restart());

window.__PYDAQ_VIRTUAL_LAB__ = {
  selfCheck: () => runtime.call("self_check"),
  engineCall: (method, args = {}) => runtime.engineCall(method, args),
  getLayer: () => runtime.layer,
  getState: () => ({ ...state }),
};
