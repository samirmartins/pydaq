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
    const actual = async (locator) => {
      const rect = await locator.boundingBox();
      assert(rect, "The released form control is visible");
      return [rect.x - shell.x, rect.y - shell.y, rect.width, rect.height].map(Math.round);
    };
    const failures = [];
    for (const family of ["arduino", "nidaq"]) {
      const ni = family === "nidaq";
      await page.selectOption("[data-family-select]", family);
      for (const [op, formWidth, entries] of [
        ["get", 728, [
          ["[data-gd-channels] summary", [267, 165, 359, 36]],
          ["[data-gd-ts]", [267, 289, 359, 38]],
          ["[data-form-pane] h3:nth-child(1):text-is('Output')", [267, 377, 728, 38]],
        ]],
        ["send", 728, [
          ["[data-sd-picker] summary", [267, 165, 359, 36]],
          ["[data-sd-preset]", [636, 165, 359, 36]],
          ["[data-sd-ts]", [267, ni ? 367 : 289, 359, 38]],
          ["[data-form-pane] h3:text-is('Signal file')", [267, ni ? 415 : 337, 728, 38]],
          ["[data-form-pane] [data-plot-mode='realtime']", [636, ni ? 463 : 385, 113, 36]],
          ["[data-sd-path]", [267, ni ? 539 : 461, 647, 34]],
        ]],
        ["step", 714, [
          ["[data-sr-in] summary", [267, 165, 352, 36]],
          ["[data-sr-stimulus]", [267, 241, 352, 36]],
          ["[data-sr-ts]", [267, ni ? 443 : 365, 352, 38]],
          ["[data-sr-steptime]", [629, ni ? 481 : 403, 352, 38]],
          ["[data-sr-ctype]", [870, ni ? 529 : 451, 111, 36]],
          ["[data-form-pane] h3:text-is('Output')", [267, ni ? 665 : 587, 714, 38]],
        ]],
        ["model", 714, [
          ["[data-gm-in]", [267, 165, 466, 36]],
          ["[data-gm-excitation]", [267, 241, 466, 36]],
          ["[data-open-exc-preview]", [267, 287, 352, 34]],
          ["[data-gm-start]", [267, 409, 466, 38]],
          ["[data-gm-ts]", [743, 409, 238, 38]],
          ["[data-gm-mode]", [267, 528, 466, 36]],
          ["[data-form-pane] h3:text-is('Output')", [267, 575, 714, 38]],
          ["[data-form-pane] [data-plot-mode='realtime']", [743, 623, 84, 36]],
          ["[data-save-path]", [267, 709, 633, 34]],
        ]],
      ]) {
        await page.click(`[data-nav-op="${op}"]`);
        for (const [selector, expected] of [
          ["[data-form-pane] h3", [267, 87, formWidth, 38]], ...entries,
        ]) {
          const bounds = await actual(page.locator(selector).first());
          if (String(bounds) !== String(expected)) {
            failures.push(`${family}/${op} ${selector}: ${bounds} != ${expected}`);
          }
        }
      }
    }
    assert.deepEqual(failures, [], failures.join("\n"));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
