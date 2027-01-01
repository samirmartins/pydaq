const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    for(const family of ["arduino","nidaq"]){
      const page=await browser.newPage();
      await page.addInitScript(()=>{
        window.calls=[];const send=Worker.prototype.postMessage;
        Worker.prototype.postMessage=function(msg,...rest){
          if(msg.params?.method)window.calls.push(msg.params.method);
          const method=msg.params?.method;
          if(method==="prepare_offline_recording"||method==="recording_next"){
            if(method==="prepare_offline_recording")window.recordOrigin=performance.now();
            const inspect=({data})=>{
              if(data.id!==msg.id)return;this.removeEventListener("message",inspect);
              const result=data.result?.result;
              if(method==="prepare_offline_recording")window.recordHeader=result;
              else if(result?.time?.length)window.recordLead=Math.max(window.recordLead??0,result.time.at(-1)*1000-(performance.now()-window.recordOrigin));
            };this.addEventListener("message",inspect);
          }
          return send.call(this,msg,...rest);
        };
      });
      await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
      await page.selectOption("[data-family-select]",family);await page.click('[data-nav-op="model"]');
      await page.click("[data-open-exc-preview]");await page.uncheck("[data-prbs-auto]");await page.fill("[data-sig-bits]","3");await page.fill("[data-sig-tb]","1");await page.click("[data-prbs-apply]");
      await page.click("[data-open-model-settings]");await page.check("[data-ms-offline]");await page.click("[data-ms-apply]");
      await page.fill("[data-gm-dur]","2");await page.fill("[data-gm-ts]",".02");
      await page.click("[data-footer-cta]");
      await page.waitForSelector("[data-sampled-operation], [data-offline-modal]");
      assert.equal(await page.locator("[data-offline-modal]").count(),0,family+": fresh offline search must collect first");
      assert(await page.evaluate(()=>!!window.recordHeader?.session&&!window.recordHeader.time),"The initial worker call must not return future physical samples");
      await page.waitForFunction(()=>+document.querySelector("[data-sample-count]")?.dataset.sampleCount>0);
      await page.click("[data-sample-stop]");await page.waitForSelector("[data-sampled-operation]",{state:"detached"});
      assert.equal(await page.locator("[data-offline-modal]").count(),0);
      await page.click("[data-footer-cta]");await page.waitForSelector("[data-offline-modal]");
      assert.match(await page.innerText("[data-offline-independence]"),/Reserved test/);
      const n=await page.evaluate(()=>calls.filter(m=>m==="prepare_offline_recording").length);
      assert.equal(n,2);
      assert(await page.evaluate(()=>typeof window.recordLead==="number"&&window.recordLead<=8));
      assert(await page.evaluate(()=>window.calls.includes("recording_stop")),"Stopped identification must release the unfinished worker session");
      await page.fill("[data-offline-budget]","1");await page.click("[data-offline-start]");
      await page.waitForSelector("[data-offline-table] tbody tr",{timeout:45000});
      assert.equal(await page.evaluate(()=>calls.filter(m=>m==="prepare_offline_recording").length),n,"Search must reuse the confirmed record");
      assert.doesNotMatch(await page.innerText("[data-offline-test-label]"),/exploratory/i);
      await page.close();
    }
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
