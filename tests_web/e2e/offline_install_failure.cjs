const assert = require("node:assert/strict");
const { copyFile } = require("node:fs/promises");
const { chromium } = require("playwright");

(async () => {
  const [url, cleanPlant, stagedPlant] = process.argv.slice(2);
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.addInitScript(() => {
      const container = navigator.serviceWorker;
      const register = container.register.bind(container);
      container.register = (...args) => {
        const pending = register(...args);
        window.installationResult = pending.then(registration => new Promise(resolve => {
          const worker = registration.installing ?? registration.waiting ?? registration.active;
          if (!worker) return resolve("missing");
          const check = () => {
            if (["activated", "redundant"].includes(worker.state)) resolve(worker.state);
          };
          worker.addEventListener("statechange", check);
          check();
        }), () => "rejected");
        return pending;
      };
    });
    await page.goto(url);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    const failedState = await page.evaluate(() => window.installationResult);
    assert.equal(failedState, "redundant", "Content inconsistent with the build manifest must never activate.");
    assert.equal(await page.evaluate(() => navigator.serviceWorker.controller), null);
    assert.equal(await page.evaluate(async () => (await caches.keys()).filter(key => key.startsWith("pydaq-build:")).length), 0);
    assert.equal(await page.evaluate(async () => (await window.__PYDAQ_VIRTUAL_LAB__.selfCheck()).control_ok), true);

    await copyFile(cleanPlant, stagedPlant);
    await page.reload();
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    await page.waitForFunction(() => navigator.serviceWorker.controller, undefined, {timeout: 15000});
    const sibling = new URL("../sibling/", url).href;
    const other = await context.newPage();
    const unaffected = await other.goto(sibling);
    assert.equal(unaffected.fromServiceWorker(), false);
    assert.match(await other.locator("body").innerText(), /Independent page/);
    assert.equal(await other.evaluate(() => navigator.serviceWorker.controller), null);
    await context.setOffline(true);
    await assert.rejects(other.goto(sibling + "?not-cached"), /ERR_INTERNET_DISCONNECTED/);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
