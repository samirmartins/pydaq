const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({locale:process.argv[3] ?? "pt-BR", viewport:{width:1360,height:800}});
    await page.addInitScript(() => {
      const draw = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(label, ...args) {
        (this.canvas.text ??= new Set()).add(String(label));
        return draw.call(this, label, ...args);
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:75000});
    const period = page.locator("[data-gd-ts]");
    await period.fill("0.025");
    // A number input can report a dot in the DOM while painting a comma in Chromium.
    const rendered = async field => {
      // Compare only glyphs, independent of focus, steppers and changing workbench geometry.
      const probe = await field.evaluateHandle(el => {
        const copy = el.cloneNode();
        copy.removeAttribute("id");
        copy.value = el.value;
        copy.style.cssText = "position:fixed;top:0;left:0;z-index:99999;width:220px;height:32px;" +
          "background:white;color:black;border:none;font:22px monospace;appearance:textfield";
        document.body.append(copy);
        return copy;
      });
      const before = await probe.screenshot();
      await probe.evaluate(input => { input.type = "text"; });
      const text = await probe.screenshot();
      await probe.evaluate(input => input.remove());
      assert(before.equals(text), "Expected a decimal point in " + field);
    };
    await rendered(period);
    await period.press("ArrowUp");
    assert.equal(await period.inputValue(), "0.026");
    await period.fill("0.0005");
    await period.press("ArrowUp");
    assert.equal(await period.inputValue(), "0.0015");
    await period.press("ArrowDown");
    assert.equal(await period.inputValue(), "0.0005");
    await page.waitForFunction(() => document.querySelector("[data-gd-ts]").checkValidity());
    await period.fill("0,025");
    assert.equal(await period.inputValue(), "0.025");
    await period.fill("0.0001");
    assert.equal(await period.evaluate(el=>el.checkValidity()), false);
    const start=page.locator("[data-footer-cta]");
    assert(await start.isDisabled(),"A rejected sample period must not start a different, silently clamped experiment");
    await period.clear();
    assert.equal(await period.inputValue(),"");
    assert(await start.isDisabled(),"An empty draft does not start with a hidden default");
    await period.pressSequentially("0.025");
    assert.equal(await period.evaluate(el=>el.checkValidity()), true);
    assert(await start.isEnabled());
    const duration=page.locator("[data-gd-dur]");
    await duration.fill("-0.2");
    assert(await start.isDisabled(),"A rejected duration must not be replaced silently");
    await page.fill("[data-gd-dur]","0.2");
    await page.click('[data-plot-mode="off"]');
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-gd-inline-zip]");
    const files = await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts);
    assert.equal(JSON.parse(files["timing.json"]).ts_s, .025);
    assert.equal(files["time.dat"].trim().split("\n")[1], "0.025");
    await page.click('[data-nav-op="send"]');
    await page.fill("[data-sd-ts]", "0.005");
    await page.selectOption("[data-sd-preset]", "sine");
    await page.fill("[data-sd-duration]", "0.6");
    await page.click(".signal-thumbnail summary");
    const chart = page.locator(".signal-thumbnail canvas");
    await chart.waitFor();
    const labels = await chart.evaluate(c=>[...c.text]);
    assert(!labels.some(t=>/\d,\d/.test(t)),JSON.stringify(labels));
    assert(labels.some(t=>/\d\.\d/.test(t)),JSON.stringify(labels));
    for (const [op,key] of Object.entries({send:"sd",step:"sr",model:"gm",pid:"pid",lqr:"lqr",ddc:"ddc"})) {
      await page.click('[data-nav-op="'+op+'"]');
      const field = page.locator("[data-"+key+"-ts]");
      await field.fill("0.025");
      assert.equal(await field.inputValue(), "0.025");
      await rendered(field);
      if (op === "step") {
        const duration = page.locator("[data-sr-dur]");
        await duration.clear();
        await duration.pressSequentially("1.25");
        assert.equal(await duration.inputValue(), "1.25");
      }
    }
    await page.click('[data-nav-op="lqr"]');
    await page.click("[data-lqr-edit-matrices]");
    const cell=page.locator("[data-mat=A]").first();
    await cell.fill("-1.25e-3");
    assert.equal(await cell.inputValue(),"-1.25e-3");
    await rendered(cell);
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
