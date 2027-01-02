const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    for (const board of ["arduino", "nidaq"]) {
      await page.selectOption("[data-family-select]", board);
      const logo = page.getByRole("link", {name:"PYDAQ website", exact:true});
      const image = logo.locator("img");
      await image.evaluate(element => element.decode());
      assert.deepEqual(await logo.boundingBox(), {x:14,y:16,width:214,height:70});
      const actual = await image.evaluate(element => {
        const {x, y, width} = element.getBoundingClientRect();
        return {x,y,width,naturalWidth:element.naturalWidth,naturalHeight:element.naturalHeight};
      });
      assert.deepEqual(actual, {x:27,y:34,width:142,naturalWidth:2400,naturalHeight:548},
        "Use the released workstation artwork and placement, distinct from the startup logo.");
      assert.equal(await logo.getAttribute("href"), "https://pydaq.org/");
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
