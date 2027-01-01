import { numericValue } from "../utils/decimal";
import { openPydaqDialog } from "../components/modal";
import type { ViewContext } from "./context";

type Curve = {u: number[]; y: number[]; gain?: number[]};
interface Preview {
  curve: Curve | null;
  validation: number[];
  agreement: {rmse: number; bias: number} | null;
}
const defaults = {
  method: "ails", source: "sweep", coefficients: [0, .5], points: 10,
  low: 0, high: 5, tolerance: .025, return_sweep: false, count: 10, preview: 5, gain: false, branch: "ascending",
  file: "", filename: "", measurements: "", measurementName: "", curve: null as Curve | null,
};
interface RangeFields {low:string; high:string; points:string}
const settings = new Map<string, typeof defaults>();
const ranges = new Map<string, Record<string,RangeFields>>();
const key = (ctx: ViewContext) => [ctx.state.plantId, ctx.state.device].join(":");

export function paretoSetup(ctx: ViewContext) {
  return settings.get(key(ctx)) ?? defaults;
}

export function reuseMeasuredBranch(ctx:ViewContext,branch:string,curve:Curve) {
  settings.set(key(ctx),{...paretoSetup(ctx),source:"stored",branch,curve});
}

export function configurePareto(ctx: ViewContext, input: string, allowSweep: boolean, excitation: [number,number] | undefined, onApply?: () => void) {
  const previous = paretoSetup(ctx);
  const body = document.createElement("div");
  body.dataset.paretoSetup = "true";
  const stored = ctx.state.lastStaticSweep;
  const field = (label: string, name: string, value: number, min: number, max: number, step = "1") =>
    `<label class="pydaq-field">${label}<input class="pydaq-input" ${step === "1" ? 'type="number"' : 'type="text" inputmode="decimal"'} data-${name}
     value="${value}" min="${min}" max="${max}" step="${step}" required></label>`;
  const picker = (key:string,placeholder:string,clear=false) =>
    `<span class="pareto-file-picker"><input class="pydaq-input" data-name-${key} readonly aria-label="${placeholder}" placeholder="${placeholder}">
      <button type="button" class="pydaq-btn" data-browse-${key}>Browse…</button>
      ${clear?'<button type="button" class="pydaq-btn" data-clear-measurements>Clear</button>':""}
      <input type="file" data-${key} hidden accept=".dat,.csv,.txt"></span>`;
  body.innerHTML = `
    <div class="pareto-fields">
      <label class="pydaq-field">Method<select class="pydaq-select" data-pareto-method>
        <option value="ails">AILS · estimate coefficients of one structure</option>
        <option value="merr">MERR · select term structures</option>
      </select></label>
      <label class="pydaq-field">Static curve<select class="pydaq-select" data-pareto-source>
        <option value="imported">Import static points</option>
        <option value="poly">Theoretical polynomial</option>
        <option value="theoretical">Virtual plant characteristic</option>
        ${allowSweep ? '<option value="sweep">Measure with an automatic static sweep</option>' : ""}
        ${stored ? '<option value="stored">Measured operating points</option>' : ""}
      </select></label>
      <div class="pydaq-field" data-for="imported"><span>Curve file</span>
        ${picker("pareto-file","Input, output and optional gain columns")}</div>
      <label class="pydaq-field" data-for="poly">Coefficients (ascending)
        <input class="pydaq-input" data-pareto-coeffs value="${previous.coefficients.join(", ")}"></label>
      <div class="pydaq-field" data-for="poly theoretical sweep"><span>Input range</span>
        <div class="pareto-input-range" role="group" aria-label="Input range">
          <label><input class="pydaq-input" type="text" inputmode="decimal" data-pareto-low aria-label="Input minimum in volts" value="${previous.low}" min="-10" max="10" step=".001"> V</label>
          <span>to</span>
          <label><input class="pydaq-input" type="text" inputmode="decimal" data-pareto-high aria-label="Input maximum in volts" value="${previous.high}" min="-10" max="10" step=".001"> V</label>
        </div></div>
    </div>
    <p data-setup-coverage></p><p data-setup-error role="alert"></p>
    <label class="pydaq-check"><input type="checkbox" data-setup-advanced>Advanced options</label>
    <div data-setup-options hidden>
      <div class="pareto-advanced-fields">
        <div class="pydaq-field" data-for="poly"><span>Validate with measurements</span>
          ${picker("setup-measurements","Optional measured points",true)}</div>
        <div data-for="poly theoretical sweep">${field("Operating points", "setup-points", previous.points, 4, 101)}</div>
        <div data-for="sweep">${field("Settling tolerance (V)", "setup-tolerance", previous.tolerance, .001, 2, ".001")}</div>
        <label data-for="sweep" class="pydaq-check"><input type="checkbox" data-setup-return>Return sweep</label>
        <label data-for="sweep stored">Curve for identification<select class="pydaq-select" data-setup-branch>
          <option value="ascending">Ascending</option><option value="descending">Descending</option>
        </select></label>
        <label class="pydaq-check" title="Use static gain error as a third objective."><input type="checkbox" data-pareto-gain>Include static gain</label>
        ${field("Offline weights", "setup-count", previous.count, 2, 10000)}
        <div ${allowSweep ? "" : "hidden"}>${field("Live preview weights", "setup-preview", previous.preview, 2, 10000)}</div>
      </div>
      <div data-setup-table style="max-height:150px;overflow:auto"></div>
    </div>`;
  const get = (name: string) => body.querySelector<HTMLInputElement>(`[data-${name}]`)!;
  const method = get("pareto-method"), source = get("pareto-source"), gain = get("pareto-gain");
  let retainedMeasurements=previous.measurements, measurementName=previous.measurementName;
  for(const [id,initial] of [["pareto-file",previous.filename],["setup-measurements",measurementName]]) {
    const file=get(id), display=get("name-"+id);
    display.value=initial;
    get("browse-"+id).onclick=()=>file.click();
    file.onchange=()=>{if(file.files?.length)display.value=file.files[0].name;};
  }
  get("clear-measurements").onclick=()=>{get("setup-measurements").value=get("name-setup-measurements").value="";
    retainedMeasurements=measurementName="";void refresh();};
  get("setup-advanced").onchange=()=>{get("setup-options").hidden=!get("setup-advanced").checked;};
  method.value = previous.method;
  source.value = settings.has(key(ctx)) ? previous.source : allowSweep ? "sweep" : "imported";
  const returnSweep = get("setup-return");
  returnSweep.checked = previous.return_sweep;
  if (!source.value) source.value = "imported";
  get("setup-branch").value = previous.branch;
  gain.checked = previous.gain;
  gain.onchange = () => {
    get("setup-count").value = gain.checked ? "21" : "10";
    void refresh();
  };
  const storedRanges={...ranges.get(key(ctx))};
  const captureRange=():RangeFields=>({low:get("pareto-low").value,high:get("pareto-high").value,points:get("setup-points").value});
  const restoreRange=(value:RangeFields)=>{
    get("pareto-low").value=value.low;get("pareto-high").value=value.high;get("setup-points").value=value.points;
  };
  let activeSource=source.value;
  const initialRange={low:String(defaults.low),high:String(defaults.high),points:String(defaults.points)};
  let revision = 0;
  const read = async (name: string, fallback: string) => get(name).files?.[0]?.text() ?? fallback;
  const refresh = async (close?: () => void) => {
    const token = ++revision;
    if(activeSource!==source.value) {
      storedRanges[activeSource]=captureRange();
      activeSource=source.value;
      restoreRange(storedRanges[activeSource]??initialRange);
    }
    get("setup-points").max=source.value==="sweep"?"61":"101";
    body.querySelectorAll<HTMLElement>("[data-for]").forEach(el => {
      el.style.display = el.dataset.for!.split(" ").includes(source.value) ? "" : "none";
    });
    gain.disabled = method.value !== "ails" || !["poly", "imported"].includes(source.value);
    if (gain.disabled && gain.checked) {
      gain.checked = false;
      get("setup-count").value = "10";
    }
    const direction = get("setup-branch");
    direction.disabled = source.value === "stored" ? !stored?.descending : !returnSweep.checked;
    if (direction.disabled) direction.value = "ascending";
    const error = get("setup-error");
    error.textContent = get("setup-coverage").textContent = get("setup-table").textContent = "";
    try {
      const branch = direction.value;
      const coefficients = get("pareto-coeffs").value.split(",").map(v => v.trim() ? Number(v) : NaN);
      if (source.value === "poly" && !coefficients.every(Number.isFinite)) throw Error("Enter finite coefficients.");
      const draft = {
        method: method.value, source: source.value, coefficients, gain: gain.checked, branch,
        tolerance: source.value === "sweep" ? numericValue(get("setup-tolerance")) : previous.tolerance,
        return_sweep: returnSweep.checked,
        low: numericValue(get("pareto-low")), high: numericValue(get("pareto-high")),
        points: get("setup-points").valueAsNumber, count: get("setup-count").valueAsNumber,
        preview: get("setup-preview").valueAsNumber, file: await read("pareto-file", previous.file),
        filename: get("pareto-file").files?.[0]?.name ?? previous.filename,
        measurements: await read("setup-measurements", retainedMeasurements),
        measurementName:get("setup-measurements").files?.[0]?.name ?? measurementName,
      };
      if (token !== revision) return;
      const {curve, validation, agreement} = await ctx.runtime.engineCall<Preview>("preview_pareto_setup", {
        ...draft, stored: stored?.[branch], input_channel: input, allow_sweep: allowSweep,
      });
      if (token !== revision) return;
      const fmt=(v:number)=>Number(v.toPrecision(8)).toString();
      const bounds=curve?[Math.min(...curve.u),Math.max(...curve.u)]:[draft.low,draft.high].map(v=>
        ctx.state.boardFamily==="arduino"?Math.trunc(v/5*255)*5/255:v);
      const covered=!excitation || (excitation[0]>=bounds[0]-1e-9 && excitation[1]<=bounds[1]+1e-9);
      const range=bounds.map(fmt).join("–")+" V", dynamic=excitation?.map(fmt).join("–")+" V";
      get("setup-coverage").textContent = !covered ? `The static range (${range}) does not cover the applied excitation (${dynamic}). Extend the static curve or reduce the excitation range.`
        : `${curve?.u.length ?? draft.points} operating points · ${range}` + (excitation?` · covers excitation (${dynamic})`:"") +
          (draft.method==="merr"?" · MERR interpolates static training points to match dynamic samples":"") +
          (agreement ? ` · RMSE ${agreement.rmse.toPrecision(4)} V · Bias ${agreement.bias.toPrecision(4)} V` : "");
      if (curve) get("setup-table").innerHTML = `<table class="data-table"><thead><tr>
        <th>#</th><th>Input (V)</th><th>Output (V)</th><th>Role</th>${curve.gain?"<th>Gain (V/V)</th>":""}</tr></thead>
        <tbody>${curve.u.map((u,i) => `<tr><td>${i+1}</td><td>${fmt(u)}</td>
          <td>${fmt(curve.y[i])}</td><td>${validation.includes(i) ? "Validation" : "Training"}</td>
          ${curve.gain?`<td>${fmt(curve.gain[i])}</td>`:""}</tr>`).join("")}</tbody></table>`;
      if (close) {
        storedRanges[activeSource]=captureRange();
        ranges.set(key(ctx),storedRanges);
        settings.set(key(ctx), {...draft, curve});
        close();
        onApply?.();
      }
    } catch (err) {
      if (token === revision) {
        const message=err instanceof Error ? err.message : String(err);
        get("setup-coverage").textContent=message;
        if(close) error.textContent=message;
      }
    }
  };
  body.oninput = e => {if(e.target !== get("setup-advanced")) void refresh();};
  const {dialog} = openPydaqDialog({
    breadcrumb: ["PYDAQ", "System Identification", "Multiobjective identification settings"],
    body, width: "540px", onClose: () => { revision++; },
    actions: [{label: "Cancel", onClick: close => close()},
      {label: "Apply", attr: "data-setup-apply", primary: true, onClick: close => void refresh(close)}],
  });
  dialog.classList.add("pareto-config");
  void refresh();
}
