const assert = require("node:assert/strict");
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const browserContext = await browser.newContext();
    const page = await browserContext.newPage();
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:45000});
    await page.selectOption("[data-family-select]","nidaq");
    const expected = "https://www.ni.com/en-us/support/downloads/drivers/download.ni-daqmx.html";
    await browserContext.route(expected,route=>route.abort());
    const href = page.getByRole("link",{name:"Hardware Setup",exact:true});
    assert.equal(await href.getAttribute("href"),expected);
    const popupPromise = page.waitForEvent("popup");
    await href.click();
    const popup = await popupPromise;
    await popup.close();
    assert.equal(await page.getByRole("dialog").count(),0);
    const faults = page.locator("[data-hw-fault]");
    const diagnostics = page.getByRole("button",{name:"Virtual device diagnostics"});
    for (const [fault, message] of [
      ["driver_missing",/drivers not detected/i], ["disconnected",/NI-DAQ device Dev1 is disconnected/i],
      ["timeout",/read.*timed out/i], ["",/USB-6008.*ready/i],
    ]) {
      await faults.selectOption(fault);
      await diagnostics.click();
      const panel = page.getByRole("dialog",{name:/Hardware Setup.*NI-DAQ/});
      assert.equal(await panel.getAttribute("aria-modal"),"false");
      const check = panel.getByRole("button", {name:"Check device"});
      await check.click();
      await panel.getByText(message).waitFor();
      assert.equal(await check.evaluate(button => document.activeElement === button), true,
        "The completed check must restore keyboard focus");
      assert.equal(await panel.getByRole("button",{name:/Upload/i}).count(),0);
      await page.keyboard.press("Escape");
      await panel.waitFor({state:"detached"});
    }
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1)});
