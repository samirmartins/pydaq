const assert = require("node:assert/strict");
const {chromium} = require("playwright");
const path = require("node:path");
const fs = require("node:fs/promises"), JSZip = require("jszip");

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,
    args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page=await browser.newPage({viewport:{width:1360,height:800}});
    const errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    await page.addInitScript(()=>{
      const send=Worker.prototype.postMessage;
      Worker.prototype.postMessage=function(message,...args) {
        if(message?.params?.method==="run_get_model")
          window.finishedPlotAtFit=Boolean(document.querySelector("[data-identification-final-plot] .pydaq-plot-wrap"));
        return send.call(this,message,...args);
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:45000});
    const shot=async(family,size,stage)=>{
      if(process.argv[3])await page.screenshot({path:path.join(process.argv[3],family+"-"+size+"-"+stage+".png"),animations:"disabled"});
    };
    const reachable=async control=>{
      await control.scrollIntoViewIfNeeded();
      await control.focus();
      assert(await control.evaluate(el=>document.activeElement===el));
      const box=await control.boundingBox();
      const {width,height}=page.viewportSize();
      assert(box&&box.x>=0&&box.x+box.width<=width+1&&box.y>=0&&box.y+box.height<=height+1,
        "Keyboard control must be in the usable viewport after scrolling");
    };
    for(const family of ["arduino","nidaq"]){
      await page.setViewportSize({width:1360,height:800});
      await page.selectOption("[data-family-select]",family);
      await page.click('[data-nav-op="model"]');
      await page.check('[data-save-radio="no"]');
      await page.click('[data-plot-mode="end"]');
      await page.click("[data-open-exc-preview]");
      await page.uncheck("[data-prbs-auto]");
      await page.fill("[data-sig-bits]","5");
      await page.click("[data-prbs-apply]");
      await page.fill("[data-gm-ts]","0.02");
      await page.fill("[data-gm-dur]","2.4");
      await page.fill("[data-gm-start]","0.2");
      for(const [size,width,height] of [["default",1360,800],["compact",1024,547]]){
        await page.setViewportSize({width,height});
        assert.deepEqual(await page.locator("#experiment .pydaq-section-title").allTextContents(),["Signal routing","Sampling","Output"]);
        await reachable(page.locator("[data-gm-dur]"));
        await shot(family,size,"workbench");
        await page.locator("[data-open-model-settings]").press("Enter");
        await page.locator("[data-ms-struct]").selectOption("arx");
        await page.locator("[data-ms-show-adv]").check();
        await reachable(page.locator("[data-ms-apply]"));
        await shot(family,size,"model-settings");
        await page.locator("[data-ms-apply]").press("Enter");
      }
      const start=page.locator("[data-footer-cta]");
      await start.press("Enter");
      await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=4);
      assert.equal(await page.locator("[data-sampled-operation] canvas,[data-identification-final-plot]").count(),0);
      const results=page.locator("[data-gm-results]");
      await results.waitFor({timeout:15000});
      assert.equal(await page.evaluate(()=>window.finishedPlotAtFit),true,
        "At the end must publish an independent acquisition plot before requesting the model fit");
      assert.equal(await results.locator("[data-gm-plots] canvas").count(),3);
      assert.match(await results.locator("[data-validation-summary]").innerText(),/training samples.*validation samples/);
      await page.getByRole("status",{name:"Session complete"}).getByRole("button",{name:"OK"}).press("Enter");
      const [download]=await Promise.all([page.waitForEvent("download"),page.locator("[data-export-model-zip]").press("Enter")]);
      const archive=await JSZip.loadAsync(await fs.readFile(await download.path()));
      const numbers=async name=>(await archive.file(name).async("string")).trim().split(/\s+/).map(Number);
      for(const name of ["time.dat","input_time.dat","input.dat","output.dat"])assert.equal((await numbers(name)).length,120);
      assert.equal((await numbers("time.dat"))[0],family==="arduino"?.02:0);
      assert.equal((await numbers("input_time.dat"))[0],0);
      for(const [size,width,height] of [["default",1360,800],["compact",1024,547]]){
        await page.setViewportSize({width,height});
        await reachable(results.locator("[data-open-compare]"));
        if(size==="compact")await page.waitForFunction(()=>{
          const plots=document.querySelector("[data-gm-plots]");
          const container=plots?.getBoundingClientRect();
          return container&&[...plots.querySelectorAll(".pydaq-plot-panel")].every(panel=>{
            const canvas=panel.querySelector("canvas")?.getBoundingClientRect();
            const cell=panel.getBoundingClientRect();
            return canvas&&canvas.bottom<=Math.min(cell.bottom,container.bottom)+1;
          });
        },null,{timeout:4000});
        await shot(family,size,"results");
        await results.locator("[data-open-compare]").press("Enter");
        await page.fill("[data-ms-ny]","5");
        await reachable(page.locator("[data-ms-apply]"));
        await page.locator("[data-ms-apply]").press("Enter");
        const compare=page.locator('[role="dialog"]:has([data-compare-table])');
        await compare.waitFor({timeout:15000});
        assert.deepEqual(await compare.locator("tbody th").allTextContents(),["Original","Candidate"]);
        await reachable(compare.locator("[data-save-candidate]"));
        await shot(family,size,"comparison");
        await page.keyboard.press("Escape");
      }
      await page.keyboard.press("Escape");
      const plot=page.locator('[role="dialog"]:has([data-identification-final-plot])');
      await plot.waitFor();
      assert.deepEqual(await plot.locator("[data-legend-toggle]").allTextContents(),["Output","Input"]);
      assert.match(await plot.locator("[data-identification-final-plot]").innerText(),/120 confirmed samples/);
      assert(await plot.locator("canvas").isVisible());
      for(const [size,width,height] of [["default",1360,800],["compact",1024,547]]){
        await page.setViewportSize({width,height});
        await page.waitForFunction(()=>{
          const body=document.querySelector("[data-identification-final-plot]");
          const plot=body?.querySelector("canvas")?.getBoundingClientRect();
          const clip=body?.closest(".pydaq-dialog-main")?.getBoundingClientRect();
          return plot&&clip&&plot.bottom<=clip.bottom+1;
        },null,{timeout:4000});
        await shot(family,size,"collection");
      }
      await plot.getByRole("button",{name:"Close",exact:true}).press("Enter");
      assert.equal(await plot.count(),0);
      assert(await start.evaluate(el=>document.activeElement===el));
    }
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
