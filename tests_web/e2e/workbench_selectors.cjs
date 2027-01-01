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
    const family = page.getByRole("combobox", {name: "Device family", exact: true});
    const adc = page.getByRole("combobox", {name: "ADC profile · PYDAQ4", exact: true});
    const channels = page.locator("[data-gd-channels] summary");
    const style = (locator, pseudo) => locator.evaluate((el, key) => {
      const css = getComputedStyle(el, key);
      return {image: css.backgroundImage, appearance: css.appearance, color: css.borderTopColor, weight: css.fontWeight};
    }, pseudo);
    const failures = [];
    const colors = await Promise.all([style(family), style(adc), style(channels, "::after")]);
    if (!colors.every(item => item.image.includes("data:image/svg+xml"))) {
      failures.push("Native and multi-channel selectors do not yet share the released triangle");
    }
    if (!(colors[0].image === colors[1].image && colors[1].image === colors[2].image)) {
      failures.push("Header, form and multi-channel selectors use different markers");
    }
    if ((await style(channels)).color !== "rgb(82, 108, 131)") {
      failures.push("The multi-channel selector lacks the reference outline");
    }
    const plots = page.getByRole("group", {name: "Plot data", exact: true});
    const final = plots.getByRole("button", {name: "At the end", exact: true});
    await final.click();
    assert.equal(await final.getAttribute("aria-pressed"), "true");
    if ((await style(final)).weight !== "700") failures.push("Selected workbench plot mode must be bold");
    await page.click('[data-nav-op="pid"]');
    const control = page.getByRole("group", {name: "PID mode"});
    const simulation = control.getByRole("button", {name: "Simulation", exact: true});
    await simulation.click();
    if ((await style(simulation)).weight !== "700") failures.push("Selected controller mode must be bold");
    await page.emulateMedia({forcedColors: "active"});
    if ((await style(family)).appearance !== "auto" || (await style(family)).image !== "none") {
      failures.push("High-contrast mode must keep the native browser select marker");
    }
    await family.focus();
    await family.press("End");
    await family.press("Enter");
    assert.equal(await family.inputValue(), "nidaq");
    assert.deepEqual(failures, [], failures.join("\n"));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
