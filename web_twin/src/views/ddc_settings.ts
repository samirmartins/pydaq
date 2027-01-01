import { numericValue } from "../utils/decimal";
import { openPydaqDialog } from "../components/modal";

export interface Design {
  numM: number[];
  denM: number[];
  plantNum: number[];
  plantDen: number[];
  beta: number[][][];
  l: number;
}

export function editController(current: Design, simulation: boolean, apply: (design: Design) => void) {
  const draft: Design = structuredClone({
    numM: current.numM, denM: current.denM, l: current.l, beta: current.beta,
    plantNum: current.plantNum, plantDen: current.plantDen,
  });
  const body = document.createElement("div");
  const { dialog } = openPydaqDialog({
    breadcrumb: ["PYDAQ", "NCbT", "Controller settings"],
    width: "1050px",
    body,
    sidebar: `<div class="dialog-side-heading">COEFFICIENTS</div>
      <p>Enter coefficients in ascending powers of z⁻¹. The first denominator coefficient must be nonzero.</p>
      <p>${simulation ? "G(z) drives the simulated experiment." : "The virtual board uses the selected bench plant."}</p>
      <div role="status" class="pydaq-notice-warn"></div>`,
    actions: [
      { label: "Cancel", onClick: close => close() },
      { label: "Apply settings", attr: "data-ddc-apply", primary: true, onClick: close => {
        if (!validate()) return;
        apply(draft);
        close();
      } },
    ],
  });
  const submit = dialog.querySelector<HTMLButtonElement>("[data-ddc-apply]")!;
  const message = dialog.querySelector<HTMLElement>('[role="status"]')!;
  const vectors = new Map<string, number[]>();

  function vector(key: string, label: string, values: number[]) {
    vectors.set(key, values);
    return `<div data-vector="${key}" style="overflow:auto">
      <label>${label} · Length
        <input type="number" data-size min="1" max="50" required value="${values.length}" />
      </label>
      <table class="matrix-grid-table"><tbody><tr>${values.map((v, i) =>
        `<td style="min-width:80px"><input type="text" inputmode="decimal" step="any" required data-c="${i}"
          aria-label="${label} coefficient ${i}" value="${Number.isFinite(v) ? v : ""}" /></td>`).join("")}
      </tr></tbody></table></div>`;
  }

  function validate() {
    let error = "";
    if (body.querySelector("input:invalid")) error = "Complete all coefficient and size fields.";
    for (const [key, values] of vectors) {
      if (key.includes("den") && values[0] === 0) error = "A denominator cannot start with zero.";
    }
    message.textContent = error;
    submit.disabled = Boolean(error);
    return !error;
  }

  function render() {
    vectors.clear();
    body.innerHTML = `
      <label>Instrument length l
        <input data-ddc-l type="number" min="4" max="40" required value="${draft.l}" />
      </label>
      ${simulation ? vector("plant-num", "G(z) numerator", draft.plantNum) +
        vector("plant-den", "G(z) denominator", draft.plantDen) : ""}
      ${vector("num", "M(z) numerator", draft.numM)}
      ${vector("den", "M(z) denominator", draft.denM)}
      <div class="pydaq-row-inline"><strong>Controller basis β(z)</strong>
        <button class="pydaq-btn" data-ddc-badd>Add basis</button></div>
      ${draft.beta.map(([num, den], i) => `
        <fieldset><legend>β${i + 1}
          <button class="btn-mini" data-ddc-brm="${i}" ${draft.beta.length === 1 ? "disabled" : ""}>Remove</button>
        </legend>
        ${vector("bnum-" + i, "β" + (i+1) + " numerator", num)}
        ${vector("bden-" + i, "β" + (i+1) + " denominator", den)}
        </fieldset>`).join("")}`;
    body.querySelectorAll<HTMLElement>("[data-vector]").forEach(row => {
      const values = vectors.get(row.dataset.vector!)!;
      row.querySelectorAll<HTMLInputElement>("[data-c]").forEach(input => {
        input.oninput = () => { values[Number(input.dataset.c)] = numericValue(input); };
      });
      const size = row.querySelector<HTMLInputElement>("[data-size]")!;
      size.onchange = () => {
        if (!size.validity.valid) return;
        while (values.length < size.valueAsNumber) values.push(0);
        values.length = size.valueAsNumber;
        render();
      };
    });
    const length = body.querySelector<HTMLInputElement>("[data-ddc-l]")!;
    length.oninput = () => { draft.l = length.valueAsNumber; };
    body.querySelector<HTMLButtonElement>("[data-ddc-badd]")!.onclick = () => {
      draft.beta.push([[...Array(draft.beta.length).fill(0), 1], [1, -1]]);
      render();
    };
    body.querySelectorAll<HTMLButtonElement>("[data-ddc-brm]").forEach(btn => {
      btn.onclick = () => {
        draft.beta.splice(Number(btn.dataset.ddcBrm), 1);
        render();
      };
    });
    validate();
  }
  body.addEventListener("input", validate);
  render();
}
