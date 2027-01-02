const selectSinglePin = require("./select_single_pin.cjs");
const checkDialogSize = require("./dialog_size.cjs");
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
    await page.click('[data-plant-btn="solenoid_hysteresis"]');
    const assert = require("node:assert/strict");
    assert.equal(Number(await page.inputValue("[data-gd-ts]")), .02);
    assert.equal(await page.locator('[data-gd-channels] input[value="A15"]').count(), 0);
    await page.check("[data-extra-arduinos]");
    await page.selectOption("[data-device-select]", {label:"Arduino Mega 2560 (COM3)"});
    await page.selectOption("[data-gd-adc]", "performance");
    await page.waitForSelector('[data-runtime-layer="1"], [data-runtime-layer="2"]', { timeout: 60000 });

    const timing = await page.evaluate(async () => JSON.parse((await window.__PYDAQ_VIRTUAL_LAB__.engineCall("run_get_data", {ts:.004})).artifacts["timing.json"]));
    assert.equal(timing.plant, "solenoid_hysteresis");
    assert.equal(timing.adc_profile, "performance");
    assert.match(timing.board, /COM3/);
    // Select Solenoid plant and open Digital Filter dialog
    await page.click('[data-plant-btn="solenoid_hysteresis"]');
    await page.fill("[data-gd-ts]", "0.004");
    await page.fill("[data-gd-dur]", "1.4");
    await page.click("[data-open-filter-dialog]");
    await page.waitForSelector("[data-filter-modal]", { timeout: 5000 });
    const bodeDialogOpened = true;
    const filterDialog = page.getByRole("dialog", {name:/Digital filter/});
    const geometry = await filterDialog.boundingBox();
    assert(Math.abs(geometry.width - 900) <= 45 && Math.abs(geometry.height - 710) <= 35);
    assert.equal(await page.inputValue("[data-filter-order]"), "10");
    assert.equal(await page.inputValue("[data-filter-cut1]"), "0.1");
    await filterDialog.locator(".pydaq-dialog-side [data-bode-plot] canvas").first().waitFor({timeout: 5000});
    assert.equal(await filterDialog.locator("[data-bode-plot] canvas").count(), 2);
    assert(await filterDialog.locator(".pydaq-dialog-side").evaluate(el =>
      el.clientHeight >= el.scrollHeight && el.clientWidth >= el.scrollWidth), "Preview must fit");
    assert.match(await filterDialog.innerText(), /FILTER RESPONSE[\s\S]*FIR\s*\/\s*11 taps[\s\S]*Nyquist frequency\s*125 Hz/);
    assert.deepEqual(await filterDialog.locator("[data-bode-plot] .legend-toggle").allTextContents(),["Magnitude","Phase"]);
    const geometryOf=async selector=>{
      const r=await filterDialog.locator(selector).boundingBox();
      return [r.x-geometry.x,r.y-geometry.y,r.width,r.height];
    };
    for(const [selector,expected] of [["[data-filter-kind]",[291,108,225,22]],["[data-filter-design]",[371,294,145,21]],
      ["[data-filter-order]",[374,339,142,26]],["[data-filter-mode]",[371,389,145,21]],["[data-filter-cut1]",[408,434,108,21]]]) {
      const actual=await geometryOf(selector);
      actual.forEach((v,i)=>assert(Math.abs(v-expected[i])<=3,`${selector}: ${actual} vs native ${expected}`));
    }
    const phaseRaster=await filterDialog.locator("[data-bode-plot] canvas").last().evaluate(c=>{
      const {width:w,height:h}=c,rgba=c.getContext("2d").getImageData(0,0,w,h).data;
      let longest=0,green=0;
      for(let x=0;x<w;x++){let run=0;for(let y=0;y<h;y++){
        const i=4*(y*w+x), r=rgba[i],g=rgba[i+1],b=rgba[i+2];
        const trace=(r<35&&g>50&&g<110&&Math.abs(g-b)<16) || (r<70&&g<100&&b>100&&b<170&&b-g>35);
        if(r<35&&g>50&&g<110&&Math.abs(g-b)<16)green++;
        run=trace?run+1:0;if(x>w*.32&&x<w*.5)longest=Math.max(longest,run);
      }}
      return {longest,green};
    });
    assert(phaseRaster.green>150&&phaseRaster.longest<35,
      "The desktop phase is green and actually breaks at wrapped/undefined samples: "+JSON.stringify(phaseRaster));
    await page.fill("[data-filter-cut1]", "125");
    assert.equal(await filterDialog.locator("[data-bode-plot] canvas").count(), 0);
    assert(await page.isDisabled("[data-filter-apply]"), "Cutoff at Nyquist");
    await page.selectOption("[data-filter-mode]", "bandpass");
    await page.fill("[data-filter-cut1]", "10");
    await page.fill("[data-filter-cut2]", "5");
    assert(await page.isDisabled("[data-filter-apply]"), "Reversed cutoff limits");
    await page.selectOption("[data-filter-mode]", "highpass");
    await page.fill("[data-filter-order]", "9");
    assert(await page.isDisabled("[data-filter-apply]"), "Odd highpass FIR order");
    await page.selectOption("[data-filter-kind]", "iir");
    assert.equal(await page.inputValue("[data-filter-order]"), "2");
    assert.equal(await page.inputValue("[data-filter-design]"), "Chebyshev Type I");
    for (const [filter, ripple, attenuation] of [
      ["Chebyshev Type I", true, false], ["Chebyshev Type II", false, true],
      ["Butterworth", false, false], ["Elliptic", true, true],
    ]) {
      await page.selectOption("[data-filter-design]",filter);
      const rp=page.locator("[data-filter-rp]"),rs=page.locator("[data-filter-rs]");
      assert(await rp.isVisible() && await rs.isVisible(), `${filter}: both released IIR fields remain laid out`);
      assert.equal(await rp.isEnabled(),ripple,`${filter}: passband ripple`);
      assert.equal(await rs.isEnabled(),attenuation,`${filter}: stopband attenuation`);
    }
    await page.keyboard.press("Escape");
    await page.click("[data-open-filter-dialog]");
    assert.equal(await page.inputValue("[data-filter-mode]"), "lowpass");

    await page.selectOption("[data-filter-kind]", "fir");
    await page.fill("[data-filter-cut1]", "20");
    await page.waitForSelector("[data-bode-plot] canvas", { timeout: 45000 });
    await filterDialog.locator(".filter-scale-options > summary").click();
    await page.click('[data-bode-scale="db"]');
    assert.equal(await page.getAttribute('[data-bode-scale="db"]', "aria-pressed"), "true");
    await page.click('[data-bode-scale="linear"]');
    const bodeToggledLinear = (await page.getAttribute('[data-bode-scale="linear"]', "aria-pressed")) === "true";
    await page.click("[data-filter-apply]");

    // Verify full Arduino pin set (A0..A15) is exposed
    const fullPinsPresent = (await page.locator('[data-gd-channels] input[value="A15"]').count()) === 1;

    // Run filtered Data Acquisition on Solenoid (default Plot data = Real time)
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-gd-stats]", { state:"attached",timeout:45000 });
    await checkDialogSize(page, "[data-gd-stats]", 960, 560);
    const statsText = await page.locator("[data-gd-stats]").textContent();
    const filterStatsVisible = statsText.includes("Ripple std reduced") || statsText.includes("Filtered std");
    const gdStreamStopPresent = (await page.locator("[data-stream-stop]").count()) >= 1;
    const response = page.getByRole("dialog", {name: /Frequency Response/});
    await page.waitForSelector("[data-stream-stop]:disabled");
    assert.equal(await response.count(), 0, "The finished acquisition plot stays first until closed");
    await page.getByRole("button",{name:"More plot options"}).click();
    assert(await page.isVisible("[data-gd-stats]"));
    await page.keyboard.press("Escape");
    await response.waitFor({ timeout: 6000 });
    assert.equal(await response.locator("canvas").count(), 4);
    assert.equal(await response.locator(".pydaq-multiplot-toolbar").count(), 1, "One toolbar controls all four released panels");
    assert.equal(await response.locator(".pydaq-plot-toolbar").count(), 0, "No duplicate per-panel controls");
    const roles = response.locator("[data-bode-plot] .pydaq-plot-panel");
    assert.deepEqual(await roles.evaluateAll(panels=>panels.map(panel=>panel.getAttribute("aria-label"))),
      ["Original signal — Magnitude (%)","Filtered signal — Magnitude (%)","Filter response — Gain","Phase (°)"]);
    const dbButton=response.locator(".pydaq-multiplot-toolbar").getByRole("button",{name:"dB",exact:true});
    await dbButton.click();
    assert.match(await roles.first().getAttribute("aria-label"), /Magnitude \(dB\)/);
    assert.equal(await roles.nth(2).getAttribute("aria-label"), "Filter response — Gain (dB)");
    assert.equal(await roles.nth(3).getAttribute("aria-label"), "Phase (°)", "dB never changes the phase axis");
    await dbButton.click();
    assert.equal(await roles.first().getAttribute("aria-label"), "Original signal — Magnitude (%)");
    await page.keyboard.press("Escape");
    await response.waitFor({state:"detached"});
    assert.equal(await page.locator("[data-gd-stats]").count(), 0);

    await page.click("[data-open-filter-dialog]");
    await page.selectOption("[data-filter-kind]", "iir");
    await page.fill("[data-filter-cut1]", "15");
    await page.waitForSelector("[data-bode-plot] canvas");
    await page.check('[data-filter-plot="no"]');
    await page.click("[data-filter-apply]");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-gd-plot] canvas");
    await page.waitForSelector("[data-stream-stop]:disabled");
    await page.getByRole("button",{name:"More plot options"}).click();
    assert.match(await page.innerText("[data-gd-stats]"), /Ripple std reduced/);
    assert.equal(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().filterConfig.kind), "iir");
    assert.equal(await response.count(), 0);
    const [filteredFile] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", {name:"Export ZIP",exact:true}).click()]);
    await filteredFile.saveAs(outPath + ".iir.zip");
    await page.keyboard.press("Escape");

    const artifacts = () => page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts);
    await page.click("[data-gd-channels] summary");
    await page.check('[data-gd-channels] input[value="A1"]');
    await page.click("[data-gd-channels] summary");
    await page.fill("[data-gd-dur]", "2");
    await page.click("[data-footer-cta]");
    await page.click("[data-stream-stop]");
    await page.waitForFunction(()=>document.querySelector("[data-gd-stream-msg]")?.textContent.startsWith("Stopped at sample"));
    const stoppedAt = Number((await page.innerText("[data-gd-stream-msg]")).match(/sample (\d+)/)[1]);
    assert(stoppedAt >= 2 && stoppedAt < 500);
    const partial = await artifacts();
    assert.equal(JSON.parse(partial["timing.json"]).samples, stoppedAt);
    assert.equal(JSON.parse(partial["timing.json"]).complete, false);
    const times = partial["time.dat"].trim().split("\n").map(row => Number(row.split(/\s+/)[0]));
    assert.equal(times.length, stoppedAt);
    assert(times.every((value, i) => !i || value > times[i-1]));
    for (const name of ["data.dat", "data_filtered.dat"]) {
      const rows = partial[name].trim().split("\n");
      assert.equal(rows.length, stoppedAt);
      assert(rows.every(row => row.split(/\s+/).length === 2));
    }
    await page.getByRole("button",{name:"More plot options"}).click();
    assert.match(await page.innerText("[data-gd-stats]"), new RegExp("Samples: " + stoppedAt + " "));
    await page.keyboard.press("Escape");
    assert.deepEqual(await artifacts(), partial);
    await page.check("[data-gd-filter-off]");
    for (const mode of ["off", "end", "realtime"]) {
      await page.click(`[data-plot-mode="${mode}"]`);
      await page.click("[data-footer-cta]");
      await page.waitForSelector("[data-gd-stats]",{state:"attached"});
      assert.equal(await page.locator("[data-gd-plot] canvas").count(), mode === "off" ? 0 : 1);
      if (mode === "realtime") {
        await page.waitForFunction(()=>/Streaming sample [1-9]/.test(document.querySelector("[data-gd-stream-msg]")?.textContent||""));
        await page.click("[data-stream-stop]");
        await page.waitForFunction(()=>document.querySelector("[data-gd-stream-msg]")?.textContent.startsWith("Stopped at sample"));
      }
      if (mode !== "off") await page.keyboard.press("Escape");
      const files = await artifacts();
      assert.equal("data_filtered.dat" in files, false);
      const count = files["data.dat"].trim().split("\n").length;
      assert.equal(JSON.parse(files["timing.json"]).samples, count);
      if (mode === "realtime") assert(count < 500);
      else assert.equal(count, 501);
    }

    // Signal Generation view (output-only plot matching desktop PYDAQ, no Measured AI0)
    await page.click('[data-nav-op="send"]');
    assert.equal(await page.inputValue("[data-sd-preset]"),"file");
    assert.equal(await page.innerText("[data-sd-ch-summary]"),"D2 (PWM)");
    const channels=await page.locator("[data-sd-ch-summary]").boundingBox();
    const source=await page.locator("[data-sd-preset]").boundingBox();
    assert(Math.abs(channels.y-source.y)<2 && channels.height<=40);
    assert(await page.isHidden("[data-sd-duration]") && !await page.isVisible("[data-sd-configure]"));
    const chooseOutputs=async names=>{
      await page.click("[data-sd-ch-summary]");
      for(const c of await page.locator("[data-sd-channel]").all()) {
        const name=await c.inputValue(); await c.setChecked(names.includes(name));
      }
      await page.keyboard.press("Escape");
      assert.equal(await page.innerText("[data-sd-ch-summary]"), names.join(", "));
    };
    await chooseOutputs(["D9 (PWM)"]);
    assert.deepEqual(await page.locator("[data-sd-preset] > option").evaluateAll(items => items.map(o => o.value)),
      ["file", "prbs", "aprbs", "multisine", "chirp", "band_limited_noise", "ternary", "double_pulse", "sine", "square"]);
    for (const [source, field, value] of [
      ["prbs","bits","5"], ["aprbs","seed","102"], ["multisine","seed","103"],
      ["chirp","amplitude","0.4"], ["band_limited_noise","seed","105"], ["ternary","seed","106"],
      ["double_pulse","base","2.4"], ["square","duty","35"], ["sine","phase","30"]
    ]) {
      await page.selectOption("[data-sd-preset]", source);
      const input = page.locator(`[data-source-field="${field}"]`);
      await page.click("[data-sd-configure]");
      const initial = await input.inputValue();
      if(source==="aprbs"){
        const hold=page.locator('[data-source-field="min_hold"]');
        const initial=await hold.inputValue();
        assert.match(initial,/^-?\d+\.\d{9}$/,"Qt exposes nine decimal places, not raw binary tails");
        await hold.press("ArrowUp");assert.equal(await hold.inputValue(),(Number(initial)+1).toFixed(9));
        await hold.press("ArrowDown");assert.equal(await hold.inputValue(),initial);
      }
      await input.fill(value);
      await page.keyboard.press("Escape");
      await page.click("[data-sd-configure]");
      assert.equal(await input.inputValue(), initial);
      await input.fill(value);
      // A valid edit must refresh the draft without an explicit preview action.
      await page.waitForSelector("[data-source-chart] canvas", {timeout:3000});
      await page.click("[data-source-apply]");
      await page.waitForSelector("[data-source-apply]", {state:"detached", timeout:3000});
      await page.click("[data-sd-configure]");
      assert.equal(Number(await input.inputValue()),Number(value));
      await page.keyboard.press("Escape");
    }
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-sd-result] canvas", { timeout: 20000 });
    await checkDialogSize(page, "[data-sd-result]", 960, 560);
    const sendDataRan = true;
    const sdResultText = (await page.locator("[data-sd-result]").textContent()) || "";
    const sendDataOutputOnly =
      sdResultText.includes("Sent Data - (") &&
      !sdResultText.includes("Measured AI0") &&
      !sdResultText.includes("Applied vs Measured");
    const sdStreamStopPresent = (await page.locator("[data-stream-stop]").count()) >= 1;
    await page.click("[data-stream-stop]");
    await page.waitForFunction(()=>document.querySelector("[data-sd-stream-msg]")?.textContent.startsWith("Stopped at sample"));
    const sent = Number((await page.innerText("[data-sd-stream-msg]")).match(/sample (\d+)/)[1]);
    for (const file of ["input.dat", "output.dat", "time.dat"]) {
      assert.equal((await artifacts())[file].trim().split("\n").length, sent);
    }
    assert(await page.locator('[data-sd-result] [aria-label="PWM (0–255)"]').count());
    await page.keyboard.press("Escape");

    await page.click('[data-plot-mode="end"]');
    await chooseOutputs(["D9 (PWM)", "D22"]);
    await page.setInputFiles("[data-sd-file]", {
      name:"one.dat", mimeType:"text/plain", buffer:Buffer.from("1\n4\n3\n")
    });
    await page.waitForFunction(() => document.querySelector("[data-sd-path]").value === "one.dat");
    await page.getByText(/D22 does not support PWM on MEGA/i).first().waitFor();
    assert(await page.locator("[data-footer-cta]").isDisabled());
    assert.equal(await page.locator("[data-sd-result] canvas").count(), 0);
    await page.setInputFiles("[data-sd-file]", {
      name:"two.csv", mimeType:"text/csv", buffer:Buffer.from("1,5\n2,0\n3,0\n")
    });
    await page.waitForFunction(() => document.querySelector("[data-sd-path]").value === "two.csv");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-sd-result] canvas");
    assert.equal(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["input.dat"]), "1,5\n2,0\n3,0\n");
    await page.keyboard.press("Escape");
    for (const family of ["arduino", "nidaq"]) {
      await page.selectOption("[data-family-select]", family);
      if (family === "nidaq") {
        await page.selectOption("[data-device-select]", {label:"USB-6211 (Dev2)"});
        // The reference defaults to 0–5 V; this recording exercises bipolar output.
        await page.getByLabel("Minimum voltage (V)", {exact: true}).fill("-10");
        await page.getByLabel("Maximum voltage (V)", {exact: true}).fill("10");
      }
      await chooseOutputs([family === "arduino" ? "D9 (PWM)" : "Dev2/ao0"]);
      await page.setInputFiles("[data-sd-file]", {
        name:family + ".dat", mimeType:"text/plain", buffer:Buffer.from(family === "arduino" ? "0\n5\n1.003\n2\n3\n" : "-10\n10\n1.003\n2\n3\n")
      });
      await page.waitForFunction(f => document.querySelector("[data-sd-path]").value === f + ".dat", family);
      for (const mode of ["end","off","realtime"]) {
        await page.click(`[data-plot-mode="${mode}"]`);
        await page.click("[data-footer-cta]", {timeout:3000});
        if (mode === "off") {
          await page.waitForSelector("[data-sd-complete]", {timeout:3000});
          assert.equal(await page.locator("[data-sd-result]").count(), 0);
        } else {
          await page.waitForSelector("[data-sd-result] canvas");
          assert.match(await page.innerText("[data-sd-result]"), /Requested/);
          if (mode === "realtime") await page.waitForSelector("[data-stream-stop]:disabled");
          await page.keyboard.press("Escape");
        }
        const values = (await artifacts())["input.dat"].trim().split("\n").map(Number);
        assert.equal(values.length, 5);
        assert.deepEqual(values.slice(0,2), family === "arduino" ? [0,5] : [-10,10]);
      }
    }
    await page.selectOption("[data-family-select]", "arduino");
    // Step Response + Ziegler-Nichols on RC Network
    await page.click('[data-plant-btn="rc_two_stage"]');
    await page.selectOption('[data-jack="primary"]', "A0"); // Use the delayed second stage for tuning.
    await page.click('[data-nav-op="step"]');
    await page.fill("[data-sr-ts]", "0.05");
    await page.fill("[data-sr-dur]", "6.0");
    await page.selectOption('[data-jack="actuator"]', "D9");
    await selectSinglePin(page.locator("[data-sr-out]"), "D9 (PWM)");
    await page.selectOption("[data-sr-stimulus]", "aprbs");
    await page.click("[data-sr-waveform-editor]");
    await page.waitForSelector("[data-source-chart] canvas", {timeout:3000});
    assert.equal(await page.locator("[data-source-chart] canvas").count(), 2);
    assert.equal(await page.inputValue('[data-source-field="seed"]'), "101");
    await page.fill('[data-source-field="seed"]', "211");
    await page.click("[data-source-apply]");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-sr-stream-msg]");
    assert.match(await page.innerText('[role="dialog"]'), /Open-Loop Experiment/);
    assert.equal(await page.locator("[data-zn-table]").count(), 0);
    await page.keyboard.press("Escape");
    await page.selectOption("[data-sr-stimulus]", "step");
    assert(!(await page.locator("[data-sr-ufinal]").isVisible()));
    await page.check("[data-sr-pid-yes]");
    await page.click("[data-footer-cta]");
    await page.waitForFunction(()=>/Streaming sample [1-9]/.test(document.querySelector("[data-sr-stream-msg]")?.textContent ?? ""));
    await page.click("[data-stream-stop]");
    await page.waitForFunction(()=>document.querySelector("[data-sr-stream-msg]")?.textContent.startsWith("Stopped at sample"));
    assert.equal(await page.locator("[data-zn-table]").count(), 0);
    assert.equal(JSON.parse((await artifacts())["timing.json"]).complete, false);
    await page.keyboard.press("Escape");
    await page.evaluate(async () => {
      try {
        await window.__PYDAQ_VIRTUAL_LAB__.engineCall("design_auto_prbs", {use_last_step:true});
      } catch (e) {
        if (String(e).includes("Step Response")) return;
        throw e;
      }
      throw Error("Stopped step reused");
    });
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-zn-table]", { timeout: 20000 });
    await checkDialogSize(page, "[data-zn-table]", 960, 560);
    assert(await page.isDisabled("[data-stream-stop]"));
    const stepRecord = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().lastStep);
    assert(stepRecord.zn.L > 0 && stepRecord.zn.tau > 0);
    assert.match(await page.innerText("[data-step-settling]"), /Settling/);
    const reused = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.engineCall("design_auto_prbs",
      {ts:.05, use_last_step:true}));
    assert.deepEqual(reused.step_probe.output, stepRecord.output);
    assert.equal(reused.step_probe.step_time_s,stepRecord.step_time_s);
    assert.match(await page.evaluate(async()=>{
      try {await window.__PYDAQ_VIRTUAL_LAB__.engineCall("design_auto_prbs",{ts:.05,input_channel:"A3",use_last_step:true});}
      catch(error){return String(error);}return "";
    }),/does not match/);
    const stepZnVisible = true;
    assert.ok((await page.locator("body").innerText()).includes("Ziegler–Nichols tangent"));
    const znKp = await page.locator("[data-zn-kp]").textContent();

    fs.writeFileSync(
      outPath,
      JSON.stringify(
        {
          pageErrors,
          fullPinsPresent,
          bodeDialogOpened,
          bodeToggledLinear,
          filterStatsVisible,
          gdStreamStopPresent,
          sendDataRan,
          sendDataOutputOnly,
          sdStreamStopPresent,
          stepZnVisible,
          znKp,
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
