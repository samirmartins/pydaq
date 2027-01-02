const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const JSZip = require("jszip");
const {chromium} = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,
    args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800},acceptDownloads:true});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:60000});
    const [path, expected] = process.argv.slice(3);
    const numberRows = text => text.trim().split(/\r?\n/).filter(line=>!line.startsWith("#"))
      .map(line=>line.trim().split(/\s+/).map(Number));
    const recorded = numberRows(await fs.readFile(path,"utf8"));
    const openEstimate = async () => {
      const estimate = page.locator("details").filter({has:page.locator("[data-ddc-ufile]")});
      if (await estimate.getAttribute("open") === null) await estimate.locator("summary").click();
    };
    for (const family of ["arduino","nidaq"]) {
      await page.selectOption("[data-family-select]",family);
      await page.click('[data-nav-op="ddc"]');
      await page.click('[data-ddc-mode="simulation"]');
      await openEstimate();
      await page.locator("[data-ddc-ufile]").setInputFiles(path);
      await page.locator("[data-ddc-recorded-status]").filter({hasText:"Loaded prbs.dat."}).waitFor({timeout:3000});
      const estimate = page.locator("[data-ddc-est-result]");
      await page.click("[data-ddc-estimate-btn]");
      await estimate.filter({hasText:expected}).waitFor({timeout:3000});
      assert.equal((await page.locator("[data-ddc-yfile]").evaluate(control=>control.files.length)),0,
        "The released combined recording provides y and t without another picker");

      await page.check('[data-save-radio="yes"]');
      await openEstimate();
      await page.click("[data-ddc-estimate-btn]");
      await estimate.filter({hasText:expected}).waitFor({timeout:3000});
      await page.getByRole("button",{name:"Clear recording files",exact:true}).click();
      await page.click("[data-ddc-estimate-btn]");
      await estimate.filter({hasText:"Upload u and y .dat files"}).waitFor({timeout:3000});
      await page.locator("[data-ddc-ufile]").setInputFiles(path);
      await page.locator("[data-ddc-recorded-status]").filter({hasText:"Loaded prbs.dat."}).waitFor({timeout:3000});
      await page.locator("[data-ddc-design-details] summary").click();
      await page.selectOption("[data-ddc-src]","recorded");
      await page.click("[data-footer-cta]");
      const cycle = page.locator(".ddc-cycle-window");
      assert.equal(await cycle.locator("[data-ddc-session-source]").inputValue(),"recorded");
      await cycle.locator('[data-ddc-tab="control"]').click();
      await cycle.locator("[data-ddc-session-control-time]").fill("0.2");
      const downloaded = page.waitForEvent("download",{timeout:12000});
      void downloaded.catch(()=>{});
      await cycle.locator("[data-ddc-start]").click();
      await cycle.locator('[data-ddc-phase="done"]').waitFor({timeout:10000});
      const file = await downloaded;
      await file.saveAs(path + "." + family + ".zip");
      const zip = await JSZip.loadAsync(await fs.readFile(await file.path()));
      const meta = JSON.parse(await zip.file("timing.json").async("string"));
      assert.equal(meta.collection.source,"recording");
      assert.equal(meta.collection.samples,recorded.length);
      assert.equal(meta.control.samples,21);
      assert(meta.collection.complete && meta.control.complete);
      const saved = numberRows(await zip.file("excitation.dat").async("string"));
      assert.deepEqual(saved.map(row=>[row[0],row[2],row[3]]),recorded);
      await page.keyboard.press("Escape");
      await cycle.waitFor({state:"detached"});
    }
  } finally {
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
