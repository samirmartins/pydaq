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
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 45000 });
    const heading = page.locator(".pydaq-header-title");
    const hardware = page.locator('[data-tool-btn="hardware"]');
    const benchmark = page.locator('[data-tool-btn="benchmark"]');
    const step = page.locator('[data-nav-op="step"]');
    const app = page.locator("#app-root");
    const stepRect = await step.boundingBox();
    const clickStep = () => page.mouse.click(stepRect.x + 15, stepRect.y + stepRect.height / 2);

    await hardware.click();
    const firmware = page.getByRole("dialog", { name: "PyDAQ - Firmware Manager" });
    assert.equal(await firmware.getAttribute("aria-modal"), "true");
    assert.equal(await app.evaluate(el => el.inert), true);
    await clickStep();
    assert.equal(await heading.textContent(), "Data Acquisition");
    const focusInFirmware = () => firmware.evaluate(el => el.contains(document.activeElement));
    for (const key of ["Shift+Tab", "Tab", "Tab", "Shift+Tab"]) {
      await page.keyboard.press(key);
      assert.equal(await focusInFirmware(), true);
    }
    await page.keyboard.press("Escape");
    await firmware.waitFor({ state: "detached" });
    assert.equal(await app.evaluate(el => el.inert), false);
    assert.equal(await hardware.evaluate(el => document.activeElement === el), true);
    await clickStep();
    assert.equal(await heading.textContent(), "Open-Loop Experiment");

    await page.locator('[data-nav-op="get"]').click();
    await benchmark.click();
    const tool = page.getByRole("dialog", { name: /Performance Benchmark/ });
    assert.equal(await tool.getAttribute("aria-modal"), "false");
    assert.equal(await app.evaluate(el => el.inert), false);
    await tool.locator("[data-bm-ch]").fill("2");
    await clickStep();
    assert.equal(await heading.textContent(), "Open-Loop Experiment");
    await benchmark.click();
    assert.equal(await tool.locator("[data-bm-ch]").inputValue(), "2");
    await page.keyboard.press("Escape");
    await tool.waitFor({ state: "detached" });
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
