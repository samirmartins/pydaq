const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, args:["--no-sandbox"]});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);
    await page.locator("[data-device-select]").waitFor();
    const names = selector => page.locator(selector + " option").allTextContents();
    const uno = ["Arduino Uno (COM1)"];
    for (const operation of ["get","send","step","model","pid","lqr","ddc"]) {
      await page.click(`[data-nav-op="${operation}"]`);
      assert.deepEqual(await names("[data-device-select]"), uno);
    }
    await page.click('[data-tool-btn="benchmark"]');
    assert.deepEqual(await names("#bm-dev"), uno);
    await page.keyboard.press("Escape");
    await page.click('[data-tool-btn="hardware"]');
    assert.deepEqual(await names("#hw-port"), uno);
    await page.keyboard.press("Escape");
    await page.check("[data-extra-arduinos]");
    await page.selectOption("[data-device-select]", {label:"Arduino Mega 2560 (COM3)"});
    await page.click('[data-tool-btn="benchmark"]');
    assert.equal(await page.inputValue("#bm-dev"),"Arduino Mega 2560 (COM3)");
    await page.keyboard.press("Escape");
    await page.uncheck("[data-extra-arduinos]");
    assert.deepEqual(await names("[data-device-select]"), uno);
    assert.equal(await page.inputValue("[data-device-select]"),uno[0]);
    await page.click('[data-refresh-devices]');
    assert.deepEqual(await names("[data-device-select]"), uno);
    for (const family of ["arduino", "nidaq"]) {
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-tool-btn="benchmark"]');
      const status = page.locator("[data-bm-status]");
      if (family === "nidaq") {
        assert.equal(await page.getAttribute("[data-bm-ch]","max"),"4");
        await page.selectOption("#bm-dev",{label:"USB-6211 (Dev2)"});
        assert.equal(await page.getAttribute("[data-bm-ch]","max"),"8");
        await page.selectOption("#bm-dev",{label:"USB-6008 (Dev1)"});
      }
      await page.fill("[data-bm-ch]", "2");
      await page.click("[data-bench-start]");
      await page.waitForFunction(() => document.querySelector("[data-bm-progress]").value > 0,
        null, {timeout:5000});
      assert.match(await status.innerText(), /Acquisition.*scans/);
      await page.click("[data-bm-cancel]");
      assert.match(await status.innerText(), /cancelled/);
      assert(await page.isDisabled("[data-bm-copy]"));
      await page.evaluate(() => {
        window.benchmarkStages = new Set();
        const el = document.querySelector("[data-bm-status]");
        new MutationObserver(() => window.benchmarkStages.add(el.textContent.split(" · ")[0]))
          .observe(el,{childList:true,subtree:true});
      });
      const start = Date.now();
      await page.click("[data-bench-start]");
      await page.waitForSelector("[data-bm-copy]:enabled",{timeout:25000});
      assert(Date.now() - start >= (family === "arduino" ? 6000 : 1000));
      await page.click("[data-bm-details]");
      const report = await page.innerText("[data-bm-report]");
      assert.match(report, /worker .* Hz, effective .* Hz/);
      assert.match(report, /Control: [1-9][0-9]* simulated read\/compute\/write cycles/);
      assert.match(report, /not a hardware calibration/);
      assert.match(await page.innerText("[data-bm-ctl-val]"), /Ts ≥/);
      const table = page.locator("[data-bm-acq-val] table");
      if (family === "arduino") {
        assert.deepEqual(await table.locator("thead th").allTextContents(), ["Experiment","Precision","Performance"]);
        assert.deepEqual(await table.locator("tbody th").allTextContents(),
          ["Data Acquisition / Filters","Open-Loop (Step)","System Identification"]);
        const cells = await table.locator("td").allTextContents();
        assert.equal(cells.length,6);
        assert(cells.every(text => /Hz/.test(text) && /s/.test(text)));
      } else {
        assert.equal(await table.count(),0);
        assert.match(await page.innerText("[data-bm-acq-val]"), /Ts ≥/);
      }
      const stages = await page.evaluate(() => [...window.benchmarkStages]);
      for (const stage of family === "arduino" ?
        ["Acquisition","Open-Loop (Step)","System Identification","Control"] : ["Acquisition","Control"]) {
        assert(stages.includes(stage), JSON.stringify(stages));
      }
      await page.keyboard.press("Escape");
    }
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
