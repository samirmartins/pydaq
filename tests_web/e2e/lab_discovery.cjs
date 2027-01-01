const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, args: ["--no-sandbox", "--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport: {width: 1360, height: 800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    const ops = await page.locator("[data-nav-op]").evaluateAll(items => items.map(item => [item.dataset.navOp, item.innerText]));
    const discover = page.getByRole("link", {name: "Experiments & Plant Reference", exact: true});
    for (const [id, title] of ops) {
      await page.click(`[data-nav-op="${id}"]`);
      assert(await discover.isVisible(), `Missing lab entry in ${title}`);
      assert((await discover.boundingBox()).y < 800, "Link must be visible without scrolling");
      await discover.click();
      const lab = page.getByRole("region", {name: "Virtual Lab Bench", exact: true});
      assert(await lab.getByRole("heading", {name: "Plant Reference", exact: true}).isVisible());
      const choices = lab.getByRole("navigation", {name: "Experiments"});
      assert.equal(await choices.getByRole("link").count(), ops.length);
      await choices.getByRole("link", {name: title, exact: true}).click();
      assert.equal(await page.innerText(".pydaq-header-title"), title);
      assert.equal(await page.locator("[data-pydaq-shell]").evaluate(e => Math.round(e.getBoundingClientRect().top)), 0);
    }
    await page.setViewportSize({width: 720, height: 640});
    await discover.focus();
    await page.keyboard.press("Enter");
    const reference = page.getByRole("region", {name: "Plant Reference", exact: true});
    await reference.getByRole("button", {name: /Plant Reference/}).click();
    assert(await page.locator("[data-reference-sheet]").isVisible());
    await page.keyboard.press("Escape");
    assert(await reference.getByRole("button").evaluate(b => b === document.activeElement));
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
