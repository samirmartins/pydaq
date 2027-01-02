// Native number fields can paint a comma even under <html lang="en">.
// Use text for display and the browser's number parser for bounds and stepping.
function numberControl(field: HTMLInputElement): HTMLInputElement {
  if (field.type === "number") return field;
  const control = document.createElement("input");
  control.type = "number";
  control.min = field.min;
  control.max = field.max;
  control.step = field.step;
  control.defaultValue = field.defaultValue;
  control.value = field.value;
  return control;
}

export function numericValue(field: HTMLInputElement): number {
  return numberControl(field).valueAsNumber;
}

export function installDecimalFields(): void {
  document.addEventListener("input", event => {
    const field = event.target;
    if (!(field instanceof HTMLInputElement) || field.inputMode !== "decimal") return;
    // Some numeric keyboards offer only a comma. Never rewrite lists or CSV data.
    if (field.value.includes(",")) {
      const caret = field.selectionStart;
      field.value = field.value.replaceAll(",", ".");
      field.setSelectionRange(caret, caret);
    }
    const control = numberControl(field);
    const invalid = field.value && !Number.isFinite(control.valueAsNumber);
    field.setCustomValidity(invalid ? "Enter a finite number using a decimal point." :
      control.validity.rangeUnderflow ? "Minimum: " + field.min :
      control.validity.rangeOverflow ? "Maximum: " + field.max : "");
  }, true);

  function step(field: HTMLInputElement, direction: number) {
    const control = numberControl(field);
    if(field.dataset.relativeStepDigits!==undefined) {
      // The hardware floor is a validity limit, not the origin of the step grid.
      const current=Number.isFinite(control.valueAsNumber)?control.valueAsNumber:0;
      const low=control.min===""?-Infinity:Number(control.min);
      const high=control.max===""?Infinity:Number(control.max);
      const next=Math.max(low,Math.min(high,current+direction*Number(control.step)));
      if(!Number.isFinite(next))return;
      const formatted=String(Number(next.toFixed(Number(field.dataset.relativeStepDigits))));
      if(formatted===field.value)return;
      field.value=formatted;
    } else if(field.dataset.spinDigits!==undefined) {
      // A Qt spin button steps from the entered value, not the nearest HTML grid point.
      const current=Number.isFinite(control.valueAsNumber)?control.valueAsNumber:0;
      const next=Math.max(Number(field.min),Math.min(Number(field.max),current+direction));
      const formatted=next.toFixed(Number(field.dataset.spinDigits));
      if(formatted===field.value)return;
      field.value=formatted;
    } else {
      control.stepUp(direction);
      if(control.value===field.value)return;
      field.value=control.value;
    }
    field.dispatchEvent(new Event("input", {bubbles:true}));
    field.dispatchEvent(new Event("change", {bubbles:true}));
  }

  document.addEventListener("keydown", event => {
    const field = event.target;
    if (event.defaultPrevented || !(field instanceof HTMLInputElement) ||
        field.inputMode !== "decimal" || field.readOnly || (field.step === "any" && field.dataset.spinDigits===undefined)) return;
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    step(field, event.key === "ArrowUp" ? 1 : -1);
  });

  document.addEventListener("pointerdown", event => {
    const field = event.target;
    if (!(field instanceof HTMLInputElement) || field.inputMode !== "decimal" ||
        field.disabled || field.readOnly || (field.step === "any" && field.dataset.spinDigits===undefined) || event.button !== 0) return;
    const box = field.getBoundingClientRect();
    if (event.clientX < box.right - 17) return;
    event.preventDefault();
    field.focus();
    step(field, event.clientY < box.top + box.height / 2 ? 1 : -1);
  });
}
