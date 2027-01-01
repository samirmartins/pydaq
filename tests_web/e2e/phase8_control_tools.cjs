const checkDialogSize = require("./dialog_size.cjs");
const assert = require("node:assert/strict");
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
    await page.waitForSelector('[data-runtime-layer="1"], [data-runtime-layer="2"]', { timeout: 90000 });

    await page.click('[data-plant-btn="solenoid_hysteresis"]');
    for (const op of ["pid", "lqr", "ddc", "send"]) {
      await page.click(`[data-nav-op="${op}"]`);
      const input = page.locator(`[data-${op === "send" ? "sd" : op}-ts]`);
      if (Number(await input.inputValue()) !== .02) throw Error(op + " Solenoid sample period");
    }

    // 1. Live Interactive PID Control on DC Motor (System 2) + online retune + pause
    await page.click('[data-plant-btn="dc_motor"]');
    await page.click('[data-nav-op="pid"]');
    assert.equal(await page.inputValue("[data-pid-type]"),"P");
    assert.equal(Number(await page.inputValue("[data-pid-kp]")),1);
    assert(await page.isDisabled("[data-pid-ki]") && await page.isDisabled("[data-pid-kd]"));
    await page.selectOption("[data-pid-unit]","Other");
    await page.fill("[data-pid-custom-unit]","Pressure (kPa)");
    await page.fill("[data-pid-uv]","2*x+5"); await page.fill("[data-pid-vu]","(x-5)/2");
    await page.selectOption("[data-pid-unit]","Temperature (°C)");
    assert(!(await page.isVisible("[data-pid-custom-unit]")) && await page.isVisible("[data-pid-uv]"));
    await page.selectOption("[data-pid-unit]","Voltage (V)");
    assert(!(await page.isVisible("[data-pid-uv]")));
    await page.check('[data-save-radio="no"]');
    const downloads = [];
    page.on("download", item => downloads.push(item));
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-pid-results] canvas", { timeout: 30000 });
    await checkDialogSize(page, "[data-pid-results]", 1140, 700);
    const pidPlots = await page.locator("[data-pid-results] canvas").count();
    const live = page.locator("[role=dialog]:has([data-pid-results])");
    assert.deepEqual(await live.locator("[data-pid-live-controls] label").allTextContents(),
      ["Controller type","Kp","Ki","Kd","Setpoint","Disturbance"]);
    assert.deepEqual(await live.locator(".pydaq-plot-legend button").allTextContents(),["Output","Setpoint","Error","u(t)"]);
    assert.deepEqual(await live.locator(".pydaq-dialog-footer-actions button:visible").allTextContents(),["Stop","Close"]);
    assert.match(await live.locator(".pydaq-dialog-footer-left").innerText(),/Stop pauses the loop/);
    const positions=await live.evaluate(el=>{
      const area=el.querySelector(".pydaq-dialog-main"), side=el.querySelector(".pydaq-dialog-side");
      return [area.scrollHeight-area.clientHeight,side.clientWidth/el.clientWidth,el.querySelectorAll(".pydaq-plot-toolbar").length];
    });
    assert(positions[0]<=1 && positions[1]>.36 && positions[1]<.43 && positions[2]===0,JSON.stringify(positions));
    await page.selectOption("[data-pid-live-type]", "PD", {timeout: 2000});
    if (!(await page.isDisabled("[data-pid-live-ki]")) || await page.isDisabled("[data-pid-live-kd]")) throw Error("Invalid PD gains");
    await page.fill("[data-pid-live-sp]", "3.2");
    await page.fill("[data-pid-live-dist]", "0.3");
    await page.click("[data-pid-live-apply]");
    await page.waitForFunction(
      () => (document.querySelector("[data-pid-live-msg]")?.textContent || "").includes("Applied"),
      null,
      { timeout: 10000 },
    );
    const pidLiveApplied = true;
    const toggle = page.locator("[data-pid-live-toggle]");
    assert.equal(await toggle.innerText(), "Stop");
    assert.match(await page.innerText("[data-pid-equation]"), /s/);
    await page.fill("[data-pid-live-sp]", "1000");
    await page.click("[data-pid-live-apply]");
    await page.waitForSelector("[data-pid-live-sat]", {timeout: 3000});
    await toggle.click();
    assert.equal(await toggle.innerText(), "Start");
    const cycles = async () => Number(await page.getAttribute("[data-pid-results]", "data-cycles"));
    const stopped = await cycles();
    await page.waitForTimeout(300);
    assert.equal(await cycles(), stopped);
    await toggle.click();
    await page.waitForFunction(n => Number(document.querySelector("[data-pid-results]").dataset.cycles) > n, stopped);
    await page.click("[data-pid-close]");
    assert.equal(downloads.length, 0);
    await page.click('[data-pid-mode="simulation"]');
    assert(!(await page.isVisible("[data-pid-in]")));
    assert.equal(await page.inputValue("[data-pid-num]"), "1");
    assert.equal(await page.inputValue("[data-pid-den]"), "1*s+0.2");
    await page.fill("[data-pid-num]", "2");
    await page.fill("[data-pid-den]", "s+1");
    await page.check('[data-save-radio="yes"]');
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-pid-results]");
    assert.equal(await page.innerText("[data-pid-close]"), "Save and close");
    const [pidFile] = await Promise.all([page.waitForEvent("download"), page.click("[data-pid-close]")]);
    assert.match(pidFile.suggestedFilename(), /^pid_control_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
    await page.waitForSelector("[data-pid-results]", {state:"detached"});
    await page.check('[data-save-radio="no"]');

    // 2. LQR Control with Riccati solver in Matrices dialog on RC Network (System 1)
    await page.click('[data-plant-btn="rc_two_stage"]');
    await page.click('[data-nav-op="lqr"]');
    assert(await page.isDisabled("[data-footer-cta]"), "LQR must not start before matrices are applied");
    assert.equal(await page.locator("[data-save-path]").count(),1);
    assert(await page.isDisabled("[data-save-path]") && await page.isDisabled("[data-browse-path]"));
    await page.check('[data-save-radio="yes"]');await page.fill("[data-save-path]","lqr-session");
    assert.match(await page.innerText("[data-summary-list]"),/lqr-session/);
    await page.check('[data-save-radio="no"]');
    assert.match(await page.innerText("[data-footer-status]"), /Define the system and LQR matrices/);
    await page.click("[data-lqr-edit-matrices]");
    await page.waitForSelector("[data-lqr-stability]", { timeout: 30000 });
    const lqrStable = (await page.locator("[data-lqr-stability]").textContent()).includes("Stable");
    const matrices = page.locator("[data-lqr-matrices-modal]");
    assert.equal(await page.inputValue("[data-lqr-m]"), "2");
    assert.equal(await page.locator("[data-mat=D]").count(), 4);
    assert.equal(await page.locator("[data-mat=C]").count(), 4);
    const gain = await page.innerText("[data-lqr-gain]");
    await page.fill("[data-mat=R]", "-1");
    await page.getByText("R must be positive definite.", {exact:false}).waitFor({timeout:3000});
    assert(await page.isDisabled("[data-lqr-apply-matrices]"));
    await page.keyboard.press("Escape");
    await page.click("[data-lqr-edit-matrices]");
    assert.equal(await page.innerText("[data-lqr-gain]"), gain);
    await page.fill("[data-mat=R]", "2");
    await page.waitForFunction(old => document.querySelector("[data-lqr-gain]")?.innerText !== old &&
      !!document.querySelector("[data-lqr-stability]"), gain);
    await page.keyboard.press("Escape");
    await page.click('[data-lqr-mode="simulation"]');
    assert.match(await page.innerText("[data-summary-list]"),/PWM.*0[–-]5 V/);
    assert(!(await page.isVisible('[data-plot-mode="realtime"]')));
    assert(await page.getByLabel("Arduino PWM (0-5 V limit)").isChecked());
    assert(!(await page.isVisible("[data-lqr-in]")));
    await page.getByLabel("Free (No limits)").check();
    assert(await page.getByLabel("Free (No limits)").isChecked());
    await page.click("[data-lqr-edit-matrices]");
    await page.fill("[data-lqr-m]", "2");
    await page.press("[data-lqr-m]", "Tab");
    await page.waitForSelector("[data-lqr-stability]");
    assert.deepEqual(await matrices.locator("[data-mat=B]").evaluateAll(cells => cells.map(c => c.value === "" ? NaN : Number(c.value))),
      [.009882, .000948, .000654, .125858]);
    assert.equal(await matrices.locator("[data-mat=R]").count(), 4);
    assert.equal((await page.innerText("[data-lqr-gain]")).split("\n").length, 2);
    await page.keyboard.press("Escape");
    await page.click('[data-lqr-mode="hardware"]');
    await page.click("[data-lqr-edit-matrices]");
    assert.equal(await page.inputValue("[data-lqr-m]"), "2");
    await page.click("[data-lqr-apply-matrices]");
    assert(await page.isDisabled("[data-footer-cta]"), "A two-input controller cannot start when only one output channel is selected");
    await page.click("[data-lqr-edit-matrices]");
    await page.fill("[data-lqr-m]","1"); await page.press("[data-lqr-m]","Tab");
    await page.fill('[data-mat="D"][data-r="0"]', "0.1", {timeout: 2000});

    await page.click("[data-lqr-apply-matrices]");
    await page.check("[data-lqr-ref-yes]");
    await page.click("[data-lqr-edit-ref]");
    await page.fill('[data-xref="1"]', "1.75");
    await page.click('[data-ref-tab="file"]');
    await page.click('[data-ref-tab="manual"]');
    assert.equal(await page.inputValue('[data-xref="1"]'), "1.75");
    await page.click('[data-ref-tab="file"]');
    const applyRef = page.getByRole("button", {name:"Apply reference"});
    const upload = (selector, data) => page.setInputFiles(selector, {
      name:"signals.csv", mimeType:"text/csv", buffer:Buffer.from(data)
    });
    assert(await applyRef.isDisabled());
    await upload("[data-lqr-ref-file]", "1,2\n1");
    await page.getByText(/Invalid trajectory/).waitFor({timeout:2000});
    assert(await applyRef.isDisabled());
    await upload("[data-lqr-ref-file]", "1,2");
    await page.getByText("Loaded a fixed reference.", {exact:true}).waitFor();
    assert(await applyRef.isEnabled());
    await upload("[data-lqr-eq-file]", "0.1\n0.2");
    await page.getByText("Loaded 2 trajectory samples.").waitFor();
    await upload("[data-lqr-ref-file]", "1,2\n3,4\n5,6");
    await page.getByText(/Different trajectory lengths/).waitFor();
    assert(await applyRef.isEnabled());
    await page.click("[data-lqr-clear-eq]");
    assert(await applyRef.isEnabled());

    await page.setInputFiles("[data-lqr-ref-file]", {
      name:"trajectory.csv", mimeType:"text/csv", buffer:Buffer.from("1,2,0.1\n2,2,0.2\n2,3,0.4\n")
    });
    await page.getByText("Loaded 3 trajectory samples.").waitFor({timeout:3000});
    await page.getByRole("button", {name:"Apply reference"}).click();
    assert(Math.abs(Number(await page.inputValue("[data-lqr-dur]")) -
                    3 * Number(await page.inputValue("[data-lqr-ts]"))) < 1e-9);
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-lqr-results] canvas", { timeout: 30000 });
    await checkDialogSize(page, "[data-lqr-results]", 960, 440);
    const lqrPlots = await page.locator("[data-lqr-results] canvas").count();
    const labels = () => page.locator("[data-lqr-results] .legend-toggle").allTextContents();
    assert.deepEqual(await labels(), ["State (x1)", "State (x2)", "Control (u1)"]);
    const lqrWindow=page.locator("[data-lqr-results]");
    assert.equal(await lqrWindow.locator("[data-mp-reset]").count(), 1);
    await lqrWindow.locator('[data-mp-win="10"]').click();
    assert.equal(await lqrWindow.locator('[data-mp-win="10"]').getAttribute("aria-pressed"),"true");
    await lqrWindow.locator("[data-mp-crosshair]").click();
    assert.equal(await lqrWindow.locator("[data-mp-crosshair]").getAttribute("aria-pressed"),"true");
    assert.equal(await lqrWindow.locator("[data-mp-png]").count(),1);
    await page.waitForSelector('[data-lqr-results][data-shown="4"]', {timeout:3000});
    await page.getByRole("button",{name:"More plot options"}).click();
    const [lqrFile] = await Promise.all([page.waitForEvent("download"), page.click("[data-lqr-export]")]);
    await lqrFile.saveAs(outPath + ".lqr.zip");
    await page.keyboard.press("Escape");

    await page.click('[data-plant-btn="solenoid_hysteresis"]');
    await page.click('[data-lqr-mode="hardware"]');
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-lqr-results] canvas");
    if (await page.locator("[data-lqr-results] canvas").count() !== 2) throw Error("Missing Solenoid plots");
    await page.waitForFunction(()=>Number(document.querySelector("[data-lqr-results]")?.dataset.shown)>=1);
    const physical = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().physical);
    if (!physical.some(v => Number.isFinite(v) && v !== 0)) throw Error("Solenoid state did not change");
    await page.keyboard.press("Escape");

    await page.click('[data-lqr-mode="simulation"]');
    await page.check('[data-lqr-axis="y"]');
    await page.check('[data-lqr-axis="e"]');
    await page.click("[data-lqr-playback] summary");await page.click('[data-plot-mode="end"]');
    await page.click("[data-footer-cta]");
    await page.waitForSelector('[data-lqr-results][data-shown="4"]');
    assert((await labels()).some(label => label.includes("y2")));
    await page.keyboard.press("Escape");
    await page.click("[data-lqr-playback] summary");await page.click('[data-plot-mode="realtime"]');
    await page.check("[data-lqr-ref-no]");
    // A three-sample trajectory may finish between physical input frames.
    // Use a long enough real session to exercise intentional interruption.
    await page.fill("[data-lqr-dur]","1");
    await page.click("[data-footer-cta]");
    await page.waitForFunction(()=>Number(document.querySelector("[data-lqr-results]")?.dataset.shown)>=2);
    await page.click("[data-stream-stop]");
    const shown = Number(await page.getAttribute("[data-lqr-results]", "data-shown"));
    assert(shown >= 2 && shown < 1000);
    await page.getByRole("button",{name:"More plot options"}).click();
    const [prefix] = await Promise.all([page.waitForEvent("download"), page.click("[data-lqr-export]")]);
    await prefix.saveAs(outPath + ".partial.zip");
    fs.writeFileSync(outPath + ".count", String(shown));
    await page.keyboard.press("Escape");

    // 3. DDC NCbT 2-tab cycle
    await page.click('[data-plant-btn="rc_two_stage"]');
    await page.click('[data-nav-op="ddc"]');
    await page.click('[data-ddc-mode="simulation"]');
    const startCycle = async () => {
      const idle = page.locator('[data-ddc-phase="idle"]');
      await idle.waitFor({timeout:3000});
      assert.match(await idle.innerText(), /Ready to start/);
      assert(await page.isDisabled("[data-stream-stop]"));
      assert(await page.isDisabled("[data-ddc-export]"));
      await page.getByRole("button", {name:"Start complete cycle", exact:true}).click();
    };
    await page.click("[data-footer-cta]");
    await page.locator('[data-ddc-phase="idle"] canvas').waitFor({timeout:3000});
    assert.equal(await page.inputValue("[data-ddc-session-duration]",{timeout:2000}), "4.33");
    const work = page.locator(".ddc-cycle-window");
    assert.equal(await work.locator(".pydaq-multiplot-toolbar").count(),0);
    assert.deepEqual(await work.locator(".ddc-inspector fieldset:visible legend").allTextContents(),["Excitation","Control limits","Collection indicators"]);
    assert.equal(await work.locator("[data-ddc-percent]").innerText(),"0%");
    assert(await work.locator("[data-ddc-summary]").evaluate(el=>el.getBoundingClientRect().bottom<=el.closest("[role=dialog]").querySelector(".pydaq-dialog-footer").getBoundingClientRect().top));

    assert.equal(await page.inputValue("[data-ddc-session-umax]"), "5");
    await page.fill("[data-ddc-session-umin]","1");
    assert(await page.isDisabled("[data-ddc-start]"));
    assert.match(await page.innerText("[data-ddc-stream-msg]"),/safe output/);
    await page.fill("[data-ddc-session-umin]","0");
    assert(await page.isEnabled("[data-ddc-start]"));
    await page.click('[data-ddc-tab="control"]');
    assert.equal(await page.inputValue("[data-ddc-session-control-time]"),"2");
    assert.equal(await page.innerText("[data-ddc-status]"),"Not estimated");
    assert.equal(await page.innerText("[data-ddc-used]"),"0");
    assert.equal(await page.innerText("[data-ddc-elapsed]"),"0.00000 s");
    await page.fill("[data-ddc-session-sp]","3");
    await page.click("[data-ddc-apply-sp]");
    assert.match(await page.innerText("[data-ddc-stream-msg]"),/next run/);
    assert.equal(await page.locator('[data-ddc-phase="idle"] canvas').count(), 2);
    assert.deepEqual(await page.locator('[data-ddc-plot] .legend-toggle').allTextContents(), ["Reference", "Measurement", "Control u"]);
    await page.keyboard.press("Escape");
    const openDesign=async()=>{if(!await page.locator("[data-ddc-design-details]").evaluate(d=>d.open)) await page.click("[data-ddc-design-details] summary");};
    const settings = async () => {await openDesign();await page.click("[data-ddc-settings]", {timeout:2000});};
    await settings();
    const coefficient = (name, index) => page.locator(`[data-vector="${name}"] [data-c="${index}"]`);
    assert.equal(await page.inputValue("[data-ddc-ts]"), "0.01");
    assert.equal(await coefficient("plant-num", 1).inputValue(), "0.2");
    assert.equal(await coefficient("plant-den", 1).inputValue(), "-0.8");
    assert.equal(await coefficient("num", 1).inputValue(), "0.25");
    assert.equal(await coefficient("den", 1).inputValue(), "-0.75");
    assert.equal(await page.inputValue("[data-ddc-l]"), "20");
    const applyDesign = page.locator("[data-ddc-apply]");
    await coefficient("plant-den", 0).fill("0");
    assert(await applyDesign.isDisabled());
    await coefficient("plant-den", 0).fill("1");
    await coefficient("plant-num", 1).fill("0.25");
    await coefficient("plant-den", 1).fill("-0.75");
    const order = page.locator('[data-vector="num"] [data-size]');
    await order.fill("3");
    await order.dispatchEvent("change");
    await coefficient("num", 1).fill("0");
    await coefficient("num", 2).fill("0.1");
    await page.click("[data-ddc-badd]");
    await coefficient("bnum-2", 1).fill("");
    assert(await applyDesign.isDisabled());
    await page.click('[data-ddc-brm="2"]');
    await applyDesign.click();
    await settings();
    await coefficient("plant-num", 1).fill("0.9");
    await page.keyboard.press("Escape");
    await settings();
    assert.equal(await coefficient("plant-num", 1).inputValue(), "0.25");
    await page.keyboard.press("Escape");
    await page.click('[data-ddc-mode="hardware"]');
    await settings();
    assert.equal(await page.locator('[data-vector="plant-num"]').count(), 0);
    await page.keyboard.press("Escape");
    await page.click('[data-ddc-mode="simulation"]');
    await openDesign();await page.selectOption("[data-ddc-src]", "auto_prbs");
    await page.click("[data-footer-cta]");
    await startCycle();
    await page.click("[data-probe-continue]");
    await page.click("[data-timing-cancel]");
    await page.locator('[data-ddc-phase="idle"]').waitFor();
    await page.keyboard.press("Escape");
    await page.click("[data-footer-cta]");
    await startCycle();
    await page.click("[data-probe-continue]");
    await page.click("[data-timing-suggested]");
    await page.waitForSelector('[data-ddc-phase="collect"] canvas');
    await checkDialogSize(page, "[data-ddc-phase]", 1160, 740);
    await page.keyboard.press("Escape");
    const stopExperiment=page.getByRole("dialog",{name:"Stop experiment",exact:true});
    assert(await stopExperiment.getByRole("button",{name:"No",exact:true}).evaluate(el=>document.activeElement===el));
    await stopExperiment.getByRole("button",{name:"Yes",exact:true}).click();
    await page.waitForSelector("[data-ddc-phase]",{state:"detached"});
    await openDesign();await page.selectOption("[data-ddc-src]", "recorded");
    await page.click("[data-footer-cta]");
    await startCycle();
    await page.waitForSelector('[data-ddc-phase="error"]', {timeout:3000});
    assert.match(await page.innerText("[data-ddc-stream-msg]"), /Upload both/);
    assert.doesNotMatch(await page.innerText("[data-ddc-stream-msg]"), /Traceback|File ".+\.py"/);
    await page.keyboard.press("Escape");
    await openDesign();await page.selectOption("[data-ddc-src]", "prbs");
    // Independent manual session: the preceding auto-design may have proposed
    // a long capture. Choose sufficient samples for NCbT, with a bounded duration.
    await page.fill("[data-ddc-ts]",".01");
    await page.click("[data-footer-cta]");
    await page.fill("[data-ddc-session-duration]","2");
    await page.evaluate(()=>{
      const work=document.querySelector("[data-ddc-phase]");
      const observer=new MutationObserver(()=>{
        if(work.dataset.ddcPhase==="estimate") {
          window.phase8EstimationMessage=work.querySelector("[data-ddc-stream-msg]").textContent;
          observer.disconnect();
        }
      });
      observer.observe(work,{attributes:true,attributeFilter:["data-ddc-phase"]});
    });
    await startCycle();
    await page.waitForSelector('[data-ddc-phase="collect"] canvas');
    await page.waitForSelector('[data-ddc-phase="control"] canvas');
    assert.match(await page.evaluate(()=>window.phase8EstimationMessage), /Estimating/);
    await page.fill("[data-ddc-session-sp]","3.25");
    await page.click("[data-ddc-apply-sp]");
    await page.waitForFunction(()=>document.querySelector("[data-ddc-last-reference]")?.textContent==="3.2500 V");
    await page.click("[data-stream-stop]");
    await page.locator('[data-ddc-phase="stopped"]').waitFor();
    assert(await page.isEnabled("[data-ddc-export]"));
    const stoppedCount = await page.getAttribute('[data-ddc-phase="stopped"]', "data-count");
    assert(Number(stoppedCount) > 0);
    const [stoppedCycle] = await Promise.all([page.waitForEvent("download"), page.click("[data-ddc-export]")]);
    await stoppedCycle.saveAs(outPath + ".ddc.zip");
    fs.writeFileSync(outPath + ".ddc.count", stoppedCount);
    await page.keyboard.press("Escape");
    await page.click('[data-ddc-mode="hardware"]');
    for (const plant of ["thermal_rig", "solenoid_hysteresis"]) {
      await page.click(`[data-plant-btn="${plant}"]`);
      await openDesign(); await page.selectOption("[data-ddc-src]", "prbs");
      await page.click("[data-footer-cta]");
      await startCycle();
      for (const phase of ["collect", "control"]) {
        const panel = page.locator(`[data-ddc-phase="${phase}"]`);
        const first = Number(await panel.getAttribute("data-count"));
        assert(first > 0);
        await page.waitForFunction(([phase, first]) =>
          Number(document.querySelector(`[data-ddc-phase="${phase}"]`)?.dataset.count) > first, [phase, first]);
      }
      await page.waitForSelector('[data-ddc-phase="done"] canvas');
      const finalStatus=await page.innerText("[data-ddc-stream-msg]");
      assert.equal(finalStatus,"Complete cycle finished.");
      assert.match(await page.innerText("[data-ddc-summary]"),/Collection \d+ samples.*Control \d+ samples/);
      assert.equal(await page.innerText("[data-ddc-percent]"),"100%");
      assert.equal(await page.innerText("[data-ddc-status]"),"Valid");
      assert(Number(await page.innerText("[data-ddc-used]"))>10 && parseFloat(await page.innerText("[data-ddc-elapsed]"))>0);

      const rho=JSON.parse(await page.innerText("[data-ddc-rho]"));
      assert(rho.length>=2 && rho.every(Number.isFinite));
      assert(await page.locator('[data-ddc-plot] [aria-label^="PWM"]').count()>0);
      await page.keyboard.press("Escape");
    }
    await page.click('[data-plant-btn="rc_two_stage"]');
    await page.click("[data-footer-cta]");
    await startCycle();
    await page.waitForSelector("[data-ddc-rho]", { timeout: 45000 });
    const ddcRhoVisible = (await page.locator("[data-ddc-rho]").textContent()).trim().length > 0;
    await page.click('[data-ddc-tab="control"]');
    const ddcTabSwitched = (await page.getAttribute('[data-ddc-tab="control"]', "aria-selected")) === "true";
    await page.waitForSelector('[data-ddc-phase="done"]');
    await page.keyboard.press("Escape");

    await openDesign();await page.selectOption("[data-ddc-src]", "aprbs");
    await page.click("[data-footer-cta]");
    await page.click("[data-ddc-configure]");
    await page.click("[data-source-apply]");
    await startCycle();
    await page.waitForSelector("[data-ddc-rho]");
    const download = page.waitForEvent("download");
    await page.click("[data-ddc-export]");
    await (await download).saveAs(outPath + ".zip");
    await page.waitForSelector('[data-ddc-phase="done"]');
    await page.keyboard.press("Escape");

    // 4. Performance Benchmark dialog (v0.0.9 commit 64d6119: 2 cards, Show details, NO histogram)
    await page.click('[data-tool-btn="benchmark"]');
    assert.equal(await page.getAttribute("[data-bm-ch]", "max"), "6");
    async function nearNative(dialog,selector,expected,tolerance=4) {
      const frame=await page.locator(dialog).boundingBox(),box=await page.locator(dialog).locator(selector).boundingBox();
      const actual=[box.x-frame.x,box.y-frame.y,box.width,box.height];
      actual.forEach((v,i)=>assert(Math.abs(v-expected[i])<=tolerance,`${selector}: ${actual} vs native ${expected}`));
    }
    await nearNative('[role=dialog]:has([data-bench-start])',"#bm-dev",[61,128,504,21]);
    await nearNative('[role=dialog]:has([data-bench-start])',"[data-bm-ch]",[615,126,35,24]);
    await nearNative('[role=dialog]:has([data-bench-start])',"[data-bench-card]:first-child",[9,213,352,138]);
    await page.fill("[data-bm-ch]", "3");
    assert.match(await page.innerText("[data-bm-notice]"), /A0 to A2/);
    await page.click("[data-bench-start]");
    await page.waitForFunction(
      () => (document.querySelector("[data-bm-acq-val]")?.textContent || "").includes("Hz"),
      null,
      { timeout: 30000 },
    );
    const benchCards = await page.locator("[data-bench-card]").count();
    await page.click("[data-bm-details]");
    assert((await page.locator("[data-bm-report]").boundingBox()).height >= 220);
    const benchDetailsVisible = await page.locator("[data-bm-report]").isVisible();
    const benchHasHist = (await page.locator("[data-bench-hist] canvas").count()) > 0;
    await page.keyboard.press("Escape");

    // 5. Hardware Setup dialog (Arduino fault + upload restore, AND NI-DAQ device check)
    await page.selectOption("[data-hw-fault]", "legacy_firmware");
    await page.click('[data-tool-btn="hardware"]');
    await nearNative('[role=dialog]:has([data-hw-upload])',"#hw-port",[109,300,358,32]);
    await nearNative('[role=dialog]:has([data-hw-upload])',"#hw-model",[109,345,535,32]);
    await nearNative('[role=dialog]:has([data-hw-upload])',".firmware-meter",[33,409,602,27]);
    await page.click("[data-hw-check]");
    await page.waitForFunction(()=>document.querySelector("[data-hw-status]")?.textContent.includes("PYDAQ3"));
    assert.equal(await page.inputValue("#hw-model"), "Arduino Uno");
    assert.deepEqual(await page.locator("#hw-model option").allTextContents(), ["Arduino Uno"]);
    assert.equal(await page.getAttribute("[aria-label='Virtual firmware progress']", "aria-valuenow"), "0");
    assert.match(await page.innerText(".pydaq-dialog-side"), /PYDAQ3/);
    await page.keyboard.press("Escape");
    assert.match(await page.innerText("[data-summary-hw-btn]"), /PYDAQ3 verified/);
    await page.selectOption("[data-hw-fault]", "missing_firmware");
    await page.click('[data-tool-btn="hardware"]');
    await page.click("[data-hw-check]");
    await page.waitForSelector("[data-hw-status].pending-badge, [data-hw-status].err-badge", { timeout: 15000 });
    await page.click("[data-hw-upload]");
    await page.waitForSelector("[data-hw-status].ok-badge", { timeout: 15000 });
    await page.getByRole("button", {name:"OK", exact:true}).click();
    assert.equal(await page.getAttribute("[aria-label='Virtual firmware progress']", "aria-valuenow"), "100");
    const fwRestoredOk = (await page.locator("[data-hw-status]").textContent()).includes("PYDAQ4");
    await page.keyboard.press("Escape");

    // Switch to NI-DAQ and verify dedicated virtual device diagnostics open (not Arduino firmware)
    await page.selectOption("[data-family-select]", "nidaq");
    await page.click("[data-virtual-diagnostics]");
    await page.waitForSelector("[data-hw-check]", { timeout: 5000 });
    const nidaqHwText = await page.locator(".pydaq-dialog-main").textContent();
    const nidaqHardwareDialogOk = nidaqHwText.includes("NI-DAQmx") && nidaqHwText.includes("0–5 V");

    fs.writeFileSync(
      outPath,
      JSON.stringify(
        {
          pageErrors,
          pidPlots,
          pidLiveApplied,
          lqrStable,
          lqrPlots,
          ddcRhoVisible,
          ddcTabSwitched,
          benchCards,
          benchDetailsVisible,
          benchHasHist,
          fwRestoredOk,
          nidaqHardwareDialogOk,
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
