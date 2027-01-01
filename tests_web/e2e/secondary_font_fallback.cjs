const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const root = new URL(process.argv[2]);
    const context = await browser.newContext({viewport:{width:1360,height:800}});
    const page = await context.newPage();
    const requests = [];
    page.on("request", request => requests.push(request.url()));
    await page.goto(root.href);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    const cdp = await context.newCDPSession(page);
    await cdp.send("DOM.enable");
    await cdp.send("CSS.enable");
    for (const [operation, control] of [
      ["get","[data-open-filter-dialog]"],
      ["model","[data-open-exc-preview]"],
      ["model","[data-open-model-settings]"],
      ["lqr","[data-lqr-edit-matrices]"],
      ["get",'[data-tool-btn="benchmark"]'],
    ]) {
      await page.click(`[data-nav-op="${operation}"]`);
      await page.click(control);
      await page.evaluate(() => document.fonts.ready);
      const {root:document} = await cdp.send("DOM.getDocument");
      const {nodeId} = await cdp.send("DOM.querySelector", {
        nodeId:document.nodeId, selector:".pydaq-dialog-crumb span",
      });
      const {fonts} = await cdp.send("CSS.getPlatformFontsForNode", {nodeId});
      assert(fonts.some(font => font.familyName === "PYDAQ Workbench Sans" && font.isCustomFont && font.glyphCount>0),
        `${control} must render painted glyphs using the local bundled face without a host Noto Sans installation: ${JSON.stringify(fonts)}`);
      await page.keyboard.press("Escape");
      await page.locator(".pydaq-modal").waitFor({state:"detached"});
    }
    assert(requests.every(url => new URL(url).origin === root.origin && new URL(url).pathname.startsWith(root.pathname)),
      "Secondary typography must not contact an external host.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
