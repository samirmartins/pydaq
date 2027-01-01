import { openPlantReference } from "./plant_reference";
import { FastPlant, PLANT_METADATA, type PlantId } from "../sim/plants_fast";
import { arduinoPins, benchWiring, deviceShortCode, nidaqInputPins, NIDAQ_AO_INDICES, measurementNoiseMv, type AppState, type OperationId } from "../state";
import { escapeHtml } from "../utils/math";
import { setBenchSupply } from "../utils/bench_supply";

const PLANT_ORDER: PlantId[] = [
  "rc_two_stage",
  "dc_motor",
  "thermal_rig",
  "solenoid_hysteresis",
];

const labels: Record<PlantId, string[]> = {
  rc_two_stage: ["vC1 (V)", "vC2 (V)"],
  dc_motor: ["ia (A)", "ω (rad/s)"],
  thermal_rig: ["T (°C)"],
  solenoid_hysteresis: ["i (A)", "x (m)", "v (m/s)", "Flux (p.u.)"],
};

export function showStates(state: AppState, values?: number[]): void {
  state.physical = values ?? new FastPlant(state.plantId).state;
  document.querySelectorAll<HTMLElement>("[data-bench-state]").forEach((el, i) => {
    el.textContent = Number(state.physical![i].toPrecision(5)).toString();
  });
}

export interface BenchBarCallbacks {
  experiments: { id: OperationId; title: string }[];
  onSelectExperiment: (id: OperationId) => void;
  onSelectPlant: (id: PlantId) => void;
  onResetPlant: () => void;
  onInventoryChange: () => void;
  onBiasChange?: (v: number) => void;
}

export function renderBenchBar(container: HTMLElement, state: AppState, cb: BenchBarCallbacks): void {
  const meta = PLANT_METADATA[state.plantId];
  const wiring = benchWiring(state);
  const device = deviceShortCode(state.boardFamily, state.device);
  const pins = state.boardFamily === "arduino" ? arduinoPins(state.device) : null;
  const outputs = pins ? pins.digital : NIDAQ_AO_INDICES.map(pin => `${device}/${pin}`);
  // Physical terminals remain wired when the task changes its input mode.
  const inputs = pins ? pins.analog : nidaqInputPins(device, "RSE");
  const jack = (key: keyof typeof wiring, label: string, ports: string[]) =>
    `<label>${label}<select data-jack="${key}">${ports.map(port => {
      const value = port.split(" ")[0];
      return `<option value="${value}" ${value === wiring[key] ? "selected" : ""}>${port}</option>`;
    }).join("")}</select></label>`;
  const is6008 = state.device.includes("6008");
  const conditioning =
    state.boardFamily === "arduino"
      ? `${state.device}: 0–5 V · 10-bit ADC · 8-bit PWM (${state.adcProfile === "precision" ? "Maximum precision" : "Maximum performance"})`
      : is6008
        ? `${state.device}: AI ±10 V · AO 0–5 V · 12-bit · ${state.terminal}`
        : `${state.device}: AI/AO ±10 V · 16-bit · ${state.terminal}`;

  const buttonsHtml = PLANT_ORDER.map((id) => {
    const item = PLANT_METADATA[id];
    const active = id === state.plantId;
    return `<button type="button" class="bench-plant-btn" data-plant-btn="${id}" aria-pressed="${active}">${escapeHtml(item.shortName)}</button>`;
  }).join("");

  const paramsHtml = meta.params
    .map((p) => `<div class="bench-param"><span>${escapeHtml(p.label)}</span><strong>${escapeHtml(p.value)}</strong></div>`)
    .join("");

  const faults = state.boardFamily === "arduino"
    ? [["legacy_firmware", "Older firmware (PYDAQ3)"], ["missing_firmware", "Missing firmware"], ["unknown_board_model", "Board model not detected"], ["upload_failed", "Upload failure"]]
    : [["driver_missing", "Missing driver"], ["timeout", "Read timeout"]];
  faults.push(["disconnected", "Disconnected"]);
  container.innerHTML = `
    <div class="bench-inner">
      <div class="bench-top-row">
        <a class="pydaq-btn" href="#experiment">Back to experiment</a>
        <button type="button" class="pydaq-btn" data-workbench-size aria-pressed="${document.documentElement.hasAttribute("data-workbench-maximized")}">${document.documentElement.hasAttribute("data-workbench-maximized")?"Restore workbench size":"Maximize workbench"}</button>
        <div class="bench-title-wrap">
          <h1 class="bench-title">Virtual Lab Bench</h1>
          <p class="bench-subtitle">Choose a plant, inspect its model, then run an experiment on the virtual board.</p>
        </div>
        <div class="bench-status-group">
          <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--ink-muted)" title="Bench stimulus voltage applied during passive Data Acquisition">
            <span>Bench supply (V)</span>
            <input type="text" inputmode="decimal" class="pydaq-input" data-bench-bias step="0.5" min="-10" max="10" value="${state.benchBiasV}" style="width:68px;min-height:28px;padding:2px 6px;font-size:12.5px" />
          </label>
          <div class="runtime-pill" data-runtime-status data-runtime-layer="${state.runtimeLayer}" data-runtime-stage="${escapeHtml(state.runtimeStage)}">
            ${escapeHtml(state.runtimeMessage)}
          </div>
          <button type="button" class="pydaq-btn" data-runtime-retry ${state.runtimeStage === "error" ? "" : "hidden"}>Retry runtime</button>
          ${state.boardFamily === "arduino" ? `<label><input type="checkbox" data-extra-arduinos
            ${state.extraArduinos ? "checked" : ""} /> Additional virtual Arduinos</label>` : ""}
          ${state.boardFamily==="nidaq" ? '<button type="button" class="pydaq-btn" data-virtual-diagnostics>Virtual device diagnostics</button>' : ""}
          <label>Fault
            <select data-hw-fault class="pydaq-select" aria-label="Virtual board fault" style="width:145px">
              <option value="">None</option>
              ${faults.map(([value, label]) => `<option value="${value}" ${state.boardFault === value ? "selected" : ""}>${label}</option>`).join("")}
            </select>
          </label>
          <button type="button" class="pydaq-btn" data-reset-plant>Reset plant</button>
        </div>
      </div>
      <nav class="bench-experiments" aria-label="Experiments">
        <strong>Experiments</strong>
        ${cb.experiments.map(op => `<a href="#experiment" data-bench-op="${op.id}">${escapeHtml(op.title)}</a>`).join("")}
      </nav>
      <div class="bench-selector-row" role="group" aria-label="Physical system selector">
        ${buttonsHtml}
      </div>
      <div class="bench-detail-grid">
        <img class="bench-schematic" data-bench-schematic src="${meta.schematicUrl}" alt="${escapeHtml(meta.name)} schematic" width="380" height="127" />
        <div class="bench-info">
          <div class="bench-plant-name">${escapeHtml(meta.name)}</div>
          <p class="bench-plant-desc">${escapeHtml(meta.subtitle)}</p>
          <div class="bench-params">${paramsHtml}</div>
          <div class="bench-states" aria-label="Instantaneous plant state">
            ${labels[state.plantId].map(label => `<span>${label} <strong data-bench-state></strong></span>`).join("")}
          </div>
          <fieldset class="bench-wiring" data-wiring>
            <legend>Physical wiring</legend>
            ${jack("actuator", "Actuator input", outputs)}
            ${jack("primary", "Primary sensor", inputs)}
            ${jack("secondary", "Secondary sensor", inputs)}
          </fieldset>
          <div class="bench-noise">
            <label for="bench-noise">Measurement noise</label>
            <input id="bench-noise" type="range" min="0" max="61" step="1" value="${state.referenceSnrDb === null ? 0 : 61 - state.referenceSnrDb}"
                   title="Off, then 60 to 0 dB relative to the primary sensor response to a reference PRBS. Noise is added before ADC quantization." />
            <output for="bench-noise" data-noise-value></output>
          </div>
          <div class="bench-conditioning" data-bench-conditioning>${escapeHtml(conditioning)}</div>
        </div>
      </div>
      <section class="bench-reference-callout" aria-labelledby="bench-reference-heading">
        <div>
          <h2 id="bench-reference-heading">Plant Reference</h2>
          <p>Explore the schematic, equations, sensors and operating limits of ${escapeHtml(meta.name)}.</p>
        </div>
        <button type="button" class="pydaq-btn" data-plant-reference>Open Plant Reference</button>
      </section>
    </div>
  `;
  showStates(state, state.physical);
  container.querySelectorAll<HTMLSelectElement>("[data-jack]").forEach(select => {
    const key = select.dataset.jack as keyof typeof wiring;
    select.onchange = () => {
      if (key !== "actuator") {
        const other = key === "primary" ? "secondary" : "primary";
        if (select.value === wiring[other]) {
          wiring[other] = wiring[key];
          container.querySelector<HTMLSelectElement>(`[data-jack="${other}"]`)!.value = wiring[other];
        }
      }
      wiring[key] = select.value;
      const saved = state.wiring[device] ??= {};
      if (key === "actuator") saved.actuator = wiring.actuator;
      else Object.assign(saved, {primary: wiring.primary, secondary: wiring.secondary});
      state.lastStep = state.lastModel = state.lastStaticSweep = null;
    };
  });
  const noise = container.querySelector<HTMLInputElement>("#bench-noise")!;
  const readout = container.querySelector<HTMLOutputElement>("[data-noise-value]")!;
  const updateNoise = () => {
    state.referenceSnrDb = noise.valueAsNumber === 0 ? null : 61 - noise.valueAsNumber;
    readout.value = state.referenceSnrDb === null ? "Off · σ = 0 mV"
      : `Reference SNR = ${state.referenceSnrDb} dB · σ = ${measurementNoiseMv(state).toFixed(2)} mV`;
    noise.setAttribute("aria-valuetext", readout.value);
  };
  noise.oninput = updateNoise;
  updateNoise();

  container.querySelectorAll<HTMLAnchorElement>("[data-bench-op]").forEach(link => {
    link.onclick = () => cb.onSelectExperiment(link.dataset.benchOp as OperationId);
  });
  container.querySelectorAll<HTMLButtonElement>("[data-plant-btn]").forEach((btn) => {
    btn.addEventListener("click", () => {
      cb.onSelectPlant(btn.dataset.plantBtn as PlantId);
    });
  });
  const resize=container.querySelector<HTMLButtonElement>("[data-workbench-size]")!;
  resize.onclick=()=>{
    const expanded=document.documentElement.toggleAttribute("data-workbench-maximized");
    resize.textContent=expanded?"Restore workbench size":"Maximize workbench";
    resize.setAttribute("aria-pressed",String(expanded));
    document.querySelector<HTMLElement>("#experiment")?.focus();
  };
  container.querySelector("[data-plant-reference]")!.addEventListener("click", () => openPlantReference(state));
  container.querySelector<HTMLInputElement>("[data-extra-arduinos]")?.addEventListener("change", event => {
    state.extraArduinos = (event.target as HTMLInputElement).checked;
    cb.onInventoryChange();
  });
  const fault = container.querySelector<HTMLSelectElement>("[data-hw-fault]")!;
  fault.onchange = () => {
    state.boardFault = fault.value || null;
    state.verifiedFirmware = null;
  };
  container.querySelector("[data-reset-plant]")?.addEventListener("click", cb.onResetPlant);
  container.querySelector<HTMLInputElement>("[data-bench-bias]")?.addEventListener("change", (e) => {
    const v = Number((e.target as HTMLInputElement).value);
    if (Number.isFinite(v)) {
      setBenchSupply(state, v);
      cb.onBiasChange?.(v);
    }
  });
}
