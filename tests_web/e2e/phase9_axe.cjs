const assert = require("node:assert/strict");
const fs = require("node:fs");
const axeCore = require("axe-core");
const { chromium } = require("playwright");

const [baseUrl, outPath] = process.argv.slice(2);

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const pageErrors = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 } });
    page.on("pageerror", (e) => pageErrors.push(String(e)));
    page.on("console", message => {
      if (message.type() === "error") pageErrors.push(message.text());
    });

    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.waitForSelector("[data-pydaq-shell]", { timeout: 45000 });
    await page.addScriptTag({ content: axeCore.source });

    const desktopAudit = await page.evaluate(async () => {
      const results = await window.axe.run(document, {
        runOnly: ["wcag2a", "wcag2aa"],
      });
      return {
        violations: results.violations.map((v) => ({
          id: v.id,
          impact: v.impact,
          description: v.description,
          nodes: v.nodes.map((n) => n.target.join(" ")),
        })),
        desktopNoOverflow: document.documentElement.scrollWidth <= window.innerWidth + 1,
      };
    });

    // Qt client sizes at 1360 x 800. Ignore differences in window decorations.
    const qtSizes = {
      prbs: [760, 425], "ni-prbs": [760, 425], pareto: [540, 260], filter: [900, 710], settings: [870, 565], benchmark: [980, 680],
      hardware: [920, 540], matrices: [1110, 690], reference: [1080, 650],
    };
    const auditDialog = async (name, selector) => {
      await page.click(selector);
      const dialog = page.locator('[role="dialog"]:visible').last();
      await dialog.waitFor({timeout:4000});
      if (name === "plant") {
        const select = dialog.locator("[data-reference-select]");
        const original = await select.inputValue();
        const ids = await select.locator("option").evaluateAll(opts => opts.map(o => o.value));
        assert.deepEqual(ids, ["rc_two_stage", "dc_motor", "thermal_rig", "solenoid_hysteresis"]);
        for (const id of ids) {
          await select.selectOption(id);
          await dialog.locator("img").evaluate(img => img.decode());
          await page.evaluate(() => document.fonts.ready);
          const equations = await dialog.locator(".katex-display").evaluateAll(nodes =>
            nodes.map(el => el.scrollWidth - el.clientWidth));
          assert(equations.length && equations.every(width => width <= 1), id + ": " + equations);
          if (process.env.PYDAQ_AUDIT_DIR) {
            const path = require("node:path").join(process.env.PYDAQ_AUDIT_DIR, "sheet-" + id + ".png");
            const panel = dialog.locator(".pydaq-dialog-main");
            await panel.evaluate(el => el.scrollTop = 0);
            await panel.screenshot({path});
            await panel.evaluate(el => el.scrollTop = el.scrollHeight);
            await panel.screenshot({path:path.replace(".png", "-bottom.png")});
          }
        }
        await select.selectOption(original);
        await dialog.locator(".pydaq-dialog-main").evaluate(el => el.scrollTop = 0);
      }
      if (name === "prbs" || name === "ni-prbs") {
        assert.equal(await page.inputValue("[data-sig-tb]"), "1");
        assert(await page.isChecked("[data-prbs-auto]"));
        assert(await page.isVisible("[data-sig-min]"));
        assert.match(await page.innerText("[data-prbs-summary]"),/measured step/);
        await page.uncheck("[data-prbs-auto]");
        assert.equal(await page.isVisible("[data-sig-min]"), name === "ni-prbs");
        await dialog.locator(".pydaq-dialog-side canvas").first().waitFor({timeout:3000});
        assert.match(await dialog.innerText(), /Sequence of 63 samples/);
        await page.fill("[data-sig-tb]", "2");
        await page.fill("[data-sig-bits]", "8");
        await page.waitForSelector("[data-prbs-summary]:has-text('1022')", {state:"attached",timeout:3000});
        await page.fill("[data-sig-bits]", "6");
        await page.fill("[data-sig-tb]", "1");
        await page.fill("[data-sig-seed]", "1.5");
        assert(await page.isDisabled("[data-prbs-apply]"));
        await page.fill("[data-sig-seed]", "100");
        await page.waitForSelector("[data-prbs-apply]:enabled", {timeout:3000});
      }
      if (name === "settings-advanced") await page.check("[data-ms-show-adv]");
      if (name === "pareto" || name === "pareto-advanced") {
        await page.selectOption("[data-pareto-source]", "sweep");
        await page.waitForSelector("[data-setup-coverage]:not(:empty)");
        if (name === "pareto-advanced") {
          await page.click("[data-setup-advanced]");
          assert(await page.isDisabled("[data-setup-branch]"));
          await page.check("[data-setup-return]", {timeout:2000});
          assert(await page.isEnabled("[data-setup-branch]"));
          assert.equal(await page.inputValue("[data-setup-tolerance]"), "0.025");
        }
      }
      if (name.startsWith("signal-")) {
        await dialog.locator("[data-source-chart] canvas").first().waitFor({timeout:4000});
        assert.equal(await dialog.locator(".pydaq-dialog-side [data-source-chart]").count(), 1);
        const simple = ["signal-sine", "signal-square", "signal-prbs"].includes(name);
        qtSizes[name] = simple ? [820, 480] : [870, 560];
        const panels = ["signal-multisine", "signal-band_limited_noise"].includes(name) ? 2 : 1;
        assert.equal(await dialog.locator("canvas").count(), panels);
        assert(await dialog.locator(".pydaq-dialog-side").evaluate(el =>
          el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1), name);
      }
      if (qtSizes[name] && page.viewportSize().width >= 1360) {
        const [width, height] = qtSizes[name];
        const box = await dialog.boundingBox();
        if (Math.abs(box.width / width - 1) > 0.05 || Math.abs(box.height / height - 1) > 0.05) {
          throw new Error(name + " exceeds Qt size tolerance: " + JSON.stringify(box));
        }
      }
      if (name === "matrices") {
        const values = key => dialog.locator(`[data-mat="${key}"]`).evaluateAll(cells => cells.map(c => c.value === "" ? NaN : Number(c.value)));
        assert.deepEqual(await values("A"), [.976745, .012426, .124256, .749233]);
        assert.deepEqual(await values("B"), [.009882, .000948, .000654, .125858]);
        assert.deepEqual(await values("Q"), [1, 0, 0, 1]);
        assert.deepEqual(await values("R"), [1, 0, 0, 1]);
        await dialog.locator("[data-lqr-stability]").waitFor({timeout:3000});
      }
      if (name === "reference") {
        assert.deepEqual(await dialog.locator("[data-xref], [data-ueq]").evaluateAll(cells =>
          cells.map(c => c.value === "" ? NaN : Number(c.value))), [0, 0, 0, 0]);
      }
      if (name === "matrices" || name === "reference") {
        const tables = await dialog.locator("table").evaluateAll(nodes =>
          nodes.map(table => table.getBoundingClientRect().toJSON()));
        assert.equal(tables.length, name === "matrices" ? 6 : 2);
        const width = await dialog.locator(".pydaq-dialog-main").evaluate(el => el.clientWidth);
        for (const [i, table] of tables.entries()) {
          assert(table.width >= 0.85 * width,
            name + " should use full-width editors");
          if (i) assert(table.top > tables[i - 1].bottom, name + " must stack vertically");
        }
        if (name === "reference") {
          assert(tables[1].top - tables[0].top >= 135, "Reserve room for the reference vectors");
        }
      }
      if (name === "hardware" || name === "ni-hardware") {
        const port = dialog.locator("#hw-port");
        const target = dialog.locator(".pydaq-dialog-side strong");
        const original = await port.inputValue();
        await port.selectOption({index: 1});
        assert((await target.textContent()).includes(name === "hardware" ? "COM3" : "Dev2"),
          "Diagnostics must display the selected target");
        await port.selectOption(original);
        if (name === "hardware") {
          const box = await port.boundingBox();
          const check = await dialog.locator("[data-hw-check]").boundingBox();
          assert(Math.abs(check.y - box.y) < 5, "Keep port controls together");
          assert((await dialog.locator("progress").boundingBox()).width > box.width);
        }
      }
      const findings = await dialog.evaluate(async element => {
        const result = await window.axe.run(element, {runOnly:["wcag2a", "wcag2aa"]});
        return result.violations.map(v => ({
          id:v.id, impact:v.impact, nodes:v.nodes.map(node => node.target.join(" ")),
        }));
      });
      desktopAudit.violations.push(...findings.map(v => ({...v, dialog:name})));
      if (process.env.PYDAQ_AUDIT_DIR) {
        const path = require("node:path").join(process.env.PYDAQ_AUDIT_DIR, name + ".png");
        await dialog.screenshot({path});
      }
      const compare = ["settings", "reference", "controller"].includes(name);
      // Normalize pointer hover and keyboard focus before comparing the same Chromium session.
      const capture = async () => {
        await page.mouse.move(0, 0);
        await page.keyboard.press("Tab");
        await page.keyboard.press("Shift+Tab");
        return dialog.screenshot({animations:"disabled"});
      };
      const before = compare && await capture();
      await page.keyboard.press("Escape");
      await dialog.waitFor({state:"hidden",timeout:3000});
      if (compare) {
        await page.click(selector);
        await dialog.waitFor({timeout:3000});
        const reopened = await capture();
        if (!before.equals(reopened)) {
          // Fractional device scales can rasterize a divider one pixel differently.
          const mismatch = await page.evaluate(async images => {
            const [a, b] = await Promise.all(images.map(async src => {
              const img = new Image();
              img.src = "data:image/png;base64," + src;
              await img.decode();
              const ctx = new OffscreenCanvas(img.width, img.height).getContext("2d");
              ctx.drawImage(img, 0, 0);
              return ctx.getImageData(0, 0, img.width, img.height);
            }));
            if (a.width !== b.width || a.height !== b.height) return Infinity;
            const left = new Uint32Array(a.data.buffer);
            const right = new Uint32Array(b.data.buffer);
            return left.reduce((n, pixel, i) => n + Number(pixel !== right[i]), 0) / a.width;
          }, [before.toString("base64"), reopened.toString("base64")]);
          assert(mismatch <= 1, name + " changed visually on cancellation and reopening");
        }
        await page.keyboard.press("Escape");
        await dialog.waitFor({state:"hidden",timeout:3000});
      }
    };
    await auditDialog("filter", "[data-open-filter-dialog]");
    await auditDialog("plant", "[data-plant-reference]");
    await auditDialog("benchmark", '[data-tool-btn="benchmark"]');
    await page.check("[data-extra-arduinos]");
    await auditDialog("hardware", '[data-tool-btn="hardware"]');
    assert.equal(await page.getByRole("link",{name:"Documentation"}).getAttribute("href"),"https://pydaq.org/");
    await page.click('[data-nav-op="send"]');
    const sources = await page.locator("[data-sd-preset] > option").evaluateAll(opts => opts.map(o => o.value));
    for (const kind of sources.filter(value => value !== "file")) {
      await page.selectOption("[data-sd-preset]", kind);
      await auditDialog("signal-" + kind, "[data-sd-configure]");
    }
    await page.click('[data-nav-op="model"]');
    await auditDialog("prbs", "[data-open-exc-preview]");
    await auditDialog("settings", "[data-open-model-settings]");
    await auditDialog("settings-advanced", "[data-open-model-settings]");
    await page.selectOption("[data-gm-mode]", "fixed");
    await page.check("[data-gm-multiobj]");
    await auditDialog("pareto", "[data-open-pareto]");
    await auditDialog("pareto-advanced", "[data-open-pareto]");
    await page.click('[data-nav-op="lqr"]');
    await auditDialog("matrices", "[data-lqr-edit-matrices]");
    // A 1360 x 800 screen at 125% zoom still fits the gain panel beside the tables.
    const originalSize = page.viewportSize();
    await page.setViewportSize({width:1088, height:640});
    await page.click("[data-lqr-edit-matrices]");
    await page.waitForSelector("[data-lqr-stability]");
    const gainPanel = page.locator(".pydaq-dialog-side:visible");
    assert((await gainPanel.boundingBox()).x >= (await page.locator("[data-lqr-matrices-modal]").boundingBox()).width,
      "LQR feedback must remain beside the matrices at 125% zoom");
    assert(await gainPanel.evaluate(el => el.scrollHeight <= el.clientHeight || el.tabIndex >= 0));
    await page.keyboard.press("Escape");
    await page.setViewportSize(originalSize);
    await page.check("[data-lqr-ref-yes]");
    await auditDialog("reference", "[data-lqr-edit-ref]");
    await page.click('[data-nav-op="ddc"]');
    await page.click("[data-ddc-design-details] summary");
    await auditDialog("controller", "[data-ddc-settings]");
    await page.selectOption("[data-family-select]", "nidaq");
    await page.click('[data-nav-op="model"]');
    await auditDialog("ni-prbs", "[data-open-exc-preview]");
    await auditDialog("ni-hardware", "[data-virtual-diagnostics]");
    await auditDialog("ni-benchmark", '[data-tool-btn="benchmark"]');

    await page.setViewportSize({ width: 760, height: 480 });
    await page.waitForTimeout(100);
    const compactNoOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth + 1,
    );

    fs.writeFileSync(
      outPath,
      JSON.stringify(
        {
          pageErrors,
          subpathUrl: page.url(),
          ...desktopAudit,
          compactNoOverflow,
        },
        null,
        2,
      ),
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
