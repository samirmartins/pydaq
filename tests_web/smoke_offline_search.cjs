const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const page = await browser.newPage({ viewport: { width: 1360, height: 800 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(process.argv[2], { waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-runtime-layer="1"], [data-runtime-layer="2"]', { timeout: 90000 });
  await page.click('[data-nav-op="model"]');
  await page.click("[data-open-exc-preview]");
  await page.uncheck("[data-prbs-auto]");
  await page.click("[data-prbs-apply]");
  await page.waitForSelector("[data-footer-cta]", { timeout: 10000 });
  await page.click("[data-footer-cta]");
  await page.waitForSelector("[data-gm-results]", { timeout: 180000 });
  await page.click("[data-open-offline]");
  await page.waitForSelector("[data-offline-modal]", { timeout: 10000 });
  await page.waitForFunction(() => /candidates scheduled/.test(document.querySelector("[data-offline-preview]")?.textContent || ""), null, { timeout: 10000 });
  await page.fill("[data-offline-val]", "50");
  await page.waitForTimeout(200);
  if (!(await page.locator("[data-offline-start]").isDisabled())) throw new Error("Start should be disabled when reserved portion <= 0");
  await page.fill("[data-offline-val]", "20");
  await page.fill("[data-offline-budget]", "1");
  await page.waitForFunction(() => !document.querySelector("[data-offline-start]")?.disabled);
  await page.evaluate(() => {
    document.querySelector("[data-offline-start]").click();
    document.querySelector("[data-offline-cancel]").click();
  });
  await page.waitForFunction(() => document.querySelector("[data-offline-status]").textContent.includes("cancelled"));
  await page.waitForFunction(() => window.__PYDAQ_VIRTUAL_LAB__.getLayer() >= 1);
  await page.click("[data-offline-start]");
  await page.waitForSelector("[data-offline-table] tbody tr", { timeout: 120000 });
  if (await page.locator("[data-offline-inspect]").isDisabled()) throw new Error("View best model should be enabled after search");
  if (errors.length) throw new Error("page errors: " + errors.join(" | "));
  console.log("SMOKE PASS: offline search preview, gating and ranking");
  await browser.close();
})().catch((err) => {
  console.error("SMOKE FAIL:", err.message);
  process.exit(1);
});
