const assert = require("node:assert/strict");
const {chromium} = require("playwright");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    const errors=[];page.on("pageerror",e=>errors.push(String(e)));
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
    const cases=[];
    const measure=async (op,mode,duration,result) => {
      await page.click(`[data-plot-mode="${mode}"]`);
      await page.evaluate(()=>{
        window.sampleClockEvidence=[];
        const observer=new MutationObserver(entries=>{
          for (const entry of entries) for(const [type,nodes] of [["open",entry.addedNodes],["close",entry.removedNodes]]) {
            if ([...nodes].some(node=>node.dataset?.sampledOperation!==undefined)) {
              window.sampleClockEvidence.push([type,performance.now()]);
              if(type==="close")observer.disconnect();
            }
          }
        });
        observer.observe(document.body,{subtree:true,childList:true});
      });
      await page.click("[data-footer-cta]");
      await page.locator("[data-sampled-operation]").waitFor({timeout:4000});
      assert.equal(await page.locator("[data-sampled-operation] canvas").count(),0,"End/Off must not plot live");
      assert.equal(await page.locator(result).count(),0,"The complete result is not available during collection");
      await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>2);
      await page.locator(result).waitFor({state:"attached"});
      const clock=await page.evaluate(()=>window.sampleClockEvidence);
      assert.deepEqual(clock.map(x=>x[0]),["open","close"]);
      const seconds=(clock[1][1]-clock[0][1])/1000;
      assert(seconds>=duration-.02,`${op} ${mode} finished in ${seconds} s, expected ${duration} s`);
      cases.push({op,mode,seconds});
    };
    await page.fill("[data-gd-ts]",".04"); await page.fill("[data-gd-dur]",".8");
    await measure("acquisition","off",.8,"[data-gd-stats]");
    await page.click('[data-nav-op="send"]');
    await page.fill("[data-sd-ts]",".05");
    await page.setInputFiles("[data-sd-file]",{name:"binary.dat",mimeType:"text/plain",buffer:Buffer.from("0\n5\n".repeat(8))});
    await measure("generation","end",.8,"[data-sd-result]");
    await page.keyboard.press("Escape");
    await page.click('[data-nav-op="step"]');
    await page.fill("[data-sr-ts]",".05"); await page.fill("[data-sr-dur]","1");
    await measure("open loop","end",1,"[data-sr-stream-msg]");
    await page.keyboard.press("Escape");
    await page.click('[data-nav-op="lqr"]'); await page.click('[data-lqr-mode="simulation"]');
    await page.fill("[data-lqr-ts]",".05"); await page.fill("[data-lqr-dur]",".75");
    await page.click("[data-lqr-edit-matrices]"); await page.click("[data-lqr-apply-matrices]");
    await page.click("[data-lqr-playback] summary");
    await measure("LQR","end",.75,"[data-lqr-results]");
    assert.deepEqual(errors,[]); console.log(JSON.stringify(cases));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
