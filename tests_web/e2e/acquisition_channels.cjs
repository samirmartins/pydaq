const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage();
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:60000});
    const menu = page.locator("[data-gd-channels]");
    const summary = menu.locator("summary");
    const boxes = menu.getByRole("checkbox", {includeHidden:true});
    const box = pin => menu.getByRole("checkbox", {name:pin, exact:true});
    const toggle = async (pin, checked=true) => { await box(pin).setChecked(checked); };
    const run = page.locator("[data-footer-cta]");
    assert.equal(await boxes.count(), 6, "Uno has six individually selectable pins");
    await summary.click();
    await toggle("A3"); await toggle("A5");
    assert.equal(await summary.innerText(), "A0, A3, A5");
    await summary.click();
    await page.fill("[data-gd-ts]", "0.05"); await page.fill("[data-gd-dur]", "0.3");
    await page.click('[data-plot-mode="end"]');
    await run.click();
    await page.waitForSelector("[data-gd-plot] canvas");
    await page.getByText("Session complete",{exact:true}).first().waitFor();
    await page.getByRole("button",{name:"More plot options"}).click();
    const [file]=await Promise.all([page.waitForEvent("download"),page.getByRole("button",{name:"Export ZIP",exact:true}).click()]);
    await file.saveAs(process.argv[3]);
    const labels = await page.locator("[data-gd-plot] .legend-toggle").allTextContents();
    assert.deepEqual(labels, ["Original Data - (A0)","Original Data - (A3)","Original Data - (A5)"]);
    await page.keyboard.press("Escape"); await page.keyboard.press("Escape");

    await page.check("[data-extra-arduinos]");
    await page.selectOption("[data-device-select]", {label:"Arduino Mega 2560 (COM3)"});
    await summary.click();
    assert.equal(await boxes.count(), 16);
    await page.keyboard.press("End");
    assert.equal(await page.evaluate(() => document.activeElement.value), "A15");
    assert(await menu.locator('[role="group"]').evaluate(group => group.scrollTop > 0),
      "Selecting the last channel scrolls inside the channel list");
    await page.keyboard.press("Space");
    assert.match(await summary.innerText(), /A15$/);
    await page.keyboard.press("Home");
    assert.equal(await page.evaluate(() => document.activeElement.value), "A0");
    await page.keyboard.press("Escape");
    assert.equal(await menu.getAttribute("open"), null);
    assert(await summary.evaluate(el => el === document.activeElement));
    await summary.click();
    for (const pin of ["A0","A1","A2","A3","A4","A5","A15"]) await toggle(pin);
    assert(await run.isDisabled(), "At most six inputs per Arduino acquisition");
    await toggle("A15", false); assert(await run.isEnabled());
    await summary.click();

    await page.click('[data-nav-op="send"]');
    const generation = page.locator("[data-sd-picker]");
    await generation.locator("summary").press("ArrowDown");
    await page.keyboard.press("End");
    assert.equal(await page.evaluate(() => document.activeElement.value), "D53");
    for (let i=0; i<7; i++) await page.keyboard.press("ArrowUp");
    assert.equal(await page.evaluate(() => document.activeElement.value), "D46 (PWM)");
    await page.keyboard.press("Space");
    assert.match(await generation.locator("summary").innerText(), /D46 \(PWM\)$/);
    assert(await generation.locator('[role="group"]').evaluate(group => group.scrollTop > 0));
    await page.getByRole("heading", {name: "Signal routing", exact: true}).click();
    assert.equal(await generation.getAttribute("open"), null);

    await page.click('[data-nav-op="step"]');
    await page.selectOption("[data-sr-stimulus]", "sine");
    const openLoop = page.locator("[data-sr-out]");
    await openLoop.locator("summary").press("ArrowUp");
    assert.equal(await page.evaluate(() => document.activeElement.value), "D46 (PWM)");
    await page.keyboard.press("Space");
    assert.match(await openLoop.locator("summary").innerText(), /D46 \(PWM\)$/);
    await page.keyboard.press("Escape");
    assert.equal(await openLoop.getAttribute("open"), null);

    await page.click('[data-nav-op="get"]');
    await page.selectOption("[data-family-select]", "nidaq");
    assert.equal(await summary.innerText(),"Dev1/ai0");
    assert.equal(await boxes.count(),4);
    await page.selectOption("[data-gd-term]","RSE"); await summary.click();
    assert.equal(await boxes.count(),8);
    await toggle("Dev1/ai7"); await toggle("Dev1/ai0",false); await summary.click();
    await page.selectOption("[data-gd-term]","Diff");
    assert(await run.isDisabled(), "Do not silently substitute an incompatible selected input");
    await summary.click(); await toggle("Dev1/ai2"); await summary.click();
    assert(await run.isEnabled());
    await page.selectOption("[data-gd-term]","NRSE");
    assert.equal(await boxes.count(),0); assert(await run.isDisabled());
    await page.selectOption("[data-device-select]", {label:"USB-6211 (Dev2)"});
    assert.equal(await boxes.count(),16);
    await page.selectOption("[data-gd-term]","Diff"); assert.equal(await boxes.count(),8);
  } finally { await browser.close(); }
})().catch(err=>{ console.error(err); process.exitCode = 1; });
