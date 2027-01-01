const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const JSZip = require("jszip");
const selectSinglePin = require("./select_single_pin.cjs");
const { chromium } = require("playwright");

// CSS-pixel client coordinates measured in the v0.0.9 AppImage on both board routes.
const native = {
  prbs: [820, 480, 151, 401, [24, 24, 24, 24, 24]],
  aprbs: [870, 560, 117, 426, [24, 24, 24, 24, 24, 24]],
  multisine: [870, 560, 254, 426, [24, 21, 21, 21, 24, 24]],
  chirp: [870, 560, 127, 426, [24, 24, 21, 24, 24, 24]],
  band_limited_noise: [870, 560, 119, 426, [24, 24, 24, 24, 24]],
  ternary: [870, 560, 100, 426, [24, 24, 24, 24, 24]],
  double_pulse: [870, 560, 158, 426, [24, 24, 24, 24, 24, 24, 24, 24]],
  sine: [820, 480, 105, 401, [24, 24, 24, 24]],
  square: [820, 480, 99, 401, [24, 24, 24, 24]],
};
const edits = {
  prbs: ["seed", "41", "43"], aprbs: ["seed", "41", "43"],
  multisine: ["seed", "41", "43"], chirp: ["sweep", "logarithmic", "linear"],
  band_limited_noise: ["seed", "41", "43"], ternary: ["seed", "41", "43"],
  double_pulse: ["lead", "0.10", "0.15"], sine: ["frequency", "1.75", "2.0"], square: ["duty", "20", "40"],
};
const releasedContext = {
  arduino: {
    prbs: "PRBS · 6 bits · Tb=1 · 200 samples (10 s) · digital 0/5 V\nOutput: 0 to 5 V",
    multisine: "198 samples · 9.9 s\nOutput: 1.58824 to 3.35294 V\nAC RMS: 0.501628 V · Crest factor: 1.818\nBlock: 3.3 s\nPeriod (s): 3.3",
    aprbs: "199 samples · 9.95 s\nOutput: 1.56863 to 3.45098 V\nAC RMS: 0.578252 V · Crest factor: 1.844\nMinimum hold (s): 0.5\nMaximum hold (s): 1",
  },
  nidaq: {
    prbs: "PRBS · 6 bits · Tb=1 · 200 samples (10 s)\nOutput: 0 to 5 V",
    multisine: "198 samples · 9.9 s\nOutput: 1.59645 to 3.35185 V\nAC RMS: 0.5 V · Crest factor: 1.807\nBlock: 3.3 s\nPeriod (s): 3.3",
    aprbs: "199 samples · 9.95 s\nOutput: 1.56161 to 3.44635 V\nAC RMS: 0.577593 V · Crest factor: 1.85\nMinimum hold (s): 0.5\nMaximum hold (s): 1",
  },
};

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH, headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const desktop = {width:1360, height:800};
    const compact = {width:1024, height:547};
    const page = await browser.newPage({acceptDownloads:true, viewport:desktop});
    const recordings = [];
    const zip = async download => JSZip.loadAsync(await fs.readFile(await download.path()));
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 45000 });
    await page.evaluate(() => document.fonts.ready);
    for (const family of ["arduino", "nidaq"]) {
      await page.setViewportSize(desktop);
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-nav-op="send"]');
      await page.locator("[data-sd-ts]").fill("0.05");
      for (const [kind, [width, height, left, right, rows]] of Object.entries(native)) {
        await page.selectOption("[data-sd-preset]", kind);
        await page.locator("[data-sd-duration]").fill("10");
        const opener = page.locator("[data-sd-configure]");
        await opener.click();
        const editor = page.getByRole("dialog");
        const chart = editor.locator("[data-source-chart] canvas").first();
        await chart.waitFor();
        const shape = await editor.evaluate(dialog => {
          const root = dialog.getBoundingClientRect();
          const bounds = element => {
            const box = element.getBoundingClientRect();
            return [box.x - root.x, box.y - root.y, box.width, box.height];
          };
          return {
            size: [root.width, root.height],
            header: bounds(dialog.querySelector(".pydaq-dialog-crumb")),
            inputs: Array.from(dialog.querySelectorAll("[data-source-field]"), bounds),
            actions: Array.from(dialog.querySelectorAll(".pydaq-dialog-footer button"),
              button => ({ label: button.textContent, bounds: bounds(button) })),
          };
        });
        const name = family + " " + kind;
        assert.equal(await editor.locator("[data-source-chart] canvas").count(),
          ["multisine", "band_limited_noise"].includes(kind) ? 2 : 1, name);
        assert.equal(await editor.locator('[aria-label^="PWM"]').count(), family === "arduino" ? 1 : 0, name);
        const expectedContext = releasedContext[family][kind];
        if (expectedContext) {
          assert.equal(await editor.locator("[data-source-summary]").textContent(), expectedContext, name);
        }
        assert.deepEqual(shape.size, [width, height], name);
        assert.deepEqual(shape.header, [0, 0, width, 57], name);
        let y = 66;
        const fields = rows.map(h => { const row = [left, y, right - left, h]; y += h + 6; return row; });
        assert.deepEqual(shape.inputs, fields, name);
        assert.deepEqual(shape.actions, [
          { label: "Cancel", bounds: [width - 176, height - 43, 48, 27] },
          { label: "Apply", bounds: [width - 122, height - 46, 104, 34] },
        ], name);
        const input = editor.locator("[data-source-field]").first();
        assert.equal(await input.evaluate(element => element === document.activeElement), true, name);
        if (["multisine", "chirp", "band_limited_noise"].includes(kind)) {
          assert.equal(await editor.getByLabel("Operating level (V)").isVisible(), true, name);
        }
        const apply = editor.getByRole("button", { name: "Apply", exact: true });
        assert.equal(await apply.isEnabled(), true, name);
        if (kind === "sine") {
          await input.fill("10");
          await editor.getByText("Warning: Frequency at or above Nyquist (10 Hz). Aliasing may occur.").waitFor();
          await input.fill("-1");
          await page.waitForFunction(() => document.querySelector("[data-source-apply]").disabled);
          await input.press("Enter");
          assert.equal(await editor.isVisible(), true, name);
          await input.fill("1.25");
          await chart.waitFor();
          await input.press("Enter");
          await editor.waitFor({ state: "hidden" });
          await opener.click();
          assert.equal(Number(await input.inputValue()), 1.25, name);
        }
        await page.keyboard.press("Escape");
        await editor.waitFor({ state: "hidden" });
        assert.equal(await opener.evaluate(element => element === document.activeElement), true, name);
      }

      // At the smallest planned client size, drive every distinct source
      // editor through real acceptance/cancel actions and the output writer.
      await page.setViewportSize(compact);
      await page.click('[data-plot-mode="off"]');
      await page.check("[data-sd-savetime]");
      const opener = page.locator("[data-sd-configure]");
      const start = page.locator("[data-footer-cta]");
      if (family === "arduino") {
        await selectSinglePin(page.locator("[data-sd-picker]"), "D2");
        await page.selectOption("[data-sd-preset]", "sine");
        await page.waitForSelector('[data-sd-preview] svg[aria-label^="Sine wave"]');
        assert(await start.isDisabled(), "A generated waveform with intermediate levels is incompatible with Uno D2");
        assert.match(await page.locator("[data-sd-error]").innerText(), /D2 does not support PWM/);
        await selectSinglePin(page.locator("[data-sd-picker]"), "D3 (PWM)");
      }
      for (const [kind, [parameter, applied, cancelled]] of Object.entries(edits)) {
        const duration = kind === "aprbs" ? 3 : 1.25;
        await page.fill("[data-sd-duration]", String(duration));
        await page.selectOption("[data-sd-preset]", kind);
        await opener.click();
        const editor = page.getByRole("dialog");
        const field = editor.locator(`[data-source-field="${parameter}"]`);
        const apply = editor.getByRole("button", {name:"Apply", exact:true});
        const change = value => parameter === "sweep" ? field.selectOption(value) : field.fill(value);
        const read = async () => parameter === "sweep" ? field.inputValue() : Number(await field.inputValue());
        const setting = parameter === "sweep" ? applied : Number(applied);
        await change(applied);
        await apply.click();
        await editor.waitFor({state:"hidden"});

        await opener.click();
        assert.equal(await read(), setting, `${family} ${kind} retained Apply`);
        await change(cancelled);
        await editor.getByRole("button", {name:"Cancel", exact:true}).click();
        await editor.waitFor({state:"hidden"});
        await opener.click();
        assert.equal(await read(), setting, `${family} ${kind} reverted Cancel`);
        await page.keyboard.press("Escape");
        await editor.waitFor({state:"hidden"});

        const record = async params => {
          const [timingDownload] = await Promise.all([page.waitForEvent("download"), start.click()]);
          const timing = await zip(timingDownload);
          const receipt = JSON.parse(await timing.file("timing.json").async("string"));
          assert(receipt.complete && receipt.valid, `${family} ${kind} native timing receipt`);
          const [archiveDownload] = await Promise.all([
            page.waitForEvent("download"), page.locator("[data-sd-complete]").click(),
          ]);
          const archive = await zip(archiveDownload);
          const appliedRows = (await archive.file("input.dat").async("string")).trim().split(/\s+/).map(Number);
          const times = (await timing.file("time.dat").async("string")).trim().split(/\s+/).map(Number);
          assert.equal(appliedRows.length, receipt.samples);
          assert.equal(times.length, receipt.samples);
          recordings.push({family, kind, duration, params, samples:appliedRows, times});
        };
        await record({[parameter]:setting});
        if (kind === "aprbs") {
          // Keep the original three-second case as a distinct fixture: its
          // default seed holds 59 samples, versus 60 for the edited seed.
          await opener.click();
          await change("101");
          await apply.click();
          await editor.waitFor({state:"hidden"});
          await record({seed:101});
        }
      }
    }
    await fs.writeFile(process.argv[3], JSON.stringify(recordings));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
