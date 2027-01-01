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
    await page.locator("[data-open-filter-dialog]").click();
    const editor = page.getByRole("dialog", { name: /Digital filter/ });
    const kind = editor.locator("[data-filter-kind]");
    const design = editor.locator("[data-filter-design]");
    const mode = editor.locator("[data-filter-mode]");
    const lower = editor.locator("[data-filter-cut1]");
    const upper = editor.locator("[data-filter-cut2]");
    const ripple = editor.locator("[data-filter-rp]");
    const attenuation = editor.locator("[data-filter-rs]");
    const order = editor.locator("[data-filter-order]");
    const apply = editor.getByRole("button", { name: "Apply filter" });

    await lower.fill("0.25");
    await mode.selectOption("bandpass");
    assert.equal(await lower.inputValue(), "0.1", "FIR band limits are independent of single cutoff");
    await lower.fill("0.4");
    await upper.fill("0.8");
    await mode.selectOption("highpass");
    assert.equal(await lower.inputValue(), "0.25");
    await mode.selectOption("bandstop");
    assert.equal(await lower.inputValue(), "0.4");
    assert.equal(await upper.inputValue(), "0.8");

    await kind.selectOption("iir");
    await design.selectOption("Elliptic");
    await order.fill("4");
    await ripple.fill("0.8");
    await attenuation.fill("50");
    await lower.fill("1.5");
    await mode.selectOption("bandpass");
    assert.equal(await lower.inputValue(), "0.1", "IIR has its own band limits");
    await lower.fill("0.3");
    await upper.fill("0.7");
    await kind.selectOption("fir");
    assert.equal(await mode.inputValue(), "bandstop");
    assert.equal(await lower.inputValue(), "0.4");
    assert.equal(await upper.inputValue(), "0.8");
    await kind.selectOption("iir");
    assert.equal(await design.inputValue(), "Elliptic");
    assert.equal(await order.inputValue(), "4");
    assert.equal(await ripple.inputValue(), "0.8");
    assert.equal(await attenuation.inputValue(), "50");
    assert.equal(await lower.inputValue(), "0.3");
    assert.equal(await upper.inputValue(), "0.7");
    await apply.click();
    await editor.waitFor({ state: "hidden" });

    await page.locator("[data-open-filter-dialog]").click();
    assert.equal(await kind.inputValue(), "iir");
    assert.equal(await lower.inputValue(), "0.3");
    await mode.selectOption("lowpass");
    assert.equal(await lower.inputValue(), "1.5");
    await kind.selectOption("fir");
    assert.equal(await lower.inputValue(), "0.4");
    await lower.fill("0.55");
    await editor.getByRole("button", { name: "Cancel" }).click();
    await page.locator("[data-open-filter-dialog]").click();
    assert.equal(await kind.inputValue(), "iir");
    assert.equal(await mode.inputValue(), "bandpass");
    await kind.selectOption("fir");
    assert.equal(await lower.inputValue(), "0.4", "Cancel discards pending edits to inactive banks");
    await page.keyboard.press("Escape");
    await editor.waitFor({ state: "hidden" });
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
