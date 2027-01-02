const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH, args: ["--no-sandbox","--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:45000});
    for (const [family,mode] of [["arduino","simulation"],["nidaq","hardware"]]) {
      await page.selectOption("[data-family-select]",family);
      await page.click('[data-nav-op="ddc"]');
      await page.click(`[data-ddc-mode="${mode}"]`);
      await page.click("[data-ddc-design-details] summary");
      await page.selectOption("[data-ddc-src]","prbs");
      await page.locator("[data-ddc-ts]").fill("0.01");
      await page.click("[data-footer-cta]");
      await page.locator("[data-ddc-session-duration]").fill("2");
      await page.click('[data-ddc-tab="control"]');
      await page.locator("[data-ddc-session-control-time]").fill("1.8");
      await page.locator("[data-ddc-session-sp]").fill("2.5");
      await page.click("[data-ddc-apply-sp]");
      await page.click("[data-ddc-start]");
      await page.waitForFunction(() => {
        const pane = document.querySelector("[data-ddc-phase]");
        return pane?.dataset.ddcPhase === "control" && Number(pane.dataset.count) >= 20;
      },null,{timeout:18000});
      const editAfter = await page.evaluate(() => {
        const count = Number(document.querySelector("[data-ddc-phase]").dataset.count);
        const end = performance.now()+340;
        while (performance.now() < end) {
          // Delay the real UI scheduler without replacing the worker or samples.
        }
        document.querySelector("[data-ddc-session-sp]").value = "3.25";
        document.querySelector("[data-ddc-apply-sp]").click();
        return count+30;
      });
      await page.locator('[data-ddc-phase="done"]').waitFor({timeout:10000});
      const rows = await page.evaluate(async () => {
        const count = Number(document.querySelector('[data-ddc-phase="done"]').dataset.count);
        const collection = Number(document.querySelector("[data-ddc-used]").textContent);
        return await window.__PYDAQ_VIRTUAL_LAB__.engineCall("ddc_export",{collection, control:count});
      });
      const values = rows["measurement.dat"].trim().split("\n").slice(1).map(row=>Number(row.trim().split(/\s+/)[0]));
      const time = rows["time.dat"].trim().split(/\s+/).map(Number);
      const firstNew = values.findIndex(value=>value===3.25);
      console.log(JSON.stringify({case:family+" "+mode, firstNew, editAfter, exportedCycles:values.length}));
      assert.equal(values.length,time.length);
      assert(time.every((value,i)=>Math.abs(value-i*0.01)<1e-12));
      assert(firstNew>=editAfter,"A later NCbT reference must not replace the recorded setpoint of earlier scan times");
      assert(values.slice(0,firstNew).every(value=>value===2.5));
      await page.keyboard.press("Escape");
      await page.locator("[data-ddc-phase]").waitFor({state:"detached"});
    }
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1)});
