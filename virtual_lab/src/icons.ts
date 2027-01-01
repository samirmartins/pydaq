/** Exact SVG paths from desktop pydaq/guis/workbench.py ICONS */
export const RAIL_ICON_PATHS: Record<string, string> = {
  get: "M1 12H6L9 4L14 20L17 12H23",
  send: "M1 12Q6 -5 12 12T23 12",
  step: "M2 19H11V5H22",
  model: "M2 20C15 20 9 4 22 4M3 14H6M17 10H20",
  pid: "M2 5H22M2 12H22M2 19H22M7 2V8M16 9V15M10 16V22",
  lqr: "M8 3H4V21H8M16 3H20V21H16M8 9H10M14 9H16M8 15H10M14 15H16",
  ddc: "M2 18V8H7V18H12V4H17V18H22",
  benchmark: "M3 18A10 10 0 1 1 21 18M12 15L17 7",
  hardware: "M5 5H19V19H5ZM9 1V5M15 1V5M9 19V23M15 19V23M1 9H5M1 15H5M19 9H23M19 15H23M9 9H15V15H9Z",
  docs: "M4 3H20V21H4ZM9 3V21M12 8H17M12 12H17",
};

export function railIconSvg(key: string): string {
  const d = RAIL_ICON_PATHS[key] || "";
  return `<svg class="rail-icon" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
}
