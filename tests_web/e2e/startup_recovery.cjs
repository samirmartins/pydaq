const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const base = process.argv[2];
    const context = await browser.newContext({ viewport: { width: 1360, height: 800 } });
    const page = await context.newPage();
    const errors = [];
    const requests = [];
    page.on("pageerror", error => errors.push(error.message));
    context.on("request", request => requests.push(request.url()));
    let seen = 0;
    let unblock;
    const shellPainted = new Promise(resolve => { unblock = resolve; });
    await context.route("**/pyncbt-*.whl", async route => {
      seen++;
      if (seen === 1) {
        await shellPainted;
        await route.fulfill({ status: 503 });
      } else {
        await route.continue();
      }
    });
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => performance.getEntriesByName("first-contentful-paint").length);
    const firstPaint = await page.evaluate(() =>
      performance.getEntriesByName("first-contentful-paint")[0].startTime);
    const logo = page.getByRole("img", { name: "PYDAQ" });
    const progress = page.getByRole("progressbar", { name: "Loading PYDAQ" });
    assert.equal(await logo.isVisible(), true);
    assert.equal(await progress.isVisible(), true);
    assert.equal(await page.locator("[data-pydaq-shell]").count(), 0);
    assert.equal(await page.locator("[data-footer-cta]").count(), 0);
    unblock();

    await page.waitForSelector('[data-runtime-stage="error"]');
    const error = page.getByRole("alert");
    assert.match(await error.textContent({ timeout: 1500 }), /could not start.*try again/i);
    assert.equal(await progress.isVisible(), false);
    assert.equal(await page.locator("[data-footer-cta]").count(), 0);
    assert.equal(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getLayer()), 0);
    await assert.rejects(page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.selfCheck()), /Restart/);
    const retry = page.getByRole("button", { name: "Try again" });
    assert.equal(await retry.evaluate(el => document.activeElement === el), true);
    await page.keyboard.press("Enter");
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 45000 });
    const ready = await page.evaluate(() => performance.now());
    const firstForm = page.locator('#experiment');
    assert.equal(await firstForm.evaluate(el => document.activeElement === el), true);
    assert.equal(await firstForm.locator('[data-form-pane][data-experiment="get"]').isVisible(), true);
    assert.equal(await page.locator(".vlab-splash").count(), 0);
    assert.equal(await page.getByRole("button", { name: "Start acquisition" }).isEnabled(), true);
    const check = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.selfCheck());
    assert.equal(check.pyncbt_ok, true);
    assert.equal(check.fir_len, 11);
    assert.equal(seen, 2);
    assert(requests.every(url => url.startsWith(base)), "Startup contacted an external host");
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ firstPaint, ready, recoveredPackageRequests: seen }));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
