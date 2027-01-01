const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const fir = {
  kind: [291, 108, 225, 22], design: [371, 294, 145, 21],
  order: [374, 339, 142, 26], mode: [371, 389, 145, 21],
};
const iir = {
  kind: [292, 106, 231, 22], order: [363, 285, 160, 21], design: [363, 338, 160, 21],
  rp: [363, 385, 160, 21], rs: [363, 432, 160, 21], mode: [363, 479, 160, 21],
};
const layouts = [
  ["fir", "lowpass", {...fir, cut1: [408, 434, 108, 21]}],
  ["fir", "bandpass", {...fir, cut1: [372, 460, 60, 21], cut2: [456, 460, 60, 21]}],
  ["iir", "lowpass", {...iir, cut1: [363, 526, 160, 21]}],
  ["iir", "bandpass", {...iir, cut1: [379, 526, 60, 21], cut2: [463, 526, 60, 21]}],
];

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 } });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 45000 });
    for (const family of ["arduino", "nidaq"]) {
      await page.selectOption("[data-family-select]", family);
      for (const [kind, mode, fields] of layouts) {
        await page.locator("[data-open-filter-dialog]").click();
        const panel = page.getByRole("dialog", {name: /Digital filter/});
        await panel.locator("[data-filter-kind]").selectOption(kind);
        await panel.locator("[data-filter-mode]").selectOption(mode);
        // Read parent and controls in the same frame; the modal centers itself on a physical pixel.
        const geometry = await panel.evaluate((dialog, keys) => {
          const box = dialog.getBoundingClientRect();
          return {
            size: [box.width, box.height],
            fields: Object.fromEntries(keys.map(field => {
              const el = dialog.querySelector("[data-filter-" + field + "]");
              const rect = el.getBoundingClientRect();
              return [field, [rect.x - box.x, rect.y - box.y, rect.width, rect.height]];
            })),
          };
        }, Object.keys(fields));
        const name = [family, kind, mode].join(" ");
        assert.deepEqual(geometry.size, [900, 710], name);
        assert.deepEqual(geometry.fields, fields, name);
        if (kind === "iir") {
          const order = panel.locator("[data-filter-order]");
          await order.focus();
          await page.keyboard.press("Tab");
          assert.equal(await panel.locator("[data-filter-design]").evaluate(el => el === document.activeElement),
            true, "Keyboard follows released IIR row order");
          assert.equal(await panel.locator("[data-filter-rs]").isDisabled(), true);
        }
        await page.keyboard.press("Escape");
        await panel.waitFor({state:"detached"});
      }
    }
    await page.setViewportSize({width:660,height:760});
    await page.locator("[data-open-filter-dialog]").click();
    const panel = page.getByRole("dialog", {name:/Digital filter/});
    await panel.locator("[data-filter-kind]").selectOption("iir");
    await panel.locator("[data-filter-mode]").selectOption("bandpass");
    for (const selector of ["[data-filter-cut1]", "[data-filter-cut2]", "[data-filter-apply]"]) {
      const field = panel.locator(selector);
      await field.scrollIntoViewIfNeeded();
      assert.equal(await field.isVisible(), true);
      const rect = await field.boundingBox();
      assert(rect.x >= 0 && rect.x + rect.width <= 660);
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
