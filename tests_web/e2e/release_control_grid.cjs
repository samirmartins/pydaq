const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 } });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 90000 });
    const shell = await page.locator("[data-pydaq-shell]").boundingBox();
    const failures = [];
    for (const family of ["arduino", "nidaq"]) {
      const ni = family === "nidaq";
      await page.selectOption("[data-family-select]", family);
      const pid = ni ? [469, 508] : [433, 544];
      const ddc = ni ? 437 : 401;
      for (const [op, targets] of [
        ["pid", [
          ["h3:text-is('Operating mode')", [269, 90, 710, 38]],
          ["[data-pid-mode='hardware']", [pid[0], 147, 87, 36]],
          ["[data-pid-mode='simulation']", [pid[0] + 95, 147, 93, 36]],
          ["[data-pid-in]", [pid[0], 211, pid[1], 36]],
          ["[data-pid-out]", [pid[0], 261, pid[1], 36]],
          ...(ni ? [["[data-control-terminal]", [469, 311, 508, 36]]] : []),
          ["h3:text-is('Reference and timing')", [269, ni ? 358 : 308, 710, 38]],
          ["[data-pid-sp]", [pid[0], ni ? 407 : 357, ni ? 250 : 268, 36]],
          ["[data-pid-ts]", [pid[0], ni ? 473 : 415, pid[1], 38]],
          ["h3:text-is('Controller gains')", [269, ni ? 522 : 464, 710, 38]],
          ["[data-pid-type]", [pid[0], ni ? 571 : 513, pid[1], 36]],
        ]],
        ["lqr", [
          ["h3:text-is('Operating mode')", [269, 90, 710, 38]],
          ["[data-lqr-mode='hardware']", [454, 139, 87, 36]],
          ["[data-lqr-mode='simulation']", [549, 139, 93, 36]],
          ["[data-lqr-in]", [454, 203, 523, 36]],
          ["[data-lqr-out]", [454, 253, 523, 36]],
          ...(ni ? [["[data-control-terminal]", [454, 303, 523, 36]]] : []),
          ["h3:text-is('System and reference')", [269, ni ? 350 : 308, 710, 38]],
          ["[data-lqr-edit-matrices]", [454, ni ? 399 : 357, 523, 34]],
          ["[data-lqr-edit-ref]", [576, ni ? 447 : 405, 127, 34]],
          ["[data-lqr-ts]", [454, ni ? 495 : 453, 523, 38]],
          ["[data-lqr-dur]", [454, ni ? 547 : 505, 523, 38]],
          ["h3:text-is('Plot and recording')", [269, ni ? 596 : 554, 710, 38]],
        ]],
        ["ddc", [
          ["h3:text-is('Session')", [269, 90, ni ? 710 : 724, 38]],
          ["[data-ddc-mode='hardware']", [ddc, 140, 87, 36]],
          ["[data-ddc-mode='simulation']", [ddc + 95, 140, 93, 36]],
          ["[data-ddc-sp]", [ddc, 188, 144, 36]],
          ["[data-ddc-unit]", [ddc + 152, 188, 150, 36]],
          ["[data-ddc-ts]", [ddc, 236, 144, 38]],
          ...(ni ? [["[data-control-terminal]", [437, 286, 71, 36]]] : []),
          ["[data-ddc-in]", [ddc, ni ? 334 : 286, ni ? 95 : 63, 36]],
          ["[data-ddc-out]", [ddc, ni ? 382 : 334, ni ? 100 : 64, 36]],
          ["h3:text-is('Recording')", [269, ni ? 430 : 382, ni ? 710 : 724, 38]],
          ["[data-save-path]", [ni ? 416 : 385, ni ? 522 : 474, ni ? 482 : 527, 34]],
        ]],
      ]) {
        await page.click(`[data-nav-op="${op}"]`);
        const pane = page.locator("[data-form-pane]");
        for (const [selector, expected] of targets) {
          const rect = await pane.locator(selector).boundingBox();
          const actual = rect && [rect.x - shell.x, rect.y - shell.y, rect.width, rect.height].map(Math.round);
          if (String(actual) !== String(expected)) failures.push(`${family}/${op} ${selector}: ${actual} != ${expected}`);
        }
        if (op === "pid") {
          if (await pane.getByRole("group", { name: "Plot data", exact: true }).count()) {
            failures.push(`${family}/${op}: PID has no plot mode selector in the released workbench`);
          }
          if (!await pane.getByRole("heading", { name: "Recording", exact: true }).count()) {
            failures.push(`${family}/${op}: native Recording section is missing`);
          }
        }
      }
    }
    assert.deepEqual(failures, [], failures.join("\n"));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
