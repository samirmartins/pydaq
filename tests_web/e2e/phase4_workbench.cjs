const assert = require("node:assert/strict");
const selectSinglePin = require("./select_single_pin.cjs");
const fs = require("node:fs");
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

    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.waitForSelector("[data-pydaq-shell]", { timeout: 45000 });
    await page.waitForSelector("[data-bench-bar]", { timeout: 5000 });
    assert.match(await page.innerText("[data-summary-hw-btn]"), /Check firmware/);
    const bounds = selector => page.locator(selector).boundingBox();
    assert.deepEqual(await bounds("[data-pydaq-shell]"), {x:0, y:0, width:1360, height:800});
    assert.equal((await bounds(".pydaq-rail")).width, 242);
    const summary = await bounds(".pydaq-summary-pane");
    assert.deepEqual([summary.x, summary.y, summary.width, summary.height], [1026,78,310,633]);
    assert.equal((await bounds(".pydaq-footer")).y, 733);
    await page.getByRole("link",{name:"Virtual lab bench",exact:true}).click();
    assert(await page.locator("[data-bench-bar]").evaluate(e=>e.getBoundingClientRect().top < 800));
    await page.getByRole("link",{name:"Back to experiment",exact:true}).click();
    assert.equal((await bounds("[data-pydaq-shell]")).y, 0);

    const guides = { get:"data_acquisition", send:"signal_generation", step:"open_loop_experiment",
      model:"system_identification", pid:"pid_control", lqr:"lqr_control", ddc:"data_driven_control" };
    for (const family of ["nidaq", "arduino"]) {
      await page.selectOption("[data-family-select]", family);
      for (const [op, guide] of Object.entries(guides)) {
        await page.click(`[data-nav-op="${op}"]`);
        assert.equal(await page.getAttribute("[data-help-btn]", "href"), `https://pydaq.org/${guide}_${family}/`);
        assert.equal(await page.getAttribute("[data-help-btn]", "target"), "_blank");
      }
    }
    for (const op of ["pid","lqr","ddc"]) {
      await page.click(`[data-nav-op="${op}"]`);
      await page.click(`[data-${op}-mode="simulation"]`);
      for (const selector of ["[data-device-select]", "[data-refresh-devices]", "[data-summary-hw-btn]"]) {
        assert(!await page.isVisible(selector));
      }
      assert.equal(await page.innerText(".summary-device"), "Simulation");
      assert(!await page.isVisible(`[data-${op}-in]`));
      assert.equal(await page.innerText("[data-footer-cta]"), op === "ddc" ? "Open simulation" : "Start simulation");
      await page.click(`[data-${op}-mode="hardware"]`);
      assert(await page.isVisible("[data-device-select]"));
    }
    await page.click('[data-nav-op="step"]');
    assert.equal(await page.innerText(".pydaq-header-title"), "Open-Loop Experiment");
    assert.equal(await page.innerText("[data-footer-cta]"), "Open-Loop Experiment");
    await page.click('[data-nav-op="model"]');
    assert.equal(await page.innerText("[data-open-model-settings]"), "Model settings");
    await page.click('[data-nav-op="get"]');
    assert.equal(await page.getAttribute('[data-tool-btn="docs"]',"href"),"https://pydaq.org/");

    await page.click('[data-plant-btn="rc_two_stage"]');
    const openReference = page.locator("[data-bench-bar] [data-plant-reference]");
    assert.equal(await openReference.count(), 1);
    const snapshot = () => page.evaluate(() => {
      const state = window.__PYDAQ_VIRTUAL_LAB__.getState();
      return [state.plantId, state.modelHistory, state.physical, state.device, state.benchBiasV];
    });
    const original = await snapshot();
    await openReference.click();
    const sheet = page.locator("[data-reference-sheet]");
    assert.equal(await sheet.getAttribute("data-reference-sheet"), "rc_two_stage");
    assert.match(await sheet.innerText(), /60 ms/);
    assert.match(await sheet.innerText(), /0\.484/);
    assert.equal(await sheet.locator(".katex-error").count(), 0);
    assert(await sheet.locator(".katex").count() >= 2);
    assert.equal(await sheet.locator("img").evaluate(img => img.naturalWidth > 0), true);
    async function checkSheet(id, terms) {
      assert.equal(await page.locator(`[data-reference-select] option[value="${id}"]`).count(), 1, id);
      await page.selectOption("[data-reference-select]", id);
      assert.equal(await sheet.getAttribute("data-reference-sheet"), id);
      assert.equal(await sheet.locator(".katex-error, .math-fallback").count(), 0);
      assert(await sheet.locator(".katex").count() >= 2);
      assert((await sheet.locator("img").getAttribute("src")).endsWith(id + ".svg"));
      const content = await sheet.innerText();
      for (const term of terms) assert(content.includes(term), term);
      assert.deepEqual(await snapshot(), original);
    }
    await checkSheet("dc_motor", ["2.4 u","1.2 u","0.045","0.8","3.5 A"]);
    await checkSheet("thermal_rig", ["180 ms","298.15 K","3.2 u","1.6 |u|","0.05"]);
    await checkSheet("solenoid_hysteresis", ["Duhem","12 mm","0.42 A","4.5","0.56 N"]);
    await page.keyboard.press("Escape");
    assert(await openReference.evaluate(el => el === document.activeElement));
    assert.deepEqual(await snapshot(), original);
    await page.click('[data-plot-mode="realtime"]');
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-gd-stream-msg]");
    const progress = await page.innerText("[data-gd-stream-msg]");
    await page.getByRole("button",{name:"More plot options"}).click();
    await page.click("[data-gd-reference]", {timeout:2000});
    await page.waitForFunction(first => document.querySelector("[data-gd-stream-msg]").textContent !== first, progress);
    await page.keyboard.press("Escape");
    assert(await page.locator("[data-gd-reference]").evaluate(el => el === document.activeElement));
    await page.keyboard.press("Escape");
    await page.getByRole("status",{name:"Session cancelled"}).getByRole("button",{name:"OK"}).click();
    const palette = await page.evaluate(() => {
      const rail = document.querySelector(".pydaq-rail");
      const cta = document.querySelector(".pydaq-footer .pydaq-btn-primary");
      const summary = document.querySelector(".pydaq-summary-pane");
      const bench = document.querySelector("[data-bench-bar]");
      const shell = document.querySelector("[data-pydaq-shell]");
      return {
        railBg: getComputedStyle(rail).backgroundColor,
        ctaBg: getComputedStyle(cta).backgroundColor,
        summaryBg: getComputedStyle(summary).backgroundColor,
        benchOutsideShell: bench && shell ? !shell.contains(bench) : false,
        plantCount: document.querySelectorAll("[data-plant-btn]").length,
      };
    });

    // Exercise the live editor itself, without first opening the auto-PRBS timing dialog.
    await page.click('[data-nav-op="model"]');
    await page.click("[data-open-exc-preview]");
    await page.uncheck("[data-prbs-auto]");await page.click("[data-prbs-apply]");
    await page.selectOption("[data-gm-mode]", "live");
    await page.click("[data-footer-cta]");
    const settings = page.locator("[data-live-settings]");
    await settings.press("Enter");
    await page.waitForSelector("[data-model-settings-modal]");
    const child = page.getByRole("dialog", { name: /Model Settings/ });
    await child.locator("[data-ms-apply]").focus();
    await page.keyboard.press("Tab");
    assert(await child.evaluate(el => el.contains(document.activeElement)), "Tab escaped the editor");
    await page.keyboard.press("Shift+Tab");
    assert(await child.evaluate(el => el.contains(document.activeElement)), "Backtab escaped the editor");
    await page.keyboard.press("Escape");
    assert.equal(await page.locator(".pydaq-modal").count(), 1);
    assert(await settings.evaluate(el => el === document.activeElement), "Restore the live settings trigger");
    await page.keyboard.press("Escape");
    await page.waitForSelector("[data-live-modal]",{state:"detached"});
    assert(await page.locator("[data-footer-cta]").evaluate(el => el === document.activeElement));

    await page.click('[data-nav-op="get"]');
    await page.click("[data-open-filter-dialog]");
    await page.mouse.click(2, 2);
    assert.equal(await page.locator(".pydaq-modal").count(), 1, "Outside clicks must preserve the draft");
    await page.keyboard.press("Escape");
    assert(await page.isChecked("[data-gd-filter-off]"), "Escape must discard the pending filter");
    await page.click("[data-open-filter-dialog]");
    await page.getByRole("button", {name: "Cancel", exact: true}).click();
    assert(await page.isChecked("[data-gd-filter-off]"));

    const benchmark = page.locator('[data-tool-btn="benchmark"]');
    async function checkBenchmark(family) {
      await benchmark.click();
      assert(await page.isDisabled("[data-bm-cancel]"));
      assert(await page.isDisabled("[data-bm-copy]"));
      assert(await page.isHidden("[data-bm-report]"));
      const running = await page.evaluate(() => {
        const start = document.querySelector("[data-bench-start]");
        const cancel = document.querySelector("[data-bm-cancel]");
        start.click();
        const active = start.disabled && !cancel.disabled && !document.querySelector("[data-bm-progress]").hidden;
        cancel.click();
        return active;
      });
      assert(running);
      assert.match(await page.innerText("[data-bm-status]"), /cancelled/);
      await page.fill("[data-bm-ch]", "2");
      await page.click("[data-bench-start]");
      await page.waitForSelector("[data-bm-copy]:enabled", {timeout: 25000});
      await page.click("[data-bm-details]");
      const report = await page.innerText("[data-bm-report]");
      await page.evaluate(() => Object.defineProperty(navigator, "clipboard", {
        configurable:true, value:{writeText: async () => { throw Error("Permission denied"); }}
      }));
      await page.click("[data-bm-copy]");
      assert.match(await page.innerText("[data-bm-status]"), /Clipboard unavailable/);
      assert(report.includes(family) && report.includes("simulated") && report.includes("2 ch"));
      await page.click("[data-bm-details]");
      assert(await page.isHidden("[data-bm-report]"));
      assert(await page.isDisabled("[data-bm-cancel]"));
      await page.keyboard.press("Escape");
    }
    await checkBenchmark("ARDUINO");
    await benchmark.click();
    await page.fill("[data-bm-ch]", "2");
    assert.equal(await page.locator("#app-root").evaluate(el => el.inert), false, "Benchmark must not block navigation");
    await page.click('[data-nav-op="step"]');
    await benchmark.click();
    assert.equal(await page.locator("[data-bm-ch]").count(), 1);
    assert.equal(await page.inputValue("[data-bm-ch]"), "2");
    await page.keyboard.press("Escape");
    await page.click('[data-nav-op="get"]');
    await page.click('[data-tool-btn="hardware"]');
    assert.equal(await page.locator("#app-root").evaluate(el => el.inert), true,
      "Firmware Manager must block a second workbench activation");
    assert.equal(await page.locator("[data-hw-check]").count(), 1);
    await page.keyboard.press("Escape");
    await page.waitForSelector("[data-hw-check]", {state: "detached"});
    assert.equal(await page.locator("#app-root").evaluate(el => el.inert), false);

    await page.check("[data-extra-arduinos]");
    const fault = page.locator("[data-bench-bar] [data-hw-fault]");
    assert.equal(await fault.count(), 1);
    await fault.selectOption("disconnected");
    assert.match(await page.innerText("[data-summary-hw-btn]"), /Check firmware/);
    await page.click('[data-tool-btn="hardware"]');
    await page.selectOption("#hw-port", {index:1});
    await page.click("[data-hw-check]");
    await page.waitForSelector("[data-hw-status].err-badge", {timeout:3000});
    assert.match(await page.innerText("[data-hw-status]"), /COM3.*disconnected/);
    await page.keyboard.press("Escape");
    await fault.selectOption("upload_failed");
    await page.click('[data-tool-btn="hardware"]');
    await page.click("[data-hw-upload]");
    await page.waitForSelector("[data-hw-status].err-badge");
    assert.match(await page.innerText("[data-hw-status]"), /failure/);
    await page.getByRole("button",{name:"OK",exact:true}).click();
    await page.keyboard.press("Escape");
    await fault.selectOption("missing_firmware");
    await page.click('[data-tool-btn="hardware"]');
    await page.click("[data-hw-upload]");
    await page.waitForSelector("[data-hw-status].ok-badge");
    assert.equal(await page.getAttribute("[role=progressbar]", "aria-valuenow"), "100");
    await page.getByRole("button",{name:"OK",exact:true}).click();
    await page.keyboard.press("Escape");
    assert.equal(await fault.inputValue(), "");

    await page.click('[data-plant-btn="solenoid_hysteresis"]');
    const schematicAfterSwitch = await page.getAttribute("[data-bench-schematic]", "src");

    // Switch device family to NI-DAQ via authentic desktop dropdown
    await page.selectOption("[data-family-select]", "nidaq");
    assert.equal(await page.getAttribute("[data-summary-hw-btn]", "href"), "https://www.ni.com/en-us/support/downloads/drivers/download.ni-daqmx.html");
    await fault.selectOption("driver_missing");
    await page.click("[data-virtual-diagnostics]");
    assert.equal(await page.getAttribute("[data-ni-drivers]", "href"), "https://www.ni.com/en-us/support/downloads/drivers/download.ni-daqmx.html");
    await page.click("[data-hw-check]");
    await page.waitForSelector("[data-hw-status].err-badge");
    await page.keyboard.press("Escape");
    await fault.selectOption("");
    await checkBenchmark("NIDAQ");
    const nidaqDeviceLabel = await page.locator("[data-device-select]").inputValue();
    const conditioningText = await page.locator("[data-bench-conditioning]").textContent();

    // Render interactive preview plot check inside Signal Generation view
    await page.click('[data-nav-op="send"]');
    await page.selectOption("[data-sd-preset]", "sine");
    await page.click("summary[aria-label='Show interactive signal preview']");
    await page.waitForSelector(".pydaq-plot-wrap canvas", { timeout: 5000 });
    const hasCanvasPlot = (await page.locator(".pydaq-plot-wrap canvas").count()) >= 1;

    // Enable the crosshair toggle first (matches the desktop checkable action)
    await page.locator("[data-plot-crosshair-btn]").first().click();
    // Trigger mousemove over plot canvas to verify crosshair readout
    const surface=page.locator(".pydaq-plot-wrap .u-over").first();
    await surface.hover();
    await page.waitForFunction(()=>document.querySelector("[data-plot-crosshair]")?.textContent.includes("x "));
    const crosshairText = await page.locator("[data-plot-crosshair]").first().textContent();
    const crosshairVisible = crosshairText.trim().length > 0;

    // Test PNG export data URL helper and legend toggle
    const pngDataUrlPrefix = await page.evaluate(() => {
      const c = document.querySelector(".pydaq-plot-wrap canvas");
      return c ? c.toDataURL("image/png").startsWith("data:image/png") : false;
    });
    const legendBtn = page.locator("[data-legend-toggle]").first();
    await legendBtn.click();
    const legendToggled = (await legendBtn.getAttribute("aria-pressed")) === "false";

    // Exercise the real component with a deterministic two-channel scan gap.
    const bundle = require("esbuild").buildSync({
      entryPoints: [require("node:path").resolve(__dirname, "../../virtual_lab/src/components/plot_canvas.ts")],
      bundle: true, write: false, format: "iife", globalName: "plotFixture",
    });
    await page.addScriptTag({ content: bundle.outputFiles[0].text });
    const readings = await page.evaluate(() => {
      const chart = new plotFixture.PydaqPlotCanvas({
        xLabel: "Time (s)", yLabel: "Voltage (V)", x: [0, .01, .02, .05, .06],
        series: [{label:"A0", data:[1,2,3,4,5]}, {label:"A1", data:[2,1,2,1,2]}],
      });
      document.body.append(chart.element);
      const status = () => chart.element.querySelector("[data-plot-statusbar]")?.textContent;
      const before = status();
      chart.setSeriesData([0, .002, .004], [[1,2,3],[4,5,6]]);
      chart.resetView();
      const after = status();
      chart.destroy();
      chart.element.remove();
      return [before, after];
    });
    assert.deepEqual(readings, ["Samples 5  ·  Period 10 ms  ·  Gaps 1", "Samples 3  ·  Period 2 ms  ·  Gaps 0"]);

    // Test compact layout (< 1150px)
    await page.setViewportSize({ width: 760, height: 480 });
    await page.waitForTimeout(100);
    const compact = await page.evaluate(() => {
      const summary = document.querySelector(".pydaq-summary-pane");
      return {
        compactSummaryHidden: getComputedStyle(summary).display === "none",
        compactNoOverflow: document.documentElement.scrollWidth <= window.innerWidth + 1,
      };
    });

    await page.setViewportSize({width:1360, height:800});
    await page.selectOption("[data-family-select]", "arduino");
    await page.click('[data-nav-op="get"]');
    await page.click('[data-plot-mode="off"]');
    await page.fill("[data-gd-dur]", "2.4");
    const previousRecording = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts);
    await page.fill("[data-gd-ts]", "-1");
    assert(await page.locator("[data-footer-cta]").isDisabled(), "Invalid timing disables acquisition instead of running a clamped session");
    const notice = page.locator("[data-footer-status]");
    assert.equal(await notice.getAttribute("role"), "alert");
    assert.match(await notice.innerText(), /Enter a sample period/);
    assert(await page.locator("[data-gd-ts]").evaluate(el => el === document.activeElement));
    assert.equal(await page.inputValue("[data-gd-dur]"), "2.4");
    await page.locator("[data-footer-cta]").evaluate(el => el.click());
    assert.deepEqual(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts), previousRecording);
    await page.fill("[data-gd-ts]", "0.02");
    await fault.selectOption("disconnected");
    await page.click("[data-footer-cta]");
    await page.waitForSelector('[data-footer-status][role="alert"]');
    assert.match(await notice.innerText(), /disconnected/i);
    await fault.selectOption("");
    assert(await page.evaluate(() => {
      const start = document.querySelector("[data-footer-cta]");
      start.click();
      const busy = start.disabled;
      start.click();
      return busy;
    }));
    await page.waitForSelector("[data-gd-inline-zip]");
    assert.match(await notice.innerText(), /121 samples/);
    await page.click('[data-nav-op="send"]');
    // The valid fixture has intermediate levels. Select a PWM output so
    // this verifies file replacement rather than the distinct D2 safety rule.
    await selectSinglePin(page.locator("[data-sd-picker]"), "D3 (PWM)");
    const signal = text => page.setInputFiles("[data-sd-file]", {
      name: text.includes("bad") ? "bad.csv" : "good.csv", mimeType:"text/csv", buffer:Buffer.from(text)
    });
    await signal("0\n1\n2");
    await page.waitForFunction(() => document.querySelector("[data-sd-path]").value === "good.csv");
    await page.waitForSelector("[data-footer-cta]:enabled");
    await page.setInputFiles("[data-sd-file]", []);
    assert.equal(await page.inputValue("[data-sd-path]"), "good.csv");
    await signal("0\nbad");
    await page.waitForSelector('[data-footer-status][role="alert"]');
    assert.equal(await page.inputValue("[data-sd-path]"), "bad.csv");
    assert(await page.isDisabled("[data-footer-cta]"), "An invalid replacement must not arm the old file");
    await signal("0\n1\n2");
    await page.waitForSelector("[data-footer-cta]:enabled");

    fs.writeFileSync(
      outPath,
      JSON.stringify(
        {
          pageErrors,
          ...palette,
          schematicAfterSwitch,
          nidaqDeviceLabel,
          conditioningText,
          hasCanvasPlot,
          crosshairVisible,
          pngDataUrlPrefix,
          legendToggled,
          ...compact,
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
