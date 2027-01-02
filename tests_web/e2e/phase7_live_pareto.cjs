const verifyReleaseGrid=require("./release_grid.cjs");
const checkDialogSize = require("./dialog_size.cjs");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

const [baseUrl, outPath] = process.argv.slice(2);

async function checkReleaseFit(page, plotSelector, reserved) {
  const area = page.locator(plotSelector);
  const titles = reserved
    ? ["Dynamic fit — independent test data", "Static curve fit — operating points"]
    : ["Dynamic fit — validation data", "Static curve fit — operating points"];
  const legends = reserved
    ? [["Measured (test)", "Free-run forecast (test)"], ["Static reference", "Model equilibria"]]
    : [["Measured (validation)", "Free-run forecast"], ["Static reference", "Model equilibria"]];
  assert.deepEqual(await area.locator(".pydaq-panel-subtitle").allTextContents(), titles);
  assert.equal(await area.locator(".pydaq-plot-toolbar").count(), 0,
    "The released detail stack has one contextual plot menu, not two toolbars");
  for (const [index, axis] of ["Experiment time (s)", "Constant input (V)"].entries()) {
    const panel = area.locator(".pydaq-plot-panel").nth(index);
    const labels = await panel.locator(".pydaq-plot-legend button").allTextContents();
    assert.deepEqual(labels.slice(0, 2).map(label => label.trim()), legends[index]);
    const canvas = panel.locator("canvas");
    await canvas.waitFor({state: "visible"});
    await canvas.evaluate((el, x) => new Promise((resolve, reject) => {
      const deadline = performance.now() + 500;
      function check() {
        if (el.axisLabels?.includes(x) && el.axisLabels.includes("Output (V)")) return resolve();
        if (performance.now() > deadline) return reject(Error("Incorrect printed axes: " + el.axisLabels));
        requestAnimationFrame(check);
      }
      check();
    }), axis);
    await canvas.evaluate(el => {
      const bottom = el.getBoundingClientRect().bottom;
      const dialog = el.closest(".pareto-release-window");
      const body = dialog.querySelector(".pydaq-dialog-main").getBoundingClientRect();
      const footer = dialog.querySelector(".pydaq-dialog-footer").getBoundingClientRect();
      if (bottom > Math.min(body.bottom,footer.top) + 1) throw Error("The lower axis is clipped by the dialog");
    });
  }
}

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

    await page.addInitScript(()=>{
      const clear=CanvasRenderingContext2D.prototype.clearRect, fill=CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.clearRect=function(x,y,w,h){
        if(x===0&&y===0&&w>=this.canvas.width&&h>=this.canvas.height){this.canvas.timeTicks=[];this.canvas.strokeColors=[];this.canvas.axisLabels=[];}
        return clear.call(this,x,y,w,h);
      };
      CanvasRenderingContext2D.prototype.fillText=function(value,x,y,...rest){
        if (/^-?\d+(\.\d+)?$/.test(value))(this.canvas.timeTicks ||= []).push([Number(value),x,y]);
        if (/^(Experiment time|Constant input|Output) /.test(value)) (this.canvas.axisLabels ||= []).push(value);
        return fill.call(this,value,x,y,...rest);
      };
      const stroke=CanvasRenderingContext2D.prototype.stroke;
      CanvasRenderingContext2D.prototype.stroke=function(...args){
        (this.canvas.strokeColors ||= []).push(this.strokeStyle);
        return stroke.apply(this,args);
      };
      const send=Worker.prototype.postMessage;
      Worker.prototype.postMessage=function(msg,...rest){
        if(msg?.params?.method==="live_start")window.liveAudit={displayed:new Map()};
        if(msg?.params?.method==="live_next"){
          const id=msg.id;
          const observe=({data})=>{
            if(data.id!==id)return;
            const actual=data.result?.result??data.result;
            if(actual?.recording&&window.liveAudit){
              window.liveAudit.count=actual.recording.time.length;
              if(actual.kept_model){window.liveAudit.fit=actual.kept_model;window.liveAudit.end=actual.snapshot.end_index;}
              const {count,fit,end}=window.liveAudit;
              window.liveAudit.displayed.set(count,{count,fit,end});
            }
            this.removeEventListener("message",observe);
          };
          this.addEventListener("message",observe);
        }
        return send.call(this,msg,...rest);
      };
    });
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-runtime-layer="1"], [data-runtime-layer="2"]', { timeout: 90000 });
    await page.click('[data-nav-op="model"]');

    // Use a known manual excitation; auto-design is exercised separately.
    await page.click("[data-open-exc-preview]");await page.uncheck("[data-prbs-auto]");await page.click("[data-prbs-apply]");
    // The optional preview may only reuse a curve prepared before streaming.
    await page.check("[data-gm-multiobj]");await page.click("[data-open-pareto]");
    await page.selectOption("[data-pareto-source]","poly");await page.click("[data-setup-apply]");
    await page.uncheck("[data-gm-multiobj]");
    // 1. Live Identification (Mode = Live identification -> CTA)
    await page.selectOption("[data-gm-mode]", "live");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-live-modal]", { timeout: 5000 });
    await checkDialogSize(page, "[data-live-modal]", 900, 650);
    if (await page.isEnabled("[data-live-open-pareto]")) throw Error("Missing live data");
    assert(await page.isDisabled("[data-live-window-size]"));
    assert(await page.isEnabled("[data-live-stop]"), "The AppImage is already collecting when the live window opens");
    assert(!(await page.locator("[data-live-run]").isVisible()), "There is no second Start command");
    await page.waitForSelector("[data-live-stream-msg]");
    assert(await page.isDisabled("[data-live-keep]"));
    assert(await page.isDisabled("[data-live-ts]"));
    await page.click("[data-live-stop]");
    await page.waitForSelector("[data-live-modal]", {state:"detached"});
    assert.equal(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel), null);
    await page.fill("[data-gm-ts]", ".1");
    await page.click("[data-footer-cta]");
    await page.selectOption("[data-live-window-mode]", "last_n");
    assert.equal(await page.inputValue("[data-live-ts]"),"0.1");
    assert.equal(await page.inputValue("[data-live-out-lag]"),"3");
    await page.waitForFunction(() => document.querySelector("[data-live-stream-msg]")?.textContent.includes("Awaiting fit"));
    await page.waitForSelector("[data-live-table] tbody tr",{state:"attached"});
    assert(await page.locator("[data-live-keep]").evaluate(el=>{
      const bounds=el.closest('[role=dialog]').getBoundingClientRect(), button=el.getBoundingClientRect();
      return button.bottom<=bounds.bottom-2 && button.top>=bounds.top;
    }),"Stop and keep model must remain in view while fitting");
    assert(await page.locator("[data-live-plot] .uplot").last().evaluate(el =>
      el.getBoundingClientRect().bottom <= document.querySelector("[data-live-stop]").getBoundingClientRect().top
    ),"The complete lower input plot and its clock axis must fit above the fixed action row");
    const liveLayout=await page.locator("[data-live-modal]").evaluate(body=>{
      const rect=e=>e.getBoundingClientRect();
      return {unused:rect(body.closest("[role=dialog]")).bottom-rect(body.querySelector("[data-live-stop]")).bottom,
        heights:[...body.querySelectorAll("[data-live-plot] .uplot")].map(p=>rect(p).height)};
    });
    assert(liveLayout.unused<22 && liveLayout.heights.every(h=>h>=155),JSON.stringify(liveLayout));
    assert.match(await page.innerText("[data-live-fit-summary]"),/terms.*RRSE/);
    const summary=await (await page.waitForFunction(()=>{
      const line=document.querySelector("[data-live-stream-msg]")?.textContent || "";
      const a=window.liveAudit.displayed.get(parseInt(line));
      // Worker data may be buffered. Compare exactly the frame released on the screen clock.
      return a?.fit && a.count>a.end && line.includes("Awaiting fit")
        ? {audit:a,text:document.querySelector("[data-live-fit-summary]").textContent} : false;
    })).jsonValue();
    assert.match(summary.text,new RegExp(summary.audit.fit.terms.length+" terms"));
    assert(summary.text.includes(summary.audit.fit.validation.training+" training / "+summary.audit.fit.validation.validation+" validation"),
      "Only scored validation samples are counted, as in the native Live window");
    assert(summary.text.includes((summary.audit.count-summary.audit.end)+" awaiting fit"),
      "The pending counter follows the retained model while acquisition continues");

    const theta=summary.audit.fit.equation_texts[1].match(/-?\d+\.\d{4}/)?.[0];
    if(theta)assert((await page.locator("[data-live-equation] .katex").textContent()).includes(theta.replace(/^-/, "")),
      "Live uses the same four-decimal equation as the desktop results");
    const tickRows=await page.locator("[data-live-plot] canvas").evaluateAll(cs=>cs.map(c=>{
      const rows={}; for(const [v,x,y] of c.timeTicks||[]) if(x>70&&x<c.width-55)
        (rows[y] ||= {})[v]=x+c.getBoundingClientRect().left;
      return Object.values(rows).sort((a,b)=>Object.keys(b).length-Object.keys(a).length)[0]||{};
    }));
    const common=Object.keys(tickRows[0]).filter(v=>v in tickRows[1]);
    assert(common.length>=2&&common.every(v=>Math.abs(tickRows[0][v]-tickRows[1][v])<=2),
      "Qt aligns linked time coordinates even when the PWM axis narrows the input viewport: "+JSON.stringify(tickRows));

    const colors=await page.locator("[data-live-plot] canvas").evaluateAll(cs=>cs.map(c=>c.strokeColors||[]));
    assert(colors[0].includes("#c8c864")&&!colors[1].includes("#c8c864"),
      "The validation region retains its native end marker on the output plot only");

    await page.mouse.click(2, 2);
    if (!await page.isVisible("[data-live-modal]")) throw Error("Outside click stopped acquisition");
    await page.click("[data-live-settings]");
    await page.fill("[data-ms-ny]", "8");
    await page.keyboard.press("Escape");
    assert.equal(await page.inputValue("[data-live-out-lag]"), "3");
    await page.click("[data-live-settings]");
    await page.fill("[data-ms-ny]", "2");
    await page.fill("[data-ms-val]", "40");
    await page.click("[data-ms-apply]");
    const dialogs = await page.locator('[role="dialog"]').count();
    await page.click("[data-live-tools] summary");
    await page.click("[data-live-open-pareto]");
    await checkDialogSize(page, "[data-live-open-pareto]", 1180, 680);
    assert.equal(await page.locator('[role="dialog"]').count(), dialogs);
    assert.equal(await page.locator("[data-live-modal] [data-pareto-modal]").count(), 1);
    await page.locator("[data-live-pareto-host]").getByText("Candidate table",{exact:true}).click();
    await page.waitForSelector("[data-pareto-table] tbody tr");
    const first = Number(await page.getAttribute("[data-pareto-modal]", "data-window-end"));
    await page.waitForFunction(end => Number(document.querySelector("[data-pareto-modal]").dataset.windowEnd) > end, first);
    await page.waitForSelector("[data-pareto-table] tbody tr");
    assert.equal(await page.locator("[data-pareto-test], [data-pareto-run]").count(),0,"Live preview has no reserved-test or offline build action");
    await page.click("[data-live-close-pareto]");
    assert.equal(await page.locator("[data-pareto-modal]").count(), 0);

    if (await page.getAttribute("[data-live-table] tbody tr:last-child", "data-out-lag") !== "2") throw Error("Lag not updated");
    await page.waitForFunction(
      () => document.querySelectorAll("[data-live-table] tbody tr").length >= 2,
      null,
      { timeout: 60000 },
    );
    const liveSnapshots = await page.locator("[data-live-table] tbody tr").count();
    const kept = await page.evaluate(() => {
      const last = document.querySelector("[data-live-table] tbody tr:last-child");
      document.querySelector("[data-live-keep]").click();
      const model = window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel;
      return [Number(last.cells[1].innerText || last.cells[1].textContent), model.time_valid.at(-1)];
    });
    if (Math.abs(kept[0] - kept[1]) > .001) throw Error("Kept a different window");

    await page.fill("[data-gm-ts]", ".02");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-live-table] tbody tr",{state:"attached"});
    await page.selectOption("[data-live-window-mode]", "last_n");
    await page.fill("[data-live-window-size]", "10");
    await page.click("[data-live-settings]");await page.fill("[data-ms-ny]","10");await page.click("[data-ms-apply]");
    await page.waitForSelector("[data-live-keep]:disabled", {timeout:5000});
    assert.match(await page.innerText("[data-live-stream-msg]"), /lag|training|validation/i);
    await page.click("[data-live-stop]");
    assert.equal(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().modelHistory.length), 1);
    const liveKept = await page.evaluate(() => Boolean(window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel));

    // 2. Static Sweep with magnetic hysteresis on Solenoid (System 4)
    // Exercise full physical-length settling cycles on a controllable browser clock.
    // auxiliary_clocks.cjs independently verifies these gates using real wall time.
    // Keep the timing test's sensor noise below the 25 mV settling tolerance (50 dB).
    await page.fill("#bench-noise", "11");
    await page.clock.install();
    async function advanceSweepUntil(predicate) {
      for(let i=0;i<260;i++) {
        if(await page.evaluate(predicate)) return;
        await page.clock.fastForward(2000);
        await page.evaluate(()=>new Promise(requestAnimationFrame));
      }
      throw Error("Static operating points did not arrive on their experiment clock");
    }
    await page.click('[data-plant-btn="solenoid_hysteresis"]');
    await page.selectOption("[data-gm-mode]", "fixed");
    // Switching plants restores its experiment defaults. This route tests manual excitation.
    await page.click("[data-open-exc-preview]"); await page.uncheck("[data-prbs-auto]"); await page.click("[data-prbs-apply]");
    await page.check("[data-gm-multiobj]");
    await page.click("[data-open-pareto]");
    await page.selectOption("[data-pareto-source]", "sweep");
    await page.click("[data-setup-advanced]");
    await page.fill("[data-setup-points]", "11");
    await page.check("[data-setup-return]");
    await page.click("[data-setup-apply]");
    await page.click("[data-open-static-sweep]");
    await checkDialogSize(page, "[data-sweep-modal]", 700, 425);
    assert(await page.isVisible("[data-sweep-stop]"));
    assert.equal(await page.innerText("[data-sweep-stop]"),"Cancel static sweep");
    await page.waitForSelector("[data-sweep-history] canvas");
    assert.match(await page.innerText("[data-sweep-history]"),/Applied input[\s\S]*Measured output/);
    await page.evaluate(() => {
      const out = document.querySelector("[data-sweep-output]");
      const observer = new MutationObserver(() => {
        if (out.dataset.sweepDirection === "descending") {
          observer.disconnect();
          document.querySelector("[data-sweep-stop]").click();
        }
      });
      observer.observe(out, {attributes:true});
    });
    await advanceSweepUntil(()=>!document.querySelector("[data-sweep-modal]"));
    assert.equal(await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().lastStaticSweep), null);
    await page.check('[data-save-radio="yes"]');
    const savedSweep=page.waitForEvent("download",{timeout:10000});
    void savedSweep.catch(()=>{});
    await page.click("[data-open-static-sweep]");
    await advanceSweepUntil(()=>!!document.querySelector("[data-sweep-save]:enabled"));
    const sweepFile=await savedSweep;
    assert.match(sweepFile.suggestedFilename(),/^static_sweep_.*\.zip$/);
    const sweepZip=await require("jszip").loadAsync(fs.readFileSync(await sweepFile.path()));
    assert.deepEqual(Object.keys(sweepZip.files).sort(),["static_curve_ascending.dat","static_curve_descending.dat","static_sweep.dat","timing.json"]);
    assert(JSON.parse(await sweepZip.file("timing.json").async("string")).static_sweep.complete);
    await verifyReleaseGrid(page.locator("[data-sweep-history] canvas"));
    const [ascending,descending]=await page.locator("[data-sweep-history] .legend-swatch").evaluateAll(nodes=>nodes.map(el=>{
      const cs=getComputedStyle(el);return [Math.round(el.offsetWidth),Math.round(el.offsetHeight),cs.borderRadius];
    }));
    assert.deepEqual(ascending,[8,8,"50%"],"Ascending has the native circular symbol");
    assert.deepEqual(descending,[8,8,"0px"],"Descending has the native square symbol");
    const review=page.locator(".static-release-window");
    const reviewBox=await review.boundingBox();
    const curveBox=await review.locator("[data-sweep-branch]").boundingBox();
    const plotBox=await review.locator("[data-sweep-history] .u-over").boundingBox();
    assert(Math.abs(curveBox.y-reviewBox.y-327)<=3 && Math.abs(curveBox.height-21)<=2);
    assert(Math.abs(plotBox.y-reviewBox.y-93)<=5 && Math.abs(plotBox.height-180)<=6,
      "The review plot retains the native drawable area");
    assert(await page.locator("[data-sweep-save]").evaluate(el=>
      el.getBoundingClientRect().bottom<=el.closest("[role=dialog]").getBoundingClientRect().bottom-2),
      "Keep the native review's save button within its original 425 px client area");
    await page.selectOption("[data-sweep-branch]", "descending");
    const [file] = await Promise.all([page.waitForEvent("download"), page.click("[data-sweep-save]")]);
    assert.equal(file.suggestedFilename(),"static_curve_descending.dat");
    const curve = fs.readFileSync(await file.path(), "utf8").trim().split("\n").map(row => row.trim().split(/\s+/).map(Number));
    assert.equal(curve.length, 11);
    assert(curve[0][0] > curve.at(-1)[0]);
    assert.deepEqual(curve.map(row => row[1]), await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().lastStaticSweep.descending.y));
    const sweepHasReturn = (await page.locator("[data-sweep-plot] canvas").count()) >= 1;
    const hysteresisGap = await page.locator("[data-sweep-gap]").textContent();
    await page.keyboard.press("Escape");
    await page.check('[data-save-radio="no"]');

    await page.selectOption("[data-gm-mode]", "fixed");
    await page.click("[data-open-pareto]");
    assert.equal(await page.inputValue("[data-pareto-source]"), "stored", "Reuse the reviewed branch rather than measuring again");
    await page.click("[data-setup-advanced]");
    assert.equal(await page.inputValue("[data-setup-branch]"),"descending");
    await page.waitForSelector("[data-setup-table] tr:nth-child(11)");
    await page.selectOption("[data-pareto-source]", "sweep");
    await page.check("[data-setup-return]");
    await page.fill("[data-setup-tolerance]", "0");
    await page.click("[data-setup-apply]");
    await page.waitForSelector("[data-setup-error]:not(:empty)", {timeout:3000});
    await page.fill("[data-setup-tolerance]", "0.015");
    await page.selectOption("[data-setup-branch]", "ascending");
    await page.fill("[data-setup-points]", "6");
    await page.click("[data-setup-apply]");
    await page.click("[data-open-pareto]");
    await page.click("[data-setup-advanced]");
    assert(await page.isChecked("[data-setup-return]"));
    assert.equal(await page.inputValue("[data-setup-tolerance]"), "0.015");
    assert.equal(await page.inputValue("[data-setup-branch]"), "ascending");
    await page.keyboard.press("Escape");
    await page.click("[data-footer-cta]");
    await page.click("[data-sweep-stop]", {timeout:3000});
    assert.equal(await page.locator("[data-pareto-modal]").count(), 0);
    assert.equal(await page.locator("[data-pareto-table]").count(), 0);
    await page.keyboard.press("Escape");

    // 3. Pareto MERR/AILS analysis on Thermal Rig (System 3)
    await page.click('[data-plant-btn="thermal_rig"]');
    await page.check("[data-gm-multiobj]");
    await page.click("[data-open-pareto]");
    await page.waitForSelector("[data-pareto-setup]", {timeout:3000});
    assert.equal(await page.locator("[data-pareto-run]").count(), 0);
    await page.selectOption("[data-pareto-method]", "merr");
    await page.selectOption("[data-pareto-source]", "imported");
    await page.click("[data-setup-apply]");
    await page.waitForSelector("[data-setup-error]:not(:empty)");
    assert.equal(await page.locator("[data-pareto-modal]").count(), 0);
    await page.keyboard.press("Escape");
    await page.click("[data-open-pareto]");
    assert.equal(await page.inputValue("[data-pareto-method]"), "ails");
    await page.selectOption("[data-pareto-source]", "poly");
    await page.fill("[data-pareto-high]", "-1");
    await page.click("[data-setup-apply]");
    await page.waitForSelector("[data-setup-error]:not(:empty)");
    await page.fill("[data-pareto-high]", "5");
    await page.selectOption("[data-pareto-source]", "theoretical");
    await page.selectOption("[data-pareto-method]", "merr");
    await page.click("[data-setup-advanced]");
    await page.fill("[data-setup-count]", "7");
    await page.click("[data-setup-apply]");
    await page.waitForSelector("[data-pareto-setup]", {state:"detached"});
    await page.click("[data-open-pareto]");
    assert.equal(await page.inputValue("[data-setup-count]"), "7");
    await page.keyboard.press("Escape");
    await page.selectOption("[data-gm-mode]", "fixed");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-sampled-operation]");
    assert.equal(await page.locator("[data-pareto-modal]").count(), 0);
    await advanceSweepUntil(()=>!document.querySelector("[data-sampled-operation]"));
    await page.waitForSelector("[data-pareto-modal]", { timeout: 5000 });
    await checkDialogSize(page, "[data-pareto-modal]", 1100, 700);
    assert.equal(await page.locator("[data-pareto-front] canvas").count(), 1);
    assert.equal(await page.locator("[data-pareto-table] tbody tr").count(), 0);
    assert(await page.isDisabled("[data-pareto-export-menu]"));
    assert.equal(await page.inputValue("[data-pareto-train]", {timeout:1800}), "60");
    assert.equal(await page.inputValue("[data-pareto-valid]"), "20");
    await page.fill("[data-pareto-train]", "90");
    assert(await page.isDisabled("[data-pareto-run]"));
    await page.fill("[data-pareto-train]", "55");
    assert.equal(await page.textContent("[data-pareto-test-percent]"), "Test 25%");

    await page.click("[data-pareto-run]");
    assert.equal(await page.locator("[data-sampled-operation]").count(),0,"Building cannot repeat acquisition");
    await page.waitForSelector("[data-pareto-table] tbody tr, [data-pareto-output] .pydaq-notice-warn", { timeout: 60000 });
    assert.equal(await page.locator("[data-pareto-output] .pydaq-notice-warn").allTextContents().then(x=>x.join(" ")), "");
    assert.match(await page.innerText("[data-pareto-counts]"), /distinct validated models.*Pareto models.*rejected/);
    assert.deepEqual(await page.locator("[data-pareto-table] thead th[scope=col]").allTextContents(),
      ["Model","Weights","Terms","Dynamic RRSE (val)","Static MAE (val, V)"]);
    await verifyReleaseGrid(page.locator("[data-pareto-chart] canvas"));
    for (const cell of await page.locator(".pareto-release-window [data-pareto-table] thead th").all())
      assert(await cell.evaluate(el=>el.scrollWidth<=el.clientWidth),"Native Pareto headers do not truncate: "+await cell.innerText());
    const frontFrame=await page.locator(".pareto-release-window").boundingBox();
    const plotFrame=await page.locator(".pareto-release-window [data-pareto-chart]").boundingBox();
    assert(Math.abs(plotFrame.x-frontFrame.x-22)<=3&&Math.abs(plotFrame.y-frontFrame.y-126)<=3,
      "Native Pareto plotting workspace has an inset frame and contiguous tabs");
    const picked=page.locator("[data-pareto-row].selected-row");
    const old=Number(await picked.getAttribute("data-pareto-row"));await picked.focus();await page.keyboard.press("Home");
    assert.equal(await picked.getAttribute("data-pareto-row"),"0","Keyboard navigation selects the same Pareto model as a click");
    await page.keyboard.press("ArrowDown");assert.equal(await picked.getAttribute("data-pareto-row"),"1");
    await page.locator('[data-pareto-row="'+old+'"]').click();
    const layout=await page.locator("[data-pareto-front]").evaluate(front=>{
      const chart=front.querySelector("[data-pareto-chart]").getBoundingClientRect(),table=front.querySelector("[data-pareto-table]").parentElement.getBoundingClientRect();
      const keys=front.closest("[data-pareto-modal]").querySelector("[data-pareto-shortcuts]").getBoundingClientRect();
      return {share:chart.width/(chart.width+table.width),tableEnd:table.bottom,keysEnd:keys.bottom};
    });
    assert(Math.abs(layout.share-600/1060)<.018&&Math.abs(layout.tableEnd-layout.keysEnd)<9,"Published 600:460 initial split and full-height Pareto ranking: "+JSON.stringify(layout));
    const ranked=page.locator("[data-pareto-table] tbody tr");
    assert.deepEqual(await ranked.locator("th[scope=row]").allTextContents(),Array.from({length:await ranked.count()},(_,i)=>String(i+1)));
    assert(await page.locator("[data-pareto-modal]").evaluate(body=>{
      const pane=body.closest(".pydaq-dialog-main"),dialog=body.closest("[role=dialog]");
      const r=body.querySelector("[data-pareto-actions]").getBoundingClientRect();
      return !dialog.querySelector(".pydaq-dialog-crumb").getClientRects().length
        && r.bottom<=dialog.getBoundingClientRect().bottom && pane.scrollHeight-pane.clientHeight<=4;
    }), "All Pareto actions must fit the release window without scrolling");
    assert(await page.isDisabled("[data-pareto-train]"));
    assert(await page.isDisabled("[data-pareto-valid]"));
    await page.click("[data-pareto-export-menu]");
    const [modelFile] = await Promise.all([page.waitForEvent("download"), page.click("[data-pareto-save]")]);
    assert.equal(modelFile.suggestedFilename(), "pareto.syspy");
    assert(fs.statSync(await modelFile.path()).size > 100);
    const paretoPoints = await page.locator("[data-pareto-table] tbody tr").count();
    const paretoEquilibria = await page.locator("[data-pareto-eq-table] tbody tr").count();
    await page.click("[data-pareto-suggest]", {timeout:3000});
    const selected = () => page.getAttribute("[data-pareto-row].selected-row", "data-pareto-row");
    const suggestion = await selected();
    await page.click("[data-pareto-ext-dyn]");
    await page.click("[data-pareto-ext-stat]");
    await page.click("[data-pareto-suggest]");
    assert.equal(await selected(), suggestion);
    await page.click('[data-pareto-row="0"]');
    assert.equal(await selected(), "0");
    await page.click("[data-pareto-front] canvas", {position:{x:10,y:10}});
    assert.equal(await selected(), await page.getAttribute("[data-pareto-front]", "data-selected"));
    await page.click('[data-pareto-tab="fit"]');
    assert.equal(await page.locator("[data-pareto-fit] canvas").count(), 2);
    await checkReleaseFit(page, "[data-pareto-fit]", false);
    assert.match(await page.innerText("[data-pareto-fit-diagnostics]"), /Local stability · \d+\/\d+ operating points[\s\S]*Static training MAE/);
    const stackHeight = await page.locator("[data-pareto-fit] .pydaq-multiplot-stack").evaluate(el => el.getBoundingClientRect().height);
    assert(stackHeight >= 440, "The two-panel workspace fills its released client area: " + stackHeight);
    await page.locator("[data-pareto-fit] .u-over").first().click({button: "right"});
    const plotOptions = page.locator("[data-pareto-fit] .pareto-detail-menu");
    await plotOptions.getByRole("button", {name: "Crosshair", exact: true}).click();
    assert.equal(await plotOptions.locator("[data-detail-crosshair]").getAttribute("aria-pressed"), "true");
    await page.keyboard.press("Escape");
    assert.equal(await plotOptions.getAttribute("open"), null);
    assert(await page.locator("[data-pareto-fit]").isVisible());
    await plotOptions.locator("summary").press("Enter");
    const [plotDownload] = await Promise.all([page.waitForEvent("download"), plotOptions.locator("[data-detail-png]").click()]);
    assert.equal(plotDownload.suggestedFilename(), "model_validation.png");
    assert.equal(fs.readFileSync(await plotDownload.path()).subarray(0, 8).toString("hex"), "89504e470d0a1a0a");
    await page.keyboard.press("Escape");
    const rrse = await page.innerText("[data-pareto-row].selected-row td:nth-of-type(4)");
    await page.click("[data-pareto-inspect]");
    await page.waitForSelector("[data-pareto-diagnostics]");
    assert.equal(await page.locator("[data-pareto-diagnostics] canvas").count(), 3);
    const fittedRRSE = Number(await page.locator("[data-pareto-diagnostics] [data-validation-rrse]").getAttribute("data-validation-rrse"));
    assert(Math.abs(fittedRRSE - Number(rrse)) < .00001);
    await page.keyboard.press("Escape");
    await page.click("[data-pareto-refine]");
    await page.waitForSelector("[data-pareto-refined-badge]", { timeout: 60000 });
    assert.equal(await page.locator("[data-pareto-refine]:visible").count(),0,"An AILS family cannot be refined again");
    const ailsRefined = true;
    await page.click('[data-pareto-tab="test"]');
    assert.equal(await page.innerText("[data-pareto-test]"), "Evaluate on test set");
    assert.equal(await page.innerText("[data-pareto-test-notice]"),
      "Independent test data is reserved until you confirm the selected model.");
    await page.click("[data-pareto-test]", {timeout: 2000});
    await page.waitForSelector("[data-pareto-score]", {timeout: 5000});

    await page.waitForSelector("[data-pareto-verdict] canvas");
    assert(await page.isDisabled("[data-pareto-test]"));
    assert.equal(await page.locator("[data-pareto-verdict] canvas").count(), 2);
    await checkReleaseFit(page, "[data-pareto-verdict]", true);
    assert.match(await page.innerText("[data-pareto-test-diagnostics]"), /Local stability · \d+\/\d+ operating points · Static MAE \(val\)/);
    await page.setViewportSize({width: 1024, height: 600});
    await checkReleaseFit(page, "[data-pareto-verdict]", true);
    await page.setViewportSize({width: 1360, height: 800});
    assert.match(await page.innerText("[data-pareto-score]"), /RMSE.*MAE.*R².*scored samples/);
    await page.click("[data-pareto-export-menu]");
    const [report] = await Promise.all([page.waitForEvent("download"), page.click("[data-pareto-export]")]);
    const exported = JSON.parse(fs.readFileSync(await report.path(), "utf8"));
    assert.equal(exported.schema, "pydaq-pareto-v1");
    assert.equal(exported.tested_index, exported.test.index);
    assert.equal(exported.test_rrse, exported.test.reserved_rrse);
    assert.equal(exported.selected, exported.test.index);
    assert.equal(exported.test.prediction.length, exported.test.measured.length);
    const confirmed=exported.tested_index, explored=confirmed===0?1:0;
    await page.click('[data-pareto-tab="front"]');await page.click('[data-pareto-row="'+explored+'"]');
    await page.click("[data-pareto-export-menu]");
    const [changed]=await Promise.all([page.waitForEvent("download"),page.click("[data-pareto-export]")]);
    const changedReport=JSON.parse(fs.readFileSync(await changed.path(),"utf8"));
    assert.equal(changedReport.selected,explored);assert.equal(changedReport.tested_index,confirmed);
    const finalPoint=exported.models[confirmed];
    await page.keyboard.press("Escape");await page.waitForSelector("[data-pareto-modal]",{state:"detached"});
    const confirmedModel=await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel);
    assert.equal(confirmedModel?.paretoIndex,confirmed,"Closing must retain the tested model, not the last row explored");
    fs.writeFileSync(outPath+".model.json",JSON.stringify({content:confirmedModel.syspy_b64,terms:finalPoint.terms,coefficients:finalPoint.coefficients}));

    fs.writeFileSync(
      outPath,
      JSON.stringify({ pageErrors, liveSnapshots, liveKept, sweepHasReturn, hysteresisGap, paretoPoints, paretoEquilibria, ailsRefined }, null, 2),
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
