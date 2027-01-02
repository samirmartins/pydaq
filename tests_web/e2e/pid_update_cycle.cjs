const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH, args: ["--no-sandbox","--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    await page.click('[data-nav-op="pid"]');
    await page.locator("[data-pid-ts]").fill("0.05");
    await page.locator("[data-pid-sp]").fill("2.5");
    await page.click("[data-footer-cta]");
    await page.waitForFunction(() => Number(document.querySelector("[data-pid-results]")?.dataset.cycles) >= 5);
    const beforeNew = await page.evaluate(() => {
      const cycles = Number(document.querySelector("[data-pid-results]").dataset.cycles);
      const deadline=performance.now()+500;
      while (performance.now() < deadline) {
        // Keep the real worker, but stall the UI's scheduled delivery.
      }
      document.querySelector("[data-pid-live-sp]").value = "4";
      document.querySelector("[data-pid-live-apply]").click();
      // At least eight more 50 ms cycles have already elapsed after allowing
      // for the two most recent cycles around the paint and the edit.
      return cycles + 8;
    });
    await page.waitForFunction(() => document.querySelector("[data-pid-live-msg]").textContent.includes("Applied"));
    await page.waitForFunction(count => Number(document.querySelector("[data-pid-results]")?.dataset.cycles)>count+4, beforeNew);
    const timing = await page.evaluate(async () => window.__PYDAQ_VIRTUAL_LAB__.engineCall("pid_export"));
    const values = timing["setpoint.dat"].trim().split(/\s+/).map(Number);
    const time = timing["time.dat"].trim().split(/\s+/).map(Number);
    const firstNew = values.findIndex(value=>value===4);
    assert.equal(values.length,time.length);
    console.log(JSON.stringify({firstNew, beforeNew, exportedCycles:values.length}));
    assert(firstNew >= beforeNew, "The new setpoint must not rewrite old PID cycles");
    assert(values.slice(0,firstNew).every(value=>value===2.5));
    assert(time.every((value,i)=>Math.abs(value-(i*0.05))<1e-12));
    await page.locator("[data-pid-live-toggle]").click();
    const stoppedAt = Number(await page.locator("[data-pid-results]").getAttribute("data-cycles"));
    await page.locator("[data-pid-live-sp]").fill("3");
    await page.locator("[data-pid-live-apply]").click();
    await page.locator("[data-pid-live-msg]").filter({hasText:"Scheduled for cycle"}).waitFor();
    assert.equal(Number(await page.locator("[data-pid-results]").getAttribute("data-cycles")),stoppedAt);
    await page.locator("[data-pid-live-toggle]").click();
    await page.locator("[data-pid-live-msg]").filter({hasText:/Applied .*SP=3/}).waitFor();
    const updated = await page.evaluate(async () => window.__PYDAQ_VIRTUAL_LAB__.engineCall("pid_export"));
    const resumed = updated["setpoint.dat"].trim().split(/\s+/).map(Number);
    assert(resumed.findIndex(value=>value===3)>=stoppedAt);

  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1)});
