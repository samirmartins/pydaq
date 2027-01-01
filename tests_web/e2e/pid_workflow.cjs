const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const JSZip = require("jszip");
const {chromium} = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}, acceptDownloads:true});
    const errors = [];
    page.on("pageerror", error => errors.push(String(error)));
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:90000});
    const cycle = "[data-pid-results]";
    const period = 0.05;
    const scrollAndUse = async selector => {
      const field = page.locator(selector);
      await field.scrollIntoViewIfNeeded();
      await field.press("Enter");
    };
    const readCycles = () => page.locator(cycle).getAttribute("data-cycles").then(Number);
    const waitCycles = count => page.waitForFunction(
      count => Number(document.querySelector("[data-pid-results]")?.dataset.cycles) >= count, count);
    const save = async selector => {
      const file = page.waitForEvent("download");
      await scrollAndUse(selector);
      const result = await file;
      assert.match(result.suggestedFilename(), /^pid_control_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
      return JSZip.loadAsync(await fs.readFile(await result.path()));
    };
    const read = async (zip, name) => (await zip.file(name).async("string")).trim();
    const values = async (zip, name) => (await read(zip, name)).split(/\s+/).map(Number);
    for (const family of ["arduino", "nidaq"]) {
      await page.setViewportSize(family === "arduino" ? {width:1360,height:800} : {width:1024,height:547});
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-nav-op="pid"]');
      await page.click('[data-pid-mode="hardware"]');
      await page.fill("[data-pid-ts]", String(period));
      await page.fill("[data-pid-sp]", "3");
      await page.click('[data-save-radio="yes"]');
      await scrollAndUse("[data-footer-cta]");
      await waitCycles(4);
      assert.equal(await page.locator(cycle).count(), 1);
      await scrollAndUse("[data-pid-live-toggle]");
      const paused = await readCycles();
      await page.selectOption("[data-pid-live-type]", "PI");
      assert.equal(await page.locator("[data-pid-live-ki]").isEnabled(), true);
      assert.equal(await page.locator("[data-pid-live-kd]").isDisabled(), true);
      await page.fill("[data-pid-live-kp]", "5");
      await page.fill("[data-pid-live-ki]", ".2");
      const status = page.locator("[data-pid-live-msg]");
      await page.fill("[data-pid-live-sp]", "not a number");
      await scrollAndUse("[data-pid-live-apply]");
      await status.filter({hasText:"Setpoint requires a finite number"}).waitFor({timeout:2000});
      assert.equal(await status.getAttribute("role"), "alert");
      assert.equal(await page.locator("[data-pid-live-sp]").evaluate(el => el === document.activeElement), true);
      await page.fill("[data-pid-live-sp]", "20");
      await scrollAndUse("[data-pid-live-apply]");
      await status.filter({hasText:"Scheduled for cycle"}).waitFor();
      assert.equal(await readCycles(), paused, "Stop must pause the session while editing the draft");
      await scrollAndUse("[data-pid-live-toggle]");
      await status.filter({hasText:/Applied .*SP=20/}).waitFor();
      await waitCycles(paused + 3);
      await page.locator("[data-pid-live-sat]").filter({hasText:"upper limit, 5 V"}).waitFor();

      // Change the simulator's virtual-fault selector, not the worker replies or the clock.
      // The real PCB connection is irrelevant and no physical hardware is accessed.
      await page.evaluate(() => {
        const fault = document.querySelector("[data-hw-fault]");
        fault.value = "disconnected";
        fault.dispatchEvent(new Event("change", {bubbles:true}));
      });
      await status.filter({hasText:/PID control stopped: .*disconnected/}).waitFor({timeout:2000});
      assert.equal(await status.getAttribute("role"), "alert");
      assert.equal(await page.locator("[data-pid-live-toggle]").isDisabled(), true);
      assert.equal(await page.locator("[data-pid-live-apply]").isDisabled(), true);
      const failed = await readCycles();
      const zip = await save("[data-pid-close]");
      const timing = JSON.parse(await read(zip, "timing.json"));
      assert.equal(timing.source, "simulation");
      assert.equal(timing.valid, false);
      assert.equal(timing.complete, false);
      assert.match(timing.error, /disconnected/i);
      assert.equal(timing.samples, failed);
      const time = await values(zip, "time.dat");
      const references = await values(zip, "setpoint.dat");
      const action = await values(zip, "control_action.dat");
      assert.deepEqual(time, Array.from({length:failed}, (_, index) => index * period));
      assert(references.findIndex(value => value === 20) >= paused);
      assert.equal(action.at(-1), 5);
      assert.equal((await values(zip, "measurement.dat")).length, failed);
      assert.equal((await values(zip, "tracking_error.dat")).length, failed);
      await page.locator(cycle).waitFor({state:"detached"});

      // The same detected fault must not prevent an independent G(s) simulation.
      await page.click('[data-pid-mode="simulation"]');
      await page.fill("[data-pid-num]", "1");
      await page.fill("[data-pid-den]", "invalid");
      await page.selectOption("[data-pid-type]", "P");
      await page.fill("[data-pid-kp]", "1");
      await page.fill("[data-pid-sp]", "2.5");
      await page.selectOption("[data-pid-unit]", "Other");
      await page.fill("[data-pid-custom-unit]", "");
      await scrollAndUse("[data-footer-cta]");
      const setupError = page.locator('[data-footer-status][role="alert"]');
      await setupError.filter({hasText:/could not convert.*invalid/}).waitFor();
      assert.equal(await page.locator(cycle).count(), 0);
      assert.match(await page.locator("[data-summary-list]").textContent(), /2.5 Voltage \(V\)/);
      await page.fill("[data-pid-den]", "s+0.2");
      await scrollAndUse("[data-footer-cta]");
      await waitCycles(4);
      const simulation = await save("[data-pid-close]");
      const simulationTiming = JSON.parse(await read(simulation, "timing.json"));
      assert.equal(simulationTiming.valid, true);
      const output = await values(simulation, "measurement.dat");
      assert.equal(output[0], 0);
      assert(Math.abs(output[1] - .12437707813539974) < 1e-12);
      assert.equal((await values(simulation, "setpoint.dat"))[0], 2.5);
      assert.deepEqual(errors, []);
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
