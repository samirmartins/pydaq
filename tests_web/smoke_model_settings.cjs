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
  await page.waitForSelector("[data-open-model-settings]", { timeout: 10000 });
  await page.click("[data-open-model-settings]");
  await page.waitForSelector("[data-model-settings-modal]", { timeout: 10000 });
  await page.waitForFunction(
    () => /estimators available/.test(document.querySelector("[data-ms-catalog-status]")?.textContent || ""),
    null,
    { timeout: 90000 },
  );
  const status = await page.locator("[data-ms-catalog-status]").textContent();
  if (!/estimators available/.test(status || "")) throw new Error("catalog not loaded: " + status);
  await page.check("[data-ms-show-adv]");
  await page.selectOption("[data-ms-method]", "er");
  await page.waitForSelector('[data-ms-method-param="n_perm"]', { timeout: 5000 });
  await page.selectOption("[data-ms-method]", "merr");
  await page.waitForSelector("[data-ms-merr-curve]", { timeout: 5000 });
  const applyDisabled = await page.locator("[data-ms-apply]").isDisabled();
  if (!applyDisabled) throw new Error("Apply should be disabled for MERR without static curve");
  await page.setInputFiles("[data-ms-merr-file]", {name:"static_curve.dat", mimeType:"text/plain", buffer:Buffer.from("0 0\n1 1\n")});
  await page.waitForTimeout(300);
  const applyEnabled = await page.locator("[data-ms-apply]").isEnabled();
  if (!applyEnabled) throw new Error("Apply should be enabled once MERR curve is set");
  if (errors.length) throw new Error("page errors: " + errors.join(" | "));
  console.log("SMOKE PASS: model settings catalog, method params, MERR gating");
  await browser.close();
})().catch((err) => {
  console.error("SMOKE FAIL:", err.message);
  process.exit(1);
});
