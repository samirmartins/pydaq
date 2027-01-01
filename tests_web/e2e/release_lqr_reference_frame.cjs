const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport: {width: 1360, height: 800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    for (const family of ["arduino", "nidaq"]) {
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-nav-op="lqr"]');
      await page.click('[data-lqr-mode="simulation"]');
      await page.click("[data-lqr-edit-matrices]");
      await page.click("[data-lqr-apply-matrices]");
      await page.check("[data-lqr-ref-yes]");
      await page.click("[data-lqr-edit-ref]");
      const dialog = page.getByRole("dialog", {name: "PYDAQ / LQR Control / Reference"});
      const file = dialog.getByRole("tab", {name:"Trajectory via File (.dat/.txt)", exact:true});
      const manual = dialog.getByRole("tab", {name:"Fixed Values (Manual)", exact:true});
      const origin = await dialog.boundingBox();
      assert.deepEqual([origin.width,origin.height],[1080,650]);
      // These are observed client coordinates from the published Qt AppImage.
      const expected = [
        [dialog.locator(".pydaq-dialog-crumb"), [0,0,1080,57]],
        [manual, [9,107,132,27]],
        [file, [141,107,162,27]],
        [dialog.locator(".pydaq-dialog-side"), [828,57,252,535]],
        [dialog.locator(".pydaq-dialog-footer"), [0,592,1080,58]],
        [dialog.getByRole("button",{name:"Cancel",exact:true}), [883,607,48,27]],
        [dialog.getByRole("button",{name:"Apply reference",exact:true}), [937,604,125,34]],
      ];
      const coordinates = async () => {
        for (const [locator, known] of expected) {
          const box = await locator.boundingBox();
          assert(box, locator + " must be visible");
          assert.deepEqual([box.x-origin.x,box.y-origin.y,box.width,box.height].map(Math.round), known,
            family + " released LQR reference frame: " + locator);
        }
      };
      await coordinates();
      for (const [node, expected] of [[dialog.locator(".lqr-vectors > p").nth(0), [48,203,732,34]],
        [dialog.locator(".lqr-vectors > div").nth(0), [48,243,732,102]],
        [dialog.locator(".lqr-vectors > p").nth(1), [39,378,750,34]],
        [dialog.locator(".lqr-vectors > div").nth(1), [39,418,750,102]]]) {
        const actual = await node.boundingBox();
        assert.deepEqual([actual.x-origin.x,actual.y-origin.y,actual.width,actual.height].map(Math.round),expected);
      }
      await manual.focus();
      await page.keyboard.press("ArrowRight");
      assert.equal(await file.getAttribute("aria-selected"), "true");
      assert(await file.evaluate(el=>el===document.activeElement));
      await coordinates();
      await page.keyboard.press("Escape");
      await dialog.waitFor({state:"detached"});
      assert(await page.locator("[data-lqr-edit-ref]").evaluate(el=>el===document.activeElement));

      // The published editor stays open behind the workbench and retains
      // a draft when raised again. The single browser window raises it from Edit.
      await page.click("[data-lqr-edit-ref]");
      assert.equal(await dialog.getAttribute("aria-modal"), "false");
      const firstState = dialog.locator("[data-xref='0']");
      await firstState.fill("1.25");
      await page.click('[data-nav-op="get"]', {timeout:3000});
      assert.equal(await page.locator('[data-nav-op="get"]').getAttribute("aria-current"), "page");
      const mountedTool = page.locator("[data-lqr-ref-modal]");
      assert.equal(await mountedTool.count(), 1);
      assert(await mountedTool.isHidden(), "The reference editor goes behind the current workbench");
      await page.keyboard.press("Escape");
      assert.equal(await mountedTool.count(), 1, "Escape in the parent does not close a hidden tool");
      await page.click('[data-nav-op="lqr"]');
      await page.click("[data-lqr-edit-ref]");
      assert.equal(await mountedTool.count(), 1);
      assert.equal(await firstState.inputValue(), "1.25");
      assert(await dialog.evaluate(el=>el.contains(document.activeElement)));

      await dialog.getByRole("button",{name:"Cancel",exact:true}).click();
      await mountedTool.waitFor({state:"detached"});
      assert(await page.locator("[data-lqr-edit-ref]").evaluate(el=>el===document.activeElement));
      await page.click("[data-lqr-edit-ref]");
      assert.equal(await firstState.inputValue(), "0.0");
      await page.keyboard.press("Escape");
      await mountedTool.waitFor({state:"detached"});

      // Leaving the editor in the background must not let a reference with
      // the old dimensions be applied to the reconfigured controller.
      await page.click("[data-lqr-edit-ref]");
      await firstState.fill("1.25");
      await page.click('[data-nav-op="get"]');
      await page.click('[data-nav-op="lqr"]');
      await page.click("[data-lqr-edit-matrices]");
      const inputs = page.locator("[data-lqr-m]");
      await inputs.fill((await inputs.inputValue()) === "2" ? "1" : "2");
      await inputs.press("Tab");
      await page.click("[data-lqr-apply-matrices]");
      await mountedTool.waitFor({state:"detached"});
      assert(await page.locator("[data-lqr-edit-ref]").isDisabled());
      await page.check("[data-lqr-ref-yes]");
      await page.click("[data-lqr-edit-ref]");
      assert.equal(await firstState.inputValue(), "0.0");

      // Disabling reference tracking also discards the open draft, without
      // taking focus from the workbench.
      await firstState.fill("1.25");
      await page.click('[data-nav-op="get"]');
      await page.click('[data-nav-op="lqr"]');
      await page.check("[data-lqr-ref-no]");
      await mountedTool.waitFor({state:"detached"});
      assert(await page.locator("[data-lqr-ref-no]").evaluate(el=>el===document.activeElement));
      await page.check("[data-lqr-ref-yes]");
      await page.click("[data-lqr-edit-ref]");
      assert.equal(await firstState.inputValue(), "0.0");
      await page.keyboard.press("Escape");
      await mountedTool.waitFor({state:"detached"});
    }
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1);});
