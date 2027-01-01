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
      for (const [op, hardware, entries] of [
        ["pid", [433, 145, 87, 36], [
          ["h3:text-is('Operating mode')", [269, 88, 710, 38]],
          ["h3:text-is('Reference and timing')", [269, ni ? 273 : 265, 710, 38]],
          ["[data-pid-sp]", [433, ni ? 322 : 314, 268, 36]],
          ["[data-pid-ts]", [433, ni ? 388 : 372, 544, 38]],
          ["h3:text-is('Controller gains')", [269, ni ? 437 : 421, 710, 38]],
          ["[data-pid-type]", [433, ni ? 486 : 470, 544, 36]],
        ]],
        ["lqr", [454, 137, 87, 36], [
          ["h3:text-is('Operating mode')", [269, 88, ni ? 724 : 710, 38]],
          ["h3:text-is('System and reference')", [269, ni ? 184 : 236, ni ? 724 : 710, 38]],
          ["[data-lqr-edit-matrices]", [454, ni ? 233 : 285, ni ? 537 : 523, 34]],
          ["[data-lqr-edit-ref]", [576, ni ? 281 : 333, 127, 34]],
          ["[data-lqr-ts]", [454, ni ? 329 : 381, ni ? 537 : 523, 38]],
          ["[data-lqr-dur]", [454, ni ? 381 : 433, ni ? 537 : 523, 38]],
          ["h3:text-is('Plot and recording')", [269, ni ? 430 : 482, ni ? 724 : 710, 38]],
        ]],
        ["ddc", [ni ? 416 : 401, 138, 87, 36], [
          ["h3:text-is('Session')", [269, 88, 724, 38]],
          ["[data-ddc-sp]", [ni ? 416 : 401, 186, 144, 36]],
          ["[data-ddc-ts]", [ni ? 416 : 401, 234, 144, 38]],
          ["[data-ddc-plant-details] summary", [269, 284, 724, 39]],
          ["h3:text-is('Recording')", [269, 363, 724, 38]],
          ["[data-save-path]", [ni ? 416 : 385, 455, ni ? 496 : 527, 34]],
        ]],
      ]) {
        await page.click(`[data-nav-op="${op}"]`);
        await page.click(`[data-${op}-mode="simulation"]`);
        const pane = page.locator("[data-form-pane]");
        for (const selector of [`[data-${op}-in]`, `[data-${op}-out]`, "[data-control-terminal]"]) {
          if (await pane.locator(selector).isVisible()) failures.push(`${family}/${op}: ${selector} is restricted to hardware`);
        }
        const [hwX, hwY] = hardware;
        for (const [selector, expected] of [
          [`[data-${op}-mode="hardware"]`, hardware],
          [`[data-${op}-mode="simulation"]`, [hwX+95, hwY, 93, 36]], ...entries,
        ]) {
          const rect = await pane.locator(selector).boundingBox();
          const actual = rect && [rect.x - shell.x, rect.y - shell.y, rect.width, rect.height].map(Math.round);
          if (String(actual) !== String(expected)) failures.push(`${family}/${op} ${selector}: ${actual} != ${expected}`);
        }
        await page.click(`[data-${op}-mode="hardware"]`);
      }
    }
    assert.deepEqual(failures, [], failures.join("\n"));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
