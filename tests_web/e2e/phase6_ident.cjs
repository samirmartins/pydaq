const verifyReleaseGrid=require("./release_grid.cjs");
const checkDialogSize = require("./dialog_size.cjs");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

const [baseUrl, outPath] = process.argv.slice(2);

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: true,
    ignoreDefaultArgs: ["--hide-scrollbars"],
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const pageErrors = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 } });
    page.on("pageerror", (e) => pageErrors.push(String(e)));

    await page.addInitScript(() => {
      const draw = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, ...args) {
        const point = new DOMPoint(args[0], args[1]).matrixTransform(this.getTransform());
        if (point.x >= 0 && point.x <= this.canvas.width && point.y >= 0 && point.y <= this.canvas.height) {
          (this.canvas.axisText ||= new Set()).add(String(text));
          (this.canvas.axisPositions ||= []).push([String(text),point.x,point.y]);
        }
        return draw.call(this, text, ...args);
      };
    });
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.click('[data-nav-op="model"]');
    await page.waitForSelector("[data-gm-excitation]", { timeout: 5000 });
    const plotButtons=await page.locator("[data-plot-mode]").evaluateAll(nodes=>nodes.map(n=>Math.round(n.getBoundingClientRect().width)));
    assert(plotButtons[0]>=78&&plotButtons[1]>=82&&plotButtons[2]<=48,
      "Native identification output allocates a narrower Off button instead of wrapping the other labels: "+plotButtons);
    assert(await page.locator('[data-plot-mode=end]').evaluate(el=>el.scrollHeight<=el.clientHeight));

    await page.click("[data-open-exc-preview]");
    assert(await page.isChecked("[data-prbs-auto]"),"The released app defaults to automatic design");
    const excitation=page.locator(".prbs-editor");
    const excitationFrame=await excitation.boundingBox();
    for(const [selector,expected] of [["[data-sig-bits]",[18,131,360,22]],["[data-sig-seed]",[18,179,360,21]],
      ["[data-sig-tb]",[18,230,360,24]],["[data-prbs-auto]",[18,260,16,16]]]) {
      const r=await excitation.locator(selector).boundingBox(), actual=[r.x-excitationFrame.x,r.y-excitationFrame.y,r.width,r.height];
      actual.forEach((v,i)=>assert(Math.abs(v-expected[i])<=3,`${selector}: ${actual} vs native ${expected}`));
    }
    assert.equal(await excitation.locator(".pydaq-dialog-crumb").evaluate(el=>el.offsetHeight),57);
    const gridLines=await page.locator(".prbs-editor canvas").first().evaluate(canvas=>{
      const ctx=canvas.getContext("2d"), w=canvas.width,h=canvas.height, img=ctx.getImageData(0,0,w,h).data;
      const lo=Math.round(h*.08),hi=Math.round(h*.8);
      // The centre column itself may be a continuous vertical grid line.
      return Math.max(...[-4,-2,0,2,4].map(offset=>{
        const x=Math.round(w*.5)+offset;
        let starts=0,prev=false;
        for(let y=lo;y<hi;y++){const p=4*(y*w+x);const line=img[p]<233 && img[p+1]<239 && img[p+2]<243 && img[p+3]>100;
          if(line&&!prev)starts++;prev=line;}
        return starts;
      }));
    });
    assert(gridLines>=3,"Unmeasured PRBS preview has a calibrated grid but no fabricated samples: "+gridLines);
    assert(await page.isVisible("[data-sig-min]"));
    assert(await page.isEnabled("[data-prbs-apply]"));
    assert.match(await page.innerText("[data-prbs-summary]"), /Applied step.*0.*5 V/s);
    await page.click("[data-prbs-apply]");
    await page.click("[data-footer-cta]");
    await page.locator("[data-probe-stop]").waitFor({timeout:3000});
    await page.click("[data-probe-stop]");
    assert.equal(await page.locator("[data-gm-results]").count(),0);
    await page.click("[data-open-exc-preview]");
    await page.uncheck("[data-prbs-auto]");
    await page.click("[data-prbs-apply]");

    const excitationCount = await page.locator("[data-gm-excitation] option").count();

    await page.selectOption("[data-gm-excitation]", "aprbs");
    await page.click("[data-open-exc-preview]");
    await page.waitForSelector("[data-source-chart] canvas", {timeout:3000});
    assert.equal(await page.locator("[data-source-chart] canvas").count(), 2);
    await page.fill('[data-source-field="seed"]', "107");
    await page.click("[data-source-apply]");
    await page.selectOption("[data-gm-excitation]", "prbs");

    // Open Model Settings dialog, expand Advanced settings, and verify counts
    await page.click("[data-open-model-settings]");
    await page.waitForSelector("[data-model-settings-modal]", { timeout: 5000 });
    assert(await page.isHidden("[data-ms-est]"), "Estimator belongs to advanced settings");
    const settings = page.getByRole("dialog", { name: /Model Settings/ });
    const box = await settings.boundingBox();
    assert(Math.abs(box.width - 870) < 44 && Math.abs(box.height - 565) < 29);
    // From the v0.0.9 Arduino workbench at 870 × 565, relative to the dialog.
    async function expectGeometry(selector, expected) {
      const node = await settings.locator(selector).boundingBox();
      const actual = [node.x - box.x, node.y - box.y, node.width, node.height];
      actual.forEach((value, i) => assert(Math.abs(value - expected[i]) <= 2,
        `${selector}: ${actual} differs from desktop ${expected}`));
    }
    await expectGeometry("[data-ms-struct]", [105, 66, 504, 21]);
    const raster = await page.locator('[role="dialog"]:visible').last().screenshot();
    assert.deepEqual([raster.readUInt32BE(16),raster.readUInt32BE(20)],[870,565],
      "The reference Qt dialog occupies whole device pixels, including its one-pixel frame");
    await expectGeometry("[data-ms-nu]", [105, 93, 504, 22]);
    await expectGeometry("[data-ms-ny]", [105, 121, 504, 22]);
    await expectGeometry("[data-ms-val]", [105, 149, 504, 24]);
    assert.equal(await settings.locator("[data-ms-ny]").evaluate(el =>
      getComputedStyle(el, "::-webkit-inner-spin-button").opacity), "1",
      "The native numerical control has permanently discoverable spin buttons");
    await expectGeometry(".pydaq-dialog-side", [618, 57, 252, 450]);
    await expectGeometry("[data-ms-show-adv]", [9, 481, 16, 16]);
    await expectGeometry("[data-ms-apply]", [748, 519, 104, 34]);
    for (const [field, bad, low, high] of [["val", "100", "1", "99"], ["ny", "0", "1", "999"]]) {
      await page.fill(`[data-ms-${field}]`, bad);
      assert(await page.isDisabled("[data-ms-apply]"));
      for (const value of [low, high]) {
        await page.fill(`[data-ms-${field}]`, value);
        assert(await page.isEnabled("[data-ms-apply]"));
      }
    }
    await page.check("[data-ms-offline]");
    await page.check("[data-ms-show-adv]");
    await expectGeometry("[data-ms-show-adv]", [9, 207, 16, 16]);
    assert.match(await page.innerText("[data-ms-context]"), /reserves a separate test set/);
    await expectGeometry("[data-ms-method]", [131, 260, 468, 21]);
    await expectGeometry("[data-ms-est]", [80, 437, 519, 21]);
    // The runner's fallback font has a narrower label than the desktop font.
    const estimatorLabel = settings.locator('label[for="ms-est"]');
    await estimatorLabel.evaluate(label => { label.style.fontFamily = "Arial, Liberation Sans, sans-serif"; });
    await expectGeometry("[data-ms-est]", [80, 437, 519, 21]);
    await estimatorLabel.evaluate(label => label.style.removeProperty("font-family"));
    assert(await page.isVisible("[data-ms-est]"));
    await page.selectOption("[data-ms-est]", "RecursiveLeastSquares");
    await page.fill('[data-ms-estimator-option="lam"]', "", {timeout: 3000});
    await page.uncheck("[data-ms-show-adv]");
    assert(await page.isDisabled("[data-ms-apply]"), "Collapsing cannot hide invalid drafts");
    await page.check("[data-ms-show-adv]");
    await page.fill('[data-ms-estimator-option="lam"]', "0.97", {timeout: 3000});
    await page.uncheck("[data-ms-show-adv]");
    await page.check("[data-ms-show-adv]");
    assert.equal(await page.inputValue('[data-ms-estimator-option="lam"]'), "0.97");
    await page.keyboard.press("Escape");
    await page.click("[data-open-model-settings]");
    assert.equal(await page.inputValue("[data-ms-val]"), "30");
    assert.equal(await page.inputValue("[data-ms-ny]"), "3");
    assert.equal(await page.inputValue("[data-ms-nu]"), "3");
    assert.equal(await page.inputValue("[data-ms-struct]"), "narx");
    assert.equal(await page.inputValue("[data-ms-degree]"), "2");
    await page.selectOption("[data-ms-struct]", "arx");
    assert(!await page.isChecked("[data-ms-offline]"));
    await page.check("[data-ms-show-adv]");
    const methods = await page.locator("[data-ms-method] option").evaluateAll(options => options.map(o => [o.value, o.textContent]));
    const criterionCount = await page.locator("[data-ms-criterion] option").count();
    const basisCount = await page.locator("[data-ms-basis] option").count();
    await page.click("[data-ms-apply]");

    // Wait for Layer 2 scientific runtime
    await page.waitForSelector('[data-runtime-layer="1"], [data-runtime-layer="2"]', { timeout: 90000 });

    // Run Linear ARX identification
    await page.fill("[data-gm-ts]", "0.05");
    await page.fill("[data-gm-dur]", "10.0");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-gm-results]", { timeout: 60000 });
    await checkDialogSize(page, "[data-gm-results]", 1360, 720);

    const result = page.locator("[data-gm-results]");
    const desktop = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel);
    assert.deepEqual(await result.locator("[data-gm-metrics] thead th").allTextContents(), ["Metrics", "Values"]);
    assert.deepEqual(await result.locator("[data-gm-metrics] tbody tr").evaluateAll(rows =>
      rows.map(row => Array.from(row.cells, cell => cell.textContent))), desktop.metric_rows);
    assert.deepEqual(await result.locator("[data-gm-err-table] thead th").allTextContents(), desktop.err_rows[0]);
    assert.deepEqual(await result.locator("[data-eq-tab]").allTextContents(), ["ARX equation", "H(z)", "H(s)"]);
    assert.deepEqual(await result.locator(".pydaq-panel-subtitle").allTextContents(),
      ["Validation — measured vs predicted (free run)", "Residues", "Residues"]);
    assert.match(await result.locator("[data-validation-summary]").innerText(), /training samples · \d+ validation samples/);
    const order = ["[data-validation-summary]", "[data-gm-metrics]", "[data-eq-tab]", "[data-gm-err-table]",
      "[data-copy-latex]", "[data-open-compare]", "[data-open-offline]", "[data-res-open-pareto]"];
    const tops = [];
    for (const selector of order) tops.push((await result.locator(selector).first().boundingBox()).y);
    assert(tops.every((y, i) => !i || y > tops[i-1]), "Preserve the desktop results reading and action order");

    const katexRendered = (await page.locator("[data-gm-eq-box] .katex").count()) >= 1;
    await page.click('[data-eq-tab="hz"]');
    const hzTabRendered = (await page.locator("[data-gm-eq-box] .katex").count()) >= 1;
    await page.click('[data-eq-tab="hs"]');
    const hsTabRendered = (await page.locator("[data-gm-eq-box] .katex").count()) >= 1;

    for (const chart of await page.locator("[data-gm-plots] canvas").all()) await verifyReleaseGrid(chart);
    const plots = await page.locator("[data-gm-plots] canvas").evaluateAll(nodes =>
      nodes.map(n => n.getBoundingClientRect().toJSON()));
    assert.equal(plots.length, 3);
    assert(Math.abs(plots[1].top - plots[2].top) < 3 && plots[1].right <= plots[2].left);
    assert(plots[0].width > 1.8 * plots[1].width);
    const area = await result.locator(".u-over").evaluateAll(nodes => nodes.map(node => {
      const r=node.getBoundingClientRect(), dialog=node.closest("[role=dialog]").getBoundingClientRect();
      return [r.x-dialog.x,r.y-dialog.y,r.width,r.height];
    }));
    // QGraphicsLayout plots share a 15 px gutter; the wide validation chart has a narrower y axis.
    for (const [i, target] of [[0,[59,98,744,244]], [1,[73,418,334,245]], [2,[468,418,334,245]]]) {
      area[i].forEach((v,j)=>assert(Math.abs(v-target[j])<=4,
        `Result plot ${i}: actual ${area[i]} vs released drawable area ${target}`));
    }
    const residuals=await result.locator("canvas").evaluateAll(nodes=>nodes.slice(1).map(canvas=>{
      const ticks=(canvas.axisPositions||[]).filter(([text,x])=>x<canvas.width*.18 && /^-?\d+(\.\d+)?$/.test(text));
      const y=label=>ticks.filter(([text])=>Number(text)===label).at(-1)?.[2];
      return Math.abs(y(0)-y(.5));
    }));
    assert(Math.abs(residuals[0]-59)<=3&&Math.abs(residuals[1]-51)<=3,
      "Native correlation views preserve their respective physical tick spacing: "+residuals);
    const metricScroller=result.locator("[data-gm-metrics]").locator("..");
    assert(await metricScroller.evaluate(el=>el.offsetWidth-el.clientWidth>=12),"Visible, scrollable native metrics column");
    const metricWidth=await result.locator("[data-gm-metrics] th").first().boundingBox();
    assert.equal(Math.round(metricWidth.width),59);
    const axisText = await result.locator("canvas").evaluateAll(nodes => nodes.map(canvas => [...canvas.axisText || []]));
    for (const [i, labels] of [["Samples", "y, ŷ"], ["Lag", "e²"], ["Lag", "x₁e"]].entries()) {
      assert(labels.every(label => axisText[i].includes(label)), `Canvas ${i} missing axes: ${axisText[i]}`);
      assert(axisText[i].some(label => Number(label) >= 10), "Draw the sample or lag tick values");
    }
    const bounds = await page.locator("[role=dialog]:has([data-gm-results])").boundingBox();
    const lastButton = await result.locator("[data-res-open-pareto]").boundingBox();
    assert(lastButton.y + lastButton.height <= bounds.y + bounds.height + 1);
    const equation = await page.locator("[data-gm-eq-box]").boundingBox();
    assert(equation.x >= plots[0].right);
    await page.evaluate(() => Object.defineProperty(navigator, "clipboard", {
      configurable:true, value:{writeText: async text => { window.copied = text; }}
    }));
    await page.click("[data-copy-latex]");
    assert.equal(await page.evaluate(() => window.copied), [...desktop.equation_texts.slice(1),
      ...Object.values(desktop.transfer_sections).flatMap(section => section.latex ? [section.latex] : [])]
      .map(text => text.replace(/^\$|\$$/g, "")).join("\n"));
    assert.match(await result.locator("[data-gm-eq-box]").innerText(), /Bilinear equivalent .*Tustin/);
    await page.evaluate(() => { navigator.clipboard.writeText = async () => { throw Error("Denied"); }; });
    await page.click("[data-copy-latex]");
    assert.match(await page.innerText("[data-footer-status]"), /Clipboard unavailable/);
    const [model] = await Promise.all([page.waitForEvent("download"), page.click("[data-save-syspy]")]);
    const modelBytes = fs.readFileSync(await model.path());
    assert.equal(modelBytes.toString("base64"), await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel.syspy_b64));
    const [report] = await Promise.all([page.waitForEvent("download"), page.click("[data-export-md]")]);
    const markdown = fs.readFileSync(await report.path(), "utf8");
    assert.match(markdown, /Validation RRSE/);
    assert.equal(report.suggestedFilename(), "model_report.md");
    assert.equal(markdown, desktop.report_md);
    assert(desktop.equation_texts.slice(1).every(line => markdown.includes(line)));
    assert(markdown.includes("## Validation metrics") && markdown.includes("## Regressors"));
    const recording = page.waitForEvent("download");
    await page.click("[data-export-model-zip]");
    await (await recording).saveAs(outPath + ".zip");
    const plotCount = await page.locator("[data-gm-results] canvas").count();
    const errRows = await page.locator("[data-gm-err-table] tbody tr").count();
    const syspyLen = await page.evaluate(() => (window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel?.syspy_b64 || "").length);

    // The released result view offers configuration before fitting a Pareto front.
    const entry=() => page.click("[data-res-open-pareto]");
    await entry();
    await page.waitForSelector("[data-pareto-setup]",{timeout:2500});
    assert.equal(await page.inputValue("[data-pareto-source]"),"imported");
    const paretoFrame=await page.locator(".pareto-config").boundingBox();
    for(const [selector,expected] of [["[data-pareto-method]",[82,11,447,21]],["[data-pareto-source]",[82,38,447,21]],
      ["[data-name-pareto-file]",[82,68,380,21]]]) {
      const r=await page.locator(selector).boundingBox(),actual=[r.x-paretoFrame.x,r.y-paretoFrame.y,r.width,r.height];
      actual.forEach((v,i)=>assert(Math.abs(v-expected[i])<=3,`${selector}: ${actual} vs native ${expected}`));
    }
    await page.waitForFunction(()=>document.querySelector("[data-setup-coverage]")?.textContent==="Choose a file with measured static points.",null,{timeout:2400});
    assert.equal(await page.innerText("[data-setup-error]"),"");
    assert.equal(await page.getByPlaceholder("Input, output and optional gain columns").count(),1);
    assert.equal(await page.getByRole("checkbox",{name:"Advanced options"}).count(),1);
    const chooser=page.waitForEvent("filechooser");
    await page.getByRole("button",{name:"Browse…",exact:true}).click();
    await (await chooser).setFiles({name:"static.dat",mimeType:"text/plain",buffer:Buffer.from("0 0\n1 0.5\n2 1\n3 1.5\n4 2\n5 2.5\n")});
    await page.waitForFunction(()=>document.querySelector("[data-setup-coverage]")?.textContent?.startsWith("6 operating points"));
    assert.equal(await page.getByPlaceholder("Input, output and optional gain columns").inputValue(),"static.dat");
    await page.getByRole("checkbox",{name:"Advanced options"}).check();
    assert.deepEqual(await page.locator("[data-setup-table] th").allTextContents(),["#","Input (V)","Output (V)","Role"]);

    assert.equal(await page.locator('[data-pareto-source] option[value="sweep"]').count(),0);
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("[data-pareto-run]").count(),0);
    await entry();
    await page.selectOption("[data-pareto-source]","poly");
    await page.click("[data-setup-apply]");
    await page.waitForSelector("[data-pareto-run]",{timeout:2500});
    await page.keyboard.press("Escape");

    // Compare models dialog (stacked on top of Results dialog)
    await page.click("[data-open-compare]");
    await page.waitForSelector("[data-model-settings-modal]", {timeout:3000});
    assert(await page.isDisabled("[data-ms-val]"));
    await page.fill("[data-ms-ny]", "5");
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("[data-compare-table]").count(), 0);
    await page.click("[data-open-compare]");
    assert.equal(await page.inputValue("[data-ms-ny]"), "3");
    await page.fill("[data-ms-ny]", "5");
    await page.click("[data-ms-apply]");
    await page.waitForSelector("[data-compare-table]", { timeout: 5000 });
    await checkDialogSize(page, "[data-compare-table]", 920, 620);
    assert.equal(await page.locator("[data-compare-table] tbody tr").count(), 2);
    assert.equal(await page.locator("[data-comparison-plot] canvas").count(), 1);
    await verifyReleaseGrid(page.locator("[data-comparison-plot] canvas"));
    assert.deepEqual(await page.locator("[data-compare-table] thead th").allTextContents(), ["", "Model", "Terms", "Validation RRSE"]);
    assert.deepEqual(await page.locator("[data-compare-table] tbody th").allTextContents(), ["Original", "Candidate"]);
    const comparison = page.locator(".comparison-results-window");
    for (const cell of await comparison.locator("[data-compare-table] thead th,[data-compare-table] tbody th").all())
      assert(await cell.evaluate(el=>el.scrollWidth<=el.clientWidth),"No clipped comparison heading");
    const comparisonFrame = await comparison.boundingBox();
    const nativeAxes=await comparison.locator(".u-over").boundingBox();
    [nativeAxes.x-comparisonFrame.x,nativeAxes.y-comparisonFrame.y,nativeAxes.width,nativeAxes.height]
      .forEach((v,i)=>assert(Math.abs(v-[82,91,820,325][i])<=3,"Match published comparison plot drawable geometry"));
    const tableFrame = await comparison.locator("[data-compare-table]").boundingBox();
    assert(Math.abs(tableFrame.y-comparisonFrame.y-471)<=3,"Native comparison table begins below the complete plot");
    assert.equal(await comparison.locator("[data-compare-table] tbody td").first().evaluate(el=>getComputedStyle(el).backgroundColor),"rgb(255, 255, 255)");
    assert.equal(await comparison.locator("[data-comparison-plot] canvas").evaluate(c=>[...c.axisText].some(text=>/^\d+\.0$/.test(text))),true,
      "Show native experiment-time precision, including trailing zeros");
    assert.match(await page.innerText("[data-compare-table] tbody tr:first-child td:first-of-type"), /FROLS · AIC · Polynomial · LeastSquares · lag/);
    assert.match(await page.innerText("[data-comparison-summary]"), /55 shared validation samples · Free-run prediction/);
    assert.deepEqual(await page.locator("[role=dialog]:has([data-compare-table]) .pydaq-dialog-footer button").allTextContents(), ["Save candidate model…"]);
    const fileEvent = page.waitForEvent("download");
    await page.click("[data-save-candidate]");
    const candidatePath = await (await fileEvent).path();
    const compareCount = await page.locator("[data-compare-table] tbody tr").count();
    await page.keyboard.press("Escape");

    await page.click("[data-open-compare]");
    await page.setInputFiles("[data-candidate-file]", {name:"candidate.syspy",mimeType:"application/octet-stream",buffer:fs.readFileSync(candidatePath)});
    await page.waitForSelector("[data-compare-table]");
    assert.equal(await page.innerText("[data-compare-table] tbody tr:last-child td:first-of-type"), "Saved .syspy · candidate.syspy · lag 5");
    await page.keyboard.press("Escape");
    await page.click("[data-open-compare]");
    await page.locator("[data-candidate-file]").setInputFiles({
      name:"model.syspy", mimeType:"application/octet-stream", buffer:modelBytes,
    }, {timeout: 3000});
    await page.waitForSelector("[data-compare-table] tbody tr", {timeout:5000});
    assert.match(await page.innerText("[data-compare-table]"), /Saved .syspy/);
    const scores = await page.locator("[data-compare-table] tbody tr td:last-child").allTextContents();
    assert.equal(scores[0], scores[1]);
    await page.keyboard.press("Escape");

    // Offline automatic search dialog
    await page.click("[data-open-offline]");
    await page.waitForSelector("[data-offline-modal]", { timeout: 5000 });
    await checkDialogSize(page, "[data-offline-modal]", 900, 670);
    const offline = page.locator('[role=dialog]:has([data-offline-modal])');
    assert.deepEqual(await offline.locator("button:visible").allTextContents(),
      ["Add .syspy…", "Clear", "Start search", "Close", "View best model…", "Save model…", "Export report…"]);
    assert(await offline.locator("[data-offline-table]").isVisible());
    assert.equal(await offline.locator(".offline-ranking").evaluate(el=>getComputedStyle(el).backgroundColor),"rgb(255, 255, 255)");
    assert.equal(await offline.locator("[data-offline-table] thead tr").evaluate(el=>Math.round(el.getBoundingClientRect().height)),31);
    assert.equal(await offline.locator("[data-offline-table] thead td").first().evaluate(el=>Math.round(el.getBoundingClientRect().width)),0,
      "Native vertical ranking headers appear only once actual rows exist");
    assert.equal(await offline.locator("[data-offline-inspect]").evaluate(el=>getComputedStyle(el).backgroundColor),"rgb(207, 220, 228)");
    assert(await offline.locator("[data-offline-methods] option[value=merr]").isDisabled());
    assert.equal(await offline.locator("[data-offline-files]").innerText(), "None");
    const imported = page.locator("[data-offline-import]");
    const file = {name:"candidate.syspy",mimeType:"application/octet-stream",buffer:fs.readFileSync(candidatePath)};
    await imported.setInputFiles([file,file], {timeout:2500});
    await page.waitForFunction(() => document.querySelector("[data-offline-files]")?.textContent.includes("candidate.syspy"));
    assert.match(await page.innerText("[data-offline-files]"), /^candidate\.syspy \(lag [1-9]\d*\)$/);
    await page.waitForFunction(()=>document.querySelector("[data-offline-preview]").textContent.includes("1 saved .syspy"));
    assert.match(await page.innerText("[data-offline-preview]"), /90 s between-fit budget/);
    await imported.setInputFiles({name:"invalid.syspy", mimeType:"application/octet-stream", buffer:Buffer.from("Not a model")});
    await page.waitForFunction(()=>/invalid.syspy/i.test(document.querySelector("[data-offline-status]").textContent));
    assert.match(await page.innerText("[data-offline-files]"), /^candidate\.syspy \(lag 5\)$/);
    assert(await page.isEnabled("[data-offline-start]"));
    await page.click("[data-offline-clear]");
    assert.equal(await page.innerText("[data-offline-files]"), "None");
    await imported.setInputFiles(file);
    await page.waitForFunction(() => document.querySelector("[data-offline-files]")?.textContent.includes("candidate.syspy"));
    const layer = await page.evaluate(() => {
      document.querySelector("[data-offline-start]").click();
      document.querySelector("[data-offline-cancel]").click();
      return window.__PYDAQ_VIRTUAL_LAB__.getLayer();
    });
    assert(layer >= 1, "Cancelling must preserve the scientific session");
    await page.waitForFunction(() => /cancelled/.test(document.querySelector("[data-offline-status]").textContent));
    assert.equal(await page.locator("[data-offline-table] tbody tr").count(), 0);
    await page.click("[data-offline-start]");
    await page.waitForSelector("[data-offline-table] tbody tr", { timeout: 60000 });
    assert(await page.isDisabled("[data-offline-start]"),"A completed v0.0.9 search cannot be silently rerun on the reserved test partition");
    assert(await page.isDisabled("[data-offline-methods]"));
    for(const action of ["inspect","save","report","cancel"])assert(await page.isEnabled("[data-offline-"+action+"]"));
    const offlineRows=page.locator("[data-offline-table] tbody tr");
    assert.deepEqual(await offlineRows.locator("th[scope=row]").allTextContents(),Array.from({length:await offlineRows.count()},(_,n)=>String(n+1)));
    assert(await offlineRows.first().evaluate(row=>row.getBoundingClientRect().height>=27),"Native candidate rows are 30px, not compact browser table lines");
    assert.match(await page.innerText("[data-offline-table]"), /candidate.syspy/);
    assert.match(await page.innerText("[data-offline-test-label]"), /Exploratory/);
    const offlineDownload = page.waitForEvent("download");
    await page.click("[data-offline-report]");
    const audit = JSON.parse(fs.readFileSync(await (await offlineDownload).path(), "utf8"));
    assert.equal(audit.schema, "pydaq-offline-identification-v1");
    assert.equal(audit.exploratory, true);
    assert.equal(audit.intervals.training.count, 63);
    assert.equal(audit.intervals.test.count, 63);
    const ranking = await page.innerText("[data-offline-table]");
    const score = await page.innerText("[data-offline-table] tbody tr:first-child td:last-child");
    await page.click("[data-offline-inspect]");
    const winner = page.locator("[data-offline-winner]");
    assert.equal(await winner.locator("canvas").count(), 3);
    const winnerRRSE = Number(await winner.locator("[data-validation-rrse]").getAttribute("data-validation-rrse"));
    assert(Math.abs(winnerRRSE - Number(score)) < .00001);
    assert(await winner.locator("[data-gm-eq-box]").isVisible());
    await page.keyboard.press("Escape");
    assert.equal(await page.innerText("[data-offline-table]"), ranking);
    assert(await page.isVisible('[data-offline-table] tr[aria-selected="true"]'));
    const offlineCandidates = await page.locator("[data-offline-table] tbody tr").count();

    await page.keyboard.press("Escape");
    await page.keyboard.press("Escape");
    await page.click("[data-open-model-settings]");
    await page.selectOption("[data-ms-struct]", "narx");
    await page.click("[data-ms-apply]");
    await page.click("[data-footer-cta]");
    await page.waitForSelector("[data-gm-results]");
    assert.equal(await page.locator("[data-eq-tab]").count(), 0);
    await page.keyboard.press("Escape");
    const step = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.engineCall("run_step_response",
      {ts:.05, session_duration:6, step_time:.5, u_init:0, u_final:5}));
    await page.fill("[data-gm-dur]", "1");
    await page.fill("[data-gm-ts]", "0.5");
    await page.click("[data-open-exc-preview]");
    await page.check("[data-prbs-auto]");
    assert(await page.isDisabled("[data-sig-bits]"));
    assert(await page.isDisabled("[data-sig-tb]"));
    await page.fill("[data-sig-min]", "4.999");
    assert(await page.isDisabled("[data-prbs-apply]"));
    await page.fill("[data-sig-min]", "0");
    const bitsBefore = await page.inputValue("[data-sig-bits]");
    await page.click("[data-sig-autodesign]");
    await page.click("[data-probe-stop]", {timeout:3000});
    assert.equal(await page.inputValue("[data-sig-bits]"), bitsBefore);
    await page.click("[data-prbs-last]");
    await page.waitForFunction(()=>document.querySelector("[data-sig-auto-out]")?.textContent.includes("does not match"));
    assert.equal(await page.locator("[data-timing-cancel]").count(),0);
    // Explicitly imported reference data can guide a new clock; silent session reuse cannot.
    const referenceFiles=["time","input","output"].map(key=>({name:key+".dat",mimeType:"text/plain",buffer:Buffer.from(step[key].join("\n"))}));
    await page.setInputFiles("[data-prbs-files]",referenceFiles);
    await page.click("[data-timing-cancel]");
    assert.equal(await page.inputValue("[data-sig-bits]"), bitsBefore);
    await page.keyboard.press("Escape");
    await page.fill("[data-gm-ts]","0.05");
    await page.click("[data-open-exc-preview]");
    await page.check("[data-prbs-auto]");
    await page.click("[data-prbs-last]");
    await page.click("[data-timing-keep]");
    await page.waitForSelector("[data-prbs-fit] canvas");
    assert.match(await page.innerText("[data-sig-auto-out]"), /Session Step Response/);
    const saved = await page.inputValue("[data-sig-bits]");
    await page.setInputFiles("[data-prbs-files]", ["time","input","output"].map(key => ({
      name: key + ".dat", mimeType:"text/plain", buffer: Buffer.from(step[key].join("\n"))
    })));
    await page.click("[data-timing-keep]");
    await page.waitForFunction(() => document.querySelector("[data-sig-auto-out]").textContent.includes("Imported Step Response"));
    assert.equal(await page.inputValue("[data-sig-bits]"), saved);
    await page.click("[data-prbs-apply]");
    assert.equal(Number(await page.inputValue("[data-gm-ts]")), .05);
    assert.equal(await page.inputValue("[data-gm-dur]"), "1");
    await page.click("[data-open-exc-preview]");
    assert(await page.isChecked("[data-prbs-auto]"));
    assert(await page.isEnabled("[data-prbs-apply]"));
    await page.uncheck("[data-prbs-auto]");
    assert(await page.isEnabled("[data-sig-bits]"));
    await page.keyboard.press("Escape");
    await page.click("[data-open-exc-preview]");
    assert(await page.isChecked("[data-prbs-auto]"));
    await page.check("[data-prbs-auto]");
    await page.click("[data-prbs-last]");
    await page.click("[data-timing-suggested]");
    await page.click("[data-prbs-apply]");
    assert(Number(await page.inputValue("[data-gm-ts]")) < .5);
    assert(Number(await page.inputValue("[data-gm-dur]")) > 1);
    await page.click('[data-plant-btn="thermal_rig"]');
    await page.click("[data-open-exc-preview]");
    await page.check("[data-prbs-auto]");
    // Advance the browser clock while the real worker measures the thermal response.
    await page.clock.install();
    await page.click("[data-sig-autodesign]");
    await page.locator("[data-probe-stop]").waitFor();
    for (let i=0; i<1500 && !await page.isEnabled("[data-probe-continue]"); i++) {
      await page.clock.fastForward(10000);
      await new Promise(resolve=>setTimeout(resolve,10));
    }
    await page.click("[data-probe-continue]");
    await page.click("[data-timing-suggested]");
    await page.waitForFunction(() => document.querySelector("[data-sig-auto-out]").textContent.includes("settled within 5%"));
    const thermal = await page.innerText("[data-sig-auto-out]");
    const tau = Number(thermal.match(/τ=([\d.]+)/)?.[1]);
    const ts = Number(thermal.match(/Ts ([\d.]+)/)?.[1]);
    const hold = Number(await page.inputValue("[data-sig-tb]"));
    assert(tau > 1.2 && tau < 2, thermal);
    assert(Number.isInteger(hold) && hold >= 1 && hold * ts >= tau / 10 - .001 && hold * ts <= tau / 3 + .002, thermal);

    fs.writeFileSync(
      outPath,
      JSON.stringify(
        {
          pageErrors,
          excitationCount,
          methods,
          criterionCount,
          basisCount,
          katexRendered,
          hzTabRendered,
          hsTabRendered,
          plotCount,
          errRows,
          syspyLen,
          offlineCandidates,
          compareCount,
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
