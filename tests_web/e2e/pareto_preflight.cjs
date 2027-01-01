const assert = require("node:assert/strict");
const {chromium} = require("playwright");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,
    args:["--no-sandbox", "--disable-dev-shm-usage"]});
  try {
    for (const family of ["arduino", "nidaq"]) {
      const page = await browser.newPage({viewport:{width:1360, height:800}});
      await page.addInitScript(() => {
        window.methods = [];
        const send = Worker.prototype.postMessage;
        Worker.prototype.postMessage = function(message, ...rest) {
          if (message.params?.method) window.methods.push(message.params.method);
          return send.call(this, message, ...rest);
        };
      });
      await page.goto(process.argv[2]);
      await page.waitForSelector('[data-runtime-layer="2"]', {timeout:90000});
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-nav-op="model"]');
      await page.click("[data-open-model-settings]");
      await page.check("[data-ms-offline]");
      await page.click("[data-ms-apply]");
      await page.check("[data-gm-multiobj]");
      await page.click("[data-footer-cta]");
      await page.waitForSelector("[data-sweep-modal], [data-offline-setup], [data-pareto-modal], [data-probe-stop]",{timeout:5000});
      assert(await page.isVisible("[data-sweep-modal]"), family+": default sweep must precede PRBS, search and fitting");
      await page.click("[data-sweep-stop]");
      assert.equal(await page.locator("[data-pareto-modal], [data-offline-setup]").count(),0);
      await page.click("[data-open-pareto]");
      const box=page.locator("[data-pareto-setup]");
      await page.check("[data-setup-advanced]");
      assert(await box.locator("[data-setup-tolerance]").evaluate(el=>el.offsetHeight<=23),"Use compact desktop spin boxes");
      await page.uncheck("[data-setup-advanced]");
      const bounds=box.locator('[role="group"][aria-label="Input range"]');
      assert.equal(await bounds.count(),1,"The release has a single Input range row");
      assert.equal(await bounds.getByText("to",{exact:true}).count(),1);
      await page.selectOption("[data-pareto-source]", "poly");
      assert(await box.locator("[data-pareto-coeffs]").evaluate(el=>el.offsetLeft>120),"Allow room for the coefficients label");
      await page.fill("[data-pareto-high]", "2");
      await page.selectOption("[data-pareto-source]", "sweep");
      assert.equal(Number(await page.inputValue("[data-pareto-high]")),5,"Polynomial range must not modify the sweep");
      await page.selectOption("[data-pareto-source]", "poly");
      assert(await box.locator("[data-pareto-coeffs]").evaluate(el=>el.offsetLeft>120),"Allow room for the coefficients label");
      assert.equal(Number(await page.inputValue("[data-pareto-high]")),2,"Switching source preserves the polynomial draft");

      await page.click("[data-setup-apply]");
      await page.waitForSelector("[data-pareto-setup]",{state:"detached"});
      await page.waitForFunction(() => document.querySelector("[data-footer-cta]").disabled);
      assert.match(await page.innerText("[data-gm-inline-err]"), /does not cover the applied excitation/);
      await page.click("[data-open-pareto]");
      await page.fill("[data-pareto-high]", "5");
      await page.click("[data-setup-apply]");
      await page.waitForSelector("[data-pareto-setup]",{state:"detached"});
      assert(await page.isHidden("[data-open-static-sweep]"), "Only a configured sweep can be run");
      await page.click("[data-open-exc-preview]");
      await page.uncheck("[data-prbs-auto]");
      await page.click("[data-prbs-apply]");
      await page.fill("[data-gm-dur]", "4");
      await page.click("[data-footer-cta]");
      await page.waitForSelector("[data-sampled-operation]");
      assert(await page.isVisible("[role=dialog] [data-sampled-operation] canvas"),"Show dynamic collection before Pareto analysis");
      assert.equal(await page.locator("[data-pareto-modal]").count(),0);
      await page.click("[data-sample-stop]");
      await page.waitForSelector("[data-sampled-operation]",{state:"detached"});
      await page.click('[data-plot-mode="end"]');
      assert.equal(await page.locator("[data-pareto-modal]").count(),0);
      await page.click("[data-footer-cta]");
      await page.waitForSelector("[data-identification-final-plot] canvas",{timeout:7500});
      await page.keyboard.press("Escape");
      await page.waitForSelector("[data-pareto-modal]",{timeout:12000});
      assert.match(await page.innerText("[data-pareto-counts]"), /training.*validation.*test samples/);
      const count = () => page.evaluate(() => window.methods.filter(m=>m==="prepare_offline_recording").length);
      const before = await count();
      await page.click("[data-pareto-run]");
      await page.waitForSelector("[data-pareto-row]",{timeout:15000});
      assert.equal(await count(),before,"Building must not repeat acquisition");
      const prior=await page.innerText("[data-pareto-table]");
      await page.evaluate(()=>{
        const status=document.querySelector("[data-pareto-counts]");
        const observer=new MutationObserver(()=>{
          const cancel=document.querySelector("[data-pareto-cancel]");
          if(cancel&&!cancel.hidden&&/Evaluating dynamic and static validation/.test(status.textContent)){
            observer.disconnect();window.cancelledAt=status.textContent;cancel.click();
          }
        });
        observer.observe(status,{childList:true,subtree:true});document.querySelector("[data-pareto-run]").click();
      });
      assert.equal(await page.locator("[data-pareto-cancel]").count(),1,"A running family has a cancel action");
      await page.waitForFunction(()=>document.querySelector("[data-pareto-counts]").textContent.includes("Cancelled."),undefined,{timeout:15000});
      assert.match(await page.evaluate(()=>window.cancelledAt),/\d+ \/ \d+/);
      assert.equal(await page.innerText("[data-pareto-table]"),prior,"Cancel retains the previous published front");
      assert(await page.isEnabled("[data-pareto-inspect]"));assert(await page.isEnabled("[data-pareto-run]"));
      await page.close();
    }
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
