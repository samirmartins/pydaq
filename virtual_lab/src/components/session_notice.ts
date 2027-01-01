// A completed experiment remains available until the user acknowledges its receipt.
export function sessionNotice(heading: string, lines: string[], tone: "information" | "warning" = "information"): void {
  let stack = document.querySelector<HTMLElement>(".session-receipts:not([inert])");
  if (!stack) {
    stack = document.createElement("div");
    stack.className = "session-receipts";
    document.body.append(stack);
  }
  const notice = document.createElement("section");
  notice.className = "session-receipt";
  notice.setAttribute("role", "status");
  notice.setAttribute("aria-label", heading);
  notice.dataset.noticeTone = tone;
  notice.innerHTML = '<span class="receipt-information" aria-hidden="true">i</span><div><strong></strong><p></p></div><button type="button" class="pydaq-btn">OK</button>';
  notice.querySelector(".receipt-information")!.textContent = tone === "warning" ? "!" : "i";
  notice.querySelector("strong")!.textContent = heading;
  notice.querySelector("p")!.textContent = lines.filter(Boolean).join("\n");
  notice.querySelector("button")!.onclick = () => {
    notice.remove();
    if (!stack.childElementCount) stack.remove();
  };
  stack.append(notice);
}
