const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const base = new URL(process.argv[2]);
  try {
    const context = await browser.newContext({ viewport: {width: 1360, height: 800} });
    const external = [];
    await context.route("**/*", route => {
      const request = new URL(route.request().url());
      if (request.origin === base.origin) return route.continue();
      external.push(request.href);
      return route.abort();
    });
    const page = await context.newPage();
    await page.addInitScript(() => {
      let allowInstall;
      const gate = new Promise(resolve => { allowInstall = resolve; });
      const container = navigator.serviceWorker;
      const register = container.register.bind(container);
      container.register = (...args) => gate.then(() => register(...args));
      window.allowOfflineInstall = allowInstall;
    });
    await page.goto(base.href, {waitUntil: "domcontentloaded"});
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    const online = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.selfCheck());
    assert.equal(online.pyncbt_ok, true);
    // Simulate an incomplete or stale resource left by the old runtime cache.
    const corruptedWheel = await page.evaluate(async () => {
      const name = (await caches.keys()).find(key => key.startsWith("pydaq-runtime:"));
      const cache = await caches.open(name);
      const scipy = (await cache.keys()).find(request => /scipy-.*\.whl$/.test(request.url));
      if (!scipy) throw new Error("The warm runtime did not cache its SciPy wheel");
      await cache.put(scipy, new Response("an incomplete older wheel"));
      window.allowOfflineInstall();
      return scipy.url;
    });

    // A working engine does not imply that the installation has finished.
    await page.waitForFunction(() => navigator.serviceWorker?.controller, undefined, {timeout: 15000})
      .catch(error => { throw new Error("A warm scientific session never prepared a controlled offline page", {cause: error}); });
    // Close the original tab to prove that a new runtime, not an existing worker, is sufficient.
    await page.close();
    await context.setOffline(true);
    const offline = await context.newPage();
    const errors = [];
    offline.on("pageerror", error => errors.push(String(error)));
    const response = await offline.goto(new URL("?offline-cold-tab", base).href, {waitUntil: "domcontentloaded"});
    assert(response.ok() && response.fromServiceWorker());
    assert((await offline.evaluate(async url => (await (await fetch(url)).arrayBuffer()).byteLength, corruptedWheel)) > 1_000_000,
      "The installation must not publish a stale or truncated cached wheel.");
    await offline.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    await offline.locator(".pydaq-rail-logo img").evaluate(image => image.decode());
    const check = await offline.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.selfCheck());
    for (const property of ["numpy_version", "scipy_version", "sysidentpy_version", "pyncbt_ok", "control_ok", "fir_len"]) {
      assert.equal(check[property], online[property], property);
    }
    assert(check.fit_err_count > 0);
    assert.equal(await offline.locator("#experiment").evaluate(field => field === document.activeElement), true);
    await offline.click("[data-footer-cta]");
    await offline.waitForFunction(() => /complete/i.test(document.querySelector("[data-gd-stream-msg]")?.textContent ?? ""));
    assert.equal(await offline.evaluate(() => navigator.onLine), false);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);

    // An unvisited origin has no installation: do not report a fresh offline startup as ready.
    const fresh = await browser.newContext({offline: true});
    const freshPage = await fresh.newPage();
    await assert.rejects(freshPage.goto(base.href), /ERR_INTERNET_DISCONNECTED/);
    assert.equal(await freshPage.locator('[data-runtime-layer="2"]').count(), 0);
    await fresh.close();
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
