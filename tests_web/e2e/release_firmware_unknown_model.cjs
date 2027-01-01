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
    const faults = page.locator("[data-hw-fault]");
    assert((await faults.locator("option").evaluateAll(options => options.map(o => o.value)))
      .includes("unknown_board_model"));
    await faults.selectOption("unknown_board_model");
    await page.click('[data-tool-btn="hardware"]');
    const firmware = page.getByRole("dialog", { name: "PyDAQ - Firmware Manager" });
    const model = firmware.getByLabel("Board model");
    const upload = firmware.getByRole("button", { name: "Upload firmware" });

    await firmware.getByRole("button", { name: "Check firmware" }).click();
    await firmware.getByText(/board model was not detected/i).waitFor();
    assert.equal(await model.inputValue(), "");
    await upload.click();
    await firmware.getByText(/No firmware written/).waitFor();
    assert.equal(await model.evaluate(el => document.activeElement === el), true);
    assert.equal(await firmware.getByRole("progressbar").getAttribute("aria-valuenow"), "0");
    assert.equal(await faults.inputValue(), "unknown_board_model");
    assert.equal(await page.getByRole("dialog", { name: "Success" }).count(), 0);

    await model.selectOption("Arduino Mega 2560");
    await upload.click();
    await firmware.getByText(/matching virtual board model/).waitFor();
    assert.equal(await firmware.getByRole("progressbar").getAttribute("aria-valuenow"), "0");
    assert.equal(await faults.inputValue(), "unknown_board_model");

    await model.selectOption("Arduino Uno");
    await upload.click();
    await page.getByRole("dialog", { name: "Success" }).getByRole("button", { name: "OK" }).click();
    assert.equal(await firmware.getByRole("progressbar").getAttribute("aria-valuenow"), "100");
    await firmware.getByRole("button", { name: "Check firmware" }).click();
    await firmware.getByText(/PYDAQ4 firmware verified.*Arduino Uno/).waitFor();
    assert.equal(await faults.inputValue(), "");
    await page.keyboard.press("Escape");
    await firmware.waitFor({ state: "detached" });
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
