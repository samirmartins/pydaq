const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const base = new URL(process.argv[2]);
    for (const fallback of [false, true]) {
      const context = await browser.newContext({ viewport: { width: 1360, height: 800 } });
      const page = await context.newPage();
      const loaded = [];
      page.on("response", response => {
        if (response.url().includes("PyDAQWorkbenchSans")) loaded.push(response.url());
      });
      if (fallback) await page.route("**/fonts/PyDAQWorkbenchSans-*.woff2", route => route.abort());
      try {
        await page.goto(base.href);
        await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 90000 });
        await page.evaluate(() => document.fonts.ready);
        const cdp = await context.newCDPSession(page);
        await cdp.send("DOM.enable");
        await cdp.send("CSS.enable");
        const { root } = await cdp.send("DOM.getDocument");
        for (const selector of ["[data-pydaq-shell] h2", "[data-form-pane] label"]) {
          const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector });
          const { fonts } = await cdp.send("CSS.getPlatformFontsForNode", { nodeId });
          assert(fonts.some(font => font.glyphCount > 0 && font.isCustomFont === !fallback),
            `${selector} must paint with the bundled release face, or locally when the asset is blocked: ${JSON.stringify(fonts)}`);
        }
        if (!fallback) {
          assert.equal(loaded.length, 2, "Both native workbench text weights are available");
          assert(loaded.every(url => new URL(url).origin === base.origin && new URL(url).pathname.startsWith(base.pathname)),
            "Native workbench typography must not use a CDN or leave the deployment subpath");
        }
        await page.getByRole("button", {name: "Open-Loop Experiment", exact: true}).click();
        await page.getByRole("heading", {name: "Open-Loop Experiment", exact: true}).waitFor();
        assert.equal(await page.locator("[data-pydaq-shell]").evaluate(shell => shell.scrollWidth), 1360);
      } finally {
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
