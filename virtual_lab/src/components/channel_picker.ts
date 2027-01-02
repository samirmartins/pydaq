const channelPickers = new WeakSet<HTMLDetailsElement>();
let pointerGuardInstalled = false;

/** Keep the channel menu's navigation and Escape local to its scrolling popup. */
export function bindChannelPicker(picker: HTMLDetailsElement): void {
  const summary = picker.querySelector<HTMLElement>("summary")!;
  const group = picker.querySelector<HTMLElement>("[role=group]")!;
  channelPickers.add(picker);
  if (!pointerGuardInstalled) {
    pointerGuardInstalled = true;
    document.addEventListener("pointerdown", event => {
      if (!(event.target instanceof Node)) return;
      for (const menu of document.querySelectorAll<HTMLDetailsElement>("details.generation-channels[open]")) {
        if (channelPickers.has(menu) && !menu.contains(event.target)) menu.open = false;
      }
    }, {capture: true});
  }

  picker.addEventListener("keydown", event => {
    if (event.key === "Escape" && picker.open) {
      event.preventDefault();
      event.stopPropagation();
      picker.open = false;
      summary.focus({preventScroll: true});
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    const choices = [...group.querySelectorAll<HTMLInputElement>('input[type="checkbox"]:enabled')];
    if (!choices.length) return;
    event.preventDefault();
    const current = choices.indexOf(document.activeElement as HTMLInputElement);
    const last = choices.length - 1;
    const index = event.key === "Home" ? 0
      : event.key === "End" ? last
      : event.key === "ArrowUp" ? (current < 0 ? last : Math.max(0, current - 1))
      : Math.min(last, current + 1);
    const target = choices[index];
    picker.open = true;
    target.focus({preventScroll: true});
    const popup = group.getBoundingClientRect();
    const row = target.closest("label")!.getBoundingClientRect();
    if (row.top < popup.top) group.scrollTop += row.top - popup.top;
    else if (row.bottom > popup.bottom) group.scrollTop += row.bottom - popup.bottom;
  });

  picker.addEventListener("focusout", event => {
    if (event.relatedTarget instanceof Node && !picker.contains(event.relatedTarget)) picker.open = false;
  });
}
