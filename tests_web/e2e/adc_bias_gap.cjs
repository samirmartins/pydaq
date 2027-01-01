const assert = require("node:assert/strict");
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage();
    await page.addInitScript(() => {
      window.adcTicks = [];
      const original = Worker.prototype.postMessage;
      Worker.prototype.postMessage = function(message, ...rest) {
        const rpc = message.params;
        if (rpc?.method === "acquisition_next") {
          window.adcTicks.push({sent:performance.now(), count:rpc.args.count, bias:rpc.args.u_bias});
        }
        return original.call(this, message, ...rest);
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:45000});
    // Keep the timing test's sensor noise below the 150 mV pre-step threshold (50 dB).
    await page.fill("#bench-noise", "11");
    for (const family of ["arduino", "nidaq"]) {
      await page.selectOption("[data-family-select]", family);
      await page.evaluate(() => { window.adcTicks = []; });
      await page.click('[data-plot-mode="off"]');
      await page.locator("[data-gd-ts]").fill("0.02");
      await page.locator("[data-gd-dur]").fill("1.6");
      const supply = page.getByLabel("Bench supply (V)");
      await supply.fill("0");
      await supply.press("Tab");
      await page.click("[data-footer-cta]");
      await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=8);
      const change = await page.evaluate(() => {
        const releaseWall = performance.now() + 360;
        while (performance.now() < releaseWall) {
          // A deliberate dropped presentation interval. The actual worker is not replaced.
        }
        const t = performance.now();
        const input = document.querySelector("[data-bench-bias]");
        input.value = "4";
        input.dispatchEvent(new Event("change", {bubbles:true}));
        return t;
      });
      await page.waitForSelector("[data-gd-stats]");
      const result = await page.evaluate(() => ({
        ticks:window.adcTicks,
        files:window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts,
      }));
      const firstMoved = result.ticks.findIndex(t => t.bias === 4);
      assert(firstMoved > 0, "Real acquisition must receive the new bias before the operation completes");
      const oldSamples = result.ticks.slice(0,firstMoved).reduce((n,t)=>n+t.count,0);
      const oldDue = Math.floor((change - result.ticks[0].sent)/20);
      const values = result.files["data.dat"].trim().split(/\s+/).map(Number);
      assert.equal(values.length,81);
      const message = {oldSamples, oldDue, maxBacklog: Math.max(...result.ticks.map(t=>t.count)),
        recordedBeforeChange:values.slice(0,oldDue).every(v=>v<.15), final:values.at(-1)};
      console.log(JSON.stringify({family, ...message}));
      // The first call follows the acquisition origin by less than one scan. Conservatively
      // compare only scans at least one full period before the committed supply change.
      assert(oldSamples >= oldDue, "Catch-up rewrote elapsed scans with a future supply value");
      assert(message.recordedBeforeChange, "Elapsed sensor samples must retain their old stimulus");
      assert(message.final>.5, "Samples after the change must reflect the new supply");
    }
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1);});
