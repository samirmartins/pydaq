const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 }, acceptDownloads: true });
    await page.addInitScript(() => {
      const send = Worker.prototype.postMessage;
      window.signalWrites = [];
      const read = File.prototype.text;
      File.prototype.text = function () {
        if (this.name !== "empty.dat") return read.call(this);
        return new Promise(resolve => {
          window.finishFileRead = () => resolve(read.call(this));
        });
      };
      Worker.prototype.postMessage = function (message, ...rest) {
        const method = message?.params?.method;
        if (["output_start", "output_next", "run_send_data"].includes(method)) window.signalWrites.push(method);
        return send.call(this, message, ...rest);
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 90000 });
    await page.click('[data-nav-op="send"]');
    await page.click('[data-plot-mode="off"]');
    const footer = page.locator("[data-footer-cta]");
    const path = page.getByLabel("Signal file path", {exact: true});
    const problem = page.locator("[data-sd-error]");
    const upload = async (name, contents) => {
      const picking = page.waitForEvent("filechooser");
      await page.getByRole("button", { name: "Browse", exact: true }).click();
      await (await picking).setFiles({ name, mimeType: "text/plain", buffer: Buffer.from(contents) });
    };
    const chooseChannels = async (...pins) => {
      const picker = page.locator("[data-sd-picker]");
      await picker.locator("summary").click();
      for (const option of await picker.locator("input").all()) {
        await option.setChecked(pins.includes(await option.inputValue()));
      }
      await page.keyboard.press("Escape");
    };
    await chooseChannels("D2");
    await upload("intermediate.dat", "0\n1.25\n5\n0\n");
    await page.waitForSelector("[data-sd-preview] svg");
    assert(await footer.isDisabled(), "A file cannot start on Uno D2 with intermediate levels");
    assert.match(await problem.innerText(), /D2.*0.*5.*PWM/);
    assert.deepEqual(await page.evaluate(() => window.signalWrites), []);
    await chooseChannels("D2", "D3 (PWM)");
    await upload("mixed.dat", "0 0\n5 1.25\n0 3.75\n5 5\n");
    await page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled);
    assert.equal(await problem.innerText(), "", "Check levels against each destination column, not all columns");
    await chooseChannels("D2");
    await upload("first.dat", "0\n5\n0\n5\n");
    await page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled);
    await upload("broken.dat", "0\nNaN\n5\n");
    await page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled ||
      document.querySelector("[data-sd-error]").textContent.length > 0);
    assert(await footer.isDisabled(), "A rejected file must never leave the previous output ready to run");
    assert.equal(await path.inputValue(), "broken.dat");
    assert.match(await problem.innerText(), /numeric|finite/);
    await upload("empty.dat", "\ufeff# an empty measurement file\n\n");
    await page.waitForFunction(() => window.finishFileRead);
    assert.equal(await path.inputValue(), "empty.dat");
    assert(await footer.isDisabled());
    assert.equal(await problem.innerText(), "", "Do not announce a false dimension error before reading finishes");
    assert.match(await page.locator("[data-footer-status]").innerText(), /reading signal file/i);
    await page.click('[data-plot-mode="end"]');
    assert(await footer.isDisabled(), "Changing plot mode while reading must not enable the previous file");
    await page.evaluate(() => window.finishFileRead());
    await page.waitForSelector('[data-sd-error]:has-text("empty")');
    await page.click('[data-plot-mode="off"]');
    assert(await footer.isDisabled());
    assert.match(await problem.innerText(), /empty/i);

    await upload("release.dat", "\ufeff# UTF-8 measurement export\n0.0e+0\n5 # upper level\n0\n5\n");
    await page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled);
    assert.equal(await path.inputValue(), "release.dat");
    assert.equal(await problem.innerText(), "");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-sd-complete]");
    assert.equal(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["input.dat"]), "0\n5\n0\n5\n");

    await upload("fixture.csv", "0,5\n5,0\n0,5\n");
    await page.waitForSelector('[data-sd-error]:has-text("finite signal columns")');
    assert.equal(await path.inputValue(), "fixture.csv");
    assert(await footer.isDisabled(), "The original two-column shape must agree with the selected outputs");
    assert.match(await problem.innerText(), /columns/i);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
