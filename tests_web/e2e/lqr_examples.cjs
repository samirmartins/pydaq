const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport: {width: 1360, height: 800}});
    const errors = [];
    page.on("pageerror", err => errors.push(err.message));
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]');
    await page.click("[data-nav-op=lqr]");
    await page.click("[data-lqr-mode=simulation]");
    const edit = () => page.click("[data-lqr-edit-matrices]");
    const dialog = page.getByRole("dialog", {name: /LQR Control.*Matrices/});
    const first = page.locator('[data-mat=A][data-r="0"][data-c="0"]');
    const load = async id => {
      await dialog.getByLabel("Example plant").selectOption(id);
      await dialog.getByRole("button", {name: "Load preset"}).click();
      await dialog.locator(`[data-loaded-lqr-example="${id}"]`).waitFor();
      await page.waitForFunction(() => !document.querySelector("[data-lqr-apply-matrices]").disabled);
      assert.match(await dialog.locator("[data-lqr-stability]").innerText(), /^Stable/);
    };
    await edit();
    const original = await first.inputValue();
    assert.equal(await dialog.getByLabel("Example plant").locator("option").count(), 4);
    for (const [id, n] of [["rc_two_stage",2], ["dc_motor",2], ["thermal_rig",1], ["solenoid_hysteresis",3]]) {
      await load(id);
      assert.equal(await dialog.locator("[data-lqr-n]").inputValue(), String(n));
      assert.equal(await dialog.locator("[data-lqr-m]").inputValue(), "1");
      assert.equal(await dialog.locator('[data-mat="C"]').count(), n);
      assert.equal(await dialog.locator('[data-mat="D"]').count(), 1);
    }
    await dialog.getByRole("button", {name:"Cancel"}).click();
    await edit();
    assert.equal(await first.inputValue(), original);
    await load("rc_two_stage");
    const firstPeriod = Number(await first.inputValue());
    await dialog.getByRole("button", {name:"Apply matrices"}).click();
    assert(await page.locator("[data-lqr-ref-yes]").isChecked(), "Load the displayed example reference");
    await page.click("[data-lqr-edit-ref]");
    assert.equal(Number(await page.inputValue('[data-ueq="0"]')), 2.5);
    await page.getByRole("button", {name: "Cancel", exact:true}).click();
    await page.fill("[data-lqr-ts]", ".025");
    assert(await page.locator("[data-footer-cta]").isDisabled(), "Do not reuse a discrete preset at another Ts");
    await edit(); await load("rc_two_stage");
    assert(Math.abs(Number(await first.inputValue())**2 - firstPeriod)<1e-10);
    await dialog.getByRole("button", {name:"Apply matrices"}).click();
    await page.fill("[data-lqr-dur]",".2");
    await page.click("[data-lqr-playback] summary");
    await page.click('[data-plot-mode="end"]');
    await page.click("[data-footer-cta]");
    await page.locator("[data-lqr-results] canvas").last().waitFor();
    await page.keyboard.press("Escape");
    await page.click("[data-lqr-mode=hardware]");
    await edit(); await load("dc_motor");
    await dialog.getByRole("button", {name:"Apply matrices"}).click();
    assert(await page.locator("[data-footer-cta]").isDisabled(), "A motor preset must not silently drive the RC rig");
    await page.click('[data-plant-btn="dc_motor"]');
    await edit(); await load("dc_motor");  // Re-discretize at the motor's sampling period.
    await dialog.getByRole("button", {name:"Apply matrices"}).click();
    assert(await page.locator("[data-footer-cta]").isEnabled());
    const chooseFeedback=async(wanted,previous)=>{
      await page.locator("[data-lqr-in] summary").press("Enter");
      await page.locator(`[data-lqr-in] input[value="${wanted}"]`).check();
      await page.locator(`[data-lqr-in] input[value="${previous}"]`).uncheck();
      await page.keyboard.press("Escape");
    };
    await chooseFeedback("A1","A0");
    assert(await page.locator("[data-footer-cta]").isDisabled(), "Use the sensor modeled by C");
    await chooseFeedback("A0","A1");
    await edit();
    await first.fill(".98");
    assert.equal(await dialog.locator("[data-loaded-lqr-example]").count(), 0, "Editing dynamics makes this a custom model");
    await dialog.getByRole("button", {name:"Cancel"}).click();
    await edit();
    assert.equal(await dialog.locator('[data-loaded-lqr-example="dc_motor"]').count(),1, "Cancel preserves the applied preset");
    await dialog.getByRole("button", {name:"Cancel"}).click();
    await page.click("[data-footer-cta]");
    await page.locator("[data-lqr-results] canvas").last().waitFor();
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode=1; });
