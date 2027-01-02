const assert = require("node:assert/strict");
const {chromium} = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, args:["--no-sandbox"]});
  try {
    const page = await browser.newPage();
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:90000});
    const bench = page.locator("#virtual-lab");
    const actuator = bench.getByLabel("Actuator input");
    const primary = bench.getByLabel("Primary sensor");
    const secondary = bench.getByLabel("Secondary sensor");
    assert.equal(await bench.locator("[data-wiring] select").count(), 3);
    await page.fill("#bench-noise", "0");
    for (const [family, out, other, ai] of [
      ["arduino", "D3", "D9", "A"], ["nidaq", "Dev1/ao0", "Dev1/ao1", "Dev1/ai"],
    ]) {
      await page.selectOption("[data-family-select]", family);
      assert.equal(await actuator.inputValue(), out);
      assert.equal(await primary.inputValue(), ai+"1");
      assert.equal(await secondary.inputValue(), ai+"0");
      for (const plant of ["dc_motor", "thermal_rig", "solenoid_hysteresis"]) {
        await page.click(`[data-plant-btn="${plant}"]`);
        assert.equal(await primary.inputValue(), ai+"0");
        assert.equal(await secondary.inputValue(), ai+"1");
      }
      await page.click('[data-plant-btn="rc_two_stage"]');
      assert.equal(await primary.inputValue(), ai+"1");
      await primary.selectOption(ai+"0");
      assert.equal(await primary.inputValue(), ai+"0");
      assert.equal(await secondary.inputValue(), ai+"1");
      const response = input => page.evaluate(async ({input,other}) => {
        const data = await window.__PYDAQ_VIRTUAL_LAB__.engineCall("run_send_data", {
          output_channel:other, input_channel:input, waveform:Array(60).fill(5), ts:.05,
        });
        return [data.applied.at(-1), data.measured.at(-1)];
      }, {input,other});
      const [sent, idle] = await response(ai+"0");
      assert.equal(sent,5);
      assert(Math.abs(idle)<.01);
      await actuator.selectOption(other);
      await primary.selectOption(ai+"1");
      assert.equal(await secondary.inputValue(), ai+"0");
      await secondary.selectOption(ai+"3");
      assert((await response(ai+"1"))[1]>4);
      assert((await response(ai+"3"))[1]>4);
      assert((await response(ai+"0"))[1]<.25);
      await page.click('[data-plant-btn="dc_motor"]');
      assert.equal(await actuator.inputValue(), other);
      await page.click('[data-plant-btn="rc_two_stage"]');
    }
    await page.selectOption("[data-family-select]", "arduino");
    assert.equal(await actuator.inputValue(),"D9");
    assert.equal(await secondary.inputValue(),"A3");
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
