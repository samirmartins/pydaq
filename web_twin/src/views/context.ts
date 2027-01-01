import { chooseRecordingFolder, clearRecordingFolder } from "../utils/download";
import type { PydaqPlotCanvas } from "../components/plot_canvas";
import type { AppState, PlotMode, SummaryRow } from "../state";
import { escapeHtml } from "../utils/math";
import type { PyodideRuntimeClient } from "../worker/runtime_client";

export interface ViewContext {
  state: AppState;
  runtime: PyodideRuntimeClient;
  registerPlot: (plot: PydaqPlotCanvas) => PydaqPlotCanvas;
  setFooterStatus: (msg: string, role?: "status" | "alert") => void;
  setFooterAction: (fn: () => Promise<void> | void) => void;
  setCtaState: (label: string, disabled?: boolean, notice?: string) => void;
  setSummary: (rows: SummaryRow[], sampleSpacingMs?: number | null) => void;
  openBenchmark: () => void;
  openHardwareSetup: (device?:string) => void;
  rerender: () => void;
}

export function formatRate(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return "—";
  const hz = 1 / ts;
  if (hz >= 1000) return `${(hz / 1000).toFixed(2).replace(/\.00$/, "")} kHz`;
  return `${Number(hz.toPrecision(4))} Hz`;
}

export function formatSpacing(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return "—";
  const ms = ts * 1000;
  if (ms < 1) return `${Math.round(ts * 1e6)} us`;
  return `${Number(ms.toPrecision(4))} ms`;
}

export function renderSampleSpacingSvg(spacingMs: number): string {
  const safeMs = Number.isFinite(spacingMs) && spacingMs > 0 ? spacingMs : 1000;
  const fmt = (value: number) => {
    const rounded = Number(value.toPrecision(6));
    if (rounded >= 1e6) {
      const [mantissa, exponent] = rounded.toExponential(5).split("e+");
      return `${Number(mantissa)}e+${exponent.padStart(2, "0")}`;
    }
    return String(rounded);
  };
  const width = 265;
  const ticks = Array.from({ length: 9 }, (_, i) =>
    `<rect x="${Math.floor((i + 1) * width / 10) - 1}" width="2" height="20"/>`,
  ).join("");
  return `
    <div class="sample-spacing-block">
      <div class="sample-spacing-title">SAMPLE SPACING</div>
      <div class="sample-spacing-ruler">
        <svg viewBox="0 0 ${width} 21" preserveAspectRatio="none" shape-rendering="crispEdges"
             role="img" aria-label="Sample spacing ruler">
          <rect width="1" height="20"/>
          ${ticks}
          <rect x="${width - 1}" width="1" height="20"/>
          <rect y="20" width="${width}" height="1"/>
        </svg>
        <div class="sample-spacing-labels">
          <span>0</span><span>${fmt(safeMs * 5)}</span><span>${fmt(safeMs * 10)} ms</span>
        </div>
      </div>
    </div>
  `;
}

export function renderRecordingFields(state:AppState,prefix:string,showPath=true):string {
  return `
      <div class="pydaq-row">
        <span class="pydaq-label">Save data</span>
        <div class="pydaq-radio-group" role="radiogroup" aria-label="Save data">
          <label class="pydaq-radio"><input type="radio" name="${prefix}-save" value="yes" data-save-radio="yes" ${state.saveData ? "checked" : ""} /> Yes</label>
          <label class="pydaq-radio"><input type="radio" name="${prefix}-save" value="no" data-save-radio="no" ${!state.saveData ? "checked" : ""} /> No</label>
        </div>
      </div>
      ${
        showPath
          ? `<div class="pydaq-path-row"><label for="${prefix}-save-folder">Save folder</label>
              <input id="${prefix}-save-folder" type="text" class="pydaq-input" data-save-path value="${escapeHtml(state.savePath)}" aria-label="Save folder" title="Browse to save recording ZIPs in a folder. Without a selected folder, files use browser downloads." ${state.saveData ? "" : "disabled"} />
              <button type="button" class="pydaq-btn" data-browse-path ${state.saveData ? "" : "disabled"}>Browse</button>
            </div>`
          : ""
      }
  `;
}

export function renderOutputSectionHtml(
  state: AppState,
  opts: { idPrefix: string; showSavePath?: boolean; showPlotData?: boolean; sectionTitle?: string } = { idPrefix: "out" },
): string {
  const showPlot = opts.showPlotData !== false;
  const showPath = opts.showSavePath !== false;
  const title = opts.sectionTitle ?? "Output";
  const pm: PlotMode = state.plotMode;
  return `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">${escapeHtml(title)}</h3>
      ${
        showPlot
          ? `<div class="pydaq-row">
              <span class="pydaq-label">Plot data</span>
              <div class="pydaq-segment-group" role="group" aria-label="Plot data">
                <button type="button" class="pydaq-segment-btn" data-plot-mode="realtime" aria-pressed="${pm === "realtime"}">Real time</button>
                <button type="button" class="pydaq-segment-btn" data-plot-mode="end" aria-pressed="${pm === "end"}">At the end</button>
                <button type="button" class="pydaq-segment-btn" data-plot-mode="off" aria-pressed="${pm === "off"}">Off</button>
              </div>
            </div>`
          : ""
      }
      ${renderRecordingFields(state,opts.idPrefix,showPath)}
      ${
        showPlot && pm === "realtime"
          ? `<div class="pydaq-notice-warn">Real-time plots can affect timing. Select At the end for faster sampling.</div>`
          : ""
      }
    </div>
  `;
}

export function bindOutputSectionEvents(container: HTMLElement, ctx: ViewContext, onChange?: () => void): void {
  container.querySelectorAll<HTMLButtonElement>("[data-plot-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ctx.state.plotMode = btn.dataset.plotMode as PlotMode;
      ctx.rerender();
      onChange?.();
    });
  });
  container.querySelectorAll<HTMLInputElement>("[data-save-radio]").forEach((rad) => {
    rad.addEventListener("change", () => {
      ctx.state.saveData = rad.dataset.saveRadio === "yes";
      if (!ctx.state.saveData) clearRecordingFolder();
      ctx.rerender();
      onChange?.();
    });
  });
  container.querySelector<HTMLInputElement>("[data-save-path]")?.addEventListener("input", (e) => {
    clearRecordingFolder();
    ctx.state.savePath = (e.target as HTMLInputElement).value;
    onChange?.();
  });
  container.querySelector("[data-browse-path]")?.addEventListener("click", async () => {
    const name=await chooseRecordingFolder(message=>ctx.setFooterStatus(message));
    if(!name)return;
    ctx.state.savePath = name;
    ctx.rerender();
    onChange?.();
  });
}
