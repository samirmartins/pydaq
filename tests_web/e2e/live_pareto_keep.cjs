const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page=await browser.newPage({viewport:{width:1360,height:800}});
    const errors=[];page.on("pageerror",e=>errors.push(String(e)));
    await page.addInitScript(()=>{
      const post=Worker.prototype.postMessage;
      Worker.prototype.postMessage=function(msg,...rest){
        if(msg?.params?.method==="run_pareto_analysis"){
          const observer=({data})=>{
            if(data.id!==msg.id)return;
            const result=data.result?.result??data.result;
            if(result?.points)window.family=result;
            this.removeEventListener("message",observer);
          };this.addEventListener("message",observer);
        }
        return post.call(this,msg,...rest);
      };
    });
    await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
    await page.click('[data-nav-op="model"]');await page.click("[data-open-exc-preview]");
    await page.uncheck("[data-prbs-auto]");await page.click("[data-prbs-apply]");
    await page.check("[data-gm-multiobj]");await page.click("[data-open-pareto]");
    await page.selectOption("[data-pareto-source]","poly");await page.click("[data-setup-apply]");
    await page.selectOption("[data-gm-mode]","live");await page.fill("[data-gm-ts]",".02");
    await page.click("[data-footer-cta]");
    const panel=page.locator("[data-live-pareto-host]");
    await panel.getByText("Candidate table",{exact:true}).click();
    await panel.locator("[data-pareto-row]").nth(1).waitFor({timeout:35000});
    assert.equal(await panel.locator('[data-pareto-tab="test"]:visible').count(),0,"Live preview has no independent test tab");
    assert.equal(await panel.locator('[data-pareto-train]:visible').count(),0,"Live preview uses the active live split");
    const picked=await page.evaluate(()=>{
      const family=window.family,i=1;
      document.querySelector('[data-pareto-row="1"]').click();
      const result={coefficients:family.report.models[i].coefficients,
        rrse:family.points[i].dynamic_rrse,
        time:family.validation_time,prediction:family.points[i].prediction};
      document.querySelector("[data-live-keep]").click();
      return result;
    });
    await page.waitForSelector("[data-live-modal]",{state:"detached"});
    const kept=await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel);
    assert.equal(kept.metrics.rrse,picked.rrse);
    assert.deepEqual(kept.time_valid,picked.time);
    assert.deepEqual(kept.yhat_valid,picked.prediction);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
