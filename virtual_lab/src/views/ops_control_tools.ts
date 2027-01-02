import { recordingDestination } from "../utils/download";
import { numericValue } from "../utils/decimal";
import { mountDesignFields, modelExpression } from "./ddc_workbench";
import { editCyclePrbs } from "./ddc_signal";
import { openSourceEditor, sources, type SignalPreview, type SourceParams } from "./signal_source";
import { editController } from "./ddc_settings";
import { designPrbs } from "./prbs_design";
import { showStates } from "./bench_bar";
import { installPlotWindowActions } from "../components/plot_window_actions";
import { bindChannelPicker } from "../components/channel_picker";
import { closeTool, openPydaqDialog, raiseTool } from "../components/modal";
import { PydaqMultiPlot, PydaqPlotCanvas, type PlotOptions } from "../components/plot_canvas";
import { PLANT_METADATA, type BoardFamily, type PlantId } from "../sim/plants_fast";
import {
  arduinoPins,
  benchWiring,
  connectedDevices,
  LQR_DEFAULT_B,
  deviceShortCode,
  nidaqInputPins,
  nidaqTerminalOptions,
  NIDAQ_AO_INDICES,
} from "../state";
import { downloadZip, type ArchiveDelivery } from "../utils/download";
import { escapeHtml } from "../utils/math";
import { driveOutput, deferredOutput, type OutputHeader } from "../components/clocked_output";
import { sampleClock } from "../utils/stream_plot";
import {
  bindOutputSectionEvents,
  formatRate,
  formatSpacing,
  renderOutputSectionHtml, renderRecordingFields,
  type ViewContext,
} from "./context";

/* ============================================================================
   5. PID CONTROL (1:1 match to arduino_pid_control.png)
   ============================================================================ */
function controlTerminalRow(ctx: ViewContext, mode: string, id: string): string {
  if (ctx.state.boardFamily !== "nidaq" || mode !== "hardware") return "";
  const device = deviceShortCode("nidaq", ctx.state.device);
  return `
    <div class="pydaq-row" data-control-terminal-row>
      <label class="pydaq-label" for="${id}-terminal">Terminal configuration</label>
      <select class="pydaq-select" id="${id}-terminal" data-control-terminal>
        ${nidaqTerminalOptions(device).map(terminal =>
          `<option${terminal === ctx.state.terminal ? " selected" : ""}>${terminal}</option>`).join("")}
      </select>
    </div>`;
}

function bindControlTerminal(pane: HTMLElement, ctx: ViewContext): void {
  const terminal = pane.querySelector<HTMLSelectElement>("[data-control-terminal]");
  terminal?.addEventListener("change", () => {
    ctx.state.terminal = terminal.value as typeof ctx.state.terminal;
    ctx.rerender();
  });
}

const pidCfg = {
  plant: "",
  mode: "hardware" as "hardware" | "simulation",
  numerator: "1",
  denominator: "1*s+0.2",
  inCh: "A0",
  outCh: "D3",
  setpoint: 2.5,
  unit: "Voltage (V)",
  customUnit: "", voltageToUnit:"1*x", unitToVoltage:"1*x",
  ts: 0.05,
  type: "P" as "P" | "PI" | "PD" | "PID",
  kp: 1,
  ki: 0,
  kd: 0,
};

function pidFormula(type: string, kp: number, ki: number, kd: number): string {
  if (type === "P") return `${kp}`;
  if (type === "PD") return String(kp) + " + " + kd + "s";
  if (type === "PI") return `${kp} + ${ki}/s`;
  return `${kp} + ${ki}/s + ${kd}s`;
}

export function renderPidView(pane: HTMLElement, ctx: ViewContext): void {
  if (pidCfg.plant !== ctx.state.plantId) {
    pidCfg.plant = ctx.state.plantId;
    pidCfg.ts = PLANT_METADATA[ctx.state.plantId].defaultTs;
  }
  const isArd = ctx.state.boardFamily === "arduino";
  const sensorUnit = ctx.state.plantId === "thermal_rig" ? "Temperature (C)" :
    ctx.state.plantId === "dc_motor" ? "Speed (rpm)" : "";
  if (!["Voltage (V)","Temperature (°C)","Other",sensorUnit].includes(pidCfg.unit)) pidCfg.unit = "Voltage (V)";
  const calibrated = () => pidCfg.unit==="Other" || pidCfg.unit==="Temperature (°C)";
  const displayUnit = () => pidCfg.unit === "Other" ? pidCfg.customUnit.trim() || "Voltage (V)" : pidCfg.unit;
  const dev = deviceShortCode(ctx.state.boardFamily, ctx.state.device);
  const inOpts = isArd ? [...arduinoPins(ctx.state.device).analog] : nidaqInputPins(dev, ctx.state.terminal);
  const outOpts = isArd ? [...arduinoPins(ctx.state.device).pwm] : NIDAQ_AO_INDICES.map((p) => `${dev}/${p}`);
  if (!inOpts.includes(pidCfg.inCh)) pidCfg.inCh = inOpts[0];
  if (!outOpts.includes(pidCfg.outCh)) pidCfg.outCh = outOpts[0];

  pane.innerHTML = `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Operating mode</h3>
      <div class="pydaq-row">
        <span class="pydaq-label">Mode</span>
        <div class="pydaq-segment-group" role="group" aria-label="PID mode">
          <button type="button" class="pydaq-segment-btn" data-pid-mode="hardware" aria-pressed="${pidCfg.mode === "hardware"}">Hardware</button>
          <button type="button" class="pydaq-segment-btn" data-pid-mode="simulation" aria-pressed="${pidCfg.mode === "simulation"}">Simulation</button>
        </div>
      </div>
      <div class="pydaq-row" ${pidCfg.mode === "simulation" ? 'style="display:none"' : ""}>
        <label class="pydaq-label" for="pid-in">Input channels</label>
        <select id="pid-in" class="pydaq-select" data-pid-in>
          ${inOpts.map((c) => `<option value="${c}" ${pidCfg.inCh === c ? "selected" : ""}>${c}</option>`).join("")}
        </select>
      </div>
      <div class="pydaq-row" ${pidCfg.mode === "simulation" ? 'style="display:none"' : ""}>
        <label class="pydaq-label" for="pid-out">Output channels</label>
        <select id="pid-out" class="pydaq-select" data-pid-out>
          ${outOpts.map((c) => `<option value="${c}" ${pidCfg.outCh === c ? "selected" : ""}>${c}</option>`).join("")}
        </select>
      </div>
      ${controlTerminalRow(ctx, pidCfg.mode, "pid")}
      ${pidCfg.mode === "simulation" ? `<div class="pydaq-row">
        <span class="pydaq-label">System equation</span>
        <div class="pid-polynomial-row">
          <label for="pid-num">Numerator</label><input class="pydaq-input" id="pid-num" data-pid-num />
          <label for="pid-den">Denominator</label><input class="pydaq-input" id="pid-den" data-pid-den />
        </div>
      </div>` : ""}
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Reference and timing</h3>
      <div class="pydaq-row">
        <label class="pydaq-label" for="pid-sp">Setpoint</label>
        <div class="pydaq-grid-2">
          <input id="pid-sp" class="pydaq-input" data-pid-sp type="text" inputmode="decimal" step="0.2" value="${pidCfg.setpoint}" />
          <select class="pydaq-select" data-pid-unit aria-label="Setpoint unit">
            <option value="Voltage (V)" ${pidCfg.unit === "Voltage (V)" ? "selected" : ""}>Voltage (V)</option>
            <option value="Temperature (°C)" ${pidCfg.unit==="Temperature (°C)" ? "selected" : ""}>Temperature (°C)</option>
            <option value="Other" ${pidCfg.unit==="Other" ? "selected" : ""}>Other</option>
            ${sensorUnit ? `<option value="${sensorUnit}" ${pidCfg.unit === sensorUnit ? "selected" : ""}>${sensorUnit} · virtual sensor</option>` : ""}
          </select>
        </div>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="pid-custom-unit">Unit:</label>
        <input id="pid-custom-unit" class="pydaq-input" data-pid-custom-unit value="${escapeHtml(pidCfg.customUnit)}">
      </div>
      <div class="pydaq-row">
        <span class="pydaq-label">Equation:</span><div class="pid-polynomial-row">
          <label for="pid-vu">Unit to voltage:</label><input id="pid-vu" class="pydaq-input" data-pid-vu value="${escapeHtml(pidCfg.unitToVoltage)}">
          <label for="pid-uv">Voltage to unit:</label><input id="pid-uv" class="pydaq-input" data-pid-uv value="${escapeHtml(pidCfg.voltageToUnit)}">
        </div>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="pid-ts">Sample period (s)</label>
        <input id="pid-ts" class="pydaq-input" data-pid-ts type="text" inputmode="decimal" step="0.0005" min="0.0005" value="${pidCfg.ts}" />
      </div>
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Controller gains</h3>
      <div class="pydaq-row">
        <label class="pydaq-label" for="pid-type">Controller type</label>
        <select id="pid-type" class="pydaq-select" data-pid-type>
          <option value="P" ${pidCfg.type === "P" ? "selected" : ""}>P</option>
          <option value="PI" ${pidCfg.type === "PI" ? "selected" : ""}>PI</option>
          <option value="PD" ${pidCfg.type === "PD" ? "selected" : ""}>PD</option>
          <option value="PID" ${pidCfg.type === "PID" ? "selected" : ""}>PID</option>
        </select>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="pid-kp">Kp</label>
        <input id="pid-kp" class="pydaq-input" data-pid-kp type="text" inputmode="decimal" step="0.1" value="${pidCfg.kp}" />
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="pid-ki">Ki</label>
        <input id="pid-ki" class="pydaq-input" data-pid-ki type="text" inputmode="decimal" step="0.1" value="${pidCfg.ki}" ${!pidCfg.type.includes("I") ? "disabled" : ""} />
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="pid-kd">Kd</label>
        <input id="pid-kd" class="pydaq-input" data-pid-kd type="text" inputmode="decimal" step="0.01" value="${pidCfg.kd}" ${!pidCfg.type.includes("D") ? "disabled" : ""} />
      </div>
    </div>

    ${renderOutputSectionHtml(ctx.state, { idPrefix: "pid", sectionTitle: "Recording", showPlotData: false })}
  `;

  const numerator = pane.querySelector<HTMLInputElement>("[data-pid-num]");
  const denominator = pane.querySelector<HTMLInputElement>("[data-pid-den]");
  if (numerator && denominator) {
    numerator.value = pidCfg.numerator;
    denominator.value = pidCfg.denominator;
  }
  const syncSummary = () => {
    if (numerator && denominator) {
      pidCfg.numerator = numerator.value;
      pidCfg.denominator = denominator.value;
    }
    pidCfg.inCh = pane.querySelector<HTMLSelectElement>("[data-pid-in]")!.value;
    pidCfg.outCh = pane.querySelector<HTMLSelectElement>("[data-pid-out]")!.value;
    pidCfg.setpoint = Number(pane.querySelector<HTMLInputElement>("[data-pid-sp]")!.value) || 0;
    const unit = pane.querySelector<HTMLSelectElement>("[data-pid-unit]")!;
    const preset = Array.from(unit.options).find(opt => opt.value === sensorUnit);
    if (preset) {
      preset.disabled=pidCfg.inCh !== inOpts[0];
      if (preset.disabled && unit.value===sensorUnit) unit.value="Voltage (V)";
    }
    pidCfg.unit = unit.value;
    const field = (key:string) => pane.querySelector<HTMLInputElement>(`[data-pid-${key}]`)!;
    const custom=field("custom-unit"), uv=field("uv"), vu=field("vu");
    custom.closest<HTMLElement>(".pydaq-row")!.style.display=pidCfg.unit==="Other" ? "" : "none";
    uv.closest<HTMLElement>(".pydaq-row")!.style.display=calibrated() ? "" : "none";
    Object.assign(pidCfg,{customUnit:custom.value,voltageToUnit:uv.value,unitToVoltage:vu.value});
    pidCfg.ts = Math.max(0.0005, Number(pane.querySelector<HTMLInputElement>("[data-pid-ts]")!.value) || 0.02);
    pidCfg.type = pane.querySelector<HTMLSelectElement>("[data-pid-type]")!.value as "P" | "PI" | "PD" | "PID";
    pidCfg.kp = Number(pane.querySelector<HTMLInputElement>("[data-pid-kp]")!.value) || 0;
    pidCfg.ki = Number(pane.querySelector<HTMLInputElement>("[data-pid-ki]")!.value) || 0;
    pidCfg.kd = Number(pane.querySelector<HTMLInputElement>("[data-pid-kd]")!.value) || 0;

    for (const [key, letter] of [["ki","I"],["kd","D"]] as const) {
      const input=field(key);
      input.disabled=!pidCfg.type.includes(letter);
      if(input.disabled) {pidCfg[key]=0; input.value="0";}
    }

    ctx.setCtaState(pidCfg.mode === "hardware" ? "Start hardware" : "Start simulation", false, "");
    ctx.setSummary([
      ...(pidCfg.mode === "simulation" ? [
        {label:"Numerator", value:pidCfg.numerator}, {label:"Denominator", value:pidCfg.denominator},
      ] : []),
      { label: "Controller", value: pidCfg.type },
      { label: "C(s)", value: pidFormula(pidCfg.type, pidCfg.kp, pidCfg.ki, pidCfg.kd) },
      { label: "Setpoint", value: `${pidCfg.setpoint} ${displayUnit()}` },
      { label: "Inputs", value: pidCfg.inCh },
      { label: "Outputs", value: pidCfg.outCh },
      { label: "Requested rate", value: formatRate(pidCfg.ts) },
      { label: "Sample spacing", value: formatSpacing(pidCfg.ts) },
      { label: "Save to", value: ctx.state.saveData ? recordingDestination(ctx.state.savePath) : "Off" },
    ], pidCfg.ts * 1000);
  };
  syncSummary();

  pane.querySelectorAll<HTMLButtonElement>("[data-pid-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      pidCfg.mode = btn.dataset.pidMode as "hardware" | "simulation";
      ctx.rerender();
    });
  });
  pane.querySelectorAll("input,select").forEach((el) => {
    el.addEventListener("input", syncSummary);
    el.addEventListener("change", syncSummary);
  });
  bindControlTerminal(pane, ctx);
  bindOutputSectionEvents(pane, ctx, syncSummary);

  ctx.setFooterAction(async () => {
    syncSummary();
    ctx.setFooterStatus("Starting live PID control loop…");
    const session = await ctx.runtime.engineCall("pid_live_start", {
      mode: pidCfg.mode,
      ...(pidCfg.mode === "simulation" ? {numerator: pidCfg.numerator, denominator: pidCfg.denominator} : {}),
      input_channel: pidCfg.inCh,
      output_channel: pidCfg.outCh,
      type: pidCfg.type,
      unit: displayUnit(),
      ...(calibrated() ? {calibration_equation_uv:pidCfg.voltageToUnit,calibration_equation_vu:pidCfg.unitToVoltage} : {}),
      setpoint: pidCfg.setpoint,
      ts: pidCfg.ts,
      kp: pidCfg.kp,
      ki: pidCfg.ki,
      kd: pidCfg.kd,
      disturbance: 0.0,
    });
    const steps = Math.max(1, Math.round(.1 / session.ts));
    const latestRes = await ctx.runtime.engineCall("pid_live_step", { steps:1, delta:true });
    let satCount = latestRes.saturated.filter(Boolean).length;
    let closed = false;

    let paused = false;
    let failure: string | undefined;
    let clockStart = performance.now(), pauseTime = 0;
    let pendingSamples: typeof latestRes | undefined;
    let stepping = false;
    let timerId: number | null = null;
    const stopPlayback = () => {
      if (timerId !== null) window.clearInterval(timerId);
      timerId = null;
    };
    const dlgBody = document.createElement("div");
    dlgBody.setAttribute("data-pid-results", "true");
    dlgBody.dataset.cycles = String(latestRes.cycles);
    const panel = {x: latestRes.time, xLabel:"Time (s)", desktopAxes:true, height:145, readableYTicks:true,
      axisInsets:{left:75, top:20, right:4, bottom:24}};
    const plots = new PydaqMultiPlot({hideToolbar:true, panels:[
      {...panel, hideXLabel:true, yLabel:displayUnit(), series:[
        {label:"Output", data:latestRes.output, color:"#005452"},
        {label:"Setpoint", data:latestRes.setpoint, color:"#973909", dash:[5,3]}]},
      {...panel, hideXLabel:true, yLabel:"Error", series:[{label:"Error",data:latestRes.error,color:"#811C39"}]},
      {...panel, axisInsets:{...panel.axisInsets,bottom:36}, yLabel:"Control u (V)",
        showPwmAxis:isArd && pidCfg.mode==="hardware",
        series:[{label:"u(t)",data:latestRes.control,color:"#005452"}]},
    ]});
    const [p1,p2,p3] = plots.panels;
    dlgBody.append(plots.element);
    const resize = new ResizeObserver(() => {
      // Give the bottom chart the time-axis label without cutting its vertical title.
      const timeAxisRoom = 28;
      // Reserve the residual canvas rounding space so the parent never scrolls.
      const h = Math.max(65, Math.floor((dlgBody.clientHeight - 3*28 - timeAxisRoom) / 3));
      plots.panels.forEach((p, i) => p.setHeight(h + (i === 2 ? timeAxisRoom : 0)));
    });
    const side = document.createElement("div");
    side.setAttribute("data-pid-live-controls", "true");
    const numberField = (key:string,label:string,value:number,step:number,disabled=false) =>
      `<div class="pid-live-field"><label for="pid-live-${key}">${label}</label><input class="pydaq-input" type="text" inputmode="decimal" id="pid-live-${key}" data-pid-live-${key} value="${value}" step="${step}" ${disabled?"disabled":""}></div>`;
    side.innerHTML = `<div class="pid-live-field"><label for="pid-live-type">Controller type</label>
      <select id="pid-live-type" class="pydaq-select" data-pid-live-type>
        ${["P","PI","PD","PID"].map(type=>`<option ${pidCfg.type===type?"selected":""}>${type}</option>`).join("")}
      </select></div>
      ${numberField("kp","Kp",pidCfg.kp,.1)}
      ${numberField("ki","Ki",pidCfg.ki,.1,!pidCfg.type.includes("I"))}
      ${numberField("kd","Kd",pidCfg.kd,.01,!pidCfg.type.includes("D"))}
      ${numberField("sp","Setpoint",pidCfg.setpoint,.2)}
      ${numberField("dist","Disturbance",0,.1)}
      <div class="pid-live-field"><button type="button" class="pydaq-btn" data-pid-live-apply>Apply changes</button></div>
      <p data-pid-live-sat hidden></p><p data-pid-live-msg role="status"></p>`;
    const hint=document.createElement("span");
    hint.textContent="Stop pauses the loop. Close ends the session.";
    const plotMenu=document.createElement("div");
    plotMenu.className="pid-plot-tools"; plotMenu.hidden=true;
    plotMenu.innerHTML=`<span data-pid-equation>C(s) = ${pidFormula(pidCfg.type,pidCfg.kp,pidCfg.ki,pidCfg.kd)}</span>
      <button type="button" data-reset>Reset view</button><button type="button" data-png>Save PNG…</button>
      <button type="button" data-export>Export ZIP (.dat)</button><button type="button" data-dismiss>Close menu</button>`;
    dlgBody.tabIndex=0; dlgBody.setAttribute("aria-label","Live PID graphs. Plot options available through the context menu.");
    dlgBody.append(plotMenu);
    const toggleTools=()=>{plotMenu.hidden=!plotMenu.hidden;if(!plotMenu.hidden)plotMenu.querySelector("button")?.focus();};
    dlgBody.addEventListener("contextmenu", e=>{e.preventDefault();toggleTools();});
    dlgBody.addEventListener("keydown",e=>{
      if(e.key==="ContextMenu"||(e.shiftKey&&e.key==="F10")){e.preventDefault();toggleTools();}
      else if(!plotMenu.hidden&&e.key==="Escape"){e.preventDefault();toggleTools();dlgBody.focus();}
    });
    plotMenu.querySelector("[data-reset]")!.addEventListener("click",()=>plots.panels.forEach(p=>p.resetView()));
    plotMenu.querySelector("[data-png]")!.addEventListener("click",()=>plots.exportCompositePng());
    plotMenu.querySelector("[data-dismiss]")!.addEventListener("click",()=>{toggleTools();dlgBody.focus();});

    const liveType = side.querySelector<HTMLSelectElement>("[data-pid-live-type]")!;
    const liveKi = side.querySelector<HTMLInputElement>("[data-pid-live-ki]")!;
    const liveKd = side.querySelector<HTMLInputElement>("[data-pid-live-kd]")!;
    liveType.addEventListener("change", () => {
      liveKi.disabled = !liveType.value.includes("I");
      liveKd.disabled = !liveType.value.includes("D");
      if(liveKi.disabled) liveKi.value="0";
      if(liveKd.disabled) liveKd.value="0";
    });

    const satBadge = side.querySelector<HTMLElement>("[data-pid-live-sat]")!;
    const liveMsg = side.querySelector<HTMLElement>("[data-pid-live-msg]")!;

    let updateRevision = 0;
    let pendingLabel: { cycle: number; setpoint: number; type: typeof pidCfg.type;
      kp: number; ki: number; kd: number; disturbance: number } | undefined;
    const publishUpdate = () => {
      if (!pendingLabel || Number(dlgBody.dataset.cycles) <= pendingLabel.cycle) return;
      const {type, kp, ki, kd, setpoint, disturbance} = pendingLabel;
      pendingLabel = undefined;
      plotMenu.querySelector("[data-pid-equation]")!.textContent = `C(s) = ${pidFormula(type, kp, ki, kd)}`;
      if (liveMsg.getAttribute("role") !== "alert") {
        liveMsg.textContent = `Applied (SP=${setpoint}, ${type}, dist=${disturbance}).`;
      }
    };
    const applyUpdate = async () => {
      const fields = {
        setpoint: side.querySelector<HTMLInputElement>("[data-pid-live-sp]")!,
        kp: side.querySelector<HTMLInputElement>("[data-pid-live-kp]")!,
        ki: liveKi,
        kd: liveKd,
        disturbance: side.querySelector<HTMLInputElement>("[data-pid-live-dist]")!,
      };
      const values = Object.fromEntries(Object.entries(fields).map(([key,field]) =>
        [key, field.disabled ? 0 : numericValue(field)])) as Record<keyof typeof fields, number>;
      for (const [key, value] of Object.entries(values)) {
        if (Number.isFinite(value)) continue;
        const field = fields[key as keyof typeof fields];
        liveMsg.setAttribute("role","alert");
        liveMsg.textContent = `${field.labels?.[0]?.textContent ?? "PID value"} requires a finite number.`;
        field.focus();
        return;
      }
      const revision = ++updateRevision;
      const patch = {type: liveType.value as typeof pidCfg.type, ...values};
      const logicalTime = (paused ? pauseTime : performance.now()) - clockStart;
      const applyAt = Math.max(0, Math.ceil(logicalTime / (session.ts * 1000)));
      try {
        const ack = await ctx.runtime.engineCall<{applies_at: number}>("pid_live_update",
          {...patch, apply_at_cycle: applyAt});
        if (closed || revision !== updateRevision) return;
        pendingLabel = {...patch, cycle: ack.applies_at};
        Object.assign(pidCfg, {type:patch.type, setpoint:patch.setpoint, kp:patch.kp, ki:patch.ki, kd:patch.kd});
        liveMsg.setAttribute("role","status");
        liveMsg.textContent = `Scheduled for cycle ${ack.applies_at + 1}.`;
        publishUpdate();
      } catch (error) {
        if (closed || revision !== updateRevision) return;
        pendingLabel = undefined;
        liveMsg.setAttribute("role","alert");
        liveMsg.textContent = error instanceof Error ? error.message : String(error);
      }
    };
    const apply = side.querySelector<HTMLButtonElement>("[data-pid-live-apply]")!;
    apply.addEventListener("click", () => void applyUpdate());

    const reportFailure = (error: unknown) => {
      failure = error instanceof Error ? error.message : String(error);
      stopPlayback();
      pendingSamples = pendingLabel = undefined;
      ++updateRevision;
      if (pauseBtn) pauseBtn.disabled = true;
      apply.disabled = true;
      hint.textContent = "The session stopped. Close to return to the workbench.";
      liveMsg.setAttribute("role", "alert");
      liveMsg.textContent = `PID control stopped: ${failure}`;
    };
    const tick = async () => {
      if (closed || paused || stepping || failure) return;
      if (!document.body.contains(dlgBody)) {
        stopPlayback();
        return;
      }
      stepping = true;
      try {
        const due = 1 + Math.floor((performance.now()-clockStart)/(session.ts*1000)) - Number(dlgBody.dataset.cycles);
        if (!pendingSamples && due < 1) return;
        const next = pendingSamples ?? await ctx.runtime.engineCall("pid_live_step", {steps:Math.min(500,due),delta:true});
        if (closed) return;
        if (paused) { pendingSamples=next; return; }
        pendingSamples=undefined;
        for (const key of ["time", "output", "setpoint", "control", "error"]) {
          latestRes[key].push(...next[key]);
        }
        dlgBody.dataset.cycles = String(next.cycles);
        publishUpdate();
        satCount += next.saturated.filter(Boolean).length;
        p1.setSeriesData(latestRes.time, [latestRes.output, latestRes.setpoint]);
        p2.setSeriesData(latestRes.time, [latestRes.error]);
        p3.setSeriesData(latestRes.time, [latestRes.control]);
        satBadge.hidden = pidCfg.mode === "simulation";
        const u=next.control.at(-1) ?? 0;
        satBadge.textContent = (u>=5 ? "u(t) at the upper limit, 5 V." : u<=0 ? "u(t) at the lower limit, 0 V." : "u(t) within 0–5 V.") +
          ` Saturated in ${(100*satCount/Math.max(1,next.cycles)).toFixed(0)}% of samples.`;
      } catch (error) {
        if (!closed) reportFailure(error);
      } finally {
        stepping = false;
      }
    };

    let pauseBtn: HTMLButtonElement | null = null;
    const record = ctx.state.saveData;
    const save = async () => {
      const files = await ctx.runtime.engineCall("pid_export", { desktop: true, error: failure });
      await downloadZip("pid_control", files);
    };
    plotMenu.querySelector("[data-export]")!.addEventListener("click", () => void save().catch(error => {
      liveMsg.setAttribute("role", "alert");
      liveMsg.textContent = `Could not save PID recording: ${String(error)}`;
    }));
    const cleanup = () => {
      closed = true;
      stopPlayback();
      resize.disconnect(); plots.destroy();
      ctx.rerender();
      if (failure) ctx.setFooterStatus(`PID control stopped: ${failure}`, "alert");
      if (record) void save().catch(error => ctx.setFooterStatus(`Could not save PID recording: ${String(error)}`, "alert"));
    };

    const { dialog } = openPydaqDialog({
      breadcrumb: [`PID Control   ·   ${pidCfg.mode === "hardware" ? ctx.state.boardFamily+"   /   "+dev : "Simulation"}`],
      footerLeft:hint, sidebarWidth:"40%",
      body: dlgBody,
      sidebar: side,
      onClose: cleanup,
      width: "1140px", height: "700px",
      actions: [
        {
          label: "Stop",
          attr: "data-pid-live-toggle", danger:true,
          onClick: () => {
            if (paused) clockStart += performance.now()-pauseTime;
            else pauseTime=performance.now();
            paused = !paused;
            if (pauseBtn) pauseBtn.textContent = paused ? "Start" : "Stop";
            if(pauseBtn) pauseBtn.className=paused?"pydaq-btn":"pydaq-btn-danger";
            hint.textContent = paused ? "Paused. Start resumes the loop." : "Stop pauses the loop. Close ends the session.";
          },
        },
        { label: record ? "Save and close" : "Close", attr: "data-pid-close", onClick: c => c() },
      ],
    });
    dialog.classList.add("pid-live-window");
    if(record) dialog.querySelector("[data-pid-close]")?.setAttribute("data-recording","true");
    resize.observe(dlgBody);
    pauseBtn = dialog.querySelector<HTMLButtonElement>("[data-pid-live-toggle]");
    clockStart = performance.now();
    timerId = window.setInterval(() => void tick(), steps * session.ts * 1000);
    ctx.setFooterStatus(`Live PID running (${pidCfg.type}, SP=${pidCfg.setpoint}).`);
  });
}

/* ============================================================================
   6. LQR CONTROL + MATRICES DIALOG + REFERENCE DIALOG (1:1 match to screenshots)
   ============================================================================ */
type LqrPreset = {
  id: PlantId; family: BoardFamily; ts: number; scope: string; state_labels: string[];
  x_ref: number[]; u_eq: number[];
};
const lqrCfg = {
  preset: null as LqrPreset | null,
  plant: "",
  mode: "hardware" as "hardware" | "simulation",
  inputChannels: ["A0"],
  outputChannels: ["D3"],
  ts: 0.05,
  dur: 10.0,
  outputMode: "arduino_pwm" as "arduino_pwm" | "free",
  axes: { y: false, x: true, e: false, u: true },
};

function resizeMatrix(mat: number[][], rows: number, cols: number, identity = false, defaults?: number[][]): number[][] {
  return Array.from({ length: rows }, (_, r) =>
    Array.from({ length: cols }, (_, c) => {
      if (mat[r] && typeof mat[r][c] === "number") return mat[r][c];
      return defaults?.[r]?.[c] ?? (identity && r === c ? 1.0 : 0.0);
    }),
  );
}

// Arrow keys in Qt's editable tables select another row; they must never
// increment a controller coefficient as the browser's number inputs do.
function enableMatrixNavigation(panel:HTMLElement) {
  panel.addEventListener("keydown",event=>{
    const field=event.target;
    if(!(field instanceof HTMLInputElement)||!(event.key==="ArrowDown"||event.key==="ArrowUp"||event.key==="Enter"))return;
    const table=field.closest<HTMLTableElement>(".matrix-grid-table"),row=field.closest("tr"),cell=field.closest("td");
    if(!table||!row||!cell)return;
    event.preventDefault();
    const delta=event.key==="ArrowUp"||(event.key==="Enter"&&event.shiftKey)?-1:1;
    const next=table.rows[row.rowIndex+delta]?.cells[cell.cellIndex]?.querySelector<HTMLInputElement>("input");
    if(next){next.focus();next.select();}
  });
}

function renderMatrixGrid(id: string, title: string, mat: number[][]): string {
  const rowsHtml = mat
    .map(
      (row, r) =>
        `<tr>${row
          .map(
            (val, c) =>
              `<td><input type="text" inputmode="decimal" step="any" data-mat="${id}" data-r="${r}" data-c="${c}" value="${Number.isInteger(val)?val.toFixed(1):val}" aria-label="${title} row ${r + 1} col ${c + 1}" /></td>`,
          )
          .join("")}</tr>`,
    )
    .join("");
  return `
    <div class="lqr-matrix-block">
      <div class="lqr-matrix-title">${escapeHtml(title)}</div>
      <table class="matrix-grid-table"><tbody>${rowsHtml}</tbody></table>
    </div>
  `;
}

function openLqrMatricesDialog(ctx: ViewContext): void {
  const m = ctx.state.lqrMatrices;
  let preset = lqrCfg.preset;
  let loaded = false;
  const ref = ctx.state.lqrReference;
  let withReference = !ctx.state.lqrReferenceEnabled || Boolean(preset && ref.mode === "manual" &&
    ref.xRef.every((v, i) => v === preset!.x_ref[i]) && ref.uEq.every((v, i) => v === preset!.u_eq[i]));
  let draft = {
    states: m.states,
    inputs: m.inputs,
    A: m.A.map((r) => [...r]),
    B: m.B.map((r) => [...r]),
    C: m.C.map((r) => [...r]),
    D: m.D.map((r) => [...r]),
    Q: m.Q.map((r) => [...r]),
    R: m.R.map((r) => [...r]),
  };

  const body = document.createElement("div");
  body.setAttribute("data-lqr-matrices-modal", "true");
  enableMatrixNavigation(body);
  const side = document.createElement("div");

  let revision = 0;
  const readDraftFromInputs = () => {
    body.querySelectorAll<HTMLInputElement>("input[data-mat]").forEach((inp) => {
      const key = inp.dataset.mat as "A" | "B" | "Q" | "R" | "C" | "D";
      const r = Number(inp.dataset.r);
      const c = Number(inp.dataset.c);
      const val = Number(inp.value);
      if (Number.isFinite(val)) draft[key][r][c] = val;
    });
  };

  const updateSidebar = async () => {
    const token = ++revision;
    apply.disabled = true;
    readDraftFromInputs();
    const dims = `
      <div class="dialog-side-heading">DIMENSIONS</div>
      <div class="lqr-matrix-dimensions">
        A &nbsp; ${draft.states} × ${draft.states}<br/>
        B &nbsp; ${draft.states} × ${draft.inputs}<br/>
        Q &nbsp; ${draft.states} × ${draft.states}<br/>
        R &nbsp; ${draft.inputs} × ${draft.inputs}<br/>
        C &nbsp; ${draft.C.length} × ${draft.states}<br/>
        D &nbsp; ${draft.C.length} × ${draft.inputs}
      </div>
    `;
    try {
      if (body.querySelector("input:invalid")) throw Error("Check matrix values and dimensions.");
      side.textContent = "Computing gain…";
      const design = await ctx.runtime.engineCall("design_lqr", {
        A: draft.A,
        B: draft.B,
        C: draft.C,
        D: draft.D,
        Q: draft.Q,
        R: draft.R,
      });
      if (token !== revision) return;
      apply.disabled = false;
      const kLines = design.K.map((row: number[]) => row.map((v: number) => String(Number(v.toPrecision(4)))).join("   ")).join("<br/>");
      const pLines = design.poles
        .map((p: any) => `${p.re.toFixed(4)}${Math.abs(p.im) > 1e-4 ? (p.im > 0 ? `+${p.im.toFixed(4)}j` : `${p.im.toFixed(4)}j`) : ""} &nbsp; |λ| = ${p.mag.toFixed(4)}`)
        .join("<br/>");
      side.innerHTML = `
        <div class="dialog-side-heading">GAIN K</div>
        <div data-lqr-gain class="lqr-matrix-readout">${kLines}</div>
        <div class="dialog-side-heading">CLOSED-LOOP POLES (A − BK)</div>
        <div class="lqr-matrix-readout">${pLines}</div>
        <div class="${design.stable ? "ok-badge" : "err-badge"}" data-lqr-stability>${design.stable ? "Stable: every |λ| < 1." : "Unstable: pole outside unit circle."}</div>
        ${dims}
      `;
    } catch (err) {
      if (token !== revision) return;
      side.innerHTML = `
        <div class="dialog-side-heading">GAIN K</div>
        <div class="pydaq-notice-warn">${escapeHtml(err instanceof Error ? err.message : String(err))}</div>
        ${dims}
      `;
    }
  };

  const renderGridHost = () => {
    body.innerHTML = `
      <p style="margin:0 0 10px;font-size:13px">All matrices must be in discrete-time form: <code>x[k+1] = A_d x[k] + B_d u[k]</code></p>
      <div class="pydaq-grid-2" style="padding-bottom:10px;border-bottom:1px solid var(--border-divider)">
        <div class="pydaq-row" style="margin-top:0;grid-template-columns:90px 1fr">
          <label class="pydaq-label" for="lqr-n">States (n)</label>
          <input id="lqr-n" class="pydaq-input" data-lqr-n type="number" min="1" max="99" value="${draft.states}" />
        </div>
        <div class="pydaq-row" style="margin-top:0;grid-template-columns:90px 1fr">
          <label class="pydaq-label" for="lqr-m">Inputs (m)</label>
          <input id="lqr-m" class="pydaq-input" data-lqr-m type="number" min="1" max="99" value="${draft.inputs}" />
        </div>
      </div>
      <div style="margin-top:8px;font-weight:600;color:var(--ink-heading)">LQR Design (Discrete)</div>
      ${renderMatrixGrid("A", "Matrix A_d (State Matrix)", draft.A)}
      ${renderMatrixGrid("B", "Matrix B_d (Input Matrix)", draft.B)}
      ${renderMatrixGrid("Q", "Matrix Q (State Cost)", draft.Q)}
      ${renderMatrixGrid("R", "Matrix R (Input Cost)", draft.R)}
      ${renderMatrixGrid("C", "Matrix C (Output Matrix)", draft.C)}
      ${renderMatrixGrid("D", "Matrix D (Direct feedthrough)", draft.D)}
    `;
    if (preset) {
      const info = document.createElement("div");
      info.dataset.loadedLqrExample = preset.id;
      info.className = "pydaq-notice";
      info.innerHTML = `<strong>${escapeHtml(PLANT_METADATA[preset.id].shortName)} · ${preset.ts} s</strong><br>
        States: ${escapeHtml(preset.state_labels.join("; "))}. Feedback: ${preset.family === "arduino" ? "A0" : "ai0"}.<br>
        ${escapeHtml(preset.scope)}
        ${loaded ? `<br><label><input data-example-reference type="checkbox" ${withReference ? "checked" : ""}>
        Apply example reference (equilibrium input: ${preset.u_eq[0]} V)</label>` : ""}`;
      body.prepend(info);
      info.querySelector<HTMLInputElement>("[data-example-reference]")?.addEventListener("change", event => {
        withReference = (event.target as HTMLInputElement).checked;
      });
    }
    const onResize = () => {
      const n = Math.max(1, Math.min(99, Number(body.querySelector<HTMLInputElement>("[data-lqr-n]")!.value) || 2));
      const inp = Math.max(1, Math.min(99, Number(body.querySelector<HTMLInputElement>("[data-lqr-m]")!.value) || 1));
      readDraftFromInputs();
      preset = null;
      loaded = false;
      draft = {
        states: n,
        inputs: inp,
        A: resizeMatrix(draft.A, n, n, true),
        B: resizeMatrix(draft.B, n, inp, false, LQR_DEFAULT_B),
        C: resizeMatrix(draft.C, n, n, true),
        D: resizeMatrix(draft.D, n, inp, false),
        Q: resizeMatrix(draft.Q, n, n, true),
        R: resizeMatrix(draft.R, inp, inp, true),
      };
      renderGridHost();
      void updateSidebar();
    };
    body.querySelector("[data-lqr-n]")!.addEventListener("change", onResize);
    body.querySelector("[data-lqr-m]")!.addEventListener("change", onResize);
    body.querySelectorAll("input[data-mat]").forEach(el => {
      el.setAttribute("required", "");
      el.addEventListener("input", () => {
        if (preset && ["A","B","C","D"].includes(el.getAttribute("data-mat")!)) {
          preset = null;
          loaded = false;
          body.querySelector("[data-loaded-lqr-example]")?.remove();
        }
        void updateSidebar();
      });
    });
  };
  renderGridHost();
  const examples = document.createElement("div");
  examples.innerHTML = `<label>Example plant <select class="pydaq-select">
    ${Object.values(PLANT_METADATA).map(p => `<option value="${p.id}">${escapeHtml(p.shortName)}</option>`).join("")}
    </select></label> <button type="button" class="pydaq-btn">Load preset</button>`;
  const choice = examples.querySelector("select")!;
  choice.value = lqrCfg.mode === "simulation" && preset ? preset.id : ctx.state.plantId;
  const load = examples.querySelector("button")!;
  const { dialog } = openPydaqDialog({
    breadcrumb: ["PYDAQ", "LQR Control", "Matrices"],
    footerLeft: examples,
    body,
    sidebar: side,
    width: "1110px",
    height: "690px",
    sidebarWidth: "252px",
    actions: [
      { label: "Cancel", onClick: (c) => c() },
      {
        label: "Apply matrices",
        primary: true,
        attr: "data-lqr-apply-matrices",
        onClick: (c) => {
          readDraftFromInputs();
          const dimensionsChanged = draft.states !== m.states || draft.inputs !== m.inputs;
          if (dimensionsChanged || (loaded && preset && withReference)) closeTool("lqr-reference");
          if (dimensionsChanged) {
            ctx.state.lqrReference = { mode: "manual", xRef: Array(draft.states).fill(0), uEq: Array(draft.inputs).fill(0), trajectory: null };
            ctx.state.lqrReferenceEnabled = false;
          }
          if (loaded && preset && withReference) {
            ctx.state.lqrReference = {mode:"manual", xRef:[...preset.x_ref], uEq:[...preset.u_eq], trajectory:null};
            ctx.state.lqrReferenceEnabled = true;
          }
          lqrCfg.preset = preset;
          ctx.state.lqrMatrices = draft;
          ctx.state.lqrMatricesReady = true;
          c();
          ctx.rerender();
        },
      },
    ],
  });
  dialog.classList.add("lqr-matrices-editor");
  const gainPanel=dialog.querySelector<HTMLElement>(".pydaq-dialog-side")!;
  gainPanel.tabIndex=0;
  gainPanel.setAttribute("aria-label","Gain, closed-loop poles and dimensions");
  const apply = dialog.querySelector<HTMLButtonElement>("[data-lqr-apply-matrices]")!;
  load.onclick = async () => {
    const id = choice.value as PlantId;
    const token = ++revision;
    load.disabled = apply.disabled = true;
    try {
      const model = await ctx.runtime.engineCall("lqr_example", {plant:id, ts:lqrCfg.ts});
      if (!dialog.isConnected || token !== revision) return;
      preset = {id, ts:lqrCfg.ts, family:ctx.state.boardFamily, scope:model.scope,
        state_labels:model.state_labels, x_ref:model.x_ref, u_eq:model.u_eq};
      draft = {states:model.A.length, inputs:model.B[0].length,
        A:model.A, B:model.B, C:model.C, D:model.D, Q:model.Q, R:model.R};
      loaded = true;
      renderGridHost();
      body.scrollTop = 0;
      await updateSidebar();
    } catch (err) {
      if (dialog.isConnected && token === revision) side.textContent = String(err);
    } finally {
      load.disabled = false;
    }
  };
  void updateSidebar();
}

function openLqrReferenceDialog(ctx: ViewContext): void {
  if (raiseTool("lqr-reference")) return;
  const m = ctx.state.lqrMatrices;
  const ref = ctx.state.lqrReference;
  let activeTab: "manual" | "file" = ref.mode;
  const xRef = [...ref.xRef];
  const uEq = [...ref.uEq];
  let states = ref.trajectory;
  let inputs: number[][] | null = null;
  let trajectory: number[][] | null = ref.trajectory;
  let invalidStates = false;
  let invalidInputs = false;
  let reading = 0;
  const versions = { states: 0, inputs: 0 };
  const filenames = { states: "", inputs: "" };

  const body = document.createElement("div");
  body.setAttribute("data-lqr-ref-modal", "true");
  enableMatrixNavigation(body);
  const sidebar = document.createElement("div");
  sidebar.innerHTML = `
    <div class="dialog-side-heading">REFERENCE DATA</div>
    <p data-lqr-ref-dimensions></p>
    <p data-lqr-ref-guidance>One row defines a fixed reference. Multiple rows define a trajectory. Leave the U_eq file blank for zero input.</p>
    <p data-lqr-ref-warning role="status" hidden></p>
  `;
  const dimensions = sidebar.querySelector<HTMLElement>("[data-lqr-ref-dimensions]")!;
  const guidance = sidebar.querySelector<HTMLElement>("[data-lqr-ref-guidance]")!;
  const warning = sidebar.querySelector<HTMLElement>("[data-lqr-ref-warning]")!;
  const describe = (rows: number[][]) => rows.length > 1 ? `${rows.length} rows` : "Fixed";
  function review() {
    dimensions.textContent = `X_ref     ${m.states} columns\nU_eq     ${m.inputs} columns`;
    guidance.hidden = false;
    warning.hidden = true;
    warning.textContent = "";
    if (activeTab === "manual") {
      apply.disabled = !!body.querySelector("input:invalid");
      return;
    }
    const status = body.querySelector<HTMLElement>("[data-lqr-ref-status]")!;
    trajectory = null;
    apply.disabled = true;
    if (reading) status.textContent = "Reading trajectory…";
    else if (invalidStates || invalidInputs) status.textContent = "Invalid trajectory. Check column count and numeric values.";
    else if (!states) status.textContent = "Select the state reference file.";
    else if (inputs && states[0].length > m.states) status.textContent = "Equilibrium inputs already included. Clear the separate input file.";
    else {
      const rows = states;
      const count = Math.max(rows.length, inputs?.length ?? 0);
      const unequal = inputs && Math.min(rows.length, inputs.length) > 1 && rows.length !== inputs.length;
      trajectory = Array.from({ length: count }, (_, i) => [
        ...rows[Math.min(i, rows.length - 1)],
        ...(inputs ? inputs[Math.min(i, inputs.length - 1)] : []),
      ]);
      // Use the release's completed-edit context: distinguish fixed, zero,
      // and sampled input, without treating the length warning as an error.
      const inputKind = inputs ? describe(inputs) : rows[0].length > m.states ? "Included" : "Zero input";
      dimensions.textContent = `X_ref     ${describe(rows)}\nU_eq     ${inputKind}`;
      guidance.hidden = true;
      if (unequal) {
        warning.hidden = false;
        warning.textContent = "Different trajectory lengths. Check the two files.";
        status.textContent = "";
      } else status.textContent = count === 1 ? "Loaded a fixed reference." : `Loaded ${count} trajectory samples.`;
      apply.disabled = false;
    }
  }

  const renderBody = () => {
    const decimal=(v=0)=>Number.isInteger(v)?v.toFixed(1):String(v);
    const xRows = Array.from({ length: m.states }, (_, i) => `<tr><td><input type="text" inputmode="decimal" step="any" required aria-label="Reference state ${i + 1}" id="lqr-x-ref-${i}" data-xref="${i}" value="${decimal(xRef[i])}" /></td></tr>`).join("");
    const uRows = Array.from({ length: m.inputs }, (_, i) => `<tr><td><input type="text" inputmode="decimal" step="any" required aria-label="Equilibrium input ${i + 1}" id="lqr-u-eq-${i}" data-ueq="${i}" value="${decimal(uEq[i])}" /></td></tr>`).join("");
    body.innerHTML = `
      <div class="lqr-vector-shape">
        <span>States (n)</span><span>${m.states}</span><span>Inputs (m)</span><span>${m.inputs}</span>
      </div>
      <div class="tab-strip" role="tablist" aria-label="Reference source">
        <button type="button" class="tab-btn" role="tab" tabindex="${activeTab === "manual" ? 0 : -1}" data-ref-tab="manual" aria-selected="${activeTab === "manual"}">Fixed Values (Manual)</button>
        <button type="button" class="tab-btn" role="tab" tabindex="${activeTab === "file" ? 0 : -1}" data-ref-tab="file" aria-selected="${activeTab === "file"}">Trajectory via File (.dat/.txt)</button>
      </div>
      ${
        activeTab === "manual"
          ? `<div class="lqr-vectors"><p>State Reference Vector (x_ref): Defines the desired setpoint for each system state.<br/><label for="lqr-x-ref-0">X_ref:</label></p>
             <div><table class="matrix-grid-table"><tbody>${xRows}</tbody></table></div>
             <p>Equilibrium Input Vector (U_eq): Feedforward control action to maintain the system at the setpoint.<br/><label for="lqr-u-eq-0">U_eq:</label></p>
             <div><table class="matrix-grid-table"><tbody>${uRows}</tbody></table></div></div>`
          : `<div class="lqr-reference-files">
               <div class="lqr-reference-file-panel">
                 <p class="lqr-reference-file-note">The file must contain one column per channel. 1 Row = Fixed Regulator | Mutiple Rows = Trajectory.</p>
                 <div class="lqr-reference-file-rows">
                   <label for="lqr-ref-filename">X_ref file</label>
                   <input class="pydaq-input" id="lqr-ref-filename" data-ref-filename="states" readonly />
                   <button type="button" class="pydaq-btn" data-ref-browse="states" aria-label="Browse X_ref file">Browse…</button>
                   <label for="lqr-eq-filename">U_eq file (optional)</label>
                   <input class="pydaq-input" id="lqr-eq-filename" data-ref-filename="inputs" readonly />
                   <button type="button" class="pydaq-btn" data-ref-browse="inputs" aria-label="Browse U_eq file">Browse…</button>
                 </div>
                 <input type="file" data-lqr-ref-file accept=".dat,.csv,.txt" hidden />
                 <input type="file" data-lqr-eq-file accept=".dat,.csv,.txt" hidden />
                 <button type="button" class="pydaq-btn" data-lqr-clear-eq hidden>Clear equilibrium file</button>
                 <p role="status" data-lqr-ref-status></p>
               </div>
             </div>`
      }
    `;
    body.querySelectorAll<HTMLButtonElement>("[data-ref-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeTab = btn.dataset.refTab as "manual" | "file";
        renderBody();
        body.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')!.focus();
      });
      btn.onkeydown = event => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === "Home" ? "manual" : event.key === "End" ? "file"
          : activeTab === "file" ? "manual" : "file";
        body.querySelector<HTMLButtonElement>(`[data-ref-tab="${next}"]`)!.click();
      };
    });
    body.querySelectorAll<HTMLInputElement>("[data-xref], [data-ueq]").forEach(field => {
      field.oninput = () => {
        if (field.dataset.xref !== undefined) xRef[Number(field.dataset.xref)] = numericValue(field);
        else uEq[Number(field.dataset.ueq)] = numericValue(field);
        review();
      };
    });
    const clear = body.querySelector<HTMLButtonElement>("[data-lqr-clear-eq]");
    if (clear) {
      clear.hidden = !filenames.inputs;
      clear.onclick = () => {
        versions.inputs++;
        inputs = null;
        invalidInputs = false;
        filenames.inputs = "";
        body.querySelector<HTMLInputElement>('[data-ref-filename="inputs"]')!.value = "";
        body.querySelector<HTMLInputElement>("[data-lqr-eq-file]")!.value = "";
        clear.hidden = true;
        body.querySelector<HTMLButtonElement>('[data-ref-browse="inputs"]')!.focus();
        review();
      };
    }
    for (const key of ["states", "inputs"] as const) {
      const field = body.querySelector<HTMLInputElement>(key === "states" ? "[data-lqr-ref-file]" : "[data-lqr-eq-file]");
      if (!field) continue;
      const name = body.querySelector<HTMLInputElement>(`[data-ref-filename="${key}"]`)!;
      name.value = filenames[key];
      body.querySelector<HTMLButtonElement>(`[data-ref-browse="${key}"]`)!.onclick = () => field.click();
      field.onchange = async () => {
        const file = field.files?.[0];
        if (!file) return;
        field.value = "";
        name.value = filenames[key] = file.name;
        if (key === "inputs" && clear) clear.hidden = false;
        const token = ++versions[key];
        reading++;
        review();
        let rows: number[][] = [];
        try {
          const text = await file.text();
          const records = text.split(/\r?\n/).map(line => line.split("#", 1)[0].trim()).filter(Boolean);
          // CSV and semicolon separators are web extensions. Native
          // whitespace files use the same NumPy reader as the Qt release.
          rows = records.some(line => /[,;]/.test(line))
            ? records.map(line => line.split(/\s*[,;]\s*|\s+/).map(v => v ? Number(v) : NaN))
            : await ctx.runtime.call<number[][]>("parse_lqr_reference", {text});
        } catch {
          // Show the reference editor's concise, actionable validation message.
        }
        reading--;
        if (token === versions[key]) {
          const width = rows[0]?.length;
          const widths = key === "states" ? [m.states, m.states + m.inputs] : [m.inputs];
          const valid = widths.includes(width) && rows.every(row => row.length === width && row.every(Number.isFinite));
          if (key === "states") {
            invalidStates = !valid;
            states = valid ? rows : null;
          } else {
            invalidInputs = !valid;
            inputs = valid ? rows : null;
          }
        }
        review();
      };
    }
    review();
  };

  const { dialog } = openPydaqDialog({
    breadcrumb: ["PYDAQ", "LQR Control", "Reference"],
    tool: "lqr-reference",
    body,
    sidebarWidth: "min(252px, 35%)",
    sidebar,
    width: "1080px",
    height: "650px",
    actions: [
      { label: "Cancel", onClick: (c) => c() },
      {
        label: "Apply reference",
        attr: "data-lqr-apply-ref",
        primary: true,
        onClick: (c) => {
          ctx.state.lqrReference = { mode: activeTab, xRef, uEq, trajectory };
          c();
          ctx.rerender();
        },
      },
    ],
  });
  dialog.classList.add("lqr-reference-editor");
  const apply = dialog.querySelector<HTMLButtonElement>("[data-lqr-apply-ref]")!;
  renderBody();
}

export function renderLqrView(pane: HTMLElement, ctx: ViewContext): void {
  if (lqrCfg.plant !== ctx.state.plantId) {
    lqrCfg.plant = ctx.state.plantId;
    lqrCfg.ts = PLANT_METADATA[ctx.state.plantId].defaultTs;
  }
  const isArd = ctx.state.boardFamily === "arduino";
  const dev = deviceShortCode(ctx.state.boardFamily, ctx.state.device);
  const inOpts = isArd ? [...arduinoPins(ctx.state.device).analog] : nidaqInputPins(dev, ctx.state.terminal);
  const outOpts = isArd ? [...arduinoPins(ctx.state.device).pwm] : NIDAQ_AO_INDICES.map((p) => `${dev}/${p}`);
  const available=(options:string[],selected:string[])=>{
    const kept=options.filter(channel=>selected.includes(channel));
    return kept.length ? kept : options.slice(0,1);
  };
  lqrCfg.inputChannels=available(inOpts,lqrCfg.inputChannels);
  lqrCfg.outputChannels=available(outOpts,lqrCfg.outputChannels);
  const channels=(side:"in"|"out",text:string,options:string[],selected:string[])=>`
    <div class="pydaq-row" ${lqrCfg.mode==="simulation" ? 'style="display:none"' : ""}>
      <span id="lqr-${side}-label" class="pydaq-label">${text}</span>
      <details class="generation-channels" data-lqr-${side}>
        <summary aria-labelledby="lqr-${side}-label lqr-${side}-values">
          <span id="lqr-${side}-values">${escapeHtml(selected.join(", "))}</span>
        </summary>
        <div role="group" aria-label="${text}">
          ${options.map(channel=>`<label><input type="checkbox" value="${escapeHtml(channel)}"${selected.includes(channel) ? " checked" : ""}>${escapeHtml(channel)}</label>`).join("")}
        </div>
      </details>
    </div>`;

  const playback=`<div class="pydaq-row">
        <span class="pydaq-label">Plot data</span>
        <div class="pydaq-segment-group" role="group" aria-label="Plot data">
          <button type="button" class="pydaq-segment-btn" data-plot-mode="realtime" aria-pressed="${ctx.state.plotMode === "realtime"}">Real time</button>
          <button type="button" class="pydaq-segment-btn" data-plot-mode="end" aria-pressed="${ctx.state.plotMode === "end"}">At the end</button>
          <button type="button" class="pydaq-segment-btn" data-plot-mode="off" aria-pressed="${ctx.state.plotMode === "off"}">Off</button>
        </div>
      </div>`;
  pane.innerHTML = `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Operating mode</h3>
      <div class="pydaq-row">
        <span class="pydaq-label">Mode</span>
        <div class="pydaq-segment-group" role="group" aria-label="LQR mode">
          <button type="button" class="pydaq-segment-btn" data-lqr-mode="hardware" aria-pressed="${lqrCfg.mode === "hardware"}">Hardware</button>
          <button type="button" class="pydaq-segment-btn" data-lqr-mode="simulation" aria-pressed="${lqrCfg.mode === "simulation"}">Simulation</button>
        </div>
      </div>
      ${channels("in","Input channels",inOpts,lqrCfg.inputChannels)}
      ${channels("out","Output channels",outOpts,lqrCfg.outputChannels)}
      ${controlTerminalRow(ctx, lqrCfg.mode, "lqr")}
      ${lqrCfg.mode === "simulation" && isArd ? `<div class="pydaq-row">
        <span class="pydaq-label">Simulation output</span>
        <div class="pydaq-radio-group">
          <label class="pydaq-radio"><input type="radio" data-lqr-output="free" name="lqr-output" ${lqrCfg.outputMode === "free" ? "checked" : ""}/> Free (No limits)</label>
          <label class="pydaq-radio"><input type="radio" data-lqr-output="arduino_pwm" name="lqr-output" ${lqrCfg.outputMode === "arduino_pwm" ? "checked" : ""}/> Arduino PWM (0-5 V limit)</label>
        </div></div>` : ""}
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title">System and reference</h3>
      <div class="pydaq-row">
        <span class="pydaq-label">System and LQR matrices</span>
        <button type="button" class="pydaq-btn" data-lqr-edit-matrices>Edit matrices</button>
      </div>
      <div class="pydaq-row">
        <span class="pydaq-label">Reference state</span>
        <div class="pydaq-row-inline">
          <div class="pydaq-radio-group">
            <label class="pydaq-radio"><input type="radio" name="lqr-ref" value="yes" data-lqr-ref-yes ${ctx.state.lqrReferenceEnabled ? "checked" : ""} /> Yes</label>
            <label class="pydaq-radio"><input type="radio" name="lqr-ref" value="no" data-lqr-ref-no ${!ctx.state.lqrReferenceEnabled ? "checked" : ""} /> No</label>
          </div>
          <button type="button" class="pydaq-btn" data-lqr-edit-ref ${ctx.state.lqrReferenceEnabled ? "" : "disabled"}>Edit reference…</button>
        </div>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="lqr-ts">Sample period (s)</label>
        <input id="lqr-ts" class="pydaq-input" data-lqr-ts type="text" inputmode="decimal" step="0.0005" min="0.0005" value="${lqrCfg.ts}" />
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="lqr-dur">Session duration (s)</label>
        <input id="lqr-dur" class="pydaq-input" data-lqr-dur type="text" inputmode="decimal" step="0.01" min="0" value="${lqrCfg.dur}" />
      </div>
    </div>

    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Plot and recording</h3>
${lqrCfg.mode==="hardware"?playback:""}
      <div class="pydaq-row">
        <span class="pydaq-label">Plot axes</span>
        <div class="pydaq-row-inline">
          <label class="pydaq-check"><input type="checkbox" data-lqr-axis="y" ${lqrCfg.axes.y ? "checked" : ""} /> Outputs (y)</label>
          <label class="pydaq-check"><input type="checkbox" data-lqr-axis="x" ${lqrCfg.axes.x ? "checked" : ""} /> States (x)</label>
          <label class="pydaq-check"><input type="checkbox" data-lqr-axis="e" ${lqrCfg.axes.e ? "checked" : ""} /> State error (e)</label>
          <label class="pydaq-check"><input type="checkbox" data-lqr-axis="u" ${lqrCfg.axes.u ? "checked" : ""} /> Control effort (u)</label>
        </div>
      </div>
      ${renderRecordingFields(ctx.state,"lqr")}
      ${ctx.state.plotMode==="realtime"?'<div class="pydaq-notice-warn">Real-time plots can affect timing. Select At the end for faster sampling.</div>':""}
      ${lqrCfg.mode==="simulation"?`<details data-lqr-playback><summary>Playback options</summary>${playback}</details>`:""}
    </div>
  `;

  const syncSummary = () => {
    const output = pane.querySelector<HTMLInputElement>("[data-lqr-output]:checked");
    if (output) lqrCfg.outputMode = output.dataset.lqrOutput as "arduino_pwm" | "free";
    const selected=(side:"in"|"out",options:string[])=>{
      const picker=pane.querySelector<HTMLDetailsElement>(`[data-lqr-${side}]`)!;
      const boxes=[...picker.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')];
      const values=available(options,boxes.filter(box=>box.checked).map(box=>box.value));
      for(const box of boxes)box.checked=values.includes(box.value);
      picker.querySelector("summary span")!.textContent=values.join(", ");
      return values;
    };
    lqrCfg.inputChannels=selected("in",inOpts);
    lqrCfg.outputChannels=selected("out",outOpts);
    lqrCfg.ts = Math.max(0.0005, Number(pane.querySelector<HTMLInputElement>("[data-lqr-ts]")!.value) || 0.05);
    const durationField = pane.querySelector<HTMLInputElement>("[data-lqr-dur]")!;
    ctx.state.lqrReferenceEnabled = pane.querySelector<HTMLInputElement>("[data-lqr-ref-yes]")!.checked;
    const reference = ctx.state.lqrReference;
    const fileRows = reference.mode === "file" ? (reference.trajectory?.length ?? 0) : 0;
    // A one-row file is fixed and uses the duration entered in the parent form.
    if (ctx.state.lqrReferenceEnabled && fileRows > 1) {
      durationField.value = String(Number((fileRows * lqrCfg.ts).toFixed(6)));
    }
    lqrCfg.dur = Number(durationField.value);
    pane.querySelector<HTMLButtonElement>("[data-lqr-edit-ref]")!.disabled = !ctx.state.lqrReferenceEnabled;
    if (!ctx.state.lqrReferenceEnabled) closeTool("lqr-reference");
    pane.querySelectorAll<HTMLInputElement>("[data-lqr-axis]").forEach((cb) => {
      lqrCfg.axes[cb.dataset.lqrAxis as "y" | "x" | "e" | "u"] = cb.checked;
    });

    const m = ctx.state.lqrMatrices;
    const ex = lqrCfg.preset;
    const gate = !ctx.state.lqrMatricesReady ? "Define the system and LQR matrices."
      : ex && (ex.ts !== lqrCfg.ts || ex.family !== ctx.state.boardFamily) ? "Reload the example matrices for the current sample period and board family."
      : ex && lqrCfg.mode === "hardware" && ex.id !== ctx.state.plantId ? "Select the matching plant in Virtual Lab Bench or choose Simulation."
      : ex && lqrCfg.mode === "hardware" && (lqrCfg.inputChannels.length!==1||lqrCfg.inputChannels[0]!==inOpts[0])
        ? `This example uses feedback from ${inOpts[0]}.`
      : lqrCfg.mode === "hardware" && m.inputs !== lqrCfg.outputChannels.length
        ? `Select ${m.inputs} output channels to match Matrix B, or edit the matrices.`
      : lqrCfg.mode === "hardware" && (lqrCfg.inputChannels.length>1||lqrCfg.outputChannels.length>1)
        && m.states!==lqrCfg.inputChannels.length
        ? `Select ${m.states} input channels to match Matrix A, or edit the matrices.` : "";
    ctx.setCtaState(lqrCfg.mode === "hardware" ? "Start hardware" : "Start simulation", Boolean(gate), gate);
    ctx.setSummary([
      ...(lqrCfg.mode==="simulation"&&isArd?[{label:"Output",value:lqrCfg.outputMode==="free"?"Free output":"PWM (0–5 V)"}]:[]),
      ctx.state.lqrMatricesReady ? {label:"States",value:String(m.states)} : {label:"Matrices required",value:"Not configured"},
      { label: "Reference", value: ctx.state.lqrReferenceEnabled
        ? (reference.mode === "file" ? (fileRows > 1 ? "Trajectory" : "Fixed file") : "Manual") : "Off" },
      { label: "Inputs", value: lqrCfg.inputChannels.join(", ") },
      { label: "Outputs", value: lqrCfg.outputChannels.join(", ") },
      ...(lqrCfg.mode==="hardware"&&lqrCfg.outputChannels.length>1
        ? [{label:"Wired virtual actuator",value:benchWiring(ctx.state).actuator}] : []),
      { label: "Requested rate", value: formatRate(lqrCfg.ts) },
      { label: "Sample spacing", value: formatSpacing(lqrCfg.ts) },
      { label: "Duration", value: `${lqrCfg.dur} s` },
      { label: "Save to", value: ctx.state.saveData ? recordingDestination(ctx.state.savePath) : "Off" },
    ], lqrCfg.ts * 1000);
  };
  syncSummary();
  pane.querySelectorAll<HTMLDetailsElement>("[data-lqr-in],[data-lqr-out]").forEach(bindChannelPicker);

  pane.querySelectorAll<HTMLButtonElement>("[data-lqr-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      lqrCfg.mode = btn.dataset.lqrMode as "hardware" | "simulation";
      ctx.rerender();
    });
  });
  pane.querySelector("[data-lqr-edit-matrices]")!.addEventListener("click", () => openLqrMatricesDialog(ctx));
  pane.querySelector("[data-lqr-edit-ref]")!.addEventListener("click", () => openLqrReferenceDialog(ctx));
  pane.querySelectorAll("input,select").forEach((el) => {
    el.addEventListener("input", syncSummary);
    el.addEventListener("change", syncSummary);
  });
  bindControlTerminal(pane, ctx);
  bindOutputSectionEvents(pane, ctx, syncSummary);

  ctx.setFooterAction(async () => {
    syncSummary();
    const m = ctx.state.lqrMatrices;
    const ref = ctx.state.lqrReference;
    const rows = ref.mode === "file" ? ref.trajectory : null;
    const reference = ctx.state.lqrReferenceEnabled ? {
      x_ref: rows ? rows.map(row => row.slice(0, m.states)) : ref.xRef,
      u_eq: rows ? rows.map(row => row.length === m.states ? Array(m.inputs).fill(0) : row.slice(m.states)) : ref.uEq,
    } : { x_ref: Array(m.states).fill(0), u_eq: Array(m.inputs).fill(0) };

    const runDuration = lqrCfg.dur;
    ctx.setFooterStatus("Running LQR control loop…");
    const cfg = {
      A: m.A,
      B: m.B,
      C: m.C,
      D: m.D,
      Q: m.Q,
      R: m.R,
      mode: lqrCfg.mode,
      output_mode: isArd ? lqrCfg.outputMode : "free",
      input_channel: lqrCfg.inputChannels[0],
      output_channel: lqrCfg.outputChannels[0],
      input_channels: lqrCfg.inputChannels,
      output_channels: lqrCfg.outputChannels,
      ts: lqrCfg.ts,
      session_duration: runDuration,
      desktop_archive: true,
      ...reference,
    };
    type TraceKey="outputs"|"x"|"state_error"|"inputs";
    type LqrHeader=OutputHeader & {columns:Record<TraceKey,number>};
    type LqrFrame={time:number[];acquired:number;done:boolean;result?:any} & Record<TraceKey,number[][]>;
    const methods={next:"lqr_next",stop:"lqr_stop",retainOnError:true};
    const header=await ctx.runtime.engineCall<LqrHeader>("lqr_start",cfg);
    const isRt = ctx.state.plotMode === "realtime";
    const record=ctx.state.saveData;
    const enabled=Object.values(lqrCfg.axes).some(Boolean);
    if(!isRt||!enabled){
      const entry=await deferredOutput(pane,ctx,"LQR Control",header,runDuration,methods);
      if(!pane.isConnected)return;
      if(entry.stopped||ctx.state.plotMode==="off"||!enabled){
        if(record&&entry.result)await downloadZip("lqr_control",entry.result.artifacts);
        if(entry.error)ctx.setFooterStatus(`LQR control stopped: ${entry.error}`,"alert");
        else ctx.setFooterStatus(`LQR loop ${entry.stopped?"stopped":"finished"} (${entry.result?.time.length??0} samples${ctx.state.plotMode==="off"?", plot Off":""}).`);
        return;
      }
      renderLqr(entry.result);
    }else{
      await renderLqr();
    }

    async function renderLqr(final?: any){
      const dlgBody = document.createElement("div");
      dlgBody.setAttribute("data-lqr-results", "true");
      dlgBody.innerHTML = '<span role="status" data-lqr-stream-msg class="visually-hidden"></span>';
      const specs = ([
        {key:"y",axis:"Outputs (y)",prefix:"Output",field:"outputs"},
        {key:"x",axis:"States (x)",prefix:"State",field:"x"},
        {key:"e",axis:"State Error (e)",prefix:"Error",field:"state_error"},
        {key:"u",axis:"Control Effort (u) [V]",prefix:"Control",field:"inputs"},
      ] as const).filter(spec=>lqrCfg.axes[spec.key]);
      const time:number[]=final?.time??[];
      const data=specs.map(spec=>Array.from({length:header.columns[spec.field]},(_,j)=>
        final?.[spec.field].map((row:number[])=>row[j])??[] as number[]));
      const wantedHeight = Math.max(360, 220 * specs.length);
      const available = Math.min(wantedHeight, window.innerHeight * .9);
      // Desktop plots distribute the drawable height equally, with additional
      // room for the bottom panel's time label, native legend and shared bars.
      const scrollPlots=specs.length>2;
      // Keep vertical labels legible rather than shrinking a tall stack into the viewport.
      const drawableHeight=Math.max(scrollPlots?128:44,Math.floor((available-30-22-52*specs.length-8*specs.length-
        15*(specs.length-1)-48)/specs.length));
      const panels: PlotOptions[] = specs.map((s, i) => ({
        yLabel:s.axis, xLabel:i === specs.length-1 ? "Time (s)" : "",
        hideXLabel:i !== specs.length-1,
        x:time, live:true, desktopAxes:true, releaseGrid:true,desktopTickLabels:true,readableYTicks:true,
        axisInsets:{left:68,top:8,right:4,bottom:i===specs.length-1?48:15},
        showPwmAxis:s.key === "u" && isArd && (lqrCfg.mode === "hardware" || lqrCfg.outputMode === "arduino_pwm"),
        pwmLabel:"PWM Duty Cycle",
        height:drawableHeight+8+(i===specs.length-1?48:15),
        series:data[i].map((values:number[], j:number) => ({
          label:`${s.prefix} (${s.key}${j+1})`, stepMode:s.key === "u", data:values,
        })),
      }));
      const graph = new PydaqMultiPlot({live:true, linkX:true, panels});
      graph.element.querySelector("[data-mp-png]")!.textContent="Save PNG";
      dlgBody.appendChild(graph.element);
      const controller=new AbortController();
      const msgEl = dlgBody.querySelector<HTMLElement>("[data-lqr-stream-msg]")!;
      const save=async()=>{
        if(final?.time.length)await downloadZip("lqr_control",final.artifacts);
      };
      const { dialog } = openPydaqDialog({
        breadcrumb: ["PYDAQ", "LQR Control", isRt ? "Real-time plot" : "Plot"],
        body: dlgBody,
        width: "960px", height: wantedHeight + "px",
        onClose: () => {
          controller.abort();
          graph.panels.forEach(p => p.destroy());
          if (record && final) void save().catch(err => ctx.setFooterStatus(String(err),"alert"));
        },
        actions: [
          ...(isRt ? [{ label: "Stop", attr: "data-stream-stop", onClick: () => controller.abort() }] : []),
          { label: "Export ZIP (.dat)", attr: "data-lqr-export", disabled: !final, onClick: save },
          { label: record ? "Save and close" : "Close", primary: true, onClick: (c) => c() },
        ],
      });
      dialog.classList.add("lqr-plot-window");
      dialog.setAttribute("aria-label", lqrCfg.mode === "simulation" ? "LQR Simulation" : "LQR Control");
      if(scrollPlots){
        dialog.setAttribute("data-lqr-scroll-plots","");
        const viewport=dialog.querySelector<HTMLElement>(".pydaq-dialog-main")!;
        viewport.tabIndex=0;
        viewport.setAttribute("role","region");
        viewport.setAttribute("aria-label","LQR results plots");
      }
      installPlotWindowActions(dialog);
      const stopBtn = dialog.querySelector<HTMLButtonElement>("[data-stream-stop]");
      const progress=(shown:number)=>{
        dlgBody.dataset.shown=String(shown);
        graph.setStatus(`Samples ${shown} · Period ${Number((lqrCfg.ts*1000).toFixed(6))} ms · Gaps 0`);
        if(isRt)msgEl.textContent=`Streaming LQR cycle ${shown} / ${header.total}`;
      };
      if(isRt){
        const outcome=await driveOutput<LqrFrame>(ctx,header,runDuration,controller.signal,frame=>{
          time.push(...frame.time);
          for(const [i,spec] of specs.entries()){
            const rows=frame[spec.field];
            data[i].forEach((values:number[],j:number)=>values.push(...rows.map(row=>row[j])));
            graph.panels[i].setSeriesData(time,data[i]);
          }
          progress(frame.acquired);
        },methods);
        final=outcome.result;
        if(!pane.isConnected)return;
        if(!dialog.isConnected){if(record)await save();return;}
        if(stopBtn)stopBtn.disabled=true;
        dialog.querySelector<HTMLButtonElement>("[data-lqr-export]")!.disabled=!final?.time.length;
        if(outcome.error){
          msgEl.classList.remove("visually-hidden");
          msgEl.setAttribute("role","alert");
          msgEl.textContent=`LQR control stopped: ${outcome.error}`;
          ctx.setFooterStatus(msgEl.textContent,"alert");
          return;
        }
        msgEl.textContent=outcome.stopped?`Stopped at cycle ${time.length} / ${header.total}.`:`LQR finished (${time.length} samples).`;
        ctx.setFooterStatus(`LQR loop ${outcome.stopped?"stopped":"finished"} (${time.length} samples).`);
      }else{
        progress(time.length);
        ctx.setFooterStatus(`LQR loop finished (${time.length} samples).`);
      }
    }
  });
}

/* ============================================================================
   7. DATA-DRIVEN CONTROL — NCbT (1:1 match to arduino_data-driven_control.png)
   ============================================================================ */
const ddcCfg = {
  plant: "",
  mode: "hardware" as "hardware" | "simulation",
  setpoint: 2.5,
  unit: "Voltage (V)",
  ts: 0.05,
  inCh: "A0",
  outCh: "D3",
  excitation: "auto_prbs",
  collectDuration: 12,
  plantNum: [0, 0.1],
  plantDen: [1, -0.9],
  numM: [0.0, 0.0, 0.1],
  denM: [1.0, -0.9],
  beta: [[[1], [1, -1]], [[0, 1], [1, -1]]],
  l: 12,
};

type DdcDraft = Pick<typeof ddcCfg, "ts" | "setpoint" | "numM" | "denM" | "plantNum" | "plantDen" | "beta" | "l" | "excitation" | "collectDuration">;
const ddcDrafts: Partial<Record<"hardware" | "simulation", DdcDraft>> = {};
type DdcSeries = "u" | "y" | "r" | "t";
type DdcImport = {
  data: Record<DdcSeries, number[] | null>;
  labels: Partial<Record<DdcSeries, string>>;
  suppliedBy: Partial<Record<DdcSeries, DdcSeries>>;
  revisions: Partial<Record<DdcSeries, number>>;
  pending: Set<DdcSeries>;
  error: Partial<Record<DdcSeries, string>>;
  refresh?: () => void;
};
const ddcImports: Partial<Record<BoardFamily, DdcImport>> = {};
function ddcDraft(): DdcDraft {
  const {ts, setpoint, numM, denM, plantNum, plantDen, beta, l, excitation, collectDuration} = ddcCfg;
  return structuredClone({ts, setpoint, numM, denM, plantNum, plantDen, beta, l, excitation, collectDuration});
}

function parseVectorCsv(text: string, key: "u" | "y" | "r" | "t"): number[] {
  const name = { u: "applied_voltage_v", y: "measurement_v", r: "setpoint_v", t: "time_s" }[key];
  let column = 0, scale = 1;
  const vals: number[] = [];
  for (const line of text.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    if (trimmed.startsWith("#")) {
      const fields = trimmed.slice(1).trim().split(/\s+/);
      if (fields.includes("pwm_count") && key === "u") {
        column = fields.indexOf("pwm_count");
        scale = 5 / 255;
      } else if (fields.includes(name)) column = fields.indexOf(name);
      else if (fields.some(f => /(_v|_s|_count)$/.test(f))) throw Error("Missing column " + name);
      continue;
    }
    const nums = trimmed.split(/[\s,;]+/).map(Number);
    if (!Number.isFinite(nums[column])) throw Error("Invalid sample for " + name);
    vals.push(nums[column] * scale);
  }
  return vals;
}

export function renderDdcView(pane: HTMLElement, ctx: ViewContext): void {
  if (ddcCfg.plant !== ctx.state.plantId) {
    ddcCfg.plant = ctx.state.plantId;
    ddcCfg.collectDuration = ddcCfg.mode === "simulation" ? 4.33 : 12;
    ddcCfg.ts = ddcCfg.mode === "simulation" ? .01 : PLANT_METADATA[ctx.state.plantId].defaultTs;
    delete ddcDrafts.hardware;
    delete ddcDrafts.simulation;
  }
  const isArd = ctx.state.boardFamily === "arduino";
  const dev = deviceShortCode(ctx.state.boardFamily, ctx.state.device);
  const inOpts = isArd ? [...arduinoPins(ctx.state.device).analog] : nidaqInputPins(dev, ctx.state.terminal);
  const outOpts = isArd ? [...arduinoPins(ctx.state.device).pwm] : NIDAQ_AO_INDICES.map((p) => `${dev}/${p}`);
  if (!inOpts.includes(ddcCfg.inCh)) ddcCfg.inCh = inOpts[0];
  if (!outOpts.includes(ddcCfg.outCh)) ddcCfg.outCh = outOpts[0];

  let lastDdcCollect: { u: number[]; y: number[]; t: number[] } | null = null;
  const imported = ddcImports[ctx.state.boardFamily] ??= {
    data:{u:null,y:null,r:null,t:null}, labels:{}, suppliedBy:{}, revisions:{}, pending:new Set(), error:{},
  };
  const uploadedRec = imported.data;

  pane.innerHTML = `
    <div class="pydaq-section">
      <h3 class="pydaq-section-title">Session</h3>
      <div class="pydaq-row">
        <span class="pydaq-label">Mode</span>
        <div class="pydaq-segment-group" role="group" aria-label="DDC mode">
          <button type="button" class="pydaq-segment-btn" data-ddc-mode="hardware" aria-pressed="${ddcCfg.mode === "hardware"}">Hardware</button>
          <button type="button" class="pydaq-segment-btn" data-ddc-mode="simulation" aria-pressed="${ddcCfg.mode === "simulation"}">Simulation</button>
        </div>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="ddc-sp">Setpoint</label>
        <div class="pydaq-grid-2">
          <input id="ddc-sp" class="pydaq-input" data-ddc-sp type="text" inputmode="decimal" step="0.2" value="${ddcCfg.setpoint}" />
          <select class="pydaq-select" data-ddc-unit aria-label="Setpoint unit">
            <option value="Voltage (V)" ${ddcCfg.unit === "Voltage (V)" ? "selected" : ""}>Voltage (V)</option>
            <option value="Temperature (C)" ${ddcCfg.unit === "Temperature (C)" ? "selected" : ""}>Temperature (C)</option>
          </select>
        </div>
      </div>
      <div class="pydaq-row">
        <label class="pydaq-label" for="ddc-ts">Sample period (s)</label>
        <input id="ddc-ts" class="pydaq-input" data-ddc-ts type="text" inputmode="decimal" step="0.0005" min="0.0005" value="${ddcCfg.ts}" style="max-width:220px" />
      </div>
      ${controlTerminalRow(ctx, ddcCfg.mode, "ddc")}
      <div class="pydaq-row" ${ddcCfg.mode === "simulation" ? 'style="display:none"' : ""}>
        <label class="pydaq-label" for="ddc-in">Input channels</label>
        <select id="ddc-in" class="pydaq-select" data-ddc-in style="max-width:140px">
          ${inOpts.map((c) => `<option value="${c}" ${ddcCfg.inCh === c ? "selected" : ""}>${c}</option>`).join("")}
        </select>
      </div>
      <div class="pydaq-row" ${ddcCfg.mode === "simulation" ? 'style="display:none"' : ""}>
        <label class="pydaq-label" for="ddc-out">Output channels</label>
        <select id="ddc-out" class="pydaq-select" data-ddc-out style="max-width:140px">
          ${outOpts.map((c) => `<option value="${c}" ${ddcCfg.outCh === c ? "selected" : ""}>${c}</option>`).join("")}
        </select>
      </div>

    </div>

    ${ddcCfg.mode==="simulation" ? `<details class="ncbt-details" data-ddc-plant-details><summary>Simulated plant</summary>
      <div class="ncbt-tables" data-ddc-plant-fields></div></details><p class="ncbt-expression" data-ddc-plant-summary></p>`:""}
    ${renderOutputSectionHtml(ctx.state, { idPrefix: "ddc", sectionTitle: "Recording", showPlotData: false })}

    <details class="ncbt-details" data-ddc-design-details><summary>Controller design</summary>
      <div class="ncbt-tables" data-ddc-design-fields></div>
      <button class="pydaq-btn" data-ddc-settings>Open controller editor…</button>
      <div class="pydaq-row">
        <label class="pydaq-label" for="ddc-src">Excitation</label>
        <select id="ddc-src" class="pydaq-select" data-ddc-src style="max-width:220px">
          ${Object.entries({
            prbs: "PRBS", auto_prbs: "Automatic PRBS", aprbs: "APRBS", multisine: "Multisine",
            chirp: "Chirp", band_limited_noise: "Band-limited noise", ternary: "Ternary PRS",
            double_pulse: "Double pulse", last_step: "Use last Step Response", recorded: "Uploaded u, y, optional t",
          }).map(([k, title]) => `<option value="${k}" ${ddcCfg.excitation === k ? "selected" : ""}>${title}</option>`).join("")}
        </select>
      </div>
    </details><p class="ncbt-expression" data-ddc-design-sub></p><p role="alert" data-ddc-inline-issue></p>

    <details class="pydaq-disclosure">
      <summary>
        <div class="pydaq-disclosure-title">Estimate from recorded data</div>
        <div class="pydaq-disclosure-sub">Open loop uses u and y. Closed loop adds r. A combined recording can supply u, y and t.</div>
      </summary>
      <div class="pydaq-grid-2" style="margin-top:8px">
        <div class="pydaq-field"><label for="ddc-ufile">Input file u (.dat)</label><input id="ddc-ufile" data-ddc-ufile type="file" accept=".dat,.csv,.txt" /></div>
        <div class="pydaq-field"><label for="ddc-yfile">Output file y (.dat)</label><input id="ddc-yfile" data-ddc-yfile type="file" accept=".dat,.csv,.txt" /></div>
        <div class="pydaq-field"><label for="ddc-rfile">Reference r (.dat, closed loop)</label><input id="ddc-rfile" data-ddc-rfile type="file" accept=".dat,.csv,.txt" /></div>
        <div class="pydaq-field"><label for="ddc-tfile">Time file t (.dat, optional)</label><input id="ddc-tfile" data-ddc-tfile type="file" accept=".dat,.csv,.txt" /></div>
      </div>
      <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <button type="button" class="pydaq-btn" data-ddc-estimate-btn>Estimate controller</button>
        <button type="button" class="pydaq-btn" data-ddc-clear-recording hidden>Clear recording files</button>
        <span data-ddc-est-result style="font-family:var(--font-mono);font-size:12.5px;color:var(--ok-green)"></span>
      </div>
      <p role="status" data-ddc-recorded-status></p>
    </details>
  `;

  let designError="";
  const syncSummary = () => {
    ddcCfg.setpoint = Number(pane.querySelector<HTMLInputElement>("[data-ddc-sp]")!.value);
    ddcCfg.unit = pane.querySelector<HTMLSelectElement>("[data-ddc-unit]")!.value;
    ddcCfg.ts = Math.max(0.0005, Number(pane.querySelector<HTMLInputElement>("[data-ddc-ts]")!.value) || 0.05);
    ddcCfg.inCh = pane.querySelector<HTMLSelectElement>("[data-ddc-in]")!.value;
    ddcCfg.outCh = pane.querySelector<HTMLSelectElement>("[data-ddc-out]")!.value;
    ddcCfg.excitation = pane.querySelector<HTMLSelectElement>("[data-ddc-src]")!.value;
    const plantLabel=pane.querySelector<HTMLElement>("[data-ddc-plant-summary]");
    if(plantLabel)plantLabel.textContent=modelExpression("G",ddcCfg.plantNum,ddcCfg.plantDen);
    const subEl = pane.querySelector<HTMLElement>("[data-ddc-design-sub]");
    if (subEl) {
      subEl.textContent = `${modelExpression("M",ddcCfg.numM,ddcCfg.denM)} · β basis functions: ${ddcCfg.beta.length} · Instrument length: ${ddcCfg.l}`;
    }

    const dcGain = ddcCfg.denM.reduce((a, b) => a + b, 0);
    const numSum = ddcCfg.numM.reduce((a, b) => a + b, 0);
    const m1Label = Math.abs(dcGain) > 1e-9 ? `M(1) = ${(numSum / dcGain).toFixed(2)}` : "Check M(z)";

    ctx.setCtaState(ddcCfg.mode === "hardware" ? "Open hardware" : "Open simulation", Boolean(designError), designError);
    ctx.setSummary([
      { label: "Setpoint", value: `${ddcCfg.setpoint} · ${ddcCfg.unit}` },
      { label: "Reference model", value: m1Label },
      { label: "Basis functions", value: `${ddcCfg.beta.length}` },
      { label: "Excitation", value: pane.querySelector<HTMLSelectElement>("[data-ddc-src]")!.selectedOptions[0].text },
      { label: "Inputs", value: ddcCfg.inCh },
      { label: "Outputs", value: ddcCfg.outCh },
      { label: "Requested rate", value: formatRate(ddcCfg.ts) },
      { label: "Sample spacing", value: formatSpacing(ddcCfg.ts) },
      { label: "Save to", value: ctx.state.saveData ? recordingDestination(ctx.state.savePath) : "Off" },
    ], ddcCfg.ts * 1000);
  };
  const mountInline=()=>mountDesignFields(pane.querySelector("[data-ddc-plant-fields]"),pane.querySelector("[data-ddc-design-fields]")!,ddcCfg,
    issue=>{designError=issue;pane.querySelector("[data-ddc-inline-issue]")!.textContent=issue;syncSummary();});
  mountInline();
  pane.querySelector("[data-ddc-settings]")!.addEventListener("click", () => {
    editController(ddcCfg, ddcCfg.mode === "simulation", design => {
      Object.assign(ddcCfg, design);
      mountInline();
    });
  });

  const importStatus = pane.querySelector<HTMLElement>("[data-ddc-recorded-status]")!;
  const estimateButton = pane.querySelector<HTMLButtonElement>("[data-ddc-estimate-btn]")!;
  const clearImport = pane.querySelector<HTMLButtonElement>("[data-ddc-clear-recording]")!;
  const updateImport = () => {
    const files = [...new Set(Object.values(imported.labels))];
    const issue = Object.values(imported.error).find(Boolean);
    importStatus.hidden = !issue && !imported.pending.size && !files.length;
    importStatus.setAttribute("role", issue ? "alert" : "status");
    importStatus.textContent = issue ?? (imported.pending.size ? "Reading the recording…"
      : files.length ? `Loaded ${files.join(", ")}.` : "");
    estimateButton.disabled = Boolean(imported.pending.size);
    clearImport.hidden = importStatus.hidden;
  };
  imported.refresh = () => {
    if (!pane.isConnected) return;
    updateImport();
    syncSummary();
  };
  clearImport.onclick = () => {
    for(const key of Object.keys(uploadedRec) as DdcSeries[]){
      imported.revisions[key] = (imported.revisions[key] ?? 0) + 1;
      uploadedRec[key] = null;
      delete imported.error[key];
      delete imported.labels[key];
      delete imported.suppliedBy[key];
      pane.querySelector<HTMLInputElement>(`[data-ddc-${key}file]`)!.value = "";
    }
    imported.pending.clear();
    pane.querySelector("[data-ddc-est-result]")!.textContent = "";
    imported.refresh?.();
  };
  updateImport();
  const bindFile = (sel: string, key: DdcSeries) => {
    pane.querySelector<HTMLInputElement>(sel)?.addEventListener("change", async (e) => {
      const input = e.target as HTMLInputElement;
      const f = input.files?.[0];
      const revision = imported.revisions[key] = (imported.revisions[key] ?? 0) + 1;
      for(const k of Object.keys(uploadedRec) as DdcSeries[]) {
        if(k===key || imported.suppliedBy[k]===key){
          uploadedRec[k]=null;
          delete imported.suppliedBy[k];
          delete imported.labels[k];
        }
      }
      delete imported.error[key];
      if (!f) { imported.pending.delete(key); updateImport(); return; }
      imported.pending.add(key);
      updateImport();
      try {
        const text = await f.text();
        const firstData = text.split(/\r\n?|\n/).find(line=>line.trim()&&!line.trim().startsWith("#"));
        const canonical = /^(prbs|excitation|measurement|control_action)\.dat$/i.test(f.name);
        const webHeader = /^\s*#[^\r\n]*(?:_v|_s|_count)\b/.test(text);
        const useNative = /\.dat$/i.test(f.name) && !firstData?.includes(";") && (canonical || !webHeader);
        const columns = useNative
          ? await ctx.runtime.engineCall<Partial<Record<DdcSeries, number[]>>>("read_ddc_recording", {name:f.name,key,text})
          : {[key]:parseVectorCsv(text,key)};
        if (imported.revisions[key] !== revision) return;
        for(const [field,values] of Object.entries(columns) as [DdcSeries,number[]][]){
          if(field!==key && (imported.pending.has(field)||uploadedRec[field]))continue;
          uploadedRec[field]=values;
          imported.suppliedBy[field]=key;
          imported.labels[field]=f.name;
        }
      } catch (err) {
        if (imported.revisions[key] !== revision) return;
        input.value = "";
        imported.error[key] = err instanceof Error ? err.message : String(err);
      } finally {
        if (imported.revisions[key] === revision) {
          imported.pending.delete(key);
          imported.refresh?.();
        }
      }
    });
  };
  bindFile("[data-ddc-ufile]", "u");
  bindFile("[data-ddc-yfile]", "y");
  bindFile("[data-ddc-rfile]", "r");
  bindFile("[data-ddc-tfile]", "t");

  estimateButton.addEventListener("click", async () => {
    syncSummary();
    const out = pane.querySelector<HTMLElement>("[data-ddc-est-result]")!;
    if (Object.values(imported.error).some(Boolean) || imported.pending.size) {
      out.className = "err-badge";
      out.textContent = "Resolve the recording file error before estimating.";
      return;
    }
    const data = Object.values(uploadedRec).some(Boolean) ? uploadedRec : lastDdcCollect;
    const uVec = data?.u;
    const yVec = data?.y;
    if (!uVec || !yVec) {
      out.className = "err-badge";
      out.textContent = "Upload u and y .dat files (or run a cycle first).";
      return;
    }
    out.className = "";
    out.textContent = "Estimating NCbT controller…";
    try {
      const res = await ctx.runtime.engineCall("estimate_ddc_from_data", {
        ts: ddcCfg.ts,
        u: uVec,
        y: yVec,
        ...(uploadedRec.r ? { r: uploadedRec.r } : {}),
        ...(data?.t ? { t: data.t } : {}),
        num_m: ddcCfg.numM,
        den_m: ddcCfg.denM,
        l: ddcCfg.l,
        beta: ddcCfg.beta,
      });
      out.className = "ok-badge";
      out.textContent = `${res.mode === "closed_loop" ? "Closed-loop" : "Open-loop"} NCbT: rho = [${res.rho.map((v: number) => v.toFixed(4)).join(", ")}]`;
    } catch (err) {
      out.className = "err-badge";
      out.textContent = err instanceof Error ? err.message : String(err);
    }
  });

  pane.querySelectorAll<HTMLButtonElement>("[data-ddc-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.ddcMode as "hardware" | "simulation";
      if (mode === ddcCfg.mode) return;
      ddcDrafts[ddcCfg.mode] = ddcDraft();
      const defaults = mode === "simulation" ? {
        ts:.01, setpoint:2.5, plantNum:[0, .2], plantDen:[1, -.8],
        numM:[0, .25], denM:[1, -.75], l:20, excitation:"auto_prbs", collectDuration:4.33,
      } : {ts:PLANT_METADATA[ctx.state.plantId].defaultTs, excitation:"auto_prbs", collectDuration:12};
      Object.assign(ddcCfg, ddcDrafts[mode] ?? defaults, {mode});
      ctx.rerender();
    });
  });
  pane.querySelectorAll("input,select").forEach((el) => {
    if (el.getAttribute("type") === "file") return;
    el.addEventListener("input", syncSummary);
    el.addEventListener("change", syncSummary);
  });
  bindControlTerminal(pane, ctx);
  bindOutputSectionEvents(pane, ctx, syncSummary);

  ctx.setFooterAction(async () => {
    syncSummary();
    ctx.setFooterStatus("NCbT session ready.");
    const boardLow = isArd || ctx.state.device.includes("6008") ? 0 : -10;
    const boardHigh = boardLow === 0 ? 5 : 10;
    const args = {
      u_min:boardLow, u_max:boardHigh,
      ...(ddcCfg.mode === "simulation" ? {
        plant_num: ddcCfg.plantNum, plant_den: ddcCfg.plantDen,
        seed:1, ao_min:0, ao_max:4, prbs_bits:5, var_tb:14,
      } : {}),
      mode: ddcCfg.mode,
      input_channel: ddcCfg.inCh,
      output_channel: ddcCfg.outCh,
      ts: ddcCfg.ts,
      setpoint: ddcCfg.setpoint,
      l: ddcCfg.l,
      num_m: ddcCfg.numM,
      den_m: ddcCfg.denM,
      beta: ddcCfg.beta,
      excitation_source: ddcCfg.excitation,
      ...(ddcCfg.excitation === "recorded" ? {
        u: uploadedRec.u, y: uploadedRec.y, ...(uploadedRec.t ? { time: uploadedRec.t } : {}),
      } : {}),
      collect_duration: ddcCfg.collectDuration,
      control_duration: ddcCfg.mode === "simulation" ? 2 : 8,
    };
    let res: any;
    let tab: "collect" | "control" = "collect";
    let curPlot: PydaqMultiPlot | null = null;
    let stopped = false, revision = 0;
    let sessionClock = new AbortController();
    let timer = 0;
    const dlgBody = document.createElement("div");
    dlgBody.dataset.ddcPhase = "idle";
    dlgBody.innerHTML = `
      <div class="ddc-state"><strong>State: <span data-ddc-state>IDLE</span></strong> <span data-ddc-stream-msg role="status">Configure the experiment and press Start complete cycle.</span></div>
      <div class="ddc-meter"><progress data-ddc-progress value="0" max="100" aria-label="Cycle progress"></progress><span data-ddc-percent aria-hidden="true">0%</span></div>
      <div class="tab-strip" role="tablist">
        <button type="button" class="tab-btn" data-ddc-tab="collect" aria-selected="true">01 Excitation collection</button>
        <button type="button" class="tab-btn" data-ddc-tab="control" aria-selected="false">02 Closed-loop control</button>
      </div>
      <div class="ddc-session-body">
        <aside class="ddc-inspector" data-ddc-inspector>
          <section data-ddc-side="collect"><fieldset><legend>Excitation</legend>
            <label>Excitation<select class="pydaq-select" aria-label="Excitation" data-ddc-session-source></select></label>
            <button type="button" class="pydaq-btn" data-ddc-configure>Configure signal</button>
            <label>Session duration (s)<input data-ddc-session-duration data-ddc-fixed type="text" inputmode="decimal" min=".1" max="3600" step="any" value="${args.collect_duration}"></label>
            <small data-ddc-excitation></small></fieldset>
            <fieldset><legend>Control limits</legend>
            <label>Minimum<input data-ddc-session-umin data-ddc-fixed type="text" inputmode="decimal" min="${boardLow}" max="${boardHigh}" step="any" value="${args.u_min}"></label>
            <label>Maximum<input data-ddc-session-umax data-ddc-fixed type="text" inputmode="decimal" min="${boardLow}" max="${boardHigh}" step="any" value="${args.u_max}"></label>
            <small>Applies to PRBS excitation and closed-loop output.</small>
            </fieldset><fieldset><legend>Collection indicators</legend><p>Applied input: <output data-ddc-value="u">0.0000 V</output></p><p>Output y: <output data-ddc-value="y">0.0000 V</output></p></fieldset>
          </section>
          <section data-ddc-side="control" hidden><fieldset><legend>Control parameters</legend><label>Setpoint<input data-ddc-session-sp type="text" inputmode="decimal" step="any" value="${args.setpoint}"></label>
            <button class="pydaq-btn" data-ddc-apply-sp>Apply</button>
            <label>Session duration (s)<input data-ddc-session-control-time data-ddc-fixed type="text" inputmode="decimal" min=".1" max="3600" step="any" value="${args.control_duration}"></label>
            </fieldset><fieldset><legend>Estimated controller</legend><span>Coefficients ρ</span><pre data-ddc-design-result></pre>
            <dl class="ddc-design-stats"><div><dt>Samples</dt><dd data-ddc-used>0</dd></div><div><dt>Estimation time</dt><dd data-ddc-elapsed>0.00000 s</dd></div><div><dt>Status</dt><dd data-ddc-status>Not estimated</dd></div></dl></fieldset>
            <details><summary>Controller settings</summary><pre data-ddc-config></pre></details>
            <fieldset><legend>Real-time indicators</legend><p>Output y: <output data-ddc-value="measurement">0.0000 V</output></p>
            <p>Input u: <output data-ddc-value="action">0.0000 V</output></p>
            <p>Reference: <output data-ddc-last-reference></output></p></fieldset>
          </section>
        </aside><div data-ddc-plot></div>
      </div><p class="ddc-summary" data-ddc-summary>Ready to start</p>`;
    dlgBody.querySelector("[data-ddc-config]")!.textContent = `Instrument length: ${args.l}\nM(z) numerator: ${JSON.stringify(args.num_m)}\nM(z) denominator: ${JSON.stringify(args.den_m)}\nController basis β: ${JSON.stringify(args.beta)}`;
    const referenceIndicator = dlgBody.querySelector<HTMLElement>("[data-ddc-last-reference]")!;
    referenceIndicator.textContent = `${args.setpoint.toFixed(4)} V`;
    const source = dlgBody.querySelector<HTMLSelectElement>("[data-ddc-session-source]")!;
    const configure = dlgBody.querySelector<HTMLButtonElement>("[data-ddc-configure]")!;
    const sourceHint = dlgBody.querySelector<HTMLElement>("[data-ddc-excitation]")!;
    const mainSource=pane.querySelector<HTMLSelectElement>("[data-ddc-src]")!;
    for(const option of mainSource.options) if(option.value!=="auto_prbs") source.add(new Option(option.text,option.value));
    source.value=args.excitation_source==="auto_prbs"?"prbs":args.excitation_source;
    const prbs={auto:args.excitation_source==="auto_prbs",bits:args.prbs_bits??7,hold:args.var_tb??3,seed:args.seed??101,
      low:args.ao_min??1,high:args.ao_max??4};
    const sourceSettings: Record<string,SourceParams> = {};
    const isWave=()=>!["prbs","last_step","recorded"].includes(source.value);
    const updateSource=()=>{
      args.excitation_source=source.value==="prbs" && prbs.auto ? "auto_prbs":source.value;
      configure.disabled=running || ["last_step","recorded"].includes(source.value);
      sourceHint.textContent=source.value==="prbs" && prbs.auto ? "Auto PRBS · step test runs automatically when collection starts."
        : isWave() ? (sourceSettings[source.value] ? sources[source.value]+" configured." : "Configure the selected excitation before starting.") : "";
      validate();
    };
    const msgEl = dlgBody.querySelector<HTMLElement>("[data-ddc-stream-msg]")!;
    const summary = dlgBody.querySelector<HTMLElement>("[data-ddc-summary]")!;
    const state = dlgBody.querySelector<HTMLElement>("[data-ddc-state]")!;
    const progress = dlgBody.querySelector<HTMLProgressElement>("[data-ddc-progress]")!;
    const setProgress=(value:number)=>{progress.value=value;dlgBody.querySelector("[data-ddc-percent]")!.textContent=Math.round(value)+"%";};
    const plotHost=dlgBody.querySelector<HTMLElement>("[data-ddc-plot]")!;
    const sizePlots=()=>{if(curPlot) for(const p of curPlot.panels)
      p.setHeight(Math.max(64,plotHost.clientHeight/curPlot.panels.length-29));};
    const plotResize=new ResizeObserver(sizePlots);
    plotResize.observe(plotHost);
    let hasData=false;
    const renderTab = () => {
      curPlot?.destroy();
      const host = dlgBody.querySelector<HTMLElement>("[data-ddc-plot]")!;
      const collect = tab === "collect";
      for (const section of dlgBody.querySelectorAll<HTMLElement>("[data-ddc-side]")) section.hidden = section.dataset.ddcSide !== tab;
      for (const button of dlgBody.querySelectorAll<HTMLButtonElement>("[data-ddc-tab]")) button.setAttribute("aria-selected", String(button.dataset.ddcTab === tab));
      const data = res?.[tab], x: number[] = data?.time ?? [];
      hasData=x.length>0;
      const axis:Partial<PlotOptions>=hasData?{desktopAxes:true}:{desktopAxes:true,x:[0,1],yRange:[0,1]};
      const pwm=isArd;
      const panels: PlotOptions[] = collect ? [{ x,...axis, xLabel:"Time (s)", yLabel:"Voltage (V)", showPwmAxis:pwm && args.mode==="hardware",
        series:[{label:"Input u", data:data?.u ?? [], color:"#214788", stepMode:true}, {label:"Output y", data:data?.y ?? [], color:"#005452"}], height:392 }] : [
        {x, ...axis, xLabel:"", yLabel:"Voltage (V)", hideXLabel:true, series:[
          {label:"Reference",data:data?.setpoint ?? [],color:"#973909",dash:[5,3]}, {label:"Measurement",data:data?.measured ?? [],color:"#005452"}],height:189},
        {x,...axis,xLabel:"Time (s)",yLabel:"Control u (V)",showPwmAxis:pwm,pwmLabel:"PWM",series:[
          {label:"Control u",data:data?.applied ?? [],color:"#214788",stepMode:true}],height:203}
      ];
      curPlot = new PydaqMultiPlot({panels,hideToolbar:true,linkX:true});
      host.replaceChildren(curPlot.element);sizePlots();
    };
    dlgBody.querySelectorAll<HTMLButtonElement>("[data-ddc-tab]").forEach(b => {
      b.onclick = () => { tab = b.dataset.ddcTab as typeof tab; renderTab(); };
    });
    let running = false;
    let stopRequest:Promise<unknown>|undefined;
    let startedRequest:Promise<any>|undefined, workerSession:number|undefined;
    const stop = () => {
      if(running && !stopRequest && startedRequest){
        stopRequest=startedRequest.then(header=>ctx.runtime.engineCall("ddc_stop",{session:header.session,include_frame:true})).then(result=>{
          if(result.frame){
            res=result.frame;
            dlgBody.dataset.count=String(res.control?.time.length??res.collect.time.length);
          }
        }).catch(err=>{
          ctx.setFooterStatus(String(err),"alert");
        });
      }
      sessionClock.abort();
      stopped = true;
      revision++;
      window.clearTimeout(timer);
    };
    const save = async () => {
      await stopRequest;
      if (!res) return;
      const files = res.artifacts ?? await ctx.runtime.engineCall("ddc_export", {
        session: workerSession, collection: res.collect.time.length, control: res.control?.time.length ?? 0,
      });
      return downloadZip("data_driven_control", files);
    };
    const record = ctx.state.saveData;
    let recording:Promise<ArchiveDelivery|undefined>|undefined;
    const saveRecording=()=>recording??=save().catch(e=>{recording=undefined;throw e;});
    const archiveNotice=(delivered:ArchiveDelivery|undefined)=>
      delivered==="folder" ? "Recording saved to the selected folder" :
      delivered==="folder-failed" ? "Folder unavailable; ZIP download requested" :
      delivered==="download" ? "ZIP download requested" : "No recording";
    const { dialog } = openPydaqDialog({
      breadcrumb: ["NCbT", ddcCfg.mode === "simulation" ? "Simulation" : isArd ? "Arduino" : "NI-DAQ"],
      headerRight: "Sample period · " + formatSpacing(args.ts) + " (" + formatRate(args.ts) + ")",
      footerLeft: record ? "Save to   " + escapeHtml(recordingDestination(ctx.state.savePath)) : "Save data off",
      body: dlgBody,
      width: "1160px", height: "740px",
      beforeClose: async()=>{
        if(!running)return true;
        if(isArd) {
          const approved=await new Promise<boolean>(resolve=>{
            let yes=false;
            openPydaqDialog({breadcrumb:["Stop experiment"],body:"Stop the active experiment and close?",width:"380px",
              actions:[{label:"No",primary:true,onClick:close=>close()},
                       {label:"Yes",onClick:close=>{yes=true;close();}}],
              onClose:()=>resolve(yes)});
          });
          if(!approved)return false;
        }
        stop();
        await stopRequest;
        return true;
      },
      onClose: () => {
        stop();
        plotResize.disconnect();curPlot?.destroy();
        if (record) void saveRecording().catch(err => ctx.setFooterStatus(String(err)));
      },
      actions: [
        { label: "Export ZIP (.dat)", disabled: true, attr: "data-ddc-export", onClick: save },
        { label: "Start complete cycle", primary:true, attr:"data-ddc-start", onClick: () => void start() },
        { label: "Stop", disabled:true, attr: "data-stream-stop", onClick: async () => {
          stop();
          stopButton.disabled=true;
          dlgBody.dataset.ddcPhase="stopping";
          state.textContent="STOPPING";
          await stopRequest;
          dlgBody.dataset.ddcPhase = "stopped"; state.textContent = "STOPPED"; setReady();
          dialog.querySelector<HTMLButtonElement>("[data-ddc-export]")!.disabled = !res;
          dialog.querySelector<HTMLButtonElement>("[data-stream-stop]")!.disabled = true;
          msgEl.textContent = `NCbT stopped · ${dlgBody.dataset.count ?? 0} samples in current phase.`;
          ctx.setFooterStatus(msgEl.textContent);
        } },
        { label: "Close", primary: false, onClick: (c) => c() },
      ],
    });
    dialog.classList.add("ddc-cycle-window");
    const startButton = dialog.querySelector<HTMLButtonElement>("[data-ddc-start]")!;
    const stopButton = dialog.querySelector<HTMLButtonElement>("[data-stream-stop]")!;
    const exportButton = dialog.querySelector<HTMLButtonElement>("[data-ddc-export]")!;
    let phaseStart = performance.now();
    let clockPhase:"collect"|"control"|undefined;
    let clockCount=0,clockTotal=0;
    const fixed = Array.from(dlgBody.querySelectorAll<HTMLInputElement>("[data-ddc-fixed]"));
    const sessionInput = (name:string) => dlgBody.querySelector<HTMLInputElement>(`[data-ddc-session-${name}]`)!;
    const applySetpoint = dlgBody.querySelector<HTMLButtonElement>("[data-ddc-apply-sp]")!;
    let referenceBeforeControl: number | undefined;
    const referenceUpdates: { first: number; value: number }[]=[];
    const validate = () => {
      const lower=numericValue(sessionInput("umin")), upper=numericValue(sessionInput("umax"));
      const problem = source.value === "recorded" &&
            (imported.pending.size || Object.values(imported.error).some(Boolean))
        ? "Resolve the recording file error before starting."
        : fixed.some(field => !field.value || !field.validity.valid) ? "Check the session durations and control limits."
        : lower >= upper ? "Minimum control output must be below maximum."
        : lower > 0 || upper < 0 ? "Control limits must include the fixed safe output of 0 V." : "";
      startButton.disabled = running || Boolean(problem) || (isWave() && !sourceSettings[source.value]);
      if (problem || !running) msgEl.textContent = problem || "Configure the experiment and press Start complete cycle.";
      return !problem;
    };
    source.onchange=updateSource;
    configure.onclick=async()=>{
      const kind=source.value, bounds=[numericValue(sessionInput("umin")),numericValue(sessionInput("umax"))];
      if(kind==="prbs"){editCyclePrbs(prbs,bounds,isArd,updateSource);return;}
      try {
        const duration=numericValue(sessionInput("duration")), ts=args.ts;
        const cycle={cycle_mode:args.mode, bounds};
        const previous=sourceSettings[kind] ?? (await ctx.runtime.engineCall<SignalPreview>("preview_signal_source",{kind,ts,duration,...cycle})).params;
        if(!dlgBody.isConnected || source.value!==kind || running)return;
        openSourceEditor(ctx,"NCbT",kind,ts,duration,previous,values=>{sourceSettings[kind]=values;updateSource();},
          isArd && args.mode!=="simulation" ? args.output_channel+" PWM":undefined,cycle);
      }catch(e){msgEl.textContent=String(e);}
    };
    updateSource();
    for (const field of fixed) field.addEventListener("input",validate);
    sessionInput("sp").addEventListener("input", () => {applySetpoint.disabled=!Number.isFinite(numericValue(sessionInput("sp")));});
    applySetpoint.onclick = () => {
      const value = numericValue(sessionInput("sp"));
      if (!Number.isFinite(value)) return;
      args.setpoint = value;
      if (running) {
        if (clockPhase==="control") {
          const first=Math.ceil((performance.now()-phaseStart)/(args.ts*1000));
          const previous=referenceUpdates.at(-1);
          if (previous?.first===first) previous.value=value;
          else referenceUpdates.push({first,value});
        } else {
          referenceBeforeControl=value;
        }
      }
      msgEl.textContent = running ? `Setpoint scheduled: ${value.toFixed(4)} V.` : "Setpoint will be used in the next run.";
    };
    const setReady = () => {
      running=false; fixed.forEach(field => {field.disabled=false;}); source.disabled=false;
      updateSource(); stopButton.disabled=true; exportButton.disabled=!res;
    };
    const advance = async () => {
      if (stopped) return;
      const run = revision;
      try {
        const previous = res;
        let result;
        if(workerSession===undefined){
          startedRequest=ctx.runtime.engineCall("ddc_start",{...args,clocked:true});
          result=await startedRequest;
          if(stopped||run!==revision)return;
          workerSession=result.session;
        }else{
          let count=1;
          if(clockPhase && (clockPhase==="control" || previous?.phase!=="estimate")){
            const batch=clockCount?Math.max(1,Math.round(.06/args.ts)):1;
            const done=clockCount>=clockTotal;
            const deadline=done?Math.max((clockTotal-1)*args.ts,
                clockPhase==="collect"?args.collect_duration:args.control_duration):
                (Math.min(clockTotal,clockCount+batch)-1)*args.ts;
            if(!await sampleClock([deadline],phaseStart,sessionClock.signal,()=>{}))return;
            count=Math.max(1,Math.min(256,clockTotal-clockCount,
                  1+Math.floor((performance.now()-phaseStart)/(args.ts*1000))-clockCount));
          }
          if(stopped||run!==revision)return;
          let reference=referenceBeforeControl;
          referenceBeforeControl=undefined;
          if (clockPhase==="control") {
            while (referenceUpdates.length && referenceUpdates[0].first<=clockCount) {
              reference=referenceUpdates.shift()!.value;
            }
            // Give backlogged scans the reference they would have seen at their deadlines.
            if (referenceUpdates.length) count=Math.min(count,referenceUpdates[0].first-clockCount);
          }
          const update=reference===undefined?{}:{setpoint:reference};
          result=await ctx.runtime.engineCall("ddc_next",{...update,session:workerSession,count});
        }
        if (stopped || run !== revision) return;
        if(result.phase==="collection_ready"||result.phase==="control_ready"){
          clockPhase=result.phase==="collection_ready"?"collect":"control";
          clockCount=0;clockTotal=result.total;phaseStart=performance.now();
          timer=window.setTimeout(advance,0);
          return;
        }
        const phase=result.control?"control":"collect";
        clockCount=result[phase].time.length;
        if(result.phase==="estimate")clockPhase=undefined;
        if(result.phase==="done" && !await sampleClock([args.control_duration],phaseStart,sessionClock.signal,()=>{}))return;
        if (stopped || run !== revision) return;
        res = result;
        dlgBody.dataset.ddcPhase = res.phase;
        if (!previous?.control && res.control) {
          tab = "control";
          curPlot?.destroy();
          curPlot = null;
          lastDdcCollect = {u: res.collect.u, y: res.collect.y, t: res.collect.time};
          const rho = dlgBody.querySelector<HTMLElement>("[data-ddc-design-result]")!;
          dlgBody.querySelector("[data-ddc-used]")!.textContent=String(res.collect.time.length);
          dlgBody.querySelector("[data-ddc-elapsed]")!.textContent=res.estimation_seconds.toFixed(5)+" s";
          dlgBody.querySelector("[data-ddc-status]")!.textContent="Valid";
          rho.dataset.ddcRho = "";
          rho.textContent = "[" + res.rho.map((v:number)=>Number(v.toFixed(10))).join(", ") + "]";
        }
        const data = res[phase];
        state.textContent = ({collect:"COLLECTING",estimate:"DESIGNING",control:"CONTROLLING",done:"FINISHED"} as Record<string,string>)[res.phase] ?? "";
        for (const [label, values] of Object.entries({u:res.collect.u, y:res.collect.y, measurement:res.control?.measured, action:res.control?.applied})) {
          if (Array.isArray(values) && values.length) dlgBody.querySelector(`[data-ddc-value="${label}"]`)!.textContent = values.at(-1).toFixed(4) + " V";
        }
        const count = data.time.length;
        if (res.control?.setpoint?.length) referenceIndicator.textContent=res.control.setpoint.at(-1).toFixed(4)+" V";
        dlgBody.dataset.count = String(count);
        if (!curPlot || (!hasData && tab === phase)) renderTab();
        else if (tab === phase) {
          curPlot.panels[0].setSeriesData(data.time, tab === "collect" ? [data.u, data.y] : [data.setpoint, data.measured]);
          if (tab === "control") curPlot.panels[1].setSeriesData(data.time,[data.applied]);
          curPlot.setStatus(`Samples ${count} · Period ${formatSpacing(args.ts)}`);
        }
        setProgress(phase === "collect" ? Math.min(50,50*count/(1+args.collect_duration/args.ts)) : 50+Math.min(50,50*count/(1+args.control_duration/args.ts)));
        if(res.phase==="estimate") dlgBody.querySelector("[data-ddc-status]")!.textContent="Estimating";
        if (res.phase === "estimate") {
          lastDdcCollect = {u: data.u, y: data.y, t: data.time};
          msgEl.textContent = `Estimating NCbT coefficients · ${count} samples · ${data.time.at(-1).toFixed(3)} s`;
          // Let the browser paint the transition before starting the worker fit.
          timer = window.setTimeout(advance, 16);
          return;
        }
        if (res.phase === "done") {
          dialog.querySelector<HTMLButtonElement>("[data-ddc-export]")!.disabled = false;
          dialog.querySelector<HTMLButtonElement>("[data-stream-stop]")!.disabled = true;
          dlgBody.querySelector("[data-ddc-config]")!.append(`\nC(q⁻¹) num = [${res.tf_num}] / den = [${res.tf_den}]`);
          setReady(); setProgress(100);
          msgEl.textContent = "Complete cycle finished.";
          summary.textContent=`Collection ${res.collect.time.length} samples   /   Control ${count} samples   /   ${record?"Preparing recording…":"Memory only"}`;
          if(record) {
            try{
              const outcome = await saveRecording();
              if(run===revision)summary.textContent=summary.textContent.replace("Preparing recording…",archiveNotice(outcome));
            } catch {
              if(run===revision)summary.textContent=summary.textContent.replace("Preparing recording…","Recording could not be saved");
            }
          }
          ctx.setFooterStatus(msgEl.textContent);
          return;
        }
        msgEl.textContent = `${phase === "collect" ? "Collecting" : "Controlling"} · ${count} samples · ${data.time.at(-1).toFixed(3)} s`;
        timer = window.setTimeout(advance, 0);
      } catch (error) {
        if (stopped || run !== revision) return;
        dlgBody.dataset.ddcPhase = "error";
        dialog.querySelector<HTMLButtonElement>("[data-ddc-export]")!.disabled = !res;
        state.textContent="ERROR"; setReady();
        const message=error instanceof Error?error.message:String(error);
        msgEl.setAttribute("role","alert");
        msgEl.textContent=message;
        summary.textContent=res
          ? `Collection ${res.collect.time.length} confirmed / Control ${res.control?.time.length??0} confirmed · Partial recording`
          : "No recording generated.";
        ctx.setFooterStatus(message,"alert");
        if(record&&res){
          try {
            const outcome=await saveRecording();
            if(run===revision)summary.textContent+=` · ${archiveNotice(outcome)}`;
          } catch {
            if(run===revision)summary.textContent+=" · Recording could not be saved";
          }
        }
        dialog.querySelector<HTMLButtonElement>("[data-stream-stop]")!.disabled = true;
      }
    };
    const start = async () => {
      if (startButton.disabled || !validate()) return;
      args.u_min=numericValue(sessionInput("umin"));
      args.u_max=numericValue(sessionInput("umax"));
      args.collect_duration=numericValue(sessionInput("duration"));
      args.control_duration=numericValue(sessionInput("control-time"));
      if (Number.isFinite(numericValue(sessionInput("sp")))) args.setpoint=numericValue(sessionInput("sp"));
      delete (args as {source_params?:SourceParams}).source_params;
      delete (args as {confirmed_prbs?:unknown}).confirmed_prbs;
      if(isWave())Object.assign(args,{source_params:sourceSettings[source.value]});
      if(source.value==="prbs")Object.assign(args,{prbs_bits:prbs.bits,var_tb:prbs.hold,seed:prbs.seed,ao_min:prbs.low,ao_max:prbs.high});
      if(source.value==="recorded")Object.assign(args,{u:uploadedRec.u,y:uploadedRec.y,...(uploadedRec.t?{time:uploadedRec.t}:{})});
      referenceBeforeControl=undefined; referenceUpdates.length=0;
      stopRequest=startedRequest=undefined; workerSession=undefined; running=true; source.disabled=true; configure.disabled=true;
      fixed.forEach(field=>{field.disabled=true;});
      startButton.disabled=true;
      try {
        if (args.excitation_source === "auto_prbs") {
          const result = await designPrbs(ctx, {
            ao_min:1, ao_max:4, ...args, session_duration: args.collect_duration,
            min_period_samples: Math.max(20, 2 * args.l + args.beta.length),
          });
          if (!result) {
            ctx.setFooterStatus("Automatic PRBS design cancelled.");
            setReady();
            return;
          }
          const {plan, timing} = result;
          args.ts = ddcCfg.ts = timing.ts;
          args.collect_duration = ddcCfg.collectDuration = timing.duration;
          sessionInput("duration").value=String(timing.duration);
          pane.querySelector<HTMLInputElement>("[data-ddc-ts]")!.value = String(timing.ts);
          Object.assign(args, {confirmed_prbs: {...plan, ...timing}});
          syncSummary();
        }
        tab="collect"; stopped=false; revision++; res=null;recording=undefined; sessionClock = new AbortController();
        dlgBody.dataset.count="0"; dlgBody.dataset.ddcPhase="starting";
        msgEl.setAttribute("role","status");
        const coefficients=dlgBody.querySelector<HTMLElement>("[data-ddc-design-result]")!;
        delete coefficients.dataset.ddcRho; coefficients.textContent="";
        dlgBody.querySelector("[data-ddc-used]")!.textContent="0";dlgBody.querySelector("[data-ddc-elapsed]")!.textContent="0.00000 s";dlgBody.querySelector("[data-ddc-status]")!.textContent="Not estimated";
        summary.textContent="Starting cycle…"; setProgress(0); stopButton.disabled=false; exportButton.disabled=true;
        renderTab();
        phaseStart=performance.now();clockPhase=undefined;clockCount=clockTotal=0;
        await advance();
      } catch (error) {setReady(); msgEl.textContent=String(error);}
    };
    renderTab();
  });
}

/* ============================================================================
   8. PERFORMANCE BENCHMARK DIALOG (1:1 match to dlg_benchmark_arduino/nidaq + commit 64d6119)
   ============================================================================ */
export interface BenchmarkHandles {
  start: () => Promise<void>;
  copyReport: () => void;
  cancel: () => void;
}

export function renderBenchmarkView(
  pane: HTMLElement,
  ctx: ViewContext,
  onReportReady?: (ready: boolean, running: boolean) => void,
): BenchmarkHandles {
  const isArd = ctx.state.boardFamily === "arduino";
  const devs = connectedDevices(ctx.state);
  const maxInputs = (label: string) => isArd ? 6 : label.includes("6008") && ctx.state.terminal === "Diff" ? 4 : 8;
  const notice = (n:number) => isArd
    ? `During the test the board reads ${n > 1 ? "A0 to A"+(n-1) : "A0"} and holds D9 at 0.`
    : `During the test the device reads ${n > 1 ? n+" inputs from the selected one" : "the selected input"} and holds its first analog output at 0 V.`;
  let lastReport = "";
  let detailsVisible = false;
  let revision = 0;

  pane.innerHTML = `
    <p class="benchmark-simulation-note">Measures the selected virtual board and plant in this browser, not a physical device.</p>
    <div class="benchmark-device-row">
      <label for="bm-dev">Device</label>
      <select id="bm-dev" class="pydaq-select" style="min-width:0">
        ${devs.map((d) => `<option ${d === ctx.state.device ? "selected" : ""}>${escapeHtml(d)}</option>`).join("")}
      </select>
      <label for="bm-ch">Inputs</label>
      <input id="bm-ch" class="pydaq-input" data-bm-ch type="number" min="1" max="${maxInputs(ctx.state.device)}" value="1" />
      <button type="button" class="pydaq-btn" data-bm-refresh>Refresh</button>
    </div>
    <p data-bm-notice style="margin:0 0 4px;font-size:13px">${notice(1)}</p>
    <p style="margin:0 0 12px;font-size:13px" data-bm-status>Press Start to simulate.</p>
    <progress data-bm-progress hidden aria-label="Benchmark running"></progress>

    <div class="bench-cards-grid">
      <div class="bench-metric-card" data-bench-card>
        <h4>ACQUISITION</h4>
        <p data-bm-acq-caption>Data Acquisition, Digital Filters, Open-Loop (Step), System Identification</p>
        <div class="bench-metric-value" data-bm-acq-val>—</div>
      </div>
      <div class="bench-metric-card" data-bench-card>
        <h4>CONTROL</h4>
        <p>PID, LQR, Data-Driven Control</p>
        <div class="bench-metric-value" data-bm-ctl-val>—</div>
      </div>
    </div>

    <div class="pydaq-row-inline">
      <button type="button" class="pydaq-btn" data-bm-details>Show details</button>
    </div>
    <pre data-bm-report style="display:none;box-sizing:border-box;min-height:220px;overflow:auto;margin-top:10px;padding:10px;background:#FFFFFF;border:1px solid var(--border-grid);font-family:var(--font-mono);font-size:12px;white-space:pre-wrap"></pre>
  `;

  const detailsBtn = pane.querySelector<HTMLButtonElement>("[data-bm-details]")!;
  const reportPre = pane.querySelector<HTMLElement>("[data-bm-report]")!;

  detailsBtn.addEventListener("click", () => {
    detailsVisible = !detailsVisible;
    reportPre.style.display = detailsVisible ? "block" : "none";
    detailsBtn.textContent = detailsVisible ? "Hide details" : "Show details";
  });

  const status = pane.querySelector<HTMLElement>("[data-bm-status]")!;
  const device = pane.querySelector<HTMLSelectElement>("#bm-dev")!;
  const channels = pane.querySelector<HTMLInputElement>("[data-bm-ch]")!;
  const progress = pane.querySelector<HTMLProgressElement>("[data-bm-progress]")!;
  const refresh = pane.querySelector<HTMLButtonElement>("[data-bm-refresh]")!;
  const update = (running: boolean) => {
    progress.hidden = !running;
    device.disabled = channels.disabled = refresh.disabled = running;
    onReportReady?.(!!lastReport, running);
  };

  const copyReport = async () => {
    if (!lastReport) return;
    try {
      await navigator.clipboard.writeText(lastReport);
      status.textContent = "Report copied.";
    } catch {
      status.textContent = "Clipboard unavailable. Open details to copy manually.";
    }
  };

  const clear = () => {
    lastReport = reportPre.textContent = "";
    pane.querySelectorAll(".bench-metric-value").forEach(el => el.textContent = "—");
    pane.querySelector("[data-bm-acq-caption]")!.textContent = "Data Acquisition, Digital Filters, Open-Loop (Step), System Identification";
    update(false);
    status.textContent = "Press Start to simulate.";
  };
  const updateLimit = () => {
    channels.max = String(maxInputs(device.value));
    if (channels.valueAsNumber > Number(channels.max)) channels.value = channels.max;
    pane.querySelector("[data-bm-notice]")!.textContent = notice(channels.valueAsNumber);
    clear();
  };
  refresh.onclick = () => {
    device.value = ctx.state.device;
    updateLimit();
  };
  device.onchange = updateLimit;
  channels.oninput = () => {
    pane.querySelector("[data-bm-notice]")!.textContent = notice(channels.valueAsNumber);
    clear();
  };

  const cancel = () => {
    if (progress.hidden) return;
    revision++;
    void ctx.runtime.engineCall("benchmark_cancel").catch(() => {});
    update(false);
    status.textContent = "Benchmark cancelled.";
  };

  const start = async () => {
    clear();
    if (!channels.value || !channels.validity.valid) {
      status.textContent = `Select between 1 and ${channels.max} inputs.`;
      channels.focus();
      return;
    }
    const token = ++revision;
    update(true);
    progress.value = 0;
    status.textContent = "Preparing the virtual benchmark…";
    const requestedDevice=device.value, port=deviceShortCode(ctx.state.boardFamily,requestedDevice);
    try {
      let frame = await ctx.runtime.engineCall("benchmark_start", {
        board_family: ctx.state.boardFamily, channels: channels.valueAsNumber,
        ts: PLANT_METADATA[ctx.state.plantId].defaultTs, adc_profile: ctx.state.adcProfile,
        terminal: ctx.state.terminal, device: port,
        fault: ctx.state.boardFault,
      });
      while (token === revision && !frame.done) {
        progress.value = frame.progress;
        status.textContent = `${frame.phase} · ${frame.scans} scans · ${Math.round(frame.progress * 100)}%`;
        frame = await ctx.runtime.engineCall("benchmark_next");
      }
      if (token !== revision) return;
      const res = frame.result;
      lastReport = res.report_text;
      const value = pane.querySelector<HTMLElement>("[data-bm-acq-val]")!;
      if (res.workloads["Open-Loop (Step)"]) {
        pane.querySelector("[data-bm-acq-caption]")!.textContent = "Effective virtual rate and Ts per channel";
        const row = (task: string, label: string) => {
          const cells = ["precision","performance"].map(mode => {
            const ts = 1 / res.workloads[task][mode].effective_hz;
            return `<td>${formatRate(ts)}<br>(${formatSpacing(ts)})</td>`;
          }).join("");
          return `<tr><th scope="row">${label}</th>${cells}</tr>`;
        };
        value.innerHTML = `<table aria-label="Virtual benchmark results by experiment and ADC profile">
          <thead><tr><th scope="col">Experiment</th><th scope="col">Precision</th><th scope="col">Performance</th></tr></thead>
          <tbody>${row("Acquisition","Data Acquisition / Filters")}${row("Open-Loop (Step)","Open-Loop (Step)")}${row("System Identification","System Identification")}</tbody>
        </table><small>Digital step · Binary identification on A0. PWM may require a longer Ts.</small>`;
      } else {
        const ts = 1 / res.acquisition.timed.effective_hz;
        value.innerHTML = `Ts ≥ ${formatSpacing(ts)}<br><small>${formatRate(ts)} · timed acquisition</small>`;
      }
      pane.querySelector<HTMLElement>("[data-bm-ctl-val]")!.innerHTML =
        `Ts ≥ ${formatSpacing(res.control.recommended_ms / 1000)}<br/><span style="font-size:14px;font-weight:600">Virtual cycle P99: ${formatSpacing(res.control.p99_ms / 1000)}</span>`;
      reportPre.textContent = lastReport;
      status.textContent = "Simulation complete.";
    } catch (error) {
      if (token === revision) {
        status.textContent = String(error);
        if (isArd && /firmware/i.test(String(error)) && pane.isConnected) {
          openPydaqDialog({breadcrumb:["Arduino firmware"],width:"430px",
            body:`<p>PyDAQ could not detect compatible firmware on ${escapeHtml(port)}.</p>
              <p>Open Hardware Setup to upload PYDAQ4? Check the board model before uploading.
              The browser simulates the upload and does not replace a physical sketch.</p>`,
            actions:[{label:"No",primary:true,onClick:close=>close()},
              {label:"Yes",onClick:close=>{
                close();
                if (ctx.state.boardFamily!=="arduino" || !connectedDevices(ctx.state).includes(requestedDevice)) {
                  openPydaqDialog({breadcrumb:["Arduino disconnected"],width:"400px",
                    body:`Reconnect ${escapeHtml(port)} and refresh the device list.`,
                    actions:[{label:"OK",primary:true,onClick:done=>done()}]});
                  return;
                }
                ctx.openHardwareSetup(requestedDevice);
                status.textContent="After uploading the firmware, select Start to retry the benchmark.";
              }}]});
        }
      }
    } finally {
      if (token === revision) update(false);
    }
  };

  return { start, copyReport, cancel };
}

/* ============================================================================
   9. HARDWARE SETUP DIALOG (1:1 match to dlg_firmware.png)
   ============================================================================ */
export const NI_DRIVERS = "https://www.ni.com/en-us/support/downloads/drivers/download.ni-daqmx.html";

export interface HardwareSetupHandles {
  upload: () => Promise<void>;
  busy: () => boolean;
  finished: () => boolean;
}

export function renderHardwareSetupView(pane: HTMLElement, ctx: ViewContext, sidebar: HTMLElement, onChecked:()=>void, selectedDevice=ctx.state.device): HardwareSetupHandles {
  const family = ctx.state.boardFamily;
  const ni = family === "nidaq";
  const devices = connectedDevices(ctx.state);
  pane.innerHTML = `
    ${ni ? `<h3>NI-DAQmx device &amp; drivers</h3>
      <a data-ni-drivers href="${NI_DRIVERS}" target="_blank" rel="noopener noreferrer">NI-DAQmx drivers ↗</a>
      <h4>Virtual device diagnostics</h4>` : `<h3>Arduino firmware</h3>
      <ol class="firmware-instructions">
        <li>Select the virtual USB port. No physical board is accessed.</li>
        <li>Check firmware first. The virtual board reports its current protocol and model.</li>
        <li>Upload detects the model or asks you to choose. Only the virtual sketch is replaced.</li>
      </ol>`}
    <div class="device-selector">
      <label for="hw-port">${ni ? "NI-DAQ device" : "USB port"}</label>
      <select id="hw-port" class="pydaq-select">
        ${devices.map(d => `<option ${d === selectedDevice ? "selected" : ""}>${escapeHtml(d)}</option>`).join("")}
      </select>
      <button type="button" class="pydaq-btn" data-hw-refresh>Refresh</button>
      <button type="button" class="pydaq-btn" data-hw-check>${ni ? "Check device" : "Check firmware"}</button>
    </div>
    ${ni ? '<p data-ni-range></p>' : `
      <div class="device-selector">
        <label for="hw-model">Board model</label>
        <select id="hw-model" class="pydaq-select">
          <option value="">Auto-detect on upload or choose a model</option>
          ${["Arduino Uno","Arduino Mega 2560","Arduino Mega (ATmega1280)","Arduino Nano (Old Bootloader)",
            "Arduino Nano (New Bootloader)","Arduino Leonardo"].map(name=>`<option>${name}</option>`).join("")}
        </select>
      </div>
      <div class="firmware-meter"><progress max="100" value="0" role="progressbar" aria-label="Virtual firmware progress" aria-valuenow="0"></progress><span aria-hidden="true">0%</span></div>`}
    <p><span role="status" class="pending-badge" data-hw-status></span></p>
  `;
  const port = pane.querySelector<HTMLSelectElement>("#hw-port")!;
  const status = pane.querySelector<HTMLElement>("[data-hw-status]")!;
  const model = pane.querySelector<HTMLSelectElement>("#hw-model");
  const allModels = model?.innerHTML;
  if (!ni) sidebar.appendChild(status.parentElement!);
  const modelLabel = () => {
    const label = sidebar.querySelector("[data-target-model]");
    if (label && model) label.textContent=model.value || "Auto-detect on upload or choose a model.";
  };
  if (model) model.onchange=modelLabel;
  const meter = pane.querySelector<HTMLProgressElement>("progress");
  const progress = (value: number) => {
    if (!meter) return;
    meter.value = value;
    meter.setAttribute("aria-valuenow", String(value));
    meter.nextElementSibling!.textContent=value+"%";
  };
  let busy=false, finished=false;
  const reset = () => {
    finished=false;
    const upload=pane.closest('[role="dialog"]')?.querySelector<HTMLButtonElement>("[data-hw-upload]");
    if(upload)upload.textContent="Upload firmware";
    status.className = "pending-badge";
    if (model && allModels) {model.innerHTML=allModels;modelLabel();}
    status.textContent = ni ? "Select Check device." : "Select Check firmware.";
    if (ni) pane.querySelector("[data-ni-range]")!.textContent = port.value.includes("6008")
      ? "AI ±10 V (12-bit) · AO 0–5 V (12-bit)" : "AI ±10 V (16-bit) · AO ±10 V (16-bit)";
    progress(0);
  };
  reset();
  port.onchange = () => {
    const target = pane.closest('[role="dialog"]')!.querySelector<HTMLElement>("[data-device-target]")!;
    target.textContent = ni ? port.value : deviceShortCode(family, port.value);
    reset();
  };
  pane.querySelector<HTMLButtonElement>("[data-hw-refresh]")!.onclick = reset;

  const run = async (upload: boolean) => {
    if(busy)return;
    busy=true;
    const dialog = pane.closest<HTMLElement>('[role="dialog"]')!;
    const controls = dialog.querySelectorAll<HTMLButtonElement | HTMLSelectElement>(
      "select, [data-hw-check], [data-hw-refresh], [data-hw-upload], [data-hw-close]");
    const initiatingControl = Array.from(controls).find(control => control === document.activeElement);
    controls.forEach(c => c.disabled = true);
    status.className = "pending-badge";
    status.textContent = upload ? "Simulating firmware upload…" : "Checking virtual device…";
    if (upload) progress(15);
    const fault = ctx.state.boardFault;
    let requestModel = false;
    try {
      if (upload && model?.value && !port.value.startsWith(model.value)) throw Error("Select the matching virtual board model.");
      const result = await ctx.runtime.engineCall("virtual_device_check", {
        device: deviceShortCode(family, port.value), fault, upload,
        board_model: upload ? model?.value || undefined : undefined,
      });
      if (!pane.isConnected) return;
      if (result.needs_board_model && model) {
        status.textContent = result.message;
        progress(0);
        requestModel = true;
        return;
      }
      if (model && result.ok && result.board_model) {
        model.replaceChildren(new Option(result.board_model,result.board_model,true,true)); modelLabel();
      }
      if (upload && result.ok && ctx.state.boardFault === fault) {
        ctx.state.boardFault = null;
        document.querySelector<HTMLSelectElement>("[data-hw-fault]")!.value = "";
      }
      if (!ni && port.value === ctx.state.device) {
        ctx.state.verifiedFirmware = result.ok ? result.version : null;
        onChecked();
      }
      status.textContent = result.message;
      status.className = result.ok ? "ok-badge" : "err-badge";
      if (upload) {
        progress(result.ok ? 100 : 0);
        const button = pane.closest('[role="dialog"]')!.querySelector<HTMLButtonElement>("[data-hw-upload]")!;
        finished=result.ok;
        button.textContent=finished ? "Finished" : "Retry";
        const note = document.createElement("p");
        note.textContent=result.ok ? "Virtual firmware successfully uploaded and verified. No physical board was accessed." : result.message;
        openPydaqDialog({breadcrumb:[result.ok ? "Success" : "Error"],body:note,width:"420px",
          actions:[{label:"OK",onClick:close=>close()}]});
      }
    } catch (err) {
      status.className = "err-badge";
      status.textContent = String(err);
      progress(0);
    } finally {
      busy=false;
      controls.forEach(c => c.disabled = false);
      if (requestModel) model?.focus({preventScroll: true});
      else if (document.activeElement === document.body && initiatingControl?.isConnected &&
               !dialog.closest(".pydaq-modal-backdrop[hidden], [inert]")) {
        // Disabling a focused button blurs it. Restore it without stealing focus
        // from an upload receipt or from the workbench of an inactive tool.
        initiatingControl.focus({preventScroll: true});
      }
    }
  };
  pane.querySelector<HTMLButtonElement>("[data-hw-check]")!.onclick = () => void run(false);
  return { upload: () => run(true), busy:()=>busy, finished:()=>finished };
}
