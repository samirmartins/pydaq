const fs = require("node:fs");
const { chromium } = require("playwright");

const [baseUrl, outPath] = process.argv.slice(2);
if (!baseUrl || !outPath) {
  console.error("Usage: node phase0_runtime.cjs <baseUrl> <outPath>");
  process.exit(2);
}

const consoleErrors = [];
const pageErrors = [];

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });

  try {
    // Keep the direct runtime-cache fallback covered independently of the offline installation.
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 }, serviceWorkers: "block" });
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => {
      pageErrors.push(String(err));
    });

    const assert = require("node:assert/strict");
    const requests = [];
    page.on("request", req => requests.push(req.url()));
    const t0 = Date.now();
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".vlab-splash progress", {timeout:2000});
    const splashMs = Date.now() - t0;
    assert.equal(await page.locator("[data-footer-cta]").count(), 0);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:75000});
    const readyMs = Date.now() - t0;
    assert.equal(await page.locator(".vlab-splash").count(), 0);
    assert(await page.isEnabled("[data-footer-cta]"));
    for (const name of ["numpy-", "scipy-", "sysidentpy-", "control-", "pyncbt-"]) {
      assert(requests.some(url => url.includes(name)), "Missing startup package " + name);
    }
    const selfCheck = await page.evaluate(async () => {
      return await window.__PYDAQ_VIRTUAL_LAB__.selfCheck();
    });

    assert(requests.every(url => url.startsWith(baseUrl)), "External requests detected");

    const warmRequests = [];
    page.on("request", req => warmRequests.push(req.url()));
    const warmStart = Date.now();
    await page.goto(baseUrl + "?warm", {waitUntil:"domcontentloaded"});
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    const warmMs = Date.now() - warmStart;
    await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.selfCheck());
    assert.deepEqual(warmRequests.filter(u => /\.(wasm|whl)$/.test(u)), []);

    const cold = await browser.newPage();
    cold.on("pageerror", err => pageErrors.push(String(err)));
    let resume;
    const gate = new Promise(resolve => { resume = resolve; });
    await cold.route("**/runtime-config.json", async route => { await gate; await route.continue(); });
    let finish;
    const lastWheel = new Promise(resolve => { finish = resolve; });
    await cold.route("**/pyncbt-*.whl", async route => { await lastWheel; await route.continue(); });
    await cold.goto(baseUrl + "?boot", {waitUntil:"domcontentloaded"});
    await cold.waitForSelector(".vlab-splash progress");
    assert.equal(await cold.locator("[data-pydaq-shell]").count(), 0);
    await cold.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.engineCall("pid_live_start", {ts:.05}));
    await cold.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.engineCall("pid_live_step", {steps:30}));
    const obsolete = "pydaq-runtime:" + baseUrl + ":previous-digest";
    await cold.evaluate(async key => {
      await caches.open(key);
      await caches.open("unrelated");
    }, obsolete);
    resume();
    await cold.waitForSelector('[data-runtime-stage="pyncbt"]', {timeout:45000});
    assert(await cold.locator("progress").evaluate(el => el.value > 0 && el.value < el.max));
    assert.equal(await cold.locator("[data-bench-bar]").count(), 0);
    finish();
    await cold.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    const keys = await cold.evaluate(() => caches.keys());
    assert(!keys.includes(obsolete));
    assert(keys.includes("unrelated"));
    assert(keys.some(key => key.startsWith("pydaq-runtime:" + baseUrl + ":")));
    const continued = await cold.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.engineCall("pid_live_step", {steps:1}));
    assert.equal(continued.cycles, 31);
    let fps;
    for (const [op, selector] of [["get","data-gd-plot"],["send","data-sd-result"],["step","data-sr-stream-msg"],["pid","data-pid-results"]]) {
      await cold.click(`[data-nav-op="${op}"]`);
      if (op === "get") await cold.fill("[data-gd-ts]", "0.005");
      if (op === "send") await cold.setInputFiles("[data-sd-file]", {
        name:"digital.dat", mimeType:"text/plain", buffer:Buffer.from("0\n5\n0\n5\n")
      });
      await cold.click("[data-footer-cta]");
      await cold.waitForSelector(`[${selector}]`, {timeout:2000});
      assert.equal(await cold.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getLayer()), 2);
      if (op === "get") {
        await cold.evaluate(() => {
          const ctx = document.querySelector("[data-gd-plot] canvas").getContext("2d");
          const clear = ctx.clearRect;
          window.drawTimes = [];
          ctx.clearRect = function (...args) {
            window.drawTimes.push(performance.now());
            return clear.apply(this, args);
          };
        });
        await cold.waitForFunction(() => document.querySelector("[data-gd-stream-msg]").textContent.includes("complete"));
        const times = await cold.evaluate(() => window.drawTimes);
        assert(times.length > 1);
        fps = 1000 * (times.length - 1) / (times.at(-1) - times[0]);
        assert(Number(await cold.locator("[data-bench-state]").first().textContent()) > 1);
      }
      if (op === "pid") {
        await cold.click("[data-pid-live-apply]");
        await cold.waitForFunction(() => document.querySelector("[data-pid-live-msg]").textContent.includes("Applied"));
        // PID now advances at the configured sample rate, including the initial chunk.
        await cold.waitForFunction(() => Number(document.querySelector("[data-pid-results]").dataset.cycles) >= 30);
        const cycles = await cold.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.engineCall("pid_live_step", {steps: 1}));
        assert(cycles.cycles > 30);
        const files = await cold.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.engineCall("pid_export"));
        assert(files["time.dat"].trim().split("\n").length >= cycles.cycles);
      }
      await cold.keyboard.press("Escape");
    }
    await cold.click("[data-reset-plant]");
    assert.equal(await cold.locator("[data-bench-state]").first().textContent(), "0");
    await cold.close();
    const recovery = await browser.newPage({serviceWorkers:"block"});
    await recovery.route("**/runtime-config.json", route => route.abort(), {times:1});
    let blocked = false;
    await recovery.route("**/assets/pyodide_worker.js*", async route => {
      const response = await route.fetch();
      const body = 'Object.defineProperty(self, "caches", {value: undefined});\n' + await response.text();
      blocked = true;
      await route.fulfill({response, body});
    });
    await recovery.goto(baseUrl);
    await recovery.waitForSelector('[data-runtime-stage="error"]', {timeout:10000});
    assert.equal(await recovery.locator("[data-pydaq-shell]").count(), 0);
    await recovery.click("[data-runtime-retry]");
    await recovery.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    assert(blocked);
    assert.deepEqual(await recovery.evaluate(() => caches.keys()), []);
    await recovery.close();
    fs.writeFileSync(
      outPath,
      JSON.stringify({ consoleErrors, pageErrors, splashMs, readyMs, warmMs, fps, selfCheck }, null, 2),
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
