const selectSinglePin = require("./select_single_pin.cjs");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const JSZip = require("jszip");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const cold = await browser.newPage();
    await cold.route("**/*.wasm",route=>route.abort());
    await cold.goto(process.argv[2]);
    await cold.waitForFunction(()=>window.__PYDAQ_VIRTUAL_LAB__?.getLayer()===0);
    const fallback = await cold.evaluate(async ()=>await window.__PYDAQ_VIRTUAL_LAB__.engineCall("run_step_response",{
      ts:.05,session_duration:.5,step_time:.2,u_init:0,u_final:5,calculate_pid:false,
      input_channels:["A0","A1"],output_channels:["D2","D3 (PWM)"]
    }));
    assert.deepEqual(Object.keys(fallback.measured_channels),["A0","A1"]);
    assert.deepEqual(Object.keys(fallback.applied_channels),["D2","D3 (PWM)"]);
    assert.deepEqual(fallback.applied_channels["D2"],fallback.applied_channels["D3 (PWM)"]);
    assert.deepEqual(fallback.artifacts["input.dat"].trim().split(/\s+/).map(Number).slice(-2),[5,5]);
    assert(Math.abs(fallback.time_channels.A1[3]-fallback.time_channels.A0[3]-.000111)<1e-12);
    await cold.close();
    const page = await browser.newPage();
    await page.addInitScript(() => {
      const read = File.prototype.text;
      File.prototype.text = function () {
        if (this.name !== "delayed.dat") return read.call(this);
        return new Promise(resolve => { window.finishStimulusRead = () => resolve(read.call(this)); });
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:60000});
    await page.click('[data-nav-op="step"]');
    const channel = page.locator("[data-sr-out]");
    const source = page.locator("[data-sr-stimulus]");
    const pins = () => channel.locator("input").evaluateAll(options => options.map(o => o.value));
    assert((await pins()).includes("D2"));
    await selectSinglePin(channel, "D2");
    await source.selectOption("sine");
    const expectedPins = ["D3", "D5", "D6", "D9", "D10", "D11"].map(pin => pin + " (PWM)");
    assert.deepEqual(await pins(), expectedPins, "non-step sources cannot run on a digital-only Uno pin");
    assert.equal(await channel.locator("summary").innerText(), expectedPins[0]);
    await selectSinglePin(channel, "D9 (PWM)");
    for (const kind of ["prbs", "aprbs", "multisine", "chirp", "band_limited_noise", "ternary", "double_pulse", "square", "sine"]) {
      await source.selectOption(kind);
      assert.deepEqual(await pins(), expectedPins);
      assert.equal(await channel.locator("summary").innerText(), "D9 (PWM)");
    }
    await page.fill("[data-sr-ts]", "0.025");
    await page.fill("[data-sr-dur]", "1");
    await page.click("[data-plot-mode=end]");
    await page.click("[data-footer-cta]");
    await page.waitForSelector(".release-standard-plot canvas");
    const data = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts);
    const volts = data["input.dat"].trim().split(/\s+/).map(Number);
    assert.equal(volts.length, 39);
    assert(new Set(volts).size > 10, "a sine on PWM must not collapse to two digital levels");
    for (let k = 0; k < volts.length; k++) {
      const expected = 2.5 + 2 * Math.sin(2 * Math.PI * 3 * k * .025);
      assert(Math.abs(volts[k] - expected) <= 2.5 / 255 + 1e-7);
      assert(Math.abs(volts[k] * 51 - Math.round(volts[k] * 51)) < 1e-5);
    }
    await page.keyboard.press("Escape");
    assert((await source.locator("option").allTextContents()).includes("Data file (.dat)"));
    await source.selectOption("file");
    const file = page.locator("[data-sr-file]");
    const cta = page.locator("[data-footer-cta]");
    assert(await page.locator("[data-sr-dur]").isDisabled());
    assert(await cta.isDisabled());
    await file.setInputFiles({name:"drive.dat", mimeType:"text/plain", buffer:Buffer.from("# Volts\n0\n1.25\n3.75\n5\n")});
    await page.waitForSelector("[data-sr-preview-host] svg[aria-label*=PWM]");
    await cta.click();
    await page.waitForSelector(".release-standard-plot canvas");
    const filed = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts);
    assert.deepEqual(filed["time.dat"].trim().split(/\s+/).map(Number), [.025,.05,.075]);
    assert.deepEqual(filed["input.dat"].trim().split(/\s+/).map(x=>Math.round(Number(x)*51)), [0,64,191]);
    await page.keyboard.press("Escape");
    await file.setInputFiles({name:"native-row.dat", mimeType:"text/plain",
      buffer:Buffer.from("# Calibration: 1 Ω\r0 1.25 3.75 5 # held waveform\r")});
    await page.waitForSelector('[data-sr-file-name]:has-text("native-row.dat")', {timeout:2500});
    assert(await cta.isEnabled(), "The released NumPy reader treats one row as a 1D waveform");
    assert.equal(await page.locator("[data-sr-dur]").inputValue(), "0.1");
    await cta.click();
    await page.waitForSelector(".release-standard-plot canvas");
    const rowArchive = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts);
    for (const name of ["input.dat", "time.dat"]) {
      assert.equal(rowArchive[name], filed[name], "An equivalent native row must apply the same ordered PWM and timestamps");
    }
    await page.keyboard.press("Escape");

    await file.setInputFiles({name:"delayed.dat", mimeType:"text/plain", buffer:Buffer.from("0\r1.25\r3.75\r5\r")});
    await page.waitForFunction(() => window.finishStimulusRead);
    assert(await cta.isDisabled(), "The preceding waveform must not be runnable while a replacement is loading");
    await page.click('[data-plot-mode="off"]');
    assert(await cta.isDisabled());
    await page.evaluate(() => window.finishStimulusRead());
    await page.waitForSelector('[data-sr-file-name]:has-text("delayed.dat")', {timeout:2500});
    assert(await cta.isEnabled(), "Changing plot mode must not discard a valid replacement");
    await file.setInputFiles([]);
    assert.equal(await page.locator("[data-sr-file-name]").textContent(), "delayed.dat");
    assert(await cta.isEnabled(), "Cancelling the picker preserves the selected native waveform");

    for (const bad of ["0\n5.1", "1 2\n3 4", "1\nNaN"]) {
      await file.setInputFiles({name:"bad.dat", mimeType:"text/plain", buffer:Buffer.from(bad)});
      await page.waitForFunction(()=>document.querySelector("[data-footer-cta]").disabled);
      assert.equal(await page.locator("[data-sr-preview-host] svg").count(), 0);
    }
    await source.selectOption("step");
    assert.equal(await page.locator("[data-sr-dur]").inputValue(), "1");
    assert((await pins()).includes("D2"));
    assert.equal(await channel.locator("summary").innerText(), "D9 (PWM)");
    await selectSinglePin(channel, "D2");
    await page.selectOption("[data-family-select]", "nidaq");
    await source.selectOption("sine");
    assert((await pins()).every(pin => /ao\d+$/.test(pin)));
    await source.selectOption("file");
    await file.setInputFiles({name:"ni-native-row.dat", mimeType:"text/plain", buffer:Buffer.from("0 1 4 5")});
    await page.waitForSelector('[data-sr-file-name]:has-text("ni-native-row.dat")', {timeout:2500});
    assert(await cta.isEnabled(), "NI-DAQ accepts the same native single-row waveform");
    await cta.click();
    const inlineExport = page.locator("[data-sr-inline-export]");
    await inlineExport.waitFor({timeout:2500});
    assert.equal(await page.locator(".release-standard-plot").count(), 0, "Plot Off must not open a blank non-step results window");
    const [download] = await Promise.all([page.waitForEvent("download"), inlineExport.click()]);
    assert.match(download.suggestedFilename(), /^open_loop_experiment_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
    const zip = await JSZip.loadAsync(await fs.readFile(await download.path()));
    const samples = (await zip.file("input.dat").async("string")).trim().split(/\s+/).map(Number);
    assert.deepEqual(samples, [0,1,4,5]);
    const receipt = JSON.parse(await zip.file("timing.json").async("string"));
    assert(receipt.complete && receipt.valid && receipt.samples === samples.length);
    await source.selectOption("step");
    assert.equal(await inlineExport.count(), 0, "Selecting a new setup must not offer the previous experiment's download");
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
