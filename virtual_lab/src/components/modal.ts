import { escapeHtml } from "../utils/math";

export interface ModalAction {
  label: string;
  primary?: boolean;
  danger?: boolean;
  disabled?: boolean;
  attr?: string;
  onClick: (close: () => void) => void;
}

export interface ModalOptions {
  breadcrumb: string[];
  modeless?: boolean;
  tool?: "benchmark" | "hardware" | "lqr-reference";
  headerRight?: string;
  body: HTMLElement | string;
  sidebar?: HTMLElement | string;
  sidebarWidth?: string;
  footerLeft?: HTMLElement | string;
  width?: string;
  height?: string;
  actions?: ModalAction[];
  beforeClose?: () => Promise<boolean>;
  onClose?: () => void;
}

const tools = new Map<string, { raise: () => void; close: () => void }>();

export function raiseTool(name: string): boolean {
  const tool = tools.get(name);
  tool?.raise();
  return !!tool;
}

export function closeTool(name: string): void {
  tools.get(name)?.close();
}

export function closeBoardTools(): void {
  tools.forEach(tool => tool.close());
}

export function openPydaqDialog(opts: ModalOptions): { close: () => void; dialog: HTMLDivElement } {
  let trigger = document.activeElement;
  if(!trigger||trigger===document.body)trigger=document.querySelector("[data-workbench-action-pending]")??trigger;
  const backdrop = document.createElement("div");
  backdrop.className = "pydaq-modal-backdrop";

  const dialog = document.createElement("div");
  dialog.className = "pydaq-modal";
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("aria-modal", String(!opts.tool && !opts.modeless));
  dialog.setAttribute("aria-label", opts.breadcrumb.join(" / "));
  if (opts.width) dialog.style.maxWidth = opts.width;
  if (opts.height) dialog.style.height = opts.height;

  // Authentic PYDAQ dark-navy top breadcrumb bar
  const header = document.createElement("div");
  header.className = "pydaq-dialog-crumb";
  const crumbHtml = opts.breadcrumb
    .map((part) => `<span>${escapeHtml(part)}</span>`)
    .join(`<span class="crumb-sep">/</span>`);
  header.innerHTML = `<div class="pydaq-dialog-crumb-left">${crumbHtml}</div>${
    opts.headerRight ? `<div class="pydaq-dialog-crumb-right">${escapeHtml(opts.headerRight)}</div>` : ""
  }`;

  const contentRow = document.createElement("div");
  contentRow.className = opts.sidebar ? "pydaq-dialog-split" : "pydaq-dialog-single";
  if (opts.sidebar && opts.sidebarWidth) {
    contentRow.style.gridTemplateColumns = `minmax(0, 1fr) ${opts.sidebarWidth}`;
  }

  const mainCol = document.createElement("div");
  mainCol.className = "pydaq-dialog-main";
  if (typeof opts.body === "string") mainCol.innerHTML = opts.body;
  else mainCol.appendChild(opts.body);
  contentRow.appendChild(mainCol);

  if (opts.sidebar) {
    const sideCol = document.createElement("aside");
    sideCol.className = "pydaq-dialog-side";
    if (typeof opts.sidebar === "string") sideCol.innerHTML = opts.sidebar;
    else sideCol.appendChild(opts.sidebar);
    contentRow.appendChild(sideCol);
  }

  const footer = document.createElement("div");
  footer.className = "pydaq-dialog-footer";

  if (opts.footerLeft) {
    const leftBox = document.createElement("div");
    leftBox.className = "pydaq-dialog-footer-left";
    if (typeof opts.footerLeft === "string") leftBox.innerHTML = opts.footerLeft;
    else leftBox.appendChild(opts.footerLeft);
    footer.appendChild(leftBox);
  }

  const actionsWrap = document.createElement("div");
  actionsWrap.className = "pydaq-dialog-footer-actions";
  footer.appendChild(actionsWrap);

  // Center on a physical pixel: a half-pixel origin blurs Qt-sized borders
  // and rasterizes an odd-height window one pixel taller than its frame.
  let dx=0, dy=0;
  const snapFrame = () => {
    if (!dialog.getClientRects().length) return;
    const box=dialog.getBoundingClientRect(), scale=window.devicePixelRatio || 1;
    const x=box.left-dx, y=box.top-dy;
    dx=Math.round(x*scale)/scale-x; dy=Math.round(y*scale)/scale-y;
    dialog.style.translate=`${dx}px ${dy}px`;
  };
  const frameObserver = new ResizeObserver(snapFrame);
  let closed = false;
  let closing = false;
  const finishClose = () => {
    if (closed) return;
    closed = true;
    frameObserver.disconnect();
    window.removeEventListener("keydown", onKey);
    if (opts.tool) {
      tools.delete(opts.tool);
      document.removeEventListener("focusin", hideTool);
    }
    backdrop.remove();
    blocked.forEach(el => { el.inert = false; });
    if (trigger instanceof HTMLElement && trigger.isConnected) {
      const origin=trigger;
      if(origin.matches(":disabled") && origin.hasAttribute("data-workbench-action-pending")){
        origin.addEventListener("workbench-action-settled",()=>{
          if(origin.isConnected && !origin.matches(":disabled") && document.activeElement===document.body)
            origin.focus({preventScroll:true});
        },{once:true});
      }else origin.focus({preventScroll:true});
    }
    opts.onClose?.();
  };
  const close = () => {
    if(closed || closing)return;
    if(!opts.beforeClose){finishClose();return;}
    closing=true;
    void opts.beforeClose().then(accepted=>{if(accepted)finishClose();}).finally(()=>{closing=false;});
  };
  const onKey = (evt: KeyboardEvent) => {
    if (evt.defaultPrevented || backdrop.inert || backdrop.hidden) return;
    if (evt.key === "Tab" && !opts.tool && !opts.modeless) {
      const controls = Array.from(dialog.querySelectorAll<HTMLElement>(
        "button, input, select, textarea, a[href], [tabindex]",
      )).filter(el => el.tabIndex >= 0 && !el.matches(":disabled") && el.getClientRects().length);
      controls.push(...document.querySelectorAll<HTMLButtonElement>(".session-receipts:not([inert]) button"));
      const first = controls[0];
      const last = controls[controls.length - 1];
      if (!first || !controls.includes(document.activeElement as HTMLElement) ||
          document.activeElement === (evt.shiftKey ? first : last)) {
        evt.preventDefault();
        (evt.shiftKey ? last : first)?.focus();
      }
      return;
    }
    if (evt.key !== "Escape") return;
    if (!opts.tool || dialog.contains(document.activeElement)) {
      evt.preventDefault();
      close();
    }
  };
  const acts: ModalAction[] = opts.actions?.length
    ? opts.actions
    : [{ label: "Close", onClick: (c) => c() }];

  for (const act of acts) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = act.danger ? "pydaq-btn-danger" : act.primary ? "pydaq-btn-primary" : "pydaq-btn";
    btn.textContent = act.label;
    if (act.disabled) btn.disabled = true;
    if (act.attr) btn.setAttribute(act.attr, "true");
    btn.addEventListener("click", () => act.onClick(close));
    actionsWrap.appendChild(btn);
  }

  dialog.append(header, contentRow, footer);
  backdrop.appendChild(dialog);
  if(opts.modeless)backdrop.classList.add("pydaq-tool-window");
  const hideTool = (event: FocusEvent) => {
    if (!backdrop.inert && event.target instanceof Element && !dialog.contains(event.target)) {
      backdrop.hidden = true;
    }
  };
  const blocked = opts.tool || opts.modeless ? [] : document.querySelectorAll<HTMLElement>(
    "#app-root:not([inert]), .pydaq-modal-backdrop:not([inert]), .session-receipts:not([inert])",
  );
  blocked.forEach(el => { el.inert = true; });
  document.body.appendChild(backdrop);
  frameObserver.observe(backdrop); frameObserver.observe(dialog); snapFrame();
  window.addEventListener("keydown", onKey);
  const firstBtn = actionsWrap.querySelector("button:not(:disabled)") as HTMLButtonElement | null;
  if (opts.tool) {
    backdrop.classList.add("pydaq-tool-window");
    dialog.tabIndex = -1;
    tools.set(opts.tool, {
      close,
      raise: () => {
        trigger = document.activeElement;
        backdrop.hidden = false;
        dialog.focus();
      },
    });
    document.addEventListener("focusin", hideTool);
  }
  firstBtn?.focus();
  return { close, dialog };
}
