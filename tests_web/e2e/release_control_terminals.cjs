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
    await page.selectOption("[data-family-select]", "nidaq");
    const terminal = page.getByRole("combobox", {name: "Terminal configuration", exact: true});
    const input = page.getByRole("combobox", {name: "Input channels", exact: true});
    const lqrInput=page.locator("[data-lqr-in]");
    const values = locator => locator.locator("option").evaluateAll(items => items.map(item => item.value));
    const inputValues=async()=>await lqrInput.count()
      ? lqrInput.locator('input[type="checkbox"]').evaluateAll(items=>items.map(item=>item.value))
      : values(input);
    const setInput=async value=>{
      if(!await lqrInput.count()){await input.selectOption(value);return;}
      await lqrInput.locator("summary").press("Enter");
      await lqrInput.locator(`input[value="${value}"]`).check();
      const checked=await lqrInput.locator('input[type="checkbox"]:checked').evaluateAll(items=>items.map(item=>item.value));
      for(const previous of checked.filter(item=>item!==value))
        await lqrInput.locator(`input[value="${previous}"]`).uncheck();
      await page.keyboard.press("Escape");
    };
    const inputValue=async()=>await lqrInput.count()
      ? (await lqrInput.locator("summary").innerText()).trim()
      : input.inputValue();
    const channels = (device, count) => Array.from({length: count}, (_, i) => `${device}/ai${i}`);
    for (const op of ["pid", "lqr", "ddc"]) {
      await page.click(`[data-nav-op="${op}"]`);
      await terminal.waitFor({timeout: 4000});
      assert.deepEqual(await values(terminal), ["Diff", "RSE"]);
      assert.equal(await terminal.inputValue(), "Diff");
      assert.deepEqual(await inputValues(), channels("Dev1", 4));
      await terminal.selectOption("RSE");
      assert.equal(await terminal.inputValue(), "RSE");
      assert.deepEqual(await inputValues(), channels("Dev1", 8));
      await setInput("Dev1/ai7");
      await terminal.selectOption("Diff");
      assert.equal(await inputValue(), "Dev1/ai0");
      await page.locator(`[data-${op}-mode="simulation"]`).click();
      assert.equal(await terminal.isVisible(), false, "Simulation does not expose physical terminals");
      await page.locator(`[data-${op}-mode="hardware"]`).click();
      assert.equal(await terminal.inputValue(), "Diff");
    }
    await page.selectOption("[data-device-select]", {label: "USB-6211 (Dev2)"});
    assert.deepEqual(await values(terminal), ["Diff", "RSE", "NRSE"]);
    assert.deepEqual(await inputValues(), channels("Dev2", 8));
    await terminal.selectOption("NRSE");
    assert.deepEqual(await inputValues(), channels("Dev2", 16));
    await page.click('[data-nav-op="lqr"]');
    assert.equal(await terminal.inputValue(), "NRSE");
    assert.deepEqual(await inputValues(), channels("Dev2", 16));
    await page.selectOption("[data-device-select]", {label: "USB-6008 (Dev1)"});
    assert.equal(await terminal.inputValue(), "Diff");
    assert.deepEqual(await inputValues(), channels("Dev1", 4));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
