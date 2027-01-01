const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const JSZip = require("jszip");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800},acceptDownloads:true});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    const upload = (selector, value) => page.locator(selector).setInputFiles({
      name:"reference.dat",mimeType:"text/plain",buffer:Buffer.from(value),
    });
    for (const [family,inputs,equilibrium] of [["arduino","1",[0.1]],["nidaq","2",[0,0]]]) {
      await page.selectOption("[data-family-select]",family);
      await page.click('[data-nav-op="lqr"]');
      await page.click('[data-lqr-mode="simulation"]');
      await page.click("[data-lqr-edit-matrices]");
      await page.fill("[data-lqr-m]",inputs);
      await page.press("[data-lqr-m]","Tab");
      await page.click("[data-lqr-apply-matrices]");
      await page.fill("[data-lqr-ts]", "0.05");
      await page.fill("[data-lqr-dur]", "1");
      await page.check("[data-lqr-ref-yes]");
      await page.click("[data-lqr-edit-ref]");
      await page.click('[data-ref-tab="file"]');
      await upload("[data-lqr-ref-file]","# initial values, in volts\r\n1e0\t2.0 # one fixed row; preserve duration\r\n");
      if (family==="arduino") await upload("[data-lqr-eq-file]","0.1 # equilibrium\n");
      const preview=page.locator("[data-lqr-ref-status]");
      await page.waitForFunction(()=>/^(Loaded|Invalid)/.test(document.querySelector("[data-lqr-ref-status]").textContent));
      assert.equal(await preview.textContent(),"Loaded a fixed reference.",
        family+" must accept NumPy's release whitespace, notation and inline comment syntax");
      await page.click("[data-lqr-apply-ref]");
      assert.equal(await page.inputValue("[data-lqr-dur]"),"1",
        family+" one-row file holds a fixed setpoint; it must not rewrite duration to one sample");
      assert.match(await page.locator(".summary-list").innerText(),/Reference\s+Fixed file/);
      await page.fill("[data-lqr-dur]","1.25");
      assert.equal(await page.inputValue("[data-lqr-dur]"),"1.25");
      await page.click("[data-lqr-playback] summary");
      await page.click('[data-plot-mode="off"]');
      await page.check('[data-save-radio="yes"]');
      const [file] = await Promise.all([
        page.waitForEvent("download",{timeout:9000}),
        page.click("[data-footer-cta]"),
      ]);
      const zip = await JSZip.loadAsync(await fs.readFile(await file.path()));
      const meta = JSON.parse(await zip.file("timing.json").async("string"));
      assert.equal(meta.samples,26);
      assert(meta.complete);
      const rows = async name => (await zip.file(name).async("string")).trim().split("\n")
        .map(line=>line.split(",").map(Number));
      assert.deepEqual(await rows("x_ref.dat"),Array.from({length:26},()=>[1,2]));
      assert.deepEqual(await rows("u_eq.dat"),Array.from({length:26},()=>equilibrium));

      await page.click("[data-lqr-edit-ref]");
      await upload("[data-lqr-ref-file]","1 2\n2 3\n3 4\n");
      await page.click("[data-lqr-apply-ref]");
      assert.equal(await page.inputValue("[data-lqr-dur]"),"0.15");
      assert.match(await page.locator(".summary-list").innerText(),/Reference\s+Trajectory/);

      await page.click("[data-lqr-edit-ref]");
      await upload("[data-lqr-ref-file]","0x1 2\n");
      await page.waitForFunction(()=>/^(Loaded|Invalid)/.test(document.querySelector("[data-lqr-ref-status]").textContent));
      assert.match(await preview.textContent(),/^Invalid trajectory/);
      assert(await page.locator("[data-lqr-apply-ref]").isDisabled());
      await page.getByRole("button",{name:"Cancel",exact:true}).click();
      assert.equal(await page.inputValue("[data-lqr-dur]"),"0.15",
        "The rejected replacement and Cancel must leave the applied trajectory intact.");
    }
  } finally {
    await browser.close();
  }
})().catch(error=>{ console.error(error); process.exit(1); });
