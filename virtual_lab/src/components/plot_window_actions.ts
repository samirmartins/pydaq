// Desktop plots use one toolbar and a status line. Keep browser-only actions
// reachable by touch, keyboard, and context click without stealing plot space.
export function installPlotWindowActions(dialog: HTMLElement): void {
  const toolbar=dialog.querySelector<HTMLElement>(".pydaq-plot-toolbar,.pydaq-multiplot-toolbar");
  const footer=dialog.querySelector<HTMLElement>(".pydaq-dialog-footer");
  const actions=footer?.querySelector<HTMLElement>(".pydaq-dialog-footer-actions");
  if(!toolbar||!footer||!actions)return;
  const dock=document.createElement("div");dock.className="plot-window-dock";
  const more=document.createElement("details");more.className="plot-window-options";
  const summary=document.createElement("summary");summary.textContent="⋯";summary.title="More plot options";
  summary.setAttribute("aria-label",summary.title);summary.setAttribute("role","button");summary.setAttribute("aria-expanded","false");
  const popup=document.createElement("div");popup.className="plot-window-popup";
  const stats=dialog.querySelector<HTMLElement>("[data-gd-stats]");if(stats)popup.append(stats);
  const stop=actions.querySelector<HTMLButtonElement>("[data-stream-stop]");if(stop)dock.append(stop);
  const close=actions.querySelector<HTMLButtonElement>(".pydaq-btn-primary");
  if(close){close.setAttribute("aria-label",close.textContent||"Close");close.title=close.textContent||"Close";close.textContent="×";}
  while(actions.firstChild)popup.append(actions.firstChild);
  if(close)close.remove();
  more.append(summary,popup);dock.append(more);if(close)dock.append(close);
  toolbar.append(dock);footer.hidden=true;
  more.addEventListener("toggle",()=>summary.setAttribute("aria-expanded",String(more.open)));
  const show=()=>{more.open=true;popup.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();};
  dialog.addEventListener("contextmenu",e=>{if((e.target as Element).closest("canvas,.u-over")){e.preventDefault();show();}});
  dialog.addEventListener("keydown",e=>{if(e.key==="ContextMenu"||(e.key==="F10"&&e.shiftKey)){e.preventDefault();show();}});
  dialog.addEventListener("pointerdown",e=>{if(!more.contains(e.target as Node))more.open=false;});
}
