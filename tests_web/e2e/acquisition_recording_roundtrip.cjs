const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const JSZip = require("jszip");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath:process.env.CHROMIUM_PATH,
    args:["--no-sandbox", "--disable-dev-shm-usage"] });
  try {
    const page = await browser.newPage({ acceptDownloads:true, viewport:{width:1360,height:800} });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    const saved = [];
    page.on("download", download => saved.push(download.suggestedFilename()));
    const start = page.locator("[data-footer-cta]");
    const archive = async (family, name, download) => {
      assert.match(download.suggestedFilename(), /^data_acquisition_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
      const copy = path.join(process.argv[3], family+"-"+name+".zip");
      await fs.copyFile(await download.path(), copy);
      const zip = await JSZip.loadAsync(await fs.readFile(copy));
      assert(zip.file("data.dat") && zip.file("time.dat") && zip.file("timing.json"));
      assert(zip.file("data_filtered.dat") && zip.file("filter_coeffs.dat"));
    };
    const acknowledge = label => page.getByRole("status", {name:label, exact:true}).getByRole("button", {name:"OK"}).click();
    const spectrum = page.getByRole("dialog", {name:/Frequency Response/});
    const editor = page.getByRole("dialog", {name:/Digital filter/});

    for (const [family, channels] of [["arduino", ["A0", "A2"]], ["nidaq", ["Dev1/ai0", "Dev1/ai2"]]]) {
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-nav-op="get"]');
      await page.click('[data-plot-mode="off"]');
      await page.check('[data-save-radio="yes"]');
      await page.locator("[data-gd-channels] summary").click();
      for (const item of await page.locator("[data-gd-channels] input").all()) await item.setChecked(channels.includes(await item.inputValue()));
      await page.keyboard.press("Escape");
      await page.fill("[data-gd-ts]", ".05");
      await page.fill("[data-gd-dur]", ".35");
      await page.locator("[data-open-filter-dialog]").click();
      await editor.locator("[data-filter-kind]").selectOption(family === "arduino" ? "fir" : "iir");
      await editor.locator("[data-filter-design]").selectOption(family === "arduino" ? "Gauss" : "Elliptic");
      await editor.locator("[data-filter-order]").fill("4");
      if (family === "nidaq") {
        await editor.locator("[data-filter-mode]").selectOption("bandpass");
        await editor.locator("[data-filter-cut1]").fill("2");
        await editor.locator("[data-filter-cut2]").fill("6");
        await editor.locator("[data-filter-rp]").fill("0.7");
        await editor.locator("[data-filter-rs]").fill("35");
      } else {
        await editor.locator("[data-filter-cut1]").fill("3");
      }
      await editor.locator('[data-filter-plot="yes"]').check();
      await editor.getByRole("button", {name:"Apply filter", exact:true}).click();
      await editor.waitFor({state:"detached"});
      const [automatic] = await Promise.all([page.waitForEvent("download", {timeout:6000}), start.click()]);
      await archive(family, "complete", automatic);
      await spectrum.waitFor({timeout:4000});
      assert.equal(await spectrum.locator("canvas").count(), 4);
      assert.equal(await page.locator("[data-gd-plot]").count(), 0, "Off hides only the acquisition plot");
      await page.keyboard.press("Escape");
      await spectrum.waitFor({state:"detached"});
      await acknowledge("Session complete");
      const [manual] = await Promise.all([
        page.waitForEvent("download", {timeout:6000}), page.locator("[data-gd-inline-zip]").click(),
      ]);
      await archive(family, "manual", manual);

      await page.check('[data-save-radio="no"]');
      await page.click('[data-plot-mode="realtime"]');
      await page.fill("[data-gd-dur]", "2.5");
      const preceding = saved.length;
      await start.click();
      await page.waitForFunction(() => Number(document.querySelector("[data-gd-stream-msg]")?.textContent.match(/Streaming sample (\d+)/)?.[1]) >= 5);
      await page.getByRole("button", {name:"Stop", exact:true}).click();
      await page.waitForSelector('[data-gd-stream-msg]:has-text("Stopped at sample")');
      await acknowledge("Session cancelled");
      assert.equal(await spectrum.count(), 0, "A stopped prefix must not open an analysis window");
      assert.equal(saved.length, preceding, "Save = No must leave a stopped run available without automatic delivery");
      await page.getByRole("button", {name:"More plot options", exact:true}).click();
      const [partial] = await Promise.all([
        page.waitForEvent("download", {timeout:6000}), page.getByRole("button", {name:"Export ZIP", exact:true}).click(),
      ]);
      await archive(family, "stopped", partial);
      await page.keyboard.press("Escape");
      await page.locator("[data-gd-stream-msg]").waitFor({state:"detached"});

      // The workbench accepts a valid half-millisecond period on both boards.
      // Use a short real capture instead of proving only that a field changed.
      await page.click('[data-plot-mode="off"]');
      await page.check("[data-gd-filter-off]");
      await page.fill("[data-gd-dur]", ".2");
      await page.fill("[data-gd-ts]", ".0005");
      await page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled, null, {timeout:2500});
      await start.click();
      await page.locator("[data-gd-stats]").waitFor();
      const fast = await page.evaluate(() => JSON.parse(window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["timing.json"]));
      assert.equal(fast.requested_s, .0005);
      assert.equal(fast.samples, 401);
      assert(fast.complete && fast.valid);
      await acknowledge("Session complete");
      if (family === "arduino") {
        await page.fill("[data-gd-ts]", ".00005");
        await page.waitForSelector('[data-footer-status]:has-text("222 µs")');
        assert(await start.isDisabled(), "The released Precision ADC floor depends on the two selected channels");
        await page.selectOption("[data-gd-adc]", "performance");
        await page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled, null, {timeout:2500});
        assert.equal(Number(await page.locator("[data-gd-ts]").inputValue()), .00005);
      }
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
