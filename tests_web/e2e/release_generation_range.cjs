const { chromium } = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 } });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 90000 });
    await page.selectOption("[data-family-select]", "nidaq");
    await page.click('[data-nav-op="send"]');
    const min = page.getByLabel("Minimum voltage (V)", { exact: true });
    const max = page.getByLabel("Maximum voltage (V)", { exact: true });
    const cta = page.getByRole("button", { name: "Signal Generation", exact: true }).last();
    const pane = page.locator("[data-form-pane]");
    await min.waitFor({timeout: 4000});
    assert.equal(await min.inputValue(), "0");
    assert.equal(await max.inputValue(), "5");
    const chooser = page.waitForEvent("filechooser");
    await pane.getByRole("button", { name: "Browse", exact: true }).press("Enter");
    await (await chooser).setFiles({ name: "range.dat", mimeType: "text/plain", buffer: Buffer.from("1.2\n2.4\n1.2\n") });
    await cta.locator("xpath=self::*[not(@disabled)]").waitFor({timeout: 15000});
    await max.fill("2");
    assert(await cta.isDisabled());
    assert.match(await pane.getByRole("alert").innerText(), /outside the output range/);
    assert(await max.evaluate(el => el === document.activeElement));
    await max.fill("1");
    await min.fill("1");
    assert.match(await pane.getByRole("alert").innerText(), /lower than/);
    await max.fill("");
    assert.match(await pane.getByRole("alert").innerText(), /voltage/);
    await max.fill("3");
    await cta.locator("xpath=self::*[not(@disabled)]").waitFor({timeout: 15000});
    assert.equal(await pane.getByLabel("Signal file path").inputValue(), "range.dat");
    await page.selectOption("[data-sd-preset]", "sine");
    await pane.getByRole("heading", {name: "Signal parameters", exact: true}).waitFor();
    const config = pane.locator("[data-sd-configure]");
    await config.locator("xpath=self::*[not(@disabled)]").waitFor({timeout: 15000});
    await cta.locator("xpath=self::*[not(@disabled)]").waitFor({timeout: 15000});
    await config.click();
    assert.equal(await page.locator('[data-source-field="bias"]').inputValue(), "2.000000");
    await page.keyboard.press("Escape");
    await page.selectOption("[data-family-select]", "arduino");
    assert.equal(await min.count(), 0);
    await page.selectOption("[data-family-select]", "nidaq");
    assert.equal(await max.inputValue(), "3");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
