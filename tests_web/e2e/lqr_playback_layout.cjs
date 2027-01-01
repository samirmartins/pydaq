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
    const expected = {
      arduino: [[454,603,84,36],[546,603,90,36],[644,603,44,36]],
      nidaq: [[454,647,84,36],[554,647,90,36],[652,647,44,36]],
    };
    for (const [board, geometry] of Object.entries(expected)) {
      await page.selectOption("[data-family-select]", board);
      await page.click('[data-nav-op="lqr"]');
      const groups = page.getByRole("group", {name:"Plot data", exact:true});
      const buttons = groups.locator("button");
      const actual = await buttons.evaluateAll(elements => {
        const shell = document.querySelector(".pydaq-shell").getBoundingClientRect();
        return elements.map(element => {
          const {x,y,width,height} = element.getBoundingClientRect();
          return [x-shell.x,y-shell.y,width,height].map(Math.round);
        });
      });
      assert.deepEqual(actual,geometry,board+" plot button bounds from the released Hardware client");
      for (const choice of ["At the end", "Off", "Real time"]) {
        const button = groups.getByRole("button", {name:choice, exact:true});
        await button.focus();
        await button.press("Space");
        assert.equal(await button.getAttribute("aria-pressed"),"true");
        assert.equal(await groups.locator('button[aria-pressed="true"]').count(),1);
      }
      await page.click('[data-lqr-mode="simulation"]');
      assert.equal(await groups.count(),0,"Simulation has no native playback row.");
      const extension = page.locator("[data-lqr-playback]");
      await extension.locator("summary").click();
      assert.equal(await groups.getByRole("button",{name:"Real time",exact:true}).isVisible(),true);
      await page.click('[data-lqr-mode="hardware"]');
      assert.equal(await groups.count(),1);
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
