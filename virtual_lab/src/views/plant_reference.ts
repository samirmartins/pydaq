import { openPydaqDialog } from "../components/modal";
import { PLANT_METADATA, type PlantId } from "../sim/plants_fast";
import { measurementNoiseMv, type AppState } from "../state";
import { escapeHtml, renderLatex } from "../utils/math";

interface Sheet {
  application: string;
  states: string;
  drive: string;
  equations: string[];
  sensors: [string, string];
  limits: string;
  maxStepMs: number;
}

const tex = String.raw;
const sheets: Record<PlantId, Sheet> = {
  rc_two_stage: {
    application: "Two buffered low-pass stages model signal conditioning ahead of a data converter. The buffer isolates the first capacitor from the second stage load.",
    states: "Capacitor voltages v₁ and v₂ (V), both initially zero. Positive terminal above ground at each node.",
    drive: "u is the applied voltage (V). Positive disturbance d adds 0.5 d V at the second stage input.",
    equations: [
      tex`R_1 C_1 \dot v_1=u-v_1,\qquad R_2 C_2 \dot v_2=v_1-v_2+0.5d`,
      tex`\dot v_1=\frac{u-v_1}{0.220},\qquad \dot v_2=\frac{v_1-v_2+0.5d}{0.484}`,
    ],
    sensors: ["v₂(t − 60 ms), zero before the delay expires", "v₁(t), no delay"],
    limits: "Ideal unity-gain buffer and constant components. The 0.220 s and 0.484 s time constants precede the measurement delay. No loading, slew rate or buffer offset.",
    maxStepMs: 5,
  },
  dc_motor: {
    application: "An armature drive couples a fast electrical circuit to rotor inertia. Speed regulators and load estimators depend on both the back EMF and the torque available near saturation.",
    states: "Armature current i (A) into the positive terminal and shaft speed ω (rad/s), initially zero. Positive current produces positive torque.",
    drive: "Armature voltage Vₐ = 2.4 u on Arduino and 1.2 u on NI. A positive load d opposes rotation with 0.02 d N·m.",
    equations: [
      tex`L_a \dot i=V_a-R_a i-K_e\omega`,
      tex`0.005\dot i=V_a-2.4i-0.095\omega`,
      tex`J\dot\omega=K_t I_s\tanh(i/I_s)-B\omega-\tau_f-\tau_L`,
      tex`\tau_f=0.025\tanh(\omega/0.25),\quad I_s=3.5`,
      tex`0.0022\dot\omega=0.3325\tanh(i/3.5)-0.0012\omega-\tau_f-0.02d`,
    ],
    sensors: ["Tachogenerator: 0.045 ω V", "Shunt amplifier: 0.8 i V"],
    limits: "Kₜ = 0.095 N·m/A and Kₑ = 0.095 V·s/rad. Torque saturates smoothly at a current scale of 3.5 A. The friction transition around 0.25 rad/s approximates a deadband without a static lock. Sensor voltages clip at the input rails.",
    maxStepMs: 0.5,
  },
  thermal_rig: {
    application: "A resistive heater exchanges energy with ambient air by convection and radiation. The quadratic drive and delayed sensor affect temperature regulation in ovens and power electronics.",
    states: "Body temperature T (°C), initially at ambient Tₐ = 25 °C (298.15 K). Positive heat flow raises T.",
    drive: "Heater voltage Vₕ = 3.2 u on Arduino and 1.6 |u| on NI. Disturbance d adds 4 d W to the heating power.",
    equations: [
      tex`P=V_h^2/R_h+4d,\qquad T_K=T+273.15`,
      tex`C_{th}\dot T=P-\frac{T-T_a}{R_{th}}-k_r(T_K^4-T_{a,K}^4)`,
      tex`0.7\dot T=\frac{V_h^2}{8}+4d-\frac{T-25}{2.8}`,
      tex`\phantom{0.7\dot T=}\ -6.5\cdot10^{-10}(T_K^4-298.15^4)`,
    ],
    sensors: ["0.05 [T(t − 180 ms) − 25] V, relative to ambient", "Heater voltage monitor: Vₕ / 4"],
    limits: "Single thermal mass and fixed ambient. The effective radiation coefficient is 6.5 × 10⁻¹⁰ W/K⁴. The sensor delay affects the measurement only. Input rails limit measurable temperature, not the internal state.",
    maxStepMs: 20,
  },
  solenoid_hysteresis: {
    application: "A moving armature couples the electrical winding to a spring and damper. Magnetic memory makes valve or relay travel depend on the direction and history of the drive.",
    states: "Coil current i (A), displacement x (m) toward closure, velocity v (m/s) and normalized magnetic memory b. All start at zero. The physical position in mm is 1000 x.",
    drive: "Coil voltage U = |u| on Arduino or 0.5 |u| on NI. Disturbance d adds 0.5 d V. The normalized field uses a 0.42 A current scale.",
    equations: [
      tex`x_c=\mathrm{clip}(x,0,0.012),\quad L(x)=0.060+2.5x_c`,
      tex`L\dot i=U+0.5d-Ri-iL'v,\quad R=6,\quad L'=2.5`,
      tex`\dot x=v,\qquad m\dot v=F-cv-kx_c`,
      tex`0.08\dot v=0.56\,\mathrm{clip}(b,0,1)^2-1.2v-45x_c`,
      tex`H=\max(0,i)/0.42,\quad q=\dot i/0.42`,
      tex`f_a(H)=(1+\tanh(2.2(H-a)))/2`,
      tex`B_{a,r}=\max\left(0,\frac{f_a(H)-r f_a(0)}{1-r f_a(0)}\right)`,
      tex`B_+=B_{1.15,1},\qquad B_-=B_{0.60,0.5}`,
      tex`\dot b=6[(B_+-b)\max(q,0)+(B_--b)\max(-q,0)]`,
    ],
    sensors: ["Hall position: 4.5 x / 0.012 V", "Coil current: 4 i V"],
    limits: "The Duhem law retains b at constant current. Memory is limited to [0, 1] and force to 0.56 N. Travel stops at 0 and 12 mm with outward velocity reset to zero. The model excludes rebound and winding heating. Inductance is in H, damping in N·s/m and stiffness in N/m.",
    maxStepMs: 2,
  },
};

export function openPlantReference(state: AppState): void {
  const body = document.createElement("div");
  const ni = state.boardFamily === "nidaq";
  const noise = Number(measurementNoiseMv(state).toFixed(2));
  const io = ni
    ? `AI ±10 V, AO ${state.device.includes("6008") ? "0–5 V" : "±10 V"}, ${state.resolutionBits} bits, ${state.terminal}`
    : "ADC 0–5 V, 10 bits. PWM average 0–5 V, 8 bits. Digital outputs switch above 2.5 V";
  const ids = Object.keys(sheets) as PlantId[];
  body.innerHTML = `
    <label class="pydaq-field">Plant
      <select class="pydaq-select" data-reference-select>
        ${ids.map(id => `<option value="${id}">${escapeHtml(PLANT_METADATA[id].shortName)}</option>`).join("")}
      </select>
    </label>
    <article data-reference-sheet></article>`;
  const select = body.querySelector("select")!;
  select.value = state.plantId;
  const article = body.querySelector("article")!;
  const render = () => {
    const id = select.value as PlantId;
    const sheet = sheets[id];
    const meta = PLANT_METADATA[id];
    article.dataset.referenceSheet = id;
    article.innerHTML = `
      <h2>${escapeHtml(meta.name)}</h2>
      <p>${sheet.application}</p>
      <div class="reference-grid">
        <div>
          <img src="${meta.schematicUrl}" alt="${escapeHtml(meta.name)} schematic">
          <h3>Model parameters</h3>
          <dl>${meta.params.map(p => `<dt>${escapeHtml(p.label)}</dt><dd>${escapeHtml(p.value)}</dd>`).join("")}</dl>
          <h3>State and excitation</h3>
          <p>${sheet.states}</p><p>${sheet.drive}</p>
        </div>
        <div>
          <h3>Governing equations</h3>
          ${sheet.equations.map(eq => renderLatex(eq, true)).join("")}
          <h3>Sensor voltages</h3>
          <dl>${sheet.sensors.map((sensor, i) => `<dt>${ni ? "ai" : "A"}${i}</dt><dd>${sensor}</dd>`).join("")}</dl>
          <h3>Scope and limits</h3>
          <p>${sheet.limits}</p>
        </div>
      </div>
      <h3>Virtual measurement · ${escapeHtml(state.device)}</h3>
      <p>${io}. The board adds Gaussian noise (σ = ${noise} mV) before input clipping and quantization. The sample is distinct from the internal state.</p>
      <p>Default period ${meta.defaultTs * 1000} ms. Each applied input is held over a scan. Fourth-order Runge–Kutta integrates equal substeps of at most ${sheet.maxStepMs} ms. Parameters describe the model and carry no experimental calibration.</p>`;
  };
  select.onchange = render;
  render();
  openPydaqDialog({ breadcrumb: ["PYDAQ", "Virtual Lab Bench", "Plant Reference"], body, width: "1040px" });
}
