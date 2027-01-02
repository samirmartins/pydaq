const assert = require("node:assert/strict");
const {chromium} = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, args:["--no-sandbox"]});
  try {
    const page = await browser.newPage();
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:90000});
    const slider = page.locator("#virtual-lab").getByRole("slider", {name:"Measurement noise"});
    assert.equal(await slider.count(), 1);
    assert.equal(await slider.inputValue(), "31");
    const readout = page.locator("[data-noise-value]");
    assert.match(await readout.innerText(), /30 dB.*56.32 mV/);
    await slider.fill("1");
    assert.match(await readout.innerText(), /60 dB.*1.78 mV/);
    for (const family of ["arduino", "nidaq"]) {
      await page.selectOption("[data-family-select]", family);
      const sigmaMv = async () => page.evaluate(async () => {
        const {channels} = await window.__PYDAQ_VIRTUAL_LAB__.engineCall("run_get_data", {
          ts:.01, session_duration:12, u_bias:2.5,
        });
        const values = Object.values(channels)[0].slice(-250);
        const mean = values.reduce((a,b)=>a+b,0)/values.length;
        return 1000*Math.sqrt(values.reduce((sum,v)=>sum+(v-mean)**2,0)/values.length);
      });
      await slider.fill("0");
      assert.match(await readout.innerText(), /Off.*0 mV/);
      assert(await sigmaMv() < 1e-6);
      await slider.fill("31");
      const measured = await sigmaMv();
      assert(Math.abs(measured - 56.32) < 12, `${family}: measured σ = ${measured} mV`);
      await slider.fill("61");
      assert.match(await readout.innerText(), /0 dB.*1780.99 mV/);
      assert(await sigmaMv() > 1000);
    }
    await page.selectOption("[data-gd-term]", "RSE");
    assert.match(await readout.innerText(), /1780.99 mV/);
    await page.click('[data-plant-btn="dc_motor"]');
    assert.equal(await slider.inputValue(), "61");
    assert.match(await readout.innerText(), /626.73 mV/);
    await page.selectOption("[data-device-select]", {label:"USB-6211 (Dev2)"});
    assert.match(await readout.innerText(), /1227.94 mV/);
    await page.click("[data-plant-reference]");
    assert.match(await page.innerText("[data-reference-sheet]"), /1227.94 mV/);
  } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exitCode=1;});
